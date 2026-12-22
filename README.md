<p align="center">
  <img src="docs/images/tron-clu.gif" alt="CLU: 'I created the perfect system.'" width="448">
</p>

# End of Line

> "End of line."
> — Master Control Program

A cron-driven plan orchestrator. You write a multi-phase plan as markdown; `clu` dispatches each phase to a fresh Claude session, tracks state in SQLite, and pings you on Discord or iMessage when it hits a question. Workers run cold (no carried-over context), report back via CLI callbacks, and the supervisor advances the plan one tick at a time.

The system runs itself: the [halt-bypass feature](https://github.com/smabe/end-of-line/commit/aef2b81) that decided whether halts should bypass quiet hours was shipped by clu — a worker opened the blocker, I answered via iMessage, the worker resumed, edited `notify.py`, wrote tests, and committed.

## How it works

- **State lives outside sessions.** Every plan in a project is rows in one SQLite database, `<project>/plans/.orchestrator/clu.db`. Workers don't carry context; they read state on startup (`clu state dump` prints it).
- **Transactional writes.** Every mutation is one `BEGIN IMMEDIATE` transaction naming the rows it changes, `synchronous=FULL`, WAL on. Two ticks colliding is safe; readers never block behind the writer.
- **Append-only event log.** Phase claims, completions, lease expirations, blockers — all derivable from `events[]`. State corruption is recoverable by replaying.
- **`/plan` convention.** Phase declarations come from the master plan's `## Sessions index` markdown table. The parser is ~110 lines.
- **System cron is the heartbeat.** No long-running orchestrator process. Each tick is ~50ms of Python; the supervisor itself burns zero LLM tokens. Workers are the only thing that costs API money.
- **Workers are sandboxed, not trusted.** Dispatch runs every worker least-privilege: a scoped tool allowlist (`--permission-mode dontAsk`) as friction, the OS sandbox (Seatbelt on macOS) as the boundary — worktree-confined writes, allowlisted network. A denied worker asks a question (`clu block`) instead of wedging; worker logs stream through a PTY shim so even a dead worker leaves a legible trail.
- **Pluggable notification backends.** iMessage (macOS, via `osascript` + `chat.db` poll) and Discord (any OS, REST) ship out of the box; the protocol is open for more. Quiet hours are opt-in: set `notify.quiet_hours` to gate non-halt kinds, or omit it (the default) to send around the clock. Note the gate drops rather than defers — nothing re-sends what it suppressed.
- **Two observation surfaces.** Notify channels (Discord or iMessage) for halts and blockers while you're away, and `clu watch` for live in-session streaming (Claude's `Monitor` tool, at-desk). Same event stream, two audiences. A third — the `UserPromptSubmit` inbox hook, which batched events into your next prompt — is retired but still on disk behind `clu install-hook --inbox`.

## Install

```bash
git clone https://github.com/smabe/end-of-line.git
cd end-of-line
pipx install -e .          # puts `clu` on $PATH via its own venv
clu install-skill          # copies the bundled skills into ~/.claude/skills/
                           # if a skill dir is symlinked out to your own repo, that skill is
                           # skipped and named on stderr; the rest still install
```

On macOS, `pip install` is usually blocked by PEP 668 — `pipx` is the path that works without `--break-system-packages`.

