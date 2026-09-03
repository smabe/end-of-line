# Refresh the bundled public `/plan` skill

## Status
**Approval: APPROVED 2026-08-30**
**Authored at: 24047a53b2f25009926152b428e243720d08eb4f**

Verification pass 2026-08-30 — 30 claims and 3 non-suite harnesses checked:
28 resolve, 1 partial corrected (`user_invocable` retained as this bundle's
established convention rather than treated as obsolete), 1 uncheckable parking-lot mechanism narrowed to an
evidence-backed investigation, and source tags added to the plan's bare line
anchors · 7/7 done criteria covered, 2/2 Work bullets justified, 2 edge lines
fixed with current reader counts, 1/1 scope trace admitted, no unsettled forks ·
coherence clean after explicitly adding the canonical frontmatter edit to Work
(21 stated rules/outcomes, 12 characterizations, 7 repeated facts, 0 upstream
entries, 1 phase checked against the scope contract).

**Spec check** — tasks 2/2 evidenced · interfaces conform · none uncovered

Final validation 2026-08-30 — targeted suite 117/117; full suite 2511/2511 in
104.090s; manifest current; upstream dispatch gate 62/62; fresh install is
byte-identical and contains one file; `git diff --check` clean.

Independent review — thread `51bd9a22-ce01-4610-93ff-898eb6f8d74b` approved
round 2 with no open P0-P2 findings and a receipt-backed stamp over the complete
working-tree diff.

Research complete. Source baseline is Abe skills `0710fd6`; target is `c53da05`.
The operator approved continuing the sync in chat on 2026-08-30. Implementation,
review, and final validation are complete; no commit was requested or created.

## Goal
Refresh clu's bundled, public-safe `/plan` skill so a new `clu install-skill`
install carries Abe skills' current planning semantics through `c53da05` without
depending on files or private machinery that clu does not ship.

## Scope contract
- **Requested outcome:** clu installs a current public-safe `/plan` skill matching Abe skills through `c53da05`.
- **Named semantic boundary:** the single-file adaptation at `end_of_line/skills/plan/SKILL.md` and its shipped fingerprint.
- **Explicit inclusions:** the upstream SKILL spine; five operational references inlined into the one shipped file; public sanitization; the bundle's established frontmatter convention; `skills_manifest.json`; install and test verification.
- **Explicit exclusions:** `/clu-plan` parity; directory-capable installer/package/sync architecture; private hooks, checkers, fixtures, and `RATIONALE.md`; a hard graphify dependency; unrelated dirty plan files.
- **Intent class:** bounded outcome.

## Non-goals
- Do not redesign `clu install-skill` to install a skill directory; the existing package and sync contract remains one `SKILL.md`.
- Do not update `/clu-plan`; its parity with the generic skill is a separate decision and audit surface.
- Do not ship Abe's private dispatch hook, `plan-check.sh`, fixture harness, or incident-history `RATIONALE.md`.
- Do not touch `plans/honest-dry-merge.md` or `plans/honest-dry-merge-p3.md`; those pre-existing edits belong to another plan.

## Work
- Scope trace: DIRECT — the requested outcome is the current public-safe bundled `/plan` skill and its installable bytes.
- `end_of_line/skills/plan/SKILL.md` — rebase the existing sanitized, one-file fork from upstream `0710fd6` to `c53da05`. Preserve the bundle's established `user_invocable: true` frontmatter. Port the scope contract and DIRECT/PREREQUISITE/SAFETY/ADJACENT admission model; scope traces and mutation revalidation; the six standalone-watch rules (edges, verified non-suite harnesses, transcription versus proposal, option-list ban, six-item rename carve-out, worker read order); and the corresponding changes from TEAM_BRIEFS, AUDIT_BRIEFS, APPROVAL_SUMMARY, PLAN_TEMPLATES, and EXECUTION_BRIEF. Preserve the adaptation header and exact load-bearing brief markers/fragments. Inline the five operational references, express graph lookup generically with grep fallback, generalize private/app examples, and remove every required sibling/private/RATIONALE pointer. Evidence: upstream `skills/plan/SKILL.md:4`, `:22-31`, and `:121-139` at `c53da05`; bundled adaptation contract `end_of_line/skills/plan/SKILL.md:7-33` at `24047a53`.
  Edges: 2 direct production read paths consume the modified bytes: `cli.cmd_install_skill` copies them, and `skill_sync.bundled_bytes` supplies `scan` and `repair` through its 2 production call sites (`end_of_line/cli.py:2655`, `end_of_line/skill_sync.py:273`, `:376` at `24047a53`). Package data and 4 generic test modules (`test_install_skill`, `test_skill_sync`, `test_skill_lint`, `test_skill_fences`) also inspect the file. No Python signature changes; the installed instruction behavior changes.
