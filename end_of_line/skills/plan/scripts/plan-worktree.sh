#!/bin/bash
# plan-worktree.sh — the execution-worktree lifecycle of a plan, for
# repositories opted in to worktree sessions (git config --local
# landing.branch). Run it from any worktree of the repository.
#
#   create <slug> <plan-commit>
#   find <slug>
#   status <slug>
#   resume <slug>
#   remove <worktree-path> [--delete-branch <branch>]... [--delay <seconds>]
#
# One run does one thing and says which as the first word of its first stdout
# line, with a distinct exit status:
#   launched     0  create: worktree made from local main with the plan, and a
#                   Claude session started there on `/plan <slug>`. resume: a new
#                   session started in the existing worktree. From Orca this means
#                   that the prompt was delivered; from Claude Code, that the
#                   session was seen working for 15 seconds, or waits for a person.
#   found        0  find: the slug's recorded worktree still exists.
#   running      0  status: a session there is working.
#   waiting      0  status: a session there, or the last one, needs a person.
#   idle         0  status: a session is there and does nothing. In Orca that may
#                   be a question asked in plain text.
#   restarting   0  status: the last session crashed; Claude Code restarts it
#                   within about 30 seconds.
#   stopped      0  status: no session is there. None of these words says that a
#                   plan is finished: it is when its files are archived on the
#                   landing branch.
#   scheduled    0  remove: after the delay, the session is ended, the worktree
#                   removed and, only if that succeeds, each named branch deleted
#                   and the record cleared. For Orca this runs in a terminal of
#                   the main checkout that echoes each outcome; for Claude Code,
#                   in the background, and `status` tells of a cleanup that failed.
#   failed       1  any other error, with Orca's, Claude Code's or Git's message.
#   refused     13  bad arguments or settings, a plan commit not on the landing
#                   branch, a worktree or branch remove must not touch, or a
#                   resume while the plan's session may still be there or is
#                   being started; nothing done, except when a session was opened
#                   while the setup command ran: the worktree is then kept.
#   not-opted-in 15 the repository has no landing.branch; nothing was done.
#   exists      20  create: the slug already has an execution worktree.
#   blocked     21  create: a branch shows an interrupted, abandoned or
#                   unlanded execution of the slug; nothing was done.
#   undelivered 22  create, resume: the launch ran, but no working session (or,
#                   from Orca, no delivered prompt) was confirmed. Never launch
#                   again by yourself: it could start a second agent. From Orca
#                   only the printed `retry` line, its `--retry-launch` form of
#                   the original command, may be used; from Claude Code a `next`
#                   line says how to look.
#   unknown     23  status, resume: the list of sessions could not be read, which
#                   never means that there is none; nothing was done.
#   none        24  find, status, resume: no recorded worktree for the slug exists.
#   printed     30  create, resume, remove: the equivalent commands were printed
#                   and nothing was run, for the reason in that line.
# Later lines give details, indented two spaces: "  path <path>",
# "  branch <branch>", "  session <id>", "  sessions <how many are live>",
# "  next <what the user can do>", "  delay <seconds>", "  log <file>",
# "  operation <id>", "  cleanup <what a cleanup left undone>".
#
# create records what it made in the repository's shared local config:
# plan-worktree.<slug>.launcher, .branch and .path; .setup while the setup command
# has not finished, so that whoever starts the session runs it again first; and
# .starting while a create or resume is starting the session (being_started); and
# .removing while a scheduled removal waits or runs (being_removed). A record
# without .launcher is an Orca one.
# find, status and resume read that record, and the cleanup clears it. Keep its
# keys and the status words stable: clu, a separate plan runner
# (https://github.com/smabe/end-of-line), is meant to read them too. No session id
# is recorded: it exists only after the launch, and a write that failed then would
# leave a session nobody can find. A plan's sessions are instead those `claude
# agents` lists for the recorded path or a folder below it.
#
# Nothing here keeps watching a session. The only waits are at launch, resume and
# cleanup; each is bounded and looks every 3 seconds or less often.
#
# Git config settings, read from the repository first and then from the user's
# global config:
#   plan-worktree.launcher  claude (the default) starts a background session of
#                         Claude Code, orca one in Orca, and print only prints the
#                         commands. One that cannot be used prints them too; no
#                         other is tried.
# The rest are unset by default:
#   plan-worktree.model   the model of the execution session
#   plan-worktree.effort  its reasoning effort; Orca takes one only with a model
#   plan-worktree.permission-mode  its permission mode, which Orca cannot set
#   plan-worktree.setup   a shell command to run in the new worktree before the
#                         session starts, such as one that installs dependencies
#   plan-worktree.root    the worktree goes in <root>/<repo>/<slug>, instead of
#                         <slug> in a <repo>-worktrees folder beside the main
#                         checkout. Orca puts its worktrees where Orca is set to.
# With no model, effort or permission mode set, the session starts with the
# user's own defaults.

set -u
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE

say() { printf '%s\n' "$@"; }
# Every deliberate exit goes through finish. Any other exit (an unbound
# variable under set -u, a killed command) becomes "failed", so a caller never
# reads a silent or zero exit as an outcome.
FINISHED=no
finish() {
    local st=$1
    shift
    say "$@"
    FINISHED=yes
    exit "$st"
}
on_exit() {
    local rc=$?
    [ -z "${CLAIMED:-}" ] || git -C "$MAIN" config --local --unset "plan-worktree.$CLAIMED.starting" 2>/dev/null
    [ -z "${REMOVING:-}" ] || git -C "$MAIN" config --local --unset "plan-worktree.$REMOVING.removing" 2>/dev/null
    if [ "${FINISHED:-no}" != yes ]; then
        say "failed: plan-worktree.sh stopped unexpectedly (exit $rc); see the error above"
        exit 1
    fi
    exit "$rc"
}
trap on_exit EXIT

# Opt-in: only the repository's own config counts, as for land.sh.
LANDING=$(git config --local --get landing.branch 2>/dev/null)
if [ -z "${LANDING:-}" ]; then
    finish 15 "not-opted-in: this repository has no landing.branch (git config --local landing.branch <branch>); nothing was done"
fi

# The main checkout is the first entry of `git worktree list`, as land.sh
# computes it. Every Git call that must outlive a worktree runs as
# `git -C "$MAIN"`: run from a removed worktree's directory, Git fails with
# "Unable to read current working directory".
MAIN=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
MAIN=$(cd "$MAIN" 2>/dev/null && pwd -P)
[ -n "${MAIN:-}" ] || finish 1 "failed: cannot find the main checkout"

# q <value>: <value> as one POSIX single-quoted shell word.
q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# resume_command <slug>: the command that resumes the plan, for the user to paste
# into a terminal in this repository.
resume_command() {
    printf 'bash %s resume %s' "$(q "$(cd "$(dirname "$0")" && pwd)/$(basename "$0")")" "$(q "$1")"
}

# jget <json> <dotted.path>: print that member of <json> (a string or number;
# true/false as "true"/"false"), or nothing when it is absent or the input is
# not JSON. Orca's --json output is one object.
jget() {
    python3 -I - "$1" "$2" <<'PY' 2>/dev/null
import json, sys
try:
    v = json.loads(sys.argv[1])
    for k in sys.argv[2].split("."):
        v = v[k]
except Exception:
    sys.exit(0)
if isinstance(v, bool):
    print("true" if v else "false")
elif isinstance(v, (str, int, float)):
    print(v)
PY
}

# read_launcher: set LAUNCHER to what starts a plan's session. The repository's
# value wins over the user's global one.
read_launcher() {
    LAUNCHER=$(git -C "$MAIN" config --get --default claude plan-worktree.launcher 2>/dev/null)
    case "$LAUNCHER" in
        claude | orca | print) ;;
        *) finish 13 "refused: plan-worktree.launcher must be claude, orca or print, not $LAUNCHER" ;;
    esac
}

