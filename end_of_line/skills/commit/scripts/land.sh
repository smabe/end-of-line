#!/bin/bash
# land.sh [--repo <dir>] — land a session branch from a linked worktree onto
# the repository's landing branch in its main checkout.
#
# Run from (or --repo pointing at) the session's linked worktree. One run does
# exactly one thing and says which as the first word of its first stdout line,
# with a distinct exit status:
#   landed   0  main contains the branch tip (judge by merge-base --is-ancestor,
#               not equality: a post-merge capture commit may follow the tip)
#   rebased  10 main had moved; the rebase onto it was clean; main untouched.
#               Rerun validation, then run land.sh again.
#   conflict 11 the rebase stopped on conflicts and is left open; resolve, stage
#               and run land.sh again.
#   resolved 14 an open rebase finished after conflicts; review <main>...HEAD
#               again, rerun validation, then run land.sh again.
#   blocked  12 the fast-forward would change or lose something in the main
#               checkout, or a lock is held; nothing changed.
#   refused  13 nothing safe to do here; nothing changed.
#   failed   1  any other error, with Git's message.
# Later lines name the files, paths or locks concerned, indented two spaces.
#
# The main checkout is changed only by `git merge --ff-only --no-autostash
# --no-overwrite-ignore`
# (and whatever its post-merge hook commits). This script never stashes,
# resets, checks out, cleans or edits files there, and never deletes the
# session branch or worktree.

set -u
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE
# capture_only relies on pathspec magic. With literal pathspecs exported, its
# pathspecs would match nothing and every move of main would look like one that
# needs no validation.
unset GIT_LITERAL_PATHSPECS GIT_GLOB_PATHSPECS GIT_NOGLOB_PATHSPECS GIT_ICASE_PATHSPECS

say() { printf '%s\n' "$@"; }
# Every deliberate exit goes through finish, which records that it did. Any
# other exit (an unbound variable under set -u, a killed command) is turned
# into "failed" by on_exit, so a caller never reads a silent or zero exit as
# an outcome. Expansions are still guarded with ${var:-}: inside $(...) an
# unbound variable only ends the subshell, and the outer script carries on
# with an empty string (probed on macOS bash 3.2).
FINISHED=no
finish() {
    # finish <status> <line> [detail lines...]
    local st=$1
    shift
    say "$@"
    FINISHED=yes
    exit "$st"
}
LOCK=
OWN_LOCK=no
TMPD=
on_exit() {
    local rc=$?
    if [ "${OWN_LOCK:-no}" = yes ] && [ "$(cat "$LOCK/pid" 2>/dev/null)" = "$$" ]; then
        rm -rf "$LOCK"
    fi
    [ -n "${TMPD:-}" ] && rm -rf "$TMPD"
    if [ "${FINISHED:-no}" != yes ]; then
        say "failed: land.sh stopped unexpectedly (exit $rc); see the error above"
        exit 1
    fi
    exit "$rc"
}
trap on_exit EXIT

REPO=.
while [ $# -gt 0 ]; do
    case "$1" in
        # A missing value must not reach `shift 2`, which then shifts
        # nothing and this loop never ends.
        --repo)
            [ $# -ge 2 ] || finish 1 "failed: --repo needs a directory"
            REPO=$2
            shift 2
            ;;
        *) finish 1 "failed: unknown argument $1" ;;
    esac
done
cd "$REPO" 2>/dev/null || finish 13 "refused: cannot enter $REPO"

# The absolute forms: the relative ones differ in a subdirectory of the main
# checkout even though both name the same directory.
GITDIR=$(git rev-parse --path-format=absolute --git-dir 2>/dev/null)
COMMON=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
if [ -z "${GITDIR:-}" ] || [ -z "${COMMON:-}" ]; then
    finish 13 "refused: not inside a Git repository: $(pwd -P)"
