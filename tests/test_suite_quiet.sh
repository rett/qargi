#!/usr/bin/env bash
# The quiet start of a host (qargi suite quiet; lib/suite_queue.py quiet, lib/suite_queue.sh squeue_quiet; docs/reference/suite-queue.md#quiet-start): unset, the two
# verify verbs print, record and keep in the history what the tree before the setting did (tests/fixtures/suite-quiet-off.golden), also with the stand-ins of a busy
# host set; set, a verify that has the slot waits while the load per CPU is above the bound and is refused as suite-host-busy when the wait runs out, or at once below
# the free space, with nothing run, recorded or spent and the slot given back; an interrupt of the wait ends the verb with 130 or 143 in the same way, and the advice
# line after the line of the wait names what loads the host (here the commands of the stand-in QARGI_TEST_TOP). The load and the free space are stand-ins (QARGI_TEST_LOAD, QARGI_TEST_FREE_MIB), never
# the host's own; systemd-run is the stand-in tests/fixtures/fake-systemd-run. Scratch homes only.
# Run: tests/test_suite_quiet.sh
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
unset QARGI_TEST_LOAD QARGI_TEST_FREE_MIB
mkdir -p "$HOME" "$T/c/projects" "$T/s"
R=$T/app; git init -q -b master "$R"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git -C "$R" checkout -q -b parked
P=$T/c/projects/app.json
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "true"' > "$P"
cd "$T" || exit 1   # outside any run directory: a verb run from below one is a member run
F="$DA feature"; REL="$DA release"; Q="$DA suite quiet"
FREC=$T/s/releases/app-feature_f.json; DREC=$T/s/releases/app-develop.json; HF=$T/s/history/app.jsonl
setcmd() { jq --arg c "$1" '.test_command = $c' "$P" > "$P.new" && mv "$P.new" "$P"; }
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
# hcount: the entries of the whole-suite runs (of the verify verbs) in the history; a run by hand (qargi suite run) leaves a line of kind hand, which is none
hcount() { if [ -f "$HF" ]; then jq -s '[.[] | select(.entry_kind == "suite")] | length' "$HF"; else echo 0; fi; }
$F start f >/dev/null 2>&1

# --- 1. unset: what the tree before the setting printed, recorded and kept in the history, byte for byte (normalised: the scratch directory, a sha, the times)
# OFF_GOLDEN_WRITE=FILE OFF_GOLDEN_ONLY=1 writes the file from the tree under test: only a deliberate change of what the verbs print without the setting may do that.
offscen() {
  say() { echo "### $*"; "$DA" "$@" 2>&1; echo "rc=$?"; }
  setcmd "echo suite-ran"
  say feature verify f; say feature status f; say release verify 0.2.0; say release status 0.2.0
  echo "### records"; jq -S 'del(.at, .seconds)' "$FREC" "$DREC"
  setcmd "echo before-fail; exit 3"
  say feature verify f; say release verify 0.2.0
  echo "### records"; jq -S 'del(.at, .seconds)' "$FREC" "$DREC"
  echo "### history"; jq -cS 'del(.id, .started, .ended, .seconds, .load_start, .load_end, .log)' "$HF"
  echo "### state"; (cd "$T/s" && find . -mindepth 1 -maxdepth 2 | sort | grep -v -e '^./audit' -e '^./ref-journal' -e '^./marshal' -e '^./locks' -e '^./leases' -e '^./suite-queue/quiet.json$')
}
offnorm() { sed -e '/^  lead: /d' -e "s#$T#TMP#g" -e 's/[0-9a-f]\{7,40\}/SHA/g' -e 's/ran [0-9TZ:-]*/ran AT/g' -e 's/took [0-9][0-9]*s/took Ns/g' -e 's/([0-9][0-9]*s)/(Ns)/g' \
  -e 's/[0-9]\{4\}-[0-9][0-9]-[0-9][0-9][T ][0-9][0-9]:[0-9][0-9]\(:[0-9][0-9]\)\{0,1\}Z\{0,1\}/AT/g'; }