# session_word <worktree path>: set WORD to how the plan there is doing, LIVE to
# how many live sessions it has, and SESSION to the id of the one that decided
# ("-" for an interactive one). Several live sessions are normal: a `claude
# --print` run in the worktree is listed like one. Fails when the list cannot be
# read.
session_word() {
    local rows id process status state word rank best=0
    rows=$(claude_rows "$1") || return 1
    WORD=stopped
    LIVE=0
    SESSION=-
    while read -r id process status state; do
        # A failed session can keep its process for a while and does no work.
        [ "$process" = live ] && [ "$state" != failed ] || continue
        LIVE=$((LIVE + 1))
        case "$status $state" in
            "waiting "* | *" blocked") word=waiting rank=3 ;;
            "busy "*) word=running rank=2 ;;
            *) word=idle rank=1 ;;
        esac
        # The highest rank of any live session decides, whatever its place.
        if [ "$rank" -gt "$best" ]; then
            best=$rank WORD=$word SESSION=$id
        fi
    done <<<"$rows"
    [ "$LIVE" -eq 0 ] || return 0
    # No live session: the newest one says how the plan was left.
    read -r id process status state <<<"$rows"
    case "$state" in
        blocked) WORD=waiting SESSION=$id ;;
        working) WORD=restarting ;;
    esac
}

# background_ids <rows of claude_rows>: the background sessions among them that run
# or could come back.
background_ids() {
    local id process status state
    while read -r id process status state; do
        case "$id $process $state" in
            "- "*) ;;
            *" live "* | *" working" | *" blocked" | *" failed") printf '%s\n' "$id" ;;
        esac
    done <<<"$1"
}

# end_sessions <worktree path>: stop every background session there that runs or
# could come back, and wait up to a minute for all processes there to go. Fails
# when one stays, such as a session open in a terminal, which only its user ends.
end_sessions() {
    local rows id waited=0
    rows=$(claude_rows "$1") || return 1
    for id in $(background_ids "$rows"); do
        claude stop "$id" </dev/null >/dev/null 2>&1
    done
    # A list that cannot be read does not show that a process went.
    until rows=$(claude_rows "$1") && ! grep -q '^[^ ]* live ' <<<"$rows"; do
        [ "$waited" -lt 60 ] || return 1
        sleep 3
        waited=$((waited + 3))
    done
}

# read_sessions <slug>: session_word for the located worktree of a plan. Finishes
# as "unknown" when it has no answer.
read_sessions() {
    WHY="claude is not on PATH"
    if command -v claude >/dev/null 2>&1; then
        WHY="the list of Claude Code sessions could not be read, which takes python3 too"
        session_word "$WT_PATH" && return 0
    fi
    being_started "$1" ||
        NEXT="  next look for its session in \`claude agents\` or in the terminal it was opened in; only when there is none, $(by_hand_command "$1")"
    finish 23 "unknown: $1 at $WT_PATH: $WHY; its session may be running" "  path $WT_PATH" "  branch $WT_BRANCH" "$NEXT"
}

# read_flags: set SETUP to the command that prepares a new worktree, when set, and
# FLAGS to the session's model, effort and permission mode, when
# set, as arguments, and FLAGS_TEXT to the same as shell text for a printed
# command. MODEL, EFFORT and MODE hold the values.
read_flags() {
    SETUP=$(git -C "$MAIN" config --get plan-worktree.setup 2>/dev/null)
    FLAGS=()
    FLAGS_TEXT=
    MODEL=$(git -C "$MAIN" config --get plan-worktree.model 2>/dev/null)
    EFFORT=$(git -C "$MAIN" config --get plan-worktree.effort 2>/dev/null)
    MODE=$(git -C "$MAIN" config --get plan-worktree.permission-mode 2>/dev/null)
    if [ -n "$MODEL" ]; then
        FLAGS+=(--model "$MODEL")
        FLAGS_TEXT="$FLAGS_TEXT --model $(q "$MODEL")"
    fi
    if [ -n "$EFFORT" ]; then
        FLAGS+=(--effort "$EFFORT")
        FLAGS_TEXT="$FLAGS_TEXT --effort $(q "$EFFORT")"
    fi
    if [ -n "$MODE" ]; then
        FLAGS+=(--permission-mode "$MODE")
        FLAGS_TEXT="$FLAGS_TEXT --permission-mode $(q "$MODE")"
    fi
}

# need_python <whose>: finish when Python cannot run. Without it every answer of
# Orca or Claude Code reads as empty, which would send the user looking at them.
need_python() {
    python3 -I -c 'import json' >/dev/null 2>&1 ||
        finish 1 "failed: python3 is not on PATH or does not run, and $1 answers cannot be read without it; nothing was done"
}

# claude_usable: Claude Code can start a background session here and list it.
# When it cannot, WHY says why.
claude_usable() {
    WHY="claude is not on PATH"
    command -v claude >/dev/null 2>&1 || return 1
    need_python "Claude Code's"
    WHY="claude agents --json did not give a session list that can be read"
    claude_rows "$MAIN" >/dev/null
}

# claude_rows <worktree path>: the sessions in that worktree or a folder below it,
# which a removal would take from under them, newest first, one per line: id, "live" or "gone" (whether it has a process), status, state, with
# "-" for a field the row lacks. An interactive session, which includes every
# one Orca runs, has no id and no state. Only the documented fields of `claude
# agents --json --all` are read. Fails when the list cannot be read, which never
# means that there is no session.
claude_rows() {
    local list
    list=$(claude agents --json --all </dev/null 2>/dev/null) || return 1
    printf '%s' "$list" | python3 -I -c '
import json, os, sys
want = os.path.realpath(sys.argv[1])
rows = json.load(sys.stdin)
if not isinstance(rows, list):
    sys.exit(1)
rows = [r for r in rows if (os.path.realpath(r["cwd"]) + os.sep).startswith(want + os.sep)]
rows.sort(key=lambda r: r["startedAt"], reverse=True)
for r in rows:
    print(r.get("id", "-"), "live" if r.get("pid") else "gone", r.get("status", "-"), r.get("state", "-"))
' "$1" 2>/dev/null
}

# write_record <slug> <launcher> <branch> <path>: record a plan's worktree, which
# is how find, status, resume and remove know it. Every worktree of the repository
# reads this shared local config. The path goes last: a record counts only once it
# has one (locate), and from then on it says what is still to be done.
write_record() {
    # A cleanup of an earlier execution has nothing more to say.
    rm -f "$(cleanup_log "$1")"
    { [ -z "$SETUP" ] || git -C "$MAIN" config --local "plan-worktree.$1.setup" unfinished; } &&
        git -C "$MAIN" config --local "plan-worktree.$1.launcher" "$2" &&
        git -C "$MAIN" config --local "plan-worktree.$1.branch" "$3" &&
        claim "$1" &&
        git -C "$MAIN" config --local "plan-worktree.$1.path" "$4"
}

# clear_record <slug>: remove what is recorded for it, if anything is.
clear_record() {
    git -C "$MAIN" config --local --get-regexp "^plan-worktree\\.$(printf '%s' "$1" | sed 's/\./\\./g')\\.[^.]*\$" >/dev/null || return 0
    git -C "$MAIN" config --local --remove-section "plan-worktree.$1"
}

# discard_new <slug> <launcher> <worktree> <branch>: remove a worktree create has
# just made, its branch and its record. Nothing is forced: Git, or Orca, refuses
# a worktree that holds files, and the branch goes only while $LANDING has all
# its commits (`git branch -d` would ask that of whatever the main checkout has
# checked out).
discard_new() {
    if [ "$2" = orca ]; then
        (cd "$MAIN" && orca worktree rm --worktree "path:$3") || return 1
    else
        git -C "$MAIN" worktree remove "$3" || return 1
    fi
    git -C "$MAIN" merge-base --is-ancestor "refs/heads/$4" "refs/heads/$LANDING" &&
        git -C "$MAIN" branch -D "$4" &&
        clear_record "$1"
}

# fail_new <why> <slug> <launcher> <worktree> <branch>: finish a create that
# started no session, removing what it had made.
fail_new() {
    local why=$1 undo
    shift
    if undo=$(discard_new "$@" 2>&1); then
        finish 1 "failed: $why; no session was started, and the new worktree $3 and its branch $4 were removed"
    fi
    finish 1 "failed: $why; no session was started, and removing the new worktree $3 or its branch $4 failed (what is left of them and of the record is kept):" \
        "$(printf '%s\n' "$undo" | sed 's/^/  /')"
}

