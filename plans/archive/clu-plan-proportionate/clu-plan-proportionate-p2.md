# clu-plan-proportionate-p2 — Port the proportionate research and audit model into Step 2 / Step 3b

You are phase `p2` of the `clu-plan-proportionate` plan. This phase replaces
clu-plan's fixed research fleet and three fixed auditors with the model the
bundled `/plan` uses — scope contract frozen first, one investigator plus
specialists by present risk, findings classified before they become rows, one
auditor split only on named risk — while keeping every clu-specific rule the
master's Non-goals list. One commit.

## Locked decisions
See the master `plans/clu-plan-proportionate.md`. The decisions binding this phase:
- The model is transcribed from the bundled copy in this repo,
  `end_of_line/skills/plan/SKILL.md` — Create steps 1–4 (`:82-192`), step 6
  (`:224-246`), and the brief contract under "Research briefs" / "Plan audit"
  / "Exits" (`:753-870`) — adapted to clu-plan's vocabulary (Sessions-index
  rows, sub-plans, `## Verification record`). Where the two state the same
  rule, clu-plan's wording wins in exactly these collisions: verify-or-block
  (Critical rules "No research deferrals"), stage-zero fork routing, the
  "everything is pasted" audit mechanics, and the `## Verification record`
  write-up.
- clu-plan's briefs stay MARKER-FREE: no `Plan agent:` line. The dispatch hook
  is `/plan`'s; clu-plan is invisible to it by design
  (`plans/archive/clu-plan-skill-parity/clu-plan-skill-parity-p2.md:9,42`).
- Line anchors below were measured at `74d0383`, BEFORE p1. p1 deletes
  1052–1141 and 1350–1414, so every anchor at or after 1052 — the Critical
  rules and the Worked example — shifts; anchors before 1052 (Step 2, Step 3,
  the templates, Step 3b, Step 4, Step 5) do not. Re-measure every anchor
  with `rg -n` at p1's commit before editing. Measured after p1: Critical
  rules start at `:1069`, "New file mirrors" at `:1124`, "Sequential queue
  execution" at `:1222`, `## Worked example` at `:1270`; the file is 1,379
  lines.
- **Audit split trigger for clu-plan: named risk dimensions only.** One
  auditor by default; split into three when the plan changes persistence or
  wire under a compatibility contract, a migration, a security boundary, or
  cross-module ownership. Row count is NOT a trigger, unlike `/plan`'s rule,
  because every clu plan has one or more Sessions-index rows and most have
  several, so a row-count trigger would make the single auditor unreachable.
  This departs from `/plan` and is surfaced at approval as the operator's
  call; if they choose the faithful rule instead, replace this bullet and the
  Step 3b bullet's trigger with `/plan`'s wording (bundled fork `:229-233`).
- The single auditor's prompt is the three axis briefs (clu-plan 747–864 at
  `74d0383`) concatenated in order — grounding, executability, coherence —
  with their three "End with counts" instructions merged into one closing
  line, dispatched at medium effort. When the split fires, each axis gets its
  own brief at the effort clu-plan already assigns (coherence low, the other
  two medium).
- Size budgets: the rewritten Step 2 is at most 150 lines, Step 3b at most
  110, so the file lands under 1,100 after p1's ≤1,380.

## Work
- Scope trace: DIRECT — the operator asked for the clu version "synced up" with
  the rewritten `/plan` and agreed the port is the follow-on; every site below
  either is Step 2 / Step 3b or names a construct they delete.
- `end_of_line/skills/clu-plan/SKILL.md` — Step 2 (`### Step 2: Pre-author
  research (mandatory)`, 96–466 at `74d0383`) becomes, in order:
  1. **Freeze the scope contract** — the five fields (requested outcome, named
     semantic boundary, explicit inclusions, explicit exclusions, intent class)
     written before any research and carried verbatim into every brief. New
     for clu-plan. The `/diagnose` hand-off paragraph (109–114) stays ahead of it.
  2. **Stage zero — settle design forks** (116–168) — kept, still keyed on
     "would the Sessions-index row set change", with its three references to
     the teams (118 "any team below", 122 "before Team A or B is briefed", 123
     "The teams are briefed") reworded to "the investigator".
  3. **Research — one investigator, specialists by named risk** — replaces the
     three teams (169–299), the boilerplate (300–346), the three framing
     questions, the 4/7-agent count table and single-phase floor (366–383),
     the role-split list, and the three conditional specialists (405–441). One
     primary investigator briefed on the scope contract, the goal in the
     operator's words, and the files in play — never the approach — answering
     what exists, what breaks (callers, ordering, side effects, incidental
     behavior), and the canonical local pattern. Plus exactly one specialist
     per dimension present, from the six-row table (bundled fork `:136-142`:
     external API/SDK contract; persistence or wire under a compatibility
     contract; concurrency or ordering; UI; algorithm from a paper or
     third-party primitive; security boundary), with the anti-inflation rule
     (`:145-152`: no specialist for file count, plan size, category, or a
     resembling shape; a marginal agent re-covering another's ground is not a
     dimension; effort, not headcount, is the cost dial). Keep clu-plan's
     `general-purpose`-never-`Explore` rule and the neutral-brief rule. Keep the
     evidence rules (file:line, unverified-not-finding, a comment is a claim).
     The inner-loop specialist's four questions (1285–1307) become the
     algorithm row's brief content, not a mandatory agent.
  4. **Classify every finding before it becomes a row** — DIRECT / PREREQUISITE
     / SAFETY enter the Sessions index and sub-plans, each with a one-line scope
     trace in the sub-plan's `## Produce`; ADJACENT goes to a new master
     `## Parking lot` section and never becomes a row without explicit operator
     expansion. The "new file mirrors an existing file" rule (1210–1222) and the
     "justify Non-goal exclusions across peer sets" rule (1223–1232) are
     restated as classification outcomes — duplication inside approved scope is
     a PREREQUISITE refactor row; a peer-set exclusion is justified in
     Non-goals or folded in as SAFETY — instead of as specialist triggers.
  5. **Consolidate as ground truth** (450–466) — kept, minus its references to
     Team A/B and the two specialists.
