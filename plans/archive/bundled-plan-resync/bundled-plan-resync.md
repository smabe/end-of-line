# Resync the bundled `/plan` fork to the rewritten upstream

## Status
**Approval: APPROVED 2026-09-03**
**Shipped 2026-09-03 — commit `ce4c407`; archived here per this repo's `plans/archive/<slug>/` layout.**
**Authored at: 6026a0b64a9d4ccaf6f49f55688a94e24534e429**
Verification pass 2026-09-03 (one auditor, three axes) — grounding: 40 claims,
30 resolve, 8 partial, 2 no, 0 unchecked · executability: 7/7 Done criteria
covered, 1 unsatisfiable as written, 2 ambiguities · coherence: 2
contradictions, 2 characterization mismatches. 10 fixed: Goal's sync point
(`da642bf` touches only the linter, not the four sources); `pyproject.toml:22`
and "no other skill file"; "stale since `db298c2`" → "already stale before the
last two resyncs"; `cli.py:2696-2701` → `2702-2704`; `cli.py:2665-2666` →
`2669`; "convention across all seven skills" → "the key all seven use,
`clu-phase` sets it false"; prior-resync finding (`db298c2` changed SKILL.md
alone); Abandon's re-check cited at `:415`; Work step 5 now names all three
reference-prose path mentions (`RESEARCH_AND_AUDIT.md:15`,
`EXECUTION_BRIEF.md:8`, `PLAN_TEMPLATES.md:4`) so the Done-criteria path grep
is satisfiable; heading-collision rule made unconditional and its examples
corrected to the one real collision (`## Rules`, spine `:432` vs
`EXECUTION_BRIEF.md:40`). 1 refuted (cited): `skill_sync.py:110-120` IS
`is_writable_target` (`def` at line 110 per `grep -n "^def "`). 0 promoted,
0 uncheckable.
**Spec check** — 2/2 Work items evidenced · 1 unclaimed path claimed on
review: `plans/bundled-plan-sync.md` → `plans/archive/bundled-plan-sync/`
(SAFETY — an APPROVED, unarchived plan instructing the retired markers back in;
review finding, fixed in-phase). Worker: Opus, 1307 → 1012 lines, suite
2562/2562. `/code-review high`: 10 findings, 9 fixed, 1 skipped (upstream
text preserved by the locked rule). Implementation complete, ready to commit.

## Goal
Bring `end_of_line/skills/plan/SKILL.md` — the one-file `/plan` fork clu ships
to every install — up to the operator's personal `/plan` skill as it stands at
abe-skills HEAD `3374af5` (the skill's last change is the 2026-09-01 clean
rewrite `e39daf4`; the later `da642bf` touched only its linter and fixtures,
not the four source files), re-applying the fork's sanitization contract, and
regenerate the shipped skill fingerprints so the new version is recognized as
clu-authored.

## Scope contract
- **Requested outcome:** the bundled `/plan` fork carries the rewritten upstream
  workflow (proportionate research and audit, fixed Work grammar, conditional
  sweep, `Plan agent:` dispatch marker) as ONE sanitized SKILL.md, and clu's
  drift detection recognizes the new bytes as shipped.
- **Named semantic boundary:** the vendored `/plan` skill file, the sanitization
  contract stated in its header comment, and the shipped skill-fingerprint
  manifest.
- **Explicit inclusions:** `end_of_line/skills/plan/SKILL.md`;
  `end_of_line/skills_manifest.json`.
- **Explicit exclusions:** `end_of_line/skills/clu-plan/SKILL.md` (it is a
  separate follow-on plan to port the proportionate model into clu-plan); the
  abe-skills repository; every other bundled skill; `clu install-skill` and
  `skill_sync.py` code; README and docs prose about `/plan`; the live
  `~/.claude/skills/plan` symlink on the operator's machine.
- **Intent class:** bounded outcome

## Non-goals
- No `references/` directory under `end_of_line/skills/plan/`. Packaging ships
  `skills/*/SKILL.md` and no other skill file (`pyproject.toml:22`) and
  `tests/test_skill_sync.py:218-231` fails if a bundled skill dir holds any
  file beyond `SKILL.md`. The three upstream references are inlined.
- No change to `clu-plan/SKILL.md`, even where its Step 2 / Step 3b prose now
  contradicts the rewritten `/plan` (fixed agent fleets, three fixed auditors).
  That is the follow-on plan's job; touching it here would make this a serial
  edit of two SKILL.md files in one phase.