# claim <slug>: record that this process is starting the plan's session. on_exit
# takes it back.
claim() {
    CLAIMED=$1
    git -C "$MAIN" config --local "plan-worktree.$1.starting" $$ 2>/dev/null
}

# being_started <slug>: a create or resume is starting that plan's session. Sets
# STARTING to its process and NEXT to what the user can do. Until that session is
# listed, the plan reads stopped, and a resume would start a second one. A process
# that was killed leaves its claim behind, so only one that exists counts; one that
# may not be signalled, as from inside a sandbox, exists all the same, and so does
# any when Python cannot run (an exit status above 1) to tell.
being_started() {
    STARTING=$(git -C "$MAIN" config --local --get "plan-worktree.$1.starting" 2>/dev/null) || return 1
    python3 -I -c '
import os, sys
try:
    os.kill(int(sys.argv[1]), 0)
except PermissionError:
    pass
' "$STARTING" 2>/dev/null
    [ $? -ne 1 ] || return 1
    NEXT="  next its session is being started by process $STARTING; look again in a minute. If that process is something else, run git -C $(q "$MAIN") config --local --unset $(q "plan-worktree.$1.starting")"
}

# mark_removing <slug> <seconds>: record that a removal of that plan's worktree is
# under way and should be over by then.
mark_removing() {
    git -C "$MAIN" config --local "plan-worktree.$1.removing" $(($(date +%s) + $2))
}

# being_removed <slug>: such a removal waits or runs, and would end a session
# started now. Sets NEXT. One that was cut short leaves its mark behind, so the
# mark counts only until its time. A removal can also be late, as when the
# computer slept: resume then deletes the mark, and without it a removal stops.
being_removed() {
    local until
    until=$(git -C "$MAIN" config --local --get "plan-worktree.$1.removing" 2>/dev/null) || return 1
    [ "$until" -gt "$(date +%s)" ] 2>/dev/null || return 1
    NEXT="  next the removal of its worktree is under way; look again in a few minutes"
}

# setup_unfinished <slug>: the setup command of that plan's worktree failed, was
# cut off or still runs.
setup_unfinished() {
    git -C "$MAIN" config --local --get "plan-worktree.$1.setup" >/dev/null
}

# setup_again <slug>: what the user can do about a setup command that did not
# finish. A resume through Orca closes what the user may have open there.
setup_again() {
    local closing=
    [ "$(git -C "$MAIN" config --local --get --default orca "plan-worktree.$1.launcher")" != orca ] ||
        closing=" after closing every terminal of its workspace in Orca, shells and other agents included"
    printf '%s' "once its cause is repaired, $(resume_command "$1") runs it again and then starts the session$closing"
}

# run_setup <slug> <worktree> <branch> [note]: run the user's plan-worktree.setup
# there, if it is set, before the session starts. When it fails, finish without a
# session, adding the note: the worktree and its record stay, and resume runs it
# again. The command can take minutes, so also finish when a session was opened
# there meanwhile. Its output goes to a file, because $(...) would wait for every
# process that the command leaves behind.
run_setup() {
    local said code=0 out
    if [ -n "$SETUP" ]; then
        out=$(mktemp) || finish 1 "failed: no temporary file could be made for the output of plan-worktree.setup; no session was started; $(setup_again "$1")" "  path $2" "  branch $3" ${4:+"  $4"}
        (cd "$2" && bash -c "$SETUP" >"$out" 2>&1 </dev/null) || code=$?
        said=$(cat "$out")
        rm -f "$out"
        [ "$code" -eq 0 ] || finish 1 "failed: plan-worktree.setup exited $code in $2; no session was started; $(setup_again "$1")" \
            "  path $2" "  branch $3" ${4:+"  $4"} "$(printf '%s\n' "$said" | tail -n 20 | sed 's/^/  /')"
    fi
    git -C "$MAIN" config --local --unset "plan-worktree.$1.setup" 2>/dev/null
    # Orca can be used without Claude Code's session list.
    if [ -n "$SETUP" ] && session_word "$2" && [ "$LIVE" -gt 0 ]; then
        finish 13 "refused: a session was opened in $2 while plan-worktree.setup ran there, and a plan has one session; no other was started" "  path $2" "  branch $3" ${4:+"  $4"} \
            "  next close it, and then $(resume_command "$1") starts the plan's own"
    fi
}

# setup_by_hand <slug>: run_setup as the part of a printed command that goes right
# before `claude`. The user may run the same line again later, so it runs the setup
# only while the record says that it did not finish.
setup_by_hand() {
    local key
    key="$(q "plan-worktree.$1.setup")"
    printf '%s' "{ ! git -C $(q "$MAIN") config --local --get $key >/dev/null || { ${SETUP:+bash -c $(q "$SETUP") && }git -C $(q "$MAIN") config --local --unset $key; }; } && "
}

# undelivered_claude <why> [output]: finish for a launch_claude (whose variables
# it reads) that did not see its session working. Nothing is started again: the
# session may still be there, and a plan has one writer.
undelivered_claude() {
    local next="once the cause is repaired, $(resume_command "$slug") starts a session"
    [ -z "$id" ] || next="claude attach $id shows what happened; once claude stop $id has ended it, $(resume_command "$slug") starts another"
    finish 22 "undelivered: the session for $slug was not seen working ($1); do not launch again" \
        "  path $wt" "  branch $branch" "  session ${id:-none}" "  next $next" \
        ${2:+"$(printf '%s\n' "$2" | sed 's/^/  /')"}
}

# launch_claude <slug> <worktree> <branch> <new: yes|no>: start a background
# session there with `/plan <slug>` and finish. A successful exit proves nothing:
# an unknown command reads busy for about 1.5 seconds and a bad model for about 2
# before they fail (seen with Claude Code 2.1.354 on macOS, December 2026). So the session counts as launched only when it is busy in
# every sample for 15 seconds after the first busy one, or waits for a person. A
# new session reads idle for a moment before that, and one that is not logged in
# reads idle and blocked for good, so idle never counts. The samples are 3
# seconds apart because the user does not want the machine busy with waiting.
launch_claude() {
    local slug=$1 wt=$2 branch=$3 new=$4 before rows row said code=0 busy waited
    local id= process= status= state=
    before=$(claude_rows "$wt") ||
        finish 1 "failed: the list of Claude Code sessions could not be read, so no session was started in $wt; $(resume_command "$slug") starts one once it can" "  path $wt" "  branch $branch"
    # Two variables are for a live check only, and callers never set them:
    # PLAN_WORKTREE_TEST_PROMPT replaces the prompt with a harmless one, and
    # PLAN_WORKTREE_TEST_SETTINGS keeps that session off the user's phone.
    said=$(cd "$wt" && claude --bg --name "$slug" ${FLAGS[@]+"${FLAGS[@]}"} \
        ${PLAN_WORKTREE_TEST_SETTINGS:+--settings "$PLAN_WORKTREE_TEST_SETTINGS"} \
        "${PLAN_WORKTREE_TEST_PROMPT:-/plan $slug}" 2>&1 </dev/null) || code=$?
    if [ "$code" -ne 0 ]; then
        case "$said" in
            *[Nn]"ot trusted"*)
                local why="Claude Code does not trust this repository yet (run \`claude\` once in $MAIN, accept the trust prompt, and try again)"
                # At resume the worktree holds the plan's work.
                [ "$new" = yes ] || finish 1 "failed: $why; no session was started" "  path $wt" "  branch $branch"
                fail_new "$why" "$slug" claude "$wt" "$branch"
                ;;
        esac
        undelivered_claude "claude exited $code" "$said"
    fi
    busy=0
    waited=0
    while :; do
        rows=$(claude_rows "$wt") || undelivered_claude "the session list could not be read"
        id= process= status= state=
        while read -r row; do
            # Skip an interactive session and any that was here before.
            case "$row" in
                '' | "- "*) continue ;;
            esac
            printf '%s\n' "$before" | grep -q "^${row%% *} " && continue
            read -r id process status state <<<"$row"
            break
        done <<<"$rows"
        # A failed session can keep its process for a while.
        if [ "$state" = failed ]; then
            undelivered_claude "it last read $status $state"
        elif [ "$status" = busy ]; then
            busy=$((busy + 1))
        elif [ "$status" = waiting ]; then
            break
        elif [ "$busy" -gt 0 ] || [ "$waited" -ge 30 ]; then
            undelivered_claude "it last read ${status:--} ${state:--}"
        fi
        [ "$busy" -le 5 ] || break
        sleep 3
        waited=$((waited + 3))
    done
    finish 0 "launched: $slug on $branch at $wt" "  path $wt" "  branch $branch" "  session $id"
}