- `end_of_line/skills/clu-plan/SKILL.md` — Step 3's "three drafting rules"
  (480–495): the third rule (489–495, "bake forced binary decisions in") now
  reads against the classification — a PREREQUISITE refactor row or a SAFETY
  fold-in is drafted in and surfaced at approval.
- `end_of_line/skills/clu-plan/SKILL.md` — master template (fence 498–598,
  commentary to 635): add `## Scope contract` (five fields) immediately after
  the `## Diagnosis` block and BEFORE `## Locked design decisions` (whose
  `### Phase N` subsections must stay contiguous under it), and `## Parking
  lot` after `## Findings log`; both inert to `parse_sessions_index`
  (`end_of_line/plan_parser.py:48-61` reads only the `## Sessions index`
  table) — say so in the template's commentary the way the `## Verification
  record` commentary at 625 does.
- `end_of_line/skills/clu-plan/SKILL.md` — Step 3b (699–909): one combined
  read-only auditor by default covering grounding, executability, coherence
  over the pasted drafts, with the prompt and effort the locked decision
  fixes; split into three only on the locked trigger. Keep the three axis
  briefs (747–864) as the content, "everything is pasted", marker-free,
  `general-purpose`, verify-by-execution, counts-or-it-did-not-run, the
  one-pass rule and its two carve-outs (866–884), the new-mechanism rule, the
  `## Verification record` write, and the legacy-drafts rule. Drop the
  per-agent effort table's premise at 736 ("dropping an agent deletes an
  axis") and restate effort as the cost dial. At 873, "(same bake-in rule as
  the reuse and exclusion specialists)" becomes "(same bake-in rule as a
  classified PREREQUISITE or SAFETY row)".
- `end_of_line/skills/clu-plan/SKILL.md` — Step 4 (910–959): the presentation
  block's "Reuse decision baked in" (925) and "Exclusion decision baked in"
  (931) stanzas become one "Scope decision baked in" stanza naming the
  PREREQUISITE or SAFETY row the classification added and the ADJACENT items
  parked; "Verified pre-ship" line unchanged. Step 5's ship-guard (967–969)
  says "the affected axis" instead of "the affected auditor", and its "Step
  3b's third carve-out" becomes "second carve-out" (Step 3b lists exactly two).
- `end_of_line/skills/clu-plan/SKILL.md` — Critical rules: in "New file
  mirrors an existing file? Refactor first by default" (1210–1222) and
  "Justify Non-goal exclusions across peer sets" (1223–1232), delete the
  sentences that name a specialist and keep each rule's policy statement;
  delete the "For ALGORITHMIC plans … inner-loop specialist is mandatory"
  bullet (1285–1307; its four questions moved into the Step 2 table row). Keep
  "No research deferrals — verify or block" and "Sub-plan failure modes are not
  a sink" untouched.
- `end_of_line/skills/clu-plan/SKILL.md` — Worked example (1415–1510): add a
  `## Scope contract` and `## Parking lot` to the example master; its
  `## Verification record` line reads as one auditor's counts.
- `end_of_line/skills_manifest.json` — regenerate last.

## Decisions & findings
### Decision: scope contract and admission classes come with the router  *(status: active)*
- **Rationale:** in `/plan`, the proportionate router is bounded by the scope
  contract the briefs carry and the classification that keeps research from
  becoming scope. clu-plan has neither (zero hits for "scope contract",
  "PREREQUISITE", "ADJACENT" at `74d0383`); its scope control was the two
  specialists' bake-in mechanism, which this phase deletes. Porting the router
  alone would leave one investigator free to widen the row set.
- **Alternatives considered:** router only, keep the reuse/exclusion
  specialists as the scope mechanism — rejected: it keeps two mandatory agents
  the target model removed and leaves two scope vocabularies in one skill.