fi
if [ "$GITDIR" = "$COMMON" ]; then
    finish 13 "refused: this is the main worktree; landing runs from a session's linked worktree"
fi

# Opt-in: only the repository's own config counts. A key in global config
# would opt every repository on the machine in, including ones whose hooks do
# nothing in a worktree, and subagent worktrees would then land too.
BRANCH=$(git config --local --get landing.branch 2>/dev/null)
if [ -z "${BRANCH:-}" ]; then
    finish 13 "refused: this repository has not opted in to landing (git config --local landing.branch <branch>)"
fi
MAIN=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
MAIN=$(cd "$MAIN" 2>/dev/null && pwd -P)
[ -n "${MAIN:-}" ] || finish 1 "failed: cannot find the main checkout of $COMMON"
TOP=$(cd "$(git rev-parse --show-toplevel)" && pwd -P)
# Claude Code puts subagent isolation worktrees here; a subagent's work is
# merged by its coordinator, never landed by the subagent.
case "${TOP:-}" in
    "$MAIN/.claude/worktrees/agent-"*)
        finish 13 "refused: $TOP is a subagent isolation worktree; its coordinator merges its work" ;;
esac
# in_the_way needs Python. Checked here, because a landing that found out later
# would already have rebased the session branch. Running it, not only looking it
# up, also catches the stand-in macOS has before its developer tools exist.
python3 -I -c 'import sys' >/dev/null 2>&1 ||
    finish 1 "failed: python3 is not on PATH or does not run; nothing was changed"
# About a minute in production; the test suite shortens it.
WAIT=${LAND_WAIT_SECONDS:-60}
case "$WAIT" in '' | *[!0-9]*) WAIT=60 ;; esac

# One landing at a time per repository, from these checks through the
# fast-forward (and the capture its post-merge hook commits): two unlocked
# landings can leave the second one's files staged in the main checkout.
# macOS has no flock(1), so this is a mkdir lock holding the owner's PID.
LOCK="$COMMON/land.lock"
# break_stale_lock: remove the lock only when its recorded owner no longer
# exists, and succeed only when it did. The lock is renamed aside first and
# its PID re-read there, so a fresh lock another landing took in the meantime
# is put back rather than deleted. A lock with no PID yet is being created
# and is left alone. `ps -p`, not `kill -0`: kill -0 also fails for a live
# process owned by another user.
break_stale_lock() {
    local owner aside
    owner=$(cat "$LOCK/pid" 2>/dev/null)
    [ -n "${owner:-}" ] || return 1
    ps -p "$owner" >/dev/null 2>&1 && return 1
    aside="$LOCK.stale.$$"
    mv "$LOCK" "$aside" 2>/dev/null || return 1
    if [ "$(cat "$aside/pid" 2>/dev/null)" = "$owner" ]; then
        rm -rf "$aside"
        return 0
    fi
    # Not stale after all. Put it back unless yet another landing has taken
    # the name since (mv would then nest it inside); that three-way race is
    # left as is, and the aside copy stays for the operator to see.
    [ -e "$LOCK" ] || mv "$aside" "$LOCK" 2>/dev/null
    return 1
}
take_lock() {
    local n=0
    while :; do
        if mkdir "$LOCK" 2>/dev/null; then
            printf '%s\n' "$$" >"$LOCK/pid"
            OWN_LOCK=yes
            return 0
        fi
        break_stale_lock && continue
        [ "$n" -ge "$WAIT" ] && return 1
        sleep 1
        n=$((n + 1))
    done
}
if ! take_lock; then
    finish 12 "blocked: another landing has held the landing lock for ${WAIT}s; nothing was changed" \
        "  $LOCK (pid $(cat "$LOCK/pid" 2>/dev/null))"
fi

MAIN_GITDIR=$(git -C "$MAIN" rev-parse --path-format=absolute --git-dir 2>/dev/null)
if [ -d "$MAIN_GITDIR/rebase-merge" ] || [ -d "$MAIN_GITDIR/rebase-apply" ]; then
    finish 13 "refused: a rebase in progress in the main checkout $MAIN; the operator finishes or aborts it first"
