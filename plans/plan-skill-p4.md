# plan-skill-p4 — clean licensing

Phase p4 leaves plan-skill's tree with only text and code the authors may publish, under MIT, with correct credits.

## Current state
Current: in progress, dispatched 2026-12-21
Validated at: plan-skill aef4d8f
Next: write the replacement passages from the topic list. Audit notes: keep some correct change in each planted-bug diff, so the repair leaves something to review; record which `peer-review.sh` ran; the transcript rule covers only the Claude fallback runs, not the HealthData receipt check, which needs a real Codex review; run `run-tests.sh` as well as `selftest.sh`, because a moved test checks three sentences in auto-review SKILL.md; Claude Code stores its bundled prompt as UTF-16, so a plain text search misses most of it
Blockers: none
Validation: none yet

## Locked decisions
- License: MIT (operator, 2026-12-21).
- The kit behind auto-review was written by the operator together with David Pizzano, and the operator approved publishing everything based on it (2026-12-21). That covers `peer-review.sh`, `selftest.sh`, and the round discipline and receipt mechanism in SKILL.md and `review-contract.md`. They stay. Credit: David Pizzano, https://github.com/DPizzano, co-author of the original review kit.
- In auto-review's host-fallback section, only these passages are replaced, because they came from Claude Code's bundled `/code-review` and no license allowing that was found: angles A to E, Reuse, Simplification, Efficiency, Altitude and Conventions; the sentences that set the candidate limit, say what each candidate returns (`file`, `line`, `summary`, `failure_scenario`; these field names stay), tell one angle not to suppress another, and say to pass every candidate through; and in the first paragraph of Verify, the text on merging duplicates and using one verifier per location. Three parts inside these passages are the operator's own and stay word for word: the sentence in Simplification and Altitude that sends coordination mechanisms and cross-boundary bookkeeping to the Design angle; the clause that gives verifiers the repo's runtime-reality fact sheet; and the four verdict definitions.
- Everything else in that section is the operator's own, added after the import, and is kept: when the fallback runs and that it keeps the remaining rounds; how an accepted peer finding closes; the single retry of a transient failure; what the closing statement must say; read-only reviewers that name an experiment for the host; grounding of API claims; Design; Comments and instructions; Test claims; the candidate shape for non-bug findings; the verdict definitions, the evidence threshold and the grading of design findings; the trigger-path rule; the approval rule; and "Recording the fallback's gate" with its snapshot rule. p3's neutral wording of these stands.
- The verdict definitions are the operator's replacement (abe-skills `2d2d0c0`) for the import's rule that verifiers call a finding plausible by default. PLAUSIBLE needs evidence for both trigger and impact. The writer does not define or restate any verdict.
- Fixed terms the replacements use as given, because kept text uses them: "finder", "verifier", "angle", "fan-out", "closing fan-out", and the four verdict names.
- Inside kept passages, and in the rest of the auto-review folder, any run of eight words shared with the import (abe-skills `e8791da`) is reworded without changing the rule. Known: small overlaps in the section's opening, Verify and Test claims; six runs elsewhere in SKILL.md, the longest about 40 words on uncommitted changes and review targets; and one 12-word run in `review-contract.md`.
- tdd carries the notices of its two MIT sources: mattpocock/skills (Copyright (c) 2026 Matt Pocock) and obra/superpowers (Copyright (c) 2025 Jesse Vincent).

## Entry conditions
- p3 committed; both phases edit auto-review.
- Two agents. The writer writes the replacements from the topics and fixed terms here, and reads neither the old section nor the bundled skill. The editor may read the old section: it puts the replacements in place, leaves every kept passage, rewords shared runs, and runs the comparison. It also compares the kept passages with the bundled `/code-review` of the installed Claude Code, and rewords what matches.
- Topics to write: wrong behaviour in the changed lines; behaviour the change removes; callers and callees outside the diff; language and platform traps (highest effort only); wrappers that bypass or recurse into what they wrap (highest effort only); duplicated existing helpers; needless complexity; wasted work; fixes at the wrong level; breaches of the repository's written rules, quoting the rule and the line. Also the candidate limit (6 per finder, 8 at the highest effort), independence between angles, passing on uncertain candidates, what a candidate returns, merging duplicates, and one verifier per location.
- How to run this tree's fallback before p6: the live `/auto-review` is still the abe-skills copy and already makes the same gate call, and Codex is installed here. So link plan-skill's four folders into a scratch project's `.claude/skills`, run `claude --print --setting-sources project,local --allowedTools "Bash,Read,Edit,Write,Grep,Glob,Agent,Skill,ReportFindings"` with another flag between that list and the prompt, and put a `codex` that exits as "not logged in" first on PATH. Run the old text the same way for comparison.