- **Evidence:** `end_of_line/skills/plan/SKILL.md:82-98,169-192`;
  clu-plan `:489-495,1210-1232`.

### Decision: row count does not trigger the audit split  *(status: active — operator approved 2026-09-03)*
- **Rationale:** `/plan`'s trigger includes "multi-phase". Every clu plan is a
  Sessions index of rows and most have several, so under that trigger the
  single auditor never fires and the requested outcome ("split only on named
  risk") is unobservable. Row count is a plan shape, not a risk.
- **Alternatives considered:** the faithful trigger — rejected as the default
  for the reason above, kept as the alternative the operator may choose.
- **Evidence:** bundled fork `:229-233`; clu-plan `:575-580` (Sessions index).

### Findings from the phase *(2026-09-03, Opus worker + review)*
- **The size budgets were unreachable with the mandated content.** Worker
  landed Step 2 at 197 / Step 3b at 168 / file 1,165; review de-duplication
  (Consolidate collapsed to an exit test, marker-free and Explore rules stated
  once, scope fields named not defined in Step 2, three axis fences merged into
  one) brought it to 193 / 153 / 1,149. The residue is the clu-specific rule
  set the master's Non-goals protect (stage zero, stricter verify-or-block,
  executability (c)–(h), Verification record, two carve-outs, legacy drafts)
  plus the pasted-brief design. Budgets revised to the measured values;
  planning miss — the projections assumed `/plan`'s 111-line equivalent with
  no clu additions. The remaining lever, dropping the pasted axis briefs for a
  prose checklist, is a design change the operator can authorize at ship.
- Review caught and fixed: the worked example contradicted the split trigger
  (an auth plan is a security boundary — it now splits); the reuse rule
  labelled every mirrored file PREREQUISITE by name alone — it now briefs the
  investigator for `file:line` duplication and keeps the "contracts differ"
  exit; the fourth exit (uncheckable) had not survived the port; "algorithmic
  load-test" dangled; the shared wrapper told the coherence auditor to cite
  sources; three investigator/auditor questions from the source model had
  been dropped; Step 4's stanza no longer asked for the exclusion invariant.
- The sub-plan template needed a `Scope trace:` line under `## Produce`
  (unnamed by Work; required by the classification rule and the
  executability axis). Same file.
- Three cross-references outside the named sites named deleted constructs
  (Step 4's copy-and-defer tail, the template's "one line per auditor", and
  Consolidate's specialist mention); all rewritten.
- p1's anchor re-measure held exactly; only the ALGORITHMIC bullet's anchor
  (old 1285–1307 → 1199–1221) needed translation.

## Failure modes to anticipate
- A cross-reference to a deleted construct survives in prose the greps do not
  name (e.g. "the teams", "conditional specialist", "agent-count table"); the
  Done-criteria grep lists the known names, and a final read of Stage zero,
  Step 3b, Critical rules, and Step 4 is the catch for the rest.
- The `## Scope contract` heading is inserted inside `## Locked design
  decisions` and splits its `### Phase N` subsections from their parent; the
  Work bullet fixes the insert point before that section.
- Step 3b's split trigger is written as a floor ("three auditors for any
  multi-row plan") to simplify; the trigger is the rule, not a floor.
- The single auditor's brief is a paraphrase ("review this plan") rather than
  the three axis briefs concatenated; the locked decision fixes the prompt.

## Done criteria
- `rg -n "Team A|Team B|Team C|A1 —|B1 —|C1 —|C2 —|reuse specialist|exclusion-safety specialist|exclusion specialists|inner-loop specialist|4 agents|7 agents|agent-count table|conditional specialist|the teams|affected auditor|third carve-out" end_of_line/skills/clu-plan/SKILL.md` returns no hits.
- `rg -n "Scope contract|PREREQUISITE|ADJACENT|Parking lot" end_of_line/skills/clu-plan/SKILL.md` hits in Step 2, the master template, Step 4, and the Worked example.
- Reading Step 2 as written for a one-row plan modifying existing code with no
  table dimension named, the text prescribes exactly one research agent; for a
  plan touching a schema with a migration, exactly two.
- Reading Step 3b for a three-row plan touching only local code, the text
  prescribes one auditor; for a plan with a migration, three.
- `awk '/^### Step 2/,/^### Step 3:/' end_of_line/skills/clu-plan/SKILL.md | wc -l`
  is at most 195; `awk '/^### Step 3b/,/^### Step 4/' … | wc -l` is at most 155
  *(revised from 150 / 110 after implementation — see Findings)*.
- `python3 scripts/gen_skill_manifest.py --check` exits 0;
  `python3 -m unittest discover -s tests` green.
- `wc -l end_of_line/skills/clu-plan/SKILL.md` is under 1,150 *(revised from
  1,100 — see Findings; operator confirms or authorizes the checklist cut at
  ship)*.
