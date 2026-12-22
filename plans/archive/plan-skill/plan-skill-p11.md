# plan-skill-p11 — clu lists plan sessions and reports stopped ones at login

Phase p11 adds `clu sessions`, which lists plan sessions across the operator's projects when asked, and an optional check that runs once at login and sends one message if a restart left plans without a session.

## Current state
Current: complete, committed in end-of-line as "Add clu sessions and a check at login"
Next: none
Blockers: none
Validation: 2709 tests pass on Python 3.14 and 3.11; basedpyright, ruff and `plutil -lint` pass. Codex approved after two rounds. On the operator's Mac on 2026-12-22, with real sessions in the trial repository: `clu sessions` read `waiting`, `running` and `stopped` as they were; `--notify` sent one Discord message with the resume command; the installed LaunchAgent sent nothing while a session was open, sent one message when started by hand after it was stopped, and exited with 0. It stays installed, and `session_dirs` now covers the other repositories that hold plans. A real restart was not tried

## Locked decisions
- No polling (operator, 2026-12-21: do not spend laptop CPU on waits and wakeups). Nothing runs on an interval, and no process stays running. The login check is a LaunchAgent with `RunAtLoad` and no `StartInterval`, `KeepAlive` or calendar time.
- Sources: plan-skill's record (`plan-worktree.<slug>.path`, `.branch`, `.launcher` in each project's Git config; no `.launcher` means Orca) and `claude agents --json --all`. clu never reads `~/.claude/jobs` and never puts /plan plans in its registry, where every tick would fail on them.
- A plan's sessions are the rows whose `cwd` is the recorded path or a folder below it.
- State words, the same as plan-skill's `status`. A row is live when it has a process and its `state` is not `failed`. Live rows decide; only when there are none does the most recent row count. First match wins:

| Rows for the path | Word |
|---|---|
| a live row with `status: waiting` or `state: blocked` | `waiting` |
| a live row with `status: busy` | `running` |
| any other live row | `idle` |
| none live; newest has `state: blocked` | `waiting` |
| none live; newest has `state: working` | `restarting`; Claude Code restarts a crashed session within about 30 s |
| none live otherwise, or no row | `stopped` |


- Several live rows are normal: a `claude --print` run inside the worktree is listed like a session. The list shows the count.
- A plan whose files are archived on the landing branch is listed as finished, or abandoned when its master says so, whatever its sessions read.
- `clu sessions --notify` makes one pass and sends one message naming every unfinished plan that has no live session: those that read `stopped`, and those that read `waiting` with no live row, such as one left at the ship question by a restart. It sends nothing when there are none. The command given is `resume` for a stopped `claude` plan and `claude attach <id>` for a waiting one. For an Orca plan it says to open the plan's workspace in Orca, which restores its own session; Orca may not have started when the login check runs, and a `resume` then could put two sessions on one plan. For a record that says `print`, it gives `cd <path> && claude '/plan <slug>'`. If a plan reads `restarting`, the pass looks once more after 60 seconds and counts it as `stopped` if it has not changed. It keeps no state, so a plan left alone is named again at the next login.
- A failed send must be visible to this pass. Today `DiscordNotifier.send` swallows every error and `notify.notify` still returns True. `DiscordNotifier` gains a `send_or_raise` that `send` wraps, and `notify.notify` gains an opt-in `strict` argument that uses it and returns False when no channel sent. `send_or_raise` also raises when Discord returns no message id, as after a second rate limit. A channel without `send_or_raise`, such as iMessage, whose `send` always returns None, counts as sent when `send` does not raise. Strict mode catches any error rather than only today's two kinds. Existing callers keep today's behaviour.
- clu only reports. It does not answer, restart or stop a session.
- A failed or unreadable `claude agents` call sends nothing and exits nonzero. It is never read as "all sessions stopped".
- `clu tick-all` and the host database are not involved.

## Entry conditions
- p6 done, so real records exist.
- `com.clu.tick` is disabled on this machine, and enabling it also turns unattended dispatch back on. The login check has its own LaunchAgent.
- Folders covered: registered project roots plus the existing `session_dirs` setting. That setting lists only end-of-line and HealthData today; add plan-skill, abe-skills and the other repositories that hold plans.

## Work
- Scope trace: DIRECT — tracking the automated sessions
- `end_of_line/plan_sessions.py` — new: read the records and session list, and work out each plan's word
- `end_of_line/cli.py` — `clu sessions`, and `--notify`
- `end_of_line/notify.py` — one kind, for plans without a session; the `strict` argument
- `end_of_line/notify_discord.py` — `send_or_raise`
- `tests/test_plan_sessions.py` — new
- `docs/operations.md` — the command and the login LaunchAgent
- `README.md` — the command

## Decisions & findings
- Other events need no check from clu: `clu sessions` and `/plan` show a session that needs an answer, and Claude Code itself alerts the phone of a user who has Remote Control and its push setting on, as the operator does; `/plan ship` sends its own result; Claude Code restarts a crashed session itself. A restart of the Mac is the case nothing else reports.
- Known gap, accepted to avoid polling: a session that stops for another reason while the Mac stays on is seen only in `clu sessions`, in the bare `/plan` list, or at the next login. A plain-text question in an Orca session reads `idle`.
- Checked in audit with simulated records: after a restart the session list works from disk without starting a background service, interrupted sessions list as `failed`, and waiting ones stay `blocked` with no process. A real restart was not tested.
- Folders added to `session_dirs` also appear in `clu top` and `clu serve`.
- A LaunchAgent has a minimal PATH, so it sets one that finds `claude`, `git` and `clu`.
- Where the word table and `plan-worktree.sh status` differed, the script won: a worktree whose folder is gone reads `failed`, and a plan that is being started or removed is not one that lost its session.
- `clu sessions` fails when the host database or the global config cannot be read; other commands still read both as empty.
- After each 60-second wait the plans are read again. When no channel would take the message, there is no wait.
- Test-first order is unverified for four cases that passed at once (only the newest ended session counts, an old failed session beside a live one, a reused slug, several plans in one message), and some error cases first failed with an exception rather than an assertion.

## Failure modes to anticipate
- The network is not up yet at login, so the message fails. The pass makes one more attempt after 60 seconds if nothing was sent, then logs the failure and exits.

## Test scope
- Seams: `clu sessions` output and messages sent, with fixture repos, a fake `claude` and a stub channel
- Covered: `tests/test_notify.py` — routing by kind; `tests/test_notify_discord.py` — `send` keeps swallowing errors
- Extend: none
- New: one case per row of the table; an old failed row beside a live one; a second live row; finished and abandoned plans; a record without `.launcher`; several plans in one message; none without a session sends nothing; a blocked row without a process is named and one with a process is not; an Orca plan gets the Orca wording; `restarting` that recovers and that does not; failed `claude` call; a failed send tried once more, using the real `DiscordNotifier` with a failing HTTP layer; a Discord send without a message id counts as not sent; a strict iMessage send, with the real sending stubbed, is attempted once and counts as sent; the wording for a `print` record
- Retire: none
- Runner: `python3 -m unittest tests.test_plan_sessions`

## Done criteria
- With a real plan session in a trusted scratch repo that sets `plan-worktree.launcher=claude`, and a temporary config, `clu sessions` shows it running. After it is stopped, `clu sessions --notify` sends one message with the resume command.
- The installed LaunchAgent, started once by hand with `launchctl kickstart`, does the same and exits (the scratch repo is added to the real `session_dirs` for this and removed after; it sends one real Discord message), and its plist holds no interval, calendar or keep-alive entry.
- `python3 -m unittest discover -s tests` and `basedpyright` pass.