fi
if [ -f "$MAIN_GITDIR/MERGE_HEAD" ]; then
    finish 13 "refused: a merge in progress in the main checkout $MAIN; the operator finishes or aborts it first"
fi
MAIN_HEAD=$(git -C "$MAIN" symbolic-ref -q HEAD 2>/dev/null)
if [ "${MAIN_HEAD:-}" != "refs/heads/$BRANCH" ]; then
    finish 13 "refused: the main checkout $MAIN is not on $BRANCH (HEAD is ${MAIN_HEAD:-detached})"
fi
rebase_dir() {
    local d
    for d in rebase-merge rebase-apply; do
        d=$(git rev-parse --path-format=absolute --git-path "$d")
        [ -d "$d" ] && { say "$d"; return 0; }
    done
    return 1
}
rebase_open() { rebase_dir >/dev/null; }

# rebase_stopped <git output>: a rebase command returned non-zero. Stopped on
# conflicts (still open with unmerged files) is "conflict", left open for the
# session to resolve; anything else is "failed" with Git's message.
rebase_stopped() {
    local unmerged
    unmerged=$(git diff --name-only --diff-filter=U 2>/dev/null)
    if rebase_open && [ -n "${unmerged:-}" ]; then
        finish 11 "conflict: rebasing $SESSION onto $BRANCH stopped on conflicts; resolve and stage these, then run land.sh again" \
            "$(printf '%s\n' "$unmerged" | sed 's/^/  /')"
    fi
    finish 1 "failed: git rebase onto $BRANCH failed" "$1"
}

# An open rebase in the session worktree is the one an earlier run left on
# conflicts. It is checked before the HEAD and uncommitted-change checks,
# which it would otherwise trip: HEAD is detached mid-rebase and staged
# resolutions read as uncommitted changes.
if RDIR=$(rebase_dir); then
    SESSION=$(sed 's|^refs/heads/||' "$RDIR/head-name" 2>/dev/null)
    SESSION=${SESSION:-HEAD}
    if [ -n "$(git diff --name-only --diff-filter=U 2>/dev/null)" ]; then
        rebase_stopped "a rebase is open in $TOP"
    fi
    # All resolved and staged: continue without an editor. A later commit of
    # the branch may stop on new conflicts.
    if ! out=$(GIT_EDITOR=true git rebase --continue 2>&1); then
        rebase_stopped "$out"
    fi
    finish 14 "resolved: the rebase of $SESSION onto $BRANCH finished after conflicts; review $BRANCH...HEAD again, rerun validation, then run land.sh again"
fi

SESSION=$(git symbolic-ref -q --short HEAD 2>/dev/null)
[ -n "${SESSION:-}" ] || finish 13 "refused: detached HEAD in $TOP; land from the session branch"
# Only committed work lands. --no-optional-locks keeps this read from
# refreshing (rewriting) the worktree's index.
DIRTY=$(git --no-optional-locks status --porcelain --untracked-files=no 2>&1)
if [ -n "${DIRTY:-}" ]; then
    finish 13 "refused: uncommitted changes in $TOP; commit them first" "$(printf '%s\n' "$DIRTY" | sed 's/^/  /')"
fi
TIP=$(git rev-parse HEAD)
if git merge-base --is-ancestor "$TIP" "refs/heads/$BRANCH"; then
    finish 13 "refused: nothing to land; $BRANCH already contains $SESSION at $TIP"
fi

