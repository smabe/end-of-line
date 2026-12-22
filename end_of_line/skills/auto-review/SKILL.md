---
name: auto-review
description: >-
  Run a bounded, receipt-backed code review on the opposite model family:
  Claude Opus from a Codex session, or Codex gpt-5.6-sol from a Claude session.
  The peer stays read-only while the host adjudicates findings, applies fixes,
  and runs up to four rounds. Ordinary mode stamps a final approved receipt;
  explicit cumulative phase mode retains phase closure evidence and never
  stamps the ordinary marker. The host fixes accepted findings and ends with a
  one-line outcome; only the Claude same-family fallback calls ReportFindings,
  once and with an empty list, to record its gate. Both modes fall back to
  a host-native subagent fan-out when the peer cannot run, including when it
  has hit a usage limit. Use
  for reviewing a diff, branch, PR, or path when you want an independent
  cross-family review. Args: an effort level (medium|high|xhigh; high when left
  out), then what to review; both are optional.
---

# auto-review — cross-family code review

The launcher chooses the model family opposite the authoring host: **Claude Opus
reviews work authored in Codex; Codex gpt-5.6-sol reviews work authored in
Claude**. The peer stays read-only. The host adjudicates findings, applies fixes,
and ends with the closing statement described under Operator output.

Origin: the peer launcher, the round discipline, and the receipt mechanism come
from the cross-agent-review-kit, which Abe Awadallah wrote together with David
Pizzano (https://github.com/DPizzano). The comment at the top of
`scripts/peer-review.sh` says how this launcher differs from the kit's. The
finder prompts in the fallback section were written for this skill.

In the commands and agent prompts below, `<skill-dir>` is the folder that holds
this SKILL.md, as an absolute path, and `<skill-dir>/../commit` is the skill
installed beside it. Write the path into the command and stay in the repository;
do not `cd` into the skill folder. An installed skill is often a link, and a
shell `cd` through `..` can end in a different folder from the one the command
itself would reach. Write it into an agent's prompt too, because the agent
cannot tell where this skill is installed.

**Relationship to the bundled `/code-review`.**
anthropics/claude-code#79023 (the bug; CLOSED as fixed) was fixed: since 2.1.223 the server-side setting
that blocked model invocation of `code-review` is lifted for Claude.ai and
API-key accounts, so the model can invoke it through the Skill tool again. It is
NOT fully equivalent to typing `/code-review`, and the difference is the whole
reason this skill survives rather than being deleted: a model-invoked
`code-review` runs as a FORKED agent that has no `ReportFindings` tool, so it
reviews and returns findings but files nothing, so the commit gate stays shut.
The invoking session must call `ReportFindings` itself — verified by probe on
2.1.234, where the fork reported "The ReportFindings tool isn't available in
this session (searched; not registered)".

This skill also has a second model family look at the change, and it keeps the
one thing the bundled route gives up — a receipt under
`.git/auto-review/rounds/` proving a review actually ran before the gate record
was written.

**Two upstream issues, do not conflate them.** #79023 is the BUG (agent cannot
invoke `code-review` from a custom skill) — closed, fixed in 2.1.223. #79282 is
the still-OPEN feature request covering both `/verify` and `/code-review`;
`/verify` remains user-invocable only, so watch that one for `/verify`.

**With and without a commit gate.** These skills install no hooks. A machine may
have a commit gate of its own: a hook that refuses `git commit` until the marker
file `claude-code-review-head` in the worktree's Git directory names the current
HEAD. `peer-review.sh stamp` writes that marker. A gate usually comes with a
second hook that writes it whenever `ReportFindings` is called. Where this file
says that something records, opens, or files the gate, that is what happens on
such a machine. Without a gate the marker is written by `stamp` and read by
nobody, a `ReportFindings` call writes no marker, and nothing stops an unreviewed
commit. Every step and refusal below applies either way: a session does not have
to find out whether a gate exists, and a review is no less required without one.

**Integrity rule:** on the ordinary external-peer path, record the gate only
through `peer-review.sh stamp`, after an APPROVED receipt has been validated.
That path never calls `ReportFindings`: the stamp already writes the marker the
commit gate reads, so the call would add only a rendering of findings the
operator does not want. On the Claude same-family fallback, there is no
external-peer receipt and therefore no stamp; its single empty `ReportFindings`
call is the gate record and is allowed only after the fallback's closing
fan-out approves.
Recording the gate without either is a self-certified skip — nothing in the
harness will catch it, which is why the receipt is the rule. Cumulative phase
mode uses its retained phase receipt and never writes the ordinary gate marker,
as specified below.

## Operator output

The operator runs this skill so that accepted findings are fixed before the
commit; they want the outcome, not the course of the review. This overrides,
for this skill, the global guidance to update the operator on meaningful
findings during tool work. Adjudicate, repair, and run rounds without
describing findings, severity, verdicts, round progress, or repairs to the
operator.

That silence covers the turns a background agent's completion hands you. When
a finder, verifier, or other background agent finishes while others are still
running, take its result and end the turn without writing to the operator: not
which agent finished, what it found, what you accepted, or what you will do
next. A sentence such as "Angle B's one candidate is valid; I'll apply it once
the last two report" is exactly the narration this rule forbids. If the harness
reminds you that the operator has not heard from you, answer with one clause
naming the stage, such as "Review still running.", and nothing about findings.
Before the closing statement, the only operator-facing text this skill
produces is an escalation or that one-clause stage reply.

End with one short closing statement naming the result, which reviewer ran
(the external peer, the same-family fallback, or both with the rounds each
ran), and the reviewed repository
by absolute path, so the statement cannot be read as covering whichever
repository the shell sits in. The result is one of these:

- approved after N rounds;
- nothing to review, because the diff was empty;
- escalated, as below;
- a `stamp` refusal you could not clear.

Add each of these to the statement when it applies:

- The number of accepted findings left unfixed under a Phase 3 exemption or an
  operator deferral, and where each follow-up was recorded. The operator has no
  other record of them: `review_dir` is a `mktemp` directory, receipts hold
  only a hash of the peer output, and the peer's thread and the session
  transcript do not reach the operator.
- The fallback's cause when the operator can fix it: a missing or
  unauthenticated CLI, an unavailable model, or missing `jq`, as opposed to a
  usage limit. Without it, every later review silently runs same-family.
