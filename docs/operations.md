# Operations

The setup-and-fix-it manual for running clu on a Mac. Pairs with the
quickstart in `README.md` — the README is a 90-second tour; this doc is
the deeper reference an operator opens when something is wrong. Design
discussion belongs in `architecture.md`, not here.

## Prerequisites

- macOS. The notification adapter shells out to `osascript`; the inbound
  poller reads Apple's `chat.db`. Linux will need a different outbound
  channel and a different inbound source — neither is shipped.
- Python 3.11 or newer (uses `datetime.fromisoformat` Z-suffix support,
  `IntEnum`, dataclasses with `kw_only`).
- **git 2.38 or newer.** The mergeability check behind `clu validate` and
  `clu ship` is `git merge-tree --write-tree`, which landed in 2.38 —
  below that the check cannot answer at all. `clu doctor` prints the
  host's git version and flags anything under the floor, so run it once
  after install rather than discovering this as a wrong merge verdict.
- `claude` CLI on `$PATH` for worker dispatch. `which claude` should
  resolve before you call `clu init`. The dispatch command runs from
  launchd's environment, which does not inherit your shell PATH — use
  an absolute path in `.orchestrator.json` if `claude` lives outside
  `/usr/local/bin`.

## Install

```bash
git clone https://github.com/smabe/end-of-line.git
cd end-of-line
pipx install -e .
clu --help
```

`pip install` on a stock macOS Python is blocked by PEP 668; `pipx` is
the path that works without `--break-system-packages`.

Once `clu` is on `$PATH`, install the bundled skills:

```bash
clu install-skill                       # interactive — installs every bundled
                                        # skill + prompts about CLAUDE.md
clu install-skill --add-claude-md-note  # non-interactive, accept the note
clu install-skill --no-claude-md-note   # non-interactive, skip the note
clu install-skill --only clu-phase      # one skill only
```

`/plan`, `/commit`, `/auto-review` and `/tdd` use each other's files, so they
are installed and updated together, or not at all: one that clu may not write
keeps the other three back. A clu from before they were a set installed `/plan`
alone. That copy stays as it is until you run `clu install-skill`; `clu queue
add`, `clu init` and `clu doctor` say so.

Running it again updates the copies clu installed; that needs no `--force`.
A skill with a file you edited, or that clu did not write, is skipped by name
and the rest install. Pass `--force` only to overwrite those files with clu's.
A file clu has stopped shipping is deleted if you never edited it, and kept,
even with `--force`, if you did.

The CLAUDE.md note appends an idempotent clu-managed section to
`~/.claude/CLAUDE.md` telling Claude to use `ScheduleWakeup` when an
operator delegates an autonomous multi-step task. Markers
(`<!-- clu:start autonomous-loop-pacing -->` / `<!-- clu:end ... -->`)
make repeat installs replace-in-place rather than duplicate. Skip with
`--no-claude-md-note` for non-interactive CI flows, or pass nothing on
a non-TTY context and the prompt skips silently.

Find the pipx venv python — you need it for both LaunchAgents:

```bash
ls -l ~/.local/pipx/venvs/end-of-line/bin/python3
```

The typical absolute path is
`/Users/<you>/.local/pipx/venvs/end-of-line/bin/python3`. Pin this
string; every LaunchAgent that runs clu code uses it.

## Full Disk Access for the inbound poller

The inbound LaunchAgent reads `~/Library/Messages/chat.db`. That file is
behind macOS's TCC (Transparency, Consent, Control) gate, and
LaunchAgents do **not** inherit Terminal's grant. The python interpreter
that runs the poller needs its own FDA grant.

1. System Settings → Privacy & Security → Full Disk Access
2. Click `+`, then Cmd+Shift+G to paste an exact path
3. Paste `/Users/<you>/.local/pipx/venvs/end-of-line/bin/python3`
4. Toggle it on

If this is missing, the poller crash-loops on
`sqlite3.OperationalError: unable to open database file` and the
LaunchAgent's `ThrottleInterval` keeps respawning it. See troubleshooting
below for how to confirm.

## Install both LaunchAgents

clu needs two daemons: a long-lived inbound poller and a 30-second tick
driver. Templates live under `examples/`. A third, optional agent belongs to
neither: it checks plan-skill's sessions once at login (see "Login check"
under "Plan sessions — `clu sessions`").

### Inbound poller — `com.clu.inbound`

```bash
cp examples/clu.inbound.plist ~/Library/LaunchAgents/com.clu.inbound.plist
```

Edit `~/Library/LaunchAgents/com.clu.inbound.plist`:

- Replace `<string>/usr/bin/python3</string>` in `ProgramArguments` with
  the absolute path to your pipx venv python (above). LaunchAgents do
  not see `$PATH`.

Load it:

```bash
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.inbound.plist
launchctl list | grep com.clu.inbound          # should print a PID
tail -f /tmp/clu-inbound.err                   # should be quiet
```

Reload after a plist edit:

```bash
launchctl bootout gui/$UID/com.clu.inbound
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.inbound.plist
```

The poller writes its high-water rowid to `~/.clu/seen_msg_rowid` so a
restart doesn't replay old replies.

### Tick driver — `com.clu.tick`

```bash
cp examples/clu.tick.plist ~/Library/LaunchAgents/com.clu.tick.plist
```

Edit `~/Library/LaunchAgents/com.clu.tick.plist`:

- Replace the path in `ProgramArguments[0]` with the absolute path to
  `examples/clu-tick-all.sh` in your clone.

Edit `examples/clu-tick-all.sh`:

- Set `CLU=` to the absolute path of the `clu` shim that pipx wrote
  (usually `/Users/<you>/.local/bin/clu`).

Load it:

```bash
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.tick.plist
launchctl list | grep com.clu.tick
tail -f /tmp/clu-tick.out                      # one block per tick
```

The tick driver calls `clu list`, then `clu tick --project P --plan S`
for each registered plan. One worker per active plan per tick, capped
by `--max-budget-usd` in your dispatch command. Pass `--dry-tick` to
mutate state without spawning a worker — debug only.

### Tick cadence

The cron `StartInterval` is the **fallback** cadence; in steady state,
state-changing CLI actions push a tick themselves and the next phase
dispatches within ~2-3 seconds of the previous one completing.

**Push-side (no waiting):** every state-changing command spawns a
detached `clu tick --project <P>` as its last act before exiting.
The spawned tick reads the just-written state and dispatches the next
phase. Sites:

- `clu complete` — worker finishes a phase
- `clu block` — worker reports a blocker
- `clu task-done` — spawned-subtask completion callback
- `clu force-complete` — operator rescue when a worker dies with
  work on disk
- `clu queue add` — operator queues a new plan (first phase
  dispatches within ~5s instead of one cron interval)

The spawn is fire-and-forget: `start_new_session=True` detaches from
the caller's process group so worker exit can't reap the tick, and
stdout/stderr go to `/dev/null`. A spawned tick racing a coincidental cron
tick is safe by construction: whichever applies second finds a precondition
it decided on has moved, discards its whole tick, and reports
`idle / concurrent_write`.

**Pull-side (fallback):** the LaunchAgent cron fires `clu tick-all`
every `StartInterval` seconds (default **30** as of this feature, was
60 pre-tick-on-action). The cron path mainly catches plans where no
push happened: external state mutations, lease expirations, or
operator activity outside the CLI.

> **Raising `StartInterval` past ~45s silently disables idle detection.**
> The worker-idle watchdog samples once per tick and requires the samples in
> its window to be contiguous — no adjacent gap wider than
> `worker_idle_max_sample_gap_seconds` (default 60). At the 30s default that
> leaves 2× margin. At 60s the gaps sit exactly on the ceiling, so ordinary
> cron jitter pushes them over it and the window is never satisfied; past
> 60s it never is. The failure is silent and looks identical to "no worker
> was ever idle". Raise the cadence and you must raise
> `worker_idle_max_sample_gap_seconds` with it.

**Project-scoped tick (`clu tick --project P`).** Omitting `--plan`
ticks every plan registered to project P, then runs the cross-plan
rule chain (queue advance, auto-archive, worktree conflict scan).
This is what the push-side spawns invoke — covers phase chaining,
queue head dispatch, and cross-plan handoff in one go.

**Opt-out.** Set `"tick_on_action": false` in `.orchestrator.json`
to disable all five push sites for one project (the cron path still
runs). The default is `true`. Use this only if a project's push
ticks are demonstrably thrashing — the default is a near-free
latency win.

```json
{
  "plan_dir": "plans",
  "tick_on_action": false,
  ...
}
```

Existing installs are untouched by the 60 → 30 default change.
Re-bootstrap the LaunchAgent with the latest `examples/clu.tick.plist`
if you want the tighter cadence:

```bash
launchctl bootout gui/$UID ~/Library/LaunchAgents/com.clu.tick.plist
cp examples/clu.tick.plist ~/Library/LaunchAgents/com.clu.tick.plist
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.tick.plist
```

### Log locations

| File | Source |
|---|---|
| `/tmp/clu-inbound.out`, `/tmp/clu-inbound.err` | Inbound poller stdout/stderr |
| `/tmp/clu-tick.out`, `/tmp/clu-tick.err` | Tick driver stdout/stderr |
| `/tmp/clu-sessions.out`, `/tmp/clu-sessions.err` | Login check of plan sessions stdout/stderr |
| `<project>/plans/.orchestrator/logs/<phase>.<token>.log` | Per-worker stderr |
| `<project>/plans/.orchestrator/clu.db` | Every plan's state for that project (single source of truth) — read it with `clu state dump`, never with an editor |
| `~/.config/clu/clu.db` | Host database: registry, monitor marker, inbox, notify sidecars |

## Watching workers — `clu top`

A read-only `top`-like dashboard of every active worker on the host. Run it in
a side window and leave it up:

```bash
clu top                 # curses live view, all registered plans
clu top --project .     # scope to one project
clu top --once          # one plain snapshot (also the default when piped)
clu top --interval 3    # refresh seconds (default 1.5)
clu top --cols saying,cmd   # show only these metric columns (default: all)
```

`--cols` takes a comma-separated subset of the metric keys `name, ran, act, hb,
pid, cmd, wrote, saying` plus the modular extras `health, tokens, attempts,
lease, progress` (an unknown key is a clean usage error). With no `--cols`, the
table is the full 8 columns as before.

The extra metrics surface signals the flat table doesn't:

- **health** — a single fused glyph (`●` ok / `◐` warn / `✗` dead) folding PID
  liveness, ACT staleness (`> 60s`), heartbeat silence, and the stuck-tool
  marker into one read, so the dangerous *PID-alive-but-wedged* case can't hide
  behind four separate clocks. The `act > 60` threshold matches `clu serve`'s
  web view exactly.
- **tokens** — the last assistant turn's token total (summed from the raw usage
  dict, same math as the web dashboard); catches a runaway loop spending hard.
- **attempts** — `X/max` for the current phase; `2/3` means one retry left
  before the plan halts on max-attempts (invisible in the default table).
- **lease** — countdown to lease expiry (`12m00s` left, `exp` once past).
- **progress** — phase `X/N` from the plan's sessions index (`—` for a
  single-phase plan).

Each of these lives in `end_of_line/top_registry.py` alone — adding one is a
single-file change, no layout or render-loop edit.

In the live view: **`q`** quits, **`w`** toggles detail mode. Columns size to
the terminal — the text fields use all available width and truncate only when
content genuinely won't fit, so a wider window shows more. Detail mode stacks
each worker into a small block with full, word-wrapped COMMAND and SAYING (never
truncated, at the cost of vertical space).

One row per active claim:

```
PROJECT/PLAN·PHASE          RAN     ACT     HB  PID  COMMAND              WROTE          SAYING
HealthData/logging·impl  25m25s    15s    51s   ok  pytest -k logging    logging.py 4s  tests pass, wiring next
```

