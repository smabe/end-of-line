#!/bin/bash
# plan-check.sh — structural linter for /plan plans.
#
#   plan-check.sh <slug|path> [--repo <dir>] [--archive-move]
#
# Exit codes are the contract:
#   0  structurally valid
#   1  plan violations (each printed to stderr, one per line)
#   2  usage or environment failure — bad flag, no such plan, not a git repo
#
# It checks SHAPE and nothing else: the retained headings and Status markers,
# an active plan's Test scope, the five scope-contract fields,
# single-versus-multi shape, phase-map-to-shard resolution, the Work bullet
# grammar, master/shard file-set agreement,
# duplicate phase ownership, the authored-at commit, and — with
# --archive-move — the ship/abandon leftovers. Whether a claim is true, whether
# scope is necessary, and whether the plan is any good are review questions.
#
# Correct malformed plans. For a parser defect, add a minimal regression
# fixture before changing this check.

set -u

PROG=plan-check

usage() {
    cat <<'EOF'
plan-check.sh <slug|path> [--repo <dir>] [--archive-move]

  <slug|path>      a plan slug (resolved under <repo>/plans/, plans/shipped/,
                   plans/archive/) or a path to a plan file.
  --repo <dir>     the repo holding plans/. Defaults to the git root of the plan
                   path, then of the working directory.
  --archive-move   also check the ship/abandon leftovers.

Exit: 0 valid, 1 plan violations, 2 usage/environment failure.
EOF
}

die2() { printf '%s: %s\n' "$PROG" "$1" >&2; exit 2; }

# ------------------------------------------------------------------ args

ARG=""; REPO=""; ARCHIVE_MOVE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --repo)
            [ $# -ge 2 ] || die2 "--repo needs a directory"
            REPO="$2"; shift 2 ;;
        --archive-move) ARCHIVE_MOVE=1; shift ;;
        -h|--help)      usage; exit 0 ;;
        -*)             die2 "unknown option \`$1\`" ;;
        *)
            [ -z "$ARG" ] || die2 "one plan at a time (got \`$ARG\` and \`$1\`)"
            ARG="$1"; shift ;;
    esac
done

[ -n "$ARG" ] || { usage >&2; die2 "no plan named"; }

# ------------------------------------------------------------ resolve repo

git_root() { git -C "$1" rev-parse --show-toplevel 2>/dev/null; }

PLAN=""
if [ -f "$ARG" ]; then
    PLAN="$(cd "$(dirname "$ARG")" && pwd)/$(basename "$ARG")"
    [ -n "$REPO" ] || REPO="$(git_root "$(dirname "$PLAN")")"
fi
[ -n "$REPO" ] || REPO="$(git_root "$PWD")"
[ -n "$REPO" ] || REPO="$PWD"
[ -d "$REPO" ] || die2 "no such repo directory: $REPO"
REPO="$(cd "$REPO" && pwd)"

git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
    || die2 "$REPO is not a git repository; the authored-at check needs one"

if [ -z "$PLAN" ]; then
    for cand in "$REPO/plans/$ARG.md" "$REPO/plans/shipped/$ARG.md" \
                "$REPO/plans/archive/$ARG.md" "$REPO/$ARG"; do
        [ -f "$cand" ] && { PLAN="$cand"; break; }
    done
fi
[ -n "$PLAN" ] || die2 "no plan file for \`$ARG\` under $REPO/plans/ (or plans/shipped/, plans/archive/)"

PLAN_REL="${PLAN#"$REPO"/}"
PLAN_DIR="$(dirname "$PLAN")"
# An archived plan sits directly in plans/shipped/ or plans/archive/. Shard
# resolution and the archive-move leftovers branch on this one flag; the Test
# scope exemption in check_test_scope also covers nested archive folders.
IS_ARCHIVED=0
case "$PLAN_DIR" in */plans/shipped|*/plans/archive) IS_ARCHIVED=1 ;; esac
SLUG="$(basename "$PLAN" .md)"

