#!/usr/bin/env bash
# qargi suite run --at REV -- COMMAND (lib/suite.sh): COMMAND runs on the tree of the commit REV names, by the path of feature verify (a detached temporary worktree,
# the verify.environment launcher, the skip report, a kept log, the slot of the queue), and leaves one line of kind check in the history and no record of a branch.
# A check is evidence, never a verdict: feature finish, release start and release finish refuse a head that has only check or hand lines exactly as one with no run,
# and the record of a branch is byte-identical before and after. Scratch homes only; the real ~/.qargi is never touched.
# Run: tests/test_suite_check.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; SE=$PWD/lib/suite_env.py; ROOT=$PWD
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git -C "$R" checkout -q -b parked
P=$T/c/projects/app.json
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "true"' > "$P"
cd "$T" || exit 1
F="$DA feature"; REL="$DA release"
FREC=$T/s/releases/app-feature_f.json; H=$T/s/history/app.jsonl
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
last() { tail -1 "$H" | jq -r "$1"; }
lines() { if [ -f "$H" ]; then wc -l < "$H"; else echo 0; fi; }
words() { bash -c 'eval "set -- $1"; printf "%s|" "$@"' - "$1"; }   # the words of a command line as the shell reads them back
commit_on() { # BRANCH FILE TEXT: a commit on BRANCH that writes FILE, made in a worktree of its own that is removed after
  git -C "$R" worktree add -q "$T/wt" "$1" && printf '%s\n' "$3" > "$T/wt/$2" && git -C "$T/wt" add "$2" && git -C "$T/wt" commit -q -m "$2 $3" && git -C "$R" worktree remove "$T/wt"
}
leftover() { find "$T/s" -maxdepth 1 -name 'release-wt.*' | head -1; }
$F start f >/dev/null 2>&1
commit_on feature/f marker v1; h1=$(git -C "$R" rev-parse feature/f); t1=$(git -C "$R" rev-parse "feature/f^{tree}")
echo untracked > "$R/dirty"   # the main checkout is not the tree of the commit
wts0=$(git -C "$R" worktree list --porcelain)

# --- 1. what a head with no run is refused with, before any check or hand run
run $F finish --without-review f; fin0="$rc $(out)"
run $REL start 0.2.0; rs0="$rc $(out)"
[ "${fin0%% *}" = 1 ] && [ "${rs0%% *}" = 1 ] && ok "with no run, feature finish and release start are refused" || no "no run: $fin0 / $rs0"

# --- 2. a check runs COMMAND on the tree of the commit, in a temporary worktree, and leaves a line of kind check
run $DA suite run --at feature/f -- sh -c 'echo "PWD=$PWD"; echo "HEAD=$(git rev-parse HEAD)"; cat marker; [ -e dirty ] || echo clean; echo "SKIPS=${SUITE_SKIPS:+set}"; echo "REPL=${GIT_NO_REPLACE_OBJECTS-unset}"'
[ "$rc" = 0 ] && saw "^PWD=$T/s/release-wt\." && saw "^HEAD=$h1$" && saw '^v1$' && saw '^clean$' && saw '^SKIPS=set$' && saw '^REPL=1$' \
  && ok "the command runs in a detached temporary worktree of the commit, with the skip report and without git's replace objects, as a verify runs its suite" || no "check run: rc=$rc: $(out)"
saw "^running a check of feature/f at ${h1:0:12} \(tree ${t1:0:12}\) in a temporary worktree: sh -c " && [ "$(tail -1 "$T/o")" = "check: pass at ${h1:0:12} (feature/f), exit status 0: evidence, no verdict (no record of a branch was written; feature verify and release verify make the runs that count)" ] \
  && ok "it says what it runs and ends with its result, which is no verdict" || no "check lines: $(out)"
[ "$(lines)" = 1 ] && [ "$(last '[.entry_kind, .name, .head, .tree, .result, (.status | tostring), (.environment_id | tostring)] | join(" ")')" = "check feature/f $h1 $t1 pass 0 null" ] \
  && [ "$(words "$(last .command)")" = 'sh|-c|echo "PWD=$PWD"; echo "HEAD=$(git rev-parse HEAD)"; cat marker; [ -e dirty ] || echo clean; echo "SKIPS=${SUITE_SKIPS:+set}"; echo "REPL=${GIT_NO_REPLACE_OBJECTS-unset}"|' ] \
  && [ "$(last 'has("verb") or has("branch") or has("attempt") or has("gates")')" = false ] && ok "the history has one line of kind check: the commit, its tree, the command, the result and the exit status" || no "check line: $(tail -1 "$H")"
