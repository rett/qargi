#!/usr/bin/env bash
# qargi gate, the exact-tree gate (check-record/1, lib/gate.py): the command surface qargi puts around the spec. The conformance suite
# (tests/conformance/check-record, run through tests/test_check_record_conformance.sh) holds the spec's own cases; this test holds what
# is qargi's: the verbs reach lib/gate.py through bin/qargi with exec (no process stays between the caller and the gate), the usage
# errors exit 2, the help and the key verb, a run under the none profile that passes, is not run again and is read back by check (which
# writes nothing), a fail, a SIGTERM that leaves the pending record only (no fail of the gate's own, no status line) and is then
# settled by the next run and by gc-subjects, a damaged fresh clone that is an aborted run (error, exit 1), the test switch that makes the
# overlay probe fail (QARGI_GATE_TEST_NO_OVERLAY=1, where unprivileged namespaces work), --remote and merge refused as usage errors
# while lib/gate_refs.py and lib/gate_merge.py are absent, and the guard: a member may run gate check only. Offline, hermetic.
# Run: bash tests/test_gate.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
Q=$ROOT/bin/qargi
CRD=$ROOT/tests/conformance/check-record
cd "$T" || exit 1
export QARGI_CONF=$T/conf QARGI_STATE=$T/state
mkdir -p "$QARGI_CONF" "$QARGI_STATE" "$T/keys" "$T/P" "$T/pr" "$T/cache"
cp "$CRD/keys/k-good" "$CRD/keys/k-good.pub" "$T/keys/" && chmod 600 "$T/keys/k-good"
KEY=$T/keys/k-good
L=$T/L; R=$T/r; P=$T/P; PR=$T/pr
run() { "$@" >"$T/o" 2>"$T/e"; RC=$?; LAST=$(tail -n 1 "$T/o"); }
shown() { sed 's/^/    | /' "$T/o" "$T/e" | tail -n 12; }
word() { [[ $LAST =~ ^check-record/1\ $1\  ]]; }

# --- the repository: a base B0 whose trust set lists k-good, the profiles none, default and ov (an overlay bind) and the env none
g() { env GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.invalid git -C "$R" "$@"; }
read -r typ k comment < "$CRD/keys/k-good.pub"
SHA_NONE=$(python3 -I "$CRD/profile.py" builtin none)
SHA_DEFAULT=$(python3 -I "$CRD/profile.py" builtin default --dir "$P")
SHA_OV=$(python3 -I "$CRD/profile.py" write ov --dir "$P" --bind "overlay:$T/cache")
git init -q -b main "$R"
mkdir -p "$R/.check-record"
printf '%s namespaces="check-record/1" %s %s\n' "$comment" "$typ" "$k" > "$R/.check-record/allowed_signers"
printf 'none %s\ndefault %s\nov %s\n' "$SHA_NONE" "$SHA_DEFAULT" "$SHA_OV" > "$R/.check-record/sandbox_profiles"
printf 'none\n' > "$R/.check-record/envs"
printf 'build/\n' > "$R/.gitignore"
g add -A && g commit -qm base
B0=$(g rev-parse HEAD)
echo one > "$R/one.txt"; g add -A && g commit -qm subject
S1=$(g rev-parse HEAD); TREE_S1=$(g rev-parse 'HEAD^{tree}')
echo a > "$T/cache/a"
printf 'a true\n' > "$T/pass"; printf 'a false\n' > "$T/fail"; SLP=30.$$; printf 'a sleep %s\n' "$SLP" > "$T/slow"; printf 'a test -f one.txt\n' > "$T/other"
gate() { "$Q" gate "$@"; }
std() { local v=$1; shift; gate "$v" --repo "$R" --ledger "$L" --private-root "$PR" "$@"; }
runner() { std run --key "$KEY" --profiles "$P" "$@"; }
records() { find "$L" -name '[0-9][0-9][0-9][0-9].*.json' 2>/dev/null | sort; }
results() { local f; for f in $(records); do jq -r .result "$f"; done | paste -sd' ' -; }
subjects() { g for-each-ref --format='%(refname)' refs/check-record/subject/ | wc -l; }