# each scenario starts from the same state and repository
cp -a "$T/s" "$T/s0"; cp -a "$R" "$T/r0"
restore() { rm -rf "$T/s" "$R"; cp -a "$T/s0" "$T/s"; cp -a "$T/r0" "$R"; }
if [ -n "${OFF_GOLDEN_WRITE:-}" ]; then offscen 2>&1 | offnorm > "$OFF_GOLDEN_WRITE"; [ -z "${OFF_GOLDEN_ONLY:-}" ] || exit 0; restore; fi
offscen 2>&1 | offnorm > "$T/off.a"
if diff -u "$ROOT/tests/fixtures/suite-quiet-off.golden" "$T/off.a" > "$T/off.diff"; then ok "unset: output, records and history are those of the tree before the setting"; else no "unset differs from the golden: $(cat "$T/off.diff")"; fi
restore; QARGI_TEST_LOAD=$T/no-such-file QARGI_TEST_FREE_MIB=0 offscen 2>&1 | offnorm > "$T/off.b"
diff -u "$T/off.a" "$T/off.b" > "$T/off.diff" && ok "unset: the stand-ins of a busy host change nothing, and are not read (the load names no file)" || no "unset with stand-ins: $(cat "$T/off.diff")"
restore; echo 0.40 > "$T/load"; $Q --load 0.5 --wait 30 --free-mib 10 >/dev/null
QARGI_TEST_LOAD=$T/load QARGI_TEST_FREE_MIB=11 offscen 2>&1 | offnorm > "$T/off.c"
diff -u "$T/off.a" "$T/off.c" > "$T/off.diff" && ok "set on a quiet host: nothing is printed or recorded beyond what an unset host has" || no "set and quiet: $(cat "$T/off.diff")"
$Q --off >/dev/null

# --- 2. the verb: show, set, remove, and the values it takes
run $Q
[ "$rc" = 0 ] && [ "$(cat "$T/o")" = "suite quiet: off: a whole-suite run starts as soon as it has the slot" ] && ok "unset by default, and the verb says so" || no "show off: rc=$rc $(out)"
run $Q --load 0.5 --wait 300 --free-mib 4096
want="suite quiet: on: a feature verify, release verify or suite serve that has the slot waits up to 300 s while the 1-minute load per CPU is above 0.5, then is refused (suite-host-busy); it is refused at once when the scratch filesystem of the run has less than 4096 MiB free"
{ [ "$rc" = 0 ] && [ "$(cat "$T/o")" = "$want" ] && [ "$(stat -c %a "$T/s/suite-queue/quiet.json")" = 600 ] \
    && [ "$(jq -cS . "$T/s/suite-queue/quiet.json")" = '{"free_mib":4096,"load_per_cpu":"0.5","schema":1,"wait_s":300}' ]; } \
  && ok "set: it says what it does, in a file of the queue directory of mode 600" || no "set: rc=$rc $(out) $(cat "$T/s/suite-queue/quiet.json")"
run $Q; [ "$(cat "$T/o")" = "$want" ] && ok "show prints the setting" || no "show on: $(out)"
bad=''
for args in "--load 0 --wait 1" "--load 64.01 --wait 1" "--load 1.234 --wait 1" "--load .5 --wait 1" "--load 0.5 --wait -1" "--load 0.5 --wait 86401" "--load 0.5 --wait 1 --free-mib 0" \
            "--load 0.5" "--wait 3" "--off --load 0.5" "--json" "--load" "--bogus"; do
  # shellcheck disable=SC2086  # the words of the case
  $Q $args >/dev/null 2>&1; r=$?; [ "$r" = 2 ] || bad+=" [$args: $r]"
done
{ [ -z "$bad" ] && [ "$(jq -c .wait_s "$T/s/suite-queue/quiet.json")" = 300 ]; } && ok "a value out of range, a lone --load or --wait, --off with a bound and an unknown option are usage errors (exit 2) that change nothing" || no "usage:$bad"
run $Q --off; { [ "$rc" = 0 ] && [ ! -e "$T/s/suite-queue/quiet.json" ] && [ "$(cat "$T/o")" = "suite quiet: off: a whole-suite run starts as soon as it has the slot" ]; } && ok "--off removes it" || no "off: $(out)"
run $Q --off; [ "$(cat "$T/o")" = "suite quiet: off: a whole-suite run starts as soon as it has the slot (it was off)" ] && ok "--off again says it was off" || no "off again: $(out)"