lg=$(last .log); [ -f "$lg" ] && grep -qx v1 "$lg" && [ "$lg" = "$T/s/suite-logs/runs/$(last .id).log" ] && ok "the log of the check is kept" || no "log: $lg"
[ ! -e "$FREC" ] && [ ! -e "$T/s/releases/app-develop.json" ] && ok "no record of a branch is written" || no "a record: $(ls "$T/s/releases")"
[ "$(git -C "$R" worktree list --porcelain)" = "$wts0" ] && [ -z "$(leftover)" ] && [ "$(ls -A "$T/s/suite-queue")" = lock ] && ok "the worktree is removed and the queue is left free" || no "left: $(leftover) $(git -C "$R" worktree list) $(ls -A "$T/s/suite-queue")"

# --- 3. finish and release start refuse a head with only check and hand lines exactly as one with no run
run $DA suite run -- true; [ "$rc" = 0 ] && [ "$(last .entry_kind)" = hand ] || no "hand run: rc=$rc: $(out)"
run $DA suite run --at develop -- true; [ "$rc" = 0 ] && [ "$(last .entry_kind)" = check ] || no "check of develop: rc=$rc: $(out)"
run $F finish --without-review f; [ "$rc $(out)" = "$fin0" ] && ok "feature finish refuses a head with only check and hand lines exactly as one with no run" || no "finish after checks: $rc $(out) / $fin0"
run $REL start 0.2.0; [ "$rc $(out)" = "$rs0" ] && ok "release start refuses a develop with only check and hand lines exactly as one with no run" || no "release start after checks: $rc $(out) / $rs0"

# --- 4. the record of a branch is byte-identical before and after a check, a pass or a fail, of its head or of an older commit
run $F verify f; [ "$rc" = 0 ] && [ -f "$FREC" ] || no "verify: rc=$rc: $(out)"
cp "$FREC" "$T/rec.before"
commit_on feature/f marker v2; h2=$(git -C "$R" rev-parse feature/f)
run $DA suite run --at feature/f -- cat marker
[ "$rc" = 0 ] && saw '^v2$' && [ "$(last .head)" = "$h2" ] && cmp -s "$FREC" "$T/rec.before" && ok "a passing check of the new head leaves the record of the branch byte-identical" || no "check h2: rc=$rc: $(out)"
run $DA suite run --at "$h1" -- sh -c 'cat marker; echo "FAIL: one"; exit 3'
[ "$rc" = 3 ] && saw '^v1$' && saw "^check: fail at ${h1:0:12} \($h1\), exit status 3: evidence, no verdict" && saw '^failing tests:$' && saw '^  FAIL: one$' && saw '^log of the whole run: ' && cmp -s "$FREC" "$T/rec.before" \
  && ok "a failing check exits with the status of its command, reports its failing tests and leaves the record byte-identical" || no "failed check: rc=$rc: $(out)"
[ "$(last '[.result, (.status | tostring), (.failing_tests | join(",")), (.failing_total | tostring), .head] | join(" ")')" = "fail 3 FAIL: one 1 $h1" ] && ok "its line says fail, the exit status and the failing test" || no "fail line: $(tail -1 "$H")"
run $F finish --without-review f; [ "$rc" = 1 ] && [ "$(grep -c 'the whole suite has no passing run at the head of feature/f' "$T/e")" = 1 ] && cmp -s "$FREC" "$T/rec.before" \
  && ok "finish refuses the new head that only checks have run, as a head with no run of its own" || no "finish h2: rc=$rc: $(out)"

# --- 5. release finish refuses a release head with only check lines exactly as one with no run (no origin: the local run stands in for CI)
run $REL verify 0.2.0; [ "$rc" = 0 ] || no "release verify: rc=$rc: $(out)"
run $REL start 0.2.0 --allow-empty-notes; tok=$(tokof)
[ -z "$tok" ] || run $REL start 0.2.0 --allow-empty-notes --plan "$tok" --approved "the owner said start it"
git -C "$R" rev-parse -q --verify release/0.2.0 >/dev/null || no "release start: rc=$rc: $(out)"
run $REL finish 0.2.0; tok=$(tokof); run $REL finish 0.2.0 --plan "$tok" --approved "the owner said finish it"; rf0="$rc $(out)"
run $DA suite run --at release/0.2.0 -- true; [ "$rc" = 0 ] || no "check of the release: rc=$rc: $(out)"
run $REL finish 0.2.0; tok=$(tokof); run $REL finish 0.2.0 --plan "$tok" --approved "the owner said finish it"
[ "${rf0%% *}" = 1 ] && [ "$rc $(out)" = "$rf0" ] && grep -q 'must have a passing run at the head of release/0.2.0' "$T/e" && ok "release finish refuses a head with only check lines exactly as one with no run" || no "release finish: $rc $(out) / $rf0"