# --- 1. usage errors exit 2, before anything is read or written
for args in "" "frob" "run --frob x" "run --repo" "run --repo $R --repo $R" "check --sandbox none --repo $R" "gc-subjects" "run --force --repo $R" \
            "check --repo $R --checks $T/pass -- true" "run extra"; do
  # shellcheck disable=SC2086
  run gate $args
  [ "$RC" = 2 ] && ok "usage error: gate $args" || { no "gate $args exits 2 (rc=$RC)"; shown; }
done
[ ! -e "$L" ] && ok "no usage error wrote a ledger" || no "a usage error made $L"

# --- 2. help, and the verb table the help reads
run "$Q" gate --help
{ [ "$RC" = 0 ] && grep -q 'gate run' "$T/o" && grep -q 'gc-subjects' "$T/o"; } && ok "qargi gate --help shows the verbs" || { no "gate --help (rc=$RC)"; shown; }
run "$Q" gate run --help
{ [ "$RC" = 0 ] && grep -q -- '--checks' "$T/o" && grep -q -- '--sandbox' "$T/o"; } && ok "qargi gate run --help shows its options" || { no "gate run --help (rc=$RC)"; shown; }

# --- 3. key: the signer of a key file, the line for allowed_signers
run gate key --key "$KEY"
{ [ "$RC" = 0 ] && grep -qx 'principal qargi-00000000000000a1' "$T/o" && grep -q 'namespaces="check-record/1"' "$T/o"; } \
  && ok "gate key prints the principal and the allowed_signers line" || { no "gate key (rc=$RC)"; shown; }
chmod 644 "$KEY"; run gate key --key "$KEY"; chmod 600 "$KEY"
[ "$RC" = 2 ] && ok "gate key refuses a key that others can read" || { no "gate key of a 0644 key (rc=$RC)"; shown; }

# --- 4. check before any run writes nothing
run std check --commit "$S1" --checks "$T/pass"
{ [ "$RC" = 1 ] && word none && [ ! -e "$L" ]; } && ok "check of a key never run is none and creates no ledger" || { no "check before a run (rc=$RC)"; shown; }

# --- 5. exec: the process started as bin/qargi is the gate itself, no shell stays in between
"$Q" gate run --repo "$R" --ledger "$L" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --checks "$T/slow" --sandbox none >"$T/bg.o" 2>"$T/bg.e" &
BG=$!
pending_there() { [ "$(records | wc -l)" = 1 ] && pgrep -fx "sleep $SLP" >/dev/null; }
if wait_until pending_there 20; then
  comm=$(cat "/proc/$BG/comm" 2>/dev/null)
  case $comm in python*) ok "bin/qargi execs the gate: pid $BG is $comm";; *) no "pid $BG is $comm, not the gate";; esac
  [ "$(subjects)" = 1 ] && ok "the running gate holds its subject ref" || no "subject refs while running: $(subjects)"
  # --- 6. SIGTERM: the gate stops its step and leaves only the pending record, with no status line of its own
  kill -TERM "$BG"; wait "$BG"; rc=$?
  { [ "$rc" = 143 ] && [ "$(results)" = pending ] && ! grep -q '^check-record/1' "$T/bg.o"; } \
    && ok "SIGTERM exits 143 and leaves the pending record only" || { no "SIGTERM: rc=$rc records=[$(results)]"; cat "$T/bg.o" "$T/bg.e"; }
  wait_until '! pgrep -fx "sleep $SLP" >/dev/null' 5 && ok "the step died with the gate" || no "the sleep of the step outlived the gate"
  [ "$(subjects)" = 1 ] && ok "the subject ref of the dead run stays (its run has no ending record)" || no "subject refs after SIGTERM: $(subjects)"
  run gate gc-subjects --repo "$R" --ledger "$L"
  { [ "$RC" = 0 ] && [ "$LAST" = "check-record/1 gc-subjects removed=0 kept=1" ]; } && ok "gc-subjects keeps the ref of a run with no ending record" || { no "gc-subjects (rc=$RC)"; shown; }
  run std check --commit "$S1" --checks "$T/slow"
  { [ "$RC" = 1 ] && word fail; } && ok "check reads a dead pending record as fail" || { no "check after SIGTERM (rc=$RC)"; shown; }
  run runner --commit "$S1" --checks "$T/slow" --sandbox none
  { [ "$RC" = 1 ] && word fail && [ "$(results)" = "pending fail" ]; } \
    && ok "the next run settles the dead pending record with an interrupted fail" || { no "run after SIGTERM (rc=$RC) [$(results)]"; shown; }
  [ "$(jq -r .reason "$(records | tail -n 1)")" = interrupted ] && ok "its reason is interrupted" || no "reason $(jq -r .reason "$(records | tail -n 1)")"
  run gate gc-subjects --repo "$R" --ledger "$L"
  { [ "$RC" = 0 ] && [ "$LAST" = "check-record/1 gc-subjects removed=1 kept=0" ] && [ "$(subjects)" = 0 ]; } \
    && ok "gc-subjects then removes the ref" || { no "gc-subjects after the ending record (rc=$RC)"; shown; }