# --- 3. set on a busy host: the wait, its line and the refusal, with nothing run, recorded or spent
setcmd "echo suite-ran; touch $T/ran"
$F start g >/dev/null 2>&1; GREC=$T/s/releases/app-feature_g.json
echo 0.90 > "$T/load"; export QARGI_TEST_LOAD=$T/load
$Q --load 0.5 --wait 2 >/dev/null
hn=$(hcount); rm -f "$T/ran"; t0=$SECONDS
run $F verify g; took=$((SECONDS - t0))
{ [ "$rc" = 1 ] && [ "$took" -ge 2 ] && [ "$(grep -c '^qargi: suite host: ' "$T/e")" = 1 ] \
    && grep -Eq '^qargi: suite host: the 1-minute load is 0\.90 per CPU, above the 0\.5 of qargi suite quiet: this run waits for it to fall, until [0-9]{2}:[0-9]{2}:[0-9]{2} at the latest$' "$T/e"; } \
  && ok "a verify that has the slot prints one line that says what it waits for and until when, and waits the bound" || no "wait line: rc=$rc took=$took $(out)"
{ grep -q '^qargi-refusal/1 {.*"code":"suite-host-busy"' "$T/e" && grep -q '"exit":1' "$T/e" && grep -q '"verb":"feature verify"' "$T/e" \
    && grep -q '^qargi: refused \[suite-host-busy\] feature verify did not start its suite: this host is busy (load) by the quiet start of qargi suite quiet, and the slot was given back' "$T/e" \
    && grep -q '^  more: the 1-minute load was 0\.90 per CPU after 2 s of waiting, above the 0\.5 of qargi suite quiet; nothing was run, recorded or counted as an attempt, and no waiver was spent$' "$T/e"; } \
  && ok "then it is refused as suite-host-busy (exit 1), and the more line says what was found and the bound" || no "refusal: $(out)"
{ [ ! -e "$T/ran" ] && [ "$(hcount)" = "$hn" ] && [ ! -e "$GREC" ] && [ ! -e "$T/s/suite-logs/app.feature-g.log" ] && [ ! -e "$T/s/busy/app.verify.g.pid" ] \
    && [ "$(cd "$T/s/suite-queue" && ls | paste -sd' ')" = "lock quiet.json" ] && [ "$($DA suite status --json | jq -r .state)" = free ]; } \
  && ok "nothing ran or was recorded: no history entry, no record, no log, no busy mark, the slot free and no waiter left" || no "after the refusal: ran=$(ls "$T/ran" 2>&1) $(hcount)/$hn $(ls "$T/s/suite-queue") $($DA suite status 2>&1)"
run $REL verify 0.2.1
{ [ "$rc" = 1 ] && grep -q '"code":"suite-host-busy"' "$T/e" && grep -q '"verb":"release verify"' "$T/e" && grep -q '^qargi: refused \[suite-host-busy\] release verify did not start' "$T/e" && [ "$(hcount)" = "$hn" ] && [ ! -e "$T/ran" ]; } \
  && ok "release verify is held back and refused the same way" || no "release verify: rc=$rc $(out)"
$Q --load 0.5 --wait 0 >/dev/null; run $F verify g
{ [ "$rc" = 1 ] && grep -q '"code":"suite-host-busy"' "$T/e" && ! grep -q '^qargi: suite host: ' "$T/e" && grep -q 'after 0 s of waiting' "$T/e"; } \
  && ok "--wait 0 refuses at once, without the line of the wait" || no "wait 0: rc=$rc $(out)"
run $DA suite run -- true; [ "$rc" = 0 ] && ok "suite run, a run by hand, is never held back" || no "suite run: rc=$rc $(out)"

# the load falls while it waits: the run goes on at once and passes, with the one line
$Q --load 0.5 --wait 60 >/dev/null; rm -f "$T/ran"; t0=$SECONDS
: >"$T/e"   # emptied here: the verb empties it only once it runs, and the wait below must not read the line of an earlier case
$F verify g >"$T/o" 2>"$T/e" & pv=$!
wait_until 'grep -q "^qargi: suite host: " "$T/e"' 30 || no "no line of the wait: $(out)"
echo 0.20 > "$T/load"; wait "$pv"; rc=$?; took=$((SECONDS - t0))
{ [ "$rc" = 0 ] && [ -e "$T/ran" ] && [ "$took" -lt 30 ] && [ "$(grep -c '^qargi: suite host: ' "$T/e")" = 1 ] && grep -q '^full suite: pass at ' "$T/o" && [ "$(hcount)" = $((hn + 1)) ] \
    && [ "$(jq -r .result "$GREC")" = pass ]; } \
  && ok "once the load is at the bound the run goes on and passes, printing the line once" || no "fall: rc=$rc took=$took ran=$(ls "$T/ran" 2>&1) $(out)"
