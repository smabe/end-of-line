# Conventions

clu is a small package with a few load-bearing rules that aren't visible
from any one file. Skip them and you'll either silently break a
projection, leak state into the host filesystem, or hand a worker a
forged-token escape hatch. Read this before changing logic; refer back
to it during review.

Reference cross-links: [`contract.md`](contract.md) owns the state
schema and worker callback shape; [`reference.md`](reference.md) owns
per-module API; [`architecture.md`](architecture.md) owns the process
model. This doc owns the project-private *policies* that those
references don't capture.

## TDD discipline

Every logic change starts with a failing test. New behavior, bug fix,
refactor that crosses a public surface — all of it. The pattern is AAA
(arrange / act / assert), one assertion per behavior, no shared
fixtures between unrelated cases. Tests live in `tests/test_*.py` and
the suite is `unittest`, not pytest (`python3 -m unittest discover -s
tests`).

`tests/test_worker_callbacks.py::WorkerCallbackTestCase.setUp` is the
canonical factory template: it spins a `tempfile.TemporaryDirectory`,
calls `tests.isolate_registry(self, tmp_path)`, lays out a minimal
`plans/<plan>.md`, `git init`s a real repo so SHA validation can pass,
runs `main(["init", ...])` to create the plan's state, and finally calls
`st.claim_phase(data, "a", lease_minutes=30)` to mint a token. Any new
test that needs a "phase under an active claim" should follow that
shape — git init, isolate registry, init plan, claim phase. Copy it
rather than improvising; the dance is load-bearing because the worker
callbacks check the live claim, the SHA against `git cat-file`, and the
schema version of the plan's state in that order.

After a multi-file change, run the whole suite (`python3 -m unittest
discover -s tests`) before commit. A green subset can hide a broken
projection — `completed_phase_ids` is the obvious example, since it
reads the event log and a typo'd event type compiles fine but
silently drops phases.

## `/code-review` after non-trivial work

Once a change is green, run `/code-review` before committing anything
bigger than a typo or a rename. The skill reviews the diff for reuse,
quality, and efficiency, and either fixes the issues in place or
flags them. The Day-1 pass through the security commits collapsed nine
near-identical error sites into the `_die(ExitCode.X, msg)` helper,
cut suite runtime roughly in half by removing redundant fixture
churn, and surfaced two genuine bugs in passing. The rule of thumb:
if the diff touched more than one file or added more than ~30 lines,
`/code-review` pays its own rent. It's the loop that keeps the codebase
from drifting toward "every command does the same dance in slightly
different ways."

## Structured commit format

Commit messages have a fixed shape — title under 70 chars, then four
sections, then the trailer:

```
Title under 70 chars

Why
<1-3 sentences on motivation, not changelog>

What's new
- <user-visible behavior>

Under the hood
- <implementation notes>

Tests
<count / what's covered>

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
```