# --- 6. the figures count the checks and the hand run apart; the suite entries are the runs of the verify verbs alone
run $DA history stats --json
[ "$rc" = 0 ] && [ "$(jq -r '[.suite_entries, .evidence.check.total.runs, .evidence.check.fail.runs, .evidence.hand.total.runs] | map(tostring) | join(" ")' "$T/o")" = "2 5 1 1" ] \
  && ok "history stats counts the checks and the hand run apart from the suite entries" || no "stats: $(cat "$T/o" "$T/e")"

# --- 7. what is refused before anything runs, and the usage
n=$(lines)
run $DA suite run --at no-such-rev -- touch "$T/ran"
[ "$rc" = 1 ] && saw '^qargi-refusal/1 \{"code":"suite-check-refused".*"verb":"suite run","project":"app".*"detail":"cause=rev-unknown"' \
  && saw "^  more: suite run --at: 'no-such-rev' names no commit in the repository of app" && [ ! -e "$T/ran" ] && [ "$(lines)" = "$n" ] && [ -z "$(leftover)" ] && [ "$(ls -A "$T/s/suite-queue")" = lock ] \
  && ok "a revision that names no commit is refused: nothing runs, no line, no worktree, nothing in the queue" || no "no rev: rc=$rc: $(out)"
QARGI_PROJECT=nope run $DA suite run --at develop -- touch "$T/ran"
[ "$rc" = 1 ] && saw '"detail":"cause=no-project"' && saw '^  more: suite run --at runs on the repository of a stored project' && [ ! -e "$T/ran" ] && [ "$(lines)" = "$n" ] && ok "outside a stored project a check is refused" || no "no project: rc=$rc: $(out)"
for args in "--at" "--at --" "--at -- true" "--at develop --at develop -- true" "--at -x -- true" "--at develop true"; do
  # shellcheck disable=SC2086  # the words of the case, on purpose
  run $DA suite run $args; [ "$rc" = 2 ] && saw 'usage: qargi suite run \[--expect MINUTES\] \[--at REV\] -- COMMAND' || no "usage '$args': rc=$rc: $(out)"
done
run $DA suite run -- echo --at develop; [ "$rc" = 0 ] && [ "$(cat "$T/o")" = "--at develop" ] && ok "--at after the -- is the command's own" || no "--at after --: $(out)"
run $DA suite run --expect 2 --at develop -- true; [ "$rc" = 0 ] && saw '^expected length: 2 min \(--expect\)$' && ok "--expect goes with --at" || no "expect: rc=$rc: $(out)"

