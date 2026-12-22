#!/usr/bin/env bash
# Hermetic self-test for peer-review.sh. Builds a throwaway repository and fake
# `codex` and `claude` binaries, then exercises every gate-critical path: host
# routing, consensus handling, receipt contents, effort propagation, snapshot
# verification, and failure modes. Runs no real model.
#
# Run after changing peer-review.sh. Adapted from gate-selftest.sh in the
# cross-agent-review-kit, written by Abe Awadallah together with David Pizzano
# (https://github.com/DPizzano); the GNU-only `sed -i` it used is avoided here
# because macOS ships BSD sed.
set -euo pipefail

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
launcher=$script_dir/peer-review.sh
[[ -x $launcher ]] || { printf 'self-test: %s is not executable\n' "$launcher" >&2; exit 1; }

test_root=$(mktemp -d)
trap 'rm -rf -- "$test_root"' EXIT
real_claude=$(command -v claude || true)
# The caller's own Git settings, such as auto-review.docs, must not decide a
# result.
export GIT_CONFIG_GLOBAL=$test_root/gitconfig GIT_CONFIG_SYSTEM=/dev/null

pass_count=0

fail() {
  printf 'auto-review self-test FAILED: %s\n' "$1" >&2
  exit 1
}

ok() {
  pass_count=$((pass_count + 1))
  printf '  ok — %s\n' "$1"
}

# Runs the launcher and asserts its exit status.
expect_status() {
  local label=$1 expected=$2
  shift 2
  local status=0
  "$@" >"$test_root/last-stdout" 2>"$test_root/last-stderr" || status=$?
  (( status == expected )) || fail "$label: expected exit $expected, got $status
--- stderr ---
$(cat "$test_root/last-stderr")"
  ok "$label"
}

expect_stderr() {
  local label=$1 needle=$2
  grep -Fq -- "$needle" "$test_root/last-stderr" || fail "$label: stderr did not contain '$needle'
--- stderr ---
$(cat "$test_root/last-stderr")"
  ok "$label"
}

receipt_field() {
  awk -F= -v key="$1" 'index($0, key "=") == 1 { print substr($0, length(key) + 2) }' "$2"
}

