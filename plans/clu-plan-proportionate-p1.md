# clu-plan-proportionate-p1 — Relocate the operations content out of clu-plan (#101)

You are phase `p1` of the `clu-plan-proportionate` plan. This phase moves the
task-list protocol reactions and Monitor teardown forensics from `/clu-plan` to
`/clu-monitor`, merges the `clu ship` runbook into `docs/operations.md`, leaves
pointers behind, repoints the test pins, and fixes the README's `/plan` line —
as one commit whose summary carries `Fixes #101`.

## Locked decisions
See the master `plans/clu-plan-proportionate.md`. The decisions binding this phase:
- Protocol reactions (clu-plan 1079–1141 at `74d0383`) and teardown forensics
  (1052–1078) go to `end_of_line/skills/clu-monitor/SKILL.md` under
  `## Live in-session feed (\`clu watch\`)`, after its existing tool-availability
  paragraph (`:233-238`). The `clu ship` runbook (1350–1414) goes to
  `docs/operations.md` `### \`clu ship\` — post-worker integration` (`:1201-1230`).
  Operator sign-off: #101's proposal, reaffirmed in this session.
- The queue-shape guidance in "Sequential queue execution requires waiting"
  (1308–1349: serialize vs concurrent, ship-then-`clu init` ordering) stays in
  clu-plan; only its `clu ship` command detail is replaced by a pointer. It is
  not merged into operations.md, which already documents the commands.
- The arming step (clu-plan 1021–1043, "Arm live progress monitoring") stays in
  clu-plan verbatim; `tests/test_skill_wire.py:25,30` and the arming pin depend
  on it.
- Test pins move with the content, test first: the three protocol assertions in
  `tests/test_task_list_skill_wire.py` are repointed to clu-monitor's file
  BEFORE the text moves, so the suite is red until the move lands.
- Moved text is moved, not rewritten. Paste it verbatim at the destination; the
  only permitted edits are the ones this shard names: the lead-in sentence
  given below, the heading, the one stale-skill command, and the two
  operations.md corrections. Where clu-plan's tool-availability paragraph
  (1081–1089) and clu-monitor's existing one (`:233-238`) differ, clu-monitor's
  wording stays and clu-plan's paragraph is dropped — no merge.

## Work
- Scope trace: DIRECT — #101 names these three sections and their pins;
  SAFETY for the two operations.md corrections, because merging the runbook
  onto `:1224`'s wrong push claim fossilizes it and moving the glyph rule
  strands `:1989-1990`'s pointer.
- `tests/test_task_list_skill_wire.py` — first. `_SKILL_PATH` points at clu-plan
  and `:14` reads it into `cls.content`. Add a second path for
  `skills/clu-monitor/SKILL.md` read into a second class attribute; keep
  `test_clu_plan_skill_arm_uses_task_list_flag` on clu-plan's content; move
  `test_clu_plan_skill_has_task_protocol_reaction_section`,
  `..._mentions_task_create_handler`, `..._mentions_task_update_handler` to the
  clu-monitor content and rename them `test_clu_monitor_skill_...`. Run the
  file: three tests red, one green.