[ "$(jq -rs '[.[] | select(.entry_kind == "suite" and .name == "g")] | map(.attempt) | join(",")' "$HF")" = 1 ] && ok "the refused runs counted no attempt" || no "attempts: $(cat "$HF")"

# an interrupt of the wait (the check ended by SIGTERM or SIGINT, 143 or 130) ends the verb with that status, the slot given back and nothing run or recorded;
# the advice line after the line of the wait names the commands of the stand-in QARGI_TEST_TOP when no other run is known
echo "cc1 make python3 ld" > "$T/top"
# below PID: the check of the quiet start that the verb PID started (its command line names suite_queue.py quiet and this state), found by the parent links in /proc
quiet_check_of() {
  local p a c
  for p in /proc/[0-9]*; do
    c=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null) || continue
    case $c in *"/suite_queue.py quiet --state $T/s "*) ;; *) continue;; esac
    a=${p#/proc/}
    while [ -n "$a" ] && [ "$a" -gt 1 ]; do
      [ "$a" != "$1" ] || { echo "${p#/proc/}"; return 0; }
      a=$(awk '/^PPid:/ {print $2}' "/proc/$a/status" 2>/dev/null)
    done
  done
  return 1
}
for sig in TERM INT; do
  $Q --load 0.5 --wait 60 >/dev/null; echo 0.90 > "$T/load"; hn=$(hcount); rm -f "$T/ran"; cp "$GREC" "$T/grec.before"; : >"$T/e"
  QARGI_TEST_TOP=$T/top $F verify g >"$T/o" 2>"$T/e" & pv=$!
  wait_until 'grep -q "^  loading this host (advice): " "$T/e"' 30 || no "no line of the wait and its advice ($sig): $(out)"   # the last line before the wait: the check is there to interrupt
  qp=$(quiet_check_of "$pv")
  if [ -n "$qp" ]; then kill -"$sig" "$qp"; else no "no check to interrupt ($sig)"; fi
  wait "$pv"; rc=$?; want=143; [ "$sig" = TERM ] || want=130
  { [ "$rc" = "$want" ] && ! grep -q 'could not be checked' "$T/e" && ! grep -q 'suite-host-busy' "$T/e" && [ ! -e "$T/ran" ] && [ "$(hcount)" = "$hn" ] && cmp -s "$GREC" "$T/grec.before" \
      && [ ! -e "$T/s/busy/app.verify.g.pid" ] && [ "$($DA suite status --json | jq -r .state)" = free ] && [ "$(cd "$T/s/suite-queue" && ls | paste -sd' ')" = "lock quiet.json" ]; } \
    && ok "an interrupt of the wait (SIG$sig) ends the verb with $want, the slot free and nothing run or recorded" || no "interrupt $sig: rc=$rc check=$qp $(out)"
  if [ "$sig" = TERM ]; then
    { grep -qx '  loading this host (advice): no other whole-suite or member run of qargi; the commands that use the most CPU now: cc1, make, python3' "$T/e" \
        && [ "$(grep -c '^qargi: suite host: ' "$T/e")" = 1 ]; } && ok "the advice line after it names three commands of the stand-in, by name" || no "advice: $(out)"
  fi
done
$Q --off >/dev/null; echo 0.10 > "$T/load"

# the free space: refused at once, the load above the bound not waited for (no line of the wait); the scratch filesystem is the one TMPDIR names
mkdir -p "$T/scratch"; echo 0.90 > "$T/load"; $Q --load 0.5 --wait 60 --free-mib 100 >/dev/null; hn=$(hcount); rm -f "$T/ran"
TMPDIR=$T/scratch QARGI_TEST_FREE_MIB=99 run $F verify g
{ [ "$rc" = 1 ] && grep -q '^qargi: refused \[suite-host-busy\] feature verify did not start its suite: this host is busy (free-space)' "$T/e" \
    && grep -q "^  more: the scratch filesystem of the run ($T/scratch) has 99 MiB free, below the 100 MiB of qargi suite quiet; nothing was run" "$T/e" \
    && ! grep -q '^qargi: suite host: ' "$T/e" && grep -q 'after 0 s of waiting\|waited=0' "$T/e" && [ ! -e "$T/ran" ] && [ "$(hcount)" = "$hn" ]; } \
  && ok "below the free space it is refused at once, naming the scratch filesystem, with nothing run or recorded" || no "free: rc=$rc $(out)"
