#!/usr/bin/env bash
# qargi suite serve (docs/reference/suite-serve.md; lib/suite_serve.sh, lib/suite_remote.py): the whole-suite run that another host asks of this one. One host stands for
# both: the asking side is a repository and a request written here, the other side a second clone, configuration and state, and the verb is called directly with the
# request on its standard input. No ssh and no network.
#   ask            principal, key, qargi, identity and held candidates; nothing is written
#   run            the clone (exactly the commit, the named tags and the two remote-tracking refs), what starts nothing, the two doctor stops, one run for two
#                  callers, a killed run, a refusal of the launcher, `again`, and names that would mean something to a shell
# Run: tests/test_suite_serve.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; ROOT=$PWD; DA=$PWD/bin/qargi; SR=$PWD/lib/suite_remote.py; NS=qargi-suite-run/1
CB=$T/b/c SB=$T/b/s RB=$T/b/app A=$T/a CTL=$T/ctl
# a run outlives the verb that started it, so the end of the test stops what still runs (its own runs only: the holders of the locks below its own state)
stop_runs() { local f p; for f in "$SB"/suite-remote/*/*/lock/pid; do { read -r p _ < "$f"; } 2>/dev/null && kill -KILL -- "-$p" 2>/dev/null; done; }
trap 'stop_runs; kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_CONF=$CB QARGI_STATE=$SB
# hermetic: allow lock (the variable is taken out of the environment, and nothing is made in the directory it names)
export SSH_CONNECTION='192.0.2.1 1 192.0.2.2 22' SSH_CLIENT='192.0.2.1 1 22'; unset XDG_RUNTIME_DIR   # what a command that ssh starts has, and what it may lack
mkdir -p "$HOME" "$CB/projects" "$SB" "$CTL"

# --- the repository of the asking side: a suite that writes down what it sees, waits while CTL/hold is there and ends with the status in CTL/rc
git init -q -b master "$A"
echo 0.1.0 > "$A/VERSION"
cat > "$A/suite.sh" <<S
echo run >> $CTL/runs
git for-each-ref --format='%(refname) %(objectname)' > $CTL/refs
git rev-parse HEAD > $CTL/head
# hermetic: allow lock (the suite of the fixture writes down the value it sees and uses it for nothing)
env | grep -c '^SSH_' > $CTL/ssh; printf '%s\n' "\${XDG_RUNTIME_DIR-}" > $CTL/xdg
if git rev-parse -q --verify refs/tags/v1 >/dev/null; then echo "ok the case of the tag"; else echo "case tag: no tag v1" >> "\$SUITE_SKIPS"; fi
until [ ! -e $CTL/hold ]; do sleep 0.05; done
echo "FAIL: test_x" > $CTL/out; [ "\$(cat $CTL/rc 2>/dev/null || echo 0)" = 0 ] || cat $CTL/out
echo end >> "\$SUITE_SKIPS"
exit "\$(cat $CTL/rc 2>/dev/null || echo 0)"
S
cat > "$A/doctor.sh" <<S
echo doctor >> $CTL/doctors
until [ ! -e $CTL/doctor-hold ]; do sleep 0.05; done
echo "ok: tool 1.0"; cat $CTL/tool 2>/dev/null
exit "\$(cat $CTL/doctor-rc 2>/dev/null || echo 0)"
S
git -C "$A" add -A && git -C "$A" commit -q -m one && git -C "$A" branch develop && git -C "$A" tag light
# the clone of the other host: as the asking side was before the feature, with a branch, a tag, a remote and a hook of its own
git clone -q "$A" "$RB" && git -C "$RB" branch develop origin/develop && git -C "$RB" tag only-there
printf '#!/bin/sh\ntouch %s\n' "$CTL/hooked" > "$RB/.git/hooks/post-checkout"; chmod +x "$RB/.git/hooks/post-checkout"
D0=$(git -C "$A" rev-parse develop)
git -C "$A" checkout -q -b feature/names develop
echo two > "$A/two"; git -C "$A" add -A; git -C "$A" commit -q -m two; git -C "$A" tag -a -m 'version 1' v1
echo three > "$A/three"; git -C "$A" add -A; git -C "$A" commit -q -m three
H=$(git -C "$A" rev-parse HEAD)
git -C "$A" update-ref refs/remotes/origin/develop develop
$DA project template app | jq --arg p "$RB" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "sh suite.sh" | .env.doctor_command = "sh doctor.sh"' > "$CB/projects/app.json"
P=$CB/projects/app.json
cd "$T" || exit 1   # outside any run directory, as a session that ssh starts is