# clu-plan's master is a different, machine-parsed format that /plan bans from
# its own plans. Refusing is a usage answer, not a verdict on the file.
grep -q '^## Sessions index' "$PLAN" \
    && die2 "$PLAN_REL carries a line-start '## Sessions index' — that is clu's format, not /plan's"

# --------------------------------------------------------------- violations

# Violations accumulate in a FILE, not a variable: path extraction runs inside a
# command substitution, and a counter incremented in that subshell is lost on
# the way out — which would print findings and still exit 0.
VIOL="$(mktemp)" || die2 "cannot create a temporary file"
trap 'rm -f "$VIOL"' EXIT

say() { # $1 = check name, $2 = file (rel or ""), $3 = message
    if [ -n "$2" ]; then printf '  %-16s %s — %s\n' "$1" "$2" "$3" >>"$VIOL"
    else printf '  %-16s %s\n' "$1" "$3" >>"$VIOL"; fi
}

rel() { printf '%s' "${1#"$REPO"/}"; }

# Fenced code blocks are quoted sample text, never plan claims.
defence() { awk '/^[[:space:]]*```/ { f = !f; next } !f' "$1"; }

# Body of the '## ' section whose heading line matches $2 exactly.
section() { defence "$1" | awk -v re="$2" '
    /^## / { inside = ($0 ~ re) ? 1 : 0; next }
    inside { print }'; }

has_heading() { defence "$1" | grep -qE "$2"; }

H_STATUS='^## Status[[:space:]]*$'
H_STATUS_CS='^## Status & cold-start[[:space:]]*$'
H_GOAL='^## Goal[[:space:]]*$'
H_SCOPE='^## Scope contract[[:space:]]*$'
H_NONGOALS='^## Non-goals[[:space:]]*$'
H_WORK='^## Work[[:space:]]*$'
H_DECISIONS='^## Decisions & findings[[:space:]]*$'
H_FAILURE='^## Failure modes to anticipate[[:space:]]*$'
H_DONE='^## Done criteria[[:space:]]*$'
H_TESTSCOPE='^## Test scope[[:space:]]*$'
H_PARKING='^## Parking lot[[:space:]]*$'
H_PHASEMAP='^## Phase map[[:space:]]*$'
H_FILES='^## Files touched[[:space:]]*$'
H_BACKGROUND='^## Background findings[[:space:]]*$'
H_LOCKED='^## Locked decisions[[:space:]]*$'

require_headings() { # $1 = file, rest = "regex|human name" pairs
    local f="$1" r name; shift
    for spec in "$@"; do
        r="${spec%%|*}"; name="${spec##*|}"
        has_heading "$f" "$r" || say heading "$(rel "$f")" "no \`## $name\` section"
    done
}

# A shard is identified by a local master's Phase map, never its filename suffix.
# Archived masters resolve only beside themselves, so active leftovers cannot
# stand in for missing archived shards.
resolve_shard() {
    if [ "$IS_ARCHIVED" = 1 ]; then
        [ -f "$PLAN_DIR/$(basename "$1")" ] && printf '%s\n' "$PLAN_DIR/$(basename "$1")"
    elif [ -f "$PLAN_DIR/$(basename "$1")" ]; then
        printf '%s\n' "$PLAN_DIR/$(basename "$1")"
    elif [ -f "$REPO/$1" ]; then
        printf '%s\n' "$REPO/$1"
    fi
}
if ! defence "$PLAN" | grep -q '^\*\*Approval:'; then
    for candidate in "$PLAN_DIR"/*.md; do
        [ "$candidate" != "$PLAN" ] || continue
        defence "$candidate" | grep -q '^\*\*Approval:' || continue
        while IFS= read -r member; do
            [ -n "$member" ] || continue
            if [ "$(resolve_shard "$member")" = "$PLAN" ]; then
                die2 "$PLAN_REL is a shard of \`$(basename "$candidate" .md)\`; check the master: $PROG $candidate"
            fi
        done < <(section "$candidate" "$H_PHASEMAP" | grep -E '^-[[:space:]]+Shard:' | grep -oE 'plans/[A-Za-z0-9._-]+\.md')
    done
fi

# ------------------------------------------------------------------- shape

IS_MULTI=0
has_heading "$PLAN" "$H_PHASEMAP" && IS_MULTI=1

# ---------------------------------------------------------- status markers

APPROVAL_RE='^\*\*Approval:[[:space:]]*(DRAFT|APPROVED[[:space:]]+[0-9]{4}-[0-9]{2}-[0-9]{2})\*\*[[:space:]]*$'
AUTHORED_RE='^\*\*Authored at:[[:space:]]*[0-9a-f]{7,40}\*\*[[:space:]]*$'

for marker in Approval 'Authored at'; do
    count=$(defence "$PLAN" | grep -c "^\*\*$marker:" || true)
    [ "$count" = 1 ] || say status "$PLAN_REL" "expected exactly one $marker marker; found $count"
done

defence "$PLAN" | grep -qE "$APPROVAL_RE" \
    || say status "$PLAN_REL" "no \`**Approval: DRAFT**\` / \`**Approval: APPROVED <yyyy-mm-dd>**\` marker"

AUTH_SHA="$(defence "$PLAN" | grep -E "$AUTHORED_RE" | head -1 | grep -oE '[0-9a-f]{7,40}')"
if [ -z "$AUTH_SHA" ]; then
    say status "$PLAN_REL" "no \`**Authored at: <sha>**\` marker; the resume staleness diff runs from it"
elif ! git -C "$REPO" rev-parse --verify --quiet "${AUTH_SHA}^{commit}" >/dev/null 2>&1; then
    say authored-at "$PLAN_REL" "\`$AUTH_SHA\` does not resolve to a commit in this repo"
fi

# --------------------------------------------------------- scope contract

SCOPE_BODY="$(section "$PLAN" "$H_SCOPE")"
for field in "Requested outcome" "Named semantic boundary" "Explicit inclusions" \
             "Explicit exclusions" "Intent class"; do
    printf '%s\n' "$SCOPE_BODY" | grep -qE "^[[:space:]]*-[[:space:]]+\*\*$field:\*\*[[:space:]]*[^[:space:]]" \
        || say scope-contract "$PLAN_REL" "no \`- **$field:** <value>\` bullet in \`## Scope contract\`"
done
INTENT="$(printf '%s\n' "$SCOPE_BODY" | grep -E '^[[:space:]]*-[[:space:]]+\*\*Intent class:\*\*' \
          | head -1 | sed -E 's/.*\*\*Intent class:\*\*[[:space:]]*//; s/[[:space:].]*$//')"
if [ -n "$INTENT" ]; then
    case "$INTENT" in
        "bounded outcome"|"bounded consolidation"|"system-wide cleanup") ;;
        *) say scope-contract "$PLAN_REL" "intent class \`$INTENT\` is not one of: bounded outcome, bounded consolidation, system-wide cleanup" ;;
    esac