- No README edit. `README.md:75` describes `/plan` as dropping "a single file
  ... with Goal / Files-to-touch / Failure-modes / Done-criteria sections" —
  already stale before the last two resyncs, and more so after this change. Parked, not absorbed.
- No real `clu install-skill --only plan` on the operator's machine.
  `~/.claude/skills/plan` is a symlink into abe-skills. Without `--force` the
  pre-flight refuses (`cli.py:2675-2680` sees a regular file through the
  symlinked dir); WITH `--force`, `cli.py:2682-2687` only WARNS on the
  symlinked parent and `cli.py:2702-2704` then unlinks and writes through it,
  which would clobber the canonical upstream. Validation uses
  `--force --dry-run` (`cli.py:2690-2694`), which prints and returns before
  any write.
- No new tests. Nothing mechanically pins the fork's prose: the verb linter
  parses only `bash|sh|shell|console` fences (`tests/test_skill_lint.py:63-88`)
  and the fork has none tagged; `tests/test_skill_fences.py:83` is satisfied
  by clu-monitor alone; `tests/test_skill_wire.py` reads only clu-plan and
  clu-monitor. The single existing pin is the manifest currency guard
  (`tests/test_skill_sync.py:433-445`), and Work satisfies it.
- No change to the frontmatter key. The fork keeps `user_invocable: true` —
  the key every one of the seven bundled skills uses (`clu-plan/SKILL.md:4`;
  `clu-phase/SKILL.md:4` sets it `false`), the
  decision recorded in `plans/bundled-plan-sync.md` Status, and unenforced by
  any local test. Upstream spells it `user-invocable`.

## Work
- Scope trace: DIRECT — the operator asked for "the clu version synced up" with
  the rewritten personal `/plan`; the manifest regen is PREREQUISITE, because
  without it `test_the_current_bundled_version_of_every_skill_is_in_the_manifest`
  is red and every fresh install of the new bytes reads as a foreign edit.