- `end_of_line/skills_manifest.json` — regenerate after the skill bytes are final so the new digest is recognized while all historical `/plan` digests remain present.
  Edges: 2 production reader paths consume the modified manifest: `skill_sync.load_manifest` is read directly by doctor and indirectly by `shipped_fingerprints` during scan provenance; 1 generator writes it (`end_of_line/skill_sync.py:132-173`, `:296`, `end_of_line/cli.py:3195`, `scripts/gen_skill_manifest.py:42-103` at `24047a53`). The currency test fails when the new digest is absent; replacing history would classify old installs as foreign through `skill_sync._provenance` (`tests/test_skill_sync.py:433-446`, `end_of_line/skill_sync.py:235-252` at `24047a53`).
- Consumes: none
- Produces: none

## Decisions & findings

1. **Decision:** keep the public bundle as one self-contained `SKILL.md`.
   **Rationale:** package data, installation, drift detection, repair, and tests all use one file; the operator asked to continue the sync after that boundary was explained.
   **Alternatives considered:** expand clu to copy complete skill directories; rejected as adjacent architecture work.
   **Evidence:** `pyproject.toml:20-26`, `end_of_line/skill_sync.py:32-33`, `tests/test_skill_sync.py:218-232` at `24047a53`.

2. **Decision:** target upstream commit `c53da05`, starting from the bundle's recorded `0710fd6` baseline.
   **Rationale:** the bundle's last sync commit names `0710fd6`; three later upstream commits affect `/plan`, with `c53da05` the current tip inspected this session.
   **Alternatives considered:** blind-copy current upstream; rejected because it would break the public single-file and sanitization contracts.
   **Evidence:** end-of-line commit `db298c2`; abe-skills commits `2578593`, `1ad09c0`, `c53da05`.

3. **Decision:** express graph lookup only as a generic optional acceleration.
   **Rationale:** public installs cannot assume or advertise the operator's private graph tooling, while repositories that expose an equivalent query can benefit without losing the grep path.
   **Alternatives considered:** omit the new graph guidance entirely; name or require Abe's graph tool.
   **Evidence:** upstream `skills/plan/references/TEAM_BRIEFS.md:50-59` at `c53da05`; bundled sanitization contract at `end_of_line/skills/plan/SKILL.md:13-17` at `24047a53`.

4. **Finding:** the existing adaptation promises to drop `RATIONALE.md` pointers but still contains three.
   **Rationale:** leaving them would keep the one-file skill observably non-self-contained.
   **Evidence:** `end_of_line/skills/plan/SKILL.md:24-28`, `:730`, `:1149`, `:1155` at `24047a53`.

5. **Finding:** upstream's new harness guidance carried one app-specific paired-watch illustration through the first rebase pass.
   **Rationale:** the public fork's standing contract generalizes app-specific examples, so host inspection changed it to a paired device and generic item list before review.
   **Evidence:** final adapted Plan templates section in `end_of_line/skills/plan/SKILL.md`.