only_receipt() {
  local matches=("$repo/.git/auto-review/rounds"/*.receipt)
  (( ${#matches[@]} == 1 )) || fail "expected exactly one receipt, found ${#matches[@]}"
  printf '%s\n' "${matches[0]}"
}

# --- fake codex -------------------------------------------------------------
# Writes the scripted final message to the -o path and, under --json, emits the
# thread.started event the launcher parses with jq. FAKE_CODEX_MARKER picks the
# consensus line; FAKE_CODEX_ARGS records the argv for the assertions below.
bin_dir=$test_root/bin
mkdir -p "$bin_dir"
cat >"$bin_dir/codex" <<'FAKE'
#!/usr/bin/env bash
set -euo pipefail
# `codex mcp get xcode` probes for Xcode's MCP server; FAKE_CODEX_HAS_XCODE=0
# simulates a machine without it. Not logged, so argv assertions see only runs.
if [[ ${1:-} == mcp && ${2:-} == get ]]; then
  [[ ${3:-} == xcode && ${FAKE_CODEX_HAS_XCODE:-1} == 1 ]]
  exit
fi
printf '%s\n' "$*" >>"$FAKE_CODEX_ARGS"
output=
want_json=0
while [[ $# -gt 0 ]]; do
  case $1 in
    -o|--output-last-message) output=$2; shift 2 ;;
    --json) want_json=1; shift ;;
    *) shift ;;
  esac
done
[[ -n $output ]] || { printf 'fake codex: no -o given\n' >&2; exit 90; }
if [[ -n ${FAKE_CODEX_MUTATE_FILE:-} ]]; then
  printf '\nmutated while reviewer was running\n' >>"$FAKE_CODEX_MUTATE_FILE"
fi
# FAKE_CODEX_FAIL_EVENT simulates a reviewer that starts a thread and then
# exits on a usage limit, reporting why only on stdout.
if [[ -n ${FAKE_CODEX_FAIL_EVENT:-} ]]; then
  if (( want_json )); then
    printf '{"type":"thread.started","thread_id":"%s"}\n' "${FAKE_CODEX_THREAD:-11111111-2222-4333-8444-555555555555}"
  fi
  [[ -z ${FAKE_CODEX_FAIL_NOISE:-} ]] || printf '%s\n' "$FAKE_CODEX_FAIL_NOISE"
  if [[ -n ${FAKE_CODEX_FAIL_RAW_LINES:-} ]]; then
    for ((line = 0; line < FAKE_CODEX_FAIL_RAW_LINES; line++)); do
      printf 'progress line %d\n' "$line"
    done
  fi
  # Structured events are a --json feature; without it the fake reports only a
  # generic line, so a resume that drops --json loses the reason.
  if (( want_json )); then
    printf '%s\n' "$FAKE_CODEX_FAIL_EVENT"
  else
    printf 'error: turn failed\n'
  fi
  exit 1
fi
{
  printf 'Fake review body.\n\n'
  printf '%s\n' "${FAKE_CODEX_MARKER:-CONSENSUS: APPROVED}"
} >"$output"
if (( want_json )); then
  printf '{"type":"thread.started","thread_id":"%s"}\n' "${FAKE_CODEX_THREAD:-11111111-2222-4333-8444-555555555555}"
fi
FAKE
chmod +x "$bin_dir/codex"

cat >"$bin_dir/claude" <<'FAKE'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >>"$FAKE_CLAUDE_ARGS"
[[ -z ${CLAUDECODE:-} ]] || { printf 'fake claude: CLAUDECODE was not scrubbed\n' >&2; exit 91; }
[[ ${1:-} == -p ]] || { printf 'fake claude: prompt mode must be first\n' >&2; exit 92; }
shift
[[ -n ${1:-} && $1 != --* ]] || { printf 'fake claude: prompt must immediately follow -p\n' >&2; exit 93; }
shift
while [[ $# -gt 0 ]]; do
  case $1 in
    --output-format) [[ ${2:-} == json ]] || exit 94; shift 2 ;;
    --model) [[ -n ${2:-} ]] || exit 95; shift 2 ;;
    --effort)
      case ${2:-} in medium|high|xhigh) ;; *) exit 96 ;; esac
      shift 2
      ;;
    --restricted|--safe-mode) shift ;;
    --tools|--allowedTools) [[ ${2:-} == 'Read,Glob,Grep' ]] || exit 97; shift 2 ;;
    --disallowedTools) [[ ${2:-} == 'mcp__*' ]] || exit 98; shift 2 ;;
    --add-dir) [[ -d ${2:-} ]] || exit 99; shift 2 ;;
    --resume) [[ ${2:-} =~ ^[0-9a-fA-F-]{36}$ ]] || exit 100; shift 2 ;;
    *) printf 'fake claude: unknown argument: %s\n' "$1" >&2; exit 101 ;;
  esac
done
jq -n \
  --arg session_id "${FAKE_CLAUDE_THREAD:-aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee}" \
  --arg result "Fake Claude review body.

${FAKE_CLAUDE_MARKER:-CONSENSUS: APPROVED}" \
  '{type:"result", session_id:$session_id, result:$result}'
FAKE
chmod +x "$bin_dir/claude"

export PATH=$bin_dir:$PATH
export FAKE_CODEX_ARGS=$test_root/codex-args
export FAKE_CLAUDE_ARGS=$test_root/claude-args
export AUTO_REVIEW_REVIEWER=codex
: >"$FAKE_CODEX_ARGS"
: >"$FAKE_CLAUDE_ARGS"

command -v jq >/dev/null 2>&1 || fail 'jq is required to run this self-test'
if [[ -n $real_claude ]]; then
  claude_help=$($real_claude --help 2>/dev/null)
  for flag in --effort --restricted --safe-mode --tools --allowedTools --disallowedTools --add-dir --resume; do
    grep -Fq -- "$flag" <<<"$claude_help" || fail "the installed Claude CLI does not support $flag"
  done
  ok 'the installed Claude CLI supports every launcher flag'
fi

# --- throwaway repository ---------------------------------------------------
repo=$test_root/repo
mkdir -p "$repo"
git -C "$repo" init -q -b main
git -C "$repo" config user.name 'auto-review self-test'
git -C "$repo" config user.email 'auto-review@example.invalid'
printf 'seed\n' >"$repo/seed.txt"
printf '# Self-test\n' >"$repo/README.md"
printf '#!/bin/sh\ntrue\n' >"$repo/lib.sh"
git -C "$repo" add seed.txt README.md lib.sh
git -C "$repo" -c core.hooksPath=/dev/null commit -q -m seed --no-verify
head_oid=$(git -C "$repo" rev-parse HEAD)

work=$test_root/work
mkdir -p "$work"
printf 'diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+new\n' >"$work/scope.diff"
printf 'response\n' >"$work/author-response.md"

printf 'auto-review self-test\n'

# These two filters decide which staged files a stamp must have covered. A commit
# gate that reads the stamp keeps its own copy of them and ships separately, so
# it cannot be compared with here. A filter that exempts more than the gate's
# does would let a stamp open the gate for a file nobody reviewed. Changing a
# filter therefore means changing it here and in every such gate too.
expected_noncode_re='(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS|CONTRIBUTORS|CHANGELOG|CODE_OF_CONDUCT)$|\.(md|markdown|rst|adoc|asciidoc|org|png|jpe?g|gif|webp|bmp|ico|icns|tiff?|heic|pdf|psd|mp[34]|m4a|mov|wav|aiff|avi|webm|ttf|otf|woff2?|eot)$'
expected_agentdoc_re='(^|/)(CLAUDE|AGENTS|SKILL)\.(md|markdown)$|(^|/)(\.claude|\.agents|agents|skills|commands|prompts)/.*\.(md|markdown)$'
launcher_noncode_re=$(sed -n "s/^NONCODE_RE='\(.*\)'\$/\1/p" "$launcher")
[[ $launcher_noncode_re == "$expected_noncode_re" ]] || \
  fail "peer-review.sh's NONCODE_RE has drifted from its pinned value"
ok "the launcher's non-code filter matches its pinned value"
launcher_agentdoc_re=$(sed -n "s/^AGENTDOC_RE='\(.*\)'\$/\1/p" "$launcher")
[[ $launcher_agentdoc_re == "$expected_agentdoc_re" ]] || \
  fail "peer-review.sh's AGENTDOC_RE has drifted from its pinned value"
ok "the launcher's agent-document filter matches its pinned value"

# --- usage and argument validation ------------------------------------------
# From the throwaway repository: the launcher resolves the one it is run in, and
# the caller's folder may not be in any.
cd "$repo"
expect_status 'no arguments is a usage error' 64 "$launcher"
expect_status 'unknown command is a usage error' 64 "$launcher" frobnicate --diff-file "$work/scope.diff"
expect_status 'start without a scope is a usage error' 64 \
  "$launcher" start --diff-file "$work/scope.diff" --thread-file "$work/thread" --output "$work/r1.txt"
expect_status 'an unsupported effort is rejected' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort turbo \
  --thread-file "$work/thread" --output "$work/r1.txt"
expect_stderr 'the effort error names the valid values' 'medium, high, xhigh'
expect_status 'an unsupported reviewer is rejected' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --reviewer llama \
  --thread-file "$work/thread" --output "$work/r1.txt"
expect_stderr 'the reviewer error names the valid values' 'auto, codex, claude'
expect_status 'a missing diff file is rejected' 1 \
  "$launcher" start --diff-file "$work/absent.diff" --scope s --thread-file "$work/thread" --output "$work/r1.txt"
: >"$work/empty.diff"
expect_status 'an empty diff file is rejected' 1 \
  "$launcher" start --diff-file "$work/empty.diff" --scope s --thread-file "$work/thread" --output "$work/r1.txt"
expect_status 'resume without a thread UUID is rejected' 1 \
  "$launcher" resume --diff-file "$work/scope.diff" --scope s --thread not-a-uuid \
  --message-file "$work/author-response.md" --output "$work/r2.txt"

# --- a successful round ------------------------------------------------------
expect_status 'an approved round succeeds' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope 'self-test scope' --effort xhigh \
  --thread-file "$work/thread" --output "$work/r1.txt"

thread=$(<"$work/thread")
[[ $thread == 11111111-2222-4333-8444-555555555555 ]] || fail "thread file holds '$thread'"
ok 'the thread id is captured from the JSON event stream'

receipt=$(only_receipt)
[[ $(receipt_field head "$receipt") == "$head_oid" ]] || fail 'receipt head does not match HEAD'
ok 'the receipt binds the current HEAD'
[[ $(receipt_field effort "$receipt") == xhigh ]] || fail "receipt effort is $(receipt_field effort "$receipt")"
ok 'the receipt records the requested effort, not the default'
[[ $(receipt_field consensus "$receipt") == 'CONSENSUS: APPROVED' ]] || fail 'receipt consensus is wrong'
ok 'the receipt records the consensus marker'
[[ $(receipt_field scope "$receipt") == 'self-test scope' ]] || fail 'receipt scope is wrong'
ok 'the receipt records the scope label'
grep -Fq 'model_reasoning_effort="xhigh"' "$FAKE_CODEX_ARGS" || fail 'effort was not passed to codex'
ok 'the effort reaches the codex invocation'
grep -Fq -- '--sandbox read-only' "$FAKE_CODEX_ARGS" || fail 'the read-only sandbox was not requested'
ok 'the reviewer runs in a read-only sandbox'
grep -Fq 'mcp_servers.xcode.enabled_tools=["DocumentationSearch"]' "$FAKE_CODEX_ARGS" || fail 'start did not limit the xcode MCP server to DocumentationSearch'
ok 'start limits the xcode MCP server to DocumentationSearch'

# --- verify ------------------------------------------------------------------
expect_status 'verify accepts the reviewed snapshot' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
marker=$repo/.git/claude-code-review-head
rm -f -- "$marker"
expect_status 'stamp accepts an approved Codex receipt' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
[[ -f $marker && $(<"$marker") == "$head_oid" ]] || fail 'approved Codex stamp did not record the reviewed HEAD'
ok 'approved Codex stamp records the reviewed HEAD'
printf 'trailing change\n' >>"$work/scope.diff"
expect_status 'verify rejects a changed change set' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
expect_stderr 'the verify error explains the snapshot moved' 'no review receipt covers this snapshot'
printf 'pre-existing marker\nwith two lines' >"$marker"
cp "$marker" "$work/marker-before"
expect_status 'stamp rejects a changed reviewed diff' 1 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
cmp -s "$marker" "$work/marker-before" || fail 'changed-diff rejection modified the existing marker'
ok 'changed-diff rejection preserves an existing marker byte-for-byte'
# Leave the index clean after advancing HEAD, so the only thing wrong with the
# snapshot is the moved HEAD. A staged leftover would make coverage refuse first
# and the case would pass without ever reaching the HEAD binding it names.
git -C "$repo" mv seed.txt seed2.txt
git -C "$repo" -c core.hooksPath=/dev/null commit -q -m advance --no-verify
printf 'diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+new\n' >"$work/scope.diff"
expect_status 'verify rejects a moved HEAD' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
expect_stderr 'the moved-HEAD verify error explains the snapshot moved' 'HEAD or the change set moved since the review'
expect_status 'stamp rejects a moved HEAD' 1 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
expect_stderr 'the moved-HEAD stamp error explains the snapshot moved' 'HEAD or the change set moved since the review'
cmp -s "$marker" "$work/marker-before" || fail 'moved-HEAD rejection modified the existing marker'
ok 'moved-HEAD rejection preserves an existing marker byte-for-byte'
git -C "$repo" reset -q --hard "$head_oid"
expect_status 'verify accepts the snapshot again after the repo is restored' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"

# --- scope must cover the staged change set ---------------------------------
# The stamp opens the commit gate for what is staged, so a review that does not
# cover every staged gate-relevant path would stamp code the reviewer never read.
# Unstaged and untracked files are ignored: in a shared working tree they are
# usually the operator's, and /commit leaves them alone. Every refusal below
# STAGES its file and asserts the coverage reason, because an unstaged file is
# no longer enumerated and its refusal would otherwise pass for another reason
# or not at all.
coverage_reason='does not cover every gate-relevant staged file'
printf 'edited\n' >>"$repo/lib.sh"
git -C "$repo" add lib.sh
expect_status 'verify refuses a staged code change the diff does not cover' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
expect_stderr 'the coverage error names the uncovered file' 'lib.sh'
expect_stderr 'the coverage error explains the reporting risk' 'code the reviewer never read'
expect_stderr 'the coverage error names the staged-coverage reason' "$coverage_reason"
expect_stderr 'the coverage error says to stage with git add' 'stage with `git add <path>`'
expect_stderr 'the coverage error says intent-to-add is not staged' 'intent-to-add entry (`git add -N`) is not staged'
printf 'staged-lib-must-preserve' >"$marker"
cp "$marker" "$work/uncovered-marker-before"
expect_status 'stamp refuses a staged code change the diff does not cover' 1 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
expect_stderr 'the staged-code stamp refusal names the coverage reason' "$coverage_reason"
cmp -s "$marker" "$work/uncovered-marker-before" || fail 'staged lib.sh stamp rejection modified the marker'
ok 'staged lib.sh stamp rejection preserves the marker'

# The same edit, unstaged, is the operator's shape: it must block neither.
git -C "$repo" reset -q -- lib.sh
expect_status 'an unstaged uncovered gate-relevant tracked edit does not block verification' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
rm -f -- "$marker"
expect_status 'an unstaged uncovered gate-relevant tracked edit does not block stamping' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
[[ -f $marker && $(<"$marker") == "$head_oid" ]] || fail 'stamp beside an unstaged edit did not record HEAD'
ok 'stamp beside an unstaged edit records HEAD'
[[ -z $(git -C "$repo" diff --cached --name-only) && -n $(git -C "$repo" diff --name-only -- lib.sh) ]] || \
  fail 'stamping changed the unstaged edit or the index'
ok 'stamping leaves the unstaged edit unstaged'
git -C "$repo" checkout -q -- lib.sh

printf 'brand new\n' >"$repo/untracked.sh"
expect_status 'an untracked uncovered gate-relevant file does not block verification' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
rm -f -- "$marker"
expect_status 'an untracked uncovered gate-relevant file does not block stamping' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
[[ -f $marker && $(<"$marker") == "$head_oid" ]] || fail 'stamp beside an untracked file did not record HEAD'
ok 'stamp beside an untracked file records HEAD'

# Intent-to-add makes a file visible to `git diff` without staging its content;
# git leaves it out of `git diff --cached`, so coverage must not count it.
git -C "$repo" add -N untracked.sh
[[ -n $(git -C "$repo" diff --name-only -- untracked.sh) ]] || fail 'the intent-to-add fixture is not visible to git diff'
expect_status 'an intent-to-add-only file is not treated as staged by verify' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
rm -f -- "$marker"
expect_status 'an intent-to-add-only file is not treated as staged by stamp' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
[[ -f $marker && $(<"$marker") == "$head_oid" ]] || fail 'stamp beside an intent-to-add file did not record HEAD'
ok 'stamp beside an intent-to-add file records HEAD'
git -C "$repo" reset -q -- untracked.sh
rm -f -- "$repo/untracked.sh"

# The three exemption cases stage their files. Left unstaged they would pass
# without ever reaching is_review_relevant, since unstaged files are ignored.
printf 'edited\n' >>"$repo/README.md"
git -C "$repo" add README.md
expect_status 'changed ordinary prose does not block verification when staged' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
git -C "$repo" checkout -q HEAD -- README.md

printf 'notes\n' >"$repo/scratch-notes.md"
git -C "$repo" add scratch-notes.md
expect_status 'new ordinary prose does not block verification when staged' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
git -C "$repo" reset -q -- scratch-notes.md
rm -f "$repo/scratch-notes.md"

mkdir -p "$repo/assets"
printf 'not really an image\n' >"$repo/assets/scratch.png"
git -C "$repo" add assets/scratch.png
expect_status 'new ordinary media does not block verification when staged' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
git -C "$repo" reset -q -- assets/scratch.png
rm -rf "$repo/assets"

for gated_path in config.json vendor.tar.gz data.csv skills/reviewer/SKILL.md; do
  [[ $gated_path == */* ]] && mkdir -p "$repo/${gated_path%/*}"
  printf 'gate relevant\n' >"$repo/$gated_path"
  git -C "$repo" add -- "$gated_path"
  expect_status "uncovered staged gate-relevant $gated_path blocks verification" 1 \
    "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
  expect_stderr "coverage names uncovered $gated_path" "$gated_path"
  expect_stderr "the $gated_path verify refusal names the coverage reason" "$coverage_reason"
  printf 'uncovered-%s-must-preserve' "$gated_path" >"$marker"
  cp "$marker" "$work/uncovered-marker-before"
  expect_status "uncovered staged gate-relevant $gated_path blocks stamping" 1 \
    "$launcher" stamp --diff-file "$work/scope.diff" --thread "$thread" --reviewer codex
  expect_stderr "the $gated_path stamp refusal names the coverage reason" "$coverage_reason"
  cmp -s "$marker" "$work/uncovered-marker-before" || fail "uncovered $gated_path modified the marker"
  ok "uncovered $gated_path stamp rejection preserves the marker"
  git -C "$repo" reset -q -- "$gated_path"
  rm -f -- "$repo/$gated_path"
