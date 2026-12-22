#!/usr/bin/env bash
# auto-review peer reviewer: runs the review on the model family opposite the
# authoring host (Claude from Codex; Codex from Claude).
#
# Adapted from peer-review.sh in the cross-agent-review-kit, written by Abe
# Awadallah together with David Pizzano (https://github.com/DPizzano). The credit
# is also in the repository's NOTICE.md. Differences from the kit, and why:
#   - The reviewer is selected from the host session instead of from an explicit
#     author flag: CODEX_SESSION_ID/CODEX_THREAD_ID mean Claude reviews, while a
#     CLAUDECODE host means Codex reviews. An unidentified host fails closed.
#   - Scope is an explicit diff FILE, not the staged tree, because auto-review
#     reviews branch ranges, working trees, PRs and paths — not just the index.
#   - Receipts bind HEAD + the sha256 of that diff file (a staged tree OID cannot
#     describe an unstaged or range scope).
#   - `verify` proves that what gets reported matches the reviewed snapshot;
#     `stamp` applies the stricter approval-only form of that proof to the
#     existing worktree-local git commit gate. The marker protocol remains the
#     gate's legacy HEAD-only record rather than becoming a second gate.
#   - With --phase-id, the review covers a whole phase of checkpoint commits. Its
#     receipt also binds the phase's base commit, the candidate commit and both
#     trees, through phase-review.py, so that a phase closes only on the candidate
#     that was reviewed.
set -euo pipefail

uuid_pattern='^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
codex_model=${AUTO_REVIEW_CODEX_MODEL:-gpt-5.6-sol}
claude_model=${AUTO_REVIEW_CLAUDE_MODEL:-opus}
review_effort=high
reviewer=${AUTO_REVIEW_REVIEWER:-auto}
blocked_exit=3
script_dir=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
skill_dir=$(CDPATH= cd -- "$script_dir/.." && pwd -P)
phase_helper=$script_dir/phase-review.py

usage() {
  cat >&2 <<'USAGE'
usage:
  peer-review.sh start  --diff-file FILE --scope LABEL --thread-file FILE --output FILE [--repo DIR] [--effort medium|high|xhigh] [--reviewer auto|codex|claude]
  peer-review.sh resume --diff-file FILE --scope LABEL --thread UUID --message-file FILE --output FILE [--repo DIR] [--effort medium|high|xhigh] [--reviewer auto|codex|claude]
  peer-review.sh verify --diff-file FILE --thread UUID [--repo DIR] [--reviewer auto|codex|claude]
  peer-review.sh stamp  --diff-file FILE --thread UUID [--repo DIR] [--reviewer auto|codex|claude]

Add --phase-id UUID to start/resume/verify for cumulative phase mode. In phase
mode start/resume replace FILE with the canonical base-to-HEAD patch generated
from Git; verify needs no --diff-file. Phase mode never supports stamp.

--repo defaults to the repository containing the current directory. Pass it
whenever the review targets a repository other than the one you are sitting in:
HEAD, the receipt store, and the coverage check all resolve against it.

exit status: 0 success, 1 failure, 3 reviewer returned CONSENSUS: BLOCKED, 64 usage
USAGE
  exit 64
}

fail() {
  printf 'auto-review peer: %s\n' "$1" >&2
  exit 1
}

