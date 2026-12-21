# plan-skill-p1 — clu doctor reports rewritten worker commands

Phase p1 makes `clu doctor` name each allowed worker command that RTK's hook would rewrite into something the allowlist does not cover, and documents the trap.

## Current state
Current: complete; commit pending. Codex review approved in round 3
Validated at: 97a1ed577e76d7c2b21779024f2221f26ae5018a
Next: none
Blockers: none
Validation: 2595 tests OK (2588 before), basedpyright 0 errors, ruff clean. With real rtk and real settings, the pre-repair allowlist lists the missing entries (git, ls, read, gh, basedpyright, grep, find, wc) and today's allowlist prints nothing new. Order unverified for: missing `rtk` (the red was FileNotFoundError), six of eight unusable-settings shapes (crashes, not assertions), and four cases that passed on first run. No test covers `disableAllHooks` precedence between files.

## Locked decisions
- The check never runs a hook. Hooks have side effects. It recognizes RTK's hook by a command that runs an executable named `rtk`, with or without a path, followed by `hook claude` (here it is registered as `"$HOME"/.claude/hooks/rtk hook claude`) and asks `rtk rewrite "<command>"`, which RTK documents as the query hooks use. It stays silent about hooks it does not recognize, about a missing `rtk`, and about templates it cannot parse, like doctor's other dispatch checks.
- `clu doctor` stays read-only.
- It samples two sets: commands for each allowed `Bash(...)` prefix, and a short fixed list that Claude Code allows without an entry until a hook rewrites them (`ls`, `cat`, `grep`, `find`, `wc`).

## Entry conditions
- Repo: end-of-line. Follow its CLAUDE.md: tests first, `ExitCode`, isolated registry in tests.
- Cause, verified 2026-12-21: Claude Code matches permission rules against the hook's rewritten command. RTK turns `git status` into `rtk git status`, which `Bash(git *)` does not match, so a `dontAsk` worker is denied `git status`, `diff`, `log`, `ls` and `cat`, and `git commit` is rewritten the same way.
- `rtk rewrite` can exit 3 as well as 0 when it rewrites. Compare its output, not its status.
- In the end-of-line main checkout RTK also returns "allow" for git and gh, so a check there can hide what a worktree worker sees. The rewrite query does not have this problem.

## Work
- Scope trace: DIRECT — the first item of the agreed order
- `end_of_line/cli.py` — add the check beside `_print_dispatch_permission_health`: for a `dontAsk` template with a parsed `--allowedTools`, find a PreToolUse hook covering Bash in the settings a worker loads, sample the two sets above, and print the allowlist entries to add
- `tests/test_doctor.py` — cases listed in Test scope, with `rtk` and settings stubbed
- `docs/operations.md` — in "Hardened worker dispatch", say that a hook which rewrites commands needs its rewritten forms allowed, and give the RTK entries

## Decisions & findings
Commands RTK rewrote when sampled: git, gh, ls, cat (to `rtk read`), grep, find, wc, basedpyright. Not rewritten bare: clu, python3. RTK rewrites some commands only with certain arguments (`python3 -m pytest`, `cargo test`), and one sample per rule does not see those; the docs say so.
Test scope additions, accepted: settings file locations, matcher forms, flag spellings, unusable settings, an entry named once, and the extra quiet cases; each is a way to a false warning, a missed hook or a crash.

Review: doctor must run only an `rtk` from the operator's own PATH. `dispatch.path` is project configuration and could name a planted one, which would run outside the sandbox.

## Failure modes to anticipate
- Warning merely because a Bash hook exists; five unrelated ones exist on this machine. Warn only on a rewrite that no entry matches.
- Tests reaching the real `rtk` or the real home. Stub both.

## Test scope
- Seams: `clu doctor` output for a project config, with stubbed settings and `rtk`
- Covered: `tests/test_doctor.py` — quiet on the hardened recipe and on unparseable templates
- Extend: `tests/test_doctor.py` — `DispatchPermissionHealthTestCase` gains the rewriting-hook cases
- New: warns and names the missing entry; quiet when the rewritten form is allowed; quiet for an unknown hook, a missing `rtk`, and a template that is not `dontAsk`
- Retire: none
- Runner: `python3 -m unittest tests.test_doctor`

## Done criteria
- With the allowlist as it was before 2026-12-21 and RTK's hook registered, `clu doctor` prints the missing `Bash(rtk git *)`, `Bash(rtk ls *)` and `Bash(rtk read *)` entries; with today's allowlist it prints nothing new. Proved by the new tests and by one run of each against a temporary config on this machine.
- `python3 -m unittest discover -s tests` and `basedpyright` pass.