done
rm -rf "$repo/skills" "$repo/vendor.tar.gz" "$repo/config.json" "$repo/data.csv"

# The widened taxonomy must be satisfiable, not merely capable of refusing.
# Exercise a real NUL-containing archive patch through receipt, coverage, and
# stamp so git's binary numstat behavior is part of the executable contract.
printf '\037\213\010\000\000\000\000\000' >"$repo/vendor.tar.gz"
git -C "$repo" add vendor.tar.gz
git -C "$repo" diff --cached --binary >"$work/binary.diff"
FAKE_CODEX_THREAD=22222222-3333-4444-8555-666666666666 \
  expect_status 'an approved round can cover a genuinely binary archive' 0 \
  "$launcher" start --diff-file "$work/binary.diff" --scope 'binary archive' \
  --thread-file "$work/binary-thread" --output "$work/binary-r1.txt"
binary_thread=$(<"$work/binary-thread")
expect_status 'verify accepts a reviewed binary archive' 0 \
  "$launcher" verify --diff-file "$work/binary.diff" --thread "$binary_thread"
expect_status 'stamp accepts a reviewed binary archive' 0 \
  "$launcher" stamp --diff-file "$work/binary.diff" --thread "$binary_thread" --reviewer codex
[[ -f $marker && $(<"$marker") == "$head_oid" ]] || fail 'reviewed binary archive stamp did not record HEAD'
ok 'reviewed binary archive stamp records HEAD'
git -C "$repo" reset -q -- vendor.tar.gz
rm -f -- "$repo/vendor.tar.gz"