else
  no "the slow run did not reach its step: $(cat "$T/bg.o" "$T/bg.e")"; kill -KILL "$BG" 2>/dev/null; wait "$BG" 2>/dev/null
fi
rm -rf "$L"

# --- 7. a run that passes, is not run again, and is read back by check
run runner --commit "$S1" --checks "$T/pass" --sandbox none
{ [ "$RC" = 0 ] && word pass && [[ $LAST == *" tree=$TREE_S1 base=$B0 "* ]] && [ "$(results)" = "pending pass" ]; } \
  && ok "run under none passes, with the pending and the final record" || { no "run pass (rc=$RC) [$(results)]"; shown; }
[ "$(subjects)" = 0 ] && ok "the run deleted its subject ref" || no "subject refs after a run: $(subjects)"
[ -z "$(ls -A "$PR")" ] && ok "the run removed its private directory" || no "left in the private root: $(ls -A "$PR")"
before=$(records)
run runner --commit "$S1" --checks "$T/pass" --sandbox none
{ [ "$RC" = 0 ] && word pass && [ "$(records)" = "$before" ]; } && ok "a second run of a passed key writes nothing" || { no "rerun (rc=$RC)"; shown; }
run std check --commit "$S1" --checks "$T/pass"
{ [ "$RC" = 0 ] && word pass && [ "$(records)" = "$before" ]; } && ok "check reads the pass and writes nothing" || { no "check pass (rc=$RC)"; shown; }
run std check --commit "$S1" --checks "$T/other"
{ [ "$RC" = 1 ] && word none; } && ok "check of other checks (another digest) is none" || { no "check other digest (rc=$RC)"; shown; }

# --- 8. a run that fails
run runner --commit "$S1" --checks "$T/fail" --sandbox none
{ [ "$RC" = 1 ] && word fail; } && ok "a failing step is a fail, exit 1" || { no "run fail (rc=$RC)"; shown; }
run std check --commit "$S1" --checks "$T/fail"
{ [ "$RC" = 1 ] && word fail; } && ok "check reads the fail" || { no "check fail (rc=$RC)"; shown; }

# --- 9. a fresh clone that cannot be checked out clean is an aborted run (error, exit 1), found by the clean check
echo gone > "$R/gone.txt"; g add -A && g commit -qm 'subject with a lost blob'
S2=$(g rev-parse HEAD); TREE_S2=$(g rev-parse "HEAD^{tree}"); blob=$(g rev-parse HEAD:gone.txt)
g reset -q --hard "$S1"
rm -f "$R/.git/objects/${blob:0:2}/${blob:2}"
run runner --commit "$S2" --checks "$T/pass" --sandbox none
{ [ "$RC" = 1 ] && word error && grep -q 'not clean' "$T/e"; } && ok "a clone missing a blob is found by the clean check: an aborted run, error, exit 1" || { no "damaged clone (rc=$RC)"; shown; }
last=$(find "$L/check-record-1/$TREE_S2" -name "[0-9][0-9][0-9][0-9].*.json" | sort | tail -n 1)
{ [ "$(jq -r .result "$last")" = aborted ] && [ "$(jq -r .reason "$last")" = infrastructure ]; } \
  && ok "the aborted record has reason infrastructure" || no "aborted record: $(jq -c '{result,reason}' "$last")"