6. **Finding:** the first independent review found nine actionable public-fork and self-consistency corrections; all were applied, while its request to restore the deleted pre-scope-contract structural-talk-down rules was refuted against upstream `c53da05`.
   **Rationale:** `c53da05` deliberately replaced structural recommendations as automatic scope with the Work admission test, while still requiring every admitted structural finding to bake in. Restoring the deleted blocker/binary machinery would reverse the upstream change this sync exists to carry.
   **Evidence:** abe-skills commit `c53da05` message and `skills/plan/SKILL.md:121-129`; review thread `51bd9a22-ce01-4610-93ff-898eb6f8d74b` round 1.

## Failure modes to anticipate
- A mixed-version monolith can contain the new spine but stale inline briefs, producing internally contradictory planning behavior while all packaging tests pass.
- A relative `references/`, `scripts/`, hook, fixture, or `RATIONALE.md` pointer can survive sanitization and fail only after a public install.
- Rewording `Plan slug:`, `Plan audit:`, `Plan work:`, or the verbatim boilerplate can make an operator's optional dispatch gate fail open or fail closed.
- Treating a code-graph query as required can block planning in a public checkout that exposes no such tool.
- Regenerating the manifest incorrectly can recognize the new bytes while losing prior shipped digests, causing safe automatic repair to classify old installs as foreign.
- Copying upstream `user-invocable` would silently reverse this bundle's established underscore convention without a fleet-wide migration or repo evidence that the old field stopped working.

## Done criteria
- `end_of_line/skills/plan/SKILL.md` contains the scope-contract/admission model and all six 2026-08-24 operational rules in the spine and every affected inline brief/template.
- The file retains `user_invocable: true`, its public-adaptation note, and no required sibling/private/RATIONALE dependency; optional graph lookup is tool-agnostic and retains a grep fallback.
- The five operational references are present inline in their established order, and every link or instruction that previously targeted them resolves to an in-file section.
- `python3 scripts/gen_skill_manifest.py --check` passes, the new `/plan` digest is present, and every pre-sync `/plan` digest remains in `skills_manifest.json`.
- `python3 -m unittest tests.test_install_skill tests.test_skill_sync tests.test_skill_lint tests.test_skill_fences` passes.
- `python3 -m unittest discover -s tests` passes.
- The install harness `tmp=$(mktemp -d); HOME="$tmp" XDG_CONFIG_HOME="$tmp/xdg" python3 -m end_of_line.cli install-skill --only plan --no-claude-md-note; cmp end_of_line/skills/plan/SKILL.md "$tmp/.claude/skills/plan/SKILL.md"` exits zero and the installed skill directory contains only `SKILL.md`.

## Parking lot
- **Directory-capable skill packaging/install/sync:** official Claude Code guidance at `https://code.claude.com/docs/en/slash-commands#add-supporting-files` favors supporting files and a shorter SKILL spine; useful for context efficiency, but the operator explicitly kept the current install boundary. Follow-up issue only if that tradeoff is revisited.
- **Investigate deterministic upstream-to-bundle adaptation and source-revision provenance:** the current process is manual and generic tests do not compare semantic sections, so a mixed-version rebase is not mechanically rejected (`tests/test_skill_sync.py:218-232`, `tests/test_skill_lint.py:94-125` at `24047a53`). No mechanism is designed in this plan; investigate before deciding whether a follow-up is worthwhile.
- **`/clu-plan` parity audit:** the specialized skill still carries the older structural bake-in and reuse/exclusion model (`end_of_line/skills/clu-plan/SKILL.md:450-468`, `:926-936` at `24047a53`); related in vocabulary, but changing it is not required for the requested generic `/plan` bundle. Candidate follow-up issue.
- **Plan-specific semantic/reference-closure regression tests:** could make the sanitization contract mechanical; useful, but the current change can be verified directly and generic package/sync tests own only the shipped-file contract (`tests/test_skill_sync.py:218-232`, `tests/test_skill_lint.py:94-125` at `24047a53`). Candidate follow-up issue.