# --- 8. the environment of a check is the one of the official run: the same variables, with verify.environment off and on
setcmd() { jq --arg c "$1" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"; }
setenv() { jq --argjson d "$1" '.verify = {environment: $d}' "$P" > "$P.new" && mv "$P.new" "$P"; python3 -I "$SE" approved set app "$1" --by test --state "$T/s" >/dev/null; }
# what differs by nature: the directory, the shell level, the path of the skip report; and PLAN_ARG and RESOLVED, two empty variables that feature.sh exports for
# its own helpers and that reach the suite of a verify with verify.environment off (the launcher drops them)
envof() { grep -Ev '^(PWD|OLDPWD|SHLVL|_|SUITE_SKIPS|PLAN_ARG|RESOLVED)=' "$1" | sort; }
cmp_env() { # WHAT: a verify and a check of feature/f, each writing its environment, compared
  setcmd "env > $T/env.verify"
  run env LEAK=secret $F verify f; [ "$rc" = 0 ] || no "$1: verify: rc=$rc: $(out)"
  run env LEAK=secret $DA suite run --at feature/f -- bash -c "env > $T/env.check"; [ "$rc" = 0 ] || no "$1: check: rc=$rc: $(out)"
  if [ -s "$T/env.check" ] && [ "$(envof "$T/env.verify")" = "$(envof "$T/env.check")" ]; then ok "$1: the check sees the environment the verify gives its suite"
  else no "$1: the environments differ: $(diff <(envof "$T/env.verify") <(envof "$T/env.check") | head -10)"; fi
}
cmp_env "verify.environment off"
setenv '{"cpu_quota":null,"env_pass":["LANG"],"env_set":{"VERIFY_X":"1"}}'
cmp_env "verify.environment on"
grep -qx 'VERIFY_X=1' "$T/env.check" && ! grep -q '^LEAK=' "$T/env.check" && saw '^verify.environment: on \(id [0-9a-f]{12}\): the command starts through the launcher$' \
  && [ "$(last .environment_id)" = "$(python3 -I "$SE" id '{"cpu_quota":null,"env_pass":["LANG"],"env_set":{"VERIFY_X":"1"}}')" ] \
  && ok "with verify.environment on the check starts through the launcher and its line has the environment id" || no "launcher: $(out); $(tail -1 "$H")"
# the names a waiver of feature verify sets, exported by the caller: a check ignores them, so nothing is waived and the launcher's route is its own
hf=$(git -C "$R" rev-parse feature/f)
run env ENV_WAIVE=signals,fds,tty ENV_CPU_CODE=not-a-code SE_CLAIM_ARGS=signals $DA suite run --at feature/f -- true
rep=$T/s/suite-logs/app.check-${hf:0:12}.env/suite.json
[ "$rc" = 0 ] && [ "$(jq -c '[.waived, .codes, ([.parts[]] | map(select(. == "waived-failed")))]' "$rep" 2>/dev/null)" = '[[],[],[]]' ] && [ ! -e "$T/s/verify-env-waivers" ] \
  && [ "$(last '[.entry_kind, .result] | join(" ")')" = "check pass" ] && ! saw 'waived' \
  && ok "ENV_WAIVE and ENV_CPU_CODE in the caller's environment waive nothing and change no route of the launcher" || no "exported waiver: rc=$rc: $(out); $(cat "$rep" 2>/dev/null)"
cp "$FREC" "$T/rec.before"
# the launcher's attempt refuses a part: a check takes no waiver, nothing runs and no line is written
mkdir -p "$T/fakebin"; cp "$ROOT/tests/fixtures/fake-systemd-run" "$T/fakebin/systemd-run"; chmod +x "$T/fakebin/systemd-run"
export FAKE_SYSTEMD_MODE_FILE=$T/mode FAKE_SYSTEMD_LOG=$T/fakelog
setenv '{"cpu_quota":"max"}'; echo old > "$T/mode"; n=$(lines)
run env PATH="$T/fakebin:$PATH" $DA suite run --at feature/f -- touch "$T/ran"
[ "$rc" = 1 ] && saw '"detail":"cause=environment"' && saw '^  more: verify-env-cpu-systemd-too-old: verify.environment cannot be applied to this check' && saw 'takes no waiver' && ! saw 'plan token' && [ ! -e "$T/ran" ] && [ "$(lines)" = "$n" ] && [ -z "$(leftover)" ] \
  && ok "a part the launcher's attempt refuses ends the check before anything runs, with no token and no line" || no "attempt refused: rc=$rc: $(out)"
# a scope that is not the run's own (the stand-in makes none): refused the same way, and the record of the branch is untouched
echo ok > "$T/mode"
run env PATH="$T/fakebin:$PATH" $DA suite run --at feature/f -- touch "$T/ran"
[ "$rc" = 1 ] && saw '"detail":"cause=environment"' && saw '^  more: verify-env-cpu-readback: verify.environment cannot be applied to this check' && [ ! -e "$T/ran" ] && [ "$(lines)" = "$n" ] && [ -z "$(leftover)" ] && cmp -s "$FREC" "$T/rec.before" \
  && ok "a scope the launcher cannot read back is refused before the command runs: no line, the record untouched" || no "readback: rc=$rc: $(out)"
jq 'del(.verify)' "$P" > "$P.new" && mv "$P.new" "$P"; python3 -I "$SE" approved set app null --by test --state "$T/s" >/dev/null

# --- 9. a check stopped while its command runs is interrupted, and leaves nothing behind
wts9=$(git -C "$R" worktree list --porcelain)
"$DA" suite run --at feature/f -- bash -c "touch $T/started; for _ in \$(seq 1500); do [ -e $T/go ] && break; sleep 0.02; done" >"$T/o" 2>"$T/e" &
pid=$!
for _ in $(seq 1500); do [ -e "$T/started" ] && break; sleep 0.02; done
kill -TERM "$pid"; touch "$T/go"; wait "$pid"; rc=$?
[ "$rc" = 143 ] && [ "$(last '[.entry_kind, .result, (.status | tostring)] | join(" ")')" = "check interrupted null" ] && [ -z "$(leftover)" ] && [ "$(git -C "$R" worktree list --porcelain)" = "$wts9" ] \
  && ok "a check stopped while its command runs is interrupted: its line says so and its worktree is removed" || no "interrupted: rc=$rc: $(out); $(tail -1 "$H")"

[ "$fail" = 0 ] && echo "all suite check tests passed"
exit "$fail"