# --- 10. sandboxed runs, where unprivileged namespaces work
if command -v bwrap >/dev/null && bwrap --unshare-user --unshare-pid --dev-bind / / true 2>/dev/null; then
  run runner --commit "$S1" --checks "$T/other" --sandbox default
  { [ "$RC" = 0 ] && word pass; } && ok "a run under the default profile passes" || { no "sandboxed run (rc=$RC)"; shown; }
  before=$(records)
  run env QARGI_GATE_TEST_NO_OVERLAY=1 "$Q" gate run --repo "$R" --ledger "$L" --private-root "$PR" --key "$KEY" --profiles "$P" \
    --commit "$S1" --checks "$T/pass" --sandbox ov
  { [ "$RC" = 2 ] && [ "$(records)" = "$before" ]; } && ok "QARGI_GATE_TEST_NO_OVERLAY=1 refuses an overlay profile, exit 2, ledger untouched" \
    || { no "overlay refusal (rc=$RC)"; shown; }
else
  echo "skip sandboxed runs: unprivileged namespaces (bwrap) are not available here"
fi

# --- 11. --remote and merge, while their modules are absent
if [ ! -f "$ROOT/lib/gate_refs.py" ]; then
  run runner --commit "$S1" --checks "$T/pass" --sandbox none --remote origin
  [ "$RC" = 2 ] && ok "--remote without lib/gate_refs.py is a usage error" || { no "--remote (rc=$RC)"; shown; }
else
  echo "skip --remote refusal: lib/gate_refs.py is present"
fi
if [ ! -f "$ROOT/lib/gate_merge.py" ]; then
  run gate merge --repo "$R" --ledger "$L" --key "$KEY" --checks "$T/pass" --sandbox none --into main --from main -- true '{expect-tree}'
  { [ "$RC" = 2 ] && grep -q gate_merge "$T/e"; } && ok "merge without lib/gate_merge.py is a usage error" || { no "merge (rc=$RC)"; shown; }
else
  echo "skip merge refusal: lib/gate_merge.py is present"
fi

# --- 12. the guard: a member runs gate check only
guard() { jq -nc --arg c "$1" '{tool_name:"Bash", tool_input:{command:$c}, cwd:"/"}' | HOME=$T/gh QARGI_CONF=$T/gc "$Q" __guard >"$T/g" 2>&1; }
mkdir -p "$T/gh" "$T/gc"
gok=1; for c in "qargi gate check --repo . --checks c" "qargi gate check --repo r --commit HEAD --checks c --remote origin" "qargi gate --help" \
               "python3 -I $ROOT/lib/gate.py check --repo ."; do
  guard "$c" || { gok=0; no "the guard refused: $c ($(cat "$T/g"))"; }; done
[ "$gok" = 1 ] && ok "the guard allows gate check"
gok=1; for c in "qargi gate run --repo . --checks c" "qargi gate merge --repo . -- true" "qargi gate gc-subjects --repo ." "qargi gate key" \
               "qargi gate run --help" "/opt/q/bin/qargi gate run" "echo run | xargs qargi gate" "echo x | xargs qargi gate check" "v=run; qargi gate \$v" \
               "python3 -I $ROOT/lib/gate.py run --repo ." "python3 $ROOT/lib/gate.py key" "python3 -I $ROOT/lib/gate_merge.py" "bash -c 'qargi gate run'"; do
  if guard "$c"; then gok=0; no "the guard allowed: $c"
  elif ! grep -q 'member-lead-verb' "$T/g"; then gok=0; no "refused without its code: $c ($(cat "$T/g"))"; fi
done
[ "$gok" = 1 ] && ok "the guard refuses gate run, merge, gc-subjects and key (member-lead-verb), by name and through xargs"

exit "$fail"