# capture_only <base> <main-tip>: true when every commit main gained since
# <base> touches only paths the repository names in landing.captureOnly (one
# glob pattern per value, from the top of the repository, `**` crossing
# folders), such as files a hook commits after each landing. Nothing is named
# by default: skipping validation is safe only for paths the owner knows no
# check depends on. Only the repository's own config counts, because a value in
# global config would skip validation in every repository. A merge commit never
# counts: the listing of what it changed is empty.
capture_only() {
    local base=$1 tip=$2 c pattern parents changed
    set --
    while IFS= read -r pattern; do
        [ -z "$pattern" ] || set -- "$@" ":(top,exclude,glob)$pattern"
    done <<EOF
$(git config --local --get-all landing.captureOnly 2>/dev/null)
EOF
    [ $# -gt 0 ] || return 1
    for c in $(git rev-list "$base..$tip"); do
        parents=$(git rev-list --parents -n 1 "$c" | wc -w)
        [ "$parents" -eq 2 ] || return 1
        changed=$(git diff-tree --no-commit-id --name-only --no-renames -r "$c" -- ':(top)' "$@") || return 1
        [ -z "$changed" ] || return 1
    done
    return 0
}

# rebase_if_moved: when main is no longer an ancestor of the session tip,
# rebase onto it. Reports "conflict" or "rebased" and exits, except after a
# clean rebase over a capture-only move, which returns to continue landing.
rebase_if_moved() {
    local base capture=no
    MAIN_TIP=$(git rev-parse "refs/heads/$BRANCH")
    git merge-base --is-ancestor "$MAIN_TIP" "$TIP" && return 0
    base=$(git merge-base "$MAIN_TIP" "$TIP")
    capture_only "$base" "$MAIN_TIP" && capture=yes
    # --no-autostash: with rebase.autoStash set Git would otherwise stash and
    # report success. GIT_EDITOR=true: nothing here may wait on an editor.
    if ! out=$(GIT_EDITOR=true git rebase --no-autostash "$MAIN_TIP" 2>&1); then
        rebase_stopped "$out"
    fi
    TIP=$(git rev-parse HEAD)
    # A capture-only move changes nothing a session branch touches, so it
    # needs no revalidation: continue to the fast-forward in this run.
    [ "$capture" = yes ] && return 0
    finish 10 "rebased: $BRANCH had moved; $SESSION is rebased onto it at $TIP; $BRANCH was not touched. Rerun validation, then land again."
}

# in_the_way: print each path in the main checkout that the fast-forward
# would change or lose. Reads with --no-optional-locks so the check itself
# never rewrites the main checkout's index.
in_the_way() {
    git --no-optional-locks -C "$MAIN" status --porcelain=v1 -z --no-renames \
        --untracked-files=all --ignored=matching >"$TMPD/dirty" || return 1
    git diff --name-only --no-renames -z "$MAIN_TIP" "$TIP" >"$TMPD/incoming" || return 1
    python3 -I - "$TMPD/dirty" "$TMPD/incoming" <<'PY'
import sys
dirty = [e[3:] for e in open(sys.argv[1], "rb").read().decode("utf-8", "surrogateescape").split("\0") if e]
incoming = set(p for p in open(sys.argv[2], "rb").read().decode("utf-8", "surrogateescape").split("\0") if p)
def parents(p):
    parts = p.split("/")
    return ("/".join(parts[:i]) for i in range(1, len(parts)))
# An entry is in the way at an incoming path, at any parent directory of one
# (an ignored file a tracked directory would replace), or anywhere beneath one
# (an ignored directory a tracked file would replace). Status lists a whole
# ignored or untracked directory as "dir/".
above = set()
for p in incoming:
    above.update(parents(p))
for d in sorted(dirty):
    path = d.rstrip("/")
    if path in incoming or path in above or any(a in incoming for a in parents(path)):
        print(d)
PY
}

# held_locks: print each Git lock that would make the fast-forward fail
# part-way. Each is waited for, up to WAIT seconds in all, before reporting.
held_locks() {
    local l
    for l in "$MAIN_GITDIR/index.lock" "$MAIN_GITDIR/HEAD.lock" "$MAIN_GITDIR/ORIG_HEAD.lock" \
        "$COMMON/refs/heads/$BRANCH.lock"; do
        [ -e "$l" ] && say "$l"
    done
    return 0
}
wait_for() {
    # wait_for <function>: rerun <function> once a second until it prints
    # nothing or WAIT seconds pass; print its last output.
    local n=0 got
    while got=$("$1") && [ -n "$got" ] && [ "$n" -lt "$WAIT" ]; do
        sleep 1
        n=$((n + 1))
    done
    say "${got:-}"
}

main_state() { git --no-optional-locks -C "$MAIN" status --porcelain=v1 -z --untracked-files=all; }

TMPD=$(mktemp -d "${TMPDIR:-/tmp}/land.XXXXXX") || finish 1 "failed: cannot create a temporary directory"

# Main can still move under the landing lock (the operator commits in the
# main checkout). A fast-forward refused because it moved is handled like
# main having moved before the checks: back to the rebase. Bounded, so a
# main that keeps moving ends in "failed" rather than a loop.
attempt=0
while :; do
    attempt=$((attempt + 1))
    rebase_if_moved

    LOCKS=$(wait_for held_locks)
    if [ -n "${LOCKS:-}" ]; then
        finish 12 "blocked: Git locks in the main checkout have been held for ${WAIT}s; nothing was changed" \
            "$(printf '%s\n' "$LOCKS" | sed 's/^/  /')"
    fi

    WAY=$(in_the_way) || finish 1 "failed: cannot compare incoming paths with the main checkout $MAIN"
    if [ -n "${WAY:-}" ]; then
        finish 12 "blocked: the fast-forward would change or lose these in the main checkout $MAIN; nothing was changed" \
            "$(printf '%s\n' "$WAY" | sed 's/^/  /')"
    fi

    STATE_BEFORE=$(main_state | git hash-object --stdin)
    # --no-overwrite-ignore: an ignored file that appears at an incoming path
    # after in_the_way ran (a build, a watcher) makes Git refuse instead of
    # silently overwriting it; the recheck below then reports it as blocked.
    if out=$(git -C "$MAIN" merge --ff-only --no-autostash --no-overwrite-ignore "$SESSION" 2>&1); then
        break
    fi
    # Git prints the same "update_ref failed" whether or not it had already
    # updated the checkout, so the state is read from status, not the message.
    if [ "$(main_state | git hash-object --stdin)" != "$STATE_BEFORE" ]; then
        finish 1 "failed: the main checkout $MAIN changed without moving $BRANCH; nothing was repaired. Git said:" \
            "$out" "git -C $MAIN status --short:" "$(git --no-optional-locks -C "$MAIN" status --short)"
    fi
    if [ "$attempt" -lt 3 ] && ! git merge-base --is-ancestor "refs/heads/$BRANCH" "$TIP"; then
        continue
    fi
    WAY=$(in_the_way) || WAY=
    if [ -n "${WAY:-}" ]; then
        finish 12 "blocked: the fast-forward would change or lose these in the main checkout $MAIN; nothing was changed" \
            "$(printf '%s\n' "$WAY" | sed 's/^/  /')"
    fi
    finish 1 "failed: git merge --ff-only in $MAIN failed" "$out"
done

# Success is main containing the tip, not main equalling it: the post-merge
# hook may already have committed a capture on top.
FINAL=$(git -C "$MAIN" rev-parse "refs/heads/$BRANCH")
if ! git merge-base --is-ancestor "$TIP" "$FINAL"; then
    finish 1 "failed: git merge reported success but $BRANCH ($FINAL) does not contain $TIP" "$out"
fi
# The merge's own output carries whatever the post-merge hook reported (a
# capture it could not make is nonfatal but must reach the caller).
finish 0 "landed: $SESSION at $TIP is on $BRANCH (now $FINAL)" "  tip $TIP" "  main $FINAL" \
    "$(printf '%s\n' "$out" | sed '/^$/d; s/^/  /')"