fi

# ------------------------------------------------------- path extraction
#
# One grammar: `- ` + backticked path + em dash + the change. Backticked
# leading names are paths, including extensionless files; flags are metadata.
# Unquoted metadata (Scope trace, Consumes, prose) is skipped whole. A bullet whose leading token LOOKS like a path but is not
# backticked is reported rather than silently dropped, because a dropped path is
# invisible to every check that reads the Work list.

PATH_EXT='(md|sh|bash|zsh|json|txt|py|js|jsx|ts|tsx|swift|yml|yaml|toml|cfg|ini|xml|html|css|scss|csv|sql|rb|go|rs|java|kt|c|h|m|mm|cpp|hpp|plist|lock|gitignore|patch|diff)'
looks_like_path() { # $1 = token
    case "$1" in */*) return 0 ;; esac
    printf '%s' "$1" | grep -qE "\.$PATH_EXT\$"
}

# Prints one path per line for a section body on stdin; reports grammar
# violations against $1 (file rel) / $2 (section name).
extract_paths() {
    local frel="$1" sect="$2" line rest tok
    while IFS= read -r line; do
        case "$line" in
            [-*+]" "*) rest="${line#? }" ;;
            *) continue ;;
        esac
        case "$rest" in
            '`'*)
                tok="${rest#\`}"; tok="${tok%%\`*}"
                case "$tok" in --*) continue ;; esac
                if printf '%s' "$rest" | grep -qE '^`[^`]+`[[:space:]]+—[[:space:]]*[^[:space:]]'; then
                    printf '%s\n' "$tok"
                else
                    say work-grammar "$frel" "\`$tok\` in \`## $sect\` does not read \`- \\\`path\\\` — what changes\`"
                fi ;;
            *)
                tok="$(printf '%s' "$rest" | awk '{print $1}' | tr -d '`' | sed -E 's/[,;:.)]+$//')"
                if [ -n "$tok" ] && looks_like_path "$tok"; then
                    say work-grammar "$frel" "\`$tok\` in \`## $sect\` leads a bullet unbackticked; the grammar is \`- \\\`path\\\` — what changes\`"
                fi ;;
        esac
    done
}

check_work_section() { # $1 = file -> prints its Work paths
    local f="$1"
    section "$f" "$H_WORK" | grep -qE '^[[:space:]]*-[[:space:]]+Scope trace:[[:space:]]*[^[:space:]]' \
        || say scope-trace "$(rel "$f")" "Work requires a nonempty Scope trace bullet"
    section "$f" "$H_WORK" | extract_paths "$(rel "$f")" "Work"
}

check_done() {
    section "$1" "$H_DONE" | grep -qE '[[:alnum:]]' \
        || say done-criteria "$(rel "$1")" "Done criteria must contain nonempty text"
}
check_done "$PLAN"

# Test scope is required of every active plan and exempt for an archived one.
# Plans written before the section existed lack it, and shipping or re-checking
# an archived one must not demand a test budget for work already done. An active
# plan that old is deliberately NOT exempt: it gains a Test scope when next
# resumed (EXECUTION.md, "Resume and recover" step 5), because the rest of its
# work would otherwise run without a test budget. Ship
# passes the archived path (EXECUTION.md "finish and archive"), so it needs no
# flag here.
check_test_scope() { # $1 = single-phase plan or shard
    # Anywhere under plans/shipped/ or plans/archive/, including a folder per
    # feature such as plans/archive/<feature-slug>/.
    case "$1" in */plans/shipped/*|*/plans/archive/*) return 0 ;; esac
    if ! has_heading "$1" "$H_TESTSCOPE"; then
        say heading "$(rel "$1")" "no \`## Test scope\` section"
    elif ! section "$1" "$H_TESTSCOPE" | grep -qE '[[:alnum:]]'; then
        say test-scope "$(rel "$1")" "Test scope must contain nonempty text (none, with its reason, counts)"
    fi
}

# ------------------------------------------------------------ single-phase

if [ "$IS_MULTI" = 0 ]; then
    require_headings "$PLAN" \
        "$H_STATUS|Status" "$H_GOAL|Goal" "$H_SCOPE|Scope contract" \
        "$H_NONGOALS|Non-goals" "$H_WORK|Work" "$H_DECISIONS|Decisions & findings" \
        "$H_FAILURE|Failure modes to anticipate" "$H_DONE|Done criteria" \
        "$H_PARKING|Parking lot"
    check_test_scope "$PLAN"
    WORK_PATHS="$(check_work_section "$PLAN")"
    [ -n "$(printf '%s' "$WORK_PATHS" | tr -d '[:space:]')" ] \
        || say work-grammar "$PLAN_REL" "\`## Work\` names no file bullet"
else

# ------------------------------------------------------------- multi-phase

    require_headings "$PLAN" \
        "$H_PHASEMAP|Phase map" "$H_STATUS_CS|Status & cold-start" "$H_GOAL|Goal" \
        "$H_SCOPE|Scope contract" "$H_NONGOALS|Non-goals" "$H_FILES|Files touched" \
        "$H_BACKGROUND|Background findings" "$H_DONE|Done criteria" \
        "$H_PARKING|Parking lot"

    # Phase blocks: one TSV line each — id, enters, done, branch, shard path.
    BLOCKS="$(defence "$PLAN" | awk '
        function flush() {
            if (id != "") printf "%s\t%d\t%d\t%d\t%s\n", id, e, d, b, shard
            id = ""
        }
        /^## Phase map[[:space:]]*$/ { inmap = 1; next }
        /^## / { if (inmap) { flush(); inmap = 0 } ; next }
        !inmap { next }
        /^\*\*Phase[[:space:]]/ {
            flush()
            line = $0
            sub(/^\*\*Phase[[:space:]]+/, "", line)
            match(line, /^[A-Za-z0-9][A-Za-z0-9._-]*/)
            id = substr(line, 1, RLENGTH)
            e = 0; d = 0; b = 0; shard = "-"
            next
        }
        id != "" {
            if ($0 ~ /^-[[:space:]]+Enters when:/)  e = 1
            if ($0 ~ /^-[[:space:]]+Done signal:/)  d = 1
            if ($0 ~ /^-[[:space:]]+If it fails:/)  b = 1
            if ($0 ~ /^-[[:space:]]+Shard:/) {
                s = $0
                if (match(s, /plans\/[A-Za-z0-9._-]+\.md/)) shard = substr(s, RSTART, RLENGTH)
                else shard = "?"
            }
        }
        END { if (inmap) flush() }')"

    N_BLOCKS=0
    [ -n "$BLOCKS" ] && N_BLOCKS=$(printf '%s\n' "$BLOCKS" | grep -c .)
    if [ "$N_BLOCKS" -lt 2 ]; then
        say phase-map "$PLAN_REL" "\`## Phase map\` yields $N_BLOCKS phase block(s); a multi-phase plan has two or more, and a one-phase plan is the single-file shape"
    fi

    SEEN_IDS=""; SEEN_SHARDS=""; SHARD_FILES=""
    while IFS=$'\t' read -r id e d b shard; do
        [ -n "$id" ] || continue
        miss=""
        [ "$e" = 1 ] || miss="${miss}Enters when, "
        [ "$d" = 1 ] || miss="${miss}Done signal, "
        [ "$b" = 1 ] || miss="${miss}If it fails, "
        [ "$shard" = "-" ] && miss="${miss}Shard, "
        [ -n "$miss" ] && say phase-map "$PLAN_REL" "block \`$id\` carries no ${miss%, }"

        printf '%s\n' "$SEEN_IDS" | grep -qxF "$id" \
            && say duplicate-phase "$PLAN_REL" "phase id \`$id\` opens more than one block"
        SEEN_IDS="$SEEN_IDS
