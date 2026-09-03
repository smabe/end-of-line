# clu-plan: proportionate research and audit, operations content relocated (#101)

## Phase map
**Phase p1 — Relocate the operations content out of clu-plan (#101)**
- Enters when: start here
- Done signal: the three repointed test pins are green and `clu-plan/SKILL.md` no longer contains the protocol-reaction, teardown, or `clu ship` runbook text — see the shard.
- If it fails: no gate — fix-forward; p2 edits different sections of the same file and can wait.
- Shard: `plans/clu-plan-proportionate-p1.md`

**Phase p2 — Port the proportionate research and audit model into Step 2 / Step 3b**
- Enters when: p1 is committed (both phases rewrite `clu-plan/SKILL.md`; p2 re-measures its line anchors at p1's commit).
- Done signal: no surviving text in clu-plan names the research teams, the agent-count table, a mandatory conditional specialist, or three fixed auditors — see the shard.
- If it fails: no gate — fix-forward.
- Shard: `plans/clu-plan-proportionate-p2.md`

## Status & cold-start
**Approval: APPROVED 2026-09-03**
**Operator decisions:** audit-split trigger is the draft's clu-specific one (named risk only, row count excluded) — approved without override.
**Authored at: 74d03831af8698bfc013de8d6dbe6d9350eb95eb**
Verification pass 2026-09-03 (three auditors, multi-phase split) — grounding:
65 claims, 45 resolve, 15 partial, 5 false, 5 unchecked (projections over
unwritten text) · executability: 12/12 Done criteria covered after fixes, 3
forks handed to a worker (all closed) · coherence: 16 contradictions. Fixed
(named): pin count "four" → three; audit-split rule rewritten as a locked
clu-specific trigger (named risk only, row count excluded) and PROMOTED to the
operator; Non-goal on template output narrowed to the sections clu's code
reads, with the two added sections declared; #101 attached to p1's outcome
only; README replacement text no longer contains "single file"; clu-plan
pointer text no longer contains the moved heading; 1308–1349 is pointer-only,
not merged; hook comment is a rewrite at `:90-91`; "~155" → "~160" with the
line budget mechanism (Step 2 ≤ 150, Step 3b ≤ 110) added to p2; "nine" → six
cross-reference sites; the two operations.md grep literals unified; the
token criterion checks each of four tokens; the moved stale-skill command
(`--only clu-plan` → `clu-monitor`) named as a permitted edit; "keep the
stronger sentence" replaced by "clu-monitor's stays"; operations.md insert
point (after `:1224`, before `:1231`) and the already-present content
(`:1244-1245`, `:1075-1102`, `:819-850`) named; the Step 5 renumber
instruction removed (item 8 is last); Stage zero's three team references
(118/122/123) added to p2's Work; clu-plan `:873` and `:969` ("third
carve-out") added to p2's Work; single-auditor prompt and effort locked;
`## Scope contract` insert point moved before `## Locked design decisions`;
precedence rule given its collision list; anchor-shift statement corrected;
line citations corrected (`/diagnose` 109–114, bake-in 489–495, template
498–598, axis briefs 747–864, new-file rule 1210, inner-loop 1285, `clu
integrate` 1410, ops Task-list mode 1934–2051 and "Claude usage" 2035–2051,
bundled fork step 6 `:224`, brief contract `:753-870`, abe-skills `:52-165`,
test file 31 lines, `--task-list` occurrence claim, fallback-site count).
0 refuted · 1 promoted (audit-split trigger) · 0 uncheckable.
p1 SHIPPED 2026-09-03 — commit `932839f` (closes #101).
**Spec check at p1** — 7/7 Work items evidenced · 1 unclaimed file claimed:
`docs/architecture.md:688` (the same push-branch claim the phase corrects in
operations.md; planning miss, added to Files touched).
**Downstream sweep at p1** — opened `plans/clu-plan-proportionate-p2.md`: its
line anchors below 1052 are unchanged; Critical rules now start at clu-plan
`:1069` (was 1155), "New file mirrors" at `:1124` (was 1210), "Sequential queue
execution" at `:1222` (was 1308), `## Worked example` at `:1270` (was 1415).
p2's locked decision already orders a re-measure; anchors annotated in place.
`code:` no guard, clamp, or fallback in shipped source was built for anything
p1 pinned — p1 moved prose only.
p2 SHIPPED 2026-09-03 — commit `ae226b1`.
**Spec check at p2** — 8/8 Work items evidenced · none unclaimed (the sub-plan
template's `Scope trace:` line is an unnamed section of the named file,
required by Work item 4).
**Downstream sweep at p2** — no unshipped shards; `no sweep — nothing renamed,
moved, or pinned` beyond the template additions, which are inert to
`parse_sessions_index`. `code:` none.
**Size criterion revised** — file 1,149 lines (criterion said under 1,100),
Step 2 193 / Step 3b 153; planning miss recorded in p2's Findings. Operator
accepted the measured size at ship (2026-09-03: "That's fine we can accept
that"); the pasted-brief design stands.
**Shipped 2026-09-03** — all phases; archived per this repo's `plans/archive/<slug>/` layout.

## Goal
Bring `/clu-plan` onto the research and audit model the operator's `/plan` now
uses — one investigator plus specialists by named risk, one auditor split only
on named risk, findings admitted against a frozen scope contract — and close
#101 by moving the ~160 lines of operations content (task-list protocol
reactions, Monitor teardown forensics, the `clu ship` runbook and command
detail) to `/clu-monitor` and `docs/operations.md`, leaving pointers.

## Scope contract
- **Requested outcome:** two named outcomes. (1) `/clu-plan`'s Step 2 and Step
  3b prescribe one primary investigator plus one specialist per risk dimension
  present, and one combined auditor split into three only on named risk, with
  findings classified DIRECT / PREREQUISITE / SAFETY / ADJACENT against a scope
  contract frozen before research. (2) Issue #101: the Monitor-protocol
  reactions, watch-teardown forensics, and `clu ship` runbook leave `/clu-plan`
  for `/clu-monitor` and `docs/operations.md`, with pointers left behind.
  Outcome (2) is p1 and closes #101; outcome (1) is p2.
- **Named semantic boundary:** `/clu-plan`'s research and verification
  prescriptions and their cross-references; `/clu-plan`'s operations sections,
  their test pins, and the SessionStart hook's provenance comment; the
  destination sections in `/clu-monitor` and `docs/operations.md`.
- **Explicit inclusions:** `end_of_line/skills/clu-plan/SKILL.md`;
  `end_of_line/skills/clu-monitor/SKILL.md`; `docs/operations.md`;
  `tests/test_task_list_skill_wire.py`; `end_of_line/hooks/clu_session_start.py`
  (one comment, rewritten in place); `README.md` line 75;
  `end_of_line/skills_manifest.json`.
- **Explicit exclusions:** the bundled `/plan` fork
  (`end_of_line/skills/plan/SKILL.md`, resynced in `ce4c407`); `/clu-phase`;
  supervisor, dispatch, and `clu ship` code; the `## Sessions index` table
  format and the worker callback contract; the hook's emitted text
  (`TASK_LIST_PROTOCOL_INSTRUCTION`, whose header line is the only thing
  `tests/test_session_start_hook.py:323` pins); the abe-skills repository.
- **Intent class:** bounded outcome

## Non-goals
- No change to the sections clu's code reads from a master: `## Sessions
  index` (the only section `parse_sessions_index` parses,
  `end_of_line/plan_parser.py:48-61`) and the sub-plan's `## Produce` /
  `clu complete` exit contract that `/clu-phase` executes. p2 ADDS two master
  sections, `## Scope contract` and `## Parking lot`, which are inert to both —
  the same footing `## Verification record` was added on (clu-plan `:625`).
- No rewrite of `docs/operations.md` beyond the `clu ship` merge and the two
  sentence-level corrections p1 names. The `CLAUDE_CODE_ENABLE_TODO_TOOLS`
  failure is explained at three sites today (`docs/operations.md:1934-2051`,
  `:2274-2290`, `clu-monitor/SKILL.md:233-238`); p1 adds no fourth, and
  consolidating them is a docs restructure outside this plan.
- No change to the hook's emitted text. `clu_session_start.py:92-123` is a
  strict compressed subset of the clu-plan section — it lacks the
  PushNotification rule (clu-plan 1123–1124), the ignore-non-`TASK_*` rule
  (1133–1135), the stale-skill fallback (1137–1140), and the forensics
  (1052–1078), and carries nothing clu-plan lacks — so nothing in it goes
  stale when the section moves. Only its provenance comment at `:90-91` is
  rewritten.
- No re-litigation of clu-plan's clu-specific rules that the fat model did not
  own: stage-zero fork routing keyed on the Sessions-index row set, marker-free
  briefs (clu-plan stays invisible to the `Plan agent:` dispatch hook by
  design), the stricter verify-or-block, `## Verification record`, the one-pass
  audit rule, and the Step 5 ship-guard re-verify all survive p2.
- No pointer-only relocation of the arming step. Clu-plan 1021–1043 ("Arm live
  progress monitoring") stays verbatim: it is the authoring session's own
  action after `clu queue add`, and `tests/test_skill_wire.py:25,30` plus the
  arming pin key on it.

## Files touched
- `end_of_line/skills/clu-plan/SKILL.md` — p1, p2 — p1 removes 1052–1141 and
  1350–1414 (at `74d0383`) and the `clu ship` command detail inside 1308–1349,
  leaving pointers; p2 rewrites Step 2 (96–466) and Step 3b (699–909) and six
  cross-reference sites (Step 3, master template, Step 4, Step 5, Critical
  rules, Worked example).
- `end_of_line/skills/clu-monitor/SKILL.md` — p1 — gains the protocol-reaction
  and teardown content under "Live in-session feed".
- `docs/operations.md` — p1 — `clu ship` runbook merged into "### `clu ship` —
  post-worker integration"; `:1224` mode-table push claim corrected;
  `:1989-1990` glyph delegation repointed.
- `tests/test_task_list_skill_wire.py` — p1 — three protocol pins repointed to
  clu-monitor; the arming pin stays on clu-plan.
- `end_of_line/hooks/clu_session_start.py` — p1 — comment at `:90-91` only.
- `README.md` — p1 — line 75 rewritten for the current bundled `/plan`.
- `docs/architecture.md` — p1 — `:688` push-branch claim corrected (added
  during p1; planning miss).
- `end_of_line/skills_manifest.json` — p1, p2 — regenerated after each phase's
  skill edits.

## Background findings
- `tests/test_task_list_skill_wire.py` (31 lines) reads only
  `clu-plan/SKILL.md` (`:14`) and asserts four literals: the arming string
  `clu watch --project . --plan <slug> --task-list` (occurs once, at clu-plan
  `:1036`, inside the arming step that stays), the heading `Reacting to
  task-list protocol` (`:1079`), and the token pairs `TASK_CREATE`/`TaskCreate`
  and `TASK_UPDATE`/`TaskUpdate` (all occurrences inside 1079–1141). The three
  non-arming pins move with the section.
- `docs/operations.md:1224` says a direct ship pushes "origin main + branch";
  `end_of_line/cli.py:6182` pushes main unconditionally and `:6197-6199` pushes
  the branch only under `if keep_remote_branches:`. clu-plan's runbook
  (1359–1363) has this right; operations.md is the stale copy, so merging onto
  it without the fix fossilizes the wrong claim.
- `docs/operations.md:1989-1990` delegates the `└ ` (U+2514) child-subject
  glyph to "`/clu-plan` SKILL.md" by name — a pointer that dangles once the rule
  moves.
- `docs/operations.md:1934-2051` ("#### Task-list mode") already owns most of
  the task-list protocol: line shapes, the event→status→msg table, bootstrap
  ordering, and a "Claude usage via `/clu-plan`" subsection at 2035–2051
  restating TaskCreate/TaskUpdate and out-of-order buffering. It also already
  carries the merge-tree/commit-tree description at `:1244-1245` and
  `keep_remote_branches` semantics at `:1075-1102`, both outside the `clu ship`
  section p1 merges into. `clu-monitor/SKILL.md:213-239` has the arming block
  and the tool-availability fallback but no line shapes, glyph, or teardown.
  The teardown / stray-`clu watch` process-tree forensics (clu-plan 1052–1078)
  exists nowhere else.
- `tests/test_skill_fences.py` runs only `<!-- skilltest -->`-tagged bash
  fences: clu-plan has none, clu-monitor has two (`:51-54`, `:96-100`), neither
  touched. `tests/test_skill_lint.py` checks `clu <verb>` inside fenced blocks
  only, under `end_of_line/skills/`; `clu integrate` at clu-plan `:1410` is
  prose and must stay prose at its destination.
- The model to port: bundled `end_of_line/skills/plan/SKILL.md:82-192` (scope
  contract, forks, research router with its six-row table at `:136-142` and
  anti-inflation rule at `:145-152`, classification), `:224-246` (audit split
  and exits), and the brief contract at `:753-870` ("Research briefs", "Plan
  audit", "Exits"). The worker reads the bundled copy, which is in this repo;
  its upstream is `~/projects/abe-skills/skills/plan/SKILL.md:52-165,197-219`.
- clu-plan has no scope contract, no admission classes, and no `## Parking
  lot` (grep at `74d0383`: zero hits for "scope contract", "PREREQUISITE",
  "ADJACENT", "Parking lot"). Its scope control today is the reuse and
  exclusion-safety specialists' "bake the recommendation in" mechanism
  (`:489-495`, `:1210-1232`).
- Sizes at `74d0383`: clu-plan 1,525 lines; Step 2 is 371 lines, Step 3b is
  211. p1 removes ~160 (1,525 → ≤1,380). p2's budgets (Step 2 ≤ 150, Step 3b
  ≤ 110, Critical rules −25, template and worked example +30) land the file
  near 1,050.

## Done criteria
- `rg -n "Team A|Team B|Team C|A1 —|B1 —|C1 —|C2 —|reuse specialist|exclusion-safety specialist|exclusion specialists|inner-loop specialist|4 agents|7 agents|Reacting to task-list|TaskStop|clu integrate" end_of_line/skills/clu-plan/SKILL.md` returns no hits.
- `python3 -m unittest discover -s tests` green after each phase, including
  `tests/test_task_list_skill_wire.py` (repointed) and
  `tests/test_skill_wire.py`.
- `python3 scripts/gen_skill_manifest.py --check` exits 0 at each phase's commit.
- `wc -l end_of_line/skills/clu-plan/SKILL.md` is under 1,150 (from 1,525)
  *(revised from 1,100 after p2 — see Status and p2's Findings)*.
- A dry read of `/clu-plan` Step 2 on a one-row plan that modifies existing
  code prescribes exactly one research agent unless a table dimension is named
  in the request.
- `rg -n "main \+ branch|SKILL.md instructs the agent" docs/operations.md`
  returns no hits.
- Issue #101 closes on p1's commit (`Fixes #101` in its summary).

## Parking lot
- clu-plan 1044–1050 ("Cross-plan wedge events") overlaps
  `clu-monitor/SKILL.md:158-212` on the `--operator` dashboard. ADJACENT: not
  named by #101, and p1 leaves the arming step it belongs to intact.
  **Ship disposition:** dropped — a 7-line overlap that reads correctly in
  both places; not worth a follow-up.
- The `CLAUDE_CODE_ENABLE_TODO_TOOLS` failure is explained at three sites
  (Non-goals). ADJACENT: consolidation is a docs restructure.
  **Ship disposition:** dropped — three consistent sites; consolidate if a
  fourth ever appears.
- clu-plan's runbook and operations.md each carry `clu ship` detail the other
  lacks (four validate outcomes vs the exit-12 sample output at `:819-850`).
  p1 merges the runbook in; a full two-way consolidation is ADJACENT.
  **Ship disposition:** done in p1 beyond the plan — the outcomes, the
  diagnostic, and the `as_pr` guidance all landed in operations.md; the
  exit-12 sample already lived there. Nothing left to consolidate.
- `README.md:76` (`/clu-plan` one-liner) is accurate; only the `/plan` line is
  false. Left as is. **Ship disposition:** dropped — nothing to do.