- On the Codex fallback, or a Claude fallback whose target is not the
  session's own repository or worktree, that no commit-gate record was filed
  for the target. If a gate then refuses the commit, rerunning `/auto-review`
  the same way would file nothing again; only a working peer, a review run from
  the target, or the operator's skip approval clears the gate.

Escalations keep their full detail, because each needs the operator: a
`CONSENSUS: BLOCKED` round (Phase 1 and cumulative phase mode), a round-4
exhaustion with your position on each open item (Phase 3), a finding that needs
an operator decision (Phase 2), unstaging operator-staged files (Output), a
skip that needs operator approval (Phase 3), a phase whose peer tool you
cannot restore while the peer's verdict is the latest attempt (cumulative
phase mode), and a claim reported UNVERIFIED (Phase 2).

**An escalation that needs the operator's decision goes through the
notification UI, never as an ordinary chat turn.** The operator is often away
from the session while a review runs, and a question left in a normal reply
sits unseen for hours while the review is stalled on it. On an interactive
Claude host, first send `PushNotification` with a one-line message under 200
characters naming the repository and the decision (load it with
`ToolSearch("select:PushNotification")` when it is deferred), then ask with
`AskUserQuestion`: state the decision and your recommendation in the
question, put the full escalation detail in the option descriptions or a
preview, and make the recommended option first. A "not sent" result from
`PushNotification` is fine; still ask. The host asks, never the peer, so in a
Claude session this is always you. Where `AskUserQuestion` is unavailable (a
Codex host running this skill, or a non-interactive run), use the host's own
blocker channel when its workflow defines one, and otherwise end with the
escalation as text. An
UNVERIFIED claim that asks nothing of the operator stays in the closing
statement.

When this review runs inside a plan phase, the plan's end-of-phase summary
absorbs the closing statement instead of a separate message.

## Effort levels

The first word of the arguments sets the level when it is one from this table,
and the rest names the target. When it is not, the level is the default and all
the words name the target. If they name no PR, branch or path you can find, nor
a scope this skill defines, such as the staged changes or a phase, say so
instead of reviewing the default diff.

| Level | Peer reasoning effort | Findings cap |
|---|---|---|
| medium | `medium` | 8 |
| high (default) | `high` | 10 |
| xhigh | `xhigh` | 15 |

Higher effort means deeper investigation and broader coverage, not a lower
evidence threshold. At every level, report findings a maintainer would act on,
with evidence of a concrete failure or structural cost. Findings caps are
ceilings, not targets.

## Cumulative phase mode

Use this route only when an approved plan phase explicitly opted into
checkpoints and its coordinator supplies the active phase ID. Ordinary reviews
continue with Phase 0 below. Phase mode reviews a clean, committed candidate;
every intended implementation or repair must first be an unreviewed checkpoint.
Run the phase's required full validation before launching the review.

The launcher asks `scripts/phase-review.py` to generate the canonical,
binary-capable immutable-base-to-current-HEAD patch. The `--diff-file` argument
names its output; do not precompute a narrower patch or substitute the last
checkpoint diff:

```bash
review_dir=$(mktemp -d)
phase_patch="$review_dir/phase.diff"
level=high

"<skill-dir>/scripts/peer-review.sh" start \
  --phase-id <phase-id> \
  --diff-file "$phase_patch" \
  --scope "cumulative phase <phase-id>" \
  --effort "$level" \
  --thread-file "$review_dir/thread" \
  --output "$review_dir/round-1.txt" \
  --repo <repo>
review_thread=$(<"$review_dir/thread")
```

Adjudicate findings under the ordinary rules, but do not start another review
while repair edits remain in the worktree. Have the coordinator use `/commit`
checkpoint mode for every accepted fix, revalidate the affected behavior and
the required full cumulative phase behavior, then resume the same reviewer
thread. The repair checkpoint invalidates earlier approval; the subsequent
resume starts the new latest attempt:

```bash
"<skill-dir>/scripts/peer-review.sh" resume \
  --phase-id <phase-id> \
  --diff-file "$phase_patch" \
  --scope "cumulative phase <phase-id>" \
  --effort "$level" \
  --thread "$review_thread" \
  --message-file "$review_dir/author-response.md" \
  --output "$review_dir/round-2.txt" \
  --repo <repo>
```

After an approved final round, verify the retained receipt and current Git
snapshot, then close through the helper:

```bash
"<skill-dir>/scripts/peer-review.sh" verify \
  --phase-id <phase-id> --thread "$review_thread" --repo <repo>
python3 "<skill-dir>/scripts/phase-review.py" --repo <repo> close --phase-id <phase-id>
```

Phase mode never runs `stamp`: its receipt belongs to the phase record and does
not approve an ordinary commit. It never calls `ReportFindings` either, on the
external path or the fallback, because a commit gate's hook for that tool writes
the ordinary gate marker that phase mode must never write. A legacy HEAD marker, ReportFindings result, or
ordinary narrow review cannot close the phase. A changes-requested or incomplete
latest attempt cannot fall back to an older approved receipt. If the reviewer
returns BLOCKED, it ran but could not inspect the evidence: leave the phase
pending, report the blocker, and resume the external round once it is cleared.
A round-4 BLOCKED from a reviewer that did inspect the evidence and still
holds findings open is cap exhaustion instead: escalate as Phase 3 describes.
One that says it could not inspect the evidence stays a blocker, and round 4
reruns once it is cleared.