git -C "$repo" mv lib.sh notes.md
expect_status 'a code-to-prose rename remains gate-relevant through its source' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"
expect_stderr 'rename coverage names the gated source path' 'lib.sh'
expect_stderr 'the rename refusal names the coverage reason' "$coverage_reason"
git -C "$repo" reset -q --hard "$head_oid"

# `alpha.c` is a prefix of `alpha.cpp`: a substring test would call the
# unreviewed alpha.c covered by a review that only read alpha.cpp.
printf 'int main(void){return 0;}\n' >"$repo/alpha.c"
git -C "$repo" add alpha.c
printf 'diff --git a/alpha.cpp b/alpha.cpp\n--- a/alpha.cpp\n+++ b/alpha.cpp\n@@ -1 +1 @@\n-old\n+new\n' >"$work/prefix.diff"
expect_status 'a prefix-colliding path is not counted as covered' 1 \
  "$launcher" verify --diff-file "$work/prefix.diff" --thread "$thread"
expect_stderr 'the prefix collision names exactly one uncovered file' 'Uncovered (1)'
expect_stderr 'the prefix collision names the shorter path' 'alpha.c'
expect_stderr 'the prefix-collision refusal names the coverage reason' "$coverage_reason"
git -C "$repo" reset -q -- alpha.c
rm -f "$repo/alpha.c"

# A hunk line reading `++ b/x` renders as `+++ b/x`, indistinguishable from a
# real file header — which is why a patch header alone never grants coverage.
printf 'int main(void){return 0;}\n' >"$repo/forged.c"
git -C "$repo" add forged.c
{
  printf 'diff --git a/doc.md b/doc.md\n--- a/doc.md\n+++ b/doc.md\n@@ -1 +1,2 @@\n'
  printf ' example patch:\n+++ b/forged.c\n'
} >"$work/nested.diff"
expect_status 'a forged header inside hunk content does not create coverage' 1 \
  "$launcher" verify --diff-file "$work/nested.diff" --thread "$thread"
expect_stderr 'the forged header is still reported uncovered' 'forged.c'
expect_stderr 'the forged-header refusal names the coverage reason' "$coverage_reason"
git -C "$repo" reset -q -- forged.c
rm -f "$repo/forged.c"

expect_status 'verify passes once the change set is covered again' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread"

# --- the scope template must fail closed ------------------------------------
# SKILL.md's Phase 0 generates scope.sh from a template. Without `set -e` a bad
# upstream makes the first git print a fatal error while the script still exits 0
# on the second one, so the branch changes vanish from patch and manifest alike.
cat >"$work/scope.sh" <<'EOF'
set -euo pipefail
git diff "$@" refs/heads/__absent__...HEAD
git diff "$@" HEAD
EOF
# 128 rather than 1: set -e propagates the failing git's own status, which is
# what proves the abort came from the first command and not from a later one.
expect_status 'the scope template aborts when a scope command fails' 128 \
  bash "$work/scope.sh"

# --- the scope template leaves out only exempt plan markdown -----------------
# Phase 0 drops plan bookkeeping from the peer's diff. Markdown in a plans/
# directory under skills/ is gate-relevant, so dropping it too would make every
# commit that touches it unstampable for missing coverage. Read the pathspec
# from SKILL.md so this checks the template the skill actually hands out.
skill_md=$script_dir/../SKILL.md
plan_spec=$(sed -n "s/^git diff --cached --binary -- '\(.*\)'\$/\1/p" "$skill_md")
[[ -n $plan_spec ]] || fail 'SKILL.md has no staged scope line carrying a pathspec'
scope_lines=$(grep -c '^git diff ' "$skill_md")
spec_lines=$(grep -cF -- "-- '$plan_spec'" "$skill_md")
(( scope_lines == spec_lines )) \
  || fail "SKILL.md has $scope_lines scope lines but only $spec_lines carry the plan pathspec"
ok 'every scope line in SKILL.md carries the same plan pathspec'
plans_repo=$test_root/plans-repo
mkdir -p "$plans_repo/plans/archive" "$plans_repo/skills/plan/fixture/plans" "$plans_repo/src/plans"
git -C "$plans_repo" init -q -b main
for f in plans/feature.md plans/archive/old.md skills/plan/fixture/plans/csv-export.md src/plans/Plan.swift tool.py; do
  printf 'x\n' >"$plans_repo/$f"
done
git -C "$plans_repo" add -A
scoped=$(cd "$plans_repo/src" && git diff --cached --name-only -- "$plan_spec" | tr '\n' ' ')
[[ $scoped == 'skills/plan/fixture/plans/csv-export.md src/plans/Plan.swift tool.py ' ]] \
  || fail "the plan pathspec scoped the wrong paths: $scoped"