- `end_of_line/skills/clu-monitor/SKILL.md` — after `:238`, add two `###`
  subsections under the existing `##` section. First
  `### Reacting to task-list protocol notifications`, opening with the lead-in
  "Once a `--task-list` Monitor is armed, react to its lines as follows:" and
  then clu-plan 1079–1141 verbatim minus 1079 (the heading, already written)
  and minus 1081–1089 (the tool-availability paragraph clu-monitor already
  carries). Inside the pasted text, the stale-skill fallback at 1137–1140 says
  `clu install-skill --force --only clu-plan`; change `clu-plan` to
  `clu-monitor`, since the rules now live here. Then
  `### Tearing down the Monitor` carrying clu-plan 1052–1078 verbatim with its
  leading "8. **Tear down the Monitor when the plan completes.**" list marker
  turned into the paragraph's first sentence. The heading text `Reacting to
  task-list protocol` and each of the four tokens `TASK_CREATE`, `TaskCreate`,
  `TASK_UPDATE`, `TaskUpdate` must survive on unwrapped lines (the pins are
  substring checks).
- `docs/operations.md` — in `### \`clu ship\` — post-worker integration`
  (`:1201-1230`), insert after the mode table (`:1224`) and before
  `### Configuring \`test_command\`` (`:1231`) the parts of clu-plan 1350–1414
  operations.md lacks: the four validate outcomes (`clean` /
  `textual_conflict` / `suite_failed` / `merge_error`, clu-plan 1388) and the
  `clu integrate` deprecation (1410–1414) as prose — never inside a fenced
  block. Do NOT re-add what operations.md already has elsewhere: the
  merge-tree/commit-tree description (`:1244-1245`), `keep_remote_branches`
  semantics (`:1075-1102`), and the exit-12 / `--approved` flow (`:819-850`);
  clu-plan's restatements of those (1381–1404) are dropped, with `:819-850`
  winning on wording. Correct the mode table row at `:1224`: direct ships push
  `origin main`; the branch is pushed only when `keep_remote_branches: true`
  (`cli.py:6197-6199`). Rewrite `:1989-1990` so the `└ ` glyph rule is
  attributed to `/clu-monitor`'s "Reacting to task-list protocol notifications"
  section, not `/clu-plan`.
- `end_of_line/skills/clu-plan/SKILL.md` — delete 1052–1141 and 1350–1414. In
  place of 1052–1141 write one pointer bullet as Step 5's item 8: "**Teardown
  and protocol reactions** — see `/clu-monitor`, section \"Live in-session
  feed\": it owns tearing the Monitor down and reacting to `--task-list`
  lines." (Do not write the literal heading `Reacting to task-list`; the
  master's Done criterion greps clu-plan for it.) In place of 1350–1414 write:
  "**Post-worker integration** — `clu ship` modes, validation outcomes, and the
  gated-repo flow are documented in `docs/operations.md`, section \"`clu ship`
  — post-worker integration\"." Inside 1308–1349, replace the `clu ship`
  command lines with the same operations.md pointer and keep the rest. The
  Critical-rules cross-reference at `:1208` targets "Sequential queue execution
  requires waiting", which stays; leave it. Item 8 is the last item of Step 5's
  list, so nothing renumbers.
- `end_of_line/hooks/clu_session_start.py` — comment at `:90-91`: rewrite in
  place to name the new home (`/clu-monitor` SKILL.md, "Reacting to task-list
  protocol notifications"). No code change.
- `README.md` — line 75: describe the bundled `/plan` as it is — one file for
  single-phase work, a master plus one shard per phase for multi-phase;
  sections led by Scope contract, Work, and Done criteria (Phase map in the
  master); still does not produce the Sessions-index format clu needs, so
  clu-dispatched plans use `/clu-plan`. One line, same bullet shape as `:76`,
  without the words "single file" or "Files-to-touch".
- `docs/architecture.md` — `:688`: the direct-ship bullet's "push origin main
  + branch" corrected the same way as operations.md `:1224` *(added during
  the phase — planning miss surfaced by review)*.
- `end_of_line/skills_manifest.json` — regenerate last with
  `python3 scripts/gen_skill_manifest.py`; expect one added digest each under
  `clu-plan` and `clu-monitor`.

## Decisions & findings
### Decision: protocol reactions live in clu-monitor, not operations.md  *(status: active)*
- **Rationale:** the reactions are instructions to a Claude session consuming
  the stream; clu-monitor is the skill that arms that stream
  (`clu-monitor/SKILL.md:213-239`) and already carries the arming block and the
  tool-availability fallback. operations.md is the operator-facing reference
  and already documents the wire protocol itself at `:1934-2051`.
- **Alternatives considered:** operations.md only, with clu-monitor pointing at
  it — rejected: a skill instructing a session should not route the session
  into a 2,700-line ops doc for its reaction rules.