$id"

        case "$shard" in
            -|'?') [ "$shard" = '?' ] && say phase-map "$PLAN_REL" "block \`$id\`'s Shard bullet names no \`plans/<file>.md\` path" ;;
            *)
                printf '%s\n' "$SEEN_SHARDS" | grep -qxF "$shard" \
                    && say duplicate-phase "$PLAN_REL" "\`$shard\` is named by more than one phase block"
                SEEN_SHARDS="$SEEN_SHARDS
$shard"
                r="$(resolve_shard "$shard")"
                if [ -z "$r" ]; then
                    say shard-set "$PLAN_REL" "block \`$id\` names \`$shard\`, which is not on disk"
                else
                    SHARD_FILES="$SHARD_FILES
$r"
                fi ;;
        esac
    done <<EOF
$BLOCKS
EOF

    SHARD_FILES="$(printf '%s\n' "$SHARD_FILES" | grep . || true)"

    MASTER_PATHS="$(section "$PLAN" "$H_FILES" | extract_paths "$PLAN_REL" "Files touched" | sort -u)"
    [ -n "$MASTER_PATHS" ] || say work-grammar "$PLAN_REL" "\`## Files touched\` names no file bullet"

    SHARD_PATHS=""
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        require_headings "$f" \
            "$H_LOCKED|Locked decisions" "$H_WORK|Work" "$H_DECISIONS|Decisions & findings" \
            "$H_FAILURE|Failure modes to anticipate" "$H_DONE|Done criteria"
        # Preamble: at least one non-blank line between the `# ` title and the
        # first `## ` section. It is what tells a cold worker which phase it
        # holds and what the phase delivers.
        defence "$f" | awk '
            /^# /  { seen = 1; next }
            /^## / { exit }
            seen && NF { found = 1; exit }
            END { exit(found ? 0 : 1) }' \
            || say shard "$(rel "$f")" "no phase outcome preamble between the title and the first section"
        check_done "$f"
        check_test_scope "$f"
        got="$(check_work_section "$f")"
        [ -n "$(printf '%s' "$got" | tr -d '[:space:]')" ] \
            || say work-grammar "$(rel "$f")" "\`## Work\` names no file bullet"
        SHARD_PATHS="$SHARD_PATHS