# --- the request, and the verb
DOCTOR='{"command": "sh doctor.sh", "exit": 0, "lines": ["ok: tool 1.0"]}'
CODE=$(python3 -I "$SR" code)
# request COMMIT [JQ [ARGS]]: $T/req, the request for a run of the commit with the refs of the asking side, changed by JQ
request() {
  local c=$1 f=${2:-.}; shift; [ $# = 0 ] || shift
  git -C "$A" for-each-ref --format='%(refname) %(objectname)' refs/tags refs/remotes/origin/develop | jq -Rn '[inputs | split(" ") | {(.[0]): .[1]}] | add + {"refs/remotes/origin/master": null}' > "$T/refs"
  jq -n --arg c "$c" --arg t "$(git -C "$A" rev-parse "$c^{tree}")" --argjson q "$CODE" --argjson d "$DOCTOR" --slurpfile r "$T/refs" \
    '{op: "run", project: "app", name: "names", commit: $c, tree: $t, command: "sh suite.sh", environment_id: null, refs: $r[0], doctor: $d, qargi: $q, queue_wait: null, again: false, nonce: ("0" * 32), bundle: null}' \
    | jq "$@" "$f" > "$T/req"
}
# bundled RANGE...: $T/bundle, and the request names it
bundled() {
  git -C "$A" bundle create -q "$T/bundle" "$@" && jq --argjson n "$(stat -c %s "$T/bundle")" --arg s "$(sha256sum "$T/bundle" | cut -d' ' -f1)" '.bundle = {bytes: $n, sha256: $s}' "$T/req" > "$T/req.new" \
    && mv "$T/req.new" "$T/req"
}
full() { request "$H" "$@"; bundled refs/heads/feature/names --tags refs/remotes/origin/develop "^$D0"; }   # the whole of what the other clone lacks
wire() { printf 'qargi-suite 1 %s\n' "$(stat -c %s "$T/req")"; cat "$T/req" "$@"; }
send() { wire "$@" | "$DA" suite serve >"$T/o" 2>"$T/e"; rc=$?; }
a() { jq -r "$1" "$T/o" 2>/dev/null; }
ask() { jq -n --arg c "$1" --argjson k "${2:-[]}" '{op: "ask", project: "app", commit: $c, candidates: $k}' > "$T/req"; send; }
state_is() { ask "$1"; [ "$(a .state)" = "$2" ]; }
until_state() { wait_until "state_is $1 $2" 60; }   # COMMIT STATE
runs() { if [ -f "$CTL/runs" ]; then wc -l < "$CTL/runs"; else echo 0; fi; }
reset() { rm -rf "${CTL:?}"/* "${SB:?}/suite-remote"; }
wts() { find "$SB" -maxdepth 1 -name 'release-wt.*' | LC_ALL=C sort; }   # the checkouts there are now
d_of() { echo "$SB/suite-remote/app/$1"; }
# digest DIR: every file of the directory with its mode and bytes
digest() { (cd "$1" && find . -type f -printf '%p %m\n' -o -printf '%p %y %m\n' | LC_ALL=C sort; cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) | sha256sum; }
refused() { [ "$rc" = 1 ] && [ "$(a .answer)" = refused ] && [ "$(a .code)" = "$1" ] && grep -q "^qargi: refused \[suite-serve-refused\] .*($1)" "$T/e"; }
nothing() { [ "$(runs)" = 0 ] && [ -z "$(find "$SB/suite-remote" -mindepth 3 ! -name .pidlock 2>/dev/null)" ] && [ ! -e "$SB/history" ]; }

# --- 1. ask
ask "$H" "[\"$H\", \"$D0\"]"
{ [ "$rc" = 0 ] && [ "$(a .principal)" = null ] && [ "$(a .key)" = null ] && [ "$(a .state)" = none ]; } && ok "ask: a host without a signing key says that it has none" || no "ask without key rc=$rc: $(out)"
full; send "$T/bundle"
{ refused key && nothing; } && ok "a missing signing key is refused before the run" || no "no key rc=$rc: $(out)"
mkdir -m 700 "$CB/credentials"; python3 -I "$ROOT/lib/marshal_sign.py" keygen --key "$CB/credentials/marshal_ed25519" --principal qargi-b >/dev/null
printf 'qargi-b namespaces="%s" %s\n' "$NS" "$(cut -d' ' -f1,2 "$CB/credentials/marshal_ed25519.pub")" > "$T/signers"
rm -rf "$SB/suite-remote"; s0=$(digest "$SB") c0=$(digest "$CB") r0=$(digest "$RB")
ask "$H" "[\"$H\", \"$D0\", \"$(printf '0%.0s' {1..40})\"]"
[ "$rc" = 0 ] \
  && jq -e --argjson q "$CODE" --arg d "$D0" --arg k "$(cut -d' ' -f1,2 "$CB/credentials/marshal_ed25519.pub")" \
    '.principal == "qargi-b" and .key == $k and .qargi == $q and .project == {stored: true, command: "sh suite.sh", environment_id: null} and .held == [$d] and .state == "none"' "$T/o" >/dev/null \
  && ok "ask: principal, key, qargi, identity and the candidates that a ref here reaches" || no "ask rc=$rc: $(out)"
[ "$(cat "$ROOT/VERSION")" = "$(a .qargi.version)" ] && ok "ask: the version is this qargi's" || no "version: $(out)"
jq -n --arg c "$H" '{op: "ask", project: "other", commit: $c, candidates: []}' > "$T/req"; send
{ [ "$rc" = 0 ] && [ "$(a .project.stored)" = false ]; } && ok "ask: a project that is not stored is an answer" || no "not stored rc=$rc: $(out)"
{ [ "$(digest "$SB")" = "$s0" ] && [ "$(digest "$CB")" = "$c0" ] && [ "$(digest "$RB")" = "$r0" ]; } && ok "ask writes nothing: not in the state, the configuration or the repository" || no "ask wrote: $(find "$SB" -newer "$T/signers")"

# --- 2. what starts nothing
chmod 644 "$CB/credentials/marshal_ed25519"; full; send "$T/bundle"
{ refused key && nothing; } && ok "a signing key that others can read is refused before the run" || no "key 644 rc=$rc: $(out)"
chmod 600 "$CB/credentials/marshal_ed25519"
full; head -c 60 "$T/bundle" > "$T/cut"; send "$T/cut"
{ refused bundle-incomplete && nothing; } && ok "a cut-off bundle starts nothing" || no "cut rc=$rc: $(out)"
full '.'; jq '.bundle.sha256 = ("0" * 64)' "$T/req" > "$T/r2" && mv "$T/r2" "$T/req"; send "$T/bundle"
{ refused bundle-digest && nothing; } && ok "a bundle with another sha256 starts nothing" || no "digest rc=$rc: $(out)"
request "$H"; send
{ refused object-missing && nothing; } && ok "a ref or commit whose object is not here starts nothing" || no "missing rc=$rc: $(out)"
request "$H" '.refs = {"refs/remotes/origin/develop": null, "refs/remotes/origin/master": null}'; send
{ refused object-missing && nothing; } && ok "a commit that is not here starts nothing" || no "missing commit rc=$rc: $(out)"
full '.refs["refs/tags/other"] = ("1" * 40)'; send "$T/bundle"
{ refused object-missing && nothing; } && ok "a ref whose object is not here starts nothing, though the commit is" || no "missing ref rc=$rc: $(out)"
full '.refs["refs/remotes/origin/master"] = $t' --arg t "$(git -C "$A" rev-parse "$D0^{tree}")"; send "$T/bundle"
{ refused object-missing && nothing; } && ok "a remote-tracking ref that names no commit starts nothing" || no "tracking tree rc=$rc: $(out)"
full '.tree = $t' --arg t "$(git -C "$A" rev-parse "$D0^{tree}")"; send "$T/bundle"
{ refused tree-differs && nothing; } && ok "another tree than the commit's starts nothing" || no "tree rc=$rc: $(out)"
full '.command = "true"'; send "$T/bundle"
{ refused identity-differs && nothing; } && ok "another test command starts nothing" || no "command rc=$rc: $(out)"
full '.environment_id = "0123456789ab"'; send "$T/bundle"
{ refused identity-differs && nothing; } && ok "another verify.environment starts nothing" || no "environment rc=$rc: $(out)"
full '.qargi.code = ("0" * 64)'; send "$T/bundle"
{ refused qargi-differs && nothing; } && ok "another code digest starts nothing" || no "code rc=$rc: $(out)"
full '.project = "other"'; send "$T/bundle"
{ refused project && nothing; } && ok "a project that is not stored here starts nothing" || no "project rc=$rc: $(out)"

# --- 3. names that would mean something to a shell, and requests that are not whole
for f in '.name = "x$(touch '"$CTL"'/owned)"' '.name = "a\nb"' '.name = "a'"'"'b"' '.project = "app;touch '"$CTL"'/owned"' '.project = "../app"' '.commit = "HEAD"' '.refs["refs/heads/x"] = null' \
         '.refs["refs/tags/a\nb"] = null' '.refs["refs/tags/a..b"] = null' '.refs["--stdin"] = null' 'del(.refs["refs/remotes/origin/master"])' '.queue_wait = "1"' '.again = 1' '.nonce = "1"' 'del(.nonce)' \
         '.more = 1' 'del(.doctor)' '.environment_id = "$(x)"' '.commit += "\n"'; do
  full "$f"; send "$T/bundle"
  { refused request-invalid && nothing && [ ! -e "$CTL/owned" ]; } && ok "refused by its pattern: $f" || no "pattern $f rc=$rc: $(out)"
done
for w in '' 'qargi-suite 2 10\n{}' 'qargi-suite 1 9999999\n{}' 'qargi-suite 1 50\n{"op": "ask"}' 'qargi-suite 1 3\n{x}' 'qargi-suite 1 26\n{"op": "ask", "op": "run"}'; do
  # shellcheck disable=SC2059  # the text is the format on purpose
  printf "$w" | "$DA" suite serve >"$T/o" 2>"$T/e"; rc=$?
  { refused request-invalid && nothing; } && ok "no request: '$w'" || no "wire '$w' rc=$rc: $(out)"
done
full; wire "$T/bundle" | QARGI_MEMBER_RUN=1 "$DA" suite serve >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" = 2 ] && [ ! -s "$T/o" ] && grep -q 'suite serve is not available in a member run' "$T/e" && nothing; } && ok "refused in a member run" || no "member rc=$rc: $(out)"
mkdir "$T/run"; touch "$T/run/ability" "$T/run/refs.before"; ( cd "$T/run" && wire "$T/bundle" | "$DA" suite serve >"$T/o" 2>"$T/e" ); rc=$?
{ [ "$rc" = 2 ] && [ ! -s "$T/o" ] && nothing; } && ok "refused below the directory of a member's run" || no "run directory rc=$rc: $(out)"
"$DA" suite serve now </dev/null >"$T/o" 2>"$T/e"; rc=$?; [ "$rc" = 2 ] && ok "the verb takes no argument" || no "argument: $(out)"

# --- 4. a run: the clone, the document and its signature
touch "$CTL/hold"; full; send "$T/bundle"
{ [ "$rc" = 0 ] && [ "$(a .answer)" = started ]; } && ok "run: started, and the verb returns while the suite runs" || no "run rc=$rc: $(out)"
wait_until '[ -s "$CTL/head" ]' 30; C=$(d_of "$H")/clone
until_state "$H" running && jq -e '.queue.place == 0' "$T/o" >/dev/null && ok "ask says running while the suite runs" || no "running: $(out)"
"$DA" suite status > "$T/o" 2>&1; grep -q 'app *suite serve *names' "$T/o" && ok "suite status shows the run with its verb and the name of the feature" || no "status: $(out)"
{ git -C "$A" for-each-ref --format='%(refname) %(objectname)' refs/tags; echo "refs/remotes/origin/develop $D0"; } | LC_ALL=C sort > "$T/want"
{ diff "$T/want" "$CTL/refs" >/dev/null && [ "$(cat "$CTL/head")" = "$H" ]; } && ok "the clone holds exactly the named tags and the remote-tracking ref of develop; the ref named null is not set" || no "refs: $(cat "$CTL/refs")"
[ "$(git -C "$C" cat-file -t refs/tags/v1)" = tag ] && ok "an annotated tag that was not here came with the bundle" || no "tag v1"
{ [ -z "$(git -C "$C" remote)" ] && [ ! -d "$C/hooks" ] && [ ! -d "$C/.git/hooks" ] && [ ! -e "$CTL/hooked" ]; } && ok "the clone has no remote and no hook" || no "remote or hook: $(git -C "$C" remote) $(ls "$C/.git")"
full; send "$T/bundle"; full '.again = true'; r1=$(a .answer); send "$T/bundle"
{ [ "$r1" = running ] && [ "$(a .answer)" = running ] && [ "$(runs)" = 1 ]; } && ok "a second caller for the commit gets the run there is, whatever again says" || no "second caller: $r1 $(out)"
# hermetic: allow tmp (the directory is looked at, as the code under test does, and nothing is made in it)
{ [ "$(cat "$CTL/ssh")" = 0 ] && [ "$(cat "$CTL/xdg")" = "$(if [ -w "/run/user/$(id -u)" ]; then echo "/run/user/$(id -u)"; fi)" ]; } && ok "the suite has the runtime directory of the user and no variable of ssh" || no "environment of the run: $(cat "$CTL/xdg" "$CTL/ssh")"
rm "$CTL/hold"; until_state "$H" "done" || no "the run did not end: $(out) $(cat "$(d_of "$H")"/errors)"
a .document > "$T/doc"; jq -j .signature "$T/o" > "$T/sig"
jq -e --arg h "$H" --arg t "$(git -C "$A" rev-parse "$H^{tree}")" --argjson d "$DOCTOR" --argjson q "$CODE" --slurpfile r "$T/refs" \
  '.sha == $h and .tree == $t and .result == "pass" and .command == "sh suite.sh" and .run == "command" and .skips == [] and .project == "app" and .doctor == $d and .host == {principal: "qargi-b", qargi: $q}
   and .refs == $r[0] and .failing_tests == [] and (.seconds | type) == "number" and (.at | type) == "string"' "$T/doc" >/dev/null \
  && ok "a pass leaves a document: the record of the run with the project, the doctor, the host and the refs; the case of the tag ran" || no "document: $(cat "$T/doc")"
# shellcheck disable=SC2094
{ python3 -I "$ROOT/lib/marshal_sign.py" verify --signers "$T/signers" --principal qargi-b --sig "$T/sig" --ns "$NS" < "$(d_of "$H")/document" && cmp -s <(jq -j .document "$T/o") "$(d_of "$H")/document"; } \
  && ok "the signature verifies over the exact text of the answer" || no "signature"
sed 's/"pass"/"fail"/' "$T/doc" | python3 -I "$ROOT/lib/marshal_sign.py" verify --signers "$T/signers" --principal qargi-b --sig "$T/sig" --ns "$NS" 2>/dev/null && no "an altered text verifies" || ok "it does not verify over another text"
[ "$(LC_ALL=C ls -A "$(d_of "$H")" | tr '\n' ' ')" = ".pidlock document signature " ] && ok "nothing but the document and its signature stays: no clone, no bundle, no lock" || no "left: $(ls -A "$(d_of "$H")")"
[ -z "$(find "$SB" -maxdepth 1 -name 'release-wt.*')" ] && ok "the checkout of the run is gone" || no "worktree left"
jq -e --arg h "$H" '.verb == "feature verify" and .name == "names" and .head == $h and .result == "pass" and (has("host") | not)' "$SB/history/app.jsonl" >/dev/null && ok "the history here has the run, as one of this host" || no "history: $(cat "$SB/history/app.jsonl")"
[ -s "$SB/suite-logs/app.remote-${H:0:12}.log" ] && ok "the log of the suite is suite-logs/app.remote-COMMIT.log" || no "log: $(ls "$SB/suite-logs")"
[ "$(digest "$RB")" = "$r0" ] && ok "the project's own repository is what it was, byte for byte" || no "the repository changed"

# the state on one file system and the repository on another, where git cannot link the objects: the repository is copied to a tmpfs of a mount namespace
mkdir "$T/disk" "$T/far"; full; mv "$T/req" "$T/far/request.new"; cp "$T/bundle" "$T/far/bundle"
if command -v bwrap >/dev/null && bwrap --unshare-user --dev-bind / / --tmpfs "$T/disk" true 2>/dev/null; then
  # shellcheck disable=SC2016  # the text is for the shell of the namespace
  bwrap --unshare-user --dev-bind / / --tmpfs "$T/disk" sh -c 'cp -a "$1" "$2/app" && ! ln "$2/app/.git/HEAD" "$3/linked" 2>/dev/null && python3 -I "$4" clone --repo "$2/app" --dir "$3"' sh "$RB" "$T/disk" "$T/far" "$SR" > "$T/o" 2> "$T/e"
  { [ "$(a .ok)" = true ] && [ "$(git -C "$T/far/clone" rev-parse HEAD)" = "$H" ] && git -C "$T/far/clone" fsck --connectivity-only >/dev/null 2>&1; } && ok "a state and a repository on two file systems: the objects are copied" || no "two file systems: $(out)"
else echo "skip the clone across two file systems: unprivileged namespaces (bwrap) are not available here"; fi

# --- 5. again
full; send "$T/bundle"; n=$(runs)
{ [ "$(a .answer)" = "done" ] && [ "$n" = 1 ]; } && ok "a stored document is answered without a run" || no "stored: $(out)"
echo 1 > "$CTL/rc"; touch "$CTL/hold"; full '.again = true'; send "$T/bundle"
{ [ "$(a .answer)" = started ] && [ ! -e "$(d_of "$H")/document" ] && [ ! -e "$(d_of "$H")/signature" ]; } && ok "again: the stored document is removed and a new run starts" || no "again: $(out)"
rm "$CTL/hold"; until_state "$H" "done"
{ [ "$(runs)" = 2 ] && a .document | jq -e '.result == "fail" and .failing_tests == ["FAIL: test_x"] and .failing_total == 1' >/dev/null; } && ok "a fail leaves a document too, with the failing names" || no "fail: $(out)"
rm "$CTL/rc"
# shellcheck disable=SC2016  # the names are text: git takes them, and a shell would run them
W1='refs/tags/$(touch${IFS}'$CTL/owned')' W2="refs/tags/a'b\";touch\${IFS}$CTL/owned;"
request "$D0" '.refs = {"refs/remotes/origin/develop": .refs["refs/remotes/origin/develop"], "refs/remotes/origin/master": null, ($a): $c, ($b): $c}' --arg a "$W1" --arg b "$W2" --arg c "$D0"; cp "$T/req" "$T/req0"; send; r1=$(a .answer)
until_state "$D0" "done"; a .document | jq -c .skips > "$T/skips"
{ [ "$r1" = started ] && [ "$(cat "$T/skips")" = '["case tag: no tag v1"]' ]; } && ok "a commit that is here needs no bundle; a tag that is not named is not there, and the suite reports its case" || no "no bundle: $r1 $(cat "$T/skips")"
{ grep -qF "$W1 $D0" "$CTL/refs" && grep -qF "$W2 $D0" "$CTL/refs" && [ ! -e "$CTL/owned" ]; } && ok "a tag whose name a shell would run is a tag of the clone and nothing else" || no "tag names: $(cat "$CTL/refs")"
n=$(runs); jq '.again = true' "$T/req0" > "$T/req"; send
{ [ "$(a .answer)" = started ] && until_state "$D0" "done" && [ "$(runs)" = $((n + 1)) ]; } && ok "again without a bundle starts a new run" || no "again, no bundle: $(out)"

# --- 6. the doctor
# hold_slot: another run has the slot of the queue until T/go is there
hold_slot() { "$DA" suite run -- sh -c "touch $CTL/slot; until [ -e $T/go ]; do sleep 0.05; done" >/dev/null 2>&1 & wait_until '[ -e "$CTL/slot" ]' 30; }
let_slot() { touch "$T/go"; wait; rm "$T/go"; }
# suites: the entries of the whole-suite runs in the history here; the run by hand that holds the slot leaves a line of kind hand when it ends, which is none
suites() { if [ -f "$SB/history/app.jsonl" ]; then jq -s '[.[] | select(.entry_kind == "suite")] | length' "$SB/history/app.jsonl"; else echo 0; fi; }
reset; hold_slot; i=0   # the slot is taken all the time, so a run that ends has not waited for it
while IFS='|' read -r what file text f; do
  reset; [ -z "$file" ] || printf '%s\n' "$text" > "$CTL/$file"
  full "${f:-.}"; send "$T/bundle"; until_state "$H" gone
  { [ "$(a .reason.code)" = doctor-differs ] && [ "$(runs)" = 0 ] && [ "$(wc -l < "$CTL/doctors")" = 1 ]; } \
    && ok "a doctor that differs in its $what ends the run before the queue" || no "doctor $what: $(out)"
  i=$((i + 1))
done <<'D'
lines|tool|ok: more|
status|doctor-rc|3|
command|||.doctor.command = "make doctor"
D
[ "$i" = 3 ] || no "the table of the doctor cases was not read"
let_slot
reset; hold_slot; n=$(suites); full; send "$T/bundle"
queued() { ask "$H"; jq -e '.state == "queued" and .queue.place == 1 and (.queue.behind | contains("suite run"))' "$T/o" >/dev/null; }
wait_until queued 30 && ok "a run waits its turn in the queue, and ask says its place and behind what" || no "queued: $(out)"
{ [ -d "$(d_of "$H")/lock" ] && [ ! -e "$(d_of "$H")/checkout" ] && [ -z "$(wts)" ]; } && ok "while it waits it has no checkout and names none" || no "a checkout while it waits: $(wts) $(cat "$(d_of "$H")/checkout")"
echo "ok: updated" > "$CTL/tool"; let_slot; until_state "$H" gone
{ jq -e '.reason | .code == "doctor-differs" and .what == "lines" and .asked == null and .found == "ok: updated" and (.text | contains("updated"))' "$T/o" >/dev/null && [ "$(runs)" = 0 ] && [ "$(wc -l < "$CTL/doctors")" = 2 ] && [ "$(suites)" = "$n" ]; } \
  && ok "a tool that changed while the run waited ends it before the suite" || no "second doctor: $(out)"
reset; hold_slot; full '.queue_wait = 0'; send "$T/bundle"; until_state "$H" gone
{ [ "$(a .reason.code)" = suite-queue-busy ] && [ "$(runs)" = 0 ]; } && ok "queue_wait bounds the wait, and the reason is the code of the refusal" || no "queue_wait: $(out)"
let_slot
# the quiet start of this host applies to a run it makes for another (the stand-in QARGI_TEST_LOAD for its load): refused before the suite, the reason is the code
reset; n=$(suites); echo 0.90 > "$T/load"; "$DA" suite quiet --load 0.5 --wait 0 >/dev/null
full; QARGI_TEST_LOAD=$T/load send "$T/bundle"; until_state "$H" gone
{ [ "$(a .reason.code)" = suite-host-busy ] && [ "$(runs)" = 0 ] && [ "$(suites)" = "$n" ]; } \
  && ok "the quiet start of the host that runs refuses a served run before its suite, and the reason is the code" || no "quiet: $(out)"
"$DA" suite quiet --off >/dev/null
# a commit whose suite passes only with a file that its doctor leaves (an ignored one, which git status does not show): in a clean checkout the suite fails, so it fails here
git -C "$A" checkout -q -b feature/leaves "$D0"; echo built > "$A/.gitignore"
printf '[ ! -e built/helper ] || echo "fail: the checkout is not clean"\nmkdir -p built; echo x > built/helper; echo "ok: tool 1.0"; echo doctor >> %s\n' "$CTL/doctors" > "$A/doctor.sh"
printf 'echo run >> %s\n[ -e built/helper ] || { echo "FAIL: test_needs_helper"; exit 1; }\n' "$CTL/runs" > "$A/suite.sh"
git -C "$A" add -A; git -C "$A" commit -q -m leaves; L=$(git -C "$A" rev-parse HEAD)
reset; request "$L"; bundled refs/heads/feature/leaves --tags refs/remotes/origin/develop "^$D0"; send "$T/bundle"; until_state "$L" "done"
{ [ "$(runs)" = 1 ] && [ "$(wc -l < "$CTL/doctors")" = 2 ] && a .document | jq -e '.result == "fail" and .failing_tests == ["FAIL: test_needs_helper"] and .doctor.lines == ["ok: tool 1.0"]' >/dev/null; } \
  && ok "the suite and each run of the doctor start in a clean checkout: what a doctor leaves makes no pass" || no "left by the doctor: $(out)"
# directories that nobody may write to, left by the doctor and by the suite: the checkouts go all the same, and one that cannot be removed is named
git -C "$A" checkout -q -b feature/shut "$D0"; lock='mkdir shut; touch shut/in; chmod a-w shut'
printf '%s\necho "ok: tool 1.0"; echo doctor >> %s\n' "$lock" "$CTL/doctors" > "$A/doctor.sh"; printf '%s\necho run >> %s\n' "$lock" "$CTL/runs" > "$A/suite.sh"
git -C "$A" commit -qam shut; L=$(git -C "$A" rev-parse HEAD)
shut() { request "$L" "$@"; bundled refs/heads/feature/shut --tags refs/remotes/origin/develop "^$D0"; wire "$T/bundle" | PATH=$T/keepbin:$PATH "$DA" suite serve >"$T/o" 2>"$T/e"; until_state "$L" "done"; }
reset; shut
{ [ "$(runs)" = 1 ] && [ -z "$(wts)" ] && [ ! -e "$(d_of "$L")/checkout" ]; } && ok "read-only directories in a checkout do not keep it" || no "read-only: $(wts) $(out)"
if [ "$(id -u)" != 0 ]; then
  # a stand-in chmod: the tool cannot open the directories, as when another user owns them
  mkdir "$T/keepbin"; printf '#!/bin/sh\n[ "$1" != u+rwx ] || exit 1\nexec %s "$@"\n' "$(command -v chmod)" > "$T/keepbin/chmod"; chmod +x "$T/keepbin/chmod"
  shut '.again = true'; n=$(wts | wc -l)
  { [ "$(runs)" = 2 ] && [ "$n" = 3 ] && [ "$(LC_ALL=C sort "$(d_of "$L")/checkout")" = "$(wts)" ]; } && ok "a checkout that cannot be removed is named in the directory of the commit, and the result stands" || no "kept: $n $(cat "$(d_of "$L")/checkout") $(out)"
  rm -r "$T/keepbin"; shut '.again = true'
  { [ "$(runs)" = 3 ] && [ -z "$(wts)" ] && [ ! -e "$(d_of "$L")/checkout" ]; } && ok "the next run of the commit removes it" || no "kept after: $(wts)"
else echo "skip a checkout that cannot be removed: root removes everything"; fi
# killed while the doctor runs: its checkout is one that the next run removes
reset; touch "$CTL/doctor-hold"; full; send "$T/bundle"; wait_until '[ -s "$CTL/doctors" ]' 30; read -r p _ < "$(d_of "$H")/lock/pid"; kill -KILL -- "-$p"; until_state "$H" gone
n=$(find "$SB" -maxdepth 1 -name 'release-wt.*' | wc -l); rm "$CTL/doctor-hold"; full; send "$T/bundle"; r1=$(a .answer); until_state "$H" "done"
{ [ "$n" = 1 ] && [ "$r1" = started ] && [ -z "$(find "$SB" -maxdepth 1 -name 'release-wt.*')" ]; } && ok "the checkout of a doctor that was running when the run was killed goes with the next run" || no "killed in the doctor: $n $r1 $(find "$SB" -maxdepth 1 -name 'release-wt.*')"

# killed while git makes a checkout: its path was written down before, so the next run finds that one too
mkdir "$T/gitbin"; printf '#!/bin/sh\ncase " $* " in *" worktree add "*) touch %s; until [ ! -e %s ]; do sleep 0.05; done;; esac\nexec %s "$@"\n' "$CTL/adding" "$CTL/add-hold" "$(command -v git)" > "$T/gitbin/git"; chmod +x "$T/gitbin/git"
reset; touch "$CTL/add-hold"; full; wire "$T/bundle" | PATH=$T/gitbin:$PATH "$DA" suite serve >"$T/o" 2>"$T/e"; wait_until '[ -e "$CTL/adding" ]' 30
read -r p _ < "$(d_of "$H")/lock/pid"; kill -KILL -- "-$p"; rm "$CTL/add-hold"; until_state "$H" gone; n=$(find "$SB" -maxdepth 1 -name 'release-wt.*' | wc -l)
full; send "$T/bundle"; r1=$(a .answer); until_state "$H" "done"
{ [ "$n" = 1 ] && [ "$r1" = started ] && [ -z "$(find "$SB" -maxdepth 1 -name 'release-wt.*')" ]; } && ok "a checkout that was being made when the run was killed goes with the next run" || no "killed in git worktree add: $n $r1 $(find "$SB" -maxdepth 1 -name 'release-wt.*')"

# --- 7. two callers at once, a run that is killed
reset; touch "$CTL/hold"; full; wire "$T/bundle" > "$T/wire"
for i in 1 2 3; do "$DA" suite serve < "$T/wire" > "$T/o.$i" 2>&1 & done; wait
{ [ "$(cat "$T"/o.? | jq -r .answer | sort | tr '\n' ' ')" = "running running started " ]; } && ok "callers at one moment: one starts the run, the others are told that it runs" || no "at once: $(cat "$T"/o.?)"
wait_until '[ -s "$CTL/head" ]' 30; read -r p _ < "$(d_of "$H")/lock/pid"
[ "$(ps -o sid= -p "$p" | tr -d ' ')" = "$p" ] && ok "the run is in a session of its own" || no "session: $p"
kill -KILL -- "-$p"; until_state "$H" gone
{ [ "$(a .reason)" = null ] && [ "$(runs)" = 1 ] && [ ! -e "$(d_of "$H")/document" ]; } && ok "a run that was killed leaves no document, and ask says gone" || no "killed: $(out)"
rm "$CTL/hold"; full; send "$T/bundle"
{ [ "$(a .answer)" = started ] && until_state "$H" "done" && [ "$(runs)" = 2 ] && [ -z "$(find "$SB" -maxdepth 1 -name 'release-wt.*')" ]; } && ok "the same request then starts a run again, and what the killed one left is gone" || no "after the kill: $(out)"
reset; touch "$CTL/hold"; full; send "$T/bundle"; wait_until '[ -s "$CTL/head" ]' 30; read -r p _ < "$(d_of "$H")/lock/pid"; kill -TERM -- "-$p"; rm "$CTL/hold"; until_state "$H" gone
{ [ "$(a .reason.code)" = run-interrupted ] && [ ! -e "$(d_of "$H")/clone" ] && [ -z "$(find "$SB" -maxdepth 1 -name 'release-wt.*')" ]; } && ok "a run that is stopped says so and removes its clone and checkout" || no "stopped: $(out)"

# --- 8. declared gates
cp "$P" "$T/answers"; jq '.gates = [{name: "unit", tier: "feature", command: "sh suite.sh"}, {name: "site", tier: "release", command: "false"}]' "$T/answers" > "$P"
ask "$H"; c=$(a .project.command); reset; full '.command = $c | del(.refs["refs/tags/v1"])' --arg c "$c"; send "$T/bundle"; r1=$(a .answer); until_state "$H" "done"
{ [ "$r1" = started ] && a .document | jq -e --arg c "$c" '.command == $c and .run == "gates" and (.gates | map(.name + " " + .result)) == ["unit pass"] and .skips == ["unit: case tag: no tag v1"]' >/dev/null; } \
  && ok "with declared gates the gates of a feature run, and the document lists them" || no "gates: $r1 $c $(out)"
cp "$T/answers" "$P"

# --- 9. verify.environment: a refusal of the launcher
mkdir -p "$T/fakebin"; cp "$ROOT/tests/fixtures/fake-systemd-run" "$T/fakebin/systemd-run"; chmod +x "$T/fakebin/systemd-run"
export FAKE_SYSTEMD_MODE_FILE=$T/mode FAKE_SYSTEMD_LOG=$T/fakelog
E='{"cpu_quota": "200%"}'
jq --argjson d "$E" '.verify = {environment: $d}' "$P" > "$P.new" && mv "$P.new" "$P"; python3 -I "$ROOT/lib/suite_env.py" approved set app "$E" --by test --state "$SB" >/dev/null
for m in old nouser; do   # a refusal with a report, and a scope that could not be made and left none
  echo "$m" > "$T/mode"; reset; full '.environment_id = $e' --arg e "$(python3 -I "$ROOT/lib/suite_env.py" id "$E")"
  wire "$T/bundle" | PATH=$T/fakebin:$PATH "$DA" suite serve >"$T/o" 2>"$T/e"; r1=$(a .answer); until_state "$H" gone
  { [ "$r1" = started ] && a .reason.code | grep -q '^verify-env-cpu' && ! a .reason.text | grep -q 'plan token\|--waive-environment' && [ "$(runs)" = 0 ]; } \
    && ok "a run that the launcher refused ($m) says gone, with the launcher's code" || no "launcher $m: $r1 $(out) $(cat "$(d_of "$H")/errors")"
done

[ "$(digest "$RB")" = "$r0" ] && ok "after every run the project's own repository is what it was" || no "the repository changed"
[ $fail = 0 ] && echo "suite serve: all ok"; exit $fail