ok 'the scope drops root plans/ markdown and keeps skill plan fixtures and code'

# --- --repo targets a repository other than the cwd -------------------------
repo2=$test_root/repo2
mkdir -p "$repo2"
git -C "$repo2" init -q -b main
git -C "$repo2" config user.name 'auto-review self-test'
git -C "$repo2" config user.email 'auto-review@example.invalid'
printf 'other\n' >"$repo2/other.txt"
git -C "$repo2" add other.txt
git -C "$repo2" -c core.hooksPath=/dev/null commit -q -m seed --no-verify

expect_status '--repo rejects a path outside any repository' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread" --repo "$test_root"
expect_stderr 'the --repo error says it is not a repository' 'not inside a Git repository'
expect_status '--repo resolves against the named repo, not the cwd' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$thread" --repo "$repo2"
expect_stderr 'the other repo has no matching receipt' 'no review receipt covers this snapshot'
expect_status '--repo runs a round against the named repo' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope 'cross-repo' --repo "$repo2" \
  --thread-file "$work/thread2" --output "$work/r1b.txt"
[[ -d $repo2/.git/auto-review/rounds ]] || fail 'the cross-repo receipt did not land in the target repo'
ok 'the cross-repo receipt lands in the target repository'
expect_status 'verify accepts the cross-repo snapshot' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$(<"$work/thread2")" --repo "$repo2"
printf 'main-worktree-sentinel' >"$marker"
expect_status 'stamp targets the repository named by --repo' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$(<"$work/thread2")" \
  --repo "$repo2" --reviewer codex
repo2_marker=$repo2/.git/claude-code-review-head
[[ -f $repo2_marker && $(<"$repo2_marker") == "$(git -C "$repo2" rev-parse HEAD)" ]] || fail '--repo stamp did not record repo2 HEAD'
ok '--repo stamp records the named repository HEAD'
[[ $(<"$marker") == main-worktree-sentinel ]] || fail '--repo stamp modified the current repository marker'
ok '--repo stamp leaves the current repository marker untouched'
rm -rf "$repo2/.git/auto-review"

# An unborn repository has no HEAD object. The gate's existing protocol uses
# the literal four-byte sentinel `none`, with no trailing newline.
unborn=$test_root/unborn
mkdir -p "$unborn"
git -C "$unborn" init -q -b main
git -C "$unborn" config user.name 'auto-review self-test'
git -C "$unborn" config user.email 'auto-review@example.invalid'
expect_status 'an approved round can bind an unborn repository' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope unborn --repo "$unborn" \
  --thread-file "$work/unborn-thread" --output "$work/unborn-r1.txt" --reviewer codex
expect_status 'stamp translates UNBORN to the gate sentinel' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$(<"$work/unborn-thread")" \
  --repo "$unborn" --reviewer codex
unborn_marker=$unborn/.git/claude-code-review-head
[[ -f $unborn_marker && $(<"$unborn_marker") == none && $(wc -c <"$unborn_marker" | tr -d ' ') == 4 ]] || fail 'unborn stamp is not exactly the four-byte none sentinel'
ok 'unborn stamp is exactly none with no newline'

# --- consensus outcomes ------------------------------------------------------
rm -rf "$repo/.git/auto-review"
FAKE_CODEX_MARKER='CONSENSUS: BLOCKED' \
  expect_status 'a blocked round exits 3' 3 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --thread-file "$work/thread" --output "$work/r1.txt"
expect_stderr 'the blocked round warns against reporting' 'do NOT call ReportFindings'
[[ $(receipt_field consensus "$(only_receipt)") == 'CONSENSUS: BLOCKED' ]] || fail 'blocked receipt is mislabelled'
ok 'the blocked round still leaves a resumable receipt'
expect_status 'verify refuses a snapshot covered only by a BLOCKED receipt' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$(<"$work/thread")"
expect_stderr 'the blocked-verify error says why' 'covered only by BLOCKED receipts'
printf 'blocked-must-preserve\nsecond-line' >"$marker"
cp "$marker" "$work/blocked-marker-before"
expect_status 'stamp rejects a BLOCKED receipt' 1 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$(<"$work/thread")" --reviewer codex
cmp -s "$marker" "$work/blocked-marker-before" || fail 'blocked stamp modified the existing marker'
ok 'BLOCKED stamp rejection preserves an existing marker byte-for-byte'

rm -rf "$repo/.git/auto-review"
FAKE_CODEX_MARKER='CONSENSUS: CHANGES_REQUESTED' \
  expect_status 'a changes-requested round succeeds' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --thread-file "$work/thread" --output "$work/r1.txt"
expect_status 'verify still accepts a CHANGES_REQUESTED receipt' 0 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$(<"$work/thread")" --reviewer codex
rm -f -- "$marker"
expect_status 'stamp rejects a CHANGES_REQUESTED receipt' 1 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$(<"$work/thread")" --reviewer codex
[[ ! -e $marker ]] || fail 'changes-requested stamp created a marker'
ok 'CHANGES_REQUESTED stamp rejection leaves an absent marker absent'

rm -rf "$repo/.git/auto-review"
FAKE_CODEX_MARKER='Looks fine to me!' \
expect_status 'a response without a consensus marker is rejected' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --thread-file "$work/thread" --output "$work/r1.txt"
expect_stderr 'the marker error is explicit' 'does not end with a valid consensus marker'
if find "$repo/.git/auto-review/rounds" -name '*.receipt' -print -quit | grep -q .; then
  fail 'a markerless round wrote a receipt'
fi
ok 'a markerless round writes no receipt'
markerless_thread=$(<"$work/thread")
[[ $(<"$repo/.git/auto-review/rounds/$markerless_thread.reviewer") == codex ]] || fail 'markerless thread lost its reviewer binding'
ok 'a markerless round preserves its reviewer binding'
expect_status 'a markerless round remains resumable' 0 \
  "$launcher" resume --diff-file "$work/scope.diff" --scope s --effort medium \
  --thread "$markerless_thread" --message-file "$work/author-response.md" --output "$work/markerless-r2.txt"

# --- resume ------------------------------------------------------------------
rm -rf "$repo/.git/auto-review"
expect_status 'a fresh Codex round creates the resume binding' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort xhigh \
  --thread-file "$work/thread" --output "$work/r1.txt"
thread=$(<"$work/thread")
: >"$FAKE_CODEX_ARGS"
expect_status 'resume succeeds on a valid thread' 0 \
  "$launcher" resume --diff-file "$work/scope.diff" --scope s --effort medium --thread "$thread" \
  --message-file "$work/author-response.md" --output "$work/r2.txt"
grep -q "^exec resume $thread " "$FAKE_CODEX_ARGS" || fail 'resume did not target the recorded thread'
ok 'resume continues the same thread'
grep -Fq 'sandbox_mode="read-only"' "$FAKE_CODEX_ARGS" || fail 'resume did not request the read-only sandbox'
ok 'resume keeps the read-only sandbox (it has no --sandbox flag)'
grep -Fq 'mcp_servers.xcode.enabled_tools=["DocumentationSearch"]' "$FAKE_CODEX_ARGS" || fail 'resume did not limit the xcode MCP server to DocumentationSearch'
ok 'resume limits the xcode MCP server to DocumentationSearch'
if grep -Fq -- '-C ' "$FAKE_CODEX_ARGS"; then
  fail 'resume passed -C, which codex exec resume rejects'