- `end_of_line/skills/plan/SKILL.md` — rewrite from upstream. Sources, all in
  `/Users/smabe/projects/abe-skills` at `3374af5`:
  `skills/plan/SKILL.md` (499 lines, the spine), and the three references it
  loads — `references/PLAN_TEMPLATES.md`, `references/RESEARCH_AND_AUDIT.md`,
  `references/EXECUTION_BRIEF.md`. Produce one file in this order: frontmatter
  (`name: plan`, upstream's `description` verbatim, `user_invocable: true`) →
  rewritten header comment → the spine's body → the three references inlined
  as trailing `## ` sections: one `## ` title per reference, and every UNFENCED
  heading inside it demoted by one level, unconditionally (fenced template
  text is literal and untouched). The one real collision this resolves is
  `## Rules` — spine `SKILL.md:432` vs `EXECUTION_BRIEF.md:40`. Sanitization, applied while inlining:
  1. **Header comment** (replaces the fork's current lines 7-33): keep the
     opening statement that upstream is a directory and this fork is one file;
     name the three inlined references; state that upstream's
     `scripts/plan-check.sh`, `scripts/fixtures/run.sh`, and
     `hooks/plan-dispatch-gate.sh` are re-expressed as the session's own
     obligations plus one "Optional enforcement" note; state that the
     `Plan agent: <research|audit|work> <slug>` marker and the `Approval:` /
     `Authored at:` markers are kept byte-for-byte. Drop every mention of
     `Plan slug:` / `Plan audit:` / `Plan work:`, `RATIONALE.md`, and "five
     references". Keep the closing "do NOT re-sync by blind overwrite"
     instruction. Do not name any operator-personal skill in the header.
  2. **Reference links** — every `[references/X.md](references/X.md)` link in
     the spine (`SKILL.md:24,129,168,213,224,286,492-498` at `3374af5`)
     becomes a plain pointer to the inlined section by heading name ("see
     Plan templates below").
  3. **Checker invocations** — the spine's `bash <this skill>/scripts/plan-check.sh`
     lines at Create step 5, Resume step 3, Ship, and Abandon
     (`SKILL.md:189-196,256-258,409,415`) become the session's own obligation
     to run the same structural checks by hand: headings, markers, the five
     scope-contract fields, the Work bullet grammar, phase-map-to-shard
     resolution, master/shard file-set agreement, the authored-at commit,
     archive leftovers. The rule "a finding about a real plan's formatting is
     a bug in the linter" is dropped with the linter. Replace the spine's
     `## What is enforced mechanically` section (`SKILL.md:475-488`) and its
     `## Files` section (`SKILL.md:490-499`) with one `## Optional enforcement`
     section stating: where the operator's full `/plan` skill is installed, its
     structural linter and its dispatch-type hook pick up these checks; this
     file keeps the markers they key on; a checkout without them enforces
     nothing and says nothing.
  4. **Dispatch marker** — keep `Plan agent: research <slug>`,
     `Plan agent: audit <slug>`, and the brief's opening
     `Plan agent: work {slug}.` line exactly as upstream writes them
     (`RESEARCH_AND_AUDIT.md:11-12`, `EXECUTION_BRIEF.md:22`), including the
     "unindented, at the start of the first line" instruction.
  5. **Optional sibling skills** — `/diagnose` and `/brainstorm` mentions in
     Create step 3 survive only as clearly optional ("if your setup has one").
     `/brainstorm` is itself vendored by clu (`cli.py:2523`), so it may stay
     named. Three reference-prose mentions of upstream files are rewritten
     without a path: `hooks/plan-dispatch-gate.sh` at `RESEARCH_AND_AUDIT.md:15`
     and `EXECUTION_BRIEF.md:8` become "an optional dispatch-type hook";
     `scripts/plan-check.sh` at `PLAN_TEMPLATES.md:4` becomes "the session's
     structural self-check".
  6. **Project-agnostic** — keep upstream's "This skill is global" rule; strip
     nothing else, since the rewrite carries no app-specific type names.
  Content preserved verbatim otherwise: the trivial-work bypass, the two
  shapes, the scope contract, design-fork routing, the research router table,
  DIRECT/PREREQUISITE/SAFETY/ADJACENT, the three drafting rules, the audit
  split rule and four exits, the approval summary, Resume and its re-plan
  triggers, the eight-step phase cycle with the conditional sweep, scope check,
  mutation routing, ship/handoff/abandon, Rules, and both templates with the
  Work bullet grammar.
- `end_of_line/skills_manifest.json` — regenerate with
  `python3 scripts/gen_skill_manifest.py` after the SKILL.md edit is final.
  The generator appends the new content digest at the head of the `plan` list
  from `git log --follow` plus the working tree; historical digests are kept
  by construction (`scripts/gen_skill_manifest.py:1-13`; `829b28f` added
  exactly one line). Expected diff: one added line under `"plan"`.

## Decisions & findings
### Decision: adopt the `Plan agent:` marker, retire the old trio  *(status: active)*
- **Rationale:** the fork's stated purpose for keeping markers is "recognized
  wherever the hooks exist". The live hook now keys on
  `^Plan agent: (research|audit|work) \S` and nothing else
  (`abe-skills/hooks/plan-dispatch-gate.sh:50,72`, byte-identical to
  `~/.claude/hooks/plan-dispatch-gate.sh` this session). The fork's twelve
  `Plan slug:` / `Plan audit:` / `Plan work:` occurrences match no gate
  anywhere; carrying them forward would keep a promise the header makes that
  is already false.
- **Alternatives considered:** keep both marker families — rejected, doubles
  the brief openers for a hook that ignores half of them. Go marker-free like
  clu-plan — rejected, the fork sits on the marked side of the gate by design
  (`plans/archive/` clu-plan-skill-parity record, p4).
- **Evidence:** `abe-skills/hooks/plan-dispatch-gate.sh:6,50,72`.

### Decision: one file, references inlined, checker as prose  *(status: active)*
- **Rationale:** packaging and `test_every_bundled_skill_ships_exactly_one_skill_md`
  allow exactly one file per skill. Upstream's linter cannot ship, so its
  checks become the session's obligations, as the last two resyncs did.
- **Alternatives considered:** teach `install-skill` to ship a directory —
  rejected, out of scope and changes the install contract for all seven skills.
- **Evidence:** `pyproject.toml:22`; `tests/test_skill_sync.py:218-231`;
  `cli.py:2669` reads `skills/{name}/SKILL.md` only.

### Findings from the phase *(2026-09-03)*
- Execution-brief payload is FENCED as a markdown block, not demoted: the
  demotion rule would have shipped a rendered prompt with `###` headings
  nesting under the shard's `##` ones. Fencing keeps the payload byte-identical
  to upstream's text below its separator (verified by diff) and lets a future
  resync apply "demote every unfenced heading" without special-casing it.
- Without `--force`, `install-skill --only plan` REFUSES on this machine
  (pre-flight sees a regular file through the symlinked dir). The write-through
  hazard the Non-goal describes is the `--force` path; validation uses
  `--force --dry-run`.
- Upstream at `3374af5` already contained none of the old-fork vocabulary the
  first Done criterion greps for; this was a resync, not a merge.
- The ` ```markdown ` fences around the templates and the brief are what keep
  ~40 literal `##` headings undemoted. A resync that demotes by regex without
  fence tracking corrupts both.
- Review found and fixed: header misplaced the hook under `skills/plan/hooks/`
  (it is at the upstream repo root); "the linter" and "the reference's" survived
  as referents outside the header; Ship's by-hand re-check resolved shard paths
  against the pre-move location and skipped stray shards.

### Finding: prior-resync pattern
- `829b28f` changed SKILL.md + `skills_manifest.json` + its plan file, no
  tests, no docs; `db298c2` changed SKILL.md alone. `829b28f` recorded: full suite green, manifest
  current, `install-skill --dry-run` names the target. This plan follows the
  same shape.

## Failure modes to anticipate
- An inlined reference's unfenced heading collides with the spine's (`## Rules`
  is the one that does), leaving a reader or a future `audit-skill` pass unable
  to tell instruction from brief. Work's unconditional demotion rule resolves
  it; the `## Work` / `## Files` lines inside the fenced templates are literal
  text and need nothing.
- A stray upstream path (`references/…`, `scripts/…`, `hooks/…`) survives
  inlining and points a public install at a file that does not exist. The Done
  criterion greps for them.
- The manifest is regenerated before the final SKILL.md edit, so the shipped
  digest is of an intermediate version. Regenerate last; the currency test
  catches a mismatch.
- The frontmatter description drifts from upstream, changing when Claude Code
  auto-invokes the skill. Copy it verbatim.

## Done criteria
- `end_of_line/skills/plan/SKILL.md` contains the rewritten spine plus the
  three references, and nothing from the old fork survives that upstream
  deleted: `rg -n "Plan slug:|Plan audit:|Plan work:|Team A|Team B|Team C|RATIONALE|Upstream decisions \(transcribed\)|Consumes:|probe" end_of_line/skills/plan/SKILL.md`
  returns no hits, and `rg -n "references/|scripts/plan-check|scripts/fixtures|hooks/plan-dispatch" end_of_line/skills/plan/SKILL.md`
  returns hits only inside the header comment's provenance note.
- `rg -c "^Plan agent: (research|audit|work) " end_of_line/skills/plan/SKILL.md`
  reports at least 3 (research, audit, work openers all present, unindented).
- `wc -l end_of_line/skills/plan/SKILL.md` lands between 850 and 1,100 lines
  (upstream spine + references total 977 lines before header and sanitization).
- `python3 scripts/gen_skill_manifest.py --check` exits 0 and the diff to
  `skills_manifest.json` is exactly one added digest under `"plan"`.
- `python3 -m unittest discover -s tests` is green (the canonical gate),
  including `test_the_current_bundled_version_of_every_skill_is_in_the_manifest`
  and `test_every_bundled_skill_ships_exactly_one_skill_md`.
- `python3 -m end_of_line.cli install-skill --only plan --force --dry-run` prints
  `Would overwrite /Users/smabe/.claude/skills/plan/SKILL.md from bundled …`
  and writes nothing (`ls -la ~/.claude/skills/plan` still shows the abe-skills
  symlink afterwards).
- Reading the produced file top to bottom, every "see … below" pointer resolves
  to a section that exists in the same file (the observable a public install
  depends on).

## Parking lot
- `README.md:75` still says `/plan` "drops a single file at `plans/<slug>.md`
  with Goal / Files-to-touch / Failure-modes / Done-criteria sections" — false
  since the `db298c2` resync (multi-phase plans shard; sections are Goal /
  Scope contract / Work / Done criteria). One-line doc fix, ADJACENT: excluded
  by the scope contract's docs exclusion. **Ship disposition:** folded into
  the clu-plan port plan, which touches the neighbouring README line for
  `/clu-plan` anyway.
- ~~`plans/bundled-plan-sync.md` never archived~~ — promoted to SAFETY by
  review and archived in this change (see Spec check).
- `clu install-skill --only <vendored>` writes through a symlinked skill
  directory with only a warning (`cli.py:2682-2687`), while `skill_sync.repair`
  refuses the same target (`skill_sync.py:110-120`). Inconsistent, and the
  reason a real install is a Non-goal here. Code change in excluded
  `cli.py`, ADJACENT. **Ship disposition:** filed as #124.
- `clu-plan/SKILL.md` Step 2 / Step 3b still prescribe the retired fixed
  fleets (4–7 research agents, three fixed auditors). Follow-on plan, per the
  scope contract's explicit exclusion. **Ship disposition:** scoped next as
  `/plan clu-plan-proportionate` (with #101).