echo 0.10 > "$T/load"; QARGI_TEST_FREE_MIB=100 run $F verify g; [ "$rc" = 0 ] && [ -e "$T/ran" ] && ok "at the free space it runs" || no "free at bound: rc=$rc $(out)"

# a file that qargi suite quiet did not write stops the run, with nothing run: a host that set a bound is never run as one without it
echo '{"schema": 1}' > "$T/s/suite-queue/quiet.json"; hn=$(hcount); rm -f "$T/ran"
run $F verify g
{ [ "$rc" = 1 ] && grep -q "qargi: suite quiet: the quiet setting $T/s/suite-queue/quiet.json is not one that qargi suite quiet writes" "$T/e" && [ ! -e "$T/ran" ] && [ "$(hcount)" = "$hn" ] \
    && [ "$($DA suite status --json | jq -r .state)" = free ]; } && ok "a setting that cannot be read stops the run with nothing run or recorded, and the slot free" || no "bad file: rc=$rc $(out)"
run $Q; [ "$rc" = 1 ] && ok "and the verb that shows it says so (exit 1)" || no "show bad: rc=$rc $(out)"
rm -f "$T/s/suite-queue/quiet.json"; ln -s "$T/load" "$T/s/suite-queue/quiet.json"; run $F verify g
{ [ "$rc" = 1 ] && grep -q 'the quiet setting .* cannot be read' "$T/e" && [ ! -e "$T/ran" ]; } && ok "a link in its place is not read" || no "link: rc=$rc $(out)"
rm -f "$T/s/suite-queue/quiet.json"

# --- 4. the waiver of verify.environment is not spent by the refusal: the same token and words serve the run that follows
mkdir -p "$T/fakebin"; cp "$ROOT/tests/fixtures/fake-systemd-run" "$T/fakebin/systemd-run"; chmod +x "$T/fakebin/systemd-run"
export FAKE_SYSTEMD_MODE_FILE=$T/mode FAKE_SYSTEMD_LOG=$T/fakelog; echo nouser > "$T/mode"
PATH=$T/fakebin:$PATH; export PATH
jq --argjson d '{"cpu_quota":"max"}' '.verify = {environment: $d}' "$P" > "$P.new" && mv "$P.new" "$P"
python3 -I "$SE" approved set app '{"cpu_quota":"max"}' --by test --state "$T/s" >/dev/null
run $F verify g; tok=$(tokof "$(out)")
[ -n "$tok" ] && grep -q 'verify-env-cpu-no-user-manager' "$T/e" && ok "the launcher's refusal gives a token for the waiver" || no "no token: rc=$rc $(out)"
echo 0.90 > "$T/load"; $Q --load 0.5 --wait 0 >/dev/null; na=$(grep -c 'verify:environment-waived' "$T/s/audit.log" 2>/dev/null); rm -f "$T/ran"
run $F verify g --waive-environment cpu --plan "$tok" --approved "the owner said run it without the scope"
{ [ "$rc" = 1 ] && grep -q '"code":"suite-host-busy"' "$T/e" && [ "$(grep -c 'verify:environment-waived' "$T/s/audit.log" 2>/dev/null)" = "$na" ] && [ ! -e "$T/ran" ]; } \
  && ok "a waived run that the quiet start refuses spends no waiver (no audit line)" || no "waiver spent: rc=$rc $(out)"
$Q --off >/dev/null
run $F verify g --waive-environment cpu --plan "$tok" --approved "the owner said run it without the scope"
{ [ "$rc" = 0 ] && [ -e "$T/ran" ] && [ "$(grep -c 'verify:environment-waived' "$T/s/audit.log")" = $((na + 1)) ]; } && ok "the same token and words then serve the run" || no "waiver after: rc=$rc $(out)"

[ "$fail" = 0 ] && echo "all suite quiet tests passed"
exit "$fail"