If the selected external peer cannot run at all (the cases listed under
[Fallback](#fallback--external-peer-unavailable), including a usage limit),
do not wait for it. Review the phase with the host-native fallback instead:

1. Export the canonical cumulative patch and give that file to every fallback
   agent. Do not hand them a `git diff` you build yourself: the helper's patch
   disables textconv and external diff drivers, so it is the exact content the
   closure binds, and the agents must read those bytes rather than a rendering.

   ```bash
   python3 "<skill-dir>/scripts/phase-review.py" --repo <repo> export-patch \
     --phase-id <phase-id> --patch-file "$review_dir/phase.diff"
   ```

   Its JSON result's `patch_sha256` identifies what the agents reviewed.
2. Land each accepted fix as another checkpoint, export the new patch, and rerun
   the fallback over it, within the same four-round limit.
3. When the final round approves, write the adjudicated report: the findings,
   each verdict, the statement that the same-family fallback ran because the
   peer could not, a line `patch-sha256: <patch_sha256>` naming the patch that
   round reviewed, and the final line `CONSENSUS: APPROVED`. Then record it and
   close:

```bash
python3 "<skill-dir>/scripts/phase-review.py" --repo <repo> fallback-approve \
  --phase-id <phase-id> --report "$review_dir/fallback-report.md"
python3 "<skill-dir>/scripts/phase-review.py" --repo <repo> close --phase-id <phase-id>
```

`fallback-approve` refuses a report whose `patch-sha256` is not the current
canonical patch, so an approval written for an earlier candidate cannot close a
later repair. It also refuses while the latest attempt is a verdict the
external peer returned (APPROVED, CHANGES_REQUESTED, or BLOCKED), because then
the peer can run: verify and close an approval, and answer the others with a
repair checkpoint or a resumed external round.

Once the peer has returned any verdict in this phase, try the external round
again before falling back, even after a repair checkpoint, until the fallback
has run a round (it then keeps the rest, as the Fallback section says): the helper cannot
see that attempt, because a checkpoint clears the latest attempt, so this rule
is yours to keep. If that round cannot run, the fallback takes over and must
adjudicate every finding the peer returned in this phase: give the fallback
agents the peer's round outputs alongside the patch, and record a verdict on
each of those findings in the report. If a resume fails before reaching the
reviewer (missing CLI or `jq`), the peer's verdict is still the latest attempt
and the helper keeps refusing: restore the tool and resume, or land a repair
checkpoint. That resume is the one exception to the fallback keeping the
rest of the rounds; list every fallback round's findings and repairs in
`author-response.md` so the peer rechecks them rather than reading them as
scope expansion. If you cannot restore the tool and have no repair to land,
escalate it (Operator output). The helper records neither fallback rounds nor
the round count, so when the review spans sessions write into the phase's
plan status or handoff how many rounds have run and which reviewer ran each; a
successor without it would retry the peer, lose the fallback's findings, and
miscount the cap. A usage limit does not hit this, because the CLI starts and the
round records its attempt first.

The fallback supersedes an absent or unfinished external attempt, whose late
completion then fails as stale. The report is retained in the Git directory's
`auto-review/rounds/` (`.git/auto-review/rounds/` in a plain clone), and
`close` and `assert-closed` refuse it if its bytes change. Skip `verify`, which applies only to external receipts. Say in the
phase summary that the same-family fallback closed it.

An open phase deliberately blocks ordinary commits in that worktree. If review
cannot continue now, preserve the unreviewed checkpoints and hand off the
pending phase. If the operator abandons the phase instead, follow the explicit
revert-to-base disposition in [checkpoint phases](../plan/references/CHECKPOINTS.md)
before closing; never delete phase metadata to escape review debt.

The Phase 0–3 shell commands below are the ordinary route. Phase mode reuses
their effort levels, finding adjudication, repair batching, operator output, and
four-round limit, but uses only the phase commands in this section for scope,
receipt verification, and closure. Its fallback runs the angles and verify pass
of the Fallback section below, over the exported patch file instead of a diff
command, and closes only through the fallback steps above. If the candidate tree equals the
immutable base, do not fabricate a review; use the helper's explicit
`python3 "<skill-dir>/scripts/phase-review.py" --repo <repo> no-net-change --phase-id
<phase-id>` result and then the full `close` command above.
Persist the returned thread ID. After context or host loss, inspect phase status
for the recorded reviewer and pass the matching `--reviewer codex|claude` when
automatic host selection would choose differently; never start a replacement
thread to escape the retained attempt.

## Phase 0 — Gather the diff

**From `/commit`'s review step, review the staged change set.** (Its landing
step's review after a conflicted rebase uses the branch scope below.) `/commit` stages its exact
scope before invoking this review, so the scope command is
`git diff --cached --binary`. `verify` and `stamp` check coverage against the
staged set only, which is the same set of paths the commit gate reads, so this
is the form a stamp can vouch for. Operator files left unstaged or untracked do
not block it.

**Standalone**, run `git diff @{upstream}...HEAD`. A branch with no upstream (a
plan's execution worktree never has one, because its branch is created with
`--no-track`) uses its landing branch instead: `git diff <main>...HEAD`, where
`<main>` is `git config --local --get landing.branch` (the scope `land.sh`
reads), or `main` when that is unset; use `git diff HEAD~1` only when neither
exists. Add `git diff HEAD` whenever the working tree has uncommitted edits or
the range turns out empty, so that those edits are reviewed as well. An argument
that names a PR, a branch, or a path replaces this default: review what it
names.

**After a conflicted landing rebase**, review the whole branch against main.
When `/commit`'s landing reports **resolved**, the rebase has rewritten the
branch's commits with conflict resolutions no review has seen, and any of them
may sit in any commit; so the scope is `git diff <main>...HEAD` over every
commit the branch adds, not only the last one or the staged set. The worktree
is clean when the review starts, but Phase 3 repairs are made in the working
tree before `/commit` commits them, so the scope also carries `git diff HEAD`;
without it a resumed round would re-read the unrepaired branch.

**Write the scope as a command, not just as output.** Every later round and the
check before the stamp (or the fallback's gate record) must regenerate the
*identical* scope; a second hand-written `git diff` that drops the working tree
would have the reviewer read one change set while the gate record claims
another. Record it once and re-run it. From
`/commit`:

```bash
review_dir=$(mktemp -d)
cat > "$review_dir/scope.sh" <<'EOF'
set -euo pipefail
git diff --cached --binary -- ':(top,exclude,glob)plans/**/*.md'
EOF
bash "$review_dir/scope.sh" > "$review_dir/scope.diff"
level=high            # medium | high | xhigh, from the args
scope_label="staged change set"
```

Standalone:

```bash
git --literal-pathspecs add -N -- <each untracked gate-relevant path of your own>  # visibility only, not staged; never `git add -N .`
review_dir=$(mktemp -d)
cat > "$review_dir/scope.sh" <<'EOF'
set -euo pipefail
git diff @{upstream}...HEAD -- ':(top,exclude,glob)plans/**/*.md'
git diff HEAD -- ':(top,exclude,glob)plans/**/*.md'
EOF
bash "$review_dir/scope.sh" > "$review_dir/scope.diff"
level=high            # medium | high | xhigh, from the args
scope_label="branch @{upstream}...HEAD plus working tree"
```

With no upstream, write the landing branch's literal name in place of
`@{upstream}` in both the heredoc and `scope_label`. After a conflicted
landing rebase, with `<main>` written as that literal name:

```bash
review_dir=$(mktemp -d)
cat > "$review_dir/scope.sh" <<'EOF'
set -euo pipefail
git diff <main>...HEAD -- ':(top,exclude,glob)plans/**/*.md'
git diff HEAD -- ':(top,exclude,glob)plans/**/*.md'
EOF
bash "$review_dir/scope.sh" > "$review_dir/scope.diff"
level=high            # medium | high | xhigh, from the args
scope_label="branch <main>...HEAD plus working tree after a conflicted landing rebase"
```

**A standalone review must still show the session's own untracked
gate-relevant files.** Coverage enforces only staged paths, and the standalone
scope never shows an untracked file, because `git diff` is tracked-only. A
brand-new source, configuration, archive, data, or agent-instruction file the
session created would go unreviewed while `verify` passes and a later `stamp`
writes the marker. Take those paths from
`python3 "<skill-dir>/../commit/scripts/session-files.py" --repo <repo> -z`: the `mine` and
`mixed` paths that `git ls-files --others --exclude-standard` lists and that
are gate-relevant (everything except ordinary prose, images, media, and fonts,
plus markdown the agent harness obeys). When the helper exits 3, take them from
your own record. Add each with `git --literal-pathspecs add -N -- <exact path>`;
literal pathspecs keep a filename such as `:(glob)*.md` from being read as
pathspec magic. That is for visibility only: an intent-to-add entry is not
staged and does not count for coverage or the commit. Do not add operator
files. If the review does not lead straight into `/commit`, remove those
entries afterward with `git --literal-pathspecs reset -q -- <paths>`. That
leaves the files untracked and unchanged, and
it matters because a leftover intent-to-add entry makes the operator's
`git stash` fail ("Entry … not uptodate").

Keep only the lines that apply to the resolved target — a PR or path target
gets its own single command. An empty diff means there is nothing to review;
say so and stop.

**Plan markdown stays out of the scope.** The pathspec drops every `.md` under
the repository-root `plans/` directory, archived plans included, because plan
status and validation lines are bookkeeping the operator does not want
reviewed: a peer that reads them spends a round on a stale status line instead
of the code. Plan markdown there is prose the commit gate and the coverage
check already exempt, so leaving it out never lets code through unread. Do not
widen it to `plans/` directories elsewhere: markdown under `skills/`, such as
an eval's fixture plan, is gate-relevant, and excluding it would leave `verify`
refusing a commit no review could cover. Keep the pathspec on every line of the
scope: a line without it puts plan text back in front of the peer. Read a plan
from disk when a test claim depends on it. `scripts/selftest.sh` checks both
rules against this section's template lines.

**`set -euo pipefail` is load-bearing in that heredoc.** Without it a bad
upstream makes the first `git diff` print a fatal error and the script still
exits 0 on the strength of the second one — the branch half of the diff vanishes
while everything downstream proceeds as if the scope were complete.

## Phase 1 — Peer round 1

```bash
"<skill-dir>/scripts/peer-review.sh" start \
  --diff-file "$review_dir/scope.diff" \
  --scope "$scope_label" \
  --effort "$level" \
  --thread-file "$review_dir/thread" \
  --output "$review_dir/round-1.txt"
review_thread=$(<"$review_dir/thread")
```

The launcher detects the authoring host from its session environment. From
Claude it pins `gpt-5.6-sol` in Codex's read-only sandbox. From Codex it runs
Claude Opus in restricted + safe mode with only `Read`, `Glob`, and `Grep`, so
the peer cannot edit or shell out. Both paths pass the contract at
`references/review-contract.md`, tell the reviewer where the repo's
runtime-reality fact sheet is when one exists, validate that the response ends
in a consensus marker, and write a receipt binding HEAD, the diff hash,
reviewer, model, effort, thread, and output hash.

The auto-detection can be overridden with `--reviewer codex|claude` or
`AUTO_REVIEW_REVIEWER`, but only for testing or a host that does not expose its
session variables. Do not use the override to select the authoring model as its
own reviewer.

Pass `--effort "$level"` on **every** call, `start` and `resume` alike. The
launcher's own default is `high`, so an omitted flag silently downgrades an
`xhigh` review and mislabels the receipt.

**Exit status 3 means `CONSENSUS: BLOCKED`** — the reviewer could not inspect the
evidence the review requires, so no review happened. Do NOT call
`ReportFindings`: it would report a review that never ran. Give the operator the escalation summary and stop. The thread stays
resumable once the blocker is cleared.

Do not lower the effort, grant write access, or start a second thread because
the first reviewer disagreed. One thread per snapshot.

## Phase 2 — Adjudicate

Findings arrive as `[P0]`–`[P3]` blocks with an absolute `path:line`, a
category, evidence, trigger, impact, and resolution.

Verify each one against the code yourself before accepting it — read the cited
lines. Reject false positives with concrete evidence; do not accept a finding
just to close the review. Establish or refute reachability using current source
evidence, verified platform documentation, or observed behavior. Consult a
runtime-reality fact sheet when available as a reference, not an exhaustive
list of runtime constraints. Cite the supporting evidence and its limits.

Before accepting a correctness or security finding, establish a concrete
supported user action or system event sequence, meaningful incorrect behavior,
and why existing handling is insufficient. A possible intermediate state is
not itself a defect; a reachable case may warrant no action. Investigate
uncertainty yourself rather than asking the operator to disprove a hypothetical.
Drop unsupported candidates without claiming they are impossible. Escalate only
an evidenced product requirement or tradeoff that needs an operator decision.

Adjudicate a `design` finding by item 4 of `references/review-contract.md`:
close it only by the route that item gives its kind (necessity, compensation,
or ownership), by disproving that kind's condition, or by showing from the code
that it is not a coordination mechanism as item 4 defines one. Before a design
finding escalates, produce the evidence you can yourself — a docs lookup, a
trace from a real entry point, a measurement. Ask the operator in two cases:
the mechanism enforces a product requirement the repository cannot confirm, or
a compensation finding's underlying choice predates the diff and changing it
would exceed this change. Ask the second when the finding is first
adjudicated, in plain English: the root, the named alternative and its cost,
and what keeping the mechanism costs, offering two answers. "Fix the root now"
makes the root fix a repair. "Keep it for now and record the root" authorizes
filing an issue in the repository's backlog, or, where it has none, recording
the deferral where the operator names; the finding closes once that record
exists and the author response cites it.

Adjudicate findings about changed comments and instructions, and about test
evidence, by the contract's Scope and Verification items. Reject a comment
finding that rests on length or style alone or on a comment the change did not
touch or falsify; keep supporting links and license attribution. When a
finding says a claim that a named test rejects a named fault lacks evidence,
first look for retained evidence that covers the current test and code: a
genuine red, or an attributable one-fault mutation. If there is none, run the
bounded experiment yourself as the `tdd` skill's "Claims that a test rejects a
fault" section describes, in an isolated copy and never in this checkout or
one another session or the operator uses.
If you cannot, report the claim UNVERIFIED and name the missing check. Reject a
finding that asks for proof about a test no claim relies on.

## Output

**Re-verify the snapshot first.** The reviewer runs for minutes; an editor save
or a background commit in that window would leave the stamp vouching for bytes the peer
never read. Regenerate the scope with the same command and check it against the
receipt:

```bash
bash "$review_dir/scope.sh" > "$review_dir/scope.diff"
"<skill-dir>/scripts/peer-review.sh" verify \
  --diff-file "$review_dir/scope.diff" --thread "$review_thread"
```

A non-zero exit means one of two things, and both are refusals to stamp:

- **HEAD or the change set moved** since the review — re-run it rather than
  stamping a stale one.
- **The review did not cover every gate-relevant staged path.** A path- or
  PR-scoped review with other changes staged vouches for a slice while the rest
  of the staged change set goes unread. Widen the scope to cover them (from
  `/commit`, the staged scope in Phase 0), or unstage paths of your own that
  do not belong to this work; ask before unstaging operator-staged files.
  Unstaged and untracked files do not cause this refusal.

Do not stamp a `CHANGES_REQUESTED` round. Adjudicate and repair it in
Phase 3. Once the final round is `CONSENSUS: APPROVED`, regenerate the identical
scope again and install the provider-neutral, receipt-backed marker:

```bash
bash "$review_dir/scope.sh" > "$review_dir/scope.diff"
"<skill-dir>/scripts/peer-review.sh" stamp \
  --diff-file "$review_dir/scope.diff" --thread "$review_thread"
```

For a cross-repository review, pass the same `--repo <target>` used for every
round. A non-zero result is a refusal to commit: the receipt is stale,
belongs to the wrong reviewer, does not cover the gate-relevant staged change
set, or is not approved. A successful stamp vouches only for what was staged
when it was written, possibly nothing. Never replace the failed stamp with a hand-written marker.

The external path ends at a successful `stamp`: give the operator the closing
statement under Operator output. The stamp has already written the marker the
commit gate reads, so this path files no `ReportFindings` call and prints no
findings list.

## Phase 3 — Apply, then let the peer check the repairs

Fix every accepted P0–P2 now, in the same commit. Then regenerate the scope with
the **same command** and resume the **same thread**, so the reviewer verifies the
repairs rather than taking your word for them. With the staged scope from
`/commit`, first re-stage the same explicit paths: a repair left unstaged is
invisible to `git diff --cached`, so the round would re-review pre-repair bytes
and `verify` would pass on the stale index.

```bash
bash "$review_dir/scope.sh" > "$review_dir/scope.diff"
"<skill-dir>/scripts/peer-review.sh" resume \
  --diff-file "$review_dir/scope.diff" \
  --scope "$scope_label" \
  --effort "$level" \
  --thread "$review_thread" \
  --message-file "$review_dir/author-response.md" \
  --output "$review_dir/round-2.txt"
```

**P3s go into the LAST repair batch — never after the final round.** Fixing one
in an early round enlarges the diff every later round must re-read, which is how
a two-round review becomes a six-round one. But applying them *after* the review
converges would leave that code never reviewed, so they ride along
with the last batch of P0–P2 repairs and the closing round covers them. If round
1 converges with P3s outstanding, applying them still costs one resume round.

The same apply-now rule governs them like any other finding — "the reviewer
called it P3" is not one of its three exemptions. Park a P3 only under a named exemption: a
technical constraint proven by reading the code this session and cited
`path:line`, a genuinely cross-cutting fix whose one-line follow-up scope you
file, or the operator saying park it.

`author-response.md` lists, per round-1 finding: what was fixed and where, what
tests now cover it, and the evidence for anything you refuted.

**Applying fixes CHANGES the code the review covered**, so stamp only after the
closing APPROVED round. The Claude same-family fallback likewise records its
gate only after its closing fan-out, as "Recording the fallback's gate"
describes. Skips need an operator-approved reason.

**Run `verify` before the final stamp too.** A passing `verify`, followed by
the approval-only stamp's own final HEAD and diff recheck, is what stands between
"the peer reviewed this" and "the peer reviewed something else". Any edit made after the last round —
a repair, a P3, a stray fix — makes `verify` fail, and the answer is another
round, never a stamp.

`verify` needs an external-peer thread and receipt, so it cannot gate the host-native fallback
below; that path proves the same thing differently, and its rule is stated there.

Four rounds maximum, counted across the peer and the fallback together. You
enforce the count, not the peer: its resume prompt carries no round number and
its thread never sees fallback rounds, so a peer `CHANGES_REQUESTED` that ends
round 4 is cap exhaustion all the same. If round 4 ends in
`CONSENSUS: CHANGES_REQUESTED` or `BLOCKED`, or leaves accepted P0–P2 findings
whose repairs no round is left to check, stop: give the operator the
escalation summary plus your own position on each open item, and say which
repairs are applied but unreviewed. Do not open a fresh thread to seek a
better answer.

**Never wait for a peer's usage limit, at any round, including the last.** A
round the peer cannot run because of a usage or rate limit runs on the
fallback now. Do not schedule a sleep, a monitor, or a later resume for the
limit's reset. Where phase mode tells you to try the peer again before a
later round, that is one immediate attempt per round, and only until the
fallback has run a round (phase mode's missing-tool resume aside); if the peer is still limited, the fallback runs that
round and the rest. Reaching the cap does not change this:
the peer's reset is not a way to buy a round past the cap, and the cap
escalation never offers waiting for the peer as a choice, not even as a
recommendation: an unattended phase that sleeps on a usage-limit reset stalls
for hours, while a fallback round finishes in minutes.

**🛑 Never hand-write the gate's record.** The marker is a one-line record of
HEAD and is trivial to forge — that is not an invitation. On this path,
`peer-review.sh stamp` is the only valid ingress: it validates the approved
receipt under `.git/auto-review/rounds/`, the reviewer, HEAD, exact diff and the
gate-relevant staged change set before atomically writing the legacy marker.
Older `claude-code-review-ok` commands scattered
through git history and transcripts are inert; ignore them.

**Cross-repo reviews:** pass `--repo <target>` to `start`, `resume`, `verify`,
and `stamp`. Without it the launcher binds HEAD, the receipt store, and the coverage
check to whichever repository your shell happens to be sitting in, which for a
cross-repo review is the wrong one in every case.

A project's memory may require the operator's approval before each commit, for
example while they iterate quickly on a UI. Such a rule holds back only the
commit: finish the review and its repairs without asking, then wait for the
operator before committing.

## Fallback — external peer unavailable

If `peer-review.sh` fails because this machine cannot run the selected external
peer — its CLI is missing or unauthenticated, the model is unavailable, the
peer's account has hit a usage or rate limit, or `jq` is absent — run the angles
below immediately. Do not wait for a usage limit to reset: a limit can last
days, and the fallback exists so review never stalls on the peer. That holds
when the limit hits a resume in a later round too: the fallback runs that
round under the same cap (see "Never wait" in Phase 3). Once the fallback has
run a round, it keeps the remaining rounds of the review in both modes, and
phase mode's peer retry no longer applies (its missing-tool resume, under
Cumulative phase mode, is the one exception): the peer's thread never saw the
fallback's findings or repairs, so a resumed peer would neither recheck them
nor accept them as in scope. When
the fallback follows peer rounds, give every finder and verifier the peer's
round outputs alongside the diff, pass each accepted peer P0–P2 finding to the
verifiers as a candidate, and record a verdict on every finding the peer
returned. An accepted peer finding closes only when the current code shows
its repair, a verifier refutes it with evidence, or it was parked under a
Phase 3 exemption or an operator deferral; an UNSUPPORTED verdict or a missing
trigger path does not drop it, because you already accepted it on the peer's
evidence. Without this the closing fan-out could approve past a peer finding
nobody rechecked. A reviewer
exit with a resumable thread is a transient failure only when its output
names a transient cause such as a network error; retry that once, then fall
back.

Give each angle below that applies at this effort level to an agent of its own,
a finder, and start the finders in parallel through the host's native subagent
facility (Claude's Agent tool or Codex's collaboration tools: `spawn_agent` for
each angle, `wait_agent` for completion, and `send_message`/`followup_task` for
verifier follow-up). Then run the verify pass on what they return. The fallback
produces no external-peer receipt, so it must not call the provider-neutral
stamp. The closing statement (Operator output) names the same-family host
fallback, so nobody is misled about which model reviewed the code. On Codex,
where `ReportFindings` is unavailable, and on a Claude fallback whose target is
not the session's own repository or worktree, the statement must also say
explicitly that this fallback filed no commit-gate record for the target.

Finder and verifier agents are read-only, like the external peer: they do not
edit, stage, or run a mutation experiment, and they name an experiment for the
host to run instead. An agent knows only what its prompt says, so every finder
and verifier prompt holds this read-only rule, the diff or the command that
prints it, the API-behavior grounding below, and the peer's round outputs when
the fallback follows peer rounds. A finder's prompt adds the effort level, the
text of one angle, and the next four paragraphs. A verifier's prompt adds the
candidates it judges, everything from "How a verifier judges" through the
trigger-path rule, and the repo's runtime-reality fact sheet when it has one.
Paste the grounding word for word. Pass the rest on in full, or name this file's
absolute path, the passages to read in it, and what `<skill-dir>` stands for. Do
not summarize it: a rule lost in a summary is not applied, and nothing shows
that it was lost.

**Candidate limit.** Return at most 6 candidates, or at most 8 at `xhigh`. If
you have more, keep the ones with the most serious consequences. The limit is not
a target, so a short list or an empty one is an acceptable result.

**What to return.** Give each candidate four fields; the Design angle adds the
details it asks for. `file` is the path relative to the repository root, and
`line` is the line number in the new version of the file where the defect sits;
for removed code, use the nearest line that remains. `summary` is one sentence
that says what is wrong, not what should be done about it. `failure_scenario`
gives the input or state, the steps that follow from it and the wrong outcome,
in enough detail for someone else to check it without asking you. Outside angles
A to E nothing has to crash for a candidate to count, so there
`failure_scenario` names a concrete cost instead: the duplicate or the wasted
work, what becomes harder to maintain, which rule is broken, what a comment
misstates, or which claim lacks evidence.

**Independence.** Report every candidate that your angle turns up, even if it
seems to belong to another angle as well, unless your angle's prompt sends that
kind of problem to a named angle. You cannot see what the other finders return,
so if you leave something for them it may be lost. Duplicates cost little,
because the host merges them before verification.

**Uncertain candidates.** If you suspect a defect but could not settle it,
return the candidate anyway, provided you can describe how it would go wrong.
Say in `failure_scenario` exactly what you are unsure about, such as whether a
caller can ever pass an empty list, and what you already checked. A verifier
will examine that question, so do not drop the candidate and do not word it as
more certain than it is. A general feeling that some code is risky, with no
failure or cost you can describe, is not yet a candidate.

**API-behavior grounding — include verbatim in every finder AND verifier
prompt:** "Any claim about how a framework or vendor API behaves — used to
flag a bug or to refute one — must be verified in this session against
documentation you can reach, or against the repo's own working usage of that API.
Search with `grep -r` every folder that
`git config --type=path --get-all auto-review.docs` prints; it may print none,
and a missing entry does not prove that an API is absent. For an Apple API, also
query Xcode's documentation search (`mcp__xcode__DocumentationSearch`) when it is
available, as an equal source. A behavior claim you
cannot verify is tagged `[unverified]` and cannot by itself establish or
contradict a finding. An UNSUPPORTED verdict must identify missing evidence,
not assert an unverified reason the failure cannot happen." Subagent context is not guaranteed to carry the session's
guardrails (Explore/Plan skip CLAUDE.md; hooks don't inject reminders into
subagents) — the prompt is the only reliable carrier.

**Angle A — changed lines.** Open the file and read each changed line within its
whole function, because the hunk alone does not show which values can reach it.
A defect on a line the diff left alone counts too when it sits in a function the
diff touches. Pick specific inputs and starting states, including empty, very
large, failed and hostile ones, such as text that ends up in a query or a path,
and work out what the new code does with each. Then do the same for the order of
events: two callers at once, a step that finishes late or never, an error nobody
looks at. Consider every system the project runs on, since a tool or path can
behave differently there. Compare that result with what the function's name,
documentation, tests and callers say should happen. You have a defect when you
can name an input that leads to a wrong result, a crash or damaged data. For
example, a page count computed as `total // page_size` loses the last page
whenever the total is not an exact multiple. Code that is merely written in an
unusual style is not a defect.

**Angle B — removed behavior.** Work from the lines the diff takes out, and
write down what the old code did that someone could depend on: checks, defaults,
cleanup, errors raised, the order of steps. Then look for each item in the new
version. If an item moved, confirm that its new home runs in every case the old
one covered. Deleted or loosened tests are useful here, since each one records
something the code used to promise. One is also a candidate by itself when the
behavior is still there and nothing else tests it. Report an item when it is
gone and some input or caller still needs it. A comment or commit message that
calls the removal deliberate does not settle this, because the author may be
wrong about who needs it; quote it in the candidate. An example is a retry loop
replaced by a single call while the callers still assume that brief network
failures are handled for them.

**Angle C — callers and callees.** For each function, type, constant, file
format or command whose behavior changed, search the repository for everything
that uses it, including tests, scripts, configuration and references by string
name. Read those places and check that they still agree with the new arguments,
return values, errors, units and timing. Then go the other way: open the
functions that the changed code calls and check that they accept what it now
passes and return what it now expects. A defect here names both ends, the
changed line and the line that no longer fits it, which the same diff may also
have changed. For example, a lookup that now returns `None` for a missing record
breaks a caller in another module that still catches `KeyError`.

**Angle D — language and platform traps (xhigh only).** Find out which language
versions, shells, operating systems and database engines the project supports,
then look in the changed lines for constructs whose real behavior differs from
what they appear to say. Consider evaluation order, implicit conversion, object
lifetime, text encoding, time zones, and tools that behave differently between
systems. In a shell script, for instance, `local out=$(cmd)` reports the success
of `local`, so a failure of `cmd` goes unnoticed. Confirm the behavior in the
documentation for the supported version, or with a small command that writes
nothing to the repository. Report the trap only if this code can actually fall
into it on a supported platform.

**Angle E — wrappers (xhigh only).** Look at any changed code that stands in
front of something else, such as a cache, a proxy, a decorator, an adapter or a
subclass that overrides a method. Follow each operation from the outside to the
wrapped object and check that it arrives there the intended number of times,
with its arguments, result and errors intact. One kind of defect is a path that
skips the layer, such as a bulk write that goes straight to the store and leaves
stale entries in the cache in front of it. The other kind is a path that leads
back into the layer, such as a log handler that reports its own write failure
through the logger it serves. Start from the operations that callers use, not
from those the wrapper defines, or an operation it forgot to pass on stays
unnoticed. Name the operation and list the calls it passes through, so that the
skipped or repeated step is visible.

**Reuse.** For each new function or block of logic, work out what job it does
and search the repository, and the rest of the diff, for code that already does
it. A copy with small differences counts too, when one version with a parameter
could serve both. Search by behavior as well as by name: try the library calls,
constants and error messages that an existing version would contain. Read the
existing helper before you report it, and check that it handles the same inputs
and failures and can be imported from the new location. A real finding gives the
helper's path and name and says what the duplicate costs, for example that a
later fix to path validation would reach only one of the two copies. Two pieces
of code that look alike but would change for different reasons are not
duplicates.

**Simplification.** Look for parts of the change that a reader has to understand
but that the result does not need. Examples are a parameter that every caller
sets to the same value, a branch that no input can reach, a stored value that
could be computed where it is used, a class that only forwards to one function,
nesting that early exits would remove, or old code that the change leaves
without a caller. Check the callers and tests first, because something that
looks unnecessary may cover a case you have not seen. Describe the simpler form
concretely enough that someone could write it, and state that behavior stays the
same. Do not report a preference between two forms of similar difficulty.
Coordination mechanisms and cross-boundary bookkeeping go to the Design angle.

**Efficiency.** Find out how often the changed code runs and how large its
inputs get, then look for work whose result is unused, already available or
obtainable in fewer steps, and for waiting that could overlap or happen off a
path the user is waiting on. Typical cases are a query issued once per row, a
file parsed again on every call, a whole collection loaded to read one item, and
a resource, or a large value that a long-lived callback still refers to, held
long after its last use. State the expected scale and what the waste amounts to
at that scale, such as 500 queries to draw a list of 500 plans. Check that the
cheaper version would give the same result, including when the underlying data
changes. Leave out savings that nobody would notice at the sizes this project
handles.

**Altitude.** Ask where the problem that the change solves actually begins, and
compare that with the place where the change was made. A fix is too low when it
corrects a symptom in one caller while the shared code keeps producing the bad
value for the others. It is too high when general code gains a condition that
exists for a single caller, unless the general rule itself is wrong; then that
rule is what should change. To check, trace the bad value or state back to its
origin and look for other places that receive it. Report the level at which the
fix belongs and a case that the present fix misses or burdens, for example a
second command that reads the same unnormalized path and still fails.
Coordination mechanisms and cross-boundary bookkeeping go to the Design angle.

**Design.** Read item 4, **Design**, under "Review order" in
`<skill-dir>/references/review-contract.md` and apply it to the
diff. Return each candidate with its kind (necessity, compensation, or
ownership), the mechanism, the failure it would prevent, and the evidence you
searched for.

**Conventions.** Find the written rules that apply to the changed files: agent
instruction files such as `CLAUDE.md`, `CLAUDE.local.md` or `AGENTS.md` at the
root and in parent directories of those files, the user's own
`~/.claude/CLAUDE.md`, and contribution guides. Follow a reference from one of
them only when it leads to rules for this kind of file or change, not to plans,
history or reference material. Check the changed lines against each rule that
covers them, and read the rule in full so that you notice its exceptions. In
every candidate, quote the rule word for word with its file and line, and quote
the line of code that breaks it. If you cannot quote both, do not report it. A
habit you infer from nearby code is not a written rule, and neither is general
good practice.

**Comments and instructions.** For each comment, documentation passage, or
standing agent instruction (CLAUDE.md, AGENTS.md, a skill or agent definition)
the diff adds or changes, check that it is true of the current code. For a
comment or standing instruction that states a constraint, also check that a
reader who never saw the authoring session can tell what the constraint is and
what breaks if it is ignored; explanatory documentation and status records need
only be true and clear. Flag a citation offered in place
of the reason; a supporting issue, measurement, or vendor link is fine. Leave
required license and attribution records intact. Do not flag length or style
alone, and do not review comments the diff leaves untouched unless it makes
them false.

**Test claims.** Find claims the change, its plan, or its author relies on
that a named test or gate rejects a named fault. For each, look for retained
evidence: that test's own assertion failing because of that fault, from a
genuine red or a one-fault mutation, then a pass on correct code. A green run,
a compiler or harness failure, a skipped test, or an unrelated failing
assertion does not count, and a mutation of finished code never establishes
test-first order. Accept an existing attributable red. Flag a consequential
claim without such evidence and name the bounded experiment the host should
run in an isolated copy. Ignore tests no claim relies on.

**Verify.** Before verification, the host combines candidates that describe the
same defect into one. Two candidates are the same when they have the same cause,
a single repair would resolve both, and the same rules decide them, even if
their angles, wording or line numbers differ. They are different when each needs
its own repair, even if they point at the same line. A correctness finding and a
quality or design finding stay separate, and so do design candidates of
different kinds, because a verdict that settles one does not settle the other.
The merged candidate keeps the most precise location and the most detailed
failure scenario, along with any doubts or extra evidence from the others. When
one of them is an accepted peer finding, it stays one. If it is unclear whether
two candidates are the same, they stay separate.

After merging, the host groups the remaining candidates by location and starts
one verifier for each group. Candidates share a location when they are in the
same file and point at the same line or at the same statement.

**How a verifier judges.** Judge each candidate separately, because one may hold
up while its neighbor does not. Read the code itself, beyond the diff where the
candidate leads there, instead of relying on the finder's account. For a design
candidate, first read item 4, **Design**, under "Review order" in
`<skill-dir>/references/review-contract.md`, which the rules below call the
contract's Design item.

Each candidate gets exactly one verdict: **CONFIRMED** (verified source
or observed behavior establishes the defect — cite it), **PLAUSIBLE** (evidence
supports the trigger and impact but a named residual condition remains uncertain
— state it; lack of a reproduction alone is insufficient), **REFUTED** (contradicted or already handled
— cite the evidence), or **UNSUPPORTED** (the required trigger, impact, or
structural cost has not been established — name the missing evidence).

Use the same evidence threshold at every effort level. Rare failures remain
reportable when supported by a concrete path and meaningful consequence;
uncertainty alone neither proves nor disproves a defect. Refute reachability
with current source evidence, verified platform documentation, or observed
behavior, whether or not a runtime-reality fact sheet exists. Do not invent
timing or lifecycle guarantees to assert or dismiss exposure.
A design candidate is REFUTED only by the closure the contract's Design item
gives its kind, by disproving that kind's condition, or by showing from the code
that it is not a coordination mechanism as that item defines one; "pure style"
does not refute it. Grade a design candidate CONFIRMED when the mechanism, its
cost, and its kind's condition are all verified — for necessity the missing
evidence, for compensation the producing choice and the supported alternative,
for ownership the competing owner or duplicated bookkeeping the diff adds — and
PLAUSIBLE when one is uncertain.

**Trigger path required.** Every surviving correctness finding must name its
production trigger path. "If X were nil here" is not a path. A finding with no
nameable path is dropped regardless of verdict; quality and design findings are
exempt.

Adjudicate CONFIRMED and PLAUSIBLE against the evidence threshold above before
accepting a finding. Drop REFUTED and UNSUPPORTED. A reviewer vote is not
evidence; the host resolves disagreements from the cited sources, not by
counting votes. Repair accepted findings as Phase 3 describes, then run a fresh
fan-out over the repaired diff, within the same four-round limit. The closing
fan-out is the latest one over the current diff; when the first fan-out leaves
nothing to repair, it is the closing one and no second fan-out is needed. The
fallback approves when its closing fan-out leaves no accepted finding
unrepaired other than one parked under a Phase 3 exemption.

### Recording the fallback's gate

On Claude, a commit gate's hook writes the marker whenever `ReportFindings` is
called, so that call is this path's only gate writer, and it opens the gate the
moment it runs. Without a gate the call writes no marker; make it all the same,
because this session cannot tell reliably whether a gate is installed. Call it
exactly once, after the fallback
approves, with `{"level": "<level>", "findings": []}`. The empty list is
deliberate: the findings are already fixed, the call exists to write the gate
record, and a populated list would render findings the operator does not want.
The gate's hook has to accept an empty list as a review. Do not call it before the closing
fan-out approves: an early call opens the gate on code
whose repairs nobody has reviewed, and an interrupted session would leave the
gate open on a known defect.

Skip the call when the review target is not the repository or worktree the
session sits in, judged by comparing `git rev-parse --absolute-git-dir` in each.
The hook writes the marker for the session's working directory, not the
target, so the call would open the wrong gate on unreviewed code and leave the
target's gate shut. In that case the closing statement says that no commit-gate
record was filed for the target, as it does on Codex.

On Codex, which has no such tool, end with the closing statement under Operator
output.

**Snapshot rule for this path.** There is no external-peer thread, so `verify`
cannot run; the closing fan-out having completed is the proof a review
happened. The staleness risk is the same one `verify` exists for, so hold the
same line by hand: re-run `bash "$review_dir/scope.sh"` immediately before the
`ReportFindings` call and compare it to the diff the closing fan-out read. If
it changed, the fan-out reviewed different bytes than the gate record would
vouch for, so run another fan-out instead of calling it.