fi
ok 'resume passes no -C, which codex exec resume rejects'
grep -l '^effort=medium$' "$repo/.git/auto-review/rounds"/*.receipt >/dev/null || fail 'resume receipt lost the effort'
ok 'resume records its own effort'
rm -rf "$repo/.git/auto-review"
: >"$FAKE_CODEX_ARGS"
FAKE_CODEX_HAS_XCODE=0 expect_status 'a Codex round runs where no xcode MCP server is configured' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort high \
  --thread-file "$work/no-xcode-thread" --output "$work/no-xcode-r1.txt"
if grep -Fq 'mcp_servers.xcode' "$FAKE_CODEX_ARGS"; then
  fail 'start configured an xcode MCP server that does not exist, which makes codex reject its config'
fi
ok 'start omits the xcode tool limit when no xcode MCP server is configured'

# A usage-limited reviewer's own explanation reaches the host, together with
# the instruction to fall back instead of waiting for the limit to reset.
limit_event='{"type":"error","message":"You have hit your usage limit. Try again in 3 days."}'
FAKE_CODEX_FAIL_EVENT=$limit_event expect_status 'a usage-limited Codex start fails' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort high \
  --thread-file "$work/limit-thread" --output "$work/limit-r1.txt"
expect_stderr 'a failed start shows the reviewer output' 'hit your usage limit'
expect_stderr 'a failed start points to the fallback' 'use the host-native fallback'
printf 'author response\n' >"$work/limit-response.md"
FAKE_CODEX_FAIL_EVENT=$limit_event expect_status 'a usage-limited Codex resume fails' 1 \
  "$launcher" resume --diff-file "$work/scope.diff" --scope s --effort high \
  --thread "$(<"$work/limit-thread")" --message-file "$work/limit-response.md" \
  --output "$work/limit-r2.txt"
expect_stderr 'a failed resume shows the reviewer output' 'hit your usage limit'
expect_stderr 'a failed resume points to the fallback' 'use the host-native fallback'
grep -E '(^| )resume ' "$FAKE_CODEX_ARGS" | tail -n 1 | grep -Fq -- '--json' \
  || fail 'resume did not request JSON events, so its failure reason is not captured'
ok 'resume requests JSON events'
# Only the failure messages are echoed, not the whole event log, which can hold
# entire tool outputs; and a non-JSON line still reaches the host.
FAKE_CODEX_FAIL_NOISE='{"type":"item.completed","item":{"text":"NOISE_PAYLOAD"}}' \
FAKE_CODEX_FAIL_EVENT=$limit_event expect_status 'a usage-limited start with tool output fails' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort high \
  --thread-file "$work/limit-noise-thread" --output "$work/limit-noise-r1.txt"
expect_stderr 'the failure message survives unrelated events' 'hit your usage limit'
if grep -Fq NOISE_PAYLOAD "$test_root/last-stderr"; then
  fail 'a failed start echoed unrelated reviewer events'
fi
ok 'a failed start echoes only the failure messages'
FAKE_CODEX_FAIL_EVENT='Plain-text usage limit notice' expect_status 'a start with non-JSON output fails cleanly' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort high \
  --thread-file "$work/limit-plain-thread" --output "$work/limit-plain-r1.txt"
expect_stderr 'a non-JSON failure line reaches the host' 'Plain-text usage limit notice'
expect_stderr 'a non-JSON failure still points to the fallback' 'use the host-native fallback'
# The failure event comes last, after any amount of other output; the echo
# keeps the end of the output rather than its start.
for raw_lines in 100 5000; do
  FAKE_CODEX_FAIL_RAW_LINES=$raw_lines FAKE_CODEX_FAIL_EVENT=$limit_event \
    expect_status "a usage-limited start after $raw_lines output lines fails" 1 \
    "$launcher" start --diff-file "$work/scope.diff" --scope s --effort high \
    --thread-file "$work/limit-raw-$raw_lines-thread" --output "$work/limit-raw-$raw_lines-r1.txt"
  expect_stderr "the limit message survives $raw_lines output lines" 'hit your usage limit'
done

# --- Codex host routes to Claude --------------------------------------------
rm -rf "$repo/.git/auto-review"
: >"$FAKE_CLAUDE_ARGS"
CODEX_SESSION_ID=codex-self-test CODEX_THREAD_ID= CLAUDECODE= AUTO_REVIEW_REVIEWER=auto \
  expect_status 'a Codex host selects Claude' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s --effort xhigh \
  --thread-file "$work/claude-thread" --output "$work/claude-r1.txt"
expect_stderr 'the selected peer is announced' 'host selected claude (opus)'
claude_thread=$(<"$work/claude-thread")
[[ $claude_thread == aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee ]] || fail "Claude thread file holds '$claude_thread'"
ok 'the Claude session id is captured from JSON output'
claude_receipt=$(only_receipt)
[[ $(receipt_field reviewer "$claude_receipt") == claude ]] || fail 'Claude receipt names the wrong reviewer'
ok 'the receipt records Claude as reviewer'
[[ $(receipt_field model "$claude_receipt") == opus ]] || fail 'Claude receipt names the wrong model'
ok 'the receipt records the Claude model'
rm -f -- "$marker"
expect_status 'stamp accepts an approved Claude receipt' 0 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$claude_thread" --reviewer claude
[[ -f $marker && $(<"$marker") == "$head_oid" ]] || fail 'approved Claude stamp did not record the reviewed HEAD'
ok 'approved Claude stamp records the reviewed HEAD'
grep -Fq -- '--restricted' "$FAKE_CLAUDE_ARGS" || fail 'Claude did not run in restricted mode'
grep -Fq -- '--safe-mode' "$FAKE_CLAUDE_ARGS" || fail 'Claude did not run in safe mode'
grep -Fq -- '--tools Read,Glob,Grep' "$FAKE_CLAUDE_ARGS" || fail 'Claude tool surface was not read-only'
grep -Fq -- '--disallowedTools mcp__*' "$FAKE_CLAUDE_ARGS" || fail 'Claude MCP tools were not denied'
grep -q '^-p Read ' "$FAKE_CLAUDE_ARGS" || fail 'Claude prompt did not precede the variadic flags'
ok 'Claude runs with only confined read tools'
grep -Fq 'implementation author is Codex' "$FAKE_CLAUDE_ARGS" || fail 'Claude prompt did not identify Codex as the author'
ok 'the peer prompt identifies Codex as the author'
grep -Fq 'This repository has no runtime-reality fact sheet.' "$FAKE_CLAUDE_ARGS" || fail 'missing-sheet branch was not exercised'
grep -Fq 'A fact sheet is not required for an evidence-backed verdict.' "$FAKE_CLAUDE_ARGS" || fail 'missing sheet prevented evidence-backed verdicts'
if grep -Eq 'only citable basis|no finding may be refused' "$FAKE_CLAUDE_ARGS"; then
  fail 'prompt retained exclusive fact-sheet authority'
fi
ok 'without a fact sheet, the peer can decide reachability from evidence'

: >"$FAKE_CLAUDE_ARGS"
AUTO_REVIEW_REVIEWER=codex \
  expect_status 'verify rejects a reviewer mismatch' 1 \
  "$launcher" verify --diff-file "$work/scope.diff" --thread "$claude_thread"
expect_stderr 'the verify mismatch explains the cross-family refusal' 'different reviewer'
printf 'reviewer-mismatch-sentinel' >"$marker"
AUTO_REVIEW_REVIEWER=codex \
  expect_status 'stamp rejects a reviewer mismatch' 1 \
  "$launcher" stamp --diff-file "$work/scope.diff" --thread "$claude_thread"
[[ $(<"$marker") == reviewer-mismatch-sentinel ]] || fail 'reviewer-mismatch stamp changed the existing marker'
ok 'reviewer-mismatch stamp preserves the existing marker'
AUTO_REVIEW_REVIEWER=codex \
  expect_status 'resume rejects a reviewer mismatch' 1 \
  "$launcher" resume --diff-file "$work/scope.diff" --scope s --effort medium \
  --thread "$claude_thread" --message-file "$work/author-response.md" --output "$work/wrong-peer.txt"
expect_stderr 'the resume mismatch names both reviewers' 'belongs to claude, but this host selected codex'
mkdir -p "$repo/docs/claude-references"
printf 'Reference fixture.\n' >"$repo/docs/claude-references/runtime-reality.md"
CODEX_THREAD_ID=codex-self-test CODEX_SESSION_ID= CLAUDECODE= AUTO_REVIEW_REVIEWER=auto \
  expect_status 'Claude resume continues the same review' 0 \
  "$launcher" resume --diff-file "$work/scope.diff" --scope s --effort medium \
  --thread "$claude_thread" --message-file "$work/author-response.md" --output "$work/claude-r2.txt"
grep -Fq -- "--resume $claude_thread" "$FAKE_CLAUDE_ARGS" || fail 'Claude resume did not target the recorded session'
ok 'Claude resume targets the recorded session'
grep -l '^effort=medium$' "$repo/.git/auto-review/rounds"/*.receipt >/dev/null || fail 'Claude resume receipt lost the effort'
ok 'Claude resume records its own effort'

# --- extra documentation folders ---------------------------------------------
# Nobody has the same offline documentation, so by default the reviewer is told
# that there is none.
grep -Fq 'No offline documentation folder is configured.' "$FAKE_CLAUDE_ARGS" || fail 'the default prompt did not say that no documentation folder is configured'
ok 'by default the reviewer is given no documentation folder'
docs_a="$(cd "$test_root" && pwd -P)/docs a"
docs_b="$(cd "$test_root" && pwd -P)/docs-b"
mkdir -p "$docs_a" "$docs_b"
git config --global auto-review.docs "$docs_a"
git -C "$repo" config --local --add auto-review.docs "$docs_b"
: >"$FAKE_CLAUDE_ARGS"
expect_status 'a review with documentation folders runs' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope 'docs scope' --reviewer claude \
  --thread-file "$work/docs-thread" --output "$work/docs.txt"
grep -Fq "The offline documentation folders are: $docs_a; $docs_b." "$FAKE_CLAUDE_ARGS" || fail 'the prompt did not name every configured documentation folder'
ok 'the prompt names every configured documentation folder'
[[ $(grep -Fo -e "--add-dir $docs_a" -e "--add-dir $docs_b" "$FAKE_CLAUDE_ARGS" | wc -l) -eq 2 ]] || fail 'Claude was not given read access to every documentation folder'
ok 'Claude may read every configured documentation folder'
# One outdated value must not stop every review, or send the reviewer looking
# for a folder that is gone.
git -C "$repo" config --local --add auto-review.docs "$test_root/gone"
: >"$FAKE_CLAUDE_ARGS"
expect_status 'a missing documentation folder does not stop the review' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope 'docs scope' --reviewer claude \
  --thread-file "$work/docs-thread" --output "$work/docs.txt"
expect_stderr 'a missing documentation folder is reported' "auto-review.docs names a folder that does not exist: $test_root/gone"
if grep -Fq "$test_root/gone" "$FAKE_CLAUDE_ARGS"; then fail 'the reviewer was pointed at a missing documentation folder'; fi
ok 'the reviewer is not pointed at a missing documentation folder'
git config --global --unset-all auto-review.docs
git -C "$repo" config --local --unset-all auto-review.docs
grep -Fq "Read the runtime-reality reference at $(cd "$repo" && pwd -P)/docs/claude-references/runtime-reality.md" "$FAKE_CLAUDE_ARGS" || fail 'existing sheet was not supplied to the peer'
grep -Fq 'it is not an exhaustive list of runtime constraints.' "$FAKE_CLAUDE_ARGS" || fail 'existing sheet was not described as a non-exhaustive reference'
grep -Fq 'Higher effort does not lower this evidence threshold.' "$FAKE_CLAUDE_ARGS" || fail 'prompt omitted the shared reporting threshold'
if grep -Eq 'only citable basis|no finding may be refused' "$FAKE_CLAUDE_ARGS"; then
  fail 'existing sheet retained exclusive authority'
fi
ok 'with a fact sheet, the peer receives a reference and the same evidence threshold'
rm -- "$repo/docs/claude-references/runtime-reality.md"

# --- auto routing fails closed ----------------------------------------------
rm -rf "$repo/.git/auto-review"
CLAUDECODE=1 CODEX_SESSION_ID= CODEX_THREAD_ID= AUTO_REVIEW_REVIEWER=auto \
  expect_status 'a Claude host selects Codex' 0 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s \
  --thread-file "$work/claude-host-thread" --output "$work/claude-host-r1.txt"
expect_stderr 'the Claude host selection is announced' 'host selected codex'
CODEX_SESSION_ID= CODEX_THREAD_ID= CLAUDECODE= AUTO_REVIEW_REVIEWER=auto \
  expect_status 'an unidentified host fails closed' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s \
  --thread-file "$work/unidentified-thread" --output "$work/unidentified-r1.txt"
expect_stderr 'the unidentified-host error requests an override' 'cannot identify the authoring host'
CODEX_SESSION_ID=codex-self-test CLAUDECODE=1 AUTO_REVIEW_REVIEWER=auto \
  expect_status 'ambiguous host signals fail closed' 1 \
  "$launcher" start --diff-file "$work/scope.diff" --scope s \
  --thread-file "$work/ambiguous-thread" --output "$work/ambiguous-r1.txt"
expect_stderr 'the ambiguous-host error requests an override' 'both Codex and Claude host signals are present'

# --- cumulative phase mode --------------------------------------------------
# Candidate commits use fixture-owned inert hooks. Until P3 exposes checkpoint
# transitions, the fixture then seeds only expected_head through the P1 store;
# the immutable original base remains untouched.
phase_helper=$script_dir/phase-review.py
phase_repo=$test_root/phase-repo
phase_hooks=$test_root/phase-hooks
mkdir -p "$phase_repo" "$phase_hooks"
git -C "$phase_repo" init -q -b main
git -C "$phase_repo" config user.name 'phase self-test'
git -C "$phase_repo" config user.email 'phase-review@example.invalid'
git -C "$phase_repo" config core.hooksPath "$phase_hooks"
printf 'seed\n' >"$phase_repo/seed.txt"
git -C "$phase_repo" add seed.txt
git -C "$phase_repo" commit -qm seed
phase_begin=$(python3 "$phase_helper" --repo "$phase_repo" begin --plan phase-plan --shard p2)
phase_id=$(jq -r '.phase.phase_id' <<<"$phase_begin")
phase_base=$(jq -r '.phase.base.commit' <<<"$phase_begin")
printf 'early checkpoint\n' >"$phase_repo/early.sh"
git -C "$phase_repo" add early.sh
git -C "$phase_repo" commit -qm 'fixture checkpoint one'
printf '\000\001binary fixture\002' >"$phase_repo/archive.bin"
git -C "$phase_repo" add archive.bin
git -C "$phase_repo" commit -qm 'fixture checkpoint two'
python3 - "$phase_helper" "$phase_repo" "$phase_id" "$phase_base" <<'PY'
import copy
import importlib.util
import json
import sys

spec = importlib.util.spec_from_file_location("phase_review", sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
snapshot = module.resolve_snapshot(sys.argv[2])
store = module.PhaseStore(snapshot)
path = store.record_path(sys.argv[3])
record = json.loads(path.read_text())
assert record["base"]["commit"] == sys.argv[4]
previous = copy.deepcopy(record)
record["expected_head"] = snapshot.head
record["updated_at"] = module._utc_now()
store.write_record(record, previous=previous)
PY
phase_patch=$work/phase.patch
phase_output=$work/phase-r1.txt
phase_thread_file=$work/phase-thread
printf 'arbitrary caller patch\n' >"$phase_patch"
phase_marker=$phase_repo/.git/claude-code-review-head
printf 'ordinary-marker-sentinel' >"$phase_marker"

# If the patch file changes while the peer runs, the launcher aborts before it
# writes a receipt. The in-progress attempt remains visible and cannot close.
expect_status 'phase mode rejects a patch altered while the reviewer runs' 1 \
  env FAKE_CODEX_MUTATE_FILE="$phase_patch" "$launcher" start \
  --phase-id "$phase_id" --diff-file "$phase_patch" --scope 'phase p2' \
  --thread-file "$phase_thread_file" --output "$phase_output" --repo "$phase_repo" \
  --reviewer codex
expect_stderr 'altered phase patch fails exact receipt validation' 'generated phase patch changed while the reviewer was running'
expect_status 'an aborted phase round cannot close the phase' 3 \
  python3 "$phase_helper" --repo "$phase_repo" close --phase-id "$phase_id"

phase_thread=$(<"$phase_thread_file")
expect_status 'phase resume completes an approved cumulative review' 0 \
  "$launcher" resume --phase-id "$phase_id" --diff-file "$phase_patch" \
  --scope 'phase p2' --thread "$phase_thread" --message-file "$work/author-response.md" \
  --output "$phase_output" --repo "$phase_repo" --reviewer codex
phase_thread=$(<"$phase_thread_file")
[[ $phase_thread == 11111111-2222-4333-8444-555555555555 ]] || fail 'phase thread was not preserved'
ok 'phase review captures its reviewer thread'
grep -Fq 'early.sh' "$phase_patch" || fail 'phase patch omitted the earlier checkpoint'
grep -Fq 'archive.bin' "$phase_patch" || fail 'phase patch omitted the later binary checkpoint'
grep -Fq 'GIT binary patch' "$phase_patch" || fail 'phase patch is not binary capable'
! grep -Fq 'arbitrary caller patch' "$phase_patch" || fail 'phase mode reviewed caller-supplied bytes'
ok 'phase mode replaces caller bytes with the cumulative binary patch'

phase_receipts=("$phase_repo/.git/auto-review/rounds"/*.phase-receipt.json)
(( ${#phase_receipts[@]} == 1 )) || fail "expected one completed phase receipt, found ${#phase_receipts[@]}"
approved_phase_receipt=${phase_receipts[0]}
[[ $(jq -r '.version' "$approved_phase_receipt") == 2 ]] || fail 'phase receipt has the wrong version'
[[ $(jq -r '.mode' "$approved_phase_receipt") == phase ]] || fail 'phase receipt has the wrong mode'
[[ $(jq -r '.phase_id' "$approved_phase_receipt") == "$phase_id" ]] || fail 'phase receipt lost phase identity'
[[ $(jq -r '.base_commit' "$approved_phase_receipt") == "$phase_base" ]] || fail 'phase receipt lost the original base'
[[ $(jq -r '.candidate_head' "$approved_phase_receipt") == "$(git -C "$phase_repo" rev-parse HEAD)" ]] || fail 'phase receipt lost candidate HEAD'
[[ $(jq -r '.candidate_tree' "$approved_phase_receipt") == "$(git -C "$phase_repo" rev-parse HEAD^{tree})" ]] || fail 'phase receipt lost candidate tree'
[[ $(jq -r '.consensus' "$approved_phase_receipt") == 'CONSENSUS: APPROVED' ]] || fail 'phase receipt lost approved consensus'
phase_record=$phase_repo/.git/phase-review/phases/$phase_id.json
retained_output=$(jq -r '.latest_review_attempt.receipt.output_path' "$phase_record")
[[ -f $phase_repo/.git/$retained_output ]] || fail 'phase closure did not retain the reviewed output'
cmp -s "$phase_output" "$phase_repo/.git/$retained_output" || fail 'retained phase review output differs from the reviewed output'
ok 'phase result retains the exact reviewed output beside its receipt'
ok 'phase receipt binds base, candidate, thread, and approved output'

expect_status 'phase verify accepts the exact current receipt without a diff argument' 0 \
  "$launcher" verify --phase-id "$phase_id" --thread "$phase_thread" \
  --repo "$phase_repo" --reviewer codex
[[ $(<"$phase_marker") == ordinary-marker-sentinel ]] || fail 'phase mode changed the ordinary HEAD marker'
ok 'phase start and verify never write the ordinary HEAD marker'
expect_status 'approved phase closes through the helper' 0 \
  python3 "$phase_helper" --repo "$phase_repo" close --phase-id "$phase_id"
expect_status 'closed phase retains verifiable closure evidence' 0 \
  python3 "$phase_helper" --repo "$phase_repo" assert-closed \
  --phase-id "$phase_id" --plan phase-plan --shard p2

printf 'auto-review self-test passed (%d assertions).\n' "$pass_count"