# orca_usable: Orca's CLI exists, its runtime is ready and it has this
# repository registered. When it is not, WHY says why, and create and remove
# print the plain-Git and claude equivalents instead of running anything.
orca_usable() {
    local st
    WHY="orca is not on PATH"
    command -v orca >/dev/null 2>&1 || return 1
    need_python "Orca's"
    WHY="it is not running"
    st=$(orca status --json 2>/dev/null)
    [ "$(jget "$st" ok)" = true ] &&
        [ "$(jget "$st" result.runtime.reachable)" = true ] &&
        [ "$(jget "$st" result.runtime.state)" = ready ] || return 1
    WHY="it does not have this repository"
    st=$(orca repo show --repo "path:$MAIN" --json 2>/dev/null)
    [ "$(jget "$st" ok)" = true ]
}

# locate <slug>: set WT_PATH and WT_BRANCH to the slug's recorded execution
# worktree and the branch it is on now, and LAUNCHED_BY to its launcher, and
# succeed, when the record names a path `git worktree list` still lists. The record, not a branch-name match,
# finds it: Orca may suffix the branch, a suffix pattern would mistake slug
# foo-2's worktree for foo's, and a fresh worktree has no commit that
# `git log --branches --not <main>` would show. The branch can differ from
# the recorded one, such as <slug>-abandon during an interrupted abandon.
locate() {
    local want line cur=
    WT_PATH=
    WT_BRANCH=
    # Records made before there was a choice have no launcher; Orca made them.
    LAUNCHED_BY=$(git -C "$MAIN" config --local --get --default orca "plan-worktree.$1.launcher" 2>/dev/null)
    want=$(git -C "$MAIN" config --local --get "plan-worktree.$1.path" 2>/dev/null)
    [ -n "${want:-}" ] || return 1
    while IFS= read -r line; do
        case "$line" in
            "worktree "*) cur=${line#worktree } ;;
            "branch refs/heads/"*)
                [ "$cur" = "$want" ] && WT_BRANCH=${line#branch refs/heads/} ;;
            detached) [ "$cur" = "$want" ] && WT_BRANCH="(detached HEAD)" ;;
        esac
        [ "$cur" = "$want" ] && WT_PATH=$want
    done <<EOF
$(git -C "$MAIN" worktree list --porcelain)
EOF
    [ -n "$WT_PATH" ]
}

