#!/usr/bin/env bash
# qargi feature verify NAME --on DEST (docs/reference/suite-serve.md; lib/suite_on.sh, lib/suite_remote.py) and what a finish makes of the pass it takes. One host stands for
# both: a stand-in `ssh` on the PATH runs the remote command under a second configuration, state and clone, and keeps what it was called with. No ssh and no network.
#   preflight      each refusal before the run leaves no bundle, no record, no history line and nothing on the other side
#   counting       a pass that holds every rule becomes the record; each rule refuses on its own, with a document signed by the key of the other side
#   newest run     what is taken from the other side and what runs again; --again; a fail refuses nothing later
#   waiting        a question that is not answered is asked again, a start whose answer is lost, an interrupt
#   finish         the plan, what an edited record or a removed signer does before the plan, in the gate of the merge and on a completion; what develop keeps
# Run: tests/test_suite_on.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; ROOT=$PWD DA=$PWD/bin/qargi; NS=qargi-suite-run/1
CB=$T/b/c SB=$T/b/s RB=$T/b/app CTL=$T/ctl SA=$T/s R=$T/app O=$T/origin.git
stop_runs() { local f p; for f in "$SB"/suite-remote/*/*/lock/pid; do { read -r p _ < "$f"; } 2>/dev/null && kill -KILL -- "-$p" 2>/dev/null; done; }   # a run outlives its caller
trap 'stop_runs; kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_CONF=$T/c QARGI_STATE=$SA QARGI_PROJECT=app QARGI_LEAD=lead-one QARGI_ON_POLL="0.2 0.2"
mkdir -p "$HOME" "$T/c/projects" "$SA" "$CB/projects" "$SB" "$CTL" "$T/bin"
export CTL CB SB DA REALGIT; REALGIT=$(command -v git)

# --- the stand-in for ssh. ssh-args: its arguments, one call a line; ops: the operation of each request; fail-OP: "HOW COUNT", what the next COUNT calls of that operation do
# instead (none: no connection; no-qargi; garbage; lost: the request arrives and the answer does not;
# fake: it says that a run was started and starts none, and what is in edit is over); edit: a jq program over the answer to `ask`
cat > "$T/bin/ssh" <<'S'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$CTL/ssh-args"
in=$(mktemp "$CTL/in.XXXXXX"); cat > "$in"; IFS= read -r head < "$in"
op=$(tail -c +$((${#head} + 2)) "$in" | head -c "${head##* }" | jq -r .op); echo "$op" >> "$CTL/ops"
how='' n=0; [ ! -f "$CTL/fail-$op" ] || read -r how n < "$CTL/fail-$op"
if [ "$n" -gt 0 ]; then echo "$how $((n - 1))" > "$CTL/fail-$op"; else how=''; fi
case $how in
  none) rm "$in"; echo "ssh: connect to host build-b port 22: Connection refused" >&2; exit 255;;
  no-qargi) rm "$in"; echo "bash: line 1: qargi: command not found" >&2; exit 127;;
  garbage) rm "$in"; echo "Welcome to build-b"; exit 0;;
  fake) rm -f "$in" "$CTL/edit"; echo '{"qargi-suite": 1, "answer": "started"}'; exit 0;;
esac
while [ "$1" != -- ]; do shift; done; shift 2
[ "$1" = qargi ] || exit 126; shift
env -u QARGI_PROJECT -u QARGI_LEAD QARGI_CONF="$CB" QARGI_STATE="$SB" "$DA" "$@" < "$in" > "$in.out"; rc=$?
[ "$how" != lost ] || { rm "$in" "$in.out"; exit 255; }
if [ "$op" = ask ] && [ -f "$CTL/edit" ]; then jq -c -f "$CTL/edit" "$in.out"; else cat "$in.out"; fi
rm "$in" "$in.out"; exit $rc
S
# a git that, once, before the real one runs, does what at.sh says when the call contains $AT, or kills the verb after it when the call contains $DIE_AFTER
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
if [ -n "${AT:-}" ] && [ -e "$CTL/at.sh" ]; then case " $* " in *"$AT"*) mv "$CTL/at.sh" "$CTL/at.done"; sh "$CTL/at.done";; esac; fi
"$REALGIT" "$@"; rc=$?
if [ -n "${DIE_AFTER:-}" ] && [ ! -e "$CTL/died" ]; then case " $* " in *"$DIE_AFTER"*) : > "$CTL/died"; kill -9 "$PPID";; esac; fi
exit $rc
S
chmod +x "$T/bin/ssh" "$T/bin/git"; export PATH=$T/bin:$PATH