- **Evidence:** `clu-monitor/SKILL.md:213-239`; `docs/operations.md:1934-2051`.

### Findings from the phase *(2026-09-03, Opus worker + review)*
- `clu integrate` was already stated twice in operations.md (`:1196-1199`
  blockquote, `:2700` verb table); the runbook's deprecation sentence was not
  re-added. The master's grep criterion is satisfied by the pre-existing sites.
- clu-plan's old 1381–1391 was two halves: the merge-tree mechanism (already at
  operations.md "Configuring `test_command`") and the "not a real merge in a
  throwaway worktree" diagnostic, which existed nowhere else and now lives
  under the mode table with a pointer to the plumbing.
- The `as_pr` when-to-use guidance ("CI is not the local suite, or async
  approval") had no surviving home after the move; one sentence added under
  the mode table. The shard's drop list missed it.
- The locked edit `--only clu-plan` → `--only clu-monitor` was WRONG: the
  text-mode auto-arm comes from a stale clu-plan step 7, so the fallback keeps
  `--only clu-plan` and names clu-plan's auto-arm explicitly.
- The prescribed lead-in duplicated the moved paragraph's own opener; dropped.
- Planning miss: `docs/architecture.md:688` carried the same "push origin main
  + branch" claim as operations.md `:1224`; corrected in the same shape
  (unlisted file, required by the described correction).
- Shard line citations are ±1 at range tails (1141 and 1414 are blank lines).
- `tests/test_skill_wire.py` has three tests, not two; the class in
  `test_task_list_skill_wire.py` was renamed `TestTaskListSkillWire`.
- The `### Post-worker integration: \`clu ship\`` heading was kept in
  clu-plan so the pointer has a section of its own; nothing cross-references
  the heading.

## Failure modes to anticipate
- A pinned token gets reflowed during paste and a substring pin fails on a
  wrapped line; keep each pinned literal on one line.
- `clu integrate` lands inside a fenced block in operations.md — outside the
  linter's scope today (`tests/test_skill_lint.py` walks `end_of_line/skills/`
  only), but a later skill copy would trip the deprecated-verb check. Keep it
  prose.
- The clu-plan pointer reproduces the moved heading verbatim and the master's
  grep for `Reacting to task-list` fails; the pointer text above avoids it.
- The moved stale-skill fallback keeps saying `--only clu-plan` and tells a
  reader to reinstall the wrong skill; the shard names the edit.

## Done criteria
- `python3 -m unittest tests.test_task_list_skill_wire tests.test_skill_wire -v`:
  4 + 2 tests, all green, with the three renamed `test_clu_monitor_skill_*`
  names visible in the output.
- `rg -n "Reacting to task-list|TaskStop|clu integrate|textual_conflict" end_of_line/skills/clu-plan/SKILL.md` returns no hits;
  `for t in TASK_CREATE TaskCreate TASK_UPDATE TaskUpdate; do rg -c "$t" end_of_line/skills/clu-monitor/SKILL.md; done` prints four counts, each at least 1.
- `rg -n "clu-monitor" end_of_line/skills/clu-plan/SKILL.md` and
  `rg -n "operations.md" end_of_line/skills/clu-plan/SKILL.md` each hit at
  least once (the pointers exist).
- `rg -n "main \+ branch|SKILL.md instructs the agent" docs/operations.md` returns no hits;
  `rg -n "textual_conflict|clu integrate" docs/operations.md` hits at least once each, neither inside a fence.
- `sed -n 90,91p end_of_line/hooks/clu_session_start.py` names `/clu-monitor`.
- `sed -n 75p README.md` no longer contains "single file" or "Files-to-touch".
- `python3 scripts/gen_skill_manifest.py --check` exits 0;
  `python3 -m unittest discover -s tests` green.
- `wc -l end_of_line/skills/clu-plan/SKILL.md` is at most 1,380.