$got"
    done <<EOF
$SHARD_FILES
EOF
    SHARD_PATHS="$(printf '%s\n' "$SHARD_PATHS" | grep . | sort -u || true)"

    # Master/shard file-set agreement, both directions.
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        printf '%s\n' "$MASTER_PATHS" | grep -qxF "$p" \
            || say file-set "$PLAN_REL" "\`$p\` is worked by a shard but absent from \`## Files touched\`"
    done <<EOF
$SHARD_PATHS
EOF
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        printf '%s\n' "$SHARD_PATHS" | grep -qxF "$p" \
            || say file-set "$PLAN_REL" "\`$p\` is listed in \`## Files touched\` but no shard's \`## Work\` names it"
    done <<EOF
$MASTER_PATHS
EOF
fi

# ------------------------------------------------------------ archive-move

if [ "$ARCHIVE_MOVE" = 1 ]; then
    ACTIVE_PLAN_DIR="$PLAN_DIR"
    [ "$IS_ARCHIVED" = 1 ] && ACTIVE_PLAN_DIR="$(dirname "$PLAN_DIR")"
    # Only the master and declared members belong to this plan. A similar
    # filename prefix can belong to an unrelated plan.
    LEFTOVERS="$ACTIVE_PLAN_DIR/$SLUG.md"
    if [ "$IS_MULTI" = 1 ]; then
        while IFS=$'\t' read -r id e d b shard; do
            case "$shard" in -|'?'|'') continue ;; esac
            LEFTOVERS="$LEFTOVERS