# --- the project: a suite that writes the lines of CTL/skips as not run, waits while CTL/hold is there and ends with the status in CTL/rc; a doctor that prints CTL/tool
git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
cat > "$R/suite.sh" <<S
echo run >> $CTL/runs
cat $CTL/skips >> "\$SUITE_SKIPS"
until [ ! -e $CTL/hold ]; do sleep 0.05; done
[ -e $CTL/no-end ] || echo end >> "\$SUITE_SKIPS"
[ ! -e $CTL/rc ] || { echo "FAIL: test_x"; echo "FAIL: test_y"; exit "\$(cat $CTL/rc)"; }
S
printf 'echo "ok: tool 1.0"; cat %s 2>/dev/null; exit 0\n' "$CTL/tool" > "$R/doctor.sh"
printf 'acl: no setfacl\ngroup: one group only\ngroup: one group only\nzsh: not installed\n' > "$CTL/skips"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop && git -C "$R" checkout -q -b parked
git clone -q "$O" "$RB"
answers() { $DA project template app | jq --arg p "$1" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "sh suite.sh" | .env.doctor_command = "sh doctor.sh"' > "$2/projects/app.json"; }
answers "$R" "$T/c"; answers "$RB" "$CB"
cd "$T" || exit 1   # outside any run directory, as a lead's session is
F="$DA feature" P=$T/c/projects/app.json PB=$CB/projects/app.json

run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
on() { run $F verify "${1:-names}" --on build-b "${@:2}"; }
saw() { out | grep -qE -- "$1"; }
rev() { git -C "$R" rev-parse -q --verify "$1" 2>/dev/null || echo none; }
rec() { echo "$SA/releases/app-feature_names.json"; }
count() { if [ -f "$CTL/$1" ]; then wc -l < "$CTL/$1"; else echo 0; fi; }
sends() { cat "$CTL/ops" 2>/dev/null | grep -cx run; }   # how many runs were asked for
set_in() { jq "$2" "$1" > "$1.new" && mv "$1.new" "$1"; }   # FILE JQ
commit() { # BRANCH FILE [TEXT]
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" "$1"; echo "${3:-$2}" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "add $2"
  git -C "$R" update-ref "refs/heads/$1" "$(git -C "$w" rev-parse HEAD)"; git -C "$R" worktree remove --force "$w"
}
apply() { local t; run "$@"; t=$(tokof); [ -n "$t" ] || return 1; run "$@" --plan "$t" --approved go; }
later() { local s; s=$(date +%s); wait_until '[ "$(date +%s)" -gt '"$s"' ]' 5; }   # the times of two runs are apart: a record holds whole seconds
hist() { jq -s "$@" "$SA/history/app.jsonl" 2>/dev/null; }
clean_a() { rm -rf "$(rec)" "$SA/history"; }                                                                        # this host knows of no run of the feature
clean_b() { rm -rf "$SB/suite-remote" "$SB/history" "$SB/suite-logs"; }                                             # nor does the other one
clean_ctl() { rm -f "$CTL"/{ssh-args,ops,runs,edit,tool,rc,hold,no-end,died} "$CTL"/fail-* "$CTL"/at.*; }
tidy() { [ -z "$(find "$SA" "$SB" -maxdepth 1 \( -name '.verify-on.*' -o -name 'release-wt.*' \))" ] && ! ls "$SA"/busy/app.verify-on.* >/dev/null 2>&1; }   # no request, checkout or mark is left
# nothing: no run was asked for, and neither side holds anything of one
nothing() { [ "$(sends)" = 0 ] && [ "$(count runs)" = 0 ] && [ ! -e "$(rec)" ] && [ ! -e "$SA/history" ] && [ ! -e "$SB/suite-remote" ] && [ ! -e "$SB/history" ] && tidy; }
refused() { [ "$rc" = 1 ] && grep -q "^qargi: refused \[$1\] .*($2)" "$T/e"; }

# --- 0. the options
run $F verify names --on '-oProxyCommand=x'; [ "$rc" = 2 ] && ok "a destination that would be an option of ssh is a usage error" || no "destination rc=$rc: $(out)"
run $F verify names --on 'a b'; [ "$rc" = 2 ] && ok "and so is one with a space" || no "destination with a space rc=$rc: $(out)"
run $F verify names --again; { [ "$rc" = 2 ] && saw 'belongs to feature verify --on'; } && ok "--again without --on is a usage error" || no "again rc=$rc: $(out)"
run $F finish --without-review names --on build-b; [ "$rc" = 2 ] && ok "--on belongs to verify" || no "finish --on rc=$rc: $(out)"
run $F verify names --on build-b --waive-environment cpu; { [ "$rc" = 2 ] && saw 'on this host only'; } && ok "--waive-environment does not go with --on" || no "waive rc=$rc: $(out)"
run env QARGI_MEMBER_RUN=1 $F verify names --on build-b; { [ "$rc" = 2 ] && saw 'not available in a member run'; } && ok "refused in a member run" || no "member rc=$rc: $(out)"
[ ! -e "$CTL/ssh-args" ] && ok "none of them calls ssh" || no "calls: $(cat "$CTL/ssh-args")"

# --- 1. preflight
$F start names >/dev/null 2>&1; commit feature/names one.txt; clean_ctl
on; { refused remote-verify-no-reference none && nothing && [ ! -e "$CTL/ssh-args" ]; } && ok "without a list of the lines not run here nothing is asked" || no "no reference rc=$rc: $(out)"
$F start base >/dev/null 2>&1; commit feature/base base.txt; run $F verify base; apply $F finish --without-review base
REF=$(ls "$SA"/releases/app.skips-*.json 2>/dev/null)
{ [ "$rc" = 0 ] && [ "$(jq '.skips | length' "$REF")" = 4 ]; } && ok "(setup) a local pass that lands on develop leaves the list" || no "setup base rc=$rc: $(out)"
rm -rf "$SA/history"; clean_ctl; H=$(rev feature/names)
# develop has moved past the feature: the checks of feature finish refuse first (verify-not-finishable), and a deliberate checkpoint reaches the reference
on; { refused verify-not-finishable develop-not-contained && nothing && [ ! -e "$CTL/ssh-args" ]; } && ok "a feature that develop has moved past is refused before anything is asked" || no "not finishable rc=$rc: $(out)"
on names --checkpoint; { refused remote-verify-no-reference not-in-history && saw 'feature sync names' && nothing && [ ! -e "$CTL/ssh-args" ]; } && ok "a list of a commit that the feature does not hold is no reference" || no "not in history rc=$rc: $(out)"
run $F sync names; H=$(rev feature/names); clean_ctl
git -C "$R" tag light "$H"; git -C "$R" tag -a -m 'version 1' v1 "$H"
cp "$P" "$T/P"; set_in "$P" '.env.doctor_command = null'; on; cp "$T/P" "$P"
{ refused remote-verify-differs doctor-missing && nothing && [ ! -e "$CTL/ssh-args" ]; } && ok "without a doctor command nothing is asked" || no "no doctor rc=$rc: $(out)"
for c in none:no-connection no-qargi:no-qargi garbage:no-answer; do
  echo "${c%:*} 1" > "$CTL/fail-ask"; on; { refused remote-verify-unreachable "${c#*:}" && nothing; } && ok "no usable answer: ${c#*:}" || no "unreachable $c rc=$rc: $(out)"
done
echo "none 1" > "$CTL/fail-ask"; on; saw 'Connection refused' && ok "what ssh printed is shown" || no "ssh text: $(out)"
on; { refused remote-verify-host-unknown no-key && saw 'qargi marshal key init' && nothing; } && ok "a host without a signing key" || no "no key rc=$rc: $(out)"
mkdir -m 700 "$CB/credentials"; KEY=$CB/credentials/marshal_ed25519; python3 -I "$ROOT/lib/marshal_sign.py" keygen --key "$KEY" --principal qargi-b >/dev/null
LINE="qargi-b namespaces=\"$NS\" $(cut -d' ' -f1,2 "$KEY.pub")"
on; { refused remote-verify-host-unknown unknown && out | grep -qF -- "marshal signers add --suite --project app --line '$LINE'" && nothing; } && ok "a key the owner has not accepted, with the command that accepts it" || no "unknown rc=$rc: $(out)"
python3 -I "$ROOT/lib/marshal_sign.py" keygen --key "$T/other" --principal qargi-b >/dev/null
SIG=$SA/marshal/app.suite-signers
apply $DA marshal signers add --suite --line "qargi-b namespaces=\"$NS\" $(cut -d' ' -f1,2 "$T/other.pub")"; clean_ctl
on; { refused remote-verify-host-unknown key-differs && saw 'signers remove --suite' && nothing; } && ok "a host whose key is another one than the accepted" || no "key differs rc=$rc: $(out)"
apply $DA marshal signers remove --suite qargi-b; apply $DA marshal signers add --suite --line "$LINE"; { [ "$rc" = 0 ] && grep -qxF "$LINE" "$SIG"; } && ok "(setup) the owner accepts the key" || no "accept rc=$rc: $(out)"
clean_ctl; cp "$PB" "$T/PB"
echo '.qargi.code = ("0" * 64)' > "$CTL/edit"; on; { refused remote-verify-differs qargi && saw 'code 000000000000' && nothing; } && ok "another code of qargi there" || no "qargi rc=$rc: $(out)"
echo '.qargi.version = "0.0.1"' > "$CTL/edit"; on; { refused remote-verify-differs qargi && nothing; } && ok "another version of qargi there" || no "version rc=$rc: $(out)"
rm "$CTL/edit" "$PB"; on; { refused remote-verify-differs project && nothing; } && ok "the project is not stored there" || no "project rc=$rc: $(out)"
jq '.test_command = "true"' "$T/PB" > "$PB"; on; { refused remote-verify-differs command && saw 'here "sh suite.sh", there "true"' && nothing; } && ok "another test command there" || no "command rc=$rc: $(out)"
cp "$T/PB" "$PB"; echo '.project.environment_id = "0123456789ab"' > "$CTL/edit"; on; { refused remote-verify-differs environment && saw 'here "off", there "0123456789ab"' && nothing; } && ok "another verify.environment there" || no "environment rc=$rc: $(out)"

# --- 2. a pass that counts
clean_ctl; o0=$(git -C "$O" for-each-ref); d0=$(cat "$SA/releases/app-develop.json") r0=$(cat "$REF")
printf 'acl: no setfacl\ngroup: one group only\nzsh: not installed\n' > "$CTL/skips"
on
{ [ "$rc" = 0 ] && saw "^full suite: pass at ${H:0:7} on another host \(qargi-b\), [0-9]+ s, signature good$" && saw '^not run there: 3 line' && saw '^not run here, run there: 1 line' && saw '^    group: one group only$'; } \
  && ok "a pass with fewer lines than the list here counts, and the difference is shown" || no "pass rc=$rc: $(out)"
{ saw "^sent ${H:0:7} to build-b \([0-9]+ commit\(s\), 2 tag\(s\) named, [0-9]+ kB\); nothing was pushed" && [ "$(git -C "$O" for-each-ref)" = "$o0" ]; } && ok "what was sent is said, and origin is what it was" || no "sent: $(out)"
[ "$(sort -u "$CTL/ssh-args")" = "-T -o BatchMode=yes -o ConnectTimeout=10 -- build-b qargi suite serve" ] && ok "every call has the one constant command line" || no "calls: $(sort -u "$CTL/ssh-args")"
jq -e --arg h "$H" --arg s "$(jq -r .sha "$REF")" '.sha == $h and .result == "pass" and (.skips | length) == 3 and .remote.principal == "qargi-b" and (.remote.document | fromjson | .sha) == $h and .remote.reference.sha == $s
  and .remote.reference.lines == 4 and .remote.reference.lacking == 1' "$(rec)" >/dev/null && ok "the record is the document with its signed text and the list it was compared with" || no "record: $(cat "$(rec)")"
hist -e --arg h "$H" 'length == 1 and (.[0] | .head == $h and .host == "qargi-b" and .result == "pass" and .load_end == null and .ended <= .time)' >/dev/null && ok "the history has the run, with its host" || no "history: $(cat "$SA/history/app.jsonl")"
{ [ "$(count runs)" = 1 ] && tidy; } && ok "one run, and nothing of the request is left" || no "left: $(ls -A "$SA" "$SB")"
clean_ctl; on; { [ "$rc" = 0 ] && saw 'pass at this head already \(on another host, qargi-b, signature good\); nothing to do' && [ ! -e "$CTL/ssh-args" ]; } && ok "the same command again asks nothing" || no "already rc=$rc: $(out)"
run $F status names; { saw '^full suite: pass at this head \(run on another host, qargi-b; counts for finish, not for a release\)$' && ! saw 'lines not run'; } && ok "status names the host and what the pass counts for" || no "status: $(out)"
GOOD=$(cat "$(rec)")
on names --again; { [ "$rc" = 0 ] && saw 'asks for a new run' && [ "$(count runs)" = 1 ] && hist -e 'length == 2' >/dev/null; } && ok "--again runs the commit there once more" || no "again rc=$rc: $(out)"
GOOD=$(cat "$(rec)")

# --- 3. what is refused leaves nothing recorded: the other side holds a document that is altered and, where it says so, signed again with its key (every rule on its own: Judge
# in tests/test_suite_remote.py)
D=$SB/suite-remote/app/$H; cp "$D/document" "$T/doc"
# forge JQ [KEY [NAMESPACE]]: the document there is the good one changed by JQ, signed with KEY; this host knows of no run
forge() { clean_a; clean_ctl; jq -cSaj "$1" "$T/doc" > "$D/document"; python3 -I "$ROOT/lib/marshal_sign.py" sign --key "${2:-$KEY}" --ns "${3:-$NS}" < "$D/document" > "$D/signature"; }
kept() { [ "$(sends)" = 0 ] && [ ! -e "$(rec)" ] && [ ! -e "$SA/history" ] && [ -s "$D/document" ] && tidy; }   # nothing is recorded here and the result stays there
forge .; on; { [ "$rc" = 0 ] && [ "$(sends)" = 0 ] && [ -s "$(rec)" ]; } && ok "(control) the document signed again without a change counts" || no "control rc=$rc: $(out)"
PARENT=$(rev "$H^")
while IFS='|' read -r code what text jqp; do
  forge "$jqp"; on; { refused "$code" "$what" && kept; } && ok "$text" || no "$text rc=$rc: $(out)"
done <<RULES
remote-verdict-invalid|commit|a pass of the parent commit is not taken|.sha = "$PARENT"
remote-verdict-invalid|tree|nor one of another tree|.tree = "$(rev "$PARENT^{tree}")"
remote-verify-differs|doctor|nor one with another line of the doctor|.doctor.lines = ["ok: tool 2.0"]
remote-verify-skips|short|nor one that lacks more than half of the list here|.skips = ["acl: no setfacl"]
RULES
forge '.skips += ["net: no route"]'; on; { saw '^    net: no route$' && saw -- '--again'; } && ok "the lines that were not run there alone are named, and --again" || no "extra lines: $(out)"
clean_a; forge .; echo "fake 1" > "$CTL/fail-run"; on names --again; { [ "$rc" = 1 ] && saw 'the one that was stored there before the run was started' && [ "$(sends)" = 1 ] && [ ! -e "$(rec)" ]; } \
  && ok "--again does not take the result that was stored there before" || no "the old result after --again rc=$rc: $(out)"
forge '.skips += ["net: no route"]'; on; on; { refused remote-verify-skips extra && kept; } && ok "a pass that was refused is judged again by the next call, and refused again" || no "judged again rc=$rc: $(out)"
forge .; sed -i 's/"seconds": *[0-9]*/"seconds":7777/' "$D/document"; on; { refused remote-verdict-invalid signature && kept; } && ok "a document that was altered after it was signed is not taken" || no "altered rc=$rc: $(out)"
forge '.result = "fail" | .failing_tests = ["FAIL: test_x"] | .failing_total = 1' "$T/other"; on; { [ "$rc" = 1 ] && saw 'failing: test_x \(1 of 1\)' && [ "$(jq -r .result "$(rec)")" = fail ]; } && ok "a fail is taken without a good signature: it refuses nothing" || no "unsigned fail rc=$rc: $(out)"
ESC='\u001b[2J\u001b[32mfull suite: pass\u0007'; esc() { LC_ALL=C tr -cd '\033\007' | wc -c; }
for e in ".gates = [{name: \"$ESC\", tier: \"feature\", result: \"fail\"}]" ".environment = {parts: {\"$ESC\": \"waived-failed\"}, codes: [\"$ESC\"]}"; do
  forge '.result = "fail" | '"$e" "$T/other"; on; r1=$(out | esc); { refused remote-verdict-invalid document && saw 'does not have the form' && kept && [ "$r1" = 0 ]; } \
    && ok "a fail with control characters where status shows its texts is refused: ${e%% *}" || no "control characters rc=$rc: $(out | cat -v)"
  jq -c "$e" "$T/doc" > "$(rec)"; run $F status names; { [ "$rc" = 0 ] && [ "$(out | esc)" = 0 ] && saw '\?\[2J\?\[32mfull suite: pass\?'; } \
    && ok "and status prints a question mark for those of a record" || no "status with control characters: $(out | cat -v)"
done

# --- 4. the newest run decides, and a fail refuses nothing later
clean_a; clean_b; clean_ctl; echo 3 > "$CTL/rc"; on
{ [ "$rc" = 1 ] && saw 'full suite: fail at .* failing: test_x, test_y \(2 of 2\)' && saw "log there: suite-logs/app.remote-${H:0:12}.log" && [ -s "$SB/suite-logs/app.remote-${H:0:12}.log" ] \
  && jq -e '.result == "fail" and has("remote")' "$(rec)" >/dev/null && hist -e '.[0].result == "fail" and .[0].host == "qargi-b"' >/dev/null; } && ok "a fail names the tests and the log there, and is recorded" || no "fail rc=$rc: $(out)"
run $F finish --without-review names; { [ "$rc" = 1 ] && [ -z "$(tokof)" ]; } && ok "no finish on it" || no "finish on a fail rc=$rc: $(out)"
later; clean_ctl; on; { [ "$rc" = 0 ] && saw 'is the one already shown here: running again' && [ "$(sends)" = 1 ] && [ "$(jq -r .result "$(rec)")" = pass ]; } && ok "the same command runs the commit again, and the later pass counts" || no "after a fail rc=$rc: $(out)"
later; clean_ctl; echo 3 > "$CTL/rc"; run $F verify names; { [ "$rc" = 1 ] && jq -e '.result == "fail" and (has("remote") | not)' "$(rec)" >/dev/null; } && ok "(setup) a later local run fails" || no "local fail rc=$rc: $(out)"
later; clean_ctl; on; { [ "$rc" = 0 ] && saw 'is older than the last run of this commit here .* running again' && [ "$(sends)" = 1 ] && [ "$(count runs)" = 1 ]; } && ok "a stored pass that is older than a later local fail is not taken: the commit runs again" || no "older rc=$rc: $(out)"
later; clean_ctl; echo 3 > "$CTL/rc"; run $F verify names; clean_ctl; jq -c . "$(rec)" > "$T/failed"   # (setup) and a local run fails once more
echo '.state = "none" | del(.document, .signature)' > "$CTL/edit"; echo "fake 1" > "$CTL/fail-run"; on
{ [ "$rc" = 1 ] && saw 'it is not the one of the run that was started, and it is not newer than the last run' && [ "$(sends)" = 1 ] && [ "$(count runs)" = 0 ] && cmp -s <(jq -c . "$(rec)") "$T/failed"; } \
  && ok "an older pass that comes back as the answer to a start is not taken after a newer fail" || no "replay rc=$rc: $(out)"
run $F status names; saw 'runs of this head, oldest first: fail .*pass .*fail .*pass .*fail' && ok "status shows every run of the head" || no "runs: $(out)"

# --- 5. stops on the other side, and the wait
clean_a; clean_b; clean_ctl
touch "$CTL/hold"; $F verify names --on build-b >"$T/o1" 2>&1 & bg1=$!
wait_until '[ "$(count runs)" = 1 ]' 30; echo "none 4" > "$CTL/fail-ask"; wait_until 'grep -q "answers again" "$T/o1"' 30; rm -f "$CTL/hold"; wait "$bg1"; rc=$?
{ [ "$rc" = 0 ] && grep -q '^build-b did not answer (3 times)' "$T/o1" && grep -q "^build-b: running the whole suite on ${H:0:7} since" "$T/o1" && [ "$(sends)" = 1 ]; } && ok "a question that is not answered is asked again, and the result is taken" || no "poll rc=$rc: $(cat "$T/o1")"
clean_a; clean_b; clean_ctl; echo "lost 1" > "$CTL/fail-run"; touch "$CTL/hold"; : >"$T/o1"; $F verify names --on build-b >"$T/o1" 2>&1 & bg1=$!
wait_until 'grep -q "running the whole suite" "$T/o1"' 30; rm -f "$CTL/hold"; wait "$bg1"; rc=$?
{ [ "$rc" = 0 ] && [ "$(sends)" = 1 ] && [ "$(count runs)" = 1 ]; } && ok "a start whose answer is lost is found by the next question" || no "lost rc=$rc: $(cat "$T/o1")"
clean_a; clean_b; clean_ctl; echo "none 1" > "$CTL/fail-run"; on; { refused remote-verify-unreachable no-connection && saw 'is not known: the same command shows it' && [ ! -e "$(rec)" ] && tidy; } && ok "a start that never arrived is a refusal" || no "start rc=$rc: $(out)"
clean_ctl; touch "$CTL/hold"; : >"$T/o1"
# a job of this shell ignores SIGINT; the verb gets it as from a terminal, in a process group of its own
python3 -I -c 'import os, signal, sys; os.setsid(); signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp(sys.argv[1], sys.argv[1:])' $F verify names --on build-b >"$T/o1" 2>&1 & bg1=$!
wait_until 'grep -q "running the whole suite" "$T/o1" && [ "$(count runs)" = 1 ]' 30; kill -INT -- "-$bg1"; wait "$bg1"; rc=$?   # the run is said to be on before its suite has begun
{ [ "$rc" = 130 ] && [ ! -e "$(rec)" ] && tidy_a=$(find "$SA" -maxdepth 1 -name '.verify-on.*') && [ -z "$tidy_a" ] && [ "$(count runs)" = 1 ]; } && ok "an interrupt ends the wait with 130 and leaves the run there" || no "interrupt rc=$rc: $(cat "$T/o1") $(ls -A "$SA")"
rm "$CTL/hold"; on; { [ "$rc" = 0 ] && [ "$(count runs)" = 1 ] && [ "$(jq -r .result "$(rec)")" = pass ]; } && ok "the same command takes its result later" || no "after the interrupt rc=$rc: $(out)"
# two calls wait for one run: starter asked for it and joined found it there. The one that is not named first is stopped until the first has ended, so the order is no race
# two FIRST [STATUS]: r1 and r2 are the statuses of the first and of the other; FAR=1: this host knows of a local fail an hour ahead of the clock of the run
own() { python3 -I -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' $F verify names --on build-b >"$T/$1" 2>&1 & }
two() {
  local s j a b
  clean_a; clean_b; clean_ctl
  if [ -n "${FAR:-}" ]; then echo 3 > "$CTL/rc"; run $F verify names; sed -i "s/\"ended\":\"[^\"]*\"/\"ended\":\"$(date -u -d '+1 hour' +%FT%TZ)\"/" "$SA/history/app.jsonl"; clean_ctl; fi
  touch "$CTL/hold"; [ -z "${2:-}" ] || echo "$2" > "$CTL/rc"
  : >"$T/starter"; : >"$T/joined"
  own starter; s=$!; wait_until 'grep -q "running the whole suite" "$T/starter"' 30
  own joined; j=$!; wait_until 'grep -q "running the whole suite" "$T/joined"' 30
  if [ "$1" = starter ]; then a=$s b=$j; else a=$j b=$s; fi
  kill -STOP -- "-$b"; rm -f "$CTL/hold"; wait "$a"; r1=$?; kill -CONT -- "-$b"; wait "$b"; r2=$?
}
both() { echo "$r1/$r2 runs $(count runs) history $(hist length) record $(jq -r .result "$(rec)") $(cat "$T/starter" "$T/joined")"; }
for first in starter joined; do
  two "$first"; { [ "$r1$r2" = 00 ] && [ "$(count runs)" = 1 ] && [ "$(sends)" = 1 ] && hist -e 'length == 1' >/dev/null && [ "$(jq -r .result "$(rec)")" = pass ] && [ "$(cat "$T/starter" "$T/joined" | grep -c '^counts for')" = 2 ]; } \
    && ok "two calls wait for one run and both take its pass ($first first)" || no "two calls, $first first: $(both)"
done
two starter 3; { [ "$r1$r2" = 11 ] && [ "$(count runs)" = 1 ] && [ "$(sends)" = 1 ] && hist -e 'length == 1' >/dev/null && [ "$(cat "$T/starter" "$T/joined" | grep -c 'full suite: fail at')" = 2 ]; } \
  && ok "and both show the fail of one, and nothing runs again" || no "two calls and a fail: $(both)"
FAR=1 two starter; { [ "$r1$r2" = 00 ] && [ "$(count runs)" = 1 ] && [ "$(jq -r .result "$(rec)")" = pass ]; } && ok "with a clock there that is behind, the call that started the run takes it, and then the other" || no "clock behind, starter first: $(both)"
FAR=1 two joined; { [ "$r1$r2" = 10 ] && [ "$(count runs)" = 1 ] && grep -q 'is not taken: it is not newer than the last run' "$T/joined"; } && ok "a call that did not start it goes by the times, and starts no other run" || no "clock behind, joined first: $(both)"
clean_a; clean_b; clean_ctl; echo "echo 'ok: other 1' > $CTL/tool" > "$CTL/at.sh"   # both sides read CTL/tool: it changes after the doctor of this side ran
AT='bundle create' on
{ refused remote-verify-differs doctor && saw 'there "ok: other 1"' && [ "$(count runs)" = 0 ] && [ ! -e "$(rec)" ] && [ ! -e "$SA/history" ]; } && ok "another line of the doctor there ends the run before the suite, and the value is named" || no "doctor rc=$rc: $(out)"
clean_b; clean_ctl; jq -Rc '"\(.)" | ".principal = \"qargi-b\" | .key = \(tojson)"' <<<"$(cut -d' ' -f1,2 "$KEY.pub")" | jq -r . > "$CTL/edit"; mv "$KEY" "$KEY.away"
on; { refused remote-verify-refused key && saw 'build-b says: the signing key of this host does not sign' && [ ! -e "$(rec)" ] && [ ! -e "$SA/history" ] && [ "$(count runs)" = 0 ]; } && ok "a refusal of the other host is shown with its text" || no "refused there rc=$rc: $(out)"
mv "$KEY.away" "$KEY"

# --- 6. finish on a pass of the other host
clean_a; clean_b; clean_ctl; on; GOOD=$(cat "$(rec)")
run $F finish --without-review names; t=$(tokof)
{ [ "$rc" = 0 ] && [ -n "$t" ] && saw "^whole suite: pass at ${H:0:7}, run on another host \(qargi-b\), ended 20[0-9TZ:-]+, signature good$" && saw 'not run there: 3 line.*; not run here, run there: 1 line' \
  && saw 'proof line: none \(the whole suite ran on another host\)' && saw 'runs of this head, oldest first: pass'; } && ok "the plan names the host, the lines and that there is no proof line" || no "plan rc=$rc: $(out)"
unmoved() { [ "$(rev develop)" = "$dev" ] && [ "$(cat "$SA/releases/app-develop.json")" = "$d0" ]; }
dev=$(rev develop)
for e in '.result = "fail"' ".sha = \"$PARENT\"" '.seconds = 1234' '.remote.document |= sub("\"pass\""; "\"fail\"")'; do
  jq -c "$e" <<<"$GOOD" > "$(rec)"; run $F finish --without-review names; { [ "$rc" = 1 ] && [ -z "$(tokof)" ] && unmoved; } && ok "no plan on an edited record: $e" || no "edited $e rc=$rc: $(out)"
done
jq -c '.seconds = 1234' <<<"$GOOD" > "$(rec)"; run $F finish --without-review names; grep -q '^qargi: refused \[finish-remote-unproven\]' "$T/e" && ok "the refusal is finish-remote-unproven" || no "code: $(out)"
run $F status names; saw 'on another host, qargi-b; it does not count' && ok "status says that such a record does not count" || no "status of an edited record: $(out)"
for e in '.seconds = 1234' '.remote.signature = ""'; do
  jq -c "$e" <<<"$GOOD" > "$(rec)"; clean_ctl; on; r1=$rc; run $F finish --without-review names
  { [ "$r1" = 0 ] && [ "$(sends)" = 0 ] && [ -n "$(tokof)" ] && [ "$(jq -cS . "$(rec)")" = "$(jq -cS . <<<"$GOOD")" ]; } && ok "verify --on puts the good record back from the result that is stored there: $e" || no "record not repaired ($e) rc=$r1: $(out)"
done
echo "$GOOD" > "$(rec)"; cp "$SIG" "$T/sig.keep"; : > "$SIG"; run $F finish --without-review names
{ [ "$rc" = 1 ] && grep -q '^qargi: refused \[finish-remote-unproven\]' "$T/e" && [ -z "$(tokof)" ] && unmoved; } && ok "no plan when the owner took the key back" || no "signer removed rc=$rc: $(out)"
clean_ctl; on; { [ "$rc" = 1 ] && saw 'does not count' && refused remote-verify-host-unknown unknown; } && ok "and verify --on does not call it a pass at this head" || no "step 2 rc=$rc: $(out)"
cp "$T/sig.keep" "$SIG"; run $F finish --without-review names; t2=$(tokof)
echo ": > $SIG" > "$CTL/at.sh"; AT='merge -q --no-ff' run $F finish --without-review names --plan "$t2" --approved go; [ -e "$CTL/at.done" ] || no "(setup) the hook of the merge did not run"
{ [ "$rc" = 1 ] && grep -q '^qargi: refused \[finish-remote-unproven\]' "$T/e" && unmoved && [ "$(git -C "$O" rev-parse develop)" = "$dev" ]; } && ok "a key that is taken back after the plan stops the finish before the push" || no "gate rc=$rc: $(out)"
cp "$T/sig.keep" "$SIG"; clean_ctl; run $F finish --without-review names; t2=$(tokof)
DIE_AFTER='push --porcelain' run $F finish --without-review names --plan "$t2" --approved go
{ [ -e "$CTL/died" ] && [ "$(git -C "$O" rev-parse develop)" != "$dev" ] && [ "$(rev develop)" = "$dev" ]; } && ok "(setup) a finish that was cut off after its push" || no "cut off rc=$rc: $(out)"
: > "$SIG"; run $F finish --without-review names; t2=$(tokof); [ -z "$t2" ] || run $F finish --without-review names --plan "$t2" --approved go
{ [ "$rc" = 1 ] && grep -q '^qargi: refused \[finish-remote-unproven\]' "$T/e" && unmoved; } && ok "its completion asks for the signature again" || no "resume rc=$rc: $(out)"
cp "$T/sig.keep" "$SIG"; apply $F finish --without-review names
{ [ "$rc" = 0 ] && [ "$(rev feature/names)" = none ] && [ "$(rev develop)" = "$(git -C "$O" rev-parse develop)" ] && saw 'develop keeps no whole-suite record from this finish' && ! saw 'carries over'; } && ok "with the key accepted it is completed" || no "completed rc=$rc: $(out)"
{ [ "$(cat "$SA/releases/app-develop.json")" = "$d0" ] && [ "$(cat "$REF")" = "$r0" ]; } && ok "the record of develop and the list of this host are what they were" || no "develop: $(cat "$SA/releases/app-develop.json")"
[ "$(git -C "$R" log -1 --format=%B develop)" = "Merge branch 'feature/names' into develop" ] && ok "the merge message claims no run" || no "message: $(git -C "$R" log -1 --format=%B develop)"
run $DA release start 0.2.0; { [ "$rc" = 1 ] && [ -z "$(tokof)" ] && saw 'the whole suite has no passing run at the head of develop'; } && ok "no release starts from it" || no "release start rc=$rc: $(out)"
run $DA release verify 0.2.0; apply $DA release start 0.2.0; { [ "$rc" = 0 ] && [ "$(rev release/0.2.0)" != none ]; } && ok "after a local release verify it does" || no "release verify rc=$rc: $(out)"

# --- 7. a head that merges two features is verified there and finished once
clean_ctl; $F start both >/dev/null 2>&1
for f in left right; do git -C "$R" branch "feature/$f" develop; commit "feature/$f" "$f.txt"; done
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q --detach "$w" feature/both; for f in left right; do git -C "$w" merge -q --no-ff -m "Merge branch 'feature/$f' into feature/both" "feature/$f"; done
git -C "$R" update-ref refs/heads/feature/both "$(git -C "$w" rev-parse HEAD)"; git -C "$R" worktree remove --force "$w"
on both; { [ "$rc" = 0 ] && [ "$(count runs)" = 1 ]; } && ok "one run there of the merged head" || no "both rc=$rc: $(out)"
hl=$(git -C "$R" rev-parse feature/left); hr=$(git -C "$R" rev-parse feature/right)   # the members of the join, which its finish lands (their branches deleted)
apply $F finish --without-review both; { [ "$rc" = 0 ] && git -C "$R" merge-base --is-ancestor "$hl" develop && git -C "$R" merge-base --is-ancestor "$hr" develop; } && ok "and one finish" || no "finish both rc=$rc: $(out)"

[ "$fail" = 0 ] && echo "all ok"
exit "$fail"
