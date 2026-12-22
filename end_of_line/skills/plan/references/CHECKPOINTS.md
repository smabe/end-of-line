# Checkpoint phases

Loaded from EXECUTION.md when the active phase's approved shard says
`Commit policy: checkpoints`, or when `phase-review.py status` reports an open
phase. A default-policy phase uses only "Advance", when the phase before it
ran under checkpoints. The coordinator owns begin, validation, explicit
staging, checkpoint commits, cumulative review, closure, and advancement; a
worker remains non-committing.

## Recover an open phase

Run `python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> status` first. Treat its phase
ID, immutable base, expected HEAD, pending intent, and latest attempt as
lifecycle evidence; plan prose is a later summary. Once a retained phase ID is
known, query it with `status --phase-id <phase-id>` before trusting a prose
closure. `status` may already reconcile exact landed/failed evidence. If pending
intent remains, run `python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> recover`.
Inspect the record and actual commit, tree, index, worktree, and owning process
before acting on either result. `recover` may reconcile exact evidence or
restore a missing active pointer. If either operation reports an ambiguous/live
child or an unreconciled intent, do not authorize a replacement or infer
completion from elapsed time or an unchanged HEAD. Only after independent
evidence proves the recorded owner finished may the coordinator apply the
explicit disposition shown by the record, using full actual object IDs and its
recorded owner PID:

```bash
python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> reconcile \
  --phase-id <phase-id> --token <pending-token> \
  --disposition <landed|failed> --head <actual-head> --tree <actual-tree> \
  --process-pid <recorded-owner-pid>
```

Reconciliation never changes the immutable base or invents review approval. A
landed checkpoint is still unreviewed and is never evidence to advance a plan.
For a phase `status` reports open, skip `begin` and persist any resume
bookkeeping through the checkpoint route (see "Own the worktree").

## Begin

Checkpoint mode is available only when the approved phase explicitly says
`Commit policy: checkpoints`. Do not opt an already active plan in
automatically. The plan's approved policy must exist before `begin`; changing
it later is a binding workflow change.

Before `begin`, commit outstanding plan bookkeeping (the prior phase's recorded
SHA and closure, `Validated at`, approval provenance) through the ordinary
`/commit` route as a plan phase commit, which does not land (landing it would
put the earlier phases on main before ship), and settle or isolate unrelated work. `begin` requires an
existing committed HEAD, named branch, clean index/worktree including
nonignored untracked files, and no active phase; a refusal means finish this
step. Then capture the returned phase ID and immutable base in the active
shard before implementation or worker dispatch:

```bash
python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> begin \
  --plan <stable-plan-id> --shard <stable-shard-id>
```

## Own the worktree

From `begin` through `close`, a checkpoint phase exclusively owns its worktree,
and final review requires a clean index and worktree. Make no ordinary commit in
that time. Nothing here blocks one unless the repository has a commit gate that
asks `phase-review.py hook-authorize` first. Without such a gate the commit
succeeds and the next phase command stops with `HEAD_DRIFT`. This includes plan prose: persist every plan edit (the captured
phase ID/base, resume bookkeeping, worker findings) through the checkpoint
route, which accepts a `plans/`-only path set. Keep unrelated work out for the
phase's lifetime. If unrelated edits appear later, stop and have the
operator move them or authorize an exact reversible move outside the worktree;
do not use the shared stash stack, discard them, or absorb them into a phase
checkpoint.

## Checkpoint, review, and close

After a worker returns, the coordinator may preserve bounded, in-scope partial
work as an explicitly unreviewed checkpoint; this does not expand acceptance
scope or authorize advancement.

Use `/commit`'s explicit checkpoint route after scoping, affected-behavior
validation, and explicit-path staging. Checkpoint every intended change,
including plan prose and review repairs, before cumulative review. Require a
clean index/worktree and run the required full phase validation before review.
Use `/auto-review` phase mode with the active phase ID. When the external peer
cannot run (including a usage limit), do not wait for it: `/auto-review`'s
phase-mode fallback reviews the cumulative diff same-family and closes through
`fallback-approve`. Any fix creates a new checkpoint, invalidates approval, and
requires cumulative re-review. On final external approval, verify and close
without an extra implementation commit:

```bash
"<skill-dir>/../auto-review/scripts/peer-review.sh" verify \
  --phase-id <phase-id> --thread <thread-id> --repo <repo>
python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> close --phase-id <phase-id>
```

After a host/session change, read the latest reviewer from phase `status` and
pass matching `--reviewer codex|claude` to `verify` when automatic host
selection would choose differently; see `/auto-review` phase recovery.

Record the reviewed implementation SHA and retained closure evidence. Later
ordinary plan bookkeeping is not part of the reviewed phase snapshot.

## Advance

Before the next worker dispatch after a checkpoint phase, whatever the next
phase's policy, verify the retained identity and closure even if later
ordinary bookkeeping moved HEAD:

```bash
python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> assert-closed \
  --phase-id <phase-id> --plan <stable-plan-id> --shard <stable-shard-id>
```

Refuse dispatch on open, stale, malformed, mismatched, or non-ancestral
evidence. A checkpoint commit or Markdown status alone never permits
advancement.

## Abandon

If a phase cannot ever reach approval, leaving it pending is the safe handoff,
not an unlock. To abandon and unlock it, first obtain explicit operator
authorization to discard that phase's implementation. Restore every
phase-owned path to the immutable base through explicit paths, validate and
checkpoint that inverse change, require a clean worktree whose tree equals the
base, then run the full `no-net-change` and `close` commands. This preserves the
checkpoint history while discharging review debt; never delete the phase state
record. Plan-abandon bookkeeping happens only after that disposition closes the
phase. If the work must be retained, keep the phase pending until a cumulative
review, external or same-family fallback, approves it.