# A reviewer that exits early usually says why (a usage limit, lost auth, an
# unknown model) only in its captured stdout, which is deleted on failure.
# Echo it so the host can tell "cannot run, fall back now" from a transient
# error worth one retry; without it a usage limit looks resumable and sessions
# wait for the limit to reset. Only failure messages are echoed: Codex's JSONL
# reports them as {"type":"error","message":...} and
# {"type":"turn.failed","error":{"message":...}} (observed from codex-cli
# 0.163.0 on a real usage limit), and Claude's JSON result sets is_error. The
# rest of the log can hold whole tool outputs. A line that is not JSON is
# echoed as is, since it is most likely the CLI's own error text; the echo
# keeps the last 2000 characters.
reviewer_failure_hint='if the reviewer output above shows it cannot run (usage or rate limit, auth, unavailable model), do not wait: use the host-native fallback in SKILL.md'
show_reviewer_output() {
  [[ -s $1 ]] || return 0
  local messages
  # Cap after capture rather than with `head`: the failure event comes last,
  # so the echo must keep the end of the output, not its start.
  messages=$(jq -rR '
    (fromjson? // {"type": "raw", "text": .}) as $event
    | if ($event | type) != "object" then empty
      elif $event.type == "raw" then $event.text
      elif $event.type == "error" then ($event.message // empty)
      elif $event.type == "turn.failed" then ($event.error.message // empty)
      elif $event.is_error == true then ($event.result // empty)
      else empty end
  ' "$1" 2>/dev/null | awk 'NF && !seen[$0]++') || true
  [[ -n $messages ]] || return 0
  (( ${#messages} <= 2000 )) || messages="...${messages:${#messages}-2000}"
  printf 'auto-review peer: reviewer said:\n%s\n' "$messages" >&2
}

# Every early reviewer exit ends here, so the hint cannot be left off a branch.
reviewer_failed() {
  fail "$1; $reviewer_failure_hint"
}

absolute_path() {
  if [[ $1 == /* ]]; then
    printf '%s\n' "$1"
  else
    printf '%s/%s\n' "$initial_directory" "$1"
  fi
}

current_head() {
  git rev-parse --verify HEAD 2>/dev/null || printf 'UNBORN\n'
}

hash_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    fail 'sha256sum or shasum is required to hash the review output'
  fi
}

receipt_value() {
  local key=$1 receipt=$2
  awk -F= -v key="$key" 'index($0, key "=") == 1 { print substr($0, length(key) + 2) }' "$receipt"
}

bind_thread_reviewer() {
  local binding_file temp_file existing
  [[ $thread =~ $uuid_pattern ]] || return 0
  binding_file=$rounds_dir/$thread.reviewer
  if [[ -r $binding_file ]]; then
    existing=$(<"$binding_file")
    [[ $existing == "$reviewer" ]] || fail "thread $thread is already bound to $existing, not $reviewer"
    return 0
  fi
  mkdir -p -- "$rounds_dir"
  temp_file=$(mktemp "$rounds_dir/reviewer.XXXXXX")
  printf '%s\n' "$reviewer" >"$temp_file"
  mv -- "$temp_file" "$binding_file"
}

require_value() {
  [[ $# -ge 2 && -n ${2:-} ]] || usage
}

# A report covers the review the operator is told happened, and a stamp opens
# the commit gate for what is staged. A review narrower than the STAGED change
# set would therefore let a commit carry code the peer never saw, so `verify`
# and `stamp` refuse it. The staged set is exactly what the commit gate
# enumerates (`git diff --cached -z --name-only --no-renames`), so the two check
# the same paths. Unstaged tracked edits and untracked files are ignored: in a
# shared working tree they are usually the operator's, and /commit leaves them
# alone rather than committing or moving them. Stage a path with
# `git add <path>` to bring it into coverage; an intent-to-add entry
# (`git add -N`) shows in `git diff` but is not staged and does not count. A
# stamp vouches only for what was staged when it was written, possibly nothing.
#
# The filter mirrors the commit gate's semantic boundary. This deliberately
# widens the old source-extension whitelist: a staged gate-relevant
# config/data/archive file refuses a stamp its review did not cover, because
# opening the gate while such a file was unreviewed was the more dangerous
# failure. Two things its old shared lib had already paid for, kept
# deliberately:
# NUL-delimited enumeration (a non-ASCII filename silently vanished from a
# newline-split change set), and announcing a git failure IN BAND, because the
# exit status of a process substitution is discarded. Ordinary prose, images,
# media and fonts remain exempt. Everything else is review-relevant, including
# configuration, data and archives. Markdown loaded as agent instructions is
# review-relevant by path even though ordinary markdown is exempt.
NONCODE_RE='(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS|CONTRIBUTORS|CHANGELOG|CODE_OF_CONDUCT)$|\.(md|markdown|rst|adoc|asciidoc|org|png|jpe?g|gif|webp|bmp|ico|icns|tiff?|heic|pdf|psd|mp[34]|m4a|mov|wav|aiff|avi|webm|ttf|otf|woff2?|eot)$'
AGENTDOC_RE='(^|/)(CLAUDE|AGENTS|SKILL)\.(md|markdown)$|(^|/)(\.claude|\.agents|agents|skills|commands|prompts)/.*\.(md|markdown)$'
CHANGE_SET_ERR='/!change-set-unreadable'

is_review_relevant() {
  local path=$1
  if ! printf '%s' "$path" | grep -qiE "$NONCODE_RE"; then
    return 0
  fi
  local grep_status
  if printf '%s' "$path" | grep -qiE "$AGENTDOC_RE"; then
    return 0
  else
    grep_status=$?
    (( grep_status == 1 )) && return 1
    fail "the agent-document change-set filter could not be run (grep exited $grep_status); refusing to guess whether $path requires review"
  fi
}

change_set() {
  local dir=$1 rc=0
  # Staged paths only, read exactly as the commit gate reads them. Disable
  # rename detection so a code-to-prose rename contributes both the gated source
  # and the exempt destination, exactly as the commit gate does.
  git -C "$dir" diff --cached -z --name-only --no-renames 2>/dev/null || rc=1
  (( rc == 0 )) || printf '%s\0' "$CHANGE_SET_ERR"
  return "$rc"
}

assert_scope_covers_change_set() {
  local f
  local -a changed=()
  local -a uncovered=()
  local -a reviewed=()

  while IFS= read -r -d '' f; do
    if [[ $f == "$CHANGE_SET_ERR" ]]; then
      fail 'the staged change set could not be read; refusing to verify coverage on an unknown change set'
    fi
    [[ -n $f ]] || continue
    is_review_relevant "$f" || continue
    changed+=("$f")
  done < <(change_set "$project_root")

  (( ${#changed[@]} )) || return 0

  # The reviewed path set comes from git's OWN patch parser, which understands
  # hunk boundaries. Scanning for `^+++ b/` does not: a reviewed diff can itself
  # contain a diff (a patch fixture, a doc quoting diff output), and an added
  # line reading `++ b/x` renders as `+++ b/x`, indistinguishable from a real
  # file header to any line-at-a-time scan. `git apply --numstat` consumes such a
  # line as hunk content, which is the whole difference between counting a file
  # as reviewed and being told it was.
  #
  # -z record: "added\tdeleted\tpath". For a rename the path field is empty and
  # the old and new paths follow as their own records.
  local numstat_file parse_status=0 field path
  local -a fields=()
  local -i i=0
  numstat_file=$(mktemp)
  git apply --numstat -z <"$diff_file" >"$numstat_file" 2>/dev/null || parse_status=1
  if (( parse_status != 0 )); then
    rm -f -- "$numstat_file"
    fail "the reviewed diff could not be parsed by git apply --numstat; refusing to verify coverage against an unreadable patch: $diff_file"
  fi
  while IFS= read -r -d '' field; do
    fields+=("$field")
  done <"$numstat_file"
  rm -f -- "$numstat_file"
  while (( i < ${#fields[@]} )); do
    path=${fields[i]#*$'\t'}
    path=${path#*$'\t'}
    if [[ -z $path ]]; then
      # rename: the next two records are the old and new paths, both of which are
      # in the change set and both of which the patch genuinely shows.
      (( i + 2 < ${#fields[@]} )) || break
      reviewed+=("${fields[i+1]}" "${fields[i+2]}")
      i=$(( i + 3 ))
      continue
    fi
    reviewed+=("$path")
    i=$(( i + 1 ))
  done

  for f in "${changed[@]}"; do
    local covered=0 r
    for r in ${reviewed[@]+"${reviewed[@]}"}; do
      if [[ $r == "$f" ]]; then covered=1; break; fi
    done
    (( covered )) && continue
    case " ${uncovered[*]:-} " in
      *" $f "*) ;;
      *) uncovered+=("$f") ;;
    esac
  done
  (( ${#uncovered[@]} )) || return 0
  {
    printf 'auto-review peer: the reviewed diff does not cover every gate-relevant staged file in this repository.\n'
    printf 'Reporting or stamping now would present this review as covering code the reviewer never read (or equivalent configuration/data).\n'
    printf 'Uncovered (%d):\n' "${#uncovered[@]}"
    printf '  %s\n' "${uncovered[@]:0:10}"
    (( ${#uncovered[@]} > 10 )) && printf '  ... and %d more\n' $(( ${#uncovered[@]} - 10 ))
    printf 'Review the staged change set (`git diff --cached --binary`) so it covers them,\n'
    printf 'or unstage the ones that do not belong in this commit.\n'
    printf 'Only staged paths count: stage with `git add <path>`; an intent-to-add entry (`git add -N`) is not staged.\n'
    printf 'Unstaged and untracked files are ignored.\n'
  } >&2
  exit 1
}

write_round_receipt() {
  local output_sha256 temp_file

  output_sha256=$(hash_file "$output")
  if [[ -n $phase_id ]]; then
    receipt_file=$rounds_dir/$phase_id-$phase_attempt_id.phase-receipt.json
    mkdir -p -- "$rounds_dir"
    temp_file=$(mktemp "$rounds_dir/phase-receipt.XXXXXX")
    trap 'rm -f -- "$temp_file"' EXIT
    jq -n \
      --arg phase_id "$phase_id" \
      --arg attempt_id "$phase_attempt_id" \
      --arg worktree "$phase_worktree" \
      --arg git_dir "$phase_git_dir" \
      --arg plan "$phase_plan" \
      --arg shard "$phase_shard" \
      --arg base_commit "$phase_base_commit" \
      --arg base_tree "$phase_base_tree" \
      --arg candidate_head "$head_oid" \
      --arg candidate_tree "$phase_candidate_tree" \
      --arg patch_sha256 "$diff_sha256" \
      --arg reviewer "$reviewer" \
      --arg model "$review_model" \
      --arg effort "$review_effort" \
      --arg thread "$thread" \
      --arg review_output_sha256 "$output_sha256" \
      --arg consensus "$last_line" \
      '{version:2,mode:"phase",phase_id:$phase_id,attempt_id:$attempt_id,
        worktree:$worktree,git_dir:$git_dir,plan:$plan,shard:$shard,
        base_commit:$base_commit,base_tree:$base_tree,
        candidate_head:$candidate_head,candidate_tree:$candidate_tree,
        patch_sha256:$patch_sha256,reviewer:$reviewer,model:$model,
        effort:$effort,thread:$thread,review_output_sha256:$review_output_sha256,
        consensus:$consensus}' >"$temp_file"
    mv -- "$temp_file" "$receipt_file"
    trap - EXIT
    printf 'Phase review receipt: %s\n' "$receipt_file" >&2
    return
  fi
  receipt_file=$rounds_dir/$thread-$head_oid-$diff_sha256-$output_sha256.receipt
  mkdir -p -- "$rounds_dir"
  temp_file=$(mktemp "$rounds_dir/receipt.XXXXXX")
  trap 'rm -f -- "$temp_file"' EXIT
  {
    printf 'version=1\n'
    printf 'head=%s\n' "$head_oid"
    printf 'scope=%s\n' "$scope"
    printf 'diff_sha256=%s\n' "$diff_sha256"
    printf 'reviewer=%s\n' "$reviewer"
    printf 'model=%s\n' "$review_model"
    printf 'effort=%s\n' "$review_effort"
    printf 'thread=%s\n' "$thread"
    printf 'review_output_sha256=%s\n' "$output_sha256"
    printf 'consensus=%s\n' "$last_line"
  } >"$temp_file"
  mv -- "$temp_file" "$receipt_file"
  trap - EXIT
  printf 'Review receipt: %s\n' "$receipt_file" >&2
}

[[ $# -ge 1 ]] || usage
command_name=$1
shift

thread=
thread_file=
message_file=
diff_file=
scope=
output=
repo_arg=
phase_id=
receipt_file=

while [[ $# -gt 0 ]]; do
  case $1 in
    --thread) require_value "$@"; thread=$2; shift 2 ;;
    --thread-file) require_value "$@"; thread_file=$2; shift 2 ;;
    --message-file) require_value "$@"; message_file=$2; shift 2 ;;
    --diff-file) require_value "$@"; diff_file=$2; shift 2 ;;
    --scope) require_value "$@"; scope=$2; shift 2 ;;
    --output) require_value "$@"; output=$2; shift 2 ;;
    --effort) require_value "$@"; review_effort=$2; shift 2 ;;
    --reviewer) require_value "$@"; reviewer=$2; shift 2 ;;
    --repo) require_value "$@"; repo_arg=$2; shift 2 ;;
    --phase-id) require_value "$@"; phase_id=$2; shift 2 ;;
    *) usage ;;
  esac
done

case $command_name in
  start|resume|verify|stamp) ;;
  *) usage ;;
esac
if [[ -z $phase_id || $command_name == start || $command_name == resume ]]; then
  [[ -n $diff_file ]] || usage
fi
[[ -z $phase_id || $phase_id =~ $uuid_pattern ]] || fail "phase mode requires a valid phase ID"
[[ -z $phase_id || $command_name != stamp ]] || fail "phase mode never stamps the ordinary HEAD marker"
case $review_effort in
  medium|high|xhigh) ;;
  *) fail "unsupported effort: $review_effort (medium, high, xhigh)" ;;
esac
case $reviewer in
  auto)
    if [[ ( -n ${CODEX_SESSION_ID:-} || -n ${CODEX_THREAD_ID:-} ) && -n ${CLAUDECODE:-} ]]; then
      fail 'both Codex and Claude host signals are present; pass --reviewer codex|claude explicitly'
    elif [[ -n ${CODEX_SESSION_ID:-} || -n ${CODEX_THREAD_ID:-} ]]; then
      reviewer=claude
    elif [[ -n ${CLAUDECODE:-} ]]; then
      reviewer=codex
    else
      fail 'cannot identify the authoring host; pass --reviewer codex|claude explicitly'
    fi
    ;;
  codex|claude) ;;
  *) fail "unsupported reviewer: $reviewer (auto, codex, claude)" ;;
esac
if [[ $reviewer == codex ]]; then
  review_model=$codex_model
  author_name='Claude Code'
  context_access='You may read any file in the repository and run read-only git commands for context (callers, tests, configuration, history).'
else
  review_model=$claude_model
  author_name='Codex'
  context_access='Use the Read, Glob, and Grep tools to inspect repository files for context (callers, tests, and configuration). Bash is intentionally unavailable in this read-only review.'
fi

initial_directory=$PWD
[[ -n $diff_file ]] && diff_file=$(absolute_path "$diff_file")
[[ -n $output ]] && output=$(absolute_path "$output")
[[ -n $thread_file ]] && thread_file=$(absolute_path "$thread_file")
[[ -n $message_file ]] && message_file=$(absolute_path "$message_file")
if [[ -z $phase_id ]]; then
  [[ -s $diff_file ]] || fail "diff file is missing or empty: $diff_file"
fi

# The reviewed repository is explicit when --repo is given, because a session
# rooted in repo A can review repo B; deriving it from the cwd would bind the
# receipt, HEAD and coverage check to the wrong repository entirely.
if [[ -n $repo_arg ]]; then
  repo_arg=$(absolute_path "$repo_arg")
  [[ -d $repo_arg ]] || fail "--repo is not a directory: $repo_arg"
  project_root=$(git -C "$repo_arg" rev-parse --show-toplevel 2>/dev/null) || fail "--repo is not inside a Git repository: $repo_arg"
else
  project_root=$(git rev-parse --show-toplevel 2>/dev/null) || fail 'run from inside a Git repository (or pass --repo DIR)'
fi
cd -- "$project_root"

head_oid=$(current_head)
rounds_dir=$(git rev-parse --absolute-git-dir)/auto-review/rounds

if [[ -n $phase_id && $command_name == verify ]]; then
  command -v jq >/dev/null 2>&1 || fail 'jq is required to verify phase review evidence'
  [[ $thread =~ $uuid_pattern ]] || fail "verify requires the reviewer thread UUID"
  [[ -r $phase_helper ]] || fail "phase review helper is unavailable: $phase_helper"
  phase_verify=$(python3 "$phase_helper" --repo "$project_root" review-verify \
    --phase-id "$phase_id" --thread "$thread" --reviewer "$reviewer") || \
    fail "phase receipt verification failed"
  printf 'Verified phase %s at HEAD %s without writing the ordinary review marker.\n' "$phase_id" "$head_oid"
  jq -r '.consensus' <<<"$phase_verify"
  exit 0
fi

diff_sha256=
[[ -z $phase_id ]] && diff_sha256=$(hash_file "$diff_file")

# `verify` is the pre-report snapshot check. `stamp` adds an approval-only
# attestation for the existing commit gate. The reviewer runs for minutes; an
# editor save or a background commit in that window would leave the report
# covering bytes the peer never read.
if [[ $command_name == verify || $command_name == stamp ]]; then
  [[ $thread =~ $uuid_pattern ]] || fail "$command_name requires the reviewer thread UUID"
  assert_scope_covers_change_set
  shopt -s nullglob
  matches=("$rounds_dir/$thread-$head_oid-$diff_sha256-"*.receipt)
  shopt -u nullglob
  if (( ${#matches[@]} == 0 )); then
    fail "no review receipt covers this snapshot (thread $thread, HEAD $head_oid, diff $diff_sha256); HEAD or the change set moved since the review — re-run the review before reporting"
  fi
  # A BLOCKED round leaves a receipt so the thread stays resumable, but it is not
  # a review: accepting it here would let the pre-report check pass on a change
  # the reviewer could never inspect.
  matching_reviewer=0
  for candidate in "${matches[@]}"; do
    receipt_output_sha256=$(receipt_value review_output_sha256 "$candidate")
    if [[ $(receipt_value version "$candidate") != 1 ||
          $(receipt_value head "$candidate") != "$head_oid" ||
          $(receipt_value diff_sha256 "$candidate") != "$diff_sha256" ||
          $(receipt_value thread "$candidate") != "$thread" ||
          -z $receipt_output_sha256 ||
          ${candidate##*/} != "$thread-$head_oid-$diff_sha256-$receipt_output_sha256.receipt" ]]; then
      fail "receipt metadata does not match its snapshot binding: $candidate"
    fi
    [[ $(receipt_value reviewer "$candidate") == "$reviewer" ]] || continue
    matching_reviewer=1
    consensus=$(receipt_value consensus "$candidate")
    case $consensus in
      'CONSENSUS: APPROVED')
        if [[ $command_name == stamp ]]; then
          # Re-read both moving inputs immediately before installing the marker.
          # This does not make the marker content-bound or prevent later edits;
          # it only refuses a snapshot that moved during this invocation.
          [[ $(current_head) == "$head_oid" ]] || fail 'HEAD moved while the approved review stamp was being validated; re-run the review'
          [[ $(hash_file "$diff_file") == "$diff_sha256" ]] || fail 'the reviewed diff moved while the approved review stamp was being validated; re-run the review'
          marker_head=$head_oid
          [[ $marker_head == UNBORN ]] && marker_head=none
          gitdir=$(git rev-parse --absolute-git-dir)
          marker=$gitdir/claude-code-review-head
          marker_temp=$(mktemp "$gitdir/claude-code-review-head.XXXXXX") || fail "cannot create a temporary review stamp in $gitdir"
          trap 'rm -f -- "$marker_temp"' EXIT
          printf '%s' "$marker_head" >"$marker_temp" || fail "cannot write the temporary review stamp in $gitdir"
          mv -- "$marker_temp" "$marker" || fail "cannot install the review stamp at $marker"
          trap - EXIT
          printf 'Stamped: %s records approved review %s for HEAD %s.\n' "$marker" "$candidate" "$marker_head"
          exit 0
        fi
        printf 'Verified: %s covers HEAD %s and the current change set.\n' "$candidate" "$head_oid"
        printf '%s\n' "$consensus"
        exit 0
        ;;
      'CONSENSUS: CHANGES_REQUESTED')
        if [[ $command_name == verify ]]; then
          printf 'Verified: %s covers HEAD %s and the current change set.\n' "$candidate" "$head_oid"
          printf '%s\n' "$consensus"
          exit 0
        fi
        ;;
    esac
  done
  (( matching_reviewer )) || fail "the receipt for thread $thread belongs to a different reviewer; refusing a cross-family thread mismatch"
  if [[ $command_name == stamp ]]; then
    fail "this snapshot has no APPROVED receipt for thread $thread; refusing to stamp a review that has not converged"
  fi
  fail "this snapshot is covered only by BLOCKED receipts (thread $thread); the reviewer could not inspect it, so there is nothing to report — clear the blocker and resume the review"
fi

[[ -n $output && -n $scope ]] || usage
[[ -d ${output%/*} ]] || fail "output parent does not exist: ${output%/*}"

# A UUID does not identify its provider. Bind every continuation to the reviewer
# that opened the thread, or a changed host environment can hand a Claude UUID
# to Codex (or vice versa) and mislabel the next receipt.
if [[ $command_name == resume ]]; then
  thread_reviewer=
  reviewer_binding=$rounds_dir/$thread.reviewer
  if [[ -r $reviewer_binding ]]; then
    thread_reviewer=$(<"$reviewer_binding")
  else
    # Backward compatibility for threads opened before reviewer bindings were
    # introduced: successful rounds still identify the peer in their receipt.
    shopt -s nullglob
    thread_receipts=("$rounds_dir/$thread-"*.receipt)
    shopt -u nullglob
    (( ${#thread_receipts[@]} )) || fail "no binding or receipt identifies the reviewer for thread $thread; refusing an unbound resume"
    for candidate in "${thread_receipts[@]}"; do
      candidate_reviewer=$(receipt_value reviewer "$candidate")
      [[ -n $candidate_reviewer ]] || fail "receipt does not identify its reviewer: $candidate"
      if [[ -z $thread_reviewer ]]; then
        thread_reviewer=$candidate_reviewer
      elif [[ $thread_reviewer != "$candidate_reviewer" ]]; then
        fail "thread $thread has receipts from multiple reviewers; refusing an ambiguous resume"
      fi
    done
  fi
  case $thread_reviewer in codex|claude) ;; *) fail "thread $thread has an invalid reviewer binding: $thread_reviewer" ;; esac
  [[ $thread_reviewer == "$reviewer" ]] || fail "thread $thread belongs to $thread_reviewer, but this host selected $reviewer; resume from the original host or pass the matching --reviewer"
  bind_thread_reviewer
fi

contract=$skill_dir/references/review-contract.md
[[ -r $contract ]] || fail "missing review contract: $contract"

# A missing peer CLI is a machine capability failure, not a review result. Route
# it to the skill's host-native fan-out rather than silently reviewing with the
# authoring model in this launcher.
command -v jq >/dev/null 2>&1 || fail 'jq is unavailable and is required to capture the peer review thread ID; fall back to the host-native fan-out review'
if [[ $reviewer == codex ]]; then
  command -v codex >/dev/null 2>&1 || fail 'Codex CLI is unavailable; fall back to the host-native fan-out review'
else
  command -v claude >/dev/null 2>&1 || fail 'Claude CLI is unavailable; fall back to the host-native fan-out review'
fi
printf 'auto-review peer: host selected %s (%s) as the reviewer\n' "$reviewer" "$review_model" >&2

if [[ -n $phase_id ]]; then
  [[ -r $phase_helper ]] || fail "phase review helper is unavailable: $phase_helper"
  phase_start_json=$(python3 "$phase_helper" --repo "$project_root" review-start \
    --phase-id "$phase_id" --reviewer "$reviewer" --patch-file "$diff_file") || \
    fail "phase review attempt could not start"
  phase_attempt_id=$(jq -r '.attempt.attempt_id' <<<"$phase_start_json")
  phase_worktree=$(jq -r '.phase.worktree.path' <<<"$phase_start_json")
  phase_git_dir=$(jq -r '.phase.worktree.git_dir' <<<"$phase_start_json")
  phase_plan=$(jq -r '.phase.plan.id' <<<"$phase_start_json")
  phase_shard=$(jq -r '.phase.plan.shard' <<<"$phase_start_json")
  phase_base_commit=$(jq -r '.phase.base.commit' <<<"$phase_start_json")
  phase_base_tree=$(jq -r '.phase.base.tree' <<<"$phase_start_json")
  phase_candidate_tree=$(jq -r '.attempt.candidate.tree' <<<"$phase_start_json")
  diff_file=$(jq -r '.patch_file' <<<"$phase_start_json")
  diff_sha256=$(hash_file "$diff_file")
  [[ $diff_sha256 == "$(jq -r '.patch_sha256' <<<"$phase_start_json")" ]] || \
    fail "generated phase patch changed before reviewer launch"
  [[ $head_oid == "$(jq -r '.attempt.candidate.commit' <<<"$phase_start_json")" ]] || \
    fail "phase candidate HEAD changed before reviewer launch"
fi

runtime_reality=$project_root/docs/claude-references/runtime-reality.md
if [[ -r $runtime_reality ]]; then
  reality_clause="Read the runtime-reality reference at ${runtime_reality}; it is not an exhaustive list of runtime constraints."
else
  reality_clause="This repository has no runtime-reality fact sheet."
fi

# auto-review.docs: folders of documentation the reviewer may read, one per
# value. --type=path expands a leading ~; a relative one counts from the
# repository root, the current directory here.
docs_dirs=()
docs_list=
while IFS= read -r -d '' docs_dir; do
  if [[ ! -d $docs_dir ]]; then
    printf 'auto-review peer: auto-review.docs names a folder that does not exist: %s; reviewing without it\n' "$docs_dir" >&2
    continue
  fi
  docs_dirs+=("$docs_dir")
  docs_list+="${docs_list:+; }$docs_dir"
done < <(git config --type=path --null --get-all auto-review.docs)
if (( ${#docs_dirs[@]} )); then
  docs_clause="The offline documentation folders are: ${docs_list}. They may cover only some APIs, so a missing entry does not prove that an API is absent."
else
  docs_clause="No offline documentation folder is configured."
fi

common="Repository root: ${project_root}. HEAD: ${head_oid}. Review scope: ${scope}.
The exact diff under review is the file ${diff_file} — read it first. ${context_access} The diff file is the authoritative change set.
${reality_clause}
Establish or refute reachability using current source evidence, verified platform documentation, or observed behavior; cite the evidence and its limits. A fact sheet is not required for an evidence-backed verdict. Report correctness or security findings only when a supported trigger, meaningful incorrect behavior, and a gap in existing handling are established. Higher effort does not lower this evidence threshold.
Any claim about how a framework or vendor API behaves — used to flag a finding or to refute one — must be verified in this session against documentation you can reach, or against this repository's own working usage of that API. ${docs_clause} For an Apple API, also query Xcode's documentation search (the deferred MCP tool mcp__xcode__DocumentationSearch) when it is available to you, as an equal source; it returns ranked excerpts and cannot prove an API is absent. A behavior claim you cannot verify is tagged [unverified] and cannot by itself carry or refute a finding.
Remain read-only: do not edit files, stage, commit, or change repository configuration. End your response with the required consensus marker as the last non-empty line."

if [[ $command_name == start ]]; then
  [[ -n $thread_file ]] || usage
  [[ -d ${thread_file%/*} ]] || fail "thread-file parent does not exist: ${thread_file%/*}"
  prompt="Read ${contract} completely and follow it as the binding review protocol. The implementation author is ${author_name}. This is round 1, the only discovery round.
${common}"
else
  [[ $thread =~ $uuid_pattern ]] || fail 'resume requires a valid UUID thread ID'
  [[ -r $message_file ]] || fail "cannot read author response: $message_file"
  prompt="Continue the review under ${contract}. The author has revised the change; re-read the diff file and adjudicate every prior P0-P2 finding as RESOLVED, WITHDRAWN, or STILL OPEN with evidence. Report a new issue only when it is a REPAIR-INTRODUCED P0, P1, or P2.
${common}

AUTHOR RESPONSE
$(<"$message_file")"
fi

# The read-only sandbox does not reach MCP tools, and Xcode's `xcode` server
# also exposes file-writing and build tools (XcodeWrite, XcodeRM, BuildProject).
# Expose only its read-only documentation search, which the API-behavior
# grounding rule tells the reviewer to use; without this the reviewer could
# edit the tree it is reviewing. Pass the override only when the server is
# configured: on a machine without it, the override alone defines a server with
# no transport and codex refuses to load its config ("invalid transport").
codex_xcode_args=()
if [[ $reviewer == codex ]] && codex mcp get xcode >/dev/null 2>&1; then
  codex_xcode_args=(-c 'mcp_servers.xcode.enabled_tools=["DocumentationSearch"]')
fi

reviewer_status=0
if [[ $reviewer == codex ]]; then
  if [[ $command_name == start ]]; then
    event_file=$(mktemp)
    trap 'rm -f -- "$event_file"' EXIT
    codex exec \
      -C "$project_root" \
      -m "$codex_model" \
      -c "model_reasoning_effort=\"$review_effort\"" \
      ${codex_xcode_args[@]+"${codex_xcode_args[@]}"} \
      --sandbox read-only \
      --json \
      -o "$output" \
      "$prompt" </dev/null >"$event_file" || reviewer_status=$?
    # Parse line by line and skip non-JSON lines: under set -e a whole-file
    # parse would exit on the CLI's plain-text error before it is echoed.
    thread=$(jq -nrR 'first(inputs | fromjson? | objects | select(.type == "thread.started") | .thread_id) // empty' "$event_file")
    bind_thread_reviewer
    (( reviewer_status == 0 )) || show_reviewer_output "$event_file"
    rm -f -- "$event_file"
    trap - EXIT
    if (( reviewer_status != 0 )); then
      if [[ $thread =~ $uuid_pattern ]]; then
        printf '%s\n' "$thread" >"$thread_file"
        reviewer_failed "Codex reviewer exited with status $reviewer_status before consensus; thread $thread remains resumable"
      fi
      reviewer_failed "Codex reviewer exited with status $reviewer_status before creating a resumable thread"
    fi
  else
    # `codex exec resume` accepts neither -C nor --sandbox (verified against
    # codex-cli 0.147.0 --help); the cd above sets the working root, and the
    # sandbox has to be reached through config.
    event_file=$(mktemp)
    trap 'rm -f -- "$event_file"' EXIT
    codex exec resume "$thread" \
      -m "$codex_model" \
      -c "model_reasoning_effort=\"$review_effort\"" \
      -c 'sandbox_mode="read-only"' \
      ${codex_xcode_args[@]+"${codex_xcode_args[@]}"} \
      --json \
      -o "$output" \
      "$prompt" </dev/null >"$event_file" || reviewer_status=$?
    (( reviewer_status == 0 )) || show_reviewer_output "$event_file"
    rm -f -- "$event_file"
    trap - EXIT
    (( reviewer_status == 0 )) || reviewer_failed "Codex reviewer exited with status $reviewer_status before consensus; thread $thread remains resumable"
  fi
else
  # Restricted mode confines file reads to the repo and explicit add-dir roots;
  # --tools removes Bash and every write-capable built-in (unlike --allowedTools,
  # which only suppresses prompts). Safe mode
  # prevents the nested reviewer from loading the author's hooks, skills, MCPs,
  # memory, or instruction files implicitly.
  claude_args=(
    --output-format json
    --model "$claude_model"
    --effort "$review_effort"
    --restricted
    --safe-mode
    --tools 'Read,Glob,Grep'
    --allowedTools 'Read,Glob,Grep'
    --disallowedTools 'mcp__*'
    --add-dir "$skill_dir"
    --add-dir "${diff_file%/*}"
  )
  for docs_dir in ${docs_dirs[@]+"${docs_dirs[@]}"}; do
    claude_args+=(--add-dir "$docs_dir")
  done
  [[ $command_name == resume ]] && claude_args+=(--resume "$thread")

  event_file=$(mktemp)
  trap 'rm -f -- "$event_file"' EXIT
  # Keep the prompt immediately after -p. --add-dir is variadic, so a prompt at
  # the end is consumed as another directory and Claude reports no input.
  env -u CLAUDECODE claude -p "$prompt" "${claude_args[@]}" </dev/null >"$event_file" || reviewer_status=$?
  [[ $command_name == start ]] && thread=$(jq -r '.session_id // empty' "$event_file" 2>/dev/null || true)
  [[ $command_name == start ]] && bind_thread_reviewer
  if (( reviewer_status != 0 )); then
    show_reviewer_output "$event_file"
    rm -f -- "$event_file"
    trap - EXIT
    if [[ $command_name == start && $thread =~ $uuid_pattern ]]; then
      printf '%s\n' "$thread" >"$thread_file"
      reviewer_failed "Claude reviewer exited with status $reviewer_status before consensus; thread $thread remains resumable"
    elif [[ $command_name == resume ]]; then
      reviewer_failed "Claude reviewer exited with status $reviewer_status before consensus; thread $thread remains resumable"
    fi
    reviewer_failed "Claude reviewer exited with status $reviewer_status before creating a resumable thread"
  fi
  jq -r '.result // empty' "$event_file" >"$output"
  rm -f -- "$event_file"
  trap - EXIT
fi

if [[ $command_name == start ]]; then
  [[ $thread =~ $uuid_pattern ]] || fail "$reviewer did not return a valid review thread ID"
  printf '%s\n' "$thread" >"$thread_file"
fi

[[ -s $output ]] || fail 'reviewer returned no final response'
last_line=$(awk 'NF { line=$0 } END { sub(/\r$/, "", line); print line }' "$output")
case $last_line in
  'CONSENSUS: APPROVED'|'CONSENSUS: CHANGES_REQUESTED'|'CONSENSUS: BLOCKED') ;;
  *) fail 'reviewer response does not end with a valid consensus marker' ;;
esac
if [[ -n $phase_id && $(hash_file "$diff_file") != "$diff_sha256" ]]; then
  fail 'generated phase patch changed while the reviewer was running; result was not recorded'
fi
write_round_receipt
if [[ -n $phase_id ]]; then
  python3 "$phase_helper" --repo "$project_root" review-complete \
    --phase-id "$phase_id" --attempt-id "$phase_attempt_id" \
    --receipt "$receipt_file" --output "$output" --patch-file "$diff_file" >/dev/null || \
    fail "phase review result lost ownership or failed exact receipt validation"
fi
cat -- "$output"

# BLOCKED means the reviewer could not inspect the evidence the review needs, so
# no review actually happened. Exiting non-zero keeps it from flowing into
# ReportFindings, which would then report a review that never ran. The receipt
# is still written: the thread stays resumable, and the receipt records the
# BLOCKED consensus so `verify` reports it too.
if [[ $last_line == 'CONSENSUS: BLOCKED' ]]; then
  printf 'auto-review peer: reviewer returned BLOCKED — escalate to the operator; do NOT call ReportFindings on this round.\n' >&2
  exit "$blocked_exit"
fi