# real_path <absolute path>: <path>, which need not exist yet, with links in
# the part that does exist resolved and extra slashes removed, as Git will list
# a worktree made there. locate compares the recorded path with that list.
real_path() {
    local have rest=
    have=$(printf '%s' "$1" | tr -s /)
    have=${have%/}
    while [ -n "$have" ] && [ ! -d "$have" ]; do
        rest="/${have##*/}$rest"
        have=${have%/*}
    done
    [ -z "$have" ] || have=$(cd "$have" && pwd -P)
    printf '%s' "$have$rest"
}

# check_slug <slug>: refuse anything but a plain plan slug, which becomes a
# branch name, a directory name and part of a Git config key.
check_slug() {
    case "$1" in
        '' | [!a-zA-Z0-9]* | *[!a-zA-Z0-9._-]*) finish 13 "refused: not a plan slug: $1" ;;
    esac
}

cmd_find() {
    [ $# -eq 1 ] || finish 13 "refused: usage: find <slug>"
    check_slug "$1"
    if locate "$1"; then
        finish 0 "found: $1 at $WT_PATH on $WT_BRANCH" "  path $WT_PATH" "  branch $WT_BRANCH"
    fi
    finish 24 "none: no execution worktree is recorded for $1"
}

# check_orca_flags: refuse settings Orca's launch cannot take, before anything is
# made or closed for it.
check_orca_flags() {
    if [ -n "$EFFORT" ] && [ -z "$MODEL" ]; then
        finish 13 "refused: Orca takes an effort only with a model; set plan-worktree.model too, or unset plan-worktree.effort"
    fi
    if [ -n "$MODE" ]; then
        finish 13 "refused: Orca cannot start a session in a chosen permission mode; unset plan-worktree.permission-mode, or set plan-worktree.launcher to claude"
    fi
}

# launch_orca <slug> <worktree> <branch> [note]: start a Claude session in an Orca
# terminal there with `/plan <slug>` and finish, with <note> among the details.
launch_orca() {
    local slug=$1 wt=$2 branch=$3 note=${4:-} out prompt
    # For a live check only, as in launch_claude.
    prompt=${PLAN_WORKTREE_TEST_PROMPT:-/plan $slug}
    out=$(cd "$MAIN" && orca agent launch --agent claude --surface terminal \
        ${FLAGS[@]+"${FLAGS[@]}"} \
        --worktree "path:$wt" --prompt "$prompt" --json 2>&1)
    # result.prompt.outcome is agent launch's own field
    # (result.launch.prompt.outcome belongs to `worktree create --agent`).
    local delivered op
    delivered=$(jget "$out" result.prompt.outcome)
    op=$(jget "$out" result.operationId)
    # A lost reply (agent_session_operation_unknown) puts the id in the
    # error's data instead; without it Orca says a retry is unsafe.
    [ -n "$op" ] || op=$(jget "$out" error.data.operationId)
    case "$delivered" in
        journaled | handed-to-terminal) ;;
        *)
            # Never relaunch: a fresh launch starts a second agent. Orca's
            # retry re-issues the original command with --retry-launch added,
            # so the retry line repeats every argument, the model and effort
            # included; a shortened retry could start the session on the
            # global default model. With no operation id there is no safe
            # retry, only inspecting the worktree's terminals.
            local retry="  retry none: no operation id, so inspect the worktree's terminals before any new launch"
            [ -z "$op" ] || retry="  retry cd $(q "$MAIN") && orca agent launch --agent claude --surface terminal$FLAGS_TEXT --worktree $(q "path:$wt") --prompt $(q "$prompt") --retry-launch $(q "$op") --json"
            finish 22 "undelivered: the agent launch for $slug did not confirm its prompt (outcome ${delivered:-none}); do not launch again" \
                "  path $wt" "  branch $branch" "  operation ${op:-none}" "$retry" ${note:+"  $note"} \
                "$(printf '%s\n' "$out" | sed 's/^/  /')"
            ;;
    esac
    finish 0 "launched: $slug on $branch at $wt" "  path $wt" "  branch $branch" ${note:+"  $note"}
}

# inside_worktree: this command runs in a terminal of the located worktree's Orca
# workspace. Orca names it in ORCA_WORKSPACE_ID, as <repo id>::<path>. The current
# folder counts too, for a shell that lost the variable.
inside_worktree() {
    local ws=${ORCA_WORKSPACE_ID:-}
    [ "${ws#*::}" = "$WT_PATH" ] && return 0
    case "$(pwd -P)/" in "$WT_PATH/"*) return 0 ;; esac
    return 1
}

# by_hand_command <slug>: the command that starts a session in the located
# worktree of a plan from any terminal.
by_hand_command() {
    local setup=
    read_flags
    ! setup_unfinished "$1" || setup=$(setup_by_hand "$1")
    # Orca cannot end a session it did not start, so the record changes with it.
    [ "$LAUNCHED_BY" != orca ] || printf '%s' "git -C $(q "$MAIN") config --local $(q "plan-worktree.$1.launcher") 'print' && "
    printf '%s' "cd $(q "$WT_PATH") && ${setup}claude$FLAGS_TEXT $(q "/plan $1")"
}

# need_folder <slug>: finish when the located worktree has no folder. Git lists
# one that was deleted or moved by hand until it is pruned.
need_folder() {
    [ ! -d "$WT_PATH" ] || return 0
    local restore branch=$WT_BRANCH
    # A detached worktree names no branch; the recorded one holds the phases.
    [ "$branch" != "(detached HEAD)" ] || branch=$(git -C "$MAIN" config --local --get "plan-worktree.$1.branch")
    restore="git -C $(q "$MAIN") worktree add -f $(q "$WT_PATH") $(q "$branch")"
    # What the setup command had made is gone with the folder.
    read_flags
    [ -z "$SETUP" ] || restore="$restore && git -C $(q "$MAIN") config --local $(q "plan-worktree.$1.setup") 'unfinished'"
    cleanup_note "$1"
    finish 1 "failed: the folder $WT_PATH of $1 is gone; nothing was done" "  path $WT_PATH" "  branch $WT_BRANCH" \
        "  next move it back if it was moved; if it was deleted, $restore restores what its branch holds; to drop the plan, do that and then run remove for it" ${NOTE:+"$NOTE"}
}

# next_step <slug>: set NEXT to what the user can do about a plan that reads
# WORD and was started by LAUNCHED_BY.
next_step() {
    case "$WORD" in
        stopped | restarting) ! being_started "$1" && ! being_removed "$1" || return 0 ;;
    esac
    case "$WORD" in
        stopped)
            if [ "$LAUNCHED_BY" != print ] && setup_unfinished "$1"; then
                NEXT="  next plan-worktree.setup did not finish; $(setup_again "$1")"
                return
            fi
            case "$LAUNCHED_BY" in
                claude) NEXT="  next $(resume_command "$1") starts a new session" ;;
                print)
                    NEXT="$(by_hand_command "$1")"
                    # Nothing tells a setup that failed from one still running.
                    ! setup_unfinished "$1" || NEXT="unless plan-worktree.setup still runs in a terminal, $NEXT"
                    NEXT="  next $NEXT"
                    ;;
                *) NEXT="  next open the workspace of this plan in Orca first, which may bring its session back; if none returns, run $(resume_command "$1") from the main checkout" ;;
            esac
            ;;
        restarting) NEXT="  next look again in a minute; after a crash Claude Code restarts it within about 30 seconds" ;;
        *)
            NEXT="  next claude attach $SESSION"
            # An interactive session has no id to attach to.
            if [ "$SESSION" = - ]; then
                NEXT="  next look in the terminal it was opened in"
                [ "$LAUNCHED_BY" != orca ] || NEXT="  next look in its terminal in Orca"
                # Only a background session says that it waits for an answer to
                # a question asked in plain text.
                [ "$WORD" != idle ] || NEXT="$NEXT; it may have a question asked in plain text, which reads only as idle"
            fi
            ;;
    esac
}

cmd_status() {
    [ $# -eq 1 ] || finish 13 "refused: usage: status <slug>"
    check_slug "$1"
    local slug=$1
    cleanup_note "$slug"
    locate "$slug" || finish 24 "none: no execution worktree is recorded for $slug" ${NOTE:+"$NOTE"}
    need_folder "$slug"
    read_sessions "$slug"
    next_step "$slug"
    finish 0 "$WORD: $slug at $WT_PATH" "  path $WT_PATH" "  branch $WT_BRANCH" "  sessions $LIVE" "$NEXT" ${NOTE:+"$NOTE"}
}

cmd_resume() {
    [ $# -eq 1 ] || finish 13 "refused: usage: resume <slug>"
    check_slug "$1"
    local slug=$1
    locate "$slug" || finish 24 "none: no execution worktree is recorded for $slug"
    need_folder "$slug"
    local waited=0
    read_sessions "$slug"
    while [ "$WORD" = restarting ] && [ "$waited" -lt 120 ]; do
        sleep 10
        waited=$((waited + 10))
        read_sessions "$slug"
    done
    if [ "$WORD" != stopped ] && [ "$WORD" != restarting ]; then
        next_step "$slug"
        finish 13 "refused: $slug is $WORD, and a plan has one session; nothing was started" \
            "  path $WT_PATH" "  branch $WT_BRANCH" "$NEXT"
    fi
    ! being_started "$slug" || finish 13 "refused: the session of $slug is being started by process $STARTING; nothing was started" \
        "  path $WT_PATH" "  branch $WT_BRANCH" "$NEXT"
    ! being_removed "$slug" || finish 13 "refused: the removal of $WT_PATH is under way; nothing was started" \
        "  path $WT_PATH" "  branch $WT_BRANCH" "$NEXT"
    # `/plan <slug>` would write a new plan there. An archived one counts, because
    # its ship or abandon may have been cut off.
    [ -n "$(git -C "$WT_PATH" ls-tree --name-only HEAD "plans/$slug.md" "plans/shipped/$slug.md" "plans/archive/$slug.md")" ] ||
        finish 13 "refused: $WT_PATH holds no plan $slug, so a session there could not continue it; nothing was started" "  path $WT_PATH" "  branch $WT_BRANCH"
    claim "$slug" || finish 1 "failed: the record of $slug could not be written to $MAIN's Git config; no session was started" "  path $WT_PATH" "  branch $WT_BRANCH"
    # After the claim, so that a late removal sees one or the other.
    git -C "$MAIN" config --local --unset "plan-worktree.$slug.removing" 2>/dev/null
    read_flags
    case "$LAUNCHED_BY" in
        print)
            local when="run this to start one"
            # As in next_step: it may have failed or still be running.
            ! setup_unfinished "$slug" || when="unless plan-worktree.setup still runs in a terminal, $when"
            finish 30 "printed: the session of $slug is started by hand; $when (nothing was run):" "  $(by_hand_command "$slug")"
            ;;
        claude) ;;
        *)
            orca_usable || finish 30 "printed: Orca is not usable here ($WHY); run this instead (nothing was run), and close any session of this plan that Orca later brings back:" "  $(by_hand_command "$slug")"
            check_orca_flags
            ! inside_worktree || finish 13 "refused: resume closes every terminal of $WT_PATH, and this is one of them; run it from the main checkout, $MAIN. Nothing was closed or started"
            # Orca would bring the old session of this workspace back when it is
            # next opened, beside the new one. The close drops what it would
            # restore, along with everything else that runs there.
            local closed note="closed every terminal of this workspace in Orca first, shells and other agents included"
            closed=$(cd "$MAIN" && orca terminal close --worktree "path:$WT_PATH" --all --json 2>&1)
            [ "$(jget "$closed" ok)" = true ] ||
                finish 1 "failed: Orca did not confirm that the terminals of $WT_PATH were closed, so no session was started; some of them may be closed. Orca said:" \
                    "$(printf '%s\n' "$closed" | sed 's/^/  /')"
            ! setup_unfinished "$slug" || run_setup "$slug" "$WT_PATH" "$WT_BRANCH" "$note"
            launch_orca "$slug" "$WT_PATH" "$WT_BRANCH" "$note"
            ;;
    esac
    # A session that failed or never came back could still return beside the
    # new one.
    end_sessions "$WT_PATH" ||
        finish 1 "failed: a session in $WT_PATH did not end within a minute, or the list of sessions could not be read, so no other was started" "  path $WT_PATH" "  branch $WT_BRANCH"
    ! setup_unfinished "$slug" || run_setup "$slug" "$WT_PATH" "$WT_BRANCH"
    launch_claude "$slug" "$WT_PATH" "$WT_BRANCH" no
}

# is_worktree <path>: Git lists a worktree at that path, whether or not its folder
# exists.
is_worktree() {
    git -C "$MAIN" worktree list --porcelain | grep -qxF "worktree $1"
}

# print_create <why> <path> <command>: finish a create by giving the command,
# unless Git would refuse to make a worktree at that path, which would leave the
# branch it had made for it.
print_create() {
    [ -z "$(ls -A "$2" 2>/dev/null)" ] || finish 13 "refused: $2 already exists; nothing was done"
    ! is_worktree "$2" || finish 13 "refused: Git still lists a worktree at $2; nothing was done" \
        "  next if its folder was deleted, git -C $(q "$MAIN") worktree prune makes Git forget it"
    finish 30 "printed: $1; run this instead (nothing was run):" "$3"
}

cmd_create() {
    [ $# -eq 2 ] || finish 13 "refused: usage: create <slug> <plan-commit>"
    local slug=$1 plan=$2 path
    check_slug "$slug"
    # A full commit id, so the later check inside the new worktree tests the
    # same commit (a name like HEAD would mean that worktree's own HEAD there).
    plan=$(git -C "$MAIN" rev-parse --verify --quiet "$plan^{commit}") ||
        finish 13 "refused: $2 is not a commit"
    # Where the claude launcher and the printed command put the worktree; Orca
    # places its own.
    # --type=path expands a leading ~.
    local root
    root=$(git -C "$MAIN" config --type=path --get plan-worktree.root 2>/dev/null)
    case "$root" in
        '') path="$(real_path "$MAIN-worktrees")/$slug" ;;
        /*) path="$(real_path "$root")/$(basename "$MAIN")/$slug" ;;
        *) finish 13 "refused: plan-worktree.root must be an absolute path or start with ~/, not $root" ;;
    esac
    read_launcher
    read_flags
    # The plan must already be on local $LANDING, or the new worktree (made
    # from it) would lack the plan and `/plan <slug>` would create a plan.
    if ! git -C "$MAIN" merge-base --is-ancestor "$plan" "refs/heads/$LANDING" 2>/dev/null; then
        finish 13 "refused: plan commit $plan is not on refs/heads/$LANDING; land the plan first"
    fi
    # Never duplicate an execution that exists, was interrupted or was
    # abandoned.
    if locate "$slug"; then
        finish 20 "exists: $slug already has an execution worktree at $WT_PATH on $WT_BRANCH" \
            "  path $WT_PATH" "  branch $WT_BRANCH"
    fi
    # Exact names only, so plan/foo-2 never blocks slug foo.
    local b
    # <slug>-abandon is the branch an abandon lands its archive move from.
    for b in "$(git -C "$MAIN" config --local --get "plan-worktree.$slug.branch")" "plan/$slug" "$slug-abandon"; do
        if [ -n "$b" ] && git -C "$MAIN" show-ref --verify --quiet "refs/heads/$b"; then
            finish 21 "blocked: branch $b already exists for $slug; an execution may have been interrupted or abandoned" "  branch $b"
        fi
    done
    # EXECUTION.md recovery step 1's test: a local branch carrying commits to
    # the plan's files that $LANDING lacks holds an execution.
    local carriers
    carriers=$(git -C "$MAIN" log --branches --not "refs/heads/$LANDING" --source --format='%S' -- \
        "plans/$slug.md" "plans/$slug-p[0-9]*.md" | sed 's|^refs/heads/||' | sort -u)
    if [ -n "$carriers" ]; then
        finish 21 "blocked: these branches carry unlanded commits to the plan files of $slug" \
            "$(printf '%s\n' "$carriers" | sed 's/^/  branch /')"
    fi
    # Not `claude -w`: it creates from Claude Code's default base, not
    # local $LANDING.
    # One && chain, with the record first: locate ignores a record until Git
    # lists its worktree, and a worktree whose hook or setup then fails is one
    # that find, status and remove know. The recorded launcher is print whatever
    # the setting says, because the user starts this session by hand; a record
    # without one means Orca. The user may run the line late or twice, when the
    # record can belong to a running plan, so it stops first when the branch exists.
    local by_hand config setup=
    config="git -C $(q "$MAIN") config --local"
    [ -z "$SETUP" ] || setup=$(setup_by_hand "$slug")
    by_hand="  { ! git -C $(q "$MAIN") show-ref --verify --quiet $(q "refs/heads/plan/$slug") || { echo $(q "branch plan/$slug already exists; nothing was done"); false; }; } && ${SETUP:+$config $(q "plan-worktree.$slug.setup") 'unfinished' && }$config $(q "plan-worktree.$slug.launcher") 'print' && $config $(q "plan-worktree.$slug.branch") $(q "plan/$slug") && $config $(q "plan-worktree.$slug.path") $(q "$path") && git -C $(q "$MAIN") worktree add --no-track -b $(q "plan/$slug") $(q "$path") $(q "$LANDING")$(forget_log "$(cleanup_log "$slug")") && cd $(q "$path") && ${setup}claude$FLAGS_TEXT $(q "/plan $slug")"
    if [ "$LAUNCHER" = print ]; then
        print_create "plan-worktree.launcher is print" "$path" "$by_hand"
    fi
    if [ "$LAUNCHER" = claude ]; then
        claude_usable || print_create "$WHY" "$path" "$by_hand"
        # The branch first, because Git makes it in one step: of two creates at
        # once, one stops here, having made nothing. `worktree add -b` would
        # also leave its branch behind when it cannot make the folder.
        local said
        said=$(git -C "$MAIN" branch --no-track "plan/$slug" "refs/heads/$LANDING" 2>&1) ||
            finish 1 "failed: Git could not create branch plan/$slug; nothing was made:" "$(printf '%s\n' "$said" | sed 's/^/  /')"
        if ! said=$(git -C "$MAIN" worktree add "$path" "plan/$slug" 2>&1); then
            # A failing post-checkout hook fails this command after the worktree
            # was made. The branch tells: a worktree at that path can be the
            # user's own.
            if git -C "$MAIN" worktree list --porcelain | grep -qxF "branch refs/heads/plan/$slug"; then
                write_record "$slug" claude "plan/$slug" "$path" >/dev/null 2>&1
                fail_new "Git made the worktree and then reported an error, as it does when a post-checkout hook fails ($(printf '%s\n' "$said" | tail -n 1))" "$slug" claude "$path" "plan/$slug"
            fi
            git -C "$MAIN" branch -q -D "plan/$slug" >/dev/null 2>&1
            finish 1 "failed: Git could not create the worktree $path; nothing was kept:" "$(printf '%s\n' "$said" | sed 's/^/  /')"
        fi
        write_record "$slug" claude "plan/$slug" "$path" >/dev/null 2>&1 ||
            fail_new "the record of $slug could not be written to $MAIN's Git config" "$slug" claude "$path" "plan/$slug"
        run_setup "$slug" "$path" "plan/$slug"
        launch_claude "$slug" "$path" "plan/$slug" yes
    fi
    if ! orca_usable; then
        print_create "Orca is not usable here ($WHY)" "$path" "$by_hand"
    fi
    check_orca_flags
    local out wt branch
    # No agent yet: the session starts only after the plan is verified present
    # in the new worktree. Orca runs from the main checkout so that a
    # --retry-launch it may ask for can be issued from the same directory.
    out=$(cd "$MAIN" && orca worktree create --repo "path:$MAIN" --name "$slug" \
        --branch "plan/$slug" --base-branch "$LANDING" --no-parent --json 2>&1)
    # result.worktree is optional in Orca's create result; without it, show
    # the reported worktree id, which returns the same object.
    if [ -z "$(jget "$out" result.worktree.path)" ] && [ -n "$(jget "$out" result.worktreeId)" ]; then
        out=$(cd "$MAIN" && orca worktree show --worktree "id:$(jget "$out" result.worktreeId)" --json 2>&1)
    fi
    wt=$(jget "$out" result.worktree.path)
    branch=$(jget "$out" result.worktree.branch)
    branch=${branch#refs/heads/}
    if [ -z "$wt" ] || [ -z "$branch" ]; then
        finish 1 "failed: orca worktree create for $slug did not report a worktree; Orca said:" \
            "$(printf '%s\n' "$out" | sed 's/^/  /')"
    fi
    # Orca suffixes a taken branch or name, so the record holds what it made.
    write_record "$slug" orca "$branch" "$wt" >/dev/null 2>&1 ||
        fail_new "the record of $slug could not be written to $MAIN's Git config" "$slug" orca "$wt" "$branch"
    # Orca may resolve --base-branch to something other than local $LANDING.
    # A worktree without the plan is removed at once, while it is still clean
    # and has no agent, so no execution branch without the plan is left.
    git -C "$wt" merge-base --is-ancestor "$plan" HEAD 2>/dev/null ||
        fail_new "the new worktree does not contain plan commit $plan" "$slug" orca "$wt" "$branch"
    run_setup "$slug" "$wt" "$branch"
    launch_orca "$slug" "$wt" "$branch"
}

# cleanup_log <slug>: where the cleanup of that plan's worktree reports, in the
# shared Git folder, which outlives the worktree.
cleanup_log() {
    printf '%s/plan-worktree/%s-cleanup.log' "$(git -C "$MAIN" rev-parse --path-format=absolute --git-common-dir)" "$1"
}

# forget_log <log>: the part of a printed command that deletes the report of an
# earlier cleanup, when there is one; `status` would go on showing it.
forget_log() {
    [ ! -e "$1" ] || printf '%s' " && rm -f $(q "$1")"
}

# delete_landed <branch>: the command that deletes it if $LANDING has all its
# commits by the time it runs. `git branch -d` would ask that of whatever the main
# checkout has checked out then.
delete_landed() {
    printf '%s' "git -C $(q "$MAIN") merge-base --is-ancestor $(q "refs/heads/$1") $(q "refs/heads/$LANDING") && git -C $(q "$MAIN") branch -D $(q "$1")"
}

# kept_line <branch>: what a removal says when delete_landed did not delete it.
kept_line() {
    printf '%s' "kept: $1 (it has commits that $LANDING lacks, or Git refused)"
}

# schedule_cleanup <slug> <worktree> <delay> <branches, one per line>: start
# cmd_cleanup as a process of its own and finish. `claude stop` ends every process
# of the calling session, so the cleanup gets a process session of its own and
# works from the main checkout. It runs from a copy of this script in memory,
# because the file itself may be inside the worktree.
schedule_cleanup() {
    local log b lines="  path $2"
    local -a named=()
    while IFS= read -r b; do
        [ -n "$b" ] || continue
        named+=("$b")
        lines="$lines
  branch $b"
    done <<<"$4"
    log=$(cleanup_log "$1")
    # The first line says when, for a cleanup that is cut short.
    if ! { mark_removing "$1" $(($3 + 300)) && mkdir -p "${log%/*}" &&
        say "scheduled $(date '+%Y-%m-%d %H:%M') for $3 seconds later" >"$log" &&
        python3 -I - "$log" "$MAIN" bash -c "$(cat "$0")" plan-worktree.sh cleanup "$1" "$2" "$3" ${named[@]+"${named[@]}"}; } 2>/dev/null <<'PY'
import subprocess, sys
with open(sys.argv[1], "a") as log:
    subprocess.Popen(sys.argv[3:], cwd=sys.argv[2], stdin=subprocess.DEVNULL,
                     stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
PY
    then
        REMOVING=$1
        finish 1 "failed: the cleanup of $2 could not be started; nothing was scheduled" "  log $log"
    fi
    finish 0 "scheduled: removal of $2 in ${3}s, in the background" "$lines" "  delay $3" "  log $log"
}

# cleanup_note <slug>: set NOTE to what a cleanup that did not finish left in its
# log. One that finished has deleted it.
cleanup_note() {
    local log last
    log=$(cleanup_log "$1")
    NOTE=
    [ -e "$log" ] || return 0
    last=$(tail -n 1 "$log")
    case "$last" in
        "failed: "*) NOTE="  cleanup $last (log: $log)" ;;
        *) NOTE="  cleanup $(head -n 1 "$log") and has not finished; if that was more than 5 minutes ago, it was cut short and remove has to run again (log: $log)" ;;
    esac
}

# cmd_cleanup <slug> <worktree> <delay> [branch]...: what schedule_cleanup leaves
# behind; nothing else calls it. The delay lets the calling session finish its
# last message. The record goes only after the worktree, so that a cleanup that
# stops halfway can still be found, and the session entries go last. `claude rm`
# leaves a worktree it did not make alone; `claude purge` must never be used
# here, because it would also drop Claude Code's trust in the main repository.
cmd_cleanup() {
    local slug=$1 wt=$2 delay=$3 rows id b dirty left=
    shift 3
    sleep "$delay"
    [ -d "$wt" ] || finish 1 "failed: the folder $wt is gone; nothing was removed"
    ! being_started "$slug" || finish 1 "failed: the session of $slug is being started by process $STARTING; nothing was removed"
    git -C "$MAIN" config --local --get "plan-worktree.$slug.removing" >/dev/null ||
        finish 1 "failed: $slug was resumed, or another removal of it failed, since this one was scheduled; nothing was removed"
    REMOVING=$slug
    mark_removing "$slug" 300
    end_sessions "$wt" && rows=$(claude_rows "$wt") ||
        finish 1 "failed: a session in $wt did not end within a minute, or the list of sessions could not be read; nothing was removed"
    dirty=$(git --no-optional-locks -C "$wt" status --porcelain --untracked-files=all 2>&1)
    [ -z "$dirty" ] || finish 1 "$dirty" "failed: $wt has uncommitted or untracked files; nothing was removed"
    for b in "$@"; do
        git -C "$MAIN" merge-base --is-ancestor "refs/heads/$b" "refs/heads/$LANDING" ||
            finish 1 "failed: branch $b has commits that $LANDING lacks; nothing was removed"
    done
    # Git deletes the files first and forgets the worktree even when some of them
    # would not go.
    if ! git -C "$MAIN" worktree remove "$wt"; then
        ! is_worktree "$wt" ||
            finish 1 "failed: Git could not remove $wt; nothing was removed"
        left=", some files in its folder"
    fi
    for b in "$@"; do
        git -C "$MAIN" branch -D "$b" || left="$left, branch $b"
    done
    clear_record "$slug" || left="$left, the record of $slug"
    while read -r id _; do
        case "$id" in
            '' | -) ;;
            *) claude rm "$id" </dev/null || left="$left, session entry $id" ;;
        esac
    done <<<"$rows"
    [ -z "$left" ] || finish 1 "failed: $wt was removed, but not ${left#, }"
    rm -f "$(cleanup_log "$slug")"
    finish 0 "removed: $wt"
}

cmd_remove() {
    local wt= branches= delay=60
    while [ $# -gt 0 ]; do
        case "$1" in
            # A missing value must not reach `shift 2`, which then shifts
            # nothing and this loop never ends.
            --delete-branch)
                [ $# -ge 2 ] || finish 13 "refused: --delete-branch needs a branch"
                branches="$branches$2
"
                shift 2
                ;;
            --delay)
                [ $# -ge 2 ] || finish 13 "refused: --delay needs seconds"
                delay=$2
                shift 2
                ;;
            *)
                [ -z "$wt" ] || finish 13 "refused: usage: remove <worktree-path> [--delete-branch <branch>]... [--delay <seconds>]"
                wt=$1
                shift
                ;;
        esac
    done
    [ -n "$wt" ] || finish 13 "refused: usage: remove <worktree-path> [--delete-branch <branch>]... [--delay <seconds>]"
    case "$delay" in '' | *[!0-9]*) finish 13 "refused: --delay takes whole seconds, not $delay" ;; esac
    local given=$wt
    wt=$(cd "$wt" 2>/dev/null && pwd -P) || finish 13 "refused: no such directory: $given"
    [ "$wt" != "$MAIN" ] || finish 13 "refused: $wt is the main checkout"
    # Claude Code's subagent isolation worktrees belong to their coordinator;
    # /plan never created them.
    case "$wt" in
        "$MAIN/.claude/worktrees/agent-"*)
            finish 13 "refused: $wt is a subagent isolation worktree; its coordinator owns it" ;;
    esac
    if ! is_worktree "$wt"; then
        finish 13 "refused: $wt is not a worktree of $MAIN"
    fi
    # Removal would lose uncommitted or untracked work. Read without optional
    # locks so the check never rewrites the worktree's index.
    local dirty
    dirty=$(git --no-optional-locks -C "$wt" status --porcelain --untracked-files=all 2>&1)
    if [ -n "$dirty" ]; then
        finish 13 "refused: $wt has uncommitted or untracked files; nothing was scheduled" \
            "$(printf '%s\n' "$dirty" | sed 's/^/  /')"
    fi
    # Only a branch whose commits are all on $LANDING may be deleted. What
    # deletes it later checks again, because it may have gained commits. A branch to keep (abandon's phase branch) is simply not named.
    local b
    while IFS= read -r b; do
        [ -n "$b" ] || continue
        if ! git -C "$MAIN" merge-base --is-ancestor "refs/heads/$b" "refs/heads/$LANDING" 2>/dev/null; then
            finish 13 "refused: branch $b is not merged into $LANDING (or does not exist); nothing was scheduled" "  branch $b"
        fi
    done <<EOF
$branches
EOF
    # The slug whose record names this worktree, if any, so its record is
    # cleared with it.
    local line key slug=
    while IFS= read -r line; do
        key=${line%% *}
        if [ "${line#* }" = "$wt" ]; then
            slug=${key#plan-worktree.}
            slug=${slug%.path}
        fi
    done <<EOF
$(git -C "$MAIN" config --local --get-regexp '^plan-worktree\..*\.path$' 2>/dev/null)
EOF
    # What started a plan's session ends it, whatever the setting says now. A
    # planning worktree has no record, and the user opened the session in it.
    local by why=
    if [ -n "$slug" ]; then
        ! being_started "$slug" || finish 13 "refused: the session of $slug is being started by process $STARTING; nothing was removed" "$NEXT"
        locate "$slug"
        by=$LAUNCHED_BY
    else
        read_launcher
        by=$LAUNCHER
    fi
    local force= clean=
    if [ -n "$(ls -A "$(git -C "$wt" rev-parse --path-format=absolute --git-path modules)" 2>/dev/null)" ]; then
        # Forced, Git no longer stops at changed files, so the line has to.
        force=" --force"
        clean="{ ! git -C $(q "$wt") status --porcelain --untracked-files=all --ignore-submodules=none 2>&1 | grep -q . || { echo $(q "$wt has uncommitted or untracked files; nothing was removed"); false; }; } && "
        why="$wt has an initialized submodule, and Git removes such a worktree only by force, along with commits that only that submodule holds; once those are safe and no session is open there (claude stop <id> ends a background one),"
    elif [ "$by" = print ] || [ "$slug $by" = " claude" ]; then
        why="$wt is kept, because the session in it was opened by hand; once it is closed,"
    fi
    if [ -z "$why" ] && [ "$by" = claude ]; then
        if ! claude_usable; then
            why="$WHY, so a session of $slug could not be ended; once none is open there,"
        # An interactive session has no id, so the cleanup could not end it, and
        # the commands would leave a background one running without its folder.
        elif claude_rows "$wt" | grep -q '^- live '; then
            [ -z "$(background_ids "$(claude_rows "$wt")")" ] ||
                finish 13 "refused: a session is open in a terminal in $wt, beside the plan's background session, and only its user can end it; run remove again once it is closed"
            why="a session is open in a terminal in $wt, and only its user can end it; once it is closed,"
        else
            schedule_cleanup "$slug" "$wt" "$delay" "$branches"
        fi
    fi
    if [ -z "$why" ] && ! orca_usable; then
        why="Orca is not usable here ($WHY);"
    fi
    if [ -n "$why" ]; then
        # One && chain: a failed worktree removal (say the worktree became dirty
        # after this check) must keep the branches and the record, or find would
        # lose a live execution. When Git forgets the worktree and only some files
        # stay, the chain goes on, as the cleanup does. One that Git no longer
        # lists at the start was removed before, and the record may since belong to
        # a new execution elsewhere.
        local cmds
        cmds="  { git -C $(q "$MAIN") worktree list --porcelain | grep -qxF $(q "worktree $wt") || { echo $(q "$wt is no longer a worktree; nothing was done"); false; }; } && ${clean}{ git -C $(q "$MAIN") worktree remove$force $(q "$wt") || ! git -C $(q "$MAIN") worktree list --porcelain | grep -qxF $(q "worktree $wt"); }"
        while IFS= read -r b; do
            [ -n "$b" ] && cmds="$cmds && { $(delete_landed "$b") || echo $(q "$(kept_line "$b")"); }"
        done <<EOF
$branches
EOF
        [ -n "$slug" ] && cmds="$cmds && git -C $(q "$MAIN") config --local --remove-section $(q "plan-worktree.$slug")$(forget_log "$(cleanup_log "$slug")")"
        finish 30 "printed: $why run these from outside $wt instead (nothing was run):" "$cmds"
    fi
    # The cleanup runs in a new terminal of the main checkout's workspace:
    # `orca worktree rm` stops every terminal in the removed worktree, so a
    # cleanup running there could die before deleting the branches. The delay
    # lets the calling session finish its last message first. The script
    # names no file inside the worktree and no installed copy of this helper.
    # Branches are deleted, and the record cleared, only after Orca removed
    # the worktree. Each outcome is echoed so the tab records it.
    local script
    script="sleep $(q "$delay")"
    [ -n "$slug" ] && script="$script
if by=\$(git -C $(q "$MAIN") config --local --get $(q "plan-worktree.$slug.starting")) && kill -0 \"\$by\" 2>/dev/null; then
echo $(q "kept: $wt; its session is being started")
exit 1
fi
if ! git -C $(q "$MAIN") config --local --get $(q "plan-worktree.$slug.removing") >/dev/null; then
echo $(q "kept: $wt; $slug was resumed, or another removal of it failed, since this one was scheduled")
exit 1
fi
git -C $(q "$MAIN") config --local $(q "plan-worktree.$slug.removing") \$((\$(date +%s) + 300))"
    script="$script
if out=\$(orca worktree rm --worktree $(q "path:$wt") 2>&1); then
printf '%s\\n' \"\$out\"
echo $(q "removed: $wt")"
    while IFS= read -r b; do
        [ -n "$b" ] && script="$script
if $(delete_landed "$b"); then echo $(q "deleted: $b"); else echo $(q "$(kept_line "$b")"); fi"
    done <<EOF
$branches
EOF
    [ -n "$slug" ] && script="$script
git -C $(q "$MAIN") config --local --remove-section $(q "plan-worktree.$slug") && echo $(q "record cleared: $slug")"
    script="$script
else
printf '%s\\n' \"\$out\"
echo $(q "rm-failed: $wt; no branch was deleted and the record is kept")${slug:+
git -C $(q "$MAIN") config --local --unset $(q "plan-worktree.$slug.removing")}
fi"
    local out
    if [ -n "$slug" ]; then
        mark_removing "$slug" $((delay + 300)) ||
            finish 1 "failed: the record of $slug could not be written to $MAIN's Git config; nothing was scheduled"
    fi
    out=$(cd "$MAIN" && orca terminal create --worktree "path:$MAIN" --title "${slug:-$(basename "$wt")} cleanup" \
        --command "bash -c $(q "$script")" --json 2>&1)
    if [ "$(jget "$out" ok)" != true ]; then
        REMOVING=$slug
        finish 1 "failed: Orca did not create the cleanup terminal; nothing was scheduled. Orca said:" \
            "$(printf '%s\n' "$out" | sed 's/^/  /')"
    fi
    local lines="  path $wt"
    while IFS= read -r b; do
        [ -n "$b" ] && lines="$lines
  branch $b"
    done <<EOF
$branches
EOF
    finish 0 "scheduled: removal of $wt in ${delay}s from a terminal in $MAIN" "$lines" "  delay $delay"
}

SUB=${1:-}
[ $# -gt 0 ] && shift
case "$SUB" in
    create) cmd_create "$@" ;;
    find) cmd_find "$@" ;;
    status) cmd_status "$@" ;;
    resume) cmd_resume "$@" ;;
    remove) cmd_remove "$@" ;;
    cleanup) cmd_cleanup "$@" ;;
    *) finish 13 "refused: usage: plan-worktree.sh create|find|status|resume|remove ..." ;;
esac