$ACTIVE_PLAN_DIR/$(basename "$shard")"
        done <<EOF
$BLOCKS
EOF
    fi
    while IFS= read -r f; do
        [ -f "$f" ] && say archive-move "$(rel "$f")" "still in plans/; the master and every declared shard move together"
    done <<EOF
$LEFTOVERS
EOF
    for f in "$ACTIVE_PLAN_DIR/handoffs/$SLUG"-*.md; do
        [ -f "$f" ] && say archive-move "$(rel "$f")" "handoff files are transient and must not outlive the plan"
    done
    [ -f "$ACTIVE_PLAN_DIR/RESUME-$SLUG.md" ] \
        && say archive-move "plans/RESUME-$SLUG.md" "a resume prompt for a finished plan is stale instructions"
    [ -f "$ACTIVE_PLAN_DIR/RESUME.md" ] && grep -qF "$SLUG" "$ACTIVE_PLAN_DIR/RESUME.md" \
        && say archive-move "plans/RESUME.md" "still carries an index line naming \`$SLUG\`"
fi

# ----------------------------------------------------------------- verdict

N=$(grep -c . "$VIOL" 2>/dev/null); [ -n "$N" ] || N=0
if [ "$N" -gt 0 ]; then
    cat "$VIOL" >&2
    printf '%s: %d violation(s) in %s\n' "$PROG" "$N" "$PLAN_REL" >&2
    exit 1
fi
if [ "$IS_MULTI" = 1 ]; then
    printf '%s: %s ok — master + %s shard(s)\n' "$PROG" "$PLAN_REL" \
        "$(printf '%s\n' "$SHARD_FILES" | grep -c . )"
else
    printf '%s: %s ok — single-phase\n' "$PROG" "$PLAN_REL"
fi
exit 0