`clu install-skill` writes the [bundled skills](#working-with-clu) into `~/.claude/skills/`, one subdirectory per skill. Run it again to update them: a copy clu installed and you never edited is replaced without `--force` (so is a symlinked `SKILL.md`, leaving the symlink's destination untouched). A skill with a file you edited, or that clu did not write, is skipped; pass `--force` to overwrite it. Use `--dry-run` to preview, or `--only <name>` to install just one. `/plan`, `/commit`, `/auto-review` and `/tdd` use each other's files, so they are installed, updated and skipped together: if you already have a `/commit` of your own, all four are skipped and the rest install. A skill *directory* symlinked outside `~/.claude/skills` is skipped with or without `--force` — clu will not write into a checkout you did not name; remove the symlink if you want clu's copy. Each skipped skill is named on stderr and the rest install normally; the run only fails when nothing is left to install (e.g. `--only <name>` on a symlinked skill) or a file cannot be written. A `--dry-run` that finds nothing to install lists what is in the way and exits 0.

After installing the skills, run `/clu-monitor` once in Claude Code to install a `SessionStart` hook. Every fresh session then arms a persistent Monitor on `clu watch --all --operator`, so wedges — stuck tools, blockers, refused gates, stalled claims — stream in live across every registered plan. The same hook also surfaces any **open blockers for the current project** — question, numbered options, and the `clu answer … --blocker` line — so a question raised before this session can be answered in it. Idempotent — re-running prints the current install status. Whether the hook is installed is read from `~/.claude/settings.json` itself, matched on the hook script's basename so a clu that moved is still recognised; the host database records only when it was installed. `clu install-hook --check` reports both without changing anything.

For a live in-session feed, `clu watch` streams state-machine events to stdout as they happen — one line per transition. It only tails forward — the cursor starts at the current end of the log — so it covers the running session, and your notify channels cover everything that fires while no session is alive. The `/clu-plan` skill arms `Monitor(command="clu watch --project . --plan <slug> --task-list", persistent=True)` automatically after `clu queue add`, so Claude-driven sessions get a live feed that populates the native TaskCreate UI hands-free. Add `--task-list` to emit `TASK_CREATE`/`TASK_UPDATE` protocol lines instead of text; omit it for plain-text output (compatible with `--json` for jq pipelines).

> **Caveat — the todo/task tools are off by default on newer models.** Claude Code 2.1.233 removed `TaskCreate` / `TaskGet` / `TaskUpdate` / `TaskList` / `TodoWrite` from the default toolset on Opus 4.8, Sonnet 5, Fable 5, Mythos 5, and anything newer. `--task-list` still streams correct protocol lines, but the agent has no task UI to put them in, so no tree appears. Set `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` in the `env` block of `~/.claude/settings.json` (or export it in your shell) and restart the session. The same switch is what makes the `TodoWrite` entry in the worker allowlist below mean anything — see `docs/operations.md` § "Task-list mode".

Where `clu watch` streams *events*, `clu top` is a `top`-like view of *processes* — one row per active worker showing what each is doing right now (phase progress, current command, last file write, last activity, heartbeat, PID liveness, last assistant line). A plan that's waiting on you surfaces as its own amber "blocked" row (the question + how long it's been waiting), and the header keeps running/blocked/dead tallies. The activity columns are read from each worker's own Claude Code transcript, so it's an independent check that workers are producing work rather than self-reporting it. It also surfaces **any live Claude session**, not just clu workers — your own interactive sessions show up as `sess` rows (named from the session's title), for registered projects plus any cwds you list in `session_dirs` (`~/.config/clu/config.json`). See `docs/operations.md` § "Watching workers — `clu top`".

<p align="center">
  <img src="docs/images/clu-top.png" alt="clu top — terminal dashboard of active workers" width="760">
</p>

`clu serve` puts that same `clu top` data — workers, blocked plans, and `SESS` rows alike — on a web page, with split / strip / phone layouts you cycle with `w` and a detail pane that tracks the cursor live. The detail view carries a scrolling activity feed — every assistant line, command, command output, file write, and `/code-review`-or-subagent spawn (an `agent` event), tailed incrementally from the selected session's transcript with sticky scroll — so fast-moving sessions are readable, not just glanceable. Localhost by default; `--lan` reaches it from your phone and flips on the full security layer at once (auto-generated token, Host-header allowlist for DNS-rebinding defense, auto self-signed HTTPS). Read-only, like everything else here. See `docs/operations.md` § "Serving the dashboard on the web — `clu serve`".

<p align="center">
  <img src="docs/images/clu-serve.png" alt="clu serve — read-only web dashboard of autonomous workers" width="760">
</p>

Don't have a live fleet to look at yet? `clu demo` stands up four synthetic `demo-*` workers — one busy, one idle, one blocked, one dead — driven through clu's real state pipeline, so the dashboards above light up with the exact rows you'd see in production. `clu demo --serve` also opens the web view in one shot. Ctrl-C (or `clu demo down`) tears the whole thing down; the demo fleet never notifies. It doubles as a verify-the-install smoke test.

(Optional) Install LaunchAgents / systemd units from `examples/` for cron-driven dispatch and inbound polling — see `docs/operations.md` for setup per backend (iMessage, Discord, or in-session-only).

(Optional, contributor-only) This repo uses [graphify](https://github.com/karpathy/graphify) to keep an up-to-date knowledge graph of the codebase at `graphify-out/` (god nodes, communities, surprising connections) so Claude Code can answer "where is X defined" without grepping the whole tree. The graph is regenerated on every code-touching commit by a local post-commit hook. Git doesn't track the hook itself or the local Claude settings, so each clone runs setup once:

```bash
pipx install graphifyy   # one-time, system-wide
graphify hook install    # post-commit + post-checkout regen (AST-only, no LLM)
graphify claude install  # CLAUDE.md section + PreToolUse hook to consult the graph
```

`graphify-out/` is gitignored — the graph is per-clone, not a committed artifact.

## Working with clu

`clu install-skill` ships two sets. The first is for working with clu:

- **`/clu-phase`** — the worker skill clu's dispatch invokes for each phase. Required for clu to function; you don't run it directly. The dispatch command in `.orchestrator.json` (see [Configure a project](#configure-a-project)) launches Claude with this skill so each phase honors the worker callback contract.
- **`/clu-plan`** — clu-format authorship: produces a master with `## Sessions index` table PLUS one sub-plan file per phase (the worker brief). Use this whenever you intend to dispatch the plan via `clu queue add`. Refuses with a pointer to `/plan` in non-clu projects.
- **`/clu-reply`** — explicit blocker reply for scripted or disambiguation contexts. Reply on your notify channel (the inbound poller routes it) or reach for `/clu-reply <plan-slug> <answer>` in-session. In-session reply is back without the inbox: the default `SessionStart` hook renders each open blocker's question and numbered options up front and tells the session to answer with `clu answer --project . --plan <slug> --blocker <q-N> <answer>`.
- **`/brainstorm`** — parallel-persona pre-planning, a frozen copy of a skill kept elsewhere. Launches 3-6 agents (UX, engineer, QA, …) in parallel to analyze a feature from different angles, then consolidates their outputs into a master plan. Useful before `/plan` or `/clu-plan` when the problem space is fuzzy and you'd rather explore than guess.
- **`/audit-skill`** — drift audit of a `SKILL.md` against the current code: finds stale counts, renamed commands, and references to things that no longer exist. Advisory — it produces a punch list, never auto-edits.
- **`/clu-monitor`** — one-shot setup skill that registers a `SessionStart` hook in `~/.claude/settings.json`. Every new session arms a persistent Monitor on clu's event stream and surfaces any open blockers for the project, so walking back to a session always has Claude already aware of what happened. Run once per machine; idempotent by deriving installed-ness from `settings.json` on every ask, so it can't nag you to install a hook you already have.

The plan-skill set comes unmodified from [smabe/plan-skill](https://github.com/smabe/plan-skill), at the commit recorded in `end_of_line/skills_files.json`. When plan-skill's main changes, a workflow here [opens a pull request](docs/operations.md#refreshing-the-plan-skill-set) with the new files:

- **`/plan`** — plans, approves, executes and finishes phased work in any project, without clu. Writes `plans/<slug>.md` for single-phase work, or a master plus one shard per phase. Does NOT produce the Sessions-index format clu's supervisor needs — for clu-dispatched plans use `/clu-plan`.
- **`/commit`** — commits one reviewed change with explicit paths and a written message. `/plan` commits each phase with it.
- **`/auto-review`** — an independent review of a diff by another model, with a record that `/commit` checks.
- **`/tdd`** — the test-first method that the agents `/plan` starts follow.

If you installed clu when `/plan` was a single file, that copy keeps working and is not updated until you run `clu install-skill`.

### Recommended workflow

For non-trivial work, the combo is **brainstorm → grill-me → clu-plan → clu**:

1. **`/brainstorm`** — parallel personas explore the design space and consolidate into a master plan.
2. **`/grill-me`** by Matt Pocock ([source](https://github.com/mattpocock/skills), installed separately) — interviews you relentlessly until each decision branch is resolved.
3. **`/clu-plan`** — commit the agreed approach to `plans/<slug>.md` PLUS one sub-plan file per phase, in the `## Sessions index` shape clu's parser expects. (Use `/plan` instead for solo human-driven work in a project that won't be clu-dispatched.)
4. **`clu init`** — hand it to clu, which dispatches each phase as a cold-context worker subprocess.

Each skill is independent — use one, all four, or none. The combo just makes ambitious work less likely to drift mid-flight. `/grill-me` is the only piece clu doesn't bundle; install it yourself when you want it.

### Minimum plan shape clu can orchestrate

If you skip the bundled `/clu-plan` and hand-roll a plan, clu's parser needs the master file (`plans/<slug>.md`) to contain a `## Sessions index` table:

| Session | Plan file | Scope | Effort |
|---|---|---|---|
| phase-a | `<slug>-phase-a.md` | one-line scope | time est |
| phase-b | `<slug>-phase-b.md` | one-line scope | time est |

Each row points to a sub-plan file in the same `plans/` directory. The bundled `/clu-plan` produces this shape (master + one sub-plan per phase) by default. `/plan` does NOT — its plans have no Sessions-index table, and it is the right choice only for solo human-driven projects you don't intend to dispatch through clu.

## Configure a project

Drop a `.orchestrator.json` at your project root. `clu init` prompts for notify config interactively; or write it by hand:

```json
{
  "plan_dir": "plans",
  "dispatch": {
    "kind": "shell",
    "command": "claude --print --permission-mode dontAsk --settings /Users/<you>/.config/clu/worker-settings.json --allowedTools \"Bash(clu *),Bash(git *),Bash(python3 *),Bash(gh *),Bash(command -v *),Edit,Write,TodoWrite,Task,Skill\" --max-budget-usd 5.00 '/clu-phase {plan_slug} {phase_id} {token} {state_file}'"
  },
  "test_command": "python3 -m unittest discover -s tests",
  "quality": { "verify_required": true },
  "notify": {
    "channels": [
      {"kind": "imessage", "to": "you@example.com"}
    ],
    "quiet_hours": ["22:00", "08:00"]
  }
}
```

That dispatch line is the least-privilege recipe: `dontAsk` auto-denies any
tool outside the `--allowedTools` list, and the `--settings` file — emitted
into `~/.config/clu/worker-settings.json` by `clu init` — wraps every worker
shell command in the OS sandbox (Seatbelt on macOS): writes confined to the
worktree, network to an allowlist, `clu` itself exempt so callbacks and
notifications keep working. A worker that gets denied raises a `clu block`
question instead of wedging, and `clu doctor` warns if a config still
carries `bypassPermissions`. Full recipe with per-entry rationale:
`docs/operations.md` § "Hardened worker dispatch"; copy-paste template:
[`examples/hardened.orchestrator.json`](examples/hardened.orchestrator.json).

Three notification modes — pick one or combine:

- **iMessage (macOS):** `{"kind": "imessage", "to": "<your-handle>"}`. Requires Full Disk Access for the pipx venv python and the inbound LaunchAgent (`examples/clu.inbound.plist`).
- **Discord (any OS):** `{"kind": "discord", "bot_token": "...", "user_id": "..."}`. Bot DMs you directly; inbound poller in `examples/clu.discord_inbound.plist` / `examples/clu-discord-inbound.service`. See `docs/operations.md` for the Discord app setup walkthrough.
- **Fully silent:** `"channels": []` — no outbound sends at all. With the inbox hook retired this means events reach you ONLY through a live `clu watch` Monitor; anything that fires with no session running is visible just in `clu state dump`. Use it for local-only work where you are watching.

Other config fields:

- `dispatch.command` gets `{plan_slug}`, `{phase_id}`, `{token}`, `{state_file}`, `{project}` substituted (all shlex-quoted) before launching.
- `dispatch.path` (optional) — colon-separated PATH for the worker subprocess. `~` is expanded per segment. Empty/unset = inherit parent env.
- `quiet_hours` is `[start, end]` in local wall-clock time; wraps overnight. Omit it (the default) and nothing is ever gated. Halt and quota-stuck notifications bypass it when set (see `notify.QUIET_HOURS_BYPASS_KINDS`). A gated notification is dropped, not queued — prefer your client's own do-not-disturb if you want the message to survive the night.
- `clu --no-notify <cmd>` suppresses outbound sends for a single invocation (debug/dry-run). `clu notify-test` fires a test notification through all configured channels.
- `keep_remote_branches` (default `false`) — when `false`, archive cleanup deletes `origin/<branch>` after merge and `clu ship --direct` skips the feature-branch push entirely (main carries the work). Set to `true` to preserve worker branches on the remote for audit / external tooling.

The dispatch command above launches Claude with the `/clu-phase` skill. Run `clu install-skill` to drop it into `~/.claude/skills/clu-phase/SKILL.md`, or write your own equivalent — anything that honors the worker callback contract (always call `clu complete` or `clu block` before exiting) will work.

**Coolant integration (optional).** If the [coolant](https://github.com/todd-w-shaffer/coolant) plugin is installed, clu auto-discovers its scripts under `~/.claude/plugins/cache/.../coolant/<version>/scripts/` and emits agent-start/agent-stop events on every worker dispatch + claim release. This makes clu workers visible to coolant's parallel-mode gating math (`gate.sh` caps `go test` / `vitest` etc. against active agent count). Override the discover path with `coolant.script_dir` in `.orchestrator.json`, or set `coolant.enabled: false` to opt out per-project. `clu doctor` reports the resolved state.

## Bootstrap a plan

Write a master plan with a `## Sessions index` table (this is the `/clu-plan` skill's convention):

```markdown
# my-feature

## Sessions index

| Session | Plan file | Scope | Effort |
|---|---|---|---|
| Design | `my-feature-design-block.md` | Decide approach | 30m |
| Implement | `my-feature-impl.md` | Write the thing | 1h |
```

Then init and let cron drive:

```bash
clu init --project ~/projects/my-repo --plan my-feature
clu              # bare command = fleet view across every registered plan
```

Concurrent plans in the same project stomp each other's diffs by default. Add `--worktree` at init to isolate a plan in its own `git worktree` on branch `clu/<slug>`:

```bash
clu init --project ~/projects/my-repo --plan my-feature --worktree
# After it ships, clean up:
clu worktree gc --project ~/projects/my-repo --confirm --delete-branch
```

## macOS LaunchAgents

Two daemons:

```bash
# Inbound iMessage poller — watches chat.db for your replies to blockers
cp examples/clu.inbound.plist ~/Library/LaunchAgents/com.clu.inbound.plist
# Edit ProgramArguments[0] to point at your pipx venv python
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.inbound.plist

# Tick driver — fires every 30s (fallback cadence; `clu complete` push-dispatches the next tick directly), advances every registered plan via `clu tick-all`
cp examples/clu.tick.plist ~/Library/LaunchAgents/com.clu.tick.plist
# Verify ProgramArguments[0] matches `which clu` in your shell (default: ~/.local/bin/clu)
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.clu.tick.plist
```

Logs land at `/tmp/clu-inbound.{out,err}` and `/tmp/clu-tick.{out,err}`.

An optional third agent, `examples/clu.sessions.plist`, runs `clu sessions --notify` once at login, to tell you which `/plan` plans a restart left without a session. See `docs/operations.md` § "Login check" to install it.

## Worker contract

A worker is a process clu spawns for one phase. The included `/clu-phase` skill (a Claude Code skill) handles the contract automatically; if you want to plug a different worker in, the rules are:

| Step | Call |
|---|---|
| Success | `clu complete --project P --plan S --phase X --token T [--commit SHA ...]` |
| Need user input | `clu block --project P --plan S --phase X --token T --question "..." --option A --option B [--context "..."]` |
| Spawn a follow-up | `clu spawn --project P --plan S --phase X --token T --source <kind> --title "..."` |
| Still alive (long phases) | `clu heartbeat --project P --plan S --phase X --token T` |
| Active-tool window (Claude Code) | `clu activity --plan S --phase X --token T --start-bash` (wired as `PreToolUse(Bash)`) and `--end-bash` (wired as `PostToolUse(Bash)`) — stamps `active_tool_started_at`, which scopes stuck-tool detection and holds the idle watchdog while a Bash call runs. The stamp is believed only while FRESH (bounded by `stuck_tool_threshold_seconds`): `PostToolUse` does not fire for a command that exits non-zero, so an unbounded stamp would let one failing test run silence the watchdog for the rest of the phase |
| Going quiet on purpose | `clu quiet-span --plan S --phase X --token T --reason code-review --expected-minutes 20` — a review or a full test gate looks exactly like a wedge from outside, so the worker says so and the idle watchdog holds its alert. A **lease, not a pair**: it expires on clu's clock (capped by `worker_quiet_span_ceiling_minutes`, default 45) whether or not `--end` is ever called, so a worker that dies mid-review can't leave the watchdog deaf |
| Quality gate (before `complete`) | `clu verify --token T` (runs `quality.verify_command` from `.orchestrator.json`) and `clu attest --token T --simplify` (after `/code-review`); both stamp `current_claim.attestations.*` so `complete` doesn't refuse with exit code 7 (`STATUS_TRANSITION`) |
| Read prior answered blocker (resume) | `clu prior-blocker --project P --plan S --phase X --token T` |

Every worker callback validates `--token` against the live claim — `clu` rejects forged tokens with exit code 4 (`CLAIM_MISMATCH`). Never exit without calling `complete` or `block`, or the lease expires (default 60 min, effort-scaled per phase via `plan_parser.parse_effort_minutes` so a `4h` phase gets a proportionally longer TTL) and your phase's attempts counter ticks toward the halt cap.

If a worker calls `clu block`, clu releases the claim and sends an iMessage. When you reply, the inbound poller routes the answer back, the supervisor consumes it on the next tick, and re-dispatches the phase — the resume-aware worker reads the answered blocker from state and continues with your choice.

The bundled skill also encodes **10 universal quality mandates** — TDD before logic changes, structured commit messages, `command -v` fallbacks for external tools, re-running the project's primary check from a fresh process before `clu complete`, and so on. See `end_of_line/skills/clu-phase/SKILL.md` for the full list. Each mandate earned its slot by capturing a witnessed failure mode from real worker sessions, not hypothetical good advice. Project-specific rules (test framework, naming conventions, files to avoid) layer on top via your project's `CLAUDE.md`.

Workers can also chain a follow-up plan into the project queue mid-phase via `clu queue add <slug> --token <T> --plan <source-plan> --phase <source-phase>`. The new plan lands in the queue with lineage stamped (which plan, which phase, a fingerprinted token — the raw token is never persisted). Per-phase cap is 3 by default (`max_queue_adds_per_phase` in the plan's config block). See [`docs/contract.md`](docs/contract.md) for the full worker-enqueue contract.

## Operator commands

| Command | Purpose |
|---|---|
| `clu` | Fleet view across every registered plan |
| `clu init` | Create a new plan's state in the project database (auto-registers) |
| `clu list` | List plans on this host (name + project path) |
| `clu register` / `clu unregister` | Manual registry edits |
| `clu status` | Pretty-print one plan's current state, with a `Reason:` line for paused/halted plans |
| `clu logs [--follow]` | Tail the active worker's log (falls back to the newest log if idle) |
| `clu watch [--plan SLUG\|--all] [--json] [--verbose] [--interval N] [--task-list]` | Stream state-machine events live — one line per transition. Default: every plan in the CWD project. SIGINT exits cleanly. Pair with Claude's `Monitor` tool for an in-session live feed. `--task-list` emits `TASK_CREATE`/`TASK_UPDATE` protocol lines for Claude's native TaskCreate UI (mutually exclusive with `--json`/`--all`) . On Opus 4.8 / Sonnet 5 / Fable 5 / Mythos 5 and newer, that UI needs `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` |
| `clu top [--project P] [--once] [--interval N] [--cols K,…]` | Read-only `top`-like dashboard of every active worker: phase, start elapsed, last command, last file write, last activity, heartbeat age, PID liveness, last assistant line. Plans waiting on you show as amber "blocked" rows (question + wait time); non-clu Claude sessions (your own interactive ones) show as `sess` rows for registered projects + any `session_dirs` cwds; the header tallies running/blocked/dead/sessions. Curses live view (`q` quits, `w` toggles detail); `--once` prints a plain snapshot. `--cols` picks a metric subset — beyond the 8 defaults, the modular extras `health` (one fused green/amber/red glyph for PID+ACT+heartbeat+stuck), `tokens`, `attempts` (X/max before halt), `lease` (countdown), and `progress` (phase X/N). Activity is read from each worker's Claude Code transcript — an independent check that workers are producing work, not just claiming to |
| `clu sessions [--notify]` | List the sessions of plans that plan-skill's `/plan` runs, across registered projects + any `session_dirs`: running, waiting, idle, restarting or stopped, with the command to attach or resume. Read-only. `--notify` sends one message naming the unfinished plans without a running session; an optional LaunchAgent runs it once at login (`docs/operations.md` § "Plan sessions — `clu sessions`") |
| `clu serve [--port P] [--project P] [--no-transcript] [--lan] [--host H] [--cert F --key F] [--http]` | Self-host the `clu top` dashboard as a read-only web page (`GET /` + a polled `GET /api/workers`) with split / strip / phone layouts (`w` cycles, `↑↓`/`jk` select). Same rows as `clu top` (workers, blocked, `SESS`); the detail pane streams the selected session's transcript feed — assistant lines, commands, writes, and `agent` events (`/code-review` + subagent spawns). Localhost-only by default; `--lan` binds one auto-detected LAN IP and flips on the full security layer at once — auto-generated token (`/login?token=` → `HttpOnly; SameSite=Strict; Secure` cookie, or `Bearer`), Host-header allowlist (`421` cross-origin, DNS-rebinding defense), and auto self-signed HTTPS. `--no-transcript` omits command/SAYING/write content; `--http` opts into LAN cleartext |
| `clu demo [down] [--serve]` | Verify-the-install smoke test: stand up four synthetic `demo-*` workers (busy / idle / blocked / dead) through clu's real pipeline so `clu top` / `clu serve` light up with production-shaped rows. `--serve` also opens the web dashboard. Ctrl-C or `clu demo down` tears it down; the demo fleet never notifies |
| `clu tick [--project P]` | One supervisor decision step on one plan; spawns a worker if a phase is ready. `--project` scopes to all registered plans in one project (push-dispatch from `clu complete` uses this). `--dry-tick` skips spawn (debug only) |
| `clu tick-all` | Tick every registered plan once (host-scoped; what cron runs) |
| `clu answer [--project P] [--plan S] [--blocker q-N] <text\|index>` | Resolve a blocker by hand (instead of via iMessage). `--project` scopes resolution to one project (omitted → host-wide). To address one blocker exactly, pass `--project` + `--plan` + `--blocker` together (all three required); a digit then picks that blocker's option and non-numeric text stores verbatim |
| `clu pause [--reason ...]` | Halt dispatching new phases |
| `clu resume` | Un-pause |
| `clu retry [--phase X]` | Clear max-attempts on a halted phase and resume |
| `clu queue add\|list\|remove ...` | Operator-only plan-queue management. `queue add <slug>` enqueues a plan for cron dispatch; subsequent ticks pop it and init concurrently |
| `clu release-claim [--force] [--reason ...] [--reset-attempts]` | Escape hatch when a worker dies holding the lease. `--reset-attempts` zeroes the attempt counter so the next dispatch starts fresh (use when the abort is operator-fault, not worker-fault) |
| `clu force-complete --project P --plan S --phase X [--commit SHA]` | Operator marks a phase done after a worker died with its work on disk. Bypasses token validation, releases any active claim, emits both `EVENT_OPERATOR_FORCE_COMPLETE` + `EVENT_PHASE_COMPLETED` so the next tick advances the plan normally |
| `clu extend-lease --project P --plan S MINUTES` | Add N minutes to the live claim's lease without touching the worker. Anchors from `max(now, current_expires)` so it's safe to call on an already-expired claim |
| `clu task-done <task_id>` | Mark a spawned follow-up done |
| `clu blockers list \| show` | Read-only inspection: `list` shows every open blocker for a plan (id, phase, question, numbered options); `show <id>` prints the full payload plus related events |
| `clu ship --project P --plan X [--direct \| --as-pr] [--check] [--yes] [--approved]` | One-action post-worker integration: validate, merge to main (or open PR), push, trigger archive. Mode default from `.orchestrator.json` `dispatch.ship_mode`. Without `--yes`, prints preview. `--approved` lands the merge in a repo whose commit hooks gate code review — direct mode only, one merge, typed every time |
| `clu ship --project P --all-done [--direct \| --as-pr] [--yes] [--approved]` | Batch ship for every DONE plan with an unmerged branch, behind one `--yes`. Per-plan failures don't halt the batch — a code-review-gate refusal does, since the rest would be refused for the same reason |
| `clu validate --project P [--batch B \| --branches a,b]` | Operator-on-demand dry-merge of one or more branches. Mode-agnostic; shared by `clu ship --check`. `clu integrate` is a deprecation alias |
| `clu verify --project P --plan S --phase X --token T` | Run the project's verify command (`.orchestrator.json` `quality.verify_command`, falling back to `quality.test_command`) and stamp `current_claim.attestations.verify` on success. Quality-gate input for `clu complete` |
| `clu attest --project P --plan S --phase X --token T --simplify` | Stamp `current_claim.attestations.simplify` against the current worktree HEAD. Required before `clu complete` when the simplify gate fires (diff exceeds threshold). Additional flavors land on `--<name>` |
| `clu archive --project P --plan S` | Post-ship cleanup: removes the clu-managed worktree + branch (when reachable from origin) AND `git mv plans/<slug>*.md plans/archive/<slug>/` + commits the rename atomically. Idempotent on the file-move step |
| `clu migrate-archive --project P [--dry-run]` | One-shot migration helper for projects on the old flat `plans/shipped/` layout — moves each shipped plan into `plans/archive/<master-slug>/`, committing one rename per master |
| `clu install-skill [--force] [--dry-run] [--only <name>] [--list]` | (Re-)install the bundled skills into `~/.claude/skills/`. `--only <name>` installs one, with the rest of its set if it is in one; a copy clu installed is updated as is, and `--force` is only needed to overwrite a file you edited or clu did not write; a skill directory symlinked outside `~/.claude/skills` is skipped either way; skips are named on stderr, with the run failing only when they leave nothing to install (a `--dry-run` does not fail then) or a file cannot be written; `--list` enumerates bundled skills and exits |
| `clu install-hook [--inbox] [--check]` / `clu uninstall-hook` | Register or remove the `SessionStart` hook in `~/.claude/settings.json` that arms the operator dashboard. `--inbox` additionally wires the retired `UserPromptSubmit` inbox surface. `--check` reports which clu hooks `settings.json` installs and when each was recorded, writing nothing. Entries are matched by the hook script's basename, so a reinstalled clu recognises its own hook instead of appending a duplicate. `/clu-monitor` is the user-facing wrapper |
| `clu doctor --project P` | Smoke-test what a worker subprocess sees (PATH + resolved binary locations, channel handles, coolant integration). No state writes |
| `clu notify-test --project P` | Fire a test notification through every configured channel; reports per-channel send status. Smoke-test after credential setup |
| `clu unregister --all-archived [--dry-run]` | Batch-prune registry entries whose master plan file no longer exists. `--dry-run` previews without mutating |
| `clu worktree gc [--project P] [--confirm] [--delete-branch] [--include-archived]` | List or remove worktrees of done/halted plans. Default is dry-run; `--confirm` runs `git worktree remove --force` (and `--delete-branch` adds `git branch -D`) |
| `clu worktree attach --project P --plan S [PATH] [--branch B] [--base-ref REF]` | Retrofit a worktree onto a plan that was init'd without one |
| `clu worktree reattach --project P --plan S` | Recovery: re-create the worktree dir from the path + branch already recorded in `state.worktree` (use after an external `git worktree remove`) |

## State schema

Sketch of the state document `clu state dump` prints — the projection of the
`plans` / `claims` / `blockers` / `spawned_tasks` / `events` tables. See
`docs/contract.md` for the tables and the full document:

```json
{
  "schema_version": 1,
  "plan_slug": "my-feature",
  "status": "running",
  "current_claim": {"phase_id": "design", "claimed_by": "session-...", "lease_expires": "..."},
  "blockers": [{"id": "q-1", "phase_id": "design", "question": "...", "answer": null}],
  "spawned_tasks": [{"id": "task-1", "source": "simplify", "title": "...", "status": "pending"}],
  "events": [{"ts": "...", "type": "phase_completed", "phase": "design"}],
  "config": {"lease_ttl_minutes": 60, "blocked_question_sla_hours": 24, "max_attempts_per_phase": 3, "stalled_heartbeat_minutes": 10}
}
```

## Repo layout

```
end_of_line/          # the package (cli, supervisor, db, plan_store, state, notify, dispatch, …)
end_of_line/skills/   # bundled skills, installed via `clu install-skill`; plan, commit, auto-review and tdd are copies, edited in plan-skill
end_of_line/skills_licenses/ # license and credits of those copies
end_of_line/hooks/    # bundled SessionStart hook (arms the operator dashboard) + the retired inbox-surface script
scripts/              # maintenance: refresh the plan-skill copies, regenerate the skill manifest, check the wheel, parallel tests, canary
.github/workflows/    # opens the pull request that refreshes the plan-skill copies
tests/                # unittest suite
plans/                # active plan files (dogfooded — this repo uses clu on itself)
plans/archive/<slug>/ # shipped plans, nested by master slug — receipts that the system runs on itself
docs/                 # architecture, reference, operations, conventions, contract
docs/history/         # pre-Day-1 brainstorms (frozen, read-only)
examples/             # .orchestrator.json template, LaunchAgent plists, fake-worker.sh for smoke testing
```

## Contributing

Run the suite with `python3 -m unittest discover -s tests` (the canonical
gate, ~2min) or `python3 scripts/partest.py` for iteration (~25s — the same
modules sharded across processes, with a count-parity guard against
discover so a green run can't quietly cover less).

A three-tool pre-commit gate lives at `.githooks/pre-commit-local`:

- **Ruff** — lint (E + W + F + I + UP) on staged files only. Brownfield-friendly: pre-existing violations in unmodified files are tolerated, but touching a violation-laden file surfaces them (boy-scout rule). Format is not gated; run `ruff format` ad-hoc when desired.
- **basedpyright** — basic-mode type check; the repo is at zero errors (#89) and any error fails the commit. The clean-clone canary and the worker verify gate enforce the same zero.
- **jscpd** — duplication scan on `end_of_line/` (min 75 tokens / 10 lines, tests excluded since `CluTestCase` boilerplate is similar by design).

Per-stage opt-out via env: `RUFF_SKIP=1 git commit ...`, `PYRIGHT_SKIP=1`, `JSCPD_SKIP=1`. Install the dev tooling via `pipx install ruff basedpyright` (match basedpyright to the exact pin in `pyproject.toml`'s dev extra — version skew shows up as "passes locally, canary disagrees") and ensure `npx` is on `$PATH` for jscpd — that keeps the stdlib-only runtime promise intact.

The hook is wired through the project-local extension point of a personal `pre-commit` harness, not via `core.hooksPath`. To run the gate on a fresh clone, drop a one-line `.git/hooks/pre-commit` that execs the project-local script:

```bash
printf '#!/usr/bin/env bash\nexec ./.githooks/pre-commit-local\n' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

## License

[MIT](LICENSE). The `/plan`, `/commit`, `/auto-review` and `/tdd` skills come from [plan-skill](https://github.com/smabe/plan-skill), also MIT; its license and credits are in [`end_of_line/skills_licenses/plan-skill/`](end_of_line/skills_licenses/plan-skill/), and `/tdd` carries the notices of the two projects it adapts in its own folder.

## Naming

[Tron](https://en.wikipedia.org/wiki/Tron). The binary is `clu` after the supervisor program; "end of line" is what MCP says when terminating a process.