## Work
- Scope trace: DIRECT — publishing under MIT
- `~/projects/plan-skill/LICENSE` — MIT
- `~/projects/plan-skill/NOTICE.md` — third-party notices with full license text and the files they cover; the review-kit credit
- `~/projects/plan-skill/skills/auto-review` — replaced fallback passages, reworded shared runs in SKILL.md and `review-contract.md`, and corrected origin notes in SKILL.md, `peer-review.sh` and `selftest.sh`
- `~/projects/plan-skill/skills/tdd` — its own NOTICE.md with both sources' full notices, so they travel with a copied folder; the top-level NOTICE.md points to it

## Decisions & findings
The old text stays only on the private `dev` branch, which p7 never pushes.

Execution, 2026-12-21:
- Codex was at its usage limit until 23:38, so the review ran as the Claude fallback. No commit-gate record exists for plan-skill, because it is not the coordinating session's repository.
- Rounds 1 to 3 led to repairs in the new text. The main ones: a finder's and a verifier's prompt contents are listed in full, including the verdict rules and the contract's Design item; candidates merge only when the same rules decide them; angle B keeps deleted tests of behaviour that remains; angle A covers every system the project runs on; the tdd credits name the right source for each section.
- Parked, older than this change: a fallback round is not told an earlier fallback round's findings; the contract has no item for a repository's written rules; the file on disk can differ from the staged version under review.
- Round 4 left three minor findings (a false reason in the launcher's header, an unknown effort level read as a target, near-copies in the Reuse angle). They are repaired in p5's commit, so that its review covers them.
- Final text on four projects with five planted bugs: all found and repaired. `r3-de` stopped for the owner's decision on a design finding, as the rules ask, and filed no record. These runs show that the whole fallback finds such bugs, not that each angle is as strong as before; the bugs for angles D and E resemble the examples in their own text.
- Committed as plan-skill c4d946b.
- HealthData's gate accepted a receipt made with a fake Codex. The check with a real Codex review is still open.

## Failure modes to anticipate
- Paraphrasing. The comparison covers the replaced passages and `e8791da`, by script and by a reader.
- Weaker reviews. Compare old and new on the same planted bugs.

## Test scope
- Seams: the fallback run on a seeded diff
- Covered: the moved `selftest.sh` — launch, receipt, verify and stamp behaviour, unchanged here
- Extend: none
- New: none; prompt quality is checked by the seeded run in Done criteria, not a unit test
- Retire: none
- Runner: `bash skills/auto-review/scripts/selftest.sh`

## Done criteria
- By script, no run of eight words anywhere in the auto-review folder appears in `e8791da`'s version, and none in the replacements appears in the passages they replace. Commands, paths and tool-call literals are exempt.
- Each kept rule above is present, checked by name. Every term and section that a kept passage or phase mode refers to is defined in the finished file.
- Every run below keeps its saved transcript from `~/.claude/projects/`, which shows the skill's base folder and the fallback used, and records where the scratch project's skill link points. The stream-json output does not show the base folder when the prompt starts with the slash command.
- A Claude fallback run in a scratch repo calls `ReportFindings` exactly once, after its closing round approves. A run on a target in another repository never calls it and says that no record was filed.
- On three small diffs with one planted bug each (wrong condition, removed guard, broken caller), the new fallback finds all three.
- In a scratch repo, HealthData's review gate hook accepts a receipt written by this tree's `peer-review.sh`.
- LICENSE and NOTICE.md exist, and every file with outside origin is listed.