- **RAN** — elapsed since the current claim was dispatched (resets on re-dispatch).
- **ACT** — age of the most recent transcript entry (the finest "is it doing
  things" clock; far tighter than the heartbeat).
- **HB** — heartbeat age. **PID** — `ok`/`dead` (a live `kill -0` probe, so a
  dead worker is flagged, never shown as quietly idle).
- **COMMAND** — last Bash command (`*` prefix = still running).
  **WROTE** — last file edited + how long ago. **SAYING** — last assistant line.

The command/write/saying columns come from the worker's Claude Code transcript
(`~/.claude/projects/<enc>/<id>.jsonl`) — written by the harness as tools
actually run — and PID/heartbeat from the OS and state. None of it is the
worker LLM's self-report, so `clu top` is an independent check that a worker is
producing work, not just claiming to.

### Non-clu Claude sessions — `sess` rows

`clu top` also surfaces **any live Claude session** in a watched project, not
just clu-dispatched workers — your own interactive session shows up next to the
fleet. These render as their own tier below the workers, marked `sess` in the
PID column (health glyph `◇`), named from the session's own transcript title
(its `customTitle` → `aiTitle` → latest prompt), with the same live
COMMAND / WROTE / SAYING columns:

```
PROJECT/PLAN·PHASE          RAN     ACT     HB  PID   COMMAND              WROTE          SAYING
HealthData/logging·impl  25m25s    15s    51s   ok    pytest -k logging    logging.py 4s  tests pass, wiring next
end-of-line · Refactor…       —    13s      —   sess  git diff HEAD        —              extracting the helper now
```

A session is shown only while it's **live** — its transcript was written within
the last 5 minutes (there's no end-of-session marker to rely on, so mtime is the
liveness signal); an idle session drops off until it acts again. Which cwds are
watched comes from two places, unioned:

- **registered clu projects** (always — every project with a plan in the
  registry), and
- the **`session_dirs`** list in `~/.config/clu/config.json` — list your project
  roots there to see their sessions even when no plan is registered (the common
  case between plan batches). See "Watch extra session directories
  (`session_dirs`)" below.

`--project X` scopes the sessions the same as the workers; a dir that's both
registered and in `session_dirs` isn't listed twice.

### Deterministic transcript lookup — the `{session_id}` placeholder

By default `clu top` finds a worker's transcript by encoding its working
directory to the `~/.claude/projects/` dir and confirming the match by the
in-file `cwd` field. That works, but the encoding is lossy and a dir can hold
many sessions. For an exact, unambiguous match, add `{session_id}` to your
`dispatch.command` so clu hands Claude Code a known id:

```json
"command": "claude --session-id {session_id} --print '/plan {plan_slug} (resume phase {phase_id}; state at {state_file})'"
```

clu then generates one uuid per dispatch, passes it to `--session-id`, and
stamps it on the claim; `clu top` reads the transcript file directly. Omit the
placeholder and clu stamps nothing — Claude Code picks its own id and `clu top`
falls back to cwd-matching.

## Plan sessions — `clu sessions`

Plans that plan-skill's `/plan` runs are not clu plans: clu does not dispatch them
and they are not in its registry. Each runs in a Claude Code session of its own, in
its own worktree, and `clu sessions` lists those sessions across your projects:

```
$ clu sessions
running  export-csv  (my-app)  sessions: 1
waiting  dark-mode  (my-app)  sessions: 1
  next: claude attach 3f2a91c0
stopped  import-api  (server)  sessions: 0
  next: cd /Users/you/projects/server && bash /Users/you/.claude/skills/plan/scripts/plan-worktree.sh resume import-api
finished  old-idea  (server)  sessions: 0
```

| Word | Meaning |
|---|---|
| `running` | A session there is working |
| `waiting` | A session there, or the last one, needs an answer from you |
| `idle` | A session is there and does nothing. In Orca, or a session you opened by hand, that may be a question asked in plain text |
| `restarting` | The last session crashed; Claude Code restarts it within about 30 seconds |
| `stopped` | No session is there |
| `failed` | The worktree's folder is gone, so no session can run there |
| `finished`, `abandoned` | The plan's files are archived on the landing branch, whatever its sessions read. The worktree is still there |

The words are those of plan-skill's own `plan-worktree.sh status`, plus the last
two. `sessions` counts the live ones; several are normal, because a `claude --print`
run inside the worktree is listed like a session. A plan whose worktree was removed
is not listed.

It looks in every registered project and every folder in `session_dirs` ("Watch
extra session directories" below), so list each repository that holds plans there.
clu only reports: it does not answer, restart or stop a session.

What cannot be read is an error on stderr and exit status 1, never an empty list. If
`claude agents` fails, or `claude` or `git` is not on `PATH`, there is no list at all.
Nor is there one when clu's host database or `~/.config/clu/config.json` exists but
cannot be read, or when an entry of `session_dirs` is not an absolute path, because a
folder that is left out unnoticed could hold a plan; either file may be missing. If one repository cannot be read, the others are still listed.

### Login check — `clu sessions --notify`

Claude Code restarts a session that crashes, but a restart of the Mac ends them all
and nothing else tells you. `clu sessions --notify` makes one pass and sends one
message naming every unfinished plan that has no running session, with what to do
about each. It sends nothing when there are none. A LaunchAgent runs it once per
login; it has no interval, so nothing wakes the machine in between.

The channels are those of `~/.config/clu/config.json` alone, because the message is
about no single project; settings there that cannot be read are an error. Quiet hours,
a channel's `kinds` filter and `enabled: false` apply: a message they hold back is
reported at once as not sent, with the reason. The kind is `plan_without_session`.

Install it from your clone:

```bash
sed "s|/Users/YOU|$HOME|g" examples/clu.sessions.plist \
  > ~/Library/LaunchAgents/com.clu.sessions.plist
plutil -lint ~/Library/LaunchAgents/com.clu.sessions.plist
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.sessions.plist
```

The bootstrap also runs it once, at once. To run it again by hand and see the result:

```bash
launchctl kickstart gui/$UID/com.clu.sessions
launchctl print gui/$UID/com.clu.sessions | grep -E 'state|last exit code'
cat /tmp/clu-sessions.out /tmp/clu-sessions.err
```

`PATH` in the plist has to name the folders that hold `claude` and `git`; compare it
with `which claude git`. Remove the check with:

```bash
launchctl bootout gui/$UID/com.clu.sessions
rm ~/Library/LaunchAgents/com.clu.sessions.plist
```

- It waits at most twice, for 60 seconds each: when a plan reads `restarting`, and when
  every channel failed to send. After each wait it looks again, so the message names
  only plans that still have no session, and there may be none left to send. If the
  second attempt fails too, the message goes to `/tmp/clu-sessions.err` and the exit
  status is 1. It does not wait when no channel would take the message.
- A plan that starts `restarting` only during a wait is not in the message, because it
  may still come back. `/tmp/clu-sessions.out` says that it was left out.
- An iMessage counts as sent once `osascript` was started; whether Messages took it
  shows only in `~/.config/clu/imessage.log`.
- It keeps no state, so a plan you leave alone is named again at the next login.
- A session that stops for another reason while the Mac stays on is not reported. You
  see it in `clu sessions`, in the bare `/plan` list, or at the next login.
- For a plan that runs in Orca the message says only to open its workspace, because
  Orca restores its own sessions and may not have started yet when the check runs. A
  `resume` then could put two sessions on one plan.

## Serving the dashboard on the web — `clu serve`

`clu top` renders in a terminal; `clu serve` self-hosts the same worker data as
a web page, so you can watch the fleet from a browser — or, with `--lan`, from
your phone. Read-only, always: there are no kill / release / answer controls
over HTTP.

```bash
clu serve                       # localhost only: http://127.0.0.1:8787/
clu serve --port 9000           # pick a port
clu serve --project .           # scope to one project's plans
clu serve --no-transcript       # metrics only — omit command / SAYING / writes
```

`GET /` serves the dashboard (the same Tron view as `clu top`, with split /
strip / phone geometries; `↑↓`/`jk` select, `w` cycles geometry); the page polls
`GET /api/workers` every ~1.5s for the live rows. Ctrl-C stops it.

It renders the **same rows as `clu top`** — workers, blocked plans, and non-clu
sessions (a cyan `SESS` badge; configured via `session_dirs`, below). Selecting
a row opens a detail pane with a scrolling **activity feed**: every assistant
line, Bash command, file write, and command result, tailed incrementally from
that session's transcript. The feed also decodes **`Agent` / `Task` spawns** into
their own `agent` events — so when a session runs `/code-review` or fans out
subagents, you see each spawn (its subagent type) live as it happens. Sessions
feed by session id, so clicking your own interactive session streams it too.

### Reaching it from your phone — `clu serve --lan`

One switch turns on the whole security layer at once — there is no half-secured
middle state:

```bash
clu serve --lan
# clu serve → https://192.168.1.50:8787/login?token=<auto-generated>
#   open that URL once; it sets a read-only session cookie.
#   ⚠ reachable on your LAN at 192.168.1.50 — anyone on this network with the token can view worker activity.
```

`--lan`:
- **binds one auto-detected LAN IP** (never `0.0.0.0`; `--host` overrides),
- **requires a token** — an auto-generated `secrets.token_urlsafe(32)`, cached
  `0600` at `~/.config/clu/serve_token` and reused across runs,
- **serves HTTPS** via a self-signed cert minted with the system `openssl` (SAN
  = bind IP + `localhost`, cached `0600`). Your browser warns that the CA is
  untrusted — expected for a self-signed cert; accept it once,
- **enforces a Host-header allowlist** — the primary defense against
  DNS-rebinding (a malicious page in your phone's browser pointing its hostname
  at the server's LAN IP). A cross-origin `Host` gets `421`.

Open the printed `…/login?token=…` URL once. It sets an `HttpOnly;
SameSite=Strict; Secure` cookie, after which the dashboard loads normally;
`Authorization: Bearer <token>` works too (for scripted clients). The token is
the only secret — anyone on your LAN who has it can view worker activity (never
control it).

TLS flags:
- `--cert FILE --key FILE` — use your own PEM pair instead of the auto
  self-signed cert.
- `--http` — serve plaintext on the LAN bind (loud warning; token + transcript
  travel unencrypted, sniffable on shared Wi-Fi). Conflicts with `--cert/--key`.

A non-loopback `--host` (e.g. a fixed LAN IP) is treated exactly like `--lan`:
it requires a token and defaults to HTTPS. clu refuses to expose a non-loopback
bind without a token.

> **Heads-up:** backgrounding `clu serve --lan > serve.log` writes the login URL
> — token included — into that log file. The token is long-lived; treat the log
> like the token file (or read the token from `~/.config/clu/serve_token`).

## Talking to a running worker — the live console

`clu top` and `clu serve` show you what a worker is *doing*. The **live
console** (#100) is the one path that goes the other way: an ordinary Claude
Code session you keep open and use to ask a running worker two things —
"what are you working on?" and "stop." Everything else about clu's operator
surfaces is one-directional.

It is entirely optional, installs nothing, and touches no `settings.json`.
The full procedure — finding the worker, disambiguating a collided name, the
status round-trip, the stop, and what a console must never send — lives in
the `/clu-monitor` skill under "Live console", because it is a procedure a
Claude session executes rather than a command you type. What follows is the
operator's side.

**Prerequisites (all three, all operator-owned):** the dispatch command
carries `--name {worker_name}`, `--allowedTools` carries
`SendMessage,ListAgents`, and `~/.config/clu/worker-settings.json` sets
`"crossSessionInbound": "accept"`. See "Reachable workers" under Hardened
worker dispatch below — in particular the note that an existing install does
**not** get the `crossSessionInbound` key automatically, and that without it
messages are silently dropped after five minutes.

**Run it:**

```bash
cd /path/to/project      # the repo the plan belongs to
claude                   # an ordinary interactive session, not a subagent
```

then, in that session:

```
/clu-monitor  ask my worker for status
/clu-monitor  tell my worker to stop
```

**The console must be a top-level session.** `ListAgents` is not exposed to
subagents, and a subagent's `SendMessage` goes out under its parent's address
with the reply landing in the parent. Delegating the console to a Task
subagent does not work; run it yourself.

**A stop is confirmed in state, not in the chat.** The worker commits its WIP
on the worktree branch, calls `clu block --type blocked_operator_stop`, and
exits; the plan pauses. Read the ack back:

```bash
clu blockers list --project . --plan <slug>               # find the id (q-N)
clu blockers show --project . --plan <slug> <blocker-id>  # prints `type:`
```

`clu blockers list` does not print the type, so an operator stop looks like an
ordinary block there — use `list` for the id and `show` for the confirmation.
Then send your redirect the durable way, as the blocker answer, which reaches
the next cold worker through `clu prior-blocker`:

```bash
clu answer --project . --plan <slug> --blocker <q-N> "<the redirect>"
```

**What the console is not.** It is not a way to change a phase's scope, skip a
gate, or complete work — the worker is contractually told to refuse all three
on a message's say-so, and a message carries no token, so it can reach no
callback at all (`contract.md` § "Cross-session messages are not callbacks").
It is not durable: a message reaches one disposable worker context and leaves
no record, so anything you want on the record goes through a blocker. And it
is not a substitute for state — a status reply is what the worker *believes*
about itself; when it disagrees with `clu top`, state wins.

**Troubleshooting:**

| Symptom | Likely cause |
|---|---|
| The name never appears in `ListAgents` | `dispatch.command` has no `{worker_name}` placeholder, or no worker is running (check `clu top` first). |
| Listed, but never answers | `crossSessionInbound` missing from `worker-settings.json` (message dropped after `dialogExpiry`), or `SendMessage` missing from `--allowedTools` (it received the message but cannot reply). |
| Two rows under one name | Expected. Every re-dispatch of the same plan+phase renders the identical name, and cwd cannot break the tie because it is the same worktree. `/clu-monitor` refuses to guess; read state instead. |
| Sent a stop, no blocker appears | The message did not land, or the worker is wedged. Treat it as a wedge — `clu top`, then `clu release-claim` / `clu force-complete` — not as a reason to send a second message. |

## Verify your install — `clu demo`

Before you point clu at a real plan, confirm the whole pipeline works end to
end with one command:

```bash
clu demo
```

This stands up a synthetic fleet — four throwaway `demo-*` plans, one per
worker personality — and runs each through clu's **real** init → tick → claim →
transcript pipeline. No real LLM, no token cost, fully deterministic. In a
second terminal, watch them light up:

```bash
clu top          # or: clu serve  (clu demo --serve does this for you)
```

You'll see four live rows:

| Plan | What it does |
|---|---|
| `demo-busy` | works continuously — a live `*` command, fresh ACT |
| `demo-idle` | works briefly, then goes quiet — ACT climbs while HB stays fresh |
| `demo-block` | opens a blocker (answerable with `clu answer`) and exits |
| `demo-dead` | exits mid-work — flagged **dead** by PID-liveness detection |

If those four render, your install is healthy: dispatch, claiming, transcript
location, the dashboard, heartbeats, blockers, and dead-worker detection all
work. (The blocked and dead rows are the point — they prove the failure paths
surface, not just the happy path.)

**Teardown is guaranteed.** Press Ctrl-C and the demo kills every worker,
unregisters every `demo-*` plan, and removes its scratch tree under
`~/.config/clu/demo`. The demo never notifies — it can't reach your phone even
though it exercises the `block` path.

If a `clu demo` was ever hard-killed before its teardown ran, leftovers are
caught two ways:

```bash
clu demo down    # remove any orphaned demo-* state and exit
clu doctor       # reports leftover demo plans (and points you at `clu demo down`)
```

`clu doctor` stays read-only: it reports leftover demo state but never
unregisters — `clu demo down` is the cleanup.

## First plan walkthrough

A clean end-to-end against a real project.

1. **Write the master plan.** Under `<project>/plans/<slug>.md`, include
   a `## Sessions index` table per the `/plan` convention. Each row's
   `Plan file` cell points to a sub-plan markdown beside it.

   ```markdown
   # demo-feature

   ## Sessions index

   | Session | Plan file | Scope | Effort |
   |---|---|---|---|
   | Design | `demo-feature-design.md` | Decide approach | 30m |
   | Implement | `demo-feature-impl.md` | Write the thing | 1h |
   ```

2. **Write each sub-plan.** A sub-plan tells one worker exactly what to
   produce. Keep it narrow — a phase that ships in 30 minutes is the
   target. Reference the project's CLAUDE.md so the worker inherits
   house style.

3. **Init + register.**

   ```bash
   clu init --project ~/projects/demo --plan demo-feature
   clu list                                  # confirms registration
   ```

   `clu init` creates the plan's rows in `plans/.orchestrator/clu.db` and
   registers it in the host database (`~/.config/clu/clu.db`) so the tick
   driver picks it up.

   Three optional knobs let you override the per-plan defaults at init time:

   | Flag | Default | What it controls |
   |---|---|---|
   | `--lease-ttl-minutes N` | 60 | How long a worker claim is valid before `lease_expired` fires |
   | `--stalled-heartbeat-minutes N` | derived: `max(15, lease_ttl//2)` (= 30 at the 60-min default) | Threshold for `phase_stalled` (suppressed when no heartbeat received yet — see stall guard below) |
   | `--max-attempts-per-phase N` | 3 | How many times a phase may retry before the plan halts on `max_attempts_exhausted` |

   All three accept positive integers only; `≤0` is rejected at parse time.

4. **First tick.** Either wait 5 minutes for launchd, or fire it
   manually:

   ```bash
   clu tick --project ~/projects/demo --plan demo-feature
   ```

   The supervisor claims the first phase, writes `phase_started`, and
   `dispatch.dispatch_for_tick` Popens the worker. Watch:

   ```bash
   tail -f ~/projects/demo/plans/.orchestrator/logs/*.log
   clu status --project ~/projects/demo --plan demo-feature
   ```

5. **First blocker round-trip.** When a worker calls `clu block`, the
   supervisor sends an iMessage with `❓ <slug>/q-1 …` plus numbered
   options. Reply on your phone:

   - `2` — bare digit, accepted when this plan has the only open
     blocker on the host.
   - `demo-feature 2` — slug-prefixed, required when multiple plans
     have open blockers.

   The inbound poller routes the reply through `clu answer`, the next
   tick consumes the blocker, the tick after that re-dispatches the
   phase with the answer in state.

## Plan queue

Once a project has at least one registered plan, the operator can queue
follow-up plans for clu to `init` automatically as the chain drains.
Storage is the `queue` / `queue_history` tables in
`<project>/<plan_dir>/.orchestrator/clu.db`; one queue per project (not per
plan).

```bash
clu queue add my-next-plan          # append at tail
clu queue add fix-bug-7 --front     # insert at head
clu queue add a b c                 # multi-arg: all-or-nothing batch
clu queue                           # bare → list (default subcommand)
clu queue list                      # same
clu queue remove old-plan           # drop a pending slug (→ history)
```

`clu queue add` accepts one or more slugs. Multi-arg adds are atomic from
cron's POV — clu validates every slug (regex, within-batch dupes,
plan-file existence, pre-existing pending duplicates) before mutating;
any failure rejects the whole batch with the queue unchanged. Output
prints one `queued at position N` line per slug in argument order,
followed by `queued <N> plans` when N > 1. `--front` with multi-arg
inserts in argument order at the head (`a b c --front` →
`[a, b, c, ...existing]`, NOT reversed).

`clu queue list` shows pending entries as a table; when any plan
registered to this project has an active claim (i.e. was popped and is
currently running or stalled), a one-line footer surfaces it after the
table:

```
$ clu queue list
POS  SLUG  STATUS  NOTE
1    bar   queued  plans/bar.md

In flight: foo (dispatched 14:32:05 UTC, lease until 15:02:05 UTC)
```

Sorted by `started_at` ascending if multiple. Omitted cleanly when no
in-flight plans. The footer derives from the registry, not from
`queue_history`.

The supervisor's post-loop step in `clu tick-all` walks every distinct
project_root and pops at most one entry per tick into a fresh `clu
init`-equivalent. Bare `clu` (the fleet view) prints a one-line footer
when any project has pending queue work; hidden when every queue is
empty.

### Bootstrap

`clu queue add` requires the project to be known to the host registry.
Run `clu init --project P --plan <something>` at least once for the
project before queuing. Without it, `queue add` refuses:

```
error: project /Users/.../foo has no registered plans;
run `clu init --project /Users/.../foo --plan <slug>` first
```

The bootstrap rule exists so an operator who points `clu queue add` at
a stray directory can't silently create a database in an unintended
project.

### Multi-host queues

The queue is **per project, per host**. If you run clu against the same
git-synced project from two Macs, each Mac has its own
`.orchestrator/clu.db`. clu does **not** attempt any cross-host merge.

`.orchestrator/` should not be committed, and the database must never live
on a network filesystem (iCloud Drive, Dropbox, NFS/SMB): WAL needs shared
memory the mount cannot provide, and clu refuses to run rather than silently
dropping to a rollback journal.

**Recommendation: pick one Mac as the cron host and only enqueue from
that one.** Other Macs can still run `clu status` / `clu queue list`
read-only against the local copy, but `queue add` and `queue remove`
should be limited to the cron host to avoid two queues that diverge.

This is a deliberate design choice — the queue is a small,
operator-facing list of intentions, not a synced data structure. If the
cron host's queue is the source of truth, the worst-case multi-machine
failure mode is "the other Mac's queue is stale," not "two ticks
dispatched the same plan twice."

### There is no auto-repair (and nothing to enable)

Older clu could dispatch a headless Claude worker to repair a corrupt
`queue.json`, gated on `dispatch.repair_command`. That whole subsystem is
gone: the queue is rows in a transactional database, so the failure it
repaired — a JSON file interrupted mid-write — cannot happen. A pop either
committed or it did not.

`dispatch.repair_command` left in an `.orchestrator.json` is parsed, ignored,
and reported once on stderr at config load. Remove it.

What you get instead: a project database that genuinely cannot be read
(corrupt, or written by a newer clu) makes `tick-all` skip THAT project with
a stderr note and keep walking the fleet, and makes the operator CLI
(`clu queue add/list/remove`) refuse loudly with the error naming the
database path. Recovery is a restore from backup — see "Backing up the
databases" below — not a worker.

## Hardened worker dispatch

clu workers are headless Claude Code sessions launched by
`dispatch.command`. The easy template — `--permission-mode
bypassPermissions` or `--dangerously-skip-permissions` — gives every
worker unrestricted host access. The hardened recipe replaces that with
a layered model (GH #90):

- **The OS sandbox is the boundary.** Claude Code's native Seatbelt
  sandbox confines worker subprocesses to the working tree + temp dirs
  and the allowed network domains. Permission allowlists alone are
  friction, not a boundary — field consensus (CVE-2025-66032 family,
  Flatt Security's bypass write-ups) is that prefix matching can be
  escaped by a determined payload; the sandbox can't.
- **The allowlist is friction.** `--permission-mode dontAsk` denies
  anything not explicitly allowed, which keeps an off-script worker
  from even reaching the sandbox wall in the common case.
- **`clu block` is the escape hatch.** A denied tool call returns a
  denial message to the worker and the session continues (verified
  empirically, claude 2.1.170, 2026-06-10). A worker that genuinely
  needs a denied tool raises a blocker instead of wedging — the
  operator answers by iMessage like any other blocker.

### The recipe

```
claude --print --name {worker_name} --model claude-fable-5 --permission-mode dontAsk \
  --settings /Users/<you>/.config/clu/worker-settings.json \
  --allowedTools "Bash(clu *),Bash(git *),Bash(python3 *),Bash(gh *),Bash(command -v *),Edit,Write,TodoWrite,Task,Skill,SendMessage,ListAgents" \
  --max-budget-usd 20.00 '/clu-phase {plan_slug} {phase_id} {token} {state_file}'
```

Three deployment requirements, all empirical (2026-06-10):

- **`--allowedTools` MUST be one comma-joined argument.** The flag is
  variadic — split across multiple arguments it eats the following
  prompt argument and the worker never receives `/clu-phase`.
- **The `--settings` path MUST be absolute.** `~` is not reliably
  expanded inside the `shell=True` dispatch line when quoted.
- **`dispatch.path` MUST include clu's bin dir** (see
  `examples/hardened.orchestrator.json`). Cron dispatch inherits the
  LaunchAgent's minimal PATH; without the override, the worker's `clu`
  calls exit 127 and the worker falls back to the absolute path —
  which silently defeats the `excludedCommands: ["clu *"]` sandbox
  exemption (the pattern prefix-matches the literal command text, so
  `/Users/<you>/.local/bin/clu …` runs *inside* the sandbox, and any
  callback that writes outside the working tree — canonical-root state
  for worktree plans, the `~/.config/clu` inbox — dies with
  `Operation not permitted`). Caught by the live denial smoke; the
  blocker landed only because that scratch project's state file sat
  under the sandbox-writable cwd.

**Version floor: claude ≥ 2.1.170.** Some 2.1.11x builds deny `$VAR`
expansion inside allowlisted Bash calls (anthropics/claude-code#51001),
which breaks the worker contract's env-var plumbing.

### What the worker settings carry

`clu init` writes `~/.config/clu/worker-settings.json` from a bundled
template when the file is absent (never overwrites — the file is yours
to tune). Content:

```json
{
  "crossSessionInbound": "accept",
  "sandbox": {
    "enabled": true,
    "failIfUnavailable": true,
    "allowUnsandboxedCommands": false,
    "excludedCommands": ["clu *"],
    "network": {
      "allowedDomains": ["github.com", "api.github.com"]
    }
  }
}
```

Fail-closed by design: if the sandbox can't start, the worker doesn't
run (`failIfUnavailable`), and nothing may opt out per-command
(`allowUnsandboxedCommands: false`). `clu` itself runs **outside** the
sandbox via `excludedCommands` — callbacks write state at the canonical
project root and `clu block` spawns `osascript`, both outside the
worktree+tmp cage. clu is the operator's own token-validated CLI;
exempting it keeps every callback working with zero clu changes and
means no `filesystem.allowWrite` entries are needed. Worktree workers'
writes to the canonical shared `.git` are auto-granted by the sandbox
(code.claude.com/docs/en/sandboxing), so per-plan worktrees need no
extra entries either.

**The activity hook rides in this file too.** For `tool_stuck` coverage
(#91), add the PreToolUse/PostToolUse block from the clu-phase SKILL.md
to `worker-settings.json` alongside `sandbox` — hooks load from any
settings source, including `--settings` (probe-verified on claude
2.1.170). Use the `clu activity --start-bash / --end-bash` command form
here, not `python3 -m end_of_line.activity_hook`: this file is
machine-global, and the module form only resolves when the worker's cwd
carries the package source, while `clu` rides `dispatch.path` in every
project. The dispatcher injects `CLU_PLAN/PHASE/TOKEN/PROJECT` into the
worker env at Popen time, so the hook's `[ -n "$CLU_TOKEN" ]` guard
opens exactly for clu-dispatched sessions and short-circuits everywhere
else.

**Know the recipe's one coverage limit before you debug around it: the
marker is cleared only when the Bash command SUCCEEDS.** `PostToolUse`
does not fire for a command that exits nonzero, and `PostToolUseFailure`
does not fire at all (probed with all three events registered on claude
2.1.238), so a failing test run, a failing build, or a `grep` that
matches nothing leaves `active_tool_started_at` stamped until the next
Bash call overwrites it. There is no event to add that would close this,
and adding one is the wrong instinct — what makes it harmless is that the
supervisor stops believing a marker older than
`stuck_tool_threshold_seconds` (default 300s), the same window
`tool_stuck` uses. Past that age the idle watchdog resumes sampling.
Setting `stuck_tool_threshold_seconds` to 0 disables `tool_stuck`
detection only — the marker's age bound falls back to 300s (the same
value the default would have given it) rather than disappearing, so
turning one watchdog off cannot silently deafen the other.

### The allowlist, entry by entry

| Entry | Why the worker needs it |
|---|---|
| `Bash(clu *)` | The worker contract itself: `heartbeat-daemon`, `complete` / `block`, `verify` / `attest`, `prior-blocker`. |
| `Bash(git *)` | Phase commits in the worktree + SHA capture for `clu complete --commit`. |
| `Bash(python3 *)` | The test suite (`python3 -m unittest …`) and stdlib one-liners. |
| `Bash(gh *)` | Best-effort issue references; already optional per the `/clu-phase` skill. |
| `Bash(command -v *)` | Resolving absolute tool paths under the minimal worker PATH. |
| `Edit`, `Write` | File edits. Bare (unscoped) — see residual gaps below. |
| `TodoWrite` | Worker self-tracking across a long phase. Inert on Opus 4.8 / Sonnet 5 / Fable 5 / Mythos 5 and newer unless `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` reaches the worker (see "Task-list mode" above). |
| `Task` | Review/search subagents (`/code-review` fan-out). |
| `Skill` | `/clu-phase` itself, plus `/code-review` and friends. |
| `SendMessage`, `ListAgents` | Answering the operator's live console (#100) — the worker needs the tool to *reply*; receiving needs no grant. Omit both and the worker is still reachable, it just cannot answer. See "Reachable workers" below. |

A per-project test command beyond `python3` needs its own entry — e.g.
a project verified by `xcodebuild` adds `Bash(xcodebuild *)` to its
copy of the dispatch command.

**A hook that rewrites commands needs its rewritten forms allowed too.**
Claude Code matches permission rules against the command a `PreToolUse` hook
returns, not the one the worker wrote. RTK's hook turns `git status` into
`rtk git status`, which `Bash(git *)` does not match, so a `dontAsk` worker is
denied `git status`, `git diff`, and `git commit` although the allowlist
appears to grant them. `ls`, `cat`, `grep`, `find`, and `wc` are lost the same
way: Claude Code runs them without an entry only under their own names. If RTK
is registered in any settings file the worker loads, including your own
`~/.claude/settings.json`, add these to `--allowedTools`:

```
Bash(rtk git *),Bash(rtk gh *),Bash(rtk ls *),Bash(rtk read *),Bash(rtk grep *),Bash(rtk find *),Bash(rtk wc *)
```

`cat` becomes `rtk read`, hence that entry. Keep the original entries: RTK
leaves some commands alone (`git mv`, for example), and those still match under
their own names. Any other command you allow may need an `rtk` form as well,
such as `Bash(rtk basedpyright *)` in this repo. `clu doctor` prints the ones
your allowlist is missing.

### Reachable workers — `--name`, the message allowlist, and `crossSessionInbound`

Three of the pieces above exist for one feature: making a running worker
reachable from an operator's live console (#100, procedure under "Talking to
a running worker" above). They are listed here because they widen the
hardened worker's attack surface and the operator authorized that widening
deliberately.

| Piece | Where | What it does |
|---|---|---|
| `--name {worker_name}` | `dispatch.command` | clu renders it as `clu-<plan_slug>-<phase_id>`, the address `ListAgents` resolves. Opt-in exactly like `{session_id}`: a command without the placeholder renders byte-identically to before and its workers are simply unaddressable. |
| `SendMessage,ListAgents` | `--allowedTools` | Lets the worker **reply**. Delivery into the worker needs no tool grant. |
| `"crossSessionInbound": "accept"` | `worker-settings.json` | Lets a headless `--print` worker take delivery without an approval dialog it cannot render. |

**Unset `crossSessionInbound` fails silently, which is the part worth
knowing.** A worker with a name and the tools but no `accept` is listed and
addressable, and a message to it is held for `dialogExpiry` (five minutes by
default) and then **dropped**. Nothing tells the sender, nothing tells the
worker, and no event is written. "Listed but never answers" is the symptom.

**Existing installs do not get this key automatically.** `clu init` writes
`~/.config/clu/worker-settings.json` from the bundled template only when the
file is **absent** — it never overwrites, deliberately, because an existing
file is operator intent (#90). So the template's `crossSessionInbound` reaches
new installs only. On a machine that already had the file, add the key by
hand at the top level:

```bash
python3 -c "import json,pathlib;p=pathlib.Path.home()/'.config/clu/worker-settings.json';d=json.loads(p.read_text());print(d.get('crossSessionInbound','MISSING'))"
```

`MISSING` means every message to your workers is being dropped after five
minutes. Merge the key in rather than replacing the file — a live
`worker-settings.json` usually carries the activity hooks described above,
which the bundled template does not.

**The security posture, stated plainly.** Accepting unattended inbound into a
session that already holds broad `Bash` / `git` / `gh` / `Edit` / `Write`
grants is a real widening, and it was signed off on these terms:

- **Same-uid only.** Claude Code binds the inbox socket under
  `/tmp/cc-socks/<pid>.sock` with the directory `0700` and the socket `0600`,
  so only processes running as the operator can post — the same boundary that
  already protects the token file, `~/.config/clu`, and the state databases.
- **Advice into context, never permission.** An inbound message cannot approve
  a permission prompt, cannot change config, and any command text in it
  arrives as inert text. The worker keeps exactly the tools, sandbox, and
  `CLU_TOKEN` it was dispatched with, and a message carries no `--token`, so
  it can reach no callback (`contract.md` § "Cross-session messages are not
  callbacks").
- **The residual risk is bounded prompt injection**, not escalation: a
  same-uid process could try to steer a worker *within* its existing grants
  (coax a premature `clu complete`, say). The mitigation is the worker
  contract — `/clu-phase` tells the worker to refuse to complete, to change
  scope, or to edit outside its shard on a message's say-so — not a
  cryptographic one.

To decline the feature, leave the placeholder and the two tools out of your
`dispatch.command`. The rest of the hardened recipe is unaffected.

### Denials in practice

Under `dontAsk` in `--print` mode, a denied tool call does NOT wedge
the session: the worker sees the denial text, keeps its context, and
later allowed calls still run. The `/clu-phase` contract tells workers
to treat a denial that blocks the phase as a `clu block` trigger, so
the failure mode is a focused iMessage question, not a silent
lease-expiry.

Off-allowlist commands are not always refused outright: a command the
sandbox can contain may execute *inside* it and fail at the boundary
instead (live smoke: `curl https://example.com` ran and exited 56 on
the network block rather than being denied). Same net containment —
the allowlist gates what reaches the host unsandboxed; the sandbox is
the wall.

### Guard rails

- `clu doctor` warns when `dispatch.command` carries `bypassPermissions`
  or `--dangerously-skip-permissions`, and points back here. Quiet when
  clean. (`dispatch.repair_command` is deliberately NOT checked — it is
  parsed but inert, and warning about a permission flag in a command clu
  will never run would point the operator at a setting that does nothing.)
- `clu doctor` also warns when RTK's hook would rewrite an allowed command into
  a form no rule matches, and prints the entries to add. It never runs a hook:
  it asks `rtk rewrite` about one sample command per `Bash(...)` rule, plus the
  read-only commands above. Silence is therefore not proof for every argument.
  RTK rewrites `python3 -m pytest` to `rtk pytest`, for example, but leaves the
  bare `python3` sample alone. The `rtk` it asks is the one on your own PATH,
  never one found through `dispatch.path`; if workers find another version
  there, its rewrites may differ. It says nothing about rewriting hooks other than
  RTK's, or about hooks registered only in managed settings or a plugin.
- `{plan_slug}` in `dispatch.command` is load-bearing beyond the worker
  prompt: the supervisor's PID-reuse liveness checks
  (`claim_worker_alive`, the orphan reaper) match a claim's plan slug
  against the live process command line. `clu doctor` warns when the
  rendered command can't surface the slug as a bounded token — missing
  entirely, or embedded without delimiters (`x{plan_slug}y`).
- `clu init` materializes the settings template (above) and prints the
  hardened-command hint when the file is absent.
- **Migration ordering:** install the daemon-era `/clu-phase` skill
  (`clu install-skill`) BEFORE swapping `dispatch.command` to the
  hardened recipe. The pre-daemon skill arms heartbeats with a
  background bash compound that scoped permissions deny (#90 spike
  Test B), so an old-skill worker dispatched under the new command
  runs heartbeat-less until lease expiry. `clu doctor`'s skill-drift
  check flags the stale install.

### Residual gaps (v1, documented not fixed)

- **Bare `Edit` / `Write`.** Path-scoped `Write(...)` rules silently
  fail under `dontAsk` (anthropics/claude-code#52962), and the sandbox
  does not govern Claude's file tools — so file edits are allowed
  everywhere the process can write. The sandbox still confines what
  worker *subprocesses* can touch.
- **Per-project tools.** The recipe's Bash allowlist covers the clu
  contract; anything project-specific (simulators, builders) is the
  operator's addition, with its own sandbox implications unverified.

## Shipping into a gated repo — `clu ship --approved`

If your machine runs a commit hook that gates code review — a
`pre-commit` / `pre-merge-commit` that refuses commits it hasn't
reviewed — then `clu ship --direct` will be refused at the merge into
main, because a `--no-ff` merge creates a commit and the hook sees it.
Nothing is wrong with the branch, the plan or the checkout; the gate is
asking a person.

### What a refusal looks like

```
$ clu ship --project . --plan my-plan --direct --yes
error: git merge 'clu/my-plan' → main was refused by this repo's
pre-merge-commit hook — a code-review gate, not a merge conflict. The
half-finished merge has been aborted; main and 'clu/my-plan' are both
untouched, so nothing was lost and nothing needs resolving.
the hook said:
  BLOCKED: ...
to let this merge through, either record a code review in this worktree,
or — if you approve skipping review here — arm the gate's own single-use
marker at main's current tip:
  gitdir=$(git -C /path/to/repo rev-parse --absolute-git-dir); ...
  then re-run `clu ship --plan my-plan --direct --yes`.
... To have clu arm that same marker for you instead, at the same sha and
for this one merge, re-run `clu ship --plan my-plan --direct --yes
--approved`.
$ echo $?
12
```

Exit 12 is `REVIEW_GATE_REFUSED` — distinct from a generic failure, so a
script can tell "go review this" from "something broke". Three things
are already true by the time you see it:

- The half-finished merge has been aborted. `MERGE_HEAD` is gone and the
  canonical checkout is clean, so the next ship of an *unrelated* plan
  isn't blocked by leftovers.
- The message names the remedy, including the exact command to re-run.
- In a `--all-done` batch, the run **stops** rather than attempting the
  plans behind it. The gate refuses the operator, not the plan; reporting
  the rest as failures would bury the one thing to fix.

### Approving one merge in advance

```
clu ship --project . --plan my-plan --direct --yes --approved
```

`--approved` is you saying yes before the gate asks. clu writes the
gate's **own** documented approval file — `<gitdir>/code-review-skip-once`
holding the sha HEAD is at — and then merges. It adds no `--no-verify`
and no hook-skipping switch to any git invocation: it performs the same
action you would perform by hand, at the moment you asked for it.

Four things are worth knowing before you use it:

- **You are approving, not disabling.** The flag is typed per ship. It is
  never inferred from config and never sticks to a later run.
- **The marker is armed after the checkout.** `clu ship` checks out main
  first, and the checkout is what moves HEAD; a marker naming any other
  sha is ignored in silence. Arming it by hand — the route the refusal
  message spells out — therefore means arming it at *main's* tip, not at
  the tip of whatever branch you happen to be standing on.
- **clu removes the marker again, unconditionally.** An FF-only merge
  moves HEAD without creating a commit, so no post-commit hook fires to
  retire the marker — clu's own cleanup is the only thing that removes
  it. Left behind, an unspent approval never expires and would approve
  whatever commits next at that sha.
- **A batch arms one approval per plan**, each at that plan's own sha. So
  `clu ship --all-done --yes --approved` authorises N merges, not one.
  Preview it first (drop `--yes`) — the preview names every plan and
  prints a `review: SKIPPED` line.

A gate refuses for more than one reason and the marker only opens some of
them. If the merge is refused *anyway* after `--approved`, the message
says the approval was written at the right sha and that this is a
different refusal — it does not send you back to `--approved`, because
re-running it would do the same thing again. Read the hook's own words in
that message.

Direct mode only. In `as_pr` mode the merge happens server-side on
GitHub where no local hook runs, so there is nothing to approve;
`--approved` is refused with exit 8 (`INVALID_VALUE`), including when the
mode came from `dispatch.ship_mode` rather than a typed `--as-pr`.

**Auto-archive has no equivalent and deliberately so.** It runs from
cron with no operator present to approve in that moment. Two things keep
it safe instead. Its commit names only the plan files it moved, so it is
the smallest commit it can be and carries no source — if your gate
exempts plan documents, as some do, it passes without anything being
approved. And if your gate refuses it anyway, the archive rolls back and
tells you, rather than leaving a half-archived plan behind.

## Type-check gate — basedpyright (this repo)

Since #89 drained the repo to zero basedpyright errors, the type check
is a hard gate in the places below. Each pins or floats differently —
this is what runs where:

- **Clean-clone canary** (`scripts/canary.sh`, weekly LaunchAgent):
  builds a fresh venv from the `dev` extra, where basedpyright is an
  **exact pin** (`basedpyright==1.39.7` in `pyproject.toml`). The error
  set shifts across basedpyright releases, so a float would let an
  upstream release turn the canary red with no repo change. A non-zero
  exit fails the run outright (`fail basedpyright`), same as ruff and
  the suite.
- **Worker verify gate**: `.orchestrator.json` (local, untracked) sets
  `quality.verify_command` to
  `basedpyright && python3 -m unittest discover -s tests`, so every
  `clu verify` stamp — required before any `clu complete` — proves the
  tree type-checks AND the suite passes. The command runs with
  `shell=True` (same operator-trust model as `test_command`), so
  chained gates like this work. `clu verify` runs
  sandbox-exempt (via `sandbox.excludedCommands`), and the chained
  command runs as its child — outside the worker sandbox — so the
  gate holds inside hardened workers; `test_command` stays pure-suite
  for the merge gate. This uses whatever `basedpyright` is on the dispatch
  PATH — keep it matched to the pin (below).
- **Refresh workflow** (`.github/workflows/refresh-plan-skill.yml`): installs
  the `dev` extra like the canary, on Linux with Python 3.11, and changes main
  only when it passes.
- **Local development**: the recommended pipx install floats unless you
  match it by hand. After any pin bump:
  `pipx install basedpyright==1.39.7 --force`. Skew between local and
  pinned versions shows up as "passes locally, canary disagrees" —
  check `basedpyright --version` first when that happens.

Exit-code contract (pyright CLI): 0 = clean, 1 = type errors; warnings
alone exit 0. So bare `basedpyright` is a valid hard-gate command.

## Refreshing the plan-skill set

`/plan`, `/commit`, `/auto-review` and `/tdd` are copies, edited only in
[plan-skill](https://github.com/smabe/plan-skill). A push to its main starts
`.github/workflows/refresh-plan-skill.yml` here. It copies the new files and runs
ruff, basedpyright, the test suite, and a check of the wheel, which is built,
installed, and asked to install its skills.

- **Every check passes:** it commits the copy to main, and nobody has to do
  anything. Your own checkout is then behind, so pull before you push.
- **A check fails:** main stays as it is. The run is red, and a draft pull request
  from the branch `refresh-plan-skill` shows which check failed. Correct the skill
  in plan-skill, or clu on main. A push to plan-skill starts the next run; after a
  correction here, start it by hand. The first run that passes closes the pull
  request.
- **main moved while the checks ran:** they say nothing about the new main, so the
  run is red and the copy goes into a pull request that is not a draft. Start the
  workflow again, or merge it.

Only one such pull request is open at a time, and every run rebuilds its branch, so
a commit added to that branch is lost. A push to plan-skill that changes no
shipped file and no notice changes nothing here, and the commit recorded in
`end_of_line/skills_files.json` stays the last one clu took a file from.

### What it needs on GitHub

- **In plan-skill**, the Actions secret `CLU_REFRESH_TOKEN`: a fine-grained
  personal access token for the repository `smabe/end-of-line` alone, with the
  permission "Actions: Read and write" and nothing else. With it plan-skill can
  start workflows here, and also cancel, repeat or disable them, but not change
  code. It expires on the date chosen when it is made. From then on the workflow
  `notify clu` in plan-skill's Actions tab fails and says so; store a new token
  under the same name and re-run it.
- **Here**, Settings, Actions, General, Workflow permissions: "Allow GitHub
  Actions to create and approve pull requests". It is needed only when a check
  fails or main moved. Without it the run then pushes the branch and fails with a
  message that names this setting. A rule that protects main would have to let
  GitHub Actions push to it; there is none today. Start the
  workflow again after changing it; "Re-run failed jobs" is refused, because the
  stored result may be older than the branch.

### By hand

In this repository's Actions tab, "Refresh plan-skill" has a "Run workflow"
button. `commit` takes a certain commit of plan-skill's main instead of the
newest one; the next push there replaces it with the newest again.

Without GitHub, on a clean tree:

```bash
git -C ~/projects/plan-skill pull
python3 scripts/refresh_plan_skill.py ~/projects/plan-skill
git add end_of_line pyproject.toml         # the two checks below read what is staged
python3 -m unittest discover -s tests
python3 scripts/check_wheel.py             # needs the network
```

The script takes the files from the checkout's current commit, never from its
working tree, so edits that are not committed there stay out. `--commit` names
another one. The same commit always gives the same files. If the suite reports
a listed file that Git does not track, `.gitignore` matches its name: add that
one file with `git add -f`.

## Per-plan worktrees

By default, every plan in a project runs against the project's main
working tree — concurrent plans edit the same files. Pass `--worktree`
at init to put a plan in its own git worktree on its own branch, so
two plans in the same project can advance in parallel without
stomping each other's diffs.

### Init walkthrough

```bash
# Default: worktree at <project-parent>/<basename>-<slug>,
# branch clu/<slug>, forked from HEAD.
clu init --plan rearchitect-workouts --worktree

# Custom path and branch:
clu init --plan rearchitect-workouts \
    --worktree ~/scratch/wo-rearch \
    --branch abe/wo-rearch \
    --base-ref feature/wo-base
```

`clu init` prints the resolved fork SHA + symbolic ref to stderr so
you can confirm what you got. The persisted `state.worktree.base_ref`
is the **resolved SHA**, not the symbolic ref — freezes the fork
point unambiguously.

Refusals exit `WORKTREE_SETUP_FAILED` (rc 10):

- Project isn't a git repo (`--worktree` on a non-git project).
- Branch `clu/<slug>` (or `--branch`) already exists.
- Target path already exists.
- `--base-ref` isn't a resolvable commit.
- `git worktree add` succeeded but the state save failed — the
  worktree + branch are torn back down before clu reports failure.
  No orphan state.

### Conflict warning

Running `clu init --plan b` (no `--worktree`) in a project where
plan `a` is already active without a worktree prints a stderr hint
suggesting `--worktree`. Ignoring the hint is supported; clu's
`tick-all` will then emit `EVENT_WORKTREE_CONFLICT_WARNING` + a halt-
bypass iMessage naming the pair on the next tick after both plans
are active. The iMessage fires once per (project, pair) onset and
auto-clears when one side pauses, halts, finishes, or gets a
worktree.

### Recovery when the worktree dir is missing

If you `git worktree remove` a worktree (or run `git worktree prune`)
while the plan is paused or halted, the next dispatch detects the
missing dir and pauses the plan with `EVENT_WORKTREE_MISSING`. The
iMessage names the orphan path. Recovery:

```bash
# Option 1: restore the original worktree on disk
git worktree add /path/from/iMessage clu/<slug>
clu resume --plan <slug>

# Option 2: re-create the worktree using the state's recorded path/branch
clu worktree reattach --project P --plan <slug>
clu resume --plan <slug>

# Option 3: retrofit a worktree onto a plan that wasn't init'd with one
clu worktree attach --project P --plan <slug> [PATH] [--branch B] [--base-ref REF]
clu resume --plan <slug>
```

`reattach` re-runs `git worktree add` against the path + branch already
persisted in `state.worktree`; use it when the dir was deleted but
state still points at the right destination. `attach` is for the
inverse case — a plan that was init'd without `--worktree` and now
needs one (e.g. another plan is starting in the same project and you
want to avoid the conflict warning); both flow through the same
`_setup_worktree` helper as `clu init --worktree`, so the same
refusal/rollback rules apply.

### Archiving a plan

`clu archive --project P --plan S` is the standard post-ship step. It does
three things in one command:

1. **Worktree cleanup** — removes the clu-managed worktree + branch if the
   branch is fully reachable from origin; retains with a warning when ahead.
2. **Plan-file move** — `git mv plans/<slug>*.md plans/archive/<slug>/`
   (master + every sub-plan rename). Creates `plans/archive/<slug>/` if it
   doesn't exist. Skips silently when no plan files remain (e.g. manually
   moved in a prior run). Surfaces as `WORKTREE_SETUP_FAILED` if the file
   exists but `git mv` fails (e.g. not tracked, conflicts).
3. **Atomic commit** — commits the rename as `chore: archive <slug>` so
   `git status` is clean on exit. The operator never has to remember to
   commit the staged renames.

After archiving, run `clu unregister --all-archived` to prune the host
registry entry.

### Auto-archive on merge

When using per-plan worktrees, clu automates the post-ship cleanup step.
After you merge `clu/<slug>` to `main` and push, the next cron tick detects
that the branch is an ancestor of `origin/main` and automatically runs the
full archive sequence: worktree removal, branch deletion, plan-file move to
`plans/archive/<slug>/`, and registry entry pruned. The operator receives one
`plan_auto_archived` notification per cleanup.

**End-to-end flow:**

1. Worker finishes; `clu complete` fires `plan_done`; plan reaches `STATUS_DONE`.
2. (Multi-plan batches) `dry_merge_gate_rule` fires; clean result → proceed.
3. Operator: `git merge --no-ff clu/<slug> && git push`.
4. Next cron tick: `auto_archive_rule` detects merged branch, archives, emits
   `plan_auto_archived` notification.

No `clu archive` or `clu unregister` calls needed.

**Opt-out** — add to `.orchestrator.json`:

```json
{
  "auto_archive": false
}
```

With `auto_archive: false`, operators must run `clu archive --plan <slug>` and
`clu unregister --all-archived` manually, as before. Non-bool values (e.g.
`"yes"`, `1`) raise `ConfigError` at startup.

### Remote-branch cleanup (`keep_remote_branches`)

By default, both auto-archive and operator-driven `clu archive` also delete
`origin/<branch>` after the local worktree + branch are removed. GitHub's
"Automatically delete head branches" setting only fires on PR merges, so a
direct-mode ship leaves the feature branch stranded on the remote unless clu
deletes it. `clu ship --direct` skips the feature-branch push entirely for
the same reason — main carries the work, and the local branch is dropped by
archive a few seconds later.

Opt out (preserve worker branches on the remote, e.g. for external CI or
audit):

```json
{
  "keep_remote_branches": true
}
```

With `keep_remote_branches: true`, `clu ship --direct` pushes the feature
branch to origin, and archive cleanup leaves `origin/<branch>` in place.
The local cleanup (worktree dir + local branch ref) still fires either way.

Best-effort semantics: a remote delete that fails because the branch is
already gone (GitHub's auto-delete, another client, manual `git push --delete`)
is treated as success. Other failures (protected branch, hook rejection,
auth) are logged to stderr but never block the archive.

### Cleanup with `clu worktree gc`

```bash
# Dry-run list of done/halted plans with worktrees:
clu worktree gc --project /path/to/project

# Actually remove the worktree dirs (keeps the clu/<slug> branches):
clu worktree gc --project /path/to/project --confirm

# Also drop the clu/<slug> branches:
clu worktree gc --project /path/to/project --confirm --delete-branch

# Include archived plans (master plan file moved out of plan_dir):
clu worktree gc --project /path/to/project --include-archived --confirm
```

Each `git worktree remove --force` and `git branch -D` runs with a
30-second timeout — a hung git invocation can't block your terminal
indefinitely. Action-time re-checks each candidate's status, so a
`clu retry` that landed between the list pass and `--confirm` doesn't
lose its worktree.

`clu unregister --all-archived` also emits a stderr warning per ghost
entry whose state file still has a `worktree` record, naming the
orphan path. Recovery: `clu worktree gc --include-archived --confirm`.

## Multi-plan batches

When two or more plans touch overlapping code and run in parallel worktrees,
textual auto-merge may succeed while semantic conflicts slip through silently.
The batch integration gate catches these before the operator merges to main.

### Operator workflow

1. `clu init --project P --plan plan-a --worktree`  
   `clu init --project P --plan plan-b --worktree`

2. Tag both as a batch when queueing:

   ```
   clu queue add --project P --batch my-batch plan-a plan-b
   ```

   `--batch` must be a valid slug. Omitting it → gate never fires for those plans.

3. Workers drain to `done` on their own `clu/<slug>` branches. The dry-merge
   gate fires automatically on the next `clu tick-all` after the second plan
   completes:
   - **Clean** → `KIND_GATE_CLEAN` notification; operator merges branches to
     main and runs `clu archive` on each.
   - **Dirty** → `KIND_GATE_DIRTY` notification (bypasses quiet hours); follow-up
     plan files written to `plans/merge-resolve-<batch>-<ts>.md`. Operator reviews
     the conflict report, fixes, and queues the follow-up:
     ```
     clu queue add --project P merge-resolve-<batch>-<ts>
     ```

4. After all branches are green and merged to main, archive each plan:
   ```
   clu archive --project P --plan plan-a
   clu archive --project P --plan plan-b
   ```

### Re-running the gate manually

After pushing fixes to one or more branches, replay the check without waiting
for the next cron tick:

```
clu validate --project P --batch my-batch
```

Or for ad-hoc cross-branch validation outside of clu plans:

```
clu validate --project P --branches clu/plan-a,clu/plan-b
```

Flags:

| Flag | Default | Meaning |
|---|---|---|
| `--batch B` | — | Resolve DONE members from registry |
| `--branches a,b` | — | Override batch resolution; use exact branch names |
| `--no-suite` | false | Textual-merge only; skip `test_command` |
| `--base-ref REF` | `main` | Base ref to merge off |

Exit 0 = clean; exit 1 = dirty. Stdout reports outcome + conflict files.

`clu validate` does **not** mutate plan state and does **not** write
follow-up plans — it is read-only from clu's perspective. The cross-plan
rule owns those side effects.

> `clu integrate` is a stderr-warning deprecation alias for
> `clu validate`. Existing scripts keep working; new scripts should
> call `clu validate` or `clu ship --check` (which internally
> delegates to `cmd_validate`).

### `clu ship` — post-worker integration

After a worker reaches `STATUS_DONE`, run `clu ship` to land the work
on main and clean up:

```
clu ship --project P --plan X            # preview only
clu ship --project P --plan X --check    # validate only, no destructive steps
clu ship --project P --plan X --yes      # apply (mode from .orchestrator.json)
clu ship --project P --all-done --yes    # ship every DONE plan with an unmerged branch
clu ship --project P --plan X --direct --yes --approved   # gated repo: approve this one merge
```

Mode comes from `dispatch.ship_mode` in `.orchestrator.json` (default
`"direct"`); `--direct` and `--as-pr` flags override per invocation.

If a commit hook in your repo gates code review, a direct ship will be
refused at the merge and exits `12` (`REVIEW_GATE_REFUSED`) with the
remedy — see "Shipping into a gated repo — `clu ship --approved`" above
for what that looks like and how `--approved` lands it.

| Mode | What happens on `--yes` |
|---|---|
| `direct` | validate → checkout main → FF-first merge (merge-commit fallback) → push `origin main` (the feature branch is pushed only under `keep_remote_branches: true`) → trigger immediate tick |
| `as_pr`  | validate → push branch with `--set-upstream` → `gh pr create` → stamp `state.ship_pending`; cleanup runs when GitHub merges the PR and the next fetch bumps `origin/main` |

Pick `as_pr` when CI is not the local suite (iOS, heavyweight CI) or when
the operator wants asynchronous approval; `direct` otherwise.

**What "validates" means.** Validation has four outcomes: `clean`,
`textual_conflict`, `suite_failed`, and `merge_error` — the last meaning
the merge could not be evaluated at all (a bad ref, unrelated histories),
for which no merge-resolve follow-up plan is written, because there is no
conflict to resolve.

Do not describe or diagnose validation as a real merge in a throwaway
worktree; it is git plumbing (see "Configuring `test_command`" below),
and the old worktree shape is why a repo with a commit gate used to see
every batch reported as a conflict with zero conflicting files.

The supervisor's `ready_to_ship_rule` emits `KIND_READY_TO_SHIP` into
the inbox when DONE plans exist with unmerged branches; the body
contains the exact copy-paste command.

### Configuring `test_command`

Add `test_command` to `.orchestrator.json` to run the suite against the
merged tree after a clean textual merge:

```json
{
  "dispatch": { "command": "claude --print '{plan_slug}'" },
  "test_command": "python3 -m unittest discover -s tests"
}
```

**Setting `test_command` is what makes the check check anything out.**
Mergeability itself is answered with git plumbing (`merge-tree
--write-tree` chained through `commit-tree`) that touches no working
tree, creates no commit and fires no hook. A scratch worktree is
materialised only when there is a suite to run in it — at the final
merged commit, torn down in a `try/finally`.

When it is set, `test_command` runs with `shell=True` in that scratch
worktree. It inherits the subprocess environment — no venv activation,
no PATH manipulation. The operator owns the trust: whatever is in
`test_command` runs as the clu process user. Keep it to a single
test-runner invocation.

Absent or `null` → textual-merge-only mode, and no worktree at all
(still catches the literal conflict class from the canonical 2026-05-18
incident). `--no-suite` overrides it to textual-only even when
`test_command` is set.

### Worker Bash timeout ceiling (`dispatch.bash_max_timeout_ms`)

A dispatched `claude --print` worker runs its project gate as a
foreground Bash call. Claude Code's Bash tool caps command timeouts at
ten minutes out of the box (`BASH_MAX_TIMEOUT_MS`). That cap is the trap
behind the 2026-08-19 worker death (#106): a command that **overruns the
ceiling is moved to the background, not killed** — the worker gets back a
"moved to the background ... you will be notified when it completes"
result, believes it, and ends its turn to wait. Under `--print` there is
no next turn, so the work is left staged and uncommitted.

clu raises the ceiling for every phase worker by injecting
`BASH_MAX_TIMEOUT_MS` into the worker subprocess env (via
`build_worker_env`, the same route as the `CLU_*` claim vars — not a
`--settings` env block, whose delivery is unproven, #102). The value
comes from `dispatch.bash_max_timeout_ms`, default `1800000` (30 min):

```json
{
  "dispatch": {
    "command": "claude --print '{plan_slug}'",
    "bash_max_timeout_ms": 1800000
  }
}
```

Set the field against a **two-sided invariant: gate duration < ceiling <
lease TTL**.

- **Lower bound (the one that bites):** the ceiling must comfortably
  exceed the real gate, because an overrun backgrounds rather than
  failing loudly. clu's own gate runs ~90 s, so 30 min is deep headroom;
  a project with a heavier suite raises the field rather than reaching
  for a background wait.
- **Upper bound:** keep it under the phase's lease TTL (60 min by
  default) so the Bash timeout fires while the worker is still alive to
  re-run or `clu block` — not after the lease expires and the supervisor
  reaps a worker that was doing exactly what it was told.

An operator who already exports `BASH_MAX_TIMEOUT_MS` in the dispatch
environment wins: the injection uses `setdefault`, so clu never clobbers
a host tuning knob you set deliberately. Repair workers carry no claim
and get no ceiling — they don't run gates. Note this widens a watchdog:
the old 2-minute cap also bounded how long a single wedged command could
hold a worker. The supervisor's stuck-tool detector
(`stuck_tool_threshold_seconds`, 300 s) and `_emit_worker_idle` still
fire well before 30 min, but they *notify*; they don't kill. For the
5-to-30-minute window recovery is operator-in-the-loop.

### Worker death: detection, report, recovery (#104)

When a worker process dies mid-phase — signal, OOM, or the end-of-turn
wait above — its heartbeat daemon notices within ~120 s (a
cmdline-anchored liveness probe, so PID reuse can't fake a live worker)
and fires `clu notify-worker-dead`. That one token-validated callback
does three things in a single bounded lock window:

1. **Reports** the death — a default-visible `phase_worker_dead_reported`
   event, an inbox entry carrying the post-mortem log path, and an
   operator notification — so `clu watch` and your channels see it in two
   minutes instead of at the next tick (which, in the incident, was
   9.5 hours away).
2. **Classifies quota first.** If the worker log shows a quota limit, the
   daemon records the project pause and forgives the attempt (#94) before
   releasing — the operator gets the actionable `quota_paused`/`quota_stuck`
   ping instead of a generic death notice. This ordering is load-bearing:
   the release clears the claim that carries the log path, so classifying
   after it would silently drop the pause.
3. **Releases the claim** it just reported dead (token-validated), so the
   phase is **redispatchable**.

**The limit worth stating plainly:** releasing the claim makes the phase
redispatchable; it does not dispatch it. Something still has to run a
supervisor tick. If ticks themselves have stopped (the separate failure
#103 owns), the phase waits for the next one exactly as before — what
this closes is the gap where a dead worker's claim sat *un-released* until
a tick arrived to re-derive a death already on record. The daemon does
not reap the process group (its own `setsid` puts it outside that group,
and the worker PID is gone by definition); the supervisor's reap stays the
backstop for an orphaned heartbeat keeper.

## Setup: iMessage (macOS only)

Configure during `clu init` (interactive prompt on macOS) or directly in `.orchestrator.json`:

```json
"notify": {
  "channels": [
    {"kind": "imessage", "to": "you@example.com", "enabled": true}
  ],
  "quiet_hours": ["22:00", "08:00"]
}
```

`to` must be your iMessage self-chat handle (your own number or Apple ID email). clu
sends from your Mac to yourself; you answer from your phone.

Replies in the self-chat have `is_from_me = 1` in `chat.db` because the operator IS
the sender. The poller scopes to one chat (your self-chat) and accepts both
`is_from_me` values; clu's own outbound rows are skipped via an outbound-floor
tracker: a pending mark per send (`outbound_marks`), drained by the poller into a
per-chat floor (`outbound_floors`).

By default the inbound daemon auto-resolves your self-chat by joining
`chat → chat_handle_join → handle` for the unique iMessage chat where your handle is
the only participant. If you have multiple self-chat candidates (e.g. iCloud sync
resurrected a stale thread alongside the live one), the auto-resolver refuses with a
hint to set `self_chat_id` on the channel:

```json
{"kind": "imessage", "to": "you@example.com", "self_chat_id": "you@example.com"}
```

Run `clu doctor --project <path>` to see what gets resolved. The `Notify channels:`
section prints `self_chat=<id> (auto-resolved | override)` per iMessage channel, or
the `SelfChatLookupError` message when neither path succeeds.

Poller state lives in the host database (`$XDG_CONFIG_HOME/clu/clu.db`, default
`~/.config/clu/clu.db`):
- `inbound_state` — the `last_inbound_rowid` checkpoint
- `outbound_floors` — per-chat rowid floor below which nothing is ours to read
- `outbound_marks` — pending marks waiting for the poller to drain

**No host transaction is open while `chat.db` is being queried.** That shape is
deliberate: the marks now share ONE database with the registry, the inbox and
the monitor marker, so a write transaction held across N queries of Apple's
chat.db would block every other host writer for however long that takes.

Grant Full Disk Access to the pipx venv python so the inbound poller can open `chat.db`
(System Settings → Privacy & Security → Full Disk Access → add
`~/.local/pipx/venvs/end-of-line/bin/python3`).

Install the inbound LaunchAgent:

```bash
cp examples/clu.inbound.plist ~/Library/LaunchAgents/com.clu.inbound.plist
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.inbound.plist
```

Verify with `clu notify-test` after setup.

## Setup: Discord (any OS)

Discord works on macOS, Linux, and Windows — the only backend that doesn't require
platform-specific privileges.

**One-time Discord app setup:**

> Discord's official quick-start
> ([docs.discord.com/developers/getting-started](https://docs.discord.com/developers/getting-started))
> is written around slash commands and steers you toward the Installation page and the
> `applications.commands` scope. clu uses **bot DMs**, not slash commands — ignore that
> path and use the `bot`-scope OAuth2 flow below.

1. Go to `https://discord.com/developers/applications` → "New Application" → name it
   (e.g. "clu"). On the **General Information** page, copy the **Application ID** — this
   doubles as the bot's user ID (`bot_user_id`, needed by the inbound poller).
2. Under "Bot": click "Reset Token" and copy the **Bot Token**. You can't view it again
   without regenerating, so stash it in a password manager.
3. Enable **Message Content Intent** under "Privileged Gateway Intents". (Approval is
   only required once the bot is in 100+ servers; a personal one-server bot just toggles
   it on.) The inbound poller needs this to read your reply text.
4. Under "OAuth2 → URL Generator": scope = `bot` (only — **not** `applications.commands`),
   permissions = "Send Messages" (Text Permissions) + "View Channels" (General
   Permissions — this is Discord's renamed "Read Messages"). Nothing else is needed.
   Copy the generated URL and open it to invite the bot to a personal server (create one
   if needed).
5. In your server settings → "Privacy Settings": enable "Allow direct messages from
   server members." clu DMs you rather than posting in a channel, so this gate must be open.
6. Get your **user ID**: Settings → Advanced → enable Developer Mode, then right-click
   your own username → "Copy User ID."

Add to `.orchestrator.json` (`bot_user_id` is the Application ID from step 1; required
only for the inbound poller, but harmless to include always):

```json
"notify": {
  "channels": [
    {"kind": "discord", "bot_token": "Bot.Token.Here",
     "user_id": "123456789", "bot_user_id": "987654321"}
  ],
  "quiet_hours": ["22:00", "08:00"]
}
```

Install the inbound poller:

```bash
# macOS
cp examples/clu.discord_inbound.plist ~/Library/LaunchAgents/com.clu.discord_inbound.plist
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.discord_inbound.plist

# Linux (systemd)
cp examples/clu-discord-inbound.service ~/.config/systemd/user/
systemctl --user enable --now clu-discord-inbound
```

Verify with `clu notify-test --channel discord`.

## Global notify config (all projects)

Define your notification channels **once** and have every clu project inherit them,
instead of pasting the same Discord/iMessage block into each project's
`.orchestrator.json`. Channels live in a machine-wide file:

```
~/.config/clu/config.json     ($XDG_CONFIG_HOME/clu/config.json if XDG is set)
```

```json
{
  "notify": {
    "channels": [
      {"kind": "discord", "bot_token": "Bot.Token.Here",
       "user_id": "123456789", "bot_user_id": "987654321"}
    ],
    "quiet_hours": ["22:00", "08:00"]
  }
}
```

**Lock down the permissions** — this file holds your bot token:

```bash
chmod 600 ~/.config/clu/config.json
```

Plaintext + `chmod 600` is the right baseline for a single-user host: `~/.config` is
**not** a git repo, so the token never enters a project's tracked tree (a strictly safer
home than the per-project `.orchestrator.json`). Keep credentials in this global file
only — projects reference a channel by `kind`; never re-embed the token per project, or
rotation becomes an N-file edit.

### Watch extra session directories (`session_dirs`)

`clu top` and `clu serve` surface non-clu Claude sessions (the rows with a `sess`
marker / `SESS` badge) for every **registered** project. Between plan batches the
registry is empty, so nothing shows. To surface your own interactive Claude sessions
in specific project directories — even with no registered plan — list those cwds in the
same global file:

```json
{
  "session_dirs": [
    "/Users/you/projects/end-of-line",
    "/Users/you/projects/HealthData"
  ]
}
```

- Paths are `~`-expanded and resolved to absolute — they must match the cwd Claude
  ran in (its **exact** project root; a session started in a *subdirectory* of a listed
  dir is not surfaced).
- Missing / renamed dirs are skipped silently each poll; the feature is inert when the
  key is absent (the common case).
- A `session_dir` that is also a registered project isn't double-listed.
- Same liveness as registered sessions: a session shows only while its transcript was
  written within the last 5 minutes, and clicking it streams its feed (incl. `agent`
  events when it spawns subagents / runs `/code-review`).
- `clu sessions` looks for plans in these folders too. For it, any folder inside a
  repository stands for the whole repository.
- This widens *which cwds* are scanned, not *where transcripts live*: clu always reads
  `~/.claude/projects/`; `CLAUDE_CONFIG_DIR` / the `~/.config/claude/projects` location
  is not honored.

### How global and per-project config merge

A project's `.orchestrator.json` is layered **on top of** the global config, keyed by
channel `kind`:

| In the project's `.orchestrator.json` | Result |
|---|---|
| (no `notify.channels`, or `channels: []`) | inherits the global channels as-is |
| a channel of the **same kind** as a global one | the project channel **replaces** the global one |
| a channel of a **new kind** | **added** alongside the inherited global channels |
| `{"kind": "discord", "enabled": false}` (mask stub) | the inherited global discord is **disabled** for this project |
| legacy `notify.imessage.to` | normalized to an iMessage channel, then merged — so legacy projects still inherit global channels too |

`quiet_hours`: the project's value wins if set, otherwise the global value applies.

The global file is **optional and fail-open**: if it's missing, empty, or malformed, it's
ignored (a malformed file logs one line to stderr) — a typo in the shared config can never
break a project's load. (`clu sessions` is the exception; it reports the file as an
error.) With no global file present, every project behaves exactly as
before.

To silence one noisy project while keeping the global setup, mask each kind with a
`{"kind": "...", "enabled": false}` stub (or use `clu --no-notify <cmd>` for a single run).

## Setup: clu-watch only (zero external transport)

Skip outbound transport entirely and rely on the live dashboard stream. No iMessage
handle, no bot token needed.

1. `channels: []` (empty or omit `notify.channels`) in `.orchestrator.json`, **and** no
   `~/.config/clu/config.json` (a global config would otherwise be inherited — see
   [Global notify config](#global-notify-config-all-projects)).
2. Run `/clu-monitor` once in Claude Code to install the SessionStart hook.

Events appear in a Claude Code session that has the dashboard Monitor armed. **This is
a real tradeoff now that the inbox surface is retired**: `clu watch` only tails forward,
so anything that fires while no session is running is not reported anywhere — you would
find it with `clu state dump` or not at all. Pick this only when you are watching.

## Suppressing notifications

Four levers, from narrowest to broadest:

| Lever | Scope | Preserves credentials |
|---|---|---|
| Per-kind `kinds` filter | Channel only fires for listed notification kinds | Yes |
| `"enabled": false` on a channel | Channel silenced, config kept | Yes |
| `clu --no-notify <cmd>` | Single CLI invocation | N/A |
| `channels: []` | Silence — **unless** a global `~/.config/clu/config.json` is inherited; mask each kind with `{"kind": "...", "enabled": false}` to override that | Yes |

**Per-kind filter** — fire only on halts and blockers:
```json
{"kind": "discord", "bot_token": "...", "user_id": "...", "kinds": ["halted", "blocker"]}
```

**Disable without deleting** — useful when a bot token is temporarily revoked:
```json
{"kind": "discord", "bot_token": "...", "user_id": "...", "enabled": false}
```

**Single-invocation suppress** — debug or dry-run a command without real DMs:
```bash
clu --no-notify tick --project . --plan my-feature
```

**Permanent silence** — no outbound sends at all; only a live dashboard Monitor sees
events, and only while it runs:
```json
"notify": {"channels": []}
```

## Notification model

Outbound — fired during supervisor ticks, except where the table says otherwise. Kinds:

| Kind | When | Quiet hours |
|---|---|---|
| `blocker` | Worker called `clu block` | Gated |
| `blocker_sla` | Open blocker older than `blocked_question_sla_hours` (default 24h) | Gated, re-checked next loud tick |
| `stalled` | Live claim with no heartbeat past the threshold (explicit `stalled_heartbeat_minutes`, else derived `min(25, max(15, lease_ttl//2))`; 25m at the default 60-min lease) | Gated |
| `plan_completed` | All phases done | Gated |
| `halted` | Plan halted (max attempts, lease expired too many times, etc.) | **Bypasses quiet hours** |
| `queue_skipped` | Queue head abandoned (plan file missing) | Gated |
| `stuck_blocker` | Open blocker un-consumed for >30 min; re-pings every 30 min | Gated (inbox always writes) |
| `stalled_claim` | Live claim's lease expired with plan status still `running`; one-shot per claim | Gated (inbox always writes) |
| `phase_worker_dead_reported` | Fired by the **per-worker heartbeat daemon** (not a tick) ~120s after it detects its worker PID dead mid-phase; one-shot per claim, deduped so the supervisor's own worker-dead branch won't re-ping. Carries the post-mortem log path. The daemon also releases the claim (quota-classifying first) so the phase is redispatchable. Default-visible in `clu watch`. A quota death routes to `quota_paused`/`quota_stuck` instead of a generic death ping | Gated (inbox always writes) |
| `quota_paused` | Worker killed by a quota limit with a parseable reset; project pauses, then auto-resumes (see "Recovering from a quota pause") | Gated |
| `quota_resumed` | Canary survived the reset; quota pause cleared | Gated |
| `quota_stuck` | Quota death whose reset didn't parse; no auto-resume — needs `clu quota clear` | **Bypasses quiet hours** |
| `plan_without_session` | `clu sessions --notify`, not a tick, found unfinished `/plan` plans without a running session. One message names them all | Gated |

Quiet hours ship **unset**, so every kind above sends around the clock.
Set `notify.quiet_hours` to `[start, end]` local time (wraps overnight)
per project in `.orchestrator.json`, or globally in
`~/.config/clu/config.json`, to gate the kinds marked Gated. The bypass
set lives in `notify.QUIET_HOURS_BYPASS_KINDS` — two kinds, `halted` and
`quota_stuck`.

**The gate drops; it does not defer.** `notify.notify` returns without
sending and nothing re-sends afterwards, so a suppressed notification is
lost to that channel rather than delivered in the morning. That is why
the default is off: a client-side do-not-disturb keeps the message and
still lets you sleep.
Both fire at any hour because neither progresses until you intervene.

Inbound reply grammar — locked at `^\s*(<plan-slug>\s+)?[0-9]\s*$`:

- Single digit (`1`, `2`, …) — picks the option at that index for the
  one open blocker on the host. Refused when more than one plan has an
  open blocker (force disambiguation rather than guess).
- `<plan-slug> <digit>` — picks the option for the named plan's first
  open blocker. Always honored when the slug matches.

## Background monitoring

clu sends notifications on halts, blockers, plan completions, and queue
events through configured channels. That covers the
"operator on their phone, away from the keyboard" case.

The remaining gap is in-session signaling: while you work in a Claude
Code session, clu keeps changing state and Claude has no idea unless
you tell it. **The `/clu-monitor` skill closes that gap** by installing
a `SessionStart` hook that arms a persistent Monitor on the operator
dashboard. That is the skill's *install* mode; it has a second one, the
live console for talking to a running worker (see "Talking to a running
worker" above), which installs nothing.

### How it works

1. Every supervisor tick that produces an operator-relevant event
   appends to the plan's event log and fires a notification on each
   configured channel.
2. The bundled `end_of_line/hooks/clu_session_start.py` hook script
   emits an `additionalContext` block on SessionStart telling the
   session to arm `Monitor(command="clu watch --all --operator",
   persistent=True)`.
3. That Monitor tails every registered plan's event log and prints one
   line per wedge — stuck tools, blockers, refused gates, stalled
   claims — as it happens, each carrying an
   investigate-then-recommend contract.
4. The stream is forward-only: `clu watch` starts at the current end of
   the log, so it reports what happens while it runs and never replays
   what it missed.

Prior Monitors survive `/clear` and `/compact`, so the SessionStart
hook matters mainly for genuinely fresh conversations.

**The retired inbox surface.** `clu install-hook --inbox` additionally
wires `end_of_line/hooks/clu_inbox_surface.py`, a `UserPromptSubmit`
hook that batched unread events into your next prompt. It is off by
default: live events arrive through the dashboard and away events
through the notify channels. Supervisor ticks still write rows to the
host database's `inbox` table (guarded everywhere, treated as a
parallel surface), and with no reader attached they accumulate unread.

### Setup

```bash
$ clu install-skill              # one-time; installs every bundled skill
                                 # a skill dir symlinked outside
                                 # ~/.claude/skills is skipped (even with
                                 # --force) and named on stderr; the rest
                                 # install. Remove the symlink if you want
                                 # clu's copy
$ # then, in a Claude Code session opened in any project:
$ /clu-monitor
Installed SessionStart hook → /Users/you/.../end_of_line/hooks/clu_session_start.py
Settings: /Users/you/.claude/settings.json
```

Account-wide, not per-project — one hook covers every clu-managed plan
on the host. Re-running `/clu-monitor` is idempotent because the install
looks for its own entry in `settings.json` first, matching on the hook
script's basename — so a clu that has since moved (a reinstall, a new
venv, a second checkout) is recognised rather than duplicated.

Under the hood, `/clu-monitor` shells out to `clu install-hook`. You can
run that directly if you want to skip the skill; it works in a non-TTY
context too, which is what lets Claude Code's Bash tool run it on your
behalf.

### Status, reset, uninstall

```bash
# Check installed — read-only, writes nothing
$ clu install-hook --check
Settings: /Users/you/.claude/settings.json
SessionStart: installed (recorded 2026-08-21T03:00:00Z)
UserPromptSubmit: not installed
```

The answer comes from `~/.claude/settings.json`, which is what Claude Code
reads and therefore what decides whether the hook fires. Three answers are
possible per hook: `installed`, `not installed`, and `unknown
(settings.json could not be read)` — a locked or malformed file is never
reported as "not installed", because that is the answer that sends you off
to reinstall something already working.

The `recorded` timestamp comes from clu's own install record in the host
database. It says when clu last installed the hook, not whether it is
installed now — an install that predates a hand-edit still shows a date.

```bash
# The raw install record (debug)
$ python3 -c "from end_of_line import monitor; print(monitor.load_marker())"
{'schema_version': 2, 'session_start_installed_at': '2026-08-21T03:00:00Z',
 'session_start_hook_path': '/Users/.../end_of_line/hooks/clu_session_start.py',
 'settings_json_path': '/Users/you/.claude/settings.json'}
# `hook_path` appears only when `--inbox` was used.

# Inspect pending inbox events (debug; nothing reads them by default)
$ python3 -c "from end_of_line import inbox; print(inbox.read_unprocessed())"

# Full uninstall
$ clu uninstall-hook   # removes clu's hook entries from settings.json AND
                       # drops the install record for every hook the file no
                       # longer installs. It reports rather than crashes if
                       # a record cannot be cleared.
```

Nothing needs "resetting" after you hand-edit `settings.json`: the next
`clu` command derives its answer from the file you just edited.

To discard pending inbox events, mark them processed rather than deleting a
directory:

```bash
$ python3 -c "from end_of_line import inbox; [inbox.mark_processed(e['id']) for e in inbox.read_unprocessed()]"
```

### What gets surfaced

Every event clu sends an iMessage for, plus two escalation kinds
shipped with the inbox in #20:

- `halted` — plan transitioned to HALTED or HALTED_REPLAN
- `blocked` — worker called `clu block` (first ping)
- `plan_completed` — plan finished cleanly
- `queue_skipped` — queue head abandoned (plan file missing)
- `stuck_blocker` — blocker open >30min and not consumed; re-pings every 30min
- `stalled_claim` — claim's lease expired with plan status still RUNNING
- `phase_worker_dead_reported` — heartbeat daemon detected its worker PID dead
  mid-phase (~120s after death); the surfaced entry carries a wedge-instruction
  block naming the post-mortem log and the operator-approval recovery paths

iMessages and inbox writes are independent: quiet hours
(`notify.quiet_hours` in `.orchestrator.json`) suppress iMessages but
NOT inbox writes.

### Leftover `monitor.json` files

A `~/.config/clu/monitor.json` from before the marker moved into the host
database is **inert** in either shape — v1 (the broken `/schedule`-based
install from #19) or v2 (the hook install). Nothing reads it: whether the
hook is installed is read out of `~/.claude/settings.json`, and a leftover
file changes that answer not at all. Nothing is migrated out of it; the quarantine sweep
below moves it aside. If you previously scheduled a routine manually,
delete it via `/schedule delete <id>` first.

### Smoke test (run once after install)

After `clu install-skill` and `/clu-monitor`, verify the chain
works end-to-end. (If one of your skill directories is symlinked
outside `~/.claude/skills`, `install-skill` names it on stderr as skipped
and installs the rest — nothing to re-run. Remove the symlink first if you
want clu's copy of that skill.)

```bash
# 1. Drop a one-off event into the inbox.
$ python3 -c "from end_of_line import inbox; inbox.write_event(
    type='smoke', plan_slug='smoke-test', project_root='$(pwd)',
    summary='smoke test event', details={'test': True})"

# 2. Open Claude Code in this directory, type anything (e.g. 'hi').
# 3. Claude should respond aware of the smoke-test event.
# 4. Verify the event was consumed (the smoke event should be gone):
$ python3 -c "from end_of_line import inbox; print(inbox.read_unprocessed())"
```

If Claude didn't see the event, check:

- `cat ~/.claude/settings.json | jq '.hooks.SessionStart'` — entry
  present with absolute path to `clu_session_start.py`?
- Is a Monitor actually armed in the session? The hook only *instructs*
  the session to arm one; a session that ignored the instruction has no
  stream. Re-arm by hand with
  `Monitor(command="clu watch --all --operator", persistent=True)`.
- Remember the stream is forward-only — an event that fired before the
  Monitor started will never appear in it.
- Only if you opted into `--inbox`:
  `jq '.hooks.UserPromptSubmit' ~/.claude/settings.json` and
  `cat ~/.config/clu/inbox_hook.log`, where the hook logs exceptions
  before exiting 0.

### CLI tips

`clu init` and `clu queue add` print a one-line tip recommending
`/clu-monitor` when the `SessionStart` dashboard hook is missing from
`~/.claude/settings.json`. Those two commands only — it is not a
per-invocation nag. The tip is suppressed when:

- The hook IS in `settings.json` (matched by script basename, so a clu
  that moved still counts), OR
- clu cannot read `settings.json` at all — "cannot tell" is not "not
  installed", and nagging an operator whose hook works is exactly the
  false assertion this replaced, OR
- The opt-in `--inbox` surface is what is installed and the dashboard is
  not: the two hooks are asked about separately, OR
- Output is not a TTY (workers see no tip — keeps log files clean)

The install record in the host database does not enter into it. It used
to, and both directions of drift were bugs: an entry present with no
record nagged forever, and a record surviving a hand-edited
`settings.json` kept clu quiet about a hook that was not firing.

### Project CLAUDE.md integration

On the first `clu init` in a project, clu offers to append a `## clu`
section to the project's `CLAUDE.md` (mechanism shipped in #19,
unchanged in #20). The section helps future Claude Code sessions orient
on the project's clu workflow across `/clear` boundaries.

The prompt fires once per project. Decline once, and a marker at
`<plan_dir>/.orchestrator/.no-claude-md` suppresses future prompts.
Flag overrides:

- `clu init --inject-claude-md ...` — force inject, no prompt.
- `clu init --no-claude-md ...` — write the decline marker, no prompt.

The injected section is appended verbatim (never overwrites existing
content) and matches:

```markdown
## clu

This project uses clu for autonomous plan execution.

- `clu queue add <slug>` to enqueue a plan; cron dispatches on each tick.
- `clu queue list` for pending; `clu list` for fleet status.
- Run `/clu-monitor` once per machine for background notifications on
  halts and blockers.
- The `/plan`, `/clu-plan`, and `/brainstorm` skills (bundled via
  `clu install-skill`) are the canonical authoring + pre-planning entry
  points. `/plan` is project-agnostic; `/clu-plan` produces the master +
  sub-plan files clu's supervisor expects for queue dispatch.
```

### Live in-session feed (`clu watch`)

Your notify channels are the **AFK channel**: they fire the moment an
event happens, wherever you are. `clu watch` is the **at-desk channel**:
a live stream of state transitions emitted to stdout as they happen, one
line per event. With the inbox surface retired these are the two
channels — and neither replays, so an event that fires while no session
is running reaches you only through a notify channel.

```bash
# Watch a single plan (default 1s poll):
clu watch --project . --plan my-feature

# Watch every plan in the current project:
clu watch --project .

# Watch every plan on the host (5s poll by default):
clu watch --all

# JSON lines for jq downstream:
clu watch --project . --plan my-feature --json | jq '.event.type'

# Include verbose bookkeeping events (lease expiry, force-releases, etc.):
clu watch --project . --verbose
```

On startup, `clu watch` prints a `[snapshot]` baseline per plan
(current status + active phase), then streams any new events as the
state files change. SIGINT exits cleanly.

A blocker raised mid-session is answerable straight from the stream:
the `BLOCKED` line keeps its `slug/phase: BLOCKED q-N — question`
grammar, then carries the numbered options and the exact answer command
on the lines below it (text and `--operator` modes only; `--task-list`
keeps its single structured line):

```
my-feature/design: BLOCKED q-1 — Use Postgres or SQLite?
[0] Postgres
[1] SQLite
Answer: clu answer --project . --plan my-feature --blocker q-1 <answer>
```

The options come from plan state, re-read only when a blocked event
arrives (an idle poll still costs one PRAGMA and no query). The answer
command sits on its own line and is never truncated — the question
shrinks first. Lines carry no leading indentation because the Monitor
transport strips it. `<answer>` is an option number (0-indexed) or free
text; `--project .` resolves to the session's project root, so run the
command from that project (or substitute the project path).

**Pairing with Claude's Monitor tool** — when a Claude Code session
starts a clu plan, arm `Monitor` immediately after `clu queue add`:

```python
Monitor(command="clu watch --project . --plan my-feature", persistent=True)
```

Each stdout line becomes a notification; Claude acts on BLOCKED events
(surfaces the question), PLAN DONE events (kicks off `/post-ship`),
and dispatch failures (surfaces the error). The `/clu-plan` skill
arms this automatically.

Monitor's lifecycle across `/clear`, `/compact`, and concurrency is
characterized empirically in [`docs/research/monitor-lifecycle.md`](research/monitor-lifecycle.md) —
armed Monitors survive both session-reset commands until their own
`timeout_ms` boundary.

The dashboard Monitor (`/clu-monitor` arms it) and a per-plan
`clu watch` are complementary: both run in the same session without
conflict. The dashboard is cross-plan and wedge-only; a per-plan watch
is scoped and verbose. Both tail forward from the moment they start.

#### Task-list mode (`--task-list`)

`--task-list` switches the output to a deterministic protocol that Claude
can parse to populate the native TaskCreate / TaskUpdate UI. Each Monitor
notification is one structured line; Claude calls `TaskCreate` /
`TaskUpdate` based on the prefix.

**Prerequisite on newer models: `CLAUDE_CODE_ENABLE_TODO_TOOLS=1`.**
Claude Code 2.1.233 dropped the todo/task-tracking tools (`TaskCreate`,
`TaskGet`, `TaskUpdate`, `TaskList`, `TodoWrite`) from the default
toolset on Opus 4.8, Sonnet 5, Fable 5, Mythos 5, and newer models. Only
the tools went away — `clu watch --task-list` still emits correct
protocol lines, and the agent still reads them as notifications, so the
failure is silent: the stream looks healthy and no task tree ever
appears. One env var restores all five:

```jsonc
// ~/.claude/settings.json
{ "env": { "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1" } }
```

Restart the session after setting it. Two notes on where to put it:

- **The user-settings `env` block covers workers too.** `--settings`
  loads *additional* settings on top of the user-level file (per
  `claude --help`), so the worker sessions clu dispatches read the same
  `env` block — that one edit covers your interactive sessions and the
  `TodoWrite` allowlist entry in the dispatch recipe at once.
- **A shell `export` does not reach workers.** Workers inherit the
  dispatching process's environment (`build_worker_env` merges
  `os.environ`), and under the `com.clu.tick` LaunchAgent that
  environment is cron's, not your terminal's. To go the env route for
  workers, set it in the LaunchAgent's `EnvironmentVariables` — the
  settings file is the simpler path.

On older models the tools are present by default and no switch is needed.

```bash
clu watch --project . --plan my-feature --task-list
```

**Line shapes**

```
TASK_CREATE task=<slug> status=pending
TASK_CREATE task=<slug>/<phase_id> parent=<slug> status=pending
TASK_UPDATE task=<slug>/<phase_id> parent=<slug> status=<status> msg="<message>"
TASK_UPDATE task=<slug> status=completed
```

- `task=<slug>` (no `/phase`) is the parent task for the plan itself —
  the `parent=` field is **absent** on these plan-scoped lines.
- `task=<slug>/<phase_id>` (with `/phase`) is a child task — the
  `parent=<slug>` field is **always present** so the agent can render
  visual nesting. Claude Code's TaskCreate UI is flat (no `parent_id`
  field), so `/clu-monitor` SKILL.md — section "Reacting to task-list
  protocol notifications" — has the agent prefix child subjects with
  `└ ` (U+2514 + space) to render the tree.
- `msg` is double-quote-delimited; inner `"` and `\` are escaped. The
  100-char cap applies to the **interpolated operator text** (the
  question, signature or reason), not to the assembled field: `_trunc`
  runs first and the fixed protocol prefix is prepended afterwards, so
  the `msg` you read is longer than 100 by that prefix. A `phase_blocked`
  msg with an over-long question and a 5-char blocker id is 116
  characters — `BLOCKED <id> — ` (16) plus the capped 100. Those 116
  characters are exactly 120 *bytes* in UTF-8, because the em dash and
  the ellipsis are three bytes each; the cap counts characters, not
  bytes.

**Status mapping**

| Event | Status | msg |
|---|---|---|
| `phase_started` | `in_progress` | `"started (attempt N)"` |
| `phase_completed` | `completed` | `"completed"` |
| `phase_blocked` | `in_progress` | `"BLOCKED <id> — <question>"`, or `"BLOCKED <id>"` with no question |
| `phase_max_attempts` | `in_progress` | `"HALTED (max attempts on <phase>)"` |
| `systemic_failure` | `in_progress` | `"SYSTEMIC FAILURE — <sig>"` |
| `plan_completed` | `completed` | `"plan done"`, on the parent `task=<slug>` line |
| `paused` | `in_progress` | `"paused — <reason>"`, or bare `"paused"` with no reason |
| `resumed` | `in_progress` | `"resumed"` |
| `phase_stalled` | `in_progress` | `"stalled"` |
| other default-visible events | (skipped) | — |

Verbose-only events are still gated by `--verbose`; when both `--verbose`
and `--task-list` are active they emit as `in_progress` updates with a
relevant `msg`.

**Bootstrap-then-stream ordering**

On startup, before the snapshot baseline, `--task-list` emits a
`TASK_CREATE` batch — one parent line for the plan, then one per phase in
the master plan's `## Sessions index`. Claude should batch all
`TASK_CREATE` lines arriving within ~200ms as a single `TaskCreate`
invocation. After bootstrap, event-driven `TASK_UPDATE` lines stream
as transitions happen.

If the master plan file is missing, the command exits with `UNKNOWN_TASK`
(6): `no master plan at <path>`. An empty Sessions index is not an error
— only the parent TASK_CREATE is emitted and TASK_UPDATE lines populate
phases ad-hoc.

**Exclusions**

- `--task-list` and `--json` are mutually exclusive (`--task-list and
  --json are mutually exclusive`).
- `--task-list` and `--all` are mutually exclusive in v1 (`--task-list
  requires --plan or single-project (mutually exclusive with --all)`).
  Multi-plan task trees are deferred.

**Claude usage via `/clu-plan`**

The `/clu-plan` skill arms `Monitor` automatically after `clu queue add`:

```python
Monitor(
    command="clu watch --project . --plan my-feature --task-list",
    persistent=True,
)
```

When a `TASK_CREATE` batch arrives, call `TaskCreate` with one task per
line. When a `TASK_UPDATE` arrives, call `TaskUpdate` matching by
`task_id`. If a `TASK_UPDATE` arrives for an unknown task (race), buffer
1 s and retry; if still unmatched, create the task on-the-fly with the
update's status.

#### Operator dashboard mode (`--operator`)

`--operator` narrows the watch stream to the cross-plan-worth-interrupting
event set — the four events the operator should react to in flight rather
than at next session boundary:

| Event (state name) | Surfaced when |
|---|---|
| `tool_stuck` | Worker's Bash tool has been near-zero CPU for ≥5 min (per #67 stuck-tool detection) |
| `phase_blocked` | Worker called `clu block` |
| `attestation_refused` | Worker hit the verify or simplify quality gate |
| `stalled_claim_notified` | Claim's lease expired with plan still `running` |

Note the name pairing: `clu watch --operator` streams `EVENT_*` names from
state.events, while the inbox-hook surface (next section) uses the shorter
`KIND_*` names — `stalled_claim_notified` (watch) corresponds to
`stalled_claim` (inbox). Both surfaces refer to the same logical event
class; only the wire name differs.

Default `clu watch` is too chatty for live dashboarding (phase_started,
queue_popped, lease_extended noise drowns the signal). `--operator`
inverts the default: narrow set, bypass the verbose gate, suppress the
per-plan snapshot baseline.

```bash
clu watch --all --operator             # cross-host dashboard
clu watch --project . --operator       # single-project dashboard
clu watch --all --operator --json      # for jq pipelines
```

Mutex with `--task-list` (the task-list maps don't cover the wedge set
yet — composition deferred). Composes with everything else.

##### SessionStart hook for cold-start arming

The Monitor a session arms before `/clear` or `/compact` keeps delivering
events into the new context (per
[`docs/research/monitor-lifecycle.md`](research/monitor-lifecycle.md)).
The remaining gap is **cold-start**: a brand-new conversation has no
prior Monitor. Close it with the SessionStart hook:

```bash
clu install-hook                      # the SessionStart dashboard hook IS the default
```

Adds a `SessionStart` entry to `~/.claude/settings.json` pointing at
`end_of_line/hooks/clu_session_start.py`. On every fresh session, the
hook emits `additionalContext` instructing the session to arm
`Monitor(command="clu watch --all --operator", persistent=True,
description="clu operator dashboard")` unless one is already in flight.

The same hook also surfaces **open blockers for the current project** —
each blocker's question, numbered options, and blocker id — followed by
the routing line `clu answer --project . --plan <slug> --blocker <q-N>
<answer>`. This is scoped to the session's project (one SQLite read per
that project's plans, riding the walk the dashboard gate already makes)
and bypasses the liveness gate on purpose: a paused plan is terminal,
and an SLA-breached blocker is exactly what pauses a plan, so gating
blockers on liveness would hide the one that has waited longest. Up to
`MAX_BLOCKERS` (10) render, the section is capped under 9500 chars, and
any surplus is reported as a not-shown count. It closes the pre-session
case the retired inbox surface used to cover: a question raised before
this conversation started can now be answered inside it. A blocker
raised *mid-session* still arrives only as a `phase_blocked` line on the
live Monitor (no options); run `clu blockers list` to see its options,
or answer by id once you have them.

The two hooks are reported separately, because they have separate
lifecycles — the dashboard installs by default, the inbox only under
`--inbox`:

```bash
$ clu install-hook --check
Settings: /Users/you/.claude/settings.json
SessionStart: installed (recorded 2026-08-21T03:00:00Z)
UserPromptSubmit: installed (recorded 2026-08-21T03:00:00Z)
```

The install record carries both surfaces' fields when both are installed:

```bash
$ python3 -c "from end_of_line import monitor; print(monitor.load_marker())"
{'schema_version': 2,
 'hook_installed_at': '...',
 'hook_path': '.../clu_inbox_surface.py',
 'session_start_hook_path': '.../clu_session_start.py',
 'session_start_installed_at': '...',
 'settings_json_path': '/Users/.../.claude/settings.json'}
```

`clu uninstall-hook` removes both entries.

##### Investigate-then-recommend contract

Each of the four wedge event classes carries an instruction block
telling the receiving session what to do. The contract
is uniform: **investigate autonomously → recommend a recovery path →
wait for explicit operator approval before any destructive action**.
This honors the operator-approval checkpoint in user-level CLAUDE.md.

| Event (inbox name) | Investigate by | Recommend (gated on approval) |
|---|---|---|
| `tool_stuck` | `ps -p <worker_pid>` + `pgrep -P <worker_pid>` | `kill <pid>` / `clu release-claim` / `clu force-complete` |
| `attestation_refused` | Read worker log, compare `stamped_at` to current HEAD | `clu verify` / `clu attest --simplify` / `clu complete --skip-verify` / `--skip-simplify` |
| `stalled_claim` | Read worker log, walk pid tree, check `git status` for uncommitted work | `clu force-complete --commit <sha>` (work on disk) / `clu release-claim` (worker dead) / `clu retry` (clean exit) |
| `phase_blocked` | (existing blocker flow — see `## Background monitoring`) | `clu answer --project P --plan <slug> --blocker <blocker_id> <answer>` |

Adding a new wedge class is one entry in
`end_of_line/hooks/clu_inbox_surface.py::WEDGE_INSTRUCTION_BLOCKS` —
the predicate + composition happen automatically.

##### End-to-end verification

Smoke-test the full dashboard chain after `clu install-hook`:

```bash
# 1. Drop a synthetic attestation_refused into the inbox.
$ python3 -c "from end_of_line import inbox; inbox.write_event(
    type='attestation_refused', plan_slug='smoke', project_root='$(pwd)',
    summary='smoke test', details={'gate': 'verify', 'stamped_at': None,
    'head_sha': 'abc1234'})"

# 2. Open a fresh Claude Code session in this directory.
#    The SessionStart hook injects the Monitor-arming instruction.
#    Claude should arm Monitor(command="clu watch --all --operator", ...).
# 3. Type "hi" — UserPromptSubmit hook surfaces the inbox event PLUS
#    the ATTESTATION_REFUSED_INSTRUCTION block.
# 4. Claude should propose a recovery (clu verify / --skip-verify) and
#    wait for your approval rather than auto-running anything.

# Verify the event was recorded:
$ clu state dump --plan <slug> | python3 -m json.tool | grep -A3 attestation_refused
```

## Troubleshooting

### Inbound poller crash-loops

Symptom: `launchctl list | grep com.clu.inbound` shows the PID rolling
every ~10 seconds; `/tmp/clu-inbound.err` repeats one of:

- `notify_inbound: chat.db not found at ...` → check the path in the
  error; rare unless `~/Library/Messages/` has been moved.
- `sqlite3.OperationalError: unable to open database file` → Full Disk
  Access is missing on the python interpreter the LaunchAgent runs.
  Re-grant FDA on **exactly** the path in `ProgramArguments[0]` of the
  plist, then `launchctl bootout` + `bootstrap` to re-pick-up.

### `phase_stalled` not firing for a worker I think is stuck

**Expected behavior since #27:** `phase_stalled` is suppressed when a
worker has never sent a heartbeat (i.e., `last_heartbeat_at ==
started_at`). This is the canonical `claude --print` case: stdout is
buffered until the process exits, so the bundled `/clu-phase` skill
never calls `clu heartbeat` between tool calls.

For these workers, watch `lease_expires` in `clu status` instead. When
the lease expires, the supervisor fires `lease_expired`, releases the
claim, and retries — the plan advances (or halts) exactly as before.
`phase_stalled` is still emitted for workers that called `clu heartbeat`
at least once and then went quiet.

### Worker dispatches but never completes

Symptom: `clu status` shows a live claim that ages past the heartbeat
threshold (`stalled_heartbeat_minutes` if set, else `min(25, max(15, lease_ttl//2))`)
and eventually past the 60-minute lease.

Check, in order:

1. The per-worker log at `<project>/plans/.orchestrator/logs/<phase>.<token>.log`.
   The worker writes stderr there. Crash on import = look for traceback.
2. Whether the `/clu-phase` skill is installed for the worker. Run
   `clu install-skill --only clu-phase` to drop the bundled skill into
   `~/.claude/skills/clu-phase/SKILL.md` (or copy
   `examples/clu-phase-skill.md` by hand if you want the legacy
   single-file form). Without it, the worker has no contract to follow
   and exits without calling `clu complete` — you'll see the 60-minute
   lease eventually expire and the attempts counter tick up.
3. The dispatch command in `.orchestrator.json`. The template variables
   are `{plan_slug}`, `{phase_id}`, `{token}`, `{state_file}`,
   `{project}`. Typos in those names are silent — `claude` just sees a
   literal `{phase_id}` in its prompt.
4. The 0.5-second fast-fail. If the spawned process exits within
   500 ms, the supervisor logs `dispatch_failed` to the state event
   stream — `clu status` shows it and
   `clu state dump --plan <slug> | jq '.events[-5:]'` has the stderr
   capture.

#### Manual force-complete after operator rescue

When the worker wrote all the code + tests but died before calling
`clu complete` (typically because the model exited mid-tool-call after
the final `git commit`), the lease eventually expires and the queue
shows the phase `stalled`. `clu retry` would re-dispatch a cold worker
that doesn't know about the on-disk work; what you want is to commit
the partial work yourself and mark the phase done.

```bash
git -C <project> add ... && git -C <project> commit -m "..."
clu force-complete --project <project> --plan <slug> --phase <id> \
    --commit <sha> --reason "worker died after writing files"
```

Behavior:

- Releases any active claim on the phase (no token required — operator
  override).
- Validates commit SHAs against git (same path as `clu complete`).
- Emits `EVENT_OPERATOR_FORCE_COMPLETE` (with `reason`) followed by
  `EVENT_PHASE_COMPLETED` so the supervisor's plan_done detection
  fires on the next `clu tick` exactly as if a real worker had called
  `clu complete` — no special notification path.

Refusal cases:

- Phase already completed → use `clu status` to confirm; nothing to do.
- Phase id not in the plan's `## Sessions index` → typo or wrong plan.
- Phase has no `EVENT_PHASE_STARTED` and no active claim → suspicious
  (phase never ran); pass `--really` if you're certain on-disk work
  exists anyway.

### `--task-list` runs but no task tree appears

The Monitor is armed, `clu watch --task-list` is streaming, `clu status`
shows the plan progressing — and Claude never renders a task list. The
usual cause is not clu: Claude Code 2.1.233 removed `TaskCreate` /
`TaskGet` / `TaskUpdate` / `TaskList` / `TodoWrite` from the default
toolset on Opus 4.8, Sonnet 5, Fable 5, Mythos 5, and newer models, so
the agent reads the protocol lines and has nowhere to put them.

Fix: add `"env": {"CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"}` to
`~/.claude/settings.json` and restart the session (details and the
worker-side implications in "Task-list mode (`--task-list`)" above).

To confirm it's this and not a broken stream, run the watch command in a
terminal — if `TASK_CREATE` lines print there, the producer is fine and
the missing half is the consumer's toolset.

### Worker log shows `<tool>: command not found`

Symptom: per-worker log at
`<project>/plans/.orchestrator/logs/<phase>.<token>.log` contains a line
like `gh: command not found`, `pipx: command not found`, or any
user-installed tool reported missing. Typical victims are anything
under `~/.local/bin` (pipx shims) or Homebrew on Apple Silicon
(`/opt/homebrew/bin`).

Cause: the worker subprocess inherits a sparse PATH from the
LaunchAgent that dispatched it — `claude --print` doesn't get the
operator's interactive shell PATH.

Fix: set `dispatch.path` in `.orchestrator.json` to an absolute,
colon-separated PATH covering every tool the worker needs:

```json
"dispatch": {
  "command": "...",
  "path": "/opt/homebrew/bin:/usr/local/bin:/Users/<you>/.local/bin:/usr/bin:/bin"
}
```

When `path` is non-empty, clu passes `env={**os.environ, "PATH": ...}`
to the worker's `subprocess.Popen` — your absolute PATH overrides the
inherited one, and the rest of the env (`HOME`, `USER`, etc.) is left
intact. Empty or absent = inherit the parent env (the historical
behavior).

Constraints:

- Tilde (`~`) is expanded per segment at config load, so
  `~/.local/bin:/usr/bin` works fine.
- The fix is per-plan. Each `.orchestrator.json` that needs a custom
  PATH sets its own; there's no host-level default.

### iMessage notifications not arriving

1. Open `Messages.app`. Confirm it's signed in and you can iMessage
   yourself. clu does not bootstrap the conversation — the first
   message must already exist.
2. Check `.orchestrator.json` for `notify.imessage.to`. It must be your
   self-chat handle (the same one you'd type into a "To:" field).
3. Check quiet hours. If the event fired at 23:30 local and you have
   the default 22:00–08:00 window, only `halted` is loud. Other kinds
   are deferred until the next tick after 08:00 (and `blocker_sla`
   re-checks freshness on that loud tick before escalating).
4. Force one to confirm the channel works:

   ```bash
   clu notify-test --project P --channel imessage
   ```

   Failure here is an `osascript` / iMessage problem, not a clu
   problem.
5. **Check the osascript stderr log** at
   `$XDG_CONFIG_HOME/clu/imessage.log` (default
   `~/.config/clu/imessage.log`). AppleScript runtime errors are
   appended here. Empty file = osascript never even ran (check #4).
   Non-empty file = AppleScript failed; the message text names the
   specific failure (Automation permission denied, buddy lookup
   failed, Messages.app not running). Tail it while triggering a
   notification to catch the failure mode live:

   ```bash
   tail -f ~/.config/clu/imessage.log
   ```

6. **Automation permission for LaunchAgent dispatches.** macOS
   requires the *parent process* of an AppleScript-driven Messages.app
   send to have "Automation" permission for Messages. When the cron
   tick dispatches from a LaunchAgent, the parent is the python
   interpreter named in the plist — and LaunchAgents *cannot* show
   the permission prompt, so a denial fails silently. Fix:
   - System Settings → Privacy & Security → Automation → find the
     python interpreter at the exact path in
     `ProgramArguments[0]` of `~/Library/LaunchAgents/com.clu.tick.plist`
     → enable "Messages" under it.
   - If the interpreter isn't listed: run `clu notify-test --channel
     imessage` once interactively from the same interpreter so macOS
     surfaces the prompt, then accept.
   - After granting, `launchctl bootout` + `bootstrap` the agent so
     the new permission applies on the next tick.

### Plan halted on max-attempts

```bash
clu status --project P --plan S
```

The `Reason:` line names the specific event that halted the plan
(`max_attempts_exhausted`, `blocker_sla_exceeded`, etc.) and the phase
it halted on. Fix the underlying issue (sub-plan is too ambitious,
worker doesn't have the skill installed, a dependency is missing),
then:

```bash
clu retry --project P --plan S --phase X     # clears the attempts cap
```

`retry` writes a `retry_requested` event that resets the per-phase
attempts floor — the supervisor will dispatch the phase again on its
next tick.

### Systemic failures clu detects

Some worker fast-fails aren't the phase's fault — a missing binary, a
rate-limited API, an expired token. When the post-spawn fast-fail
(0.5 s after dispatch) catches a worker exit, the dispatcher scans the
**last 50 lines** of `<project>/plans/.orchestrator/logs/<phase>.<token>.log`
against a hard-coded signature list. On match, the plan flips to
`paused`, an `EVENT_SYSTEMIC_FAILURE` event is appended (carrying the
matched signature, phase, token, and log path), the phase's attempt
budget is **not** burned, and an iMessage fires through the halt-bypass
gate so a 3am rate-limit doesn't sit silent until morning.

| Signature | Trigger | Operator action |
|---|---|---|
| `missing_binary` | rc == 127 AND log contains `command not found` | Set `dispatch.path` in `.orchestrator.json` to an absolute, colon-separated PATH (see "Worker log shows `<tool>: command not found`" above). Then `clu resume --plan S`. |
| `rate_limit` | log contains `rate limit` or `RateLimitError` (case-insensitive) | Wait for the window to refresh, or roll the key. Then `clu resume --plan S`. |
| `auth_failure` | log contains `401 Unauthorized`, `AuthenticationError`, or `invalid api key` | Fix the credential (re-export `ANTHROPIC_API_KEY` in the LaunchAgent plist, or refresh whatever auth backs the worker). Then `clu resume --plan S`. |

The signature list is hard-coded in `dispatch.py` — no
`.orchestrator.json` knob. A new failure mode lands via PR with a test
in `tests/test_systemic_failure.py`. Each plan observes systemic
failure independently; there's no cross-plan preemption in v1, so if
plan A flags `rate_limit`, plan B's next tick will hit the same
failure and ping you separately. That's accepted noise — the operator
sees the same fix-once action either way.

### Recovering from a quota pause (#94)

The workers run on your Claude subscription, so they share its session /
weekly / model limits. When a worker is killed mid-phase by a quota
limit, it prints a line like `You've hit your session limit · resets
1:50am (America/New_York)` and exits.

**Before #94**, that death was indistinguishable from a real crash: it
burned the phase's attempt budget, and after three deaths the plan
halted on `max_attempts_exhausted` — so an overnight reset left a fleet
of plans frozen until you woke up and ran a manual `clu retry` sweep,
one plan at a time. (The motivating incident: 8 plans frozen ~5.5h past
a 01:50 reset.)

**Now** clu classifies the death from the worker log at all three death
sites and handles it automatically:

- The phase attempt is **forgiven** (a `quota_death` event, like
  `systemic_failure`) — three quota deaths in a row never advance the
  halt counter.
- The whole **project** pauses (not just the one plan) by writing the
  project's single `quota` row with `paused_until = reset + ~2min`. Every plan's dispatch idles until then; in-flight workers
  and the watchdogs keep running.
- You get one `quota_paused` iMessage carrying the local resume time.
  It's **gated by quiet hours** — there's nothing to do, so it won't
  wake you; `clu watch` and the inbox show the event regardless.
- Past the reset, the first plan to tick dispatches as a **canary**
  while the rest idle. If it survives ~3 min, clu deletes the pause row,
  emits `quota_resumed`, and the fleet resumes on its own. If the
  account is still throttled, the canary re-dies and re-pauses with the
  new reset time — no attempts burned, no action from you.

**The stuck case.** If the reset time doesn't parse — a weekly limit
(`resets Mon 12:00am`), a date form, or future wording the table doesn't
know — clu can't schedule an auto-resume. It writes a **stuck pause**
(`paused_until: null`), which idles every plan indefinitely and sends a
`quota_stuck` iMessage that **bypasses quiet hours** (a fleet frozen
with no horizon is halt-equivalent). The escape hatch is one command,
once your quota is actually back:

```bash
clu quota clear --project <project>   # clears the pause; plans dispatch next tick
```

It prints what it removed (the signature and the reset it was waiting for),
or `no quota pause recorded` when there was nothing to clear. That is the same row the
auto-resume deletes — "row absent == not paused" is the whole contract.
Clearing by hand is always safe; the worst case is a still-throttled worker
re-dies and re-pauses.

The signature table (what counts as a quota death) and the reset parser
are hard-coded in `quota.py`; a new wording lands via PR with a test in
`tests/test_quota.py`. See `architecture.md` § "Quota pause gate" for
the canary state machine and `contract.md` § "Quota pause" for the row's
fields.

### The project database is unreadable

Symptom: `clu queue list` / `clu queue add` / `clu queue remove` exits loud
with `queue unreadable in <path>/clu.db:` plus the underlying error, and
`clu tick-all` prints `queue unreadable @ <project>` and keeps walking the
rest of the fleet.

There is no auto-repair, and there is nothing to repair by hand: a
transaction cannot leave a half-written queue, so what reaches here is one of
three things.

1. **Contention** (`DbBusy`). Something is holding the project's write lock —
   most often a wedged worker callback. Check `clu top`, then retry; a busy
   database is not a broken one.
2. **A newer clu wrote it** (`SchemaTooNew`). Upgrade clu on this host. clu
   never downgrades a database it does not understand.
3. **Genuine corruption** (`sqlite3.DatabaseError`). Confirm with
   `sqlite3 <project>/plans/.orchestrator/clu.db "PRAGMA integrity_check"`.
   Restore from a backup (see "Backing up the databases"). If you have none
   and the plans are expendable, move the database aside —
   `mv clu.db clu.db.bad` (take its `-wal` / `-shm` siblings with it) — and
   re-`clu init` the plans you still want. Everything in it is lost: plan
   state, event history, the queue, the quota pause.

### Backing up the databases

Two files carry everything: `<project>/plans/.orchestrator/clu.db` per
project and `~/.config/clu/clu.db` for the host.

**A plain `cp` of a live database is not a backup.** With WAL, the committed
truth is split across the `.db` and its `-wal` sibling, so copying the `.db`
alone can capture a torn state. Two safe options:

```bash
# 1. Online, no downtime — SQLite does the consistency work for you.
sqlite3 <project>/plans/.orchestrator/clu.db ".backup /path/to/backup.db"

# 2. Quiescent copy — stop the tick first, then take all three files.
launchctl bootout gui/$UID ~/Library/LaunchAgents/com.clu.tick.plist
cp clu.db clu.db-wal clu.db-shm /path/to/backup-dir/    # -wal/-shm may be absent
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.tick.plist
```

`sqlite3 .backup` writes at your umask (typically 0644), while clu keeps its
databases at 0600 — and a plan database holds live claim tokens. `chmod 600`
the backup, or keep it somewhere only you can read.

The `-wal` and `-shm` siblings beside each database are **normal**, not
debris: WAL is what lets readers (`clu top`, `clu serve`, `clu watch`) run
without blocking behind the tick. They are recreated as needed and can be
absent when nothing has the database open.

**Never put a clu database on a network filesystem** — iCloud Drive, Dropbox,
NFS, SMB. WAL needs shared memory those mounts cannot provide, and clu
refuses to run rather than silently dropping to a rollback journal. Keep
`.orchestrator/` out of git for the same reason it is not synced: it is
per-host runtime state.

### Reading raw plan state

There is no per-plan JSON file to open in an editor any more. The
replacement:

```bash
clu state dump --project <project> --plan <slug>    # one plan's full state
clu state dump --project <project>                  # every plan, keyed by slug
clu state dump --plan <slug> | jq '.events[-10:]'   # last ten events
```

With `--plan`, the output IS the plan's state document, with archived events
folded back in beside the live ones. Without it, an object keyed by slug.
Read-only; it never takes the write lock.

### Quarantining the pre-SQLite stores

One-time, after upgrading a host that ran the JSON-file era. Nothing reads
these files any more — this moves them aside so they cannot be mistaken for
live state, while keeping them readable if you ever want the history.

Per project:

```bash
cd <project>/plans/.orchestrator
mkdir -p legacy
find . -maxdepth 1 \( -name "*.state.json" -o -name "queue.json" \
     -o -name "quota.json" -o -name "*.lock" \) -exec mv -- {} legacy/ \;
```

On the host:

```bash
cd ~/.config/clu
mkdir -p legacy
find . -maxdepth 1 \( -name "registry.json" -o -name "monitor.json" \
     -o -name "inbound_state.json" -o -name "outbound_pending.json" \
     -o -name "discord_state.json" -o -name "discord_cursor.json" \
     -o -name "installed-skills.json" -o -name "inbox" -o -name "*.lock" \) \
     -exec mv -- {} legacy/ \;
```

Notes:

- **`find` rather than `mv` with globs, deliberately.** In zsh — the default
  macOS shell — a glob that matches nothing aborts the whole command line, so
  a bare `mv -- *.state.json queue.json legacy/` on a host that has no state
  files moves NOTHING and prints only `no matches found`. Quoting the
  patterns hands the matching to `find`, which matches what exists and
  ignores the rest. Verified on both a full and a partial legacy tree.
- **`*.lock` rather than the three named lockfiles.** The first version of this
  recipe listed `*.state.json.lock` and `queue.json.lock` and missed
  `quota.json.lock`, which then survived the sweep on a real host. Every
  lockfile in that directory belongs to a store that is now a table, so match
  them the same way the host recipe does.
- Both recipes are idempotent — run them twice and the second run is a no-op.
- `inbox` is a DIRECTORY and moves whole, `processed/` subdirectory included.
- `config.json` STAYS. It is configuration, not a store.
- Frozen `plans/archive/<slug>/` content is untouched — archived plans are
  reference material and remain readable JSON by decision.
- Afterwards, `plans/.orchestrator/` should contain exactly `clu.db` (plus
  its `-wal`/`-shm` siblings), `logs/`, and `legacy/`; `~/.config/clu/`
  should contain no `*.json` store files and no `*.lock` outside `legacy/`.

### Extending a live lease

If a worker is still running but has consumed most of its 60-minute
window (visible in `clu status` as a short `lease_expires`), extend
from the operator side without touching the worker:

```bash
clu extend-lease --project P --plan S 20   # add 20 more minutes
```

The new expiry is `max(now, current_lease_expires) + timedelta(minutes=N)`,
so it's safe to call on an already-past lease (stalled claim) — it
extends from now, never backwards. Positive integers only; `≤0`
rejected. Appends a `lease_extended` event to the audit log.

### Stuck claim that won't release

If `clu status` (or `clu state dump --plan S`) shows a live claim whose
worker is definitely dead (no process at the stamped PID, no log entries)
and the 60-minute lease hasn't expired yet:

```bash
clu release-claim --project P --plan S [--reason "worker OOM"]
```

This nulls `current_claim` and appends a `claim_force_released` event
so the audit log distinguishes operator recovery from automatic lease
expiry. The plan's status is unchanged — `release-claim` is a recovery
action, not a state transition.

The default refuses to release a fresh-heartbeat claim on a running
plan (the heuristic for a live worker). Pause first, or override with
`--force`:

```bash
clu pause --project P --plan S --reason "investigating stuck worker"
clu release-claim --project P --plan S
clu resume --project P --plan S
```

Most of the time, you don't need this — a stale lease releases on the
next tick after expiry, and the phase's attempts counter ticks up
exactly once. Reach for `release-claim` when 60 minutes is too long to
wait or when the worker's exit pattern wouldn't naturally release
(e.g., a Popen orphan whose lease is still in the future).

When you release a claim because the scope changed or you pulled the
worker for a non-worker-fault reason (config fix, mid-flight abort),
add `--reset-attempts` so the attempt counter doesn't penalize the next
dispatch:

```bash
clu release-claim --project P --plan S --reason "scope changed" --reset-attempts
```

This appends an `attempts_reset` event alongside `claim_force_released`,
and the next `phase_started` for the same phase starts fresh from zero.

## Day-to-day commands

| Command | Purpose |
|---|---|
| `clu` | Fleet view across every registered plan |
| `clu status --project P --plan S` | One plan's state, with `Reason:` line on paused/halted |
| `clu list` | Plans registered on this host |
| `clu sessions [--notify]` | How the sessions of plan-skill's `/plan` plans are doing, and what to do about each. `--notify` instead sends one message naming those without a running session (see "Plan sessions — `clu sessions`") |
| `clu pause --project P --plan S [--reason ...]` | Stop dispatching new phases |
| `clu resume --project P --plan S` | Un-pause |
| `clu retry --project P --plan S [--phase X]` | Clear max-attempts on a halted phase |
| `clu release-claim --project P --plan S [--force] [--reason ...] [--reset-attempts]` | Clear a stuck `current_claim`; `--reset-attempts` zeroes the attempt counter so the next dispatch starts fresh |
| `clu extend-lease --project P --plan S MINUTES` | Add N minutes to the live claim's lease (operator-only) |
| `clu archive --project P --plan S` | Clean up worktree + branch and move `plans/<slug>*.md` (master + sub-plans) to `plans/archive/<slug>/` via `git mv`. Idempotent — skips the file move if the plan files are already gone. |
| `clu migrate-archive --project P [--dry-run]` | One-shot migration from the pre-#65 flat `plans/shipped/<file>.md` layout to the nested `plans/archive/<slug>/<file>.md` layout. Groups by longest-prefix master, `git mv`s each group, removes the empty `plans/shipped/` dir, and commits the renames. Idempotent (no-op when `plans/shipped/` is absent). |
| `clu unregister --project P --plan S` | Drop a plan from the host registry (state file untouched) |
| `clu unregister --all-archived [--dry-run]` | Prune every registry entry whose master plan file no longer exists. Use after archiving plans (e.g. `post-ship`). `--dry-run` previews. |
| `clu queue add <slug>... [--front] [--project P]` | Append (or `--front` prepend) one or more plan slugs to the project's queue. Multi-arg is atomic — any validation failure rejects the whole batch |
| `clu queue list [--project P]` (or bare `clu queue`) | Show pending queue + recent failures |
| `clu queue remove <slug> [--project P]` | Drop a pending slug (moves it to history) |
| `clu answer [--project P] [--plan S] [--blocker <id>] <text\|index>` | Resolve a blocker by hand (instead of via iMessage). `--project` scopes resolution to that project (omitted → host-wide). `--project` + `--plan` + `--blocker` together (all three required) address one blocker exactly — a digit picks that blocker's option, non-numeric text stores verbatim; otherwise `<index>` routes by reply grammar |
| `clu blockers list --project P --plan S` | Read-only: list open blockers (id, phase, asked-at, question, numbered options) |
| `clu blockers show --project P --plan S <id>` | Read-only: full payload for one blocker (question, options, context, answer if set) + related events |
| `clu logs --project P --plan S [--follow]` | Tail the active worker's log (falls back to the newest log if idle) |
| `clu doctor --project P` | Smoke-test what a worker subprocess sees (PATH + resolved binary locations) and report host health, including the git version and whether it meets the 2.38 floor the dry-merge check needs. No state writes |
| `clu worktree gc [--project P] [--confirm] [--delete-branch] [--include-archived]` | List or remove worktrees of done/halted plans (see "Per-plan worktrees") |
| `clu worktree attach --project P --plan S [PATH] [--branch B] [--base-ref REF]` | Retrofit a worktree onto a plan init'd without one |
| `clu worktree reattach --project P --plan S` | Re-create the worktree dir from the path/branch already in `state.worktree` (recovery for an externally-removed dir) |
| `clu validate --project P [--batch B \| --branches a,b,c] [--no-suite] [--base-ref REF]` | Dry-merge a batch's branches with git plumbing — no commit, no hook, and no worktree unless `test_command` is configured, in which case the suite runs against the merged tree. Mode-agnostic validate path; does NOT mutate plan state or file follow-ups. Exit 0 = clean; exit 1 = dirty (a real conflict, a failed suite, or a merge that could not be evaluated at all) |
| `clu integrate ...` | **DEPRECATED** alias for `clu validate`. Prints a stderr warning; same args. New scripts should call `clu validate` directly. |
| `clu ship --project P --plan X [--direct \| --as-pr] [--check] [--yes] [--approved]` | Single-plan post-worker integration. Validate → merge to main (or open PR) → push → trigger archive. Mode defaults from `dispatch.ship_mode` in `.orchestrator.json`. Without `--yes`, prints preview and exits OK. `--approved` arms this repo's code-review gate for that one merge (direct mode only; exit 8 in PR mode). A gate refusal exits 12 and aborts the half-finished merge. |
| `clu ship --project P --all-done [--direct \| --as-pr] [--check] [--yes] [--approved]` | Batch post-worker integration — ships every DONE plan with an unmerged branch behind one `--yes`. Per-plan failures logged; batch continues — except a code-review-gate refusal, which stops the batch, since every plan behind it would be refused for the same reason. `--approved` arms one approval per plan, at each plan's own sha. |

The full CLI surface — including worker-side commands like `complete`,
`block`, `spawn`, `heartbeat`, `task-done` — lives under the `cli`
module section of `reference.md`.
