# Targeted history investigation

Use only for a named question about a changed guard, reversed design, or recurring
regression. Read the affected Work and binding constraints first. Stay within
scope; history is evidence to verify against current code, not standing authority.

Inspect the relevant path/symbol with `git log --follow -- <path>`, focused
`git log -S '<symbol or condition>' -- <path>`, and `git show <sha> -- <path>`.
Read the reason and diff of relevant introductions, corrections, and reversions.
Follow renames when necessary. Check whether a shallow clone limits the evidence;
report unavailable history without interpreting absence as proof.

Return only findings that could change this plan: a still-valid rationale it
breaks, a failed approach it reintroduces, or a demonstrated recurring failure.
Cite the relevant SHA(s), current source, and affected Work item. Distinguish
facts from hypotheses; a terse commit message is not evidence of an unstated
reason. Preserve all consequential findings in a scratch report if the summary
would be long. No fixed word cap and no commit-count scoring.

Read-only investigation; do not edit the plan, invoke /plan recursively, or treat
a historical preference as permission to override the operator's current scope.