The format exists because future-you (or a phase worker on Day 6)
will read `git log --oneline` and need to know *why* a change shipped,
not just what changed. The diff already tells you what. See `2ab6711`
("Day 2.7: clu pause / resume / retry lifecycle commands") for a
representative example. The `Tests` line is non-negotiable — if a
commit has no test coverage, write that explicitly ("Tests: none —
docs-only change") rather than omitting the section.

## `ExitCode` enum, never bare ints

CLI commands return integers, but those integers are never written as
literals. The `end_of_line.cli.ExitCode` IntEnum names every code
clu can return:

| Code | Name | Meaning |
|---:|---|---|
| 0 | `OK` | Success |
| 1 | `GENERIC` | Catch-all error |
| 2 | `INVALID_SLUG` | Slug failed `validate_slug` |
| 3 | `BAD_SHA` | `git cat-file -e <sha>` rejected the commit |
| 4 | `CLAIM_MISMATCH` | Token / phase didn't match the live claim |
| 5 | `SPAWN_CAP` | Per-phase spawn cap exceeded |
| 6 | `UNKNOWN_TASK` | `task-done` referenced a task id with no live record |
| 7 | `STATUS_TRANSITION` | `pause / resume / retry` against a status that doesn't allow it |
| 8 | `INVALID_VALUE` | An argument's value was rejected on its own terms — e.g. `clu ship --approved` in `as_pr` mode |
| 9 | `REPAIR_DECLINED` | A repair worker declined the job — "I won't touch this, it would lose data". Legibility only: clu validates the result regardless of the code |
| 10 | `WORKTREE_SETUP_FAILED` | A step AFTER worktree creation failed (a state save, say) and clu tore the worktree and branch back down — distinct so callers can tell it from an invalid-slug or status-transition refusal |
| 11 | `QUEUE_CAP` | Per-phase `clu queue add` cap exceeded (operator path is uncapped) |
| 12 | `REVIEW_GATE_REFUSED` | A project commit hook refused the real merge into main during `clu ship --direct` |

Failures go through the `_die` helper:

```python
return _die(ExitCode.CLAIM_MISMATCH, str(exc))
```

`_die` prints `error: <msg>` to stderr and returns the int form of the
enum. Don't `print` + `return 4` by hand — the enum is the contract
between the CLI and the supervisor (which inspects exit codes from
worker callbacks), and a bare int hides the meaning at the call site.

## Worker callback contract

Every worker-side CLI command — `complete`, `block`, `spawn`,
`task-done`, `heartbeat` — takes `--token`, and that token MUST match
the `claimed_by` on `current_claim` *and* the `--phase` MUST match the
claim's phase. The check lives in `state.assert_claim_match`, which
raises `ClaimMismatch` on either mismatch. Forged or stale tokens
exit `ExitCode.CLAIM_MISMATCH` (4) and never touch plan state.

The decorator pattern in `cli.py` is:

```python
@_translate_claim_mismatch
def cmd_complete(args, cfg, state_path):
    # Read-only pre-check: fail fast with CLAIM_MISMATCH before any gate.
    data = st.load(state_path)
    st.assert_claim_match(data, args.token, args.phase)
    ...
    # The write re-checks the token as the op's own WHERE clause, so a
    # claim swapped since the snapshot loses here.
    plan_store.op_release_claim(*st.key_for(state_path),
                               token=args.token, phase=args.phase,
                               events=events)
```

`@_translate_claim_mismatch` catches a leaked `ClaimMismatch` and
turns it into `_die(ExitCode.CLAIM_MISMATCH, ...)` so command bodies
don't repeat the same try/except. New worker commands should reuse
this decorator and let the exception propagate. The reason this is
load-bearing: workers are spawned as `claude --print` subprocesses
that have shell access to the project. The token check is the entire
security boundary between a well-behaved worker and a misbehaving one
(or a malicious shell on the same machine). Skip it on one command
and the boundary is gone.

The token boundary governs what a worker may do *to clu state*. What a
worker may do *to the host* is governed by the dispatch command's
permission posture — see "Hardened worker dispatch" in
`docs/operations.md` for the recommended recipe (`dontAsk` + scoped
`--allowedTools` as friction, the OS sandbox as the boundary, `clu`
sandbox-exempt so these callbacks keep working). `clu doctor` warns
when a project's dispatch templates still bypass permission checks.

## Slug validation

`state.validate_slug` is the path-traversal guard. Both
`args.plan` (from operator commands) and any `phase_id` parsed out of
the master plan must pass through it before they touch a filesystem
path. The regex is `^[a-z0-9][a-z0-9_-]{0,63}$` — lowercase
alphanumerics, hyphens, underscores, up to 64 chars, must start with
alphanumeric. That rules out `..`, `/`, absolute paths, leading
dots, and any whitespace or Unicode trickery that might survive a
naive `Path(...)` join.

A bypassed slug is how `clu init --plan ../../../etc/passwd` would
write outside `plans/.orchestrator/`. There is no other defense — the
plan key is built by concatenation, and Python's path
operations will happily accept `..`. The rule: any new code path that
takes a plan or phase id from outside the trust boundary (CLI args,
plan markdown, iMessage reply) must call `validate_slug(s, kind=...)`
before joining it into any path. Don't add an "internal" call site
that skips this — there's no way to prove a string never came from
outside.

## Event type constants

Every event written to the log uses an `EVENT_*` constant from
`state.py`:

```python
EVENT_PHASE_STARTED       = "phase_started"
EVENT_PHASE_COMPLETED     = "phase_completed"
EVENT_PHASE_BLOCKED       = "phase_blocked"
EVENT_LEASE_EXPIRED       = "lease_expired"
EVENT_BLOCKER_ANSWERED    = "blocker_answered"
EVENT_BLOCKER_CONSUMED    = "blocker_consumed"
EVENT_BLOCKER_SLA_EXCEEDED = "blocker_sla_exceeded"
EVENT_PHASE_MAX_ATTEMPTS  = "phase_max_attempts"
EVENT_TASK_SPAWNED        = "task_spawned"
EVENT_TASK_COMPLETED      = "task_completed"
EVENT_PLAN_COMPLETED      = "plan_completed"
EVENT_DISPATCH_FAILED     = "dispatch_failed"
EVENT_PHASE_STALLED       = "phase_stalled"
EVENT_PAUSED              = "paused"
EVENT_RESUMED             = "resumed"
EVENT_RETRY_REQUESTED     = "retry_requested"
```

Never write a raw string. Projections like
`state.completed_phase_ids(data)` and `state.latest_event(data,
type=EVENT_PAUSED)` filter by exact type match, so a typo
(`"phase_complete"` instead of `"phase_completed"`) compiles, passes
type checking, and silently produces wrong answers — the phase looks
unfinished forever and the supervisor re-dispatches it. The constant
is the single source of truth; renaming a constant is the *only*
correct way to rename an event type, and it triggers a search for
every read site.

## Test isolation for the host registry

`clu init` writes a host-level entry into the `registry` table of
`~/.config/clu/clu.db` so the fleet view (`clu`) can find every plan
across every project.
That same code path runs in tests when a case calls `main(["init",
...])` — and without isolation, those test runs pollute the
operator's real registry with bogus `tmp/...` entries.

The mandatory helper is:

```python
from tests import isolate_registry

class MyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        isolate_registry(self, self.project)
        ...
```

It patches `XDG_CONFIG_HOME` to point at the per-test temp directory
and auto-restores via `addCleanup`. Every test that touches
`registry.register` (directly or transitively through `main(["init",
...])`, `main(["register", ...])`, or the fleet view) needs this
call in `setUp`. Forgetting it doesn't fail the test — it just
quietly writes to your real config dir, and you discover it later
when `clu` lists a dozen phantom plans.

## Skill fence tags (`<!-- skilltest -->`)

Bash fences in `end_of_line/skills/*/SKILL.md` go stale when a flag
gets renamed or a verb gets removed and nobody updates the example.
`tests/test_skill_fences.py` runs tagged fences under a sandboxed
shell to catch this class of drift.

To mark a fence as runnable, prefix it with the marker line — an
HTML comment that's invisible in rendered markdown, immediately
followed (blank lines allowed) by the ```bash opening fence. The
marker must sit on its own line. The fence must be `bash` (not `sh`/`shell`/untagged) so the
parser stays unambiguous.

Sandbox: each tagged fence runs in a `tempfile.TemporaryDirectory()`
with `HOME` and `XDG_CONFIG_HOME` redirected inside it, so
`clu install-hook` / `clu install-skill` style commands write to the
sandbox and not the operator's real config. The harness reuses the
spirit of `tests.isolate_registry()` — same containment, different
mechanism (env vars, since the fence runs as a subprocess not
in-process).

Tagging is opt-in. Most existing fences use placeholders (`<slug>`,
`<phase-id>`) and can't be executed verbatim — leave those untagged.
Tag fences when:

- The example has no placeholders (constants only).
- The command terminates on its own (no `clu watch` / streaming
  commands — they'd hit the 30s timeout).
- Side effects stay inside `HOME` / `XDG_CONFIG_HOME` / cwd.

## Snapshot to read, one op to write

Plan state is rows in the project database. Read it as a snapshot; write it
with exactly one operation that names the rows it changes:

```python
data = plan_store.snapshot(orch_dir, slug)        # or st.load(state_path)
...                                               # decide, holding nothing
plan_store.op_release_claim(orch_dir, slug,       # one BEGIN IMMEDIATE
                            token=token, phase=phase, events=events)
```

Three rules, each of which used to be enforced by the lock window and now
is not:

1. **Never read a plan, edit the whole dict, and write it back.** That
   facade existed only to carry call sites across the engine swap and is
   gone. It is why a heartbeat no longer rewrites a plan's entire event
   history to stamp one timestamp.
2. **Put the precondition in the write.** An op that must not apply against
   moved state takes the fact it depends on as a keyword and re-checks it
   inside its own transaction (`op_release_claim`'s `token`/`phase` become
   the `WHERE` clause). A read-then-write with no compare-and-set is the bug
   the lock used to hide.
3. **Never nest a write transaction inside another on the same database**,
   even on two connections — the second waits for a lock only the first can
   release, and you get `db.DbBusy` after the budget expires. If a decision
   is too big for one op (the tick), snapshot it, decide holding nothing,
   and apply once under re-asserted preconditions
   (`plan_store.snapshot_with_preconditions` / `apply_tick_delta`).

`db.write_txn(conn)` is the escape hatch when no op fits — one
`BEGIN IMMEDIATE` … `COMMIT`, rolled back on any exception. Use it when a
change must span two stores in one project database (the queue pop creates a
plan AND retires the queue head), not to hand-roll what an op already does.

## Load-bearing invariants

A small checklist that captures clu's security and correctness
posture in one place:

- **Token on every worker callback.** `complete / block / spawn /
  task-done / heartbeat` validate `--token` against the live claim.
  No exceptions.
- **Slug regex on every external input.** Plan slugs and phase ids
  from CLI args, plan markdown, and iMessage replies pass through
  `validate_slug` before any path join.
- **Database `O_NOFOLLOW` + 0600.** `db._ensure_private` creates (and on
  every open re-asserts) the database file at 0600 with `O_NOFOLLOW`, so a
  pre-seeded symlink can't redirect a store carrying claim tokens. It runs
  on every open, not only on create — a restored backup or a `cp` would
  otherwise arrive world-readable.
- **Schema version check.** The durable version is the database's
  `PRAGMA user_version`. A database NEWER than this clu understands raises
  `db.SchemaTooNew` (`state.SchemaVersionMismatch` at the plan-store
  boundary) and is **skipped, never downgraded** — a fleet walk skips that
  project and keeps going. The check happens on the read path, before any
  write lock, precisely so a read-only handle can hit it.
- **Widen tolerant `except` clauses to what the STORE can raise.** A guard
  that was complete for a file is incomplete for a database: a broken store
  arrives as `sqlite3.Error`, contention as `db.DbBusy` (a `RuntimeError`,
  so `except OSError` misses it), and a newer schema as `db.SchemaTooNew`.
  `db.DEGRADABLE_ERRORS` is the tuple for "degrade rather than fail"; it
  deliberately excludes the `RuntimeError` raised when WAL did not take.
- **Per-phase spawn cap.** `task-done` enforces a default cap of 10
  spawned tasks per phase (configurable via `.orchestrator.json`).
  An unbounded spawn loop is the easiest way for a misbehaving
  worker to burn LLM budget.

## Lease scale (`lease_ttl_scale`)

`cmd_init` computes per-phase lease TTLs from the Effort column in each
plan's Sessions index, scaled by `lease_ttl_scale` (default `0.5` in
`.orchestrator.json`). Default `0.5` means "trust Effort half-way" — a
phase declared as `3h` gets a 90-minute lease, with the global default
(`DEFAULT_LEASE_TTL_MIN`, currently 60 min) as the floor. Raise to `1.0`
if you trust your Effort estimates; never go below the global default.
Malformed or missing Effort cells fall back to the global default and
surface in `clu doctor`.

## Verify-required opt-out (`quality.verify_required`)

The `#55` attestation gate requires every `clu complete` to be preceded
by a fresh `clu verify` stamp. For projects whose authoritative test
runner is a shell command (`pytest`, `npm test`, `cargo test`,
`xcodebuild test-without-building`), this is straightforward —
`clu verify` re-runs the command and stamps on rc=0.

For projects whose authoritative test runner is an **MCP tool** —
HealthDash on `mcp__XcodeBuildMCP__test_sim`, similar — `clu verify`
can't reasonably re-run those tests from a shell. Set `quality.
verify_required: false` in `.orchestrator.json` to opt out:

```json
{
  "quality": {
    "verify_required": false
  }
}
```

Under opt-out, `cmd_complete` skips the verify-attestation refusal and
records `EVENT_VERIFY_POLICY_SKIPPED` per phase. The simplify mandate
is unaffected (still refuses on diffs exceeding threshold without a
simplify stamp).

**When this is appropriate:**
- The project's authoritative test runner is an MCP tool, or has
  side effects (e.g. simulator clones, GPU state) that re-running
  outside the worker session would pollute.
- The worker's in-session test run + commit message ("Tests: N/N
  green") is the audit trail.

**When this is NOT appropriate:**
- The project has a clean shell test command and you're just in a
  hurry. The opt-out is for technical impossibility, not impatience.
- You don't trust workers to run tests honestly. The opt-out trusts
  the worker by design.

`cmd_init` auto-augments `.orchestrator.json` to surface
`quality.verify_required: true` on first run, so the knob is
discoverable without reading docs. Flip to `false` when the project
actually needs it.

This repo's own gate goes the other direction: `quality.verify_command`
chains basedpyright ahead of the suite, so every phase completion proves
the tree type-checks — see "Type-check gate — basedpyright" in
[`operations.md`](operations.md) for what runs where (canary pin,
verify gate, local pipx).

## Plan archive layout (`plans/archive/<slug>/`)

Shipped plans live at `plans/archive/<slug>/<filename>.md` — one
directory per master plan, holding both the master and every
sub-plan file. `_perform_archive` writes here; `cmd_archive` (manual)
and `auto_archive_rule` (auto-on-merge) both use the same path. This
is the layout for plans clu ran. `/plan ship` archives a plan that
`/plan` ran, and puts its files directly in `plans/archive/` or
`plans/shipped/`, without a folder per plan; the check it runs afterwards rejects the nested layout.

Why nested-by-slug: a flat archive directory becomes unbrowsable
once the corpus passes ~50 files. Grouping by master slug keeps
"show me everything from plan X" navigable with `ls`, and means a
plan's sub-plans don't get visually separated from their master in
alphabetical order.

The pre-#65 layout was `plans/shipped/<filename>.md` (flat). All
existing files in this repo were migrated to the nested layout in
the same commit that landed the code change — no compatibility
shim. Downstream projects (or forks) with a stale `plans/shipped/`
directory can migrate in one shot with `clu migrate-archive
--project P` (see `cmd_migrate_archive`). The command groups by
longest-prefix master, `git mv`s each group into
`plans/archive/<slug>/`, removes the empty `plans/shipped/`, and
commits the renames. Idempotent — re-running on a project that
has no `plans/shipped/` is a no-op.

## What NOT to do

- **No SwiftUI / iOS code.** clu is pure Python. The `/review` skill
  is HealthData's mandatory gate for SwiftUI changes; it doesn't
  apply here. If you find yourself wanting to import an iOS-specific
  helper into clu, you're in the wrong repo.
- **No `git add -A`.** Stage explicit paths. The repo has a habit of
  picking up `.orchestrator/` databases, log directories, or
  worktree artifacts during development; `-A` swallows them all and
  forces a follow-up `git reset` that future-you will forget about.
  `git add end_of_line/cli.py tests/test_x.py` is verbose for a
  reason.
- **No third-party deps.** stdlib has everything clu needs. The whole
  package — supervisor, state, dispatch, iMessage poller, fleet view
  — runs on Python 3.11+ with zero `pip` dependencies, and the test
  suite is `unittest`. Adding a dep widens the install surface,
  invites supply-chain headaches, and almost always replaces ten
  lines of stdlib with a hundred lines of dependency. Bring a real
  justification (and a real benchmark) if you propose one.
- **One tick = one action.** `supervisor.tick` walks an eleven-priority
  chain and the first match wins; the function returns after the
  single action and never does two things in one tick. If a tick
  *needs* to do two things (release a stale claim *and* dispatch the
  next phase), that's two ticks — the next 5-minute cron firing will
  pick up where this one left off. The invariant is what keeps the
  decision logic provably terminating and the event log linear.

## For AI agents

In practice, almost every contributor to clu is either an operator
running an interactive Claude session against the repo, or a worker
spawned by `/clu-phase` against one sub-plan. These conventions apply
equally in both modes. The worker contract layered on top —
`--token` on every callback, `clu complete --commit <sha>` or `clu
block --question ... --option ...` before exit, no silent process
death — is documented in [`contract.md`](contract.md) and the
`/clu-phase` skill itself. The rules in *this* doc don't change
based on who's at the keyboard. A worker that skips `/code-review`,
writes a raw event-type string, or `git add -A`s its branch is just
as wrong as an operator who does the same. Follow them either way.
