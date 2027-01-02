#!/usr/bin/env bash
# qargi gate as qargi ships it: bin/qargi, lib/gate.py, --remote, merge and the member guard. The spec's own cases are in
# tests/conformance/check-record.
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
stm() { jq -r .payload "$1" | base64 -d; }          # the statement of a record file
rj() { stm "$2" | jq -r ".predicate | $1"; }      # rj FILTER FILE
word() { [[ $LAST =~ ^check-record/2\ $1\  ]]; }

g() { env GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.invalid git -C "$R" "$@"; }
read -r typ k comment < "$CRD/keys/k-good.pub"
SHA_NONE=$(python3 -I "$CRD/profile.py" builtin none)
SHA_DEFAULT=$(python3 -I "$CRD/profile.py" builtin default --dir "$P")
SHA_OV=$(python3 -I "$CRD/profile.py" write ov --dir "$P" --bind "overlay:$T/cache")
git init -q -b main "$R"
mkdir -p "$R/.check-record"
printf '%s namespaces="check-record/2" %s %s\n' "$comment" "$typ" "$k" > "$R/.check-record/allowed_signers"
printf 'none %s\ndefault %s\nov %s\n' "$SHA_NONE" "$SHA_DEFAULT" "$SHA_OV" > "$R/.check-record/sandbox_profiles"
printf 'none\n' > "$R/.check-record/envs"
printf 'build/\n' > "$R/.gitignore"
g add -A && g commit -qm base
g config user.name Caller && g config user.email caller@example.invalid
B0=$(g rev-parse HEAD)
echo one > "$R/one.txt"; g add -A && g commit -qm subject
S1=$(g rev-parse HEAD); TREE_S1=$(g rev-parse 'HEAD^{tree}')
echo a > "$T/cache/a"
printf 'a true\n' > "$T/pass"; printf 'a false\n' > "$T/fail"; SLP=30.$$; printf 'a sleep %s\n' "$SLP" > "$T/slow"; printf 'a test -f one.txt\n' > "$T/other"
gate() { "$Q" gate "$@"; }
std() { local v=$1; shift; gate "$v" --repo "$R" --ledger "$L" --private-root "$PR" "$@"; }
runner() { std run --key "$KEY" --profiles "$P" "$@"; }
records() { find "$L" -name '[0-9][0-9][0-9][0-9].*.json' 2>/dev/null | sort; }
results() { local f; for f in $(records); do rj .result "$f"; done | paste -sd' ' -; }
subjects() { g for-each-ref --format='%(refname)' refs/check-record/subject/ | wc -l; }

for args in "" "frob" "run --frob x" "run --repo" "run --repo $R --repo $R" "check --sandbox none --repo $R" "gc-subjects" "run --force --repo $R" \
            "check --repo $R --checks $T/pass -- true" "run extra"; do
  # shellcheck disable=SC2086
  run gate $args
  [ "$RC" = 2 ] && ok "usage error: gate $args" || { no "gate $args exits 2 (rc=$RC)"; shown; }
done
[ ! -e "$L" ] && ok "no usage error wrote a ledger" || no "a usage error made $L"

run "$Q" gate --help
{ [ "$RC" = 0 ] && grep -q 'gate run' "$T/o" && grep -q 'gc-subjects' "$T/o"; } && ok "qargi gate --help shows the verbs" || { no "gate --help (rc=$RC)"; shown; }
run "$Q" gate run --help
{ [ "$RC" = 0 ] && grep -q -- '--checks' "$T/o" && grep -q -- '--sandbox' "$T/o"; } && ok "qargi gate run --help shows its options" || { no "gate run --help (rc=$RC)"; shown; }

run gate key --key "$KEY"
{ [ "$RC" = 0 ] && grep -qx 'principal qargi-00000000000000a1' "$T/o" && grep -q 'namespaces="check-record/2"' "$T/o"; } \
  && ok "gate key prints the principal and the allowed_signers line" || { no "gate key (rc=$RC)"; shown; }
chmod 644 "$KEY"; run gate key --key "$KEY"; chmod 600 "$KEY"
[ "$RC" = 2 ] && ok "gate key refuses a key that others can read" || { no "gate key of a 0644 key (rc=$RC)"; shown; }

run std check --commit "$S1" --checks "$T/pass"
{ [ "$RC" = 1 ] && word none && [ ! -e "$L" ]; } && ok "check of a key never run is none and creates no ledger" || { no "check before a run (rc=$RC)"; shown; }

"$Q" gate run --repo "$R" --ledger "$L" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --checks "$T/slow" --sandbox none >"$T/bg.o" 2>"$T/bg.e" &
BG=$!
# hermetic: allow pgrep (the whole command line sleep 30.$$ holds this test's pid, so -x matches the step of this run and no other)
pending_there() { [ "$(records | wc -l)" = 1 ] && pgrep -fx "sleep $SLP" >/dev/null; }
if wait_until pending_there 20; then
  comm=$(cat "/proc/$BG/comm" 2>/dev/null)
  case $comm in python*) ok "bin/qargi execs the gate: pid $BG is $comm";; *) no "pid $BG is $comm, not the gate";; esac
  [ "$(subjects)" = 1 ] && ok "the running gate holds its subject ref" || no "subject refs while running: $(subjects)"
  kill -TERM "$BG"; wait "$BG"; rc=$?
  { [ "$rc" = 143 ] && [ "$(results)" = pending ] && ! grep -q '^check-record/2' "$T/bg.o"; } \
    && ok "SIGTERM exits 143 and leaves the pending record only" || { no "SIGTERM: rc=$rc records=[$(results)]"; cat "$T/bg.o" "$T/bg.e"; }
  # hermetic: allow pgrep (as above: sleep 30.$$ is this run's step only)
  wait_until '! pgrep -fx "sleep $SLP" >/dev/null' 5 && ok "the step died with the gate" || no "the sleep of the step outlived the gate"
  [ "$(subjects)" = 1 ] && ok "the subject ref of the dead run stays (its run has no ending record)" || no "subject refs after SIGTERM: $(subjects)"
  run gate gc-subjects --repo "$R" --ledger "$L"
  { [ "$RC" = 0 ] && [ "$LAST" = "check-record/2 gc-subjects removed=0 kept=1" ]; } && ok "gc-subjects keeps the ref of a run with no ending record" || { no "gc-subjects (rc=$RC)"; shown; }
  run std check --commit "$S1" --checks "$T/slow"
  { [ "$RC" = 1 ] && word fail; } && ok "check reads a dead pending record as fail" || { no "check after SIGTERM (rc=$RC)"; shown; }
  run runner --commit "$S1" --checks "$T/slow" --sandbox none
  { [ "$RC" = 1 ] && word fail && [ "$(results)" = "pending fail" ]; } \
    && ok "the next run settles the dead pending record with an interrupted fail" || { no "run after SIGTERM (rc=$RC) [$(results)]"; shown; }
  [ "$(rj .reason "$(records | tail -n 1)")" = interrupted ] && ok "its reason is interrupted" || no "reason $(rj .reason "$(records | tail -n 1)")"
  run gate gc-subjects --repo "$R" --ledger "$L"
  { [ "$RC" = 0 ] && [ "$LAST" = "check-record/2 gc-subjects removed=1 kept=0" ] && [ "$(subjects)" = 0 ]; } \
    && ok "gc-subjects then removes the ref" || { no "gc-subjects after the ending record (rc=$RC)"; shown; }
else
  no "the slow run did not reach its step: $(cat "$T/bg.o" "$T/bg.e")"; kill -KILL "$BG" 2>/dev/null; wait "$BG" 2>/dev/null
fi
rm -rf "$L"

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

run runner --commit "$S1" --checks "$T/fail" --sandbox none
{ [ "$RC" = 1 ] && word fail; } && ok "a failing step is a fail, exit 1" || { no "run fail (rc=$RC)"; shown; }
run std check --commit "$S1" --checks "$T/fail"
{ [ "$RC" = 1 ] && word fail; } && ok "check reads the fail" || { no "check fail (rc=$RC)"; shown; }

echo gone > "$R/gone.txt"; g add -A && g commit -qm 'subject with a lost blob'
S2=$(g rev-parse HEAD); TREE_S2=$(g rev-parse "HEAD^{tree}"); blob=$(g rev-parse HEAD:gone.txt)
g reset -q --hard "$S1"
rm -f "$R/.git/objects/${blob:0:2}/${blob:2}"
run runner --commit "$S2" --checks "$T/pass" --sandbox none
{ [ "$RC" = 1 ] && word error && grep -q 'not clean' "$T/e"; } && ok "a clone missing a blob is found by the clean check: an aborted run, error, exit 1" || { no "damaged clone (rc=$RC)"; shown; }
last=$(find "$L/check-record-2/$TREE_S2" -name "[0-9][0-9][0-9][0-9].*.json" | sort | tail -n 1)
{ [ "$(rj .result "$last")" = aborted ] && [ "$(rj .reason "$last")" = infrastructure ]; } \
  && ok "the aborted record has reason infrastructure" || no "aborted record: $(rj '{result,reason}' "$last")"

X=$(g commit-tree "$(g rev-parse "$B0^{tree}")" -m 'a replacement with another tree and no parent')
g replace "$S1" "$X"
# plain git must follow the replace ref here whatever the environment says: the verify launcher sets GIT_NO_REPLACE_OBJECTS=1
[ "$(env -u GIT_NO_REPLACE_OBJECTS git -C "$R" -c core.useReplaceRefs=true rev-parse "$S1^{tree}")" != "$TREE_S1" ] || no "the replace ref is not in force for plain git"
run env GIT_NO_REPLACE_OBJECTS= "$Q" gate check --repo "$R" --ledger "$L" --private-root "$PR" --commit "$S1" --checks "$T/pass"
{ [ "$RC" = 0 ] && word pass && [[ $LAST == *" tree=$TREE_S1 base=$B0 "* ]]; } \
  && ok "check reads the stored subject under a replace ref: the pass of its own tree and base" || { no "check under a replace ref (rc=$RC)"; shown; }
printf 'a test -f one.txt\nb true\n' > "$T/rep"
run runner --commit "$S1" --checks "$T/rep" --sandbox none
want=$(sha256sum < "$T/rep" | cut -d' ' -f1); rec=''
while IFS= read -r f; do [ "$(rj .checks.fileSha256 "$f")" = "$want" ] && rec=$f; done < <(find "$L/check-record-2/$TREE_S1/$B0" -name '0000.pending.json')
{ [ "$RC" = 0 ] && word pass && [[ $LAST == *" tree=$TREE_S1 base=$B0 "* ]] && [ -n "$rec" ] \
    && [ "$(rj '.parents | join(" ")' "$rec")" = "$B0" ]; } \
  && ok "run keys and records the stored subject under a replace ref, and its steps see the stored tree" || { no "run under a replace ref (rc=$RC)"; shown; }
g replace -d "$S1" >/dev/null
before=$(records)
printf '%s\n' "$S1" > "$R/.git/info/grafts"
for v in run check; do
  if [ "$v" = run ]; then run runner --commit "$S1" --checks "$T/other" --sandbox none; else run std check --commit "$S1" --checks "$T/pass"; fi
  { [ "$RC" = 2 ] && grep -q 'graft file' "$T/e" && [ "$(records)" = "$before" ] && ! grep -q '^check-record/2' "$T/o"; } \
    && ok "gate $v refuses a repository with a graft file: exit 2, nothing written" || { no "gate $v with a graft file (rc=$RC)"; shown; }
done
: > "$R/.git/info/grafts"
run std check --commit "$S1" --checks "$T/pass"
{ [ "$RC" = 0 ] && word pass; } && ok "an empty graft file is no graft" || { no "check with an empty graft file (rc=$RC)"; shown; }
rm -f "$R/.git/info/grafts"

# a gitlink in the subject: the clean check would run git status, with the gate's rights, in a nested repository that the step can write
gi=$T/gitlink.idx; rm -f "$gi"
GIT_INDEX_FILE=$gi g read-tree "$S1"
GIT_INDEX_FILE=$gi g update-index --add --cacheinfo "160000,$B0,sub"
SG=$(g commit-tree "$(GIT_INDEX_FILE=$gi g write-tree)" -p "$S1" -m 'a subject with a gitlink')
before=$(records)
run runner --commit "$SG" --checks "$T/pass" --sandbox none
{ [ "$RC" = 2 ] && grep -q 'gitlink' "$T/e" && [ "$(records)" = "$before" ] && [ "$(subjects)" = 0 ] && ! grep -q '^check-record/2' "$T/o"; } \
  && ok "a subject tree with a gitlink is refused: exit 2, nothing written" || { no "gitlink subject (rc=$RC)"; shown; }

SHA_DOT=$(python3 -I "$CRD/profile.py" write dot --dir "$P" --set "PATH=$PATH:")  # fixture R22, by run and by merge
printf 'none %s\ndot %s\n' "$SHA_NONE" "$SHA_DOT" > "$T/sp"
cp "$R/.check-record/allowed_signers" "$R/.check-record/envs" "$T/" && mkdir -p "$T/trust" && mv "$T/allowed_signers" "$T/envs" "$T/trust/" && mv "$T/sp" "$T/trust/sandbox_profiles"
before=$(records)
run runner --commit "$S1" --checks "$T/pass" --trust "$T/trust" --sandbox dot
{ [ "$RC" = 2 ] && grep -q "PATH entry '' " "$T/e" && [ "$(records)" = "$before" ] && [ "$(subjects)" = 0 ] && [ -z "$(ls -A "$PR")" ]; } \
  && ok "a PATH with an empty entry in the profile: exit 2, nothing written" || { no "profile PATH (rc=$RC)"; shown; }

# the caller's PATH is judged before any program is looked up there, also when the profile has a PATH of its own
SHA_SETP=$(python3 -I "$CRD/profile.py" write setp --dir "$P" --set "PATH=$PATH")
printf 'none %s\nsetp %s\n' "$SHA_NONE" "$SHA_SETP" > "$T/trust/sandbox_profiles"
mkdir "$T/cwd"; for f in git ssh-keygen; do printf '#!/bin/sh\necho "$0" >> "%s"\nexec "%s" "$@"\n' "$T/ran" "$(command -v "$f")" > "$T/cwd/$f"; chmod 755 "$T/cwd/$f"; done
says_how() { grep -qF 'start the gate with a PATH without it (leave the virtual environment, or `env PATH=... qargi gate ...`)' "$T/e" && ! grep -q '^usage' "$T/e"; }
incwd() { (cd "$T/cwd" && PATH=.:$PATH python3 -I "$ROOT/lib/gate.py" "$@"); }
for v in "run --commit $S1 --checks $T/pass --key $KEY --profiles $P --trust $T/trust --sandbox setp" "check --commit $S1 --checks $T/pass" gc-subjects \
         "merge --into main --from main --checks $T/pass --key $KEY -- true {expect-commit} {expect-base}"; do
  rm -f "$T/ran"
  # shellcheck disable=SC2046,SC2086
  run incwd ${v%% *} --repo "$R" --ledger "$L" $(cut -s -d' ' -f2- <<<"$v")
  { [ "$RC" = 2 ] && grep -q "PATH entry '\.' " "$T/e" && says_how && [ ! -e "$T/ran" ]; } && ok "PATH=.:... with gate ${v%% *}: exit 2 before a program is started from there" \
    || { no "PATH=. with ${v%% *} (rc=$RC, started: $(sort "$T/ran" 2>/dev/null | uniq -c | tr '\n' ' '))"; shown; }
done
rm -f "$T/ran"; run incwd key --key "$KEY"
{ [ "$RC" = 2 ] && says_how && [ ! -e "$T/ran" ]; } && ok "and with gate key" || { no "PATH=. with key (rc=$RC)"; shown; }

# an error that is not an OSError, between the pending record and the first step, is an aborted run as well
printf 'a true\nb true\n' > "$T/abort"
planted() {
  python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1])
import gate
def planted(self):
    raise ValueError("planted before the first step")
gate.Gate._make_clone = planted
sys.exit(gate.main(sys.argv[2:]))' "$ROOT/lib" run --repo "$R" --ledger "$L" --private-root "$PR" --key "$KEY" --profiles "$P" "$@"
}
run planted --commit "$S1" --checks "$T/abort" --sandbox none
want=$(sha256sum < "$T/abort" | cut -d' ' -f1); kd=''
while IFS= read -r f; do [ "$(rj .checks.fileSha256 "$f")" = "$want" ] && kd=$(dirname "$f"); done < <(find "$L/check-record-2/$TREE_S1/$B0" -name '0000.pending.json')
{ [ "$RC" = 1 ] && word error && grep -q 'planted before the first step' "$T/e" && [ -n "$kd" ] && [ -f "$kd/0001.aborted.json" ] \
    && [ "$(rj .reason "$kd/0001.aborted.json")" = infrastructure ]; } \
  && ok "a ValueError before the first step writes the aborted record: error, exit 1" || { no "planted ValueError (rc=$RC) [$(ls "$kd" 2>/dev/null | tr '\n' ' ')]"; shown; }
run std check --commit "$S1" --checks "$T/abort"
{ [ "$RC" = 1 ] && word none; } && ok "after the aborted run the key has no verdict (none), not a fail" || { no "check after the planted error (rc=$RC)"; shown; }
run runner --commit "$S1" --checks "$T/abort" --sandbox none
{ [ "$RC" = 0 ] && word pass && [ -f "$kd/0003.pass.json" ]; } && ok "the next run of the key passes" || { no "run after the planted error (rc=$RC)"; shown; }

# the main working tree beside the common git directory is protected too, wherever a linked worktree lies
WT=$T/wt
g worktree add -q --detach "$WT" "$S1"
run gate run --repo "$WT" --ledger "$T/LW" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --checks "$T/pass" --sandbox none
{ [ "$RC" = 0 ] && word pass && [[ $LAST == *" tree=$TREE_S1 base=$B0 "* ]]; } && ok "a run with --repo a linked worktree passes" || { no "run in a linked worktree (rc=$RC)"; shown; }
mkdir -p "$R/bindme" "$T/trust2"
SHA_WB=$(python3 -I "$CRD/profile.py" write wb --dir "$P" --bind "ro:$R/bindme")
cp "$R/.check-record/allowed_signers" "$R/.check-record/envs" "$T/trust2/"
printf 'none %s\ndefault %s\nwb %s\n' "$SHA_NONE" "$SHA_DEFAULT" "$SHA_WB" > "$T/trust2/sandbox_profiles"
run gate run --repo "$WT" --ledger "$T/LW2" --private-root "$PR" --key "$KEY" --profiles "$P" --trust "$T/trust2" --commit "$S1" --checks "$T/pass" --sandbox wb
{ [ "$RC" = 2 ] && grep -q "lies inside the protected path .*/r$" "$T/e" && [ ! -e "$T/LW2" ]; } \
  && ok "the main working tree of a linked worktree is protected: a bind inside it is refused, exit 2, nothing written" || { no "bind inside the main working tree (rc=$RC)"; shown; }

mkdir -p "$WT/.venv/bin"
for v in "run --commit $S1 --key $KEY --profiles $P --sandbox none" "check --commit $S1" \
         "merge --into main --from main --key $KEY --profiles $P --sandbox none -- true {expect-commit} {expect-base}"; do
  # shellcheck disable=SC2046,SC2086
  run env PATH="$WT/.venv/bin:$PATH" python3 -I "$ROOT/lib/gate.py" ${v%% *} --repo "$R" --ledger "$T/LW3" --checks "$T/pass" $(cut -s -d' ' -f2- <<<"$v")
  { [ "$RC" = 2 ] && grep -qF "PATH entry '$WT/.venv/bin' " "$T/e" && says_how && [ ! -e "$T/LW3" ]; } \
    && ok "gate ${v%% *} with the virtual environment of a worktree on PATH: the refusal says to leave it" || { no "PATH advice of ${v%% *} (rc=$RC)"; shown; }
done
SHA_WP=$(python3 -I "$CRD/profile.py" write wp --dir "$P" --set "PATH=$WT/.venv/bin:$PATH")
SHA_OP=$(python3 -I "$CRD/profile.py" write op --dir "$P" --bind "overlay:$T/cache" --set "PATH=$T/cache:$PATH")
printf 'none %s\nwp %s\nop %s\n' "$SHA_NONE" "$SHA_WP" "$SHA_OP" > "$T/trust2/sandbox_profiles"
for v in "wp take it out of the PATH in env.set of the profile wp" "op bind only the part of the cache that holds no programs"; do
  run gate run --repo "$R" --ledger "$T/LW3" --private-root "$PR" --key "$KEY" --profiles "$P" --trust "$T/trust2" --commit "$S1" --checks "$T/pass" --sandbox "${v%% *}"
  { [ "$RC" = 2 ] && grep -qF "a tool; ${v#* }" "$T/e" && ! grep -q '^usage' "$T/e" && [ ! -e "$T/LW3" ]; } \
    && ok "a PATH of the profile ${v%% *}: the refusal says '${v#* }'" || { no "PATH advice for the profile ${v%% *} (rc=$RC)"; shown; }
done
g worktree remove --force "$WT"; rm -rf "$R/bindme" "$P"/{wb,wp,op}.json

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

# each case has a ledger of its own, so the mirror it pushes is known exactly
PA=qargi-00000000000000a1
mkbare() { git init -q --bare "$1" && git -C "$1" fetch -q "$R" refs/heads/main:refs/heads/main && git -C "$1" update-ref refs/tags/t0 "$B0"; }
rtip() { git -C "$1" rev-parse -q --verify "refs/check-record/2/$TREE_S1^{commit}" 2>/dev/null; }
rrefs() { git -C "$1" for-each-ref --format='%(refname) %(objectname)'; }
own_refs() { g for-each-ref --format='%(refname) %(objectname)' | grep -v '^refs/check-record/'; }
tool_refs() { g for-each-ref --format='%(refname)' "refs/check-record/$1" | wc -l; }
recs_of() { find "$1" -name '[0-9][0-9][0-9][0-9].*.json' 2>/dev/null | sort; }
rgate() { local l=$1; shift; gate run --repo "$R" --ledger "$l" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --sandbox none "$@"; }
BR=$T/rem.git; mkbare "$BR" || no "cannot make the bare remote $BR"
rem_before=$(rrefs "$BR"); own_before=$(own_refs)

run rgate "$T/LR1" --checks "$T/pass" --remote "$BR"
{ [ "$RC" = 0 ] && word pass && [ -n "$(rtip "$BR")" ]; } && ok "run --remote passes and pushes the record ref" || { no "run --remote (rc=$RC)"; shown; }
kd=$(dirname "$(recs_of "$T/LR1" | head -n 1)"); rel=${kd#"$T/LR1/check-record-2/$TREE_S1/"}
tip1=$(rtip "$BR")
want=$(printf '%s\n' "$rel/$PA/0000.pending.json" "$rel/$PA/0001.pass.json")
[ "$(git -C "$BR" ls-tree -r --name-only "$tip1")" = "$want" ] && ok "the mirror holds the pending and the pass record" \
  || no "the mirror holds: $(git -C "$BR" ls-tree -r --name-only "$tip1" | tr '\n' ' ')"
same=1; for f in 0000.pending.json 0001.pass.json; do
  git -C "$BR" cat-file blob "$tip1:$rel/$PA/$f" | cmp -s - "$kd/$f" || { same=0; no "the mirror's $f differs from the ledger's"; }; done
[ "$same" = 1 ] && ok "every mirror file is byte-equal to the ledger's"
{ [ -z "$(git -C "$BR" rev-list --parents -n 1 "$tip1" | cut -s -d' ' -f2)" ] && [ "$(git -C "$BR" log -1 --format=%s "$tip1")" = "check-record/2 $TREE_S1" ]; } \
  && ok "a new record ref is one root commit named check-record/2 <tree>" || no "the first record commit: $(git -C "$BR" log -1 --format='%P %s' "$tip1")"
[ "$(rrefs "$BR")" = "$(printf '%s\nrefs/check-record/2/%s %s' "$rem_before" "$TREE_S1" "$tip1" | LC_ALL=C sort)" ] \
  && ok "the push adds the record ref and changes no branch or tag of the remote" || no "the remote's refs: $(rrefs "$BR" | tr '\n' ' ')"
{ [ "$(own_refs)" = "$own_before" ] && [ "$(g rev-parse -q --verify "refs/check-record/2/$TREE_S1")" = "$tip1" ] && [ "$(tool_refs fetch/)" = 0 ]; } \
  && ok "the real repository keeps its refs, holds the pushed tip locally and no private fetch ref" \
  || no "the real repository's refs: $(g for-each-ref --format='%(refname)' | tr '\n' ' ')"

run rgate "$T/LR1" --checks "$T/pass" --remote "$BR"
{ [ "$RC" = 0 ] && word pass && [ "$(rtip "$BR")" = "$tip1" ]; } && ok "a second run of the passed key pushes nothing" || { no "rerun --remote (rc=$RC)"; shown; }
again2=$(g commit-tree "$TREE_S1" -p "$B0" -m 'made again')
run gate run --repo "$R" --ledger "$T/LR8" --private-root "$PR" --key "$KEY" --profiles "$P" --sandbox none --commit "$again2" --checks "$T/pass" --remote "$BR"
{ [ "$RC" = 1 ] && word refused && [ -z "$(recs_of "$T/LR8")" ] && [ "$(rtip "$BR")" = "$tip1" ] && grep -qF "has a record of the commit $S1, not of $again2" "$T/e" \
  && grep -qF 'docs/flow/gate.md, "When the source is up to date and was gated itself"' "$T/e"; } && ok "run --remote on another commit with the same content is refused, and the message names the guide" || { no "run --remote on a commit made again (rc=$RC)"; shown; }

g remote add records "$BR"
run rgate "$T/LR2" --checks "$T/other" --remote records
tip2=$(rtip "$BR")
{ [ "$RC" = 0 ] && word pass && [ -n "$tip2" ] && [ "$tip2" != "$tip1" ]; } && ok "--remote takes a configured remote name" || { no "run --remote records (rc=$RC)"; shown; }
pend2=$(recs_of "$T/LR2" | head -n 1)
[ "$(rj .treePrev "$pend2")" = "$(stm "$kd/0001.pass.json" | sha256sum | cut -d' ' -f1)" ] \
  && ok "the remote's records are fetched before the pending record: its treePrev is the pushed pass" || no "tree_prev $(rj .treePrev "$pend2")"
[ "$(git -C "$BR" rev-list --parents -n 1 "$tip2")" = "$tip2 $tip1" ] && ok "the second push is a fast-forward commit with the first tip as its one parent" \
  || no "the second record commit: $(git -C "$BR" rev-list --parents -n 1 "$tip2")"
{ [ "$(git -C "$BR" ls-tree -r --name-only "$tip2" | wc -l)" = 4 ] && git -C "$BR" cat-file -e "$tip2:$rel/$PA/0001.pass.json"; } \
  && ok "the union keeps the first ledger's records beside the second's" || no "the mirror after the second push: $(git -C "$BR" ls-tree -r --name-only "$tip2" | tr '\n' ' ')"
{ [ "$(g for-each-ref --format='%(refname)' refs/remotes/ | wc -l)" = 0 ] && [ "$(tool_refs fetch/)" = 0 ]; } \
  && ok "the fetch of a named remote writes no remote-tracking ref" || no "refs after a named remote: $(g for-each-ref --format='%(refname)' | tr '\n' ' ')"
g remote remove records

run rgate "$T/LR3" --checks "$T/pass" --remote "$T/nowhere.git"
{ [ "$RC" = 1 ] && word error && grep -q 'cannot fetch' "$T/e" && [ -z "$(recs_of "$T/LR3")" ] && [ "$(subjects)" = 0 ] && [ "$(tool_refs fetch/)" = 0 ]; } \
  && ok "a failed fetch is error, exit 1, and writes no record" || { no "failed fetch (rc=$RC) [$(recs_of "$T/LR3" | tr '\n' ' ')]"; shown; }

BR2=$T/rem2.git; mkbare "$BR2" || no "cannot make $BR2"
printf '#!/bin/sh\necho "this remote takes no push" >&2\nexit 1\n' > "$BR2/hooks/pre-receive"; chmod 755 "$BR2/hooks/pre-receive"
run rgate "$T/LR4" --checks "$T/pass" --remote "$BR2"
{ [ "$RC" = 0 ] && word pass && grep -q 'not pushed' "$T/e" && [ -z "$(rtip "$BR2")" ] && [ "$(recs_of "$T/LR4" | wc -l)" = 2 ]; } \
  && ok "a rejected push is reported on stderr; the run still passes, exit 0, and its records stand" || { no "rejected push (rc=$RC)"; shown; }
run rgate "$T/LR4" --checks "$T/fail" --remote "$BR2"
{ [ "$RC" = 1 ] && word fail && grep -q 'not pushed' "$T/e"; } && ok "a rejected push leaves a fail a fail, exit 1" || { no "rejected push of a fail (rc=$RC)"; shown; }

BR3=$T/rem3.git; mkbare "$BR3" || no "cannot make $BR3"
blob=$(printf 'planted\n' | git -C "$BR3" hash-object -w --stdin)
idx=$T/plant.idx; rm -f "$idx"
GIT_INDEX_FILE=$idx git -C "$BR3" update-index --add --cacheinfo "100644,$blob,$rel/$PA/0001.pass.json"
planted=$(env GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.invalid \
  git -C "$BR3" commit-tree "$(GIT_INDEX_FILE=$idx git -C "$BR3" write-tree)" -m "check-record/2 $TREE_S1")
git -C "$BR3" update-ref "refs/check-record/2/$TREE_S1" "$planted"
run rgate "$T/LR5" --checks "$T/pass" --remote "$BR3"
{ [ "$RC" = 0 ] && word pass && grep -q 'other bytes' "$T/e" && [ "$(rtip "$BR3")" = "$planted" ] \
  && [ "$(git -C "$BR3" cat-file blob "$planted:$rel/$PA/0001.pass.json")" = planted ]; } \
  && ok "a conflict with the remote's mirror is reported, nothing is pushed over it, the run still passes" || { no "conflict (rc=$RC) tip=$(rtip "$BR3")"; shown; }
# a shallow clone does not have the base, which holds the trust set
git clone -q --depth 1 -b "$(g for-each-ref --points-at "$S1" --count=1 --format='%(refname:short)' refs/heads)" "file://$R" "$T/shallow" 2>/dev/null
for a in "" "--remote $BR"; do
  # shellcheck disable=SC2086
  run gate run --repo "$T/shallow" --ledger "$T/LR7" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --commit "$S1" $a
  { [ "$RC" = 2 ] && [ ! -e "$T/LR7" ] && grep -q 'is not in the repository: fetch the base (git fetch --unshallow' "$T/e"; } && ok "a shallow clone${a:+, --remote}: exit 2, and the message says to fetch the base" || { no "a shallow clone $a (rc=$RC)"; shown; }
done

run rgate "$T/LR6" --checks "$T/pass" --remote -x
{ [ "$RC" = 2 ] && [ ! -e "$T/LR6" ] && ! grep -q '^check-record/2' "$T/o"; } && ok "--remote -x is a usage error, exit 2, nothing written" || { no "--remote -x (rc=$RC)"; shown; }
[ "$(own_refs)" = "$own_before" ] && ok "no --remote case changed a branch or tag of the real repository" || no "the real repository's refs changed: $(own_refs | tr '\n' ' ')"

mi=$T/merge.idx; rm -f "$mi"
GIT_INDEX_FILE=$mi g read-tree "$S1"
GIT_INDEX_FILE=$mi g update-index --add --cacheinfo "100644,$(printf 'side\n' | g hash-object -w --stdin),side.txt"
SRC=$(g commit-tree "$(GIT_INDEX_FILE=$mi g write-tree)" -p "$S1" -m side)
g update-ref refs/heads/tgt "$S1" && g update-ref refs/heads/src "$SRC"
MT=$(g merge-tree --write-tree "$S1" "$SRC")
printf '%s\n' '#!/bin/sh' '# REPO INTO COMMIT BASE' 'exec git -C "$1" update-ref "refs/heads/$2" "$3" "$4"' > "$T/merger"; chmod 755 "$T/merger"
merge() { gate merge --repo "$R" --ledger "$T/LM" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none \
  --into tgt --from src -- "$T/merger" "$R" tgt '{expect-commit}' '{expect-base}'; }
run merge
{ [ "$RC" = 0 ] && word merged && [[ $LAST == *" tree=$MT base=$S1 "* ]]; } && ok "gate merge gates the merge and lands it: merged, exit 0" || { no "merge (rc=$RC)"; shown; }
{ [ "$(g rev-parse 'tgt^{tree}')" = "$MT" ] && [ "$(g rev-list --parents -n 1 tgt)" = "$(g rev-parse tgt) $S1 $SRC" ] && grep -qF "merge commit $(g rev-parse tgt) (parents $S1, $SRC)" "$T/e"; } \
  && ok "the target is the commit that the gate named, with the parents (target, source)" || no "tgt is $(g rev-list --parents -n 1 tgt) with the tree $(g rev-parse 'tgt^{tree}')"
[ "$(find "$T/LM/check-record-2/$MT/$S1" -name '[0-9][0-9][0-9][0-9].*.json' | sort | while read -r f; do rj .result "$f"; done | paste -sd' ' -)" = "pending pass" ] \
  && ok "the ledger holds the pending and the pass record of the merge tree on the target" || no "merge records: $(recs_of "$T/LM" | tr '\n' ' ')"
{ [ "$(tool_refs preview/)" = 0 ] && [ "$(subjects)" = 0 ] && [ -z "$(ls -A "$PR")" ]; } \
  && ok "merge leaves no preview ref, no subject ref and no private directory" || no "left: $(g for-each-ref --format='%(refname)' refs/check-record/ | tr '\n' ' ') $(ls -A "$PR")"
tgt=$(g rev-parse tgt)
run merge
{ [ "$RC" = 1 ] && word refused && grep -q 'already merged' "$T/e" && [ "$(g rev-parse tgt)" = "$tgt" ]; } \
  && ok "the same merge again is refused, exit 1, and the target stays" || { no "second merge (rc=$RC)"; shown; }

lands() {  # WHAT-IT-LANDS SCRIPT; $C is the commit
  C=$1; g update-ref refs/heads/tgtm "$S1"
  run gate merge --repo "$R" --ledger "$T/LMM" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --into tgtm --from src \
    -- sh -c "$2" sh "$R" "$C" '{expect-base}' '{expect-commit}' "$T/left"
}
# what a merger of that kind started outlives the gate: it is ended here
hang='sleep 20 & echo $! > "$5"; kill -TERM $PPID; wait'
end_left() {
  local p; p=$(cat "$T/left" 2>/dev/null); rm -f "$T/left"
  [ -n "$p" ] || { no "the merger left no process id"; return; }
  kill "$p" 2>/dev/null
  wait_until "! kill -0 $p 2>/dev/null" 5 || no "the merger's sleep ($p) is still there"
}
mv='git -C "$1" update-ref refs/heads/tgtm "$2" "$3"'
while IFS='|' read -r c want; do
  lands "$c" "$mv"
  { [ "$RC" = 1 ] && word mismatch && grep -qF "refs/heads/tgtm is now $c, " "$T/e" && grep -qF ": $want (the merger exited 0)" "$T/e" && [ "$(g rev-parse tgtm)" = "$c" ]; } \
    && ok "mismatch, and the message says: $want" || { no "mismatch: $want (rc=$RC)"; shown; }
done <<EOF
$(g commit-tree "$S1^{tree}" -p "$S1" -p "$SRC" -m other)|this tree was not gated here
$(g commit-tree "$MT" -p "$S1" -m squash)|the tree is the tested one, but the parents are not ($S1, $SRC)
$(g commit-tree "$MT" -p "$S1" -p "$SRC" -m own)|it has the tree and the parents of the tested commit, but no record of this ledger names it, and CI accepts only a commit that the records name
EOF
lands "$(g commit-tree "$MT" -p "$S1" -p "$SRC" -m cut)" "$mv; $hang"; end_left
{ [ "$RC" = 143 ] && [ -z "$LAST" ] && grep -qF "refs/heads/tgtm moved from $S1 to $C. Look at it" "$T/e" && ! grep -q 'nothing is merged' "$T/e"; } \
  && ok "a signal after the merger moved the target: the message says where it is, and not that nothing is merged" || { no "signal after the move (rc=$RC)"; shown; }
grep -qF "(the tested commit is $(sed -n 's/^.*merge commit \([0-9a-f]*\) (parents.*/\1/p' "$T/e"));" "$T/e" && ok "and names the tested commit" || { no "the tested commit in the message"; shown; }
lands "$C" "$hang"; end_left
[ "$(tool_refs preview/)" = 0 ] || no "a stopped merge left a preview ref"
{ [ "$RC" = 143 ] && grep -qF "refs/heads/tgtm is still $S1. Look at it" "$T/e" && grep -q 'may still move it' "$T/e" && [ "$(tool_refs preview/)" = 0 ]; } \
  && ok "a signal before the merger moved it: the target is where it was, and may still move" || { no "signal before the move (rc=$RC)"; shown; }
lands "$C" 'git -C "$1" update-ref refs/heads/tgtm "$4" "$3"; exit 7'
{ [ "$RC" = 0 ] && word merged && grep -q 'the merger exited 7, but refs/heads/tgtm is the tested commit' "$T/e"; } && ok "a merger that lands the tested commit and then fails: merged, and its exit status is said" || { no "merged after exit 7 (rc=$RC)"; shown; }

again() {  # MERGER ENV...
  local m=$1; shift; g update-ref refs/heads/tgta "$S1"
  run env "$@" "$Q" gate merge --repo "$R" --ledger "$T/LA" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --into tgta --from src "${MSG[@]}" \
    -- "$m" "$R" tgta '{expect-commit}' '{expect-base}'
  M=$(sed -n 's/^.*merge commit \([0-9a-f]*\) (parents.*/\1/p' "$T/e")
}
MSG=(); again false; first=$M; before=$(recs_of "$T/LA")
{ [ "$RC" = 1 ] && word refused && [ -n "$first" ]; } && ok "(setup) a merge that its merger refuses" || { no "refusing merger (rc=$RC)"; shown; }
again "$T/merger" GIT_AUTHOR_NAME=X GIT_COMMITTER_NAME=X GIT_COMMITTER_EMAIL=x@example.invalid
{ [ "$RC" = 0 ] && [ "$M" = "$first" ]; } && ok "a GIT_* identity in the environment does not count" || { no "GIT_* identity (rc=$RC, $M, first $first)"; shown; }
s=$(date +%s); until [ "$(date +%s)" -gt "$s" ]; do sleep 0.1; done
printf '#!/bin/sh\nexit 1\n' | tee "$R/.git/hooks/commit-msg" "$R/.git/hooks/pre-merge-commit" "$R/.git/hooks/prepare-commit-msg" > "$R/.git/hooks/pre-commit"; chmod 755 "$R"/.git/hooks/{commit-msg,pre-merge-commit,prepare-commit-msg,pre-commit}
echo 'from the template' > "$T/template"
cfg=(commit.gpgsign=true i18n.commitEncoding=ISO-8859-1 "commit.template=$T/template" merge.log=5 merge.verifySignatures=true format.signOff=true)
for k in "${cfg[@]}"; do g config "${k%%=*}" "${k#*=}"; done
again "$T/merger" GIT_AUTHOR_DATE='2001-01-01T00:00:00Z' GIT_COMMITTER_DATE='2001-01-01T00:00:00Z' TZ=Asia/Tokyo LC_ALL=de_DE.ISO-8859-1 EMAIL=other@example.invalid
{ [ "$RC" = 0 ] && word merged && [ "$M" = "$first" ] && [ "$(g rev-parse tgta)" = "$first" ] && [ "$(recs_of "$T/LA")" = "$before" ]; } \
  && ok "the same call later, in another environment and with hooks, signing, an encoding, a template and merge.log: the same commit lands on the pass that is there" || { no "same call twice (rc=$RC, $M, first $first)"; shown; }
grep -q 'commit.gpgsign is set, but the merge commit of this verb is not signed' "$T/e" && ok "with commit.gpgsign the verb says that the commit is not signed" || { no "the line for commit.gpgsign"; shown; }
for k in "${cfg[@]}"; do g config --unset "${k%%=*}"; done; rm -f "$R"/.git/hooks/{commit-msg,pre-merge-commit,prepare-commit-msg,pre-commit}

g config committer.name Other; again "$T/merger"; g config --unset committer.name
{ [ "$RC" = 1 ] && word refused && [ "$M" != "$first" ] && grep -qF "has a record of the commit $first, not of the merge commit $M" "$T/e" && ! grep -q 'update-ref\|gate check' "$T/e" && grep -q 'docs/flow/gate.md' "$T/e" \
    && [ "$(g rev-parse tgta)" = "$S1" ] && [ "$(recs_of "$T/LA")" = "$before" ]; } && ok "the same call with another identity is refused: the message names the tested commit and the guide, and no command" || { no "another identity (rc=$RC)"; shown; }
printf 'another message\n' > "$T/msg"; MSG=(--message-file "$T/msg"); again "$T/merger"
{ [ "$RC" = 1 ] && word refused && [ "$M" != "$first" ] && [ "$(g rev-parse tgta)" = "$S1" ]; } && ok "and so it is with another message" || { no "another message (rc=$RC)"; shown; }

gate run --repo "$R" --ledger "$T/LA" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/other" --sandbox none --commit "$M" > /dev/null 2>&1; MSG=(); again "$T/merger"
{ [ "$RC" = 1 ] && word refused && ! grep -q 'git update-ref' "$T/e" && grep -q 'any commit on the target' "$T/e"; } && ok "when the records name two commits it is refused, and the message has no command" || { no "two commits (rc=$RC)"; shown; }

# a fail of other checks that cannot be looked at: the merge does not go on as if there were none
hidden() {  # CHECKS [SCRIPT]: a merge beside the fail; SCRIPT runs when the gate has its pass, before the landing
  g update-ref refs/heads/tgth "$S1"
  run python3 -I -c 'import subprocess, sys
sys.path.insert(0, sys.argv[1])
import gate as G
execute, script = G.Gate.execute, sys.argv[2]
def then(self):
    word = execute(self)
    subprocess.run(["sh", "-c", script], check=True)
    return word
G.Gate.execute = then
sys.exit(G.main(sys.argv[3:]))' "$ROOT/lib" "${2:-:}" merge --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$1" --sandbox none \
    --into tgth --from src -- "$T/merger" "$R" tgth '{expect-commit}' '{expect-base}'
}
printf 'a false\n' > "$T/hidden"; hidden "$T/hidden"; M=$(sed -n 's/^.*merge commit \([0-9a-f]*\) (parents.*/\1/p' "$T/e")
F=$(find "$T/LH" -name '*.fail.json'); F=${F%/*/*}
gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --commit "$M" > /dev/null 2>&1 || no "(setup) a pass of the merge commit"
hidden "$T/pass"; { [ "$RC" = 1 ] && word fail; } && ok "(setup) a merge beside a fail of other checks: fail" || { no "merge beside a fail of other checks (rc=$RC)"; shown; }
mv "$F" "$T/hidden.d"
hb=$T/hidden.git; mkbare "$hb" || no "cannot make $hb"; printf 'a true\n# remote\n' > "$T/hidden.c"
for how in 'mkdir -m 000' 'ln -s nowhere'; do
  [ "$how $(id -u)" != 'mkdir -m 000 0' ] || { echo "skip a directory that cannot be entered: root enters it"; continue; }
  $how "$F"; hidden "$T/pass"; rm -rf "$F"
  { [ "$RC" = 1 ] && word error && grep -qF "$F" "$T/e" && [ "$(g rev-parse tgth)" = "$S1" ]; } && ok "merge beside other checks that cannot be looked at ($how): error, and the target stays" || { no "merge beside hidden checks, $how (rc=$RC)"; shown; }
  have=$(recs_of "$T/LH"); $how "$F"; run gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/hidden.c" --sandbox none --commit "$M" --remote "$hb"; rm -rf "$F"
  { [ "$RC" = 1 ] && word error && grep -qF 'the records of the ledger cannot be looked at: ' "$T/e" && grep -qF "$F" "$T/e" && ! grep -q 'internal error' "$T/e" && [ "$(recs_of "$T/LH")" = "$have" ] && ! rrefs "$hb" | grep -q refs/check-record/ && [ "$(subjects)" = 0 ]; } \
    && ok "run --remote beside them ($how): error, and the place; nothing recorded or pushed" || { no "run --remote beside hidden checks, $how (rc=$RC)"; shown; }
  hidden "$T/pass" "$how '$F'"; rm -rf "$F"
  { [ "$RC" = 1 ] && word refused && grep -qF "$F" "$T/e" && [ "$(g rev-parse tgth)" = "$S1" ]; } && ok "the same before the landing ($how): refused, and the target stays" || { no "hidden checks before the landing, $how (rc=$RC)"; shown; }
done
# a push would leave the records behind a link out, and show a pass where there is a fail
run_h() { run gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$1" --sandbox none --commit "$M" --remote "$hb"; }
# shellcheck disable=SC2016  # the step's shell expands it: the gate that runs the step
printf 'a kill -KILL $PPID\n' > "$T/hidden.k"; mkdir -m 700 "$T/killed.p"; PR=$T/killed.p run_h "$T/hidden.k"; KILLED=$(recs_of "$T/LH")
case $KILLED in *pending*) ;; *) no "(setup) a killed run leaves its pending record (rc=$RC)"; shown;; esac
git -C "$hb" for-each-ref --format='%(refname)' refs/check-record | while read -r ref; do git -C "$hb" update-ref -d "$ref"; done
for d in "$F" "${F%/*}"; do
  if [ "$d" = "$F" ]; then ln -s "$T/hidden.d" "$d"; else rm "$F"; mv "$T/hidden.d" "$F"; mv "$d" "$T/hidden.base"; ln -s "$T/hidden.base" "$d"; fi
  have=$(recs_of "$T/LH")
  run gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/hidden.c" --sandbox none --commit "$M"
  { [ "$RC" = 1 ] && word error && grep -qF "a link in the place of a directory of records: '$d'" "$T/e" && grep -q 'put the directory itself in the place of the link' "$T/e" && [ "$(recs_of "$T/LH")" = "$have" ]; } \
    && ok "run without --remote beside it (${d##*/}): error, and the place; nothing recorded" || { no "a local run beside a linked fail, ${d##*/} (rc=$RC)"; shown; }
  run gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --commit "$M"
  { [ "$RC" = 0 ] && word pass; } && ok "and a key that has its pass keeps its word" || { no "a pass beside a linked fail (rc=$RC)"; shown; }
  run_h "$T/hidden.c"
  { [ "$RC" = 1 ] && word error && grep -qF "a link in the place of a directory of records: '$d'" "$T/e" && ! grep -q 'internal error' "$T/e" && [ "$(recs_of "$T/LH")" = "$have" ] && ! rrefs "$hb" | grep -q refs/check-record/; } \
    && ok "run --remote beside a fail behind a link (${d##*/}): error, and the place; nothing recorded or pushed" || { no "run --remote beside a linked fail, ${d##*/} (rc=$RC)"; shown; }
  run_h "$T/hidden.k"
  { [ "$RC" = 1 ] && word error && grep -qF "'$d'" "$T/e" && [ "$(recs_of "$T/LH")" = "$have" ] && ! rrefs "$hb" | grep -q refs/check-record/; } \
    && ok "the same for a killed run (${d##*/}): its fail is not written before it can be pushed" || { no "a killed run beside a linked fail, ${d##*/} (rc=$RC)"; shown; }
done
rm "$d"; mv "$T/hidden.base" "$d"; run_h "$T/hidden.c"
{ [ "$RC" = 0 ] && [ "$(git -C "$hb" ls-tree -r --name-only "refs/check-record/2/$(g rev-parse "$M^{tree}")" | grep -c '[.]\(fail\|pass\)[.]json$')" = 3 ]; } && ok "with the directories in their places the fail is pushed with the passes" || { no "the push with the directories in their places (rc=$RC)"; shown; }
run_h "$T/hidden.k"
{ [ "$RC" = 1 ] && word fail && [ "$(git -C "$hb" ls-tree -r --name-only "refs/check-record/2/$(g rev-parse "$M^{tree}")" | grep -c '[.]fail[.]json$')" = 2 ]; } && ok "and so is the fail of the killed run" || { no "the fail of the killed run with the directories in their places (rc=$RC)"; shown; }
run gate gc-subjects --repo "$R" --ledger "$T/LH"

# the directory of the tree, and then the whole ledger, as a link
printf 'a true\n# a linked tree\n' > "$T/hidden.t"; d=$T/LH/check-record-2/$(g rev-parse "$M^{tree}"); before=$(rrefs "$hb")
have=$(recs_of "$T/LH"); mv "$d" "$T/LH.tree"; ln -s "$T/LH.tree" "$d"
for rem in "$hb" ''; do
  run gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/hidden.t" --sandbox none --commit "$M" ${rem:+--remote "$rem"}
  { [ "$RC" = 1 ] && word error && grep -qF "a link in the place of a directory of records: '$d'" "$T/e" && [ "$(rrefs "$hb")" = "$before" ]; } \
    && ok "run ${rem:+--remote }with a link in the place of the tree's directory: error, and the place" || { no "a linked tree directory (rc=$RC)"; shown; }
done
unlink "$d"; mv "$T/LH.tree" "$d"; [ "$(recs_of "$T/LH")" = "$have" ] || no "a run beside a linked tree directory wrote a record"
d=$T/LH/check-record-2; mv "$d" "$T/LH.two"; ln -s "$T/LH.two" "$d"; run_h "$T/hidden.t"
{ [ "$RC" = 0 ] && word pass && [ "$(rrefs "$hb")" != "$before" ]; } && ok "a link in the place of the whole ledger is followed: pass, and the records are pushed" || { no "a linked ledger (rc=$RC)"; shown; }
unlink "$d"; mv "$T/LH.two" "$d"

# a link to nothing on the way to the key directory itself: only directories below $T/LH are moved, and each goes back
run_h "$T/hidden.c"; keyd=$(sed -n 's,^check-record/2 pass tree=\([0-9a-f]*\) base=\([0-9a-f]*\) digest=\([0-9a-f]*\) env=none$,\1/\2/\3/none,p' <<<"$LAST")
if [ -n "$keyd" ] && [ -d "$T/LH/check-record-2/$keyd" ]; then
  before=$(rrefs "$hb")
  for at in "" "${keyd%/*/*/*}" "${keyd%/*/*}" "${keyd%/*}" "$keyd"; do
    d=$T/LH/check-record-2${at:+/$at}; mv "$d" "$T/LH.away"; ln -s nowhere "$d"
    for rem in "$hb" ''; do
      run gate run --repo "$R" --ledger "$T/LH" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/hidden.c" --sandbox none --commit "$M" ${rem:+--remote "$rem"}
      { [ "$RC" = 1 ] && word error && grep -qF "the ledger cannot be used: $d is a link to nothing. " "$T/e" && ! grep -q 'internal error' "$T/e" && [ "$(rrefs "$hb")" = "$before" ]; } \
        && ok "run ${rem:+--remote }with a link to nothing in the place of check-record-2${at:+/$at}: error, and the place" || { no "a dead link at check-record-2${at:+/$at} (rc=$RC)"; shown; }
    done
    unlink "$d"; mv "$T/LH.away" "$d"
  done
else
  no "the key directory of a pass (rc=$RC)"; shown
fi

# a commit whose message was changed after its gate has the pass of the old one, but CI looks for its own
reworded=$(g commit-tree "$TREE_S1" -p "$B0" -m reworded)
gate run --repo "$R" --ledger "$T/LW9" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --commit "$S1" > "$T/o" 2> "$T/e"
! grep -q 'names the commit' "$T/e" && ok "(setup) a pass that names the commit asked about says nothing more" || { no "a line about another commit"; shown; }
for v in "run --key $KEY --profiles $P --sandbox none" check; do
  # shellcheck disable=SC2086
  run gate $v --repo "$R" --ledger "$T/LW9" --private-root "$PR" --checks "$T/pass" --commit "$reworded"
  { [ "$RC" = 0 ] && word pass && grep -qF "names the commit $S1, not $reworded: CI accepts neither of them unless it finds $S1" "$T/e"; } \
    && ok "gate ${v%% *} on a reworded commit: pass, and a line names the commit that was tested" || { no "gate ${v%% *} on a reworded commit (rc=$RC)"; shown; }
done

gm=$(g commit-tree "$TREE_S1" -p "$B0" -p "$S1" -m 'a merge commit')
run gate check --repo "$R" --ledger "$T/LW9" --private-root "$PR" --checks "$T/pass" --commit "$gm"
{ [ "$RC" = 0 ] && word pass && grep -qF "names the commit $S1, which is part of $gm: CI has to have both" "$T/e"; } && ok "gate check on the merge commit of a tested commit: pass, and a line says that CI has to have both" || { no "gate check on a merge commit (rc=$RC)"; shown; }

# the word stays the one of the key, and the text of the unreadable record is not printed raw
bad=$(dirname "$(dirname "$(dirname "$(recs_of "$T/LW9" | head -n 1)")")")/$(printf 'a%.0s' {1..64})/none; mkdir -p "$bad"
for v in '{"subject":{"commit":["x"]}}' '{"subject":{"commit":"\u001b[31m\nx"}}' '{"a\u001b[31m\nb":1,"a\u001b[31m\nb":2}' deep; do
  if [ "$v" = deep ]; then head -c 200000 /dev/zero | tr '\0' '['; else printf '%s' "$v"; fi > "$bad/0000.pending.json"
  for w in "run --key $KEY --profiles $P --sandbox none" check; do
    # shellcheck disable=SC2086
    run gate $w --repo "$R" --ledger "$T/LW9" --private-root "$PR" --checks "$T/pass" --commit "$S1"
    { [ "$RC" = 0 ] && word pass && [ "$(grep -c 'record of this tree\|records of this tree' "$T/e")" = 1 ] && [ "$(wc -l < "$T/e")" = 1 ] && grep -qF "$bad/0000.pending.json of the ledger" "$T/e" && ! grep -q "$(printf '\033')\|Traceback" "$T/e"; } \
      && ok "gate ${w%% *} beside a record that cannot be read (${v:0:26}): pass, and one plain line" || { no "gate ${w%% *} beside ${v:0:26} (rc=$RC)"; shown; }
  done
done

usage2() {  # WHAT WORDS-OF-THE-MESSAGE
  { [ "$RC" = 2 ] && grep -qF -- "$2" "$T/e" && [ -z "$LAST" ] && [ ! -e "$T/LU" ] && [ "$(tool_refs preview/)" = 0 ] && [ -z "$(ls -A "$PR")" ]; } && ok "$1: exit 2, nothing written" || { no "$1 (rc=$RC)"; shown; }
}
mu() { gate merge --repo "$R" --ledger "$T/LU" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --into tgta --from src "$@"; }
run mu -- "$T/merger" "$R" tgta '{expect-commit}' '{expect-base}' '{expect-tree}'; usage2 "a merger with {expect-tree}" 'moves the target from {expect-base} to {expect-commit}'
run mu -- "$T/merger" '{expect-commit}'; usage2 "a merger without {expect-base}" 'must hold the argument {expect-base}'
: > "$T/m.empty"; printf 'a\0b\n' > "$T/m.nul"; printf 'no newline' > "$T/m.nonl"; { head -c 1048576 /dev/zero | tr '\0' a; echo; } > "$T/m.big"; mkfifo "$T/m.fifo"
while IFS='|' read -r f want; do
  run mu --message-file "$T/$f" -- "$T/merger" '{expect-commit}' '{expect-base}'; usage2 "the message file $f" "$want"
done <<EOF
m.empty|is empty
m.nul|holds a NUL byte
m.nonl|does not end with a newline
m.big|is larger than 1 MiB
m.fifo|is not a regular file
m.none|does not exist
EOF
run mu --message-file "$T/msg" --message-file "$T/msg" -- "$T/merger" '{expect-commit}' '{expect-base}'; usage2 "--message-file given twice" 'is given twice'
g config --unset user.email
run env EMAIL=guess@example.invalid GIT_COMMITTER_NAME=X GIT_COMMITTER_EMAIL=x@example.invalid "$Q" gate merge --repo "$R" --ledger "$T/LU" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none \
  --into tgta --from src -- "$T/merger" '{expect-commit}' '{expect-base}'; usage2 "a caller with no user.email in the git configuration" 'set user.name and user.email'
g config user.email caller@example.invalid

mkbare "$T/remn.git" || no "cannot make the bare remote"
run mu --remote "$T/remn.git" -- "$T/merger" "$R" tgta '{expect-commit}' '{expect-base}'
{ [ "$RC" = 1 ] && word refused && grep -q 'merge without --remote, or with a sandboxed profile .*a commit that changes the content, or any commit on the target' "$T/e" && [ -z "$(recs_of "$T/LU")" ] && [ "$(g rev-parse tgta)" = "$S1" ]; } \
  && ok "merge --remote under the profile none: refused, with no record" || { no "merge --remote --sandbox none (rc=$RC)"; shown; }
rm -rf "$T/LU"

# a signal in the moment of the status line waits for its end
out=$(python3 -I - "$ROOT/lib" 2>&1 <<'EOF'
import os, signal, sys
sys.path.insert(0, sys.argv[1])
import gate as G, gate_merge
G.SIGNALS.install()
def status(word, key):
    os.kill(os.getpid(), signal.SIGTERM)
    print(word)
G.status = status
m = gate_merge.Merge(G, None, None, 'refs/heads/a', 'refs/heads/b', 'O', 'F', None, [], b'', b'')
m.landing = 'T'
try:
    m.end('merged')
except G.Terminated:
    print(m.stopped())
EOF
)
[ "$out" = $'merged\nthe status line was printed before, and it holds' ] && ok "a signal while the status line is printed: the line stands, and the message says that it holds" || no "signal at the status line: $out"
# a fail or an unfinished run is pushed whatever else goes wrong: it is decided before the record ref is read, which has no repository here
out=$(python3 -I - "$ROOT/lib" 2>&1 <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import gate as G
g = G.Gate({})
pend, last, fail = 'b/d/e/p/0000.pending.json', 'b/d/e/p/0001.aborted.json', 'b/d/f/p/0001.fail.json'
print(g._judge('tip', 'old', 'joined', {pend: b''}), g._judge('tip', 'old', 'joined', {fail: b''}), G.shows_fail({pend: b'', last: b''}), G.shows_fail({pend: b'', last.replace('/e/', '/f/'): b''}))
EOF
)
[ "$out" = 'None None False True' ] && ok "a fail or an unfinished run is pushed before anything else is asked" || no "the judge of a push: $out"

out=$(python3 -I - "$ROOT/lib" 2>&1 <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import gate as G
b, d, p = 'b' * 40, 'd' * 64, 'qargi-00000000000000a1'
def ends(there, new, base=b, env='e', by=p):
    at = '%s/%s/e/%s/' % (b, d, p)
    return G.ends_run({'%s/%s/e/%s/%s.json' % (b, d, by, new): b''}, G.CR.Mirror({at + n + '.json': b'{}' for n in there}), base, env)
open_ = ['0000.pending']
print(ends(open_, '0001.pass'), ends(open_ + ['0001.aborted', '0002.pending'], '0003.pass'), ends(open_ + ['0001.aborted'], '0001.pass'), ends([], '0001.pass'),
      ends(open_, '0001.pass', base='c' * 40), ends(open_, '0001.pass', base=None), ends(open_, '0001.pass', env='f'), ends(open_, '0001.pass', by=p[:-1] + '2'))
EOF
)
[ "$out" = 'True True False False False False False False' ] && ok "the end of a run that is open on the record ref is recognised" || no "the end of an open run: $out"
# sig.py LIB MOMENTS ARGS...: TERM at each moment named; `again` is a HUP while the first is handled
cat > "$T/sig.py" <<'EOF'
import os, signal, sys
sys.path.insert(0, sys.argv[1])
import gate as G
when = sys.argv[2].split(',')
status, say, append, kill, push = G.status, G.say, G.CR.Ledger.append, G.kill_children, G.remote_push
def at(moment, sig=signal.SIGTERM):
    if moment in when:
        os.kill(os.getpid(), sig)
def my_status(*a):
    at('status')
    status(*a)
def my_say(msg):
    if 'stopped by' in msg:
        at('again', signal.SIGHUP)
    say(msg)
    if 'exited 127' in msg:
        at('unstarted')
def my_push(*a, **k):
    at('push')
    return push(*a, **k)
def my_append(self, key, obj, *a, **k):
    got = append(self, key, obj, *a, **k)
    at('pending' if obj['result'] == 'pending' else 'final')
    return got
def my_kill():
    at('again', signal.SIGHUP)
    kill()
def no_clone(self):
    raise OSError('no clone')
G.status, G.say, G.CR.Ledger.append, G.kill_children, G.remote_push = my_status, my_say, my_append, my_kill, my_push
if 'abort' in when:
    G.Gate._make_clone = no_clone
sys.exit(G.main(sys.argv[3:]))
EOF
sig() {  # LEDGER MOMENTS VERB ARGS...
  local l=$1 when=$2 v=$3; shift 3
  run python3 -I "$T/sig.py" "$ROOT/lib" "$when" "$v" --repo "$R" --ledger "$l" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox "${SB:-none}" "$@"
}
stopped() {  # LEDGER RESULTS MESSAGE WHAT
  { [ "$RC" = 143 ] && grep -qF "stopped by signal 15: $3" "$T/e" && ! grep -q Traceback "$T/e" && [ -z "$(ls -A "$PR")" ] \
    && [ "$(for f in $(recs_of "$1"); do rj .result "$f"; done | paste -sd' ' -)" = "$2" ]; } && ok "$4" || { no "$4 (rc=$RC)"; shown; }
}
holds='the status line was printed before, and it holds'; stays='the pending record stays'; subj=$(tool_refs subject/)
sig "$T/LS1" status run --commit "$S1"; stopped "$T/LS1" 'pending pass' "$holds" "run, a signal while the status line is printed: the line stands"
word pass || { no "the status line of the stopped run"; shown; }
sig "$T/LS2" final run --commit "$S1"; stopped "$T/LS2" 'pending pass' 'the pass record is written' "run, a signal while the final record is written: the message says that it is"
sig "$T/LS3" abort,final run --commit "$S1"; stopped "$T/LS3" 'pending aborted' 'the aborted record is written' "run, a signal while the aborted record is written: the message says that it is"
[ "$(tool_refs subject/)" = "$subj" ] && ok "a run stopped after its last record leaves no subject ref" || no "a subject ref is left: $(tool_refs subject/), before $subj"
sig "$T/LS4" pending,again run --commit "$S1"; stopped "$T/LS4" pending "$stays" "run, a second signal while the first is handled: 128 plus the first"
sig "$T/LS4" final run --commit "$S1"; stopped "$T/LS4" 'pending fail' 'the fail record is written' "run, a signal while the interrupted fail is written: the message says that it is"

SR=$T/rems.git; mkbare "$SR" || no "cannot make the bare remote"
sig "$T/LS7" final run --commit "$S1" --remote "$SR"
stopped "$T/LS7" 'pending pass' "the pass record is written, and a later run of the key goes by it. The records of this tree were not pushed to $SR" "run --remote, a signal before the push: the message says that nothing was pushed"
{ grep -q 'the next run --remote that writes a record of this tree pushes them' "$T/e" && [ -z "$(rtip "$SR")" ]; } || { no "the way to push them"; shown; }
run rgate "$T/LS7" --checks "$T/other" --remote "$SR"
{ [ "$RC" = 0 ] && [ "$(git -C "$SR" ls-tree -r --name-only "$(rtip "$SR")" | grep -c 'json$')" = 4 ]; } && ok "and that run pushes them" || { no "the records after the next run (rc=$RC)"; shown; }
sig "$T/LS8" push run --commit "$S1" --remote "$SR"
stopped "$T/LS8" 'pending pass' "the pass record is written, and a later run of the key goes by it. The records of this tree may not have been pushed to $SR" "run --remote, a signal during the push: the message leaves it open"
# a killed run beside a link: its fail is final, so it is not written before it can be pushed
DB=$T/dead.git; mkbare "$DB" || no "cannot make the bare remote"
onref() { git -C "$DB" ls-tree -r --name-only "refs/check-record/2/$TREE_S1" | grep -c "$1[.]json$"; }
run rgate "$T/LS14" --checks "$T/other" --remote "$DB"; { [ "$RC" = 0 ] && [ "$(onref pass)" = 1 ]; } || { no "(setup) a pass on the remote (rc=$RC)"; shown; }
sig "$T/LS14" pending run --commit "$S1" --remote "$DB"
lk=$(find "$T/LS14/check-record-2/$TREE_S1" -mindepth 1 -maxdepth 1 -type d | head -n 1)/$(printf 'f%.0s' {1..64}); mkdir "$T/LS14.d"
have=$(recs_of "$T/LS14"); ln -s "$T/LS14.d" "$lk"; run rgate "$T/LS14" --checks "$T/pass" --remote "$DB"; unlink "$lk"
{ [ "$RC" = 1 ] && word error && grep -qF "'$lk'" "$T/e" && [ "$(recs_of "$T/LS14")" = "$have" ] && [ "$(onref fail)" = 0 ]; } \
  && ok "run --remote on the key of a killed run, beside a link: error, and the interrupted fail is not written" || { no "a killed run beside a link (rc=$RC)"; shown; }
run rgate "$T/LS14" --checks "$T/pass" --remote "$DB"
{ [ "$RC" = 1 ] && word fail && [ "$(onref fail)" = 1 ]; } && ok "without the link the same call writes the fail and pushes it" || { no "the killed run without the link (rc=$RC)"; shown; }

printf 'a false\n# seen\n' > "$T/seen"; printf 'late ln -s "%s" "%s"; false\n' "$T/LS14.d" "$lk" > "$T/late.c"
run rgate "$T/LS14" --checks "$T/late.c" --remote "$DB"
{ [ "$RC" = 1 ] && word fail && grep -qF "'$lk'" "$T/e" && [ "$(onref fail)" = 1 ]; } && ok "a link that appears during the steps: the fail is written, and the message names the link that stops the push" || { no "a link during the steps (rc=$RC)"; shown; }
unlink "$lk"; have=$(recs_of "$T/LS14"); run rgate "$T/LS14" --checks "$T/late.c" --remote "$DB"
{ [ "$RC" = 1 ] && word fail && [ "$(recs_of "$T/LS14")" = "$have" ] && [ "$(onref fail)" = 2 ]; } && ok "without the link the same call pushes that fail and runs nothing" || { no "the push of an earlier fail (rc=$RC)"; shown; }
was=$(rtip "$DB"); run rgate "$T/LS14" --checks "$T/late.c" --remote "$DB"
{ [ "$RC" = 1 ] && word fail && [ "$(rtip "$DB")" = "$was" ] && ! grep -q 'pushed' "$T/e"; } && ok "and a further one pushes nothing" || { no "a fail that the remote has (rc=$RC)"; shown; }

nb=$(g commit-tree "$B0^{tree}" -p "$B0" -m 'another base'); nc=$(g commit-tree "$TREE_S1" -p "$nb" -m 'the same content on it')
run gate run --repo "$R" --ledger "$T/LS14" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$nc" --sandbox none --checks "$T/pass"; [ "$RC" = 0 ] || { no "(setup) a local pass on another base (rc=$RC)"; shown; }
run rgate "$T/LS14" --checks "$T/late.c" --remote "$DB"
{ [ "$RC" = 1 ] && word fail && [ "$(rtip "$DB")" = "$was" ]; } && ok "nor when the ledger has a new record of the same content on another base" || { no "a fail that the remote has took another base along (rc=$RC)"; shown; }

# the directory of the tree goes away between the last record and the push
run python3 -I -c 'import os, sys
sys.path.insert(0, sys.argv[1])
import gate as G
real, tree = G.remote_push, sys.argv[2]
def push(*a, **k):
    os.rename(tree, tree + "-away")
    try:
        return real(*a, **k)
    finally:
        os.rename(tree + "-away", tree)
G.remote_push = push
sys.exit(G.main(sys.argv[3:]))' "$ROOT/lib" "$T/LS14/check-record-2/$TREE_S1" run --repo "$R" --ledger "$T/LS14" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --sandbox none --checks "$T/seen" --remote "$DB"
{ [ "$RC" = 1 ] && word fail && grep -q 'is not in the ledger any more' "$T/e" && grep -q 'were not pushed to' "$T/e" && [ "$(rtip "$DB")" = "$was" ]; } && ok "records that are gone at the push: it says that nothing was pushed" || { no "the tree is gone at the push (rc=$RC)"; shown; }

EB=$T/early.git; mkbare "$EB" || no "cannot make the bare remote"; have=$(recs_of "$T/LS14")
sig "$T/LS14" push run --commit "$S1" --remote "$EB"
{ [ "$RC" = 143 ] && grep -qF "stopped by signal 15: nothing new was recorded, and the fail of this key stands. The records of this tree may not have been pushed to $EB: the same call again pushes them" "$T/e" && [ "$(recs_of "$T/LS14")" = "$have" ]; } \
  && ok "a signal during the push of an earlier fail: the message leaves it open" || { no "a signal during the push of an earlier fail (rc=$RC)"; shown; }

g update-ref refs/heads/tgts "$S1"
sig "$T/LS5" pending,again merge --into tgts --from src -- "$T/merger" "$R" tgts '{expect-commit}' '{expect-base}'
stopped "$T/LS5" pending 'nothing is merged' "merge, a second signal while the first is handled: 128 plus the first"
sig "$T/LS6" unstarted merge --into tgts --from src -- "$T/no-merger" '{expect-commit}' '{expect-base}'
stopped "$T/LS6" 'pending pass' 'nothing is merged' "merge, a signal after a merger that could not be started: nothing is merged"
{ [ "$(tool_refs preview/)" = 0 ] && [ "$(g rev-parse tgts)" = "$S1" ]; } || no "a stopped merge left a preview ref or moved the target"
# the two stopped after their pending record keep their subject refs, which the cases below do not expect
g for-each-ref --format='delete %(refname)' refs/check-record/subject/ | g update-ref --stdin

BRG=$T/remg.git; mkbare "$BRG" || no "cannot make the bare remote $BRG"
rungm() { gate run --repo "$R" --ledger "$T/LG" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --commit "$S1" --remote "$BRG"; }
run rungm; ref=refs/check-record/2/$TREE_S1; tip=$(git -C "$BRG" rev-parse "$ref")
{ [ "$RC" = 0 ] && ! grep -q 'more than one parent' "$T/e"; } && ok "(setup) a record ref with no merge gives no warning" || { no "run --remote (rc=$RC)"; shown; }
two=$(g commit-tree "$tip^{tree}" -m 'another root') && mc=$(g commit-tree "$tip^{tree}" -p "$tip" -p "$two" -m 'a merge') && g push -q "$BRG" "$mc:$ref"
run rungm
{ [ "$RC" = 0 ] && word pass && grep -q "more than one parent in its history ($mc)" "$T/e"; } && ok "a merge commit in the record ref is named on standard error" || { no "merge in the record ref (rc=$RC)"; shown; }
# an entry 100664, in an older commit of the ref
BRX=$T/remodd.git; mkbare "$BRX" || no "cannot make the bare remote $BRX"
oddt=$(python3 -I -c 'import subprocess, sys
repo, oid = sys.argv[1:]
body = b"100664 x\0" + bytes.fromhex(oid)
print(subprocess.run(["git", "-C", repo, "hash-object", "-t", "tree", "-w", "--literally", "--stdin"], input=body, stdout=subprocess.PIPE, check=True).stdout.decode().strip())' "$BRX" "$(printf 'x\n' | git -C "$BRX" hash-object -w --stdin)")
git -C "$BRX" fetch -q "$BRG" "$tip"; mkodd() { env GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.invalid git -C "$BRX" commit-tree "$@"; }
git -C "$BRX" update-ref "$ref" "$(mkodd "$tip^{tree}" -p "$(mkodd "$oddt" -m odd)" -m good)"
run gate run --repo "$R" --ledger "$T/LG" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none --commit "$S1" --remote "$BRX"
{ [ "$RC" = 0 ] && word pass && grep -qF "has an entry in its history that git does not write ('x' in the tree $oddt with the mode 100664): no pass of this tree is accepted by CI" "$T/e"; } \
  && ok "an unusual file mode in an older commit of the record ref is named on standard error" || { no "a mode in the record ref (rc=$RC)"; shown; }

GIT_INDEX_FILE=$mi g read-tree "$S1"
GIT_INDEX_FILE=$mi g update-index --add --cacheinfo "100644,$(printf 'side2\n' | g hash-object -w --stdin),side2.txt"
SRC2=$(g commit-tree "$(GIT_INDEX_FILE=$mi g write-tree)" -p "$S1" -m side2)
g update-ref refs/heads/tgt2 "$S1" && g update-ref refs/heads/src2 "$SRC2"
MT2=$(g merge-tree --write-tree "$S1" "$SRC2")
BRM=$T/remm.git; mkbare "$BRM" || no "cannot make the bare remote $BRM"
remm_before=$(rrefs "$BRM")
if command -v bwrap >/dev/null && bwrap --unshare-user --unshare-pid --dev-bind / / true 2>/dev/null; then
run gate merge --repo "$R" --ledger "$T/LM2" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox default --remote "$BRM" \
  --into tgt2 --from src2 -- "$T/merger" "$R" tgt2 '{expect-commit}' '{expect-base}'
{ [ "$RC" = 0 ] && word merged && [[ $LAST == *" tree=$MT2 base=$S1 "* ]] && [ "$(g rev-parse 'tgt2^{tree}')" = "$MT2" ]; } \
  && ok "gate merge --remote lands the merge: merged, exit 0, the target holds the gated tree" || { no "merge --remote (rc=$RC)"; shown; }
mtip=$(git -C "$BRM" rev-parse -q --verify "refs/check-record/2/$MT2^{commit}" 2>/dev/null)
{ [ -n "$mtip" ] && [ -z "$(git -C "$BRM" rev-list --parents -n 1 "$mtip" | cut -s -d' ' -f2)" ] \
    && [ "$(git -C "$BRM" log -1 --format=%s "$mtip")" = "check-record/2 $MT2" ]; } \
  && ok "the remote gets the record ref of the merge tree as one root commit, a fast-forward from nothing" || no "the merge's record commit: ${mtip:-none}"
[ "$(git -C "$BRM" ls-tree -r --name-only "$mtip" | grep -c '\.json$')" = 2 ] && [ "$(g rev-parse "refs/check-record/2/$MT2")" = "$mtip" ] \
  && ok "the mirror holds the pending and the pass record, and the repository keeps the same tip" || no "the mirror: $(git -C "$BRM" ls-tree -r --name-only "$mtip" 2>/dev/null | tr '\n' ' ')"
[ "$(rrefs "$BRM")" = "$(printf '%s\nrefs/check-record/2/%s %s' "$remm_before" "$MT2" "$mtip" | LC_ALL=C sort)" ] \
  && ok "the merge's push adds the record ref only: no branch or tag of the remote is changed, added or removed" || no "the remote's refs: $(rrefs "$BRM" | tr '\n' ' ')"

g update-ref refs/heads/tgts "$S1"
sigm() {  # LEDGER MOMENTS
  SRM=$1.git; [ -e "$SRM" ] || mkbare "$SRM" || no "cannot make the bare remote"
  SB=default sig "$1" "$2" merge --into tgts --from src --remote "$SRM" -- "$T/merger" "$R" tgts '{expect-commit}' '{expect-base}'
}
while IFS='|' read -r n when results way; do
  sigm "$T/LS$n" "$when"
  stopped "$T/LS$n" "$results" "nothing is merged. Records of this tree may be missing on $T/LS$n.git: $way" "merge --remote, a signal at $when: the message says what may be missing"
done <<EOF
10|final|pending pass|the same call again pushes them
11|push|pending pass|the same call again pushes them
12|abort,final|pending aborted|the same call again pushes them
13|pending|pending|\`qargi gate run --remote\` on the merge commit
EOF
g for-each-ref --format='delete %(refname)' refs/check-record/subject/ | g update-ref --stdin
sigm "$T/LS10" none
{ [ "$RC" = 0 ] && word merged && [ "$(git -C "$SRM" for-each-ref --format='%(objectname)' refs/check-record/2/ | wc -l)" = 1 ] && ! grep -q 'may be missing' "$T/e"; } && ok "and the same call pushes them and lands" || { no "the same call after the signal (rc=$RC)"; shown; }
g update-ref refs/heads/tgts "$S1"
else
  echo "skip gate merge --remote: unprivileged namespaces (bwrap) are not available here, and it lands no pass under the profile none"
fi

# the target's tree holds a submodule and is never checked out for a step
subbed() { gate merge --repo "$R" --ledger "$T/LM3" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none \
  --into tgt3 --from "$1" -- "$T/merger" "$R" tgt3 '{expect-commit}' '{expect-base}'; }
g update-ref refs/heads/tgt3 "$SG" && g update-ref refs/heads/nosub "$(g commit-tree "$TREE_S1" -p "$SG" -m 'the submodule removed')"
GIT_INDEX_FILE=$mi g read-tree "$SG"
GIT_INDEX_FILE=$mi g update-index --add --cacheinfo "100644,$(printf 'side3\n' | g hash-object -w --stdin),side3.txt"
g update-ref refs/heads/keepsub "$(g commit-tree "$(GIT_INDEX_FILE=$mi g write-tree)" -p "$SG" -m side3)"
run subbed keepsub
{ [ "$RC" = 2 ] && grep -q 'gitlink' "$T/e" && [ ! -e "$T/LM3" ] && [ "$(g rev-parse tgt3)" = "$SG" ] && [ "$(tool_refs preview/)$(subjects)" = 00 ] && [ -z "$(ls -A "$PR")" ]; } \
  && ok "a merge whose tree still holds the target's submodule is refused: exit 2, nothing written or left" || { no "merge that keeps a submodule (rc=$RC)"; shown; }
run subbed nosub
{ [ "$RC" = 0 ] && word merged && [ "$(g rev-parse 'tgt3^{tree}')" = "$TREE_S1" ]; } \
  && ok "a merge that removes the target's submodule is gated and landed" || { no "merge that removes a submodule (rc=$RC)"; shown; }

# /etc is another one here, in a mount namespace; plain git is asked too, to show that the attributes file counts
sysattr=$(git var GIT_ATTR_SYSTEM 2>/dev/null) || sysattr=/etc/gitattributes
printf '* text eol=crlf\n' > "$T/sysattr"
in_etc() { bwrap --dev-bind / / --tmpfs "$(dirname "$sysattr")" --ro-bind "$T/sysattr" "$sysattr" "$@"; }
if in_etc true 2>/dev/null; then
  run in_etc git -C "$R" check-attr eol one.txt
  { [ "$RC" = 0 ] && [ "$LAST" = "one.txt: eol: crlf" ]; } && ok "(setup) git reads the attributes file of the machine" || { no "the stand-in for $sysattr (rc=$RC)"; shown; }
  run in_etc python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1])
import gate
sys.stdout.buffer.write(gate.git(sys.argv[2], "check-attr", "eol", "one.txt", clone=True)[1])' "$ROOT/lib" "$R"
  { [ "$RC" = 0 ] && [ "$LAST" = "one.txt: eol: unspecified" ]; } && ok "git in the private clone does not" || { no "attributes in the private clone (rc=$RC)"; shown; }
else
  echo "skip the machine's attributes file: a mount namespace (bwrap) is not available here"
fi

# records of version 1 for the same tree, base and env refuse every digest; nothing opens them
old_at() { printf '%s/check-record-1/%s/%s/%s/%s/%s' "$1" "$2" "$3" "$(printf 'e%.0s' {1..64})" "$4" "$5"; }
plant_old() { mkdir -p "$(dirname "$1")" && echo 'not opened' > "$1"; }
sees_old() {  # WHAT: refused with the place of the record and the way on
  { [ "$RC" = 1 ] && word "$1" && grep -qF "$2" "$T/e" && grep -qF 'change the content of the commit, or put it on another base' "$T/e"; } && ok "$3" || { no "$3 (rc=$RC)"; shown; }
}
for res in fail pass pending; do
  l=$T/LO-$res; f=$(old_at "$l" "$TREE_S1" "$B0" none "0001.$res.json"); plant_old "$f"
  run rgate "$l" --checks "$T/pass"; sees_old refused "$f" "run beside a $res of version 1: refused"
  [ -z "$(find "$l/check-record-2" -name '*.json' 2>/dev/null)" ] && [ "$(cat "$f")" = 'not opened' ] || no "a record was written or changed beside version 1"
  run gate check --repo "$R" --ledger "$l" --commit "$S1" --checks "$T/pass"; sees_old refused "$f" "check beside a $res of version 1: refused"
done
l=$T/LO2; run rgate "$l" --checks "$T/pass"; f=$(old_at "$l" "$TREE_S1" "$B0" none 0001.pass.json); plant_old "$f"
run gate check --repo "$R" --ledger "$l" --commit "$S1" --checks "$T/pass"; sees_old refused "$f" "a pass of version 1 beside a pass of version 2: refused"
l=$T/LO3; plant_old "$(old_at "$l" "$TREE_S1" "$S1" none 0001.fail.json)"; plant_old "$(old_at "$l" "$TREE_S1" "$B0" e2e 0001.fail.json)"; plant_old "$(old_at "$l" "$S1" "$B0" none 0001.fail.json)"
run rgate "$l" --checks "$T/pass"
{ [ "$RC" = 0 ] && word pass; } && ok "records of version 1 for another base, env or tree do not count" || { no "run beside other records of version 1 (rc=$RC)"; shown; }
l=$T/LO4; mkdir -p "$l"; ln -s "$T/nowhere" "$l/check-record-1"
for v in "run --private-root $PR --key $KEY --profiles $P --sandbox none" check; do
  # shellcheck disable=SC2086
  run gate $v --repo "$R" --ledger "$l" --commit "$S1" --checks "$T/pass"
  { [ "$RC" = 1 ] && word error && grep -q 'record of version 1 .*cannot be told' "$T/e" && [ -z "$(recs_of "$l")" ]; } && ok "gate ${v%% *} with a ledger of version 1 that cannot be listed: error, nothing written" || { no "unlistable version 1, ${v%% *} (rc=$RC)"; shown; }
done
bo=$T/remo.git; mkbare "$bo" || no "cannot make $bo"
OLDREF=refs/check-record/1/$TREE_S1
ocommit() {  # PATH PARENT...: a commit in $bo whose tree has PATH, or nothing when it is empty
  local p=$1 t x=$T/old.idx a=(); shift; rm -f "$x"
  if [ -n "$p" ]; then GIT_INDEX_FILE=$x git -C "$bo" update-index --add --cacheinfo "100644,$(echo x | git -C "$bo" hash-object -w --stdin),$p"; t=$(GIT_INDEX_FILE=$x git -C "$bo" write-tree)
  else t=$(git -C "$bo" mktree </dev/null); fi
  for c in "$@"; do a+=(-p "$c"); done
  env GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.invalid git -C "$bo" commit-tree "$t" "${a[@]}" -m old
}
op=$B0/$(printf 'e%.0s' {1..64})/none/$PA/0001.fail.json
o1=$(ocommit "$op"); o2=$(ocommit '' "$o1"); o3=$(ocommit '' "$(ocommit x)" "$o1")
n=0; while read -r tip what; do
  n=$((n + 1)); git -C "$bo" update-ref "$OLDREF" "$tip"
  run rgate "$T/LOR$n" --checks "$T/pass" --remote "$bo"; sees_old refused "$op" "run --remote, $what: refused"
  [ -z "$(recs_of "$T/LOR$n")$(rtip "$bo")" ] || no "records written or pushed beside version 1"
done <<EOF
$o1 a fail of version 1 on the remote
$o2 a fail of version 1 that a commit on top took away
$o3 a fail of version 1 only under the second parent of a merge
EOF
git -C "$bo" update-ref "$OLDREF" "$(echo x | git -C "$bo" hash-object -w --stdin)"
run rgate "$T/LOB" --checks "$T/pass" --remote "$bo"
{ [ "$RC" = 1 ] && word error && [ -z "$(recs_of "$T/LOB")$(rtip "$bo")" ]; } && ok "run --remote, a ref of version 1 that is no commit: error, nothing written or pushed" || { no "blob in the ref of version 1 (rc=$RC)"; shown; }
git -C "$bo" update-ref -d "$OLDREF"; git -C "$bo" update-ref "refs/heads/$OLDREF" "$o1"
run rgate "$T/LOH" --checks "$T/pass" --remote "$bo"
{ [ "$RC" = 0 ] && word pass && [ -n "$(rtip "$bo")" ]; } && ok "a branch whose name only ends in the ref of version 1 does not count" || { no "look-alike ref (rc=$RC)"; shown; }

mo() {  # LEDGER STEP ARGS...: a merge whose step runs the shell text STEP
  local l=$1; printf 'a %s\n' "$2" > "$T/mo.checks"; shift 2; g update-ref refs/heads/tgto "$S1"
  run gate merge --repo "$R" --ledger "$l" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/mo.checks" --into tgto --from src "$@" -- "$T/merger" "$R" tgto '{expect-commit}' '{expect-base}'
}
unmoved() { [ "$(g rev-parse tgto)" = "$S1" ] || no "the target moved: $1"; }
f=$(old_at "$T/LMO1" "$MT" "$S1" none 0001.fail.json); plant_old "$f"
mo "$T/LMO1" true --sandbox none; sees_old refused "$f" "merge beside a fail of version 1: refused"; unmoved "version 1"
[ -z "$(find "$T/LMO1/check-record-2" -name '*.json' 2>/dev/null)" ] || no "the merge beside version 1 wrote a record"
f=$(old_at "$T/LMO2" "$MT" "$S1" none 0001.fail.json)
mo "$T/LMO2" "mkdir -p '$(dirname "$f")'; echo x > '$f'" --sandbox none; sees_old refused "$f" "merge, a fail of version 1 comes into the ledger during the step: refused"; unmoved "version 1 during the step"
mo "$T/LMO3" "mkdir -p '$T/LMO3'; ln -s nowhere '$T/LMO3/check-record-1'" --sandbox none
{ [ "$RC" = 1 ] && word refused; } && ok "merge, a ledger of version 1 that cannot be listed before the landing: refused" || { no "merge with an unlistable version 1 (rc=$RC)"; shown; }; unmoved "unlistable version 1"
mo "$T/LMO4" true --sandbox none; { [ "$RC" = 0 ] && word merged; } && ok "(setup) the same merge without them lands" || { no "merge without version 1 (rc=$RC)"; shown; }
if command -v bwrap >/dev/null && bwrap --unshare-user --unshare-pid --dev-bind / / true 2>/dev/null; then
  mlate() {  # LEDGER REMOTE SCRIPT ARGS: SCRIPT runs right after the pass, before the push
    python3 -I -c 'import subprocess, sys
sys.path.insert(0, sys.argv[1])
import gate as G
real, script = G.remote_push, sys.argv[2]
def push(*a, **k):
    subprocess.run(["sh", "-c", script], check=True)
    return real(*a, **k)
G.remote_push = push
sys.exit(G.main(sys.argv[3:]))' "$ROOT/lib" "$3" merge --repo "$R" --ledger "$1" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox default --remote "$2" \
      --into tgto --from src -- "$T/merger" "$R" tgto '{expect-commit}' '{expect-base}'
  }
  g update-ref refs/heads/tgto "$S1"; bo=$T/remo2.git; mkbare "$bo" || no "cannot make $bo"
  o1=$(ocommit "$S1/$(printf 'e%.0s' {1..64})/none/$PA/0001.fail.json")
  run mlate "$T/LMO5" "$bo" "git -C '$bo' update-ref refs/check-record/1/$MT $o1"
  sees_old refused "refs/check-record/1/$MT" "merge --remote, a fail of version 1 comes onto the remote before the push: refused"; unmoved "version 1 on the remote"
  bo=$T/remo3.git; mkbare "$bo" || no "cannot make $bo"
  g update-ref "refs/check-record/2/$MT" "$B0"
  run mlate "$T/LMO6" "$bo" true
  { [ "$RC" = 0 ] && word merged; } && ok "merge --remote decides on what the server has, not on a stale ref of the repository" || { no "stale local record ref (rc=$RC)"; shown; }
  g update-ref -d "refs/check-record/2/$MT"
  g update-ref refs/heads/tgto "$S1"; bo=$T/remo4.git; mkbare "$bo" || no "cannot make $bo"; git -C "$bo" update-ref refs/check-record/2 "$B0"
  run mlate "$T/LMO7" "$bo" true
  { [ "$RC" = 1 ] && word refused && grep -q 'were not pushed to .* CI looks for them there' "$T/e"; } && ok "merge --remote where a ref named refs/check-record/2 takes the place of the record refs: refused" || { no "a ref in the way (rc=$RC)"; shown; }; unmoved "a ref in the way"
  g update-ref refs/heads/tgto "$S1"; bo=$T/remo5.git; mkbare "$bo" || no "cannot make $bo"
  run mlate "$T/LMO9" "$bo" "printf '#!/bin/sh\nrm -r \"%s/refs\"\n' '$bo' > '$bo/hooks/post-receive'; chmod 755 '$bo/hooks/post-receive'"
  { [ "$RC" = 1 ] && word refused && grep -q 'cannot fetch' "$T/e"; } && ok "merge --remote where the fetch after the push fails: refused" || { no "a failing second fetch (rc=$RC)"; shown; }; unmoved "a failing second fetch"
  bo=$T/remo4.git
  run rgate "$T/LMO8" --checks "$T/pass" --remote "$bo"
  { [ "$RC" = 0 ] && word pass && grep -q 'not pushed' "$T/e"; } && ok "and run --remote says that nothing was pushed" || { no "run with a ref in the way (rc=$RC)"; shown; }
else
  echo "skip gate merge --remote beside records of version 1: unprivileged namespaces (bwrap) are not available here"
fi

# a trust set of version 1 is no trust set; without the file of the predicate type nothing starts
mkdir -p "$T/trust3"; sed 's,check-record/2,check-record/1,' "$R/.check-record/allowed_signers" > "$T/trust3/allowed_signers"; cp "$R/.check-record/sandbox_profiles" "$R/.check-record/envs" "$T/trust3/"
run rgate "$T/LT1" --checks "$T/pass" --trust "$T/trust3"
{ [ "$RC" = 2 ] && [ ! -e "$T/LT1" ]; } && ok "a trust set of version 1: exit 2, nothing written" || { no "trust set of version 1 (rc=$RC)"; shown; }
mkdir -p "$T/notype" && cp -r "$ROOT/lib" "$T/notype/lib"
run python3 -I "$T/notype/lib/gate.py" run --repo "$R" --ledger "$T/LT2" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --sandbox none --checks "$T/pass"
{ [ "$RC" = 2 ] && [ -z "$LAST" ] && grep -q 'predicate-type' "$T/e" && [ ! -e "$T/LT2" ]; } && ok "an installation without the predicate type: exit 2, nothing written" || { no "no predicate type (rc=$RC)"; shown; }

# a branch with a trust set of version 1: nothing is gated on it, and its set is replaced by a removal and a new one, on each branch alone
V=$T/v1; git clone -q "$R" "$V" 2>/dev/null; v() { g -C "$V" "$@"; }
v config user.name Caller; v config user.email caller@example.invalid
vc() { v add -A && v commit -qm "$1" && v rev-parse HEAD; }        # MESSAGE: the work tree as a commit
v checkout -q -b one "$B0"; cp "$T/trust3/allowed_signers" "$V/.check-record/"; v1=$(vc 'a set of version 1'); v branch two
echo x > "$V/x.txt"; on1=$(vc 'on version 1'); v branch from1 "$on1"; v reset -q --hard "$v1"
vgate() { local w=$1 l=$2; shift 2; gate "$w" --repo "$V" --ledger "$l" --private-root "$PR" --key "$KEY" --profiles "$P" --checks "$T/pass" --sandbox none "$@"; }
vnone() { { [ "$RC" = 2 ] && [ -z "$LAST" ] && [ ! -e "$T/LV" ] && grep -qF "$2" "$T/e"; } && ok "$1: exit 2, nothing written" || { no "$1 (rc=$RC)"; shown; }; }
run vgate run "$T/LV" --commit "$on1"; vnone "run on a base with a trust set of version 1" 'allowed_signers'
run vgate merge "$T/LV" --into one --from from1 -- "$T/merger" "$V" one '{expect-commit}' '{expect-base}'; vnone "merge on a target with a trust set of version 1" 'allowed_signers'
mkdir -p "$T/trust2"; cp "$R/.check-record/"* "$T/trust2/"; git init -q --bare "$T/remv.git"
run vgate merge "$T/LV" --into one --from from1 --trust "$T/trust2" --remote "$T/remv.git" -- "$T/merger" "$V" one '{expect-commit}' '{expect-base}'
vnone "merge --remote --trust on a target with a trust set of version 1" 'has to hold a valid trust set'
[ "$(v rev-parse one)" = "$v1" ] || no "a merge moved the branch with the trust set of version 1"
v rm -rq .check-record; gone=$(vc 'without the set'); echo y > "$V/y.txt"; ongone=$(vc 'on no set')
run vgate run "$T/LV" --commit "$ongone"; vnone "run on a base without a trust set" 'trust set'
v reset -q --hard "$gone"; mkdir "$V/.check-record"; cp "$T/trust2/"* "$V/.check-record/"; vc 'the new set' >/dev/null; echo z > "$V/z.txt"; onnew=$(vc 'on the new set')
run vgate run "$T/LV2" --commit "$onnew"; { [ "$RC" = 0 ] && word pass; } && ok "after the removal and a new set the branch is gated again" || { no "run on the new set (rc=$RC)"; shown; }
v checkout -q two; echo x2 > "$V/x2.txt"; on2=$(vc 'on the second branch')
run vgate run "$T/LV" --commit "$on2"; vnone "and a second branch with a set of version 1 is not" 'allowed_signers'

# a record that cannot be read: the ledger takes no new one, under any key, and a verdict that is there stays
l=$T/LU1; run rgate "$l" --checks "$T/pass"; { [ "$RC" = 0 ] && word pass; } || no "(setup) a pass"
bad=$l/check-record-2/$S1/root/$(printf 'd%.0s' {1..64})/none/0001.fail.json; mkdir -p "$(dirname "$bad")"; echo cut > "$bad"; have=$(recs_of "$l")
run rgate "$l" --checks "$T/other"
{ [ "$RC" = 1 ] && word invalid && grep -qF "$bad cannot be read" "$T/e" && grep -qF "refs/check-record/2/$S1 of the remote if it was pushed" "$T/e" && [ "$(recs_of "$l")" = "$have" ] && [ "$(subjects)" = 0 ]; } && ok "a run beside a record of another key that cannot be read: invalid, nothing written" || { no "run beside an unreadable record (rc=$RC)"; shown; }
run rgate "$l" --checks "$T/pass"; { [ "$RC" = 0 ] && word pass; } && ok "and the key that has its pass keeps it" || { no "the pass beside an unreadable record (rc=$RC)"; shown; }
cp -a "$l" "$T/LU2"; run rgate "$T/LU2" --checks "$T/other"
grep -qE "Make the file readable, or bring back the exact file: .*Never delete it.*Only if there is no copy anywhere: put the whole directory $T/LU2/check-record-2 aside, never delete it, .*this machine then forgets every fail of the old one, a pushed one too, .*tested again and pass.*docs/flow/gate\.md, \"When a record is damaged\"" "$T/e" \
  && grep -qx '### When a record is damaged' "$ROOT/docs/flow/gate.md" && ok "the message gives the way out in its order, with what a new ledger costs" || { no "the way out in the message"; shown; }
mv "$T/LU2/check-record-2" "$T/LU2-old"; run rgate "$T/LU2" --checks "$T/other"
{ [ "$RC" = 0 ] && word pass && [ -e "$T/LU2-old${bad#"$l/check-record-2"}" ]; } && ok "with the whole directory put aside, the next run starts a new ledger" || { no "a run after the ledger was put aside (rc=$RC)"; shown; }
audit() { python3 "$ROOT/tests/conformance/check-record/verify-record.py" audit "$1" > "$T/o" 2> "$T/e"; }
for at in "$(dirname "$bad")/0002.fail.json" "$(recs_of "$l" | grep pass.json)"; do
  cp -a "$l" "$T/LU3"; d=$T/LU3${at#"$l"}; rm "$T/LU3${bad#"$l"}"; rm -f "$d"; mkdir -p "$d"
  run rgate "$T/LU3" --checks "$T/other"
  { [ "$RC" = 1 ] && word invalid && grep -qF "$d cannot be read, because it is no file" "$T/e" && grep -qF "Move it out of $T/LU3 and keep it" "$T/e"; } && ok "a directory under the name of a record: the message says to move it and to ask the audit" || { no "a directory under a record's name (rc=$RC)"; shown; }
  mv "$d" "$T/moved"; run audit "$T/LU3"; arc=$RC
  if [ "$at" = "$(recs_of "$l" | grep pass.json)" ]; then
    [ "$arc" != 0 ] && ! grep -q 'audit intact' "$T/o" && ok "and the audit shows that a record is missing where it stood" || { no "audit where a record is missing (rc=$arc)"; shown; }
  else
    { [ "$arc" = 0 ] && grep -q 'audit intact' "$T/o"; } && run rgate "$T/LU3" --checks "$T/other" && [ "$RC" = 0 ] && word pass && ok "and where none is missing the audit is intact and the next run writes" || { no "after the move (audit rc=$arc, run rc=$RC)"; shown; }
  fi
  rm -rf "$T/LU3" "$T/moved"
done
rm "$bad"; printf 'a echo cut > "%s"\n' "$bad" > "$T/cutter"
run rgate "$l" --checks "$T/cutter"
{ [ "$RC" = 1 ] && word invalid; } && ok "a record that a step damages: the run ends without a pass" || { no "a step that writes into the ledger (rc=$RC)"; shown; }
run gate check --repo "$R" --ledger "$l" --commit "$S1" --checks "$T/cutter"; { [ "$RC" = 1 ] && word fail; } && ok "and its unfinished run counts as a fail" || { no "check after it (rc=$RC)"; shown; }
printf 'a echo cut > "%s"; exit 3\n' "$bad" > "$T/cutter2"; rm "$bad"
run rgate "$l" --checks "$T/cutter2"
{ [ "$RC" = 1 ] && word invalid && grep -q 'step a failed (exit)$' "$T/e"; } && ok "a step that damages a record and fails: the message still names the step and why" || { no "a failing step that writes into the ledger (rc=$RC)"; shown; }
rm "$bad"; kd=$(dirname "$(recs_of "$l" | grep pass.json)")
if [ "$(id -u)" != 0 ]; then
  chmod 000 "$kd"; run gate check --repo "$R" --ledger "$l" --commit "$S1" --checks "$T/pass"; chmod 700 "$kd"
  { [ "$RC" = 1 ] && word error && grep -qF "$kd" "$T/e" && ! grep -q Traceback "$T/e"; } && ok "check of a key directory that cannot be listed: error, and the line of the key" || { no "check, a key directory that cannot be listed (rc=$RC)"; shown; }
fi

# the CI job of docs/flow/gate.md, as it stands there
if bwrap --unshare-user --unshare-pid --dev-bind / / true 2>/dev/null; then
  sed -n '/<!-- ci-job -->/,/^  ```$/p' "$ROOT/docs/flow/gate.md" | sed '1,2d;$d;s/^  //' > "$T/ci-job"
  [ "$(wc -l < "$T/ci-job")" -gt 8 ] || no "docs/flow/gate.md has no CI job"
  bo=$T/remci.git; mkbare "$bo" || no "cannot make $bo"; git init -q "$T/ci" && git -C "$T/ci" fetch -q "$R" refs/heads/main
  job() {  # URL: the job for S1 on B0
    sed "s,COMMIT,$S1,g;s,TARGET,$B0,g;s, PATH/, $CRD/,;s, FILE , $T/pass ,;s, URL , $1 ,g" "$T/ci-job" > "$T/ci-job.sh"
    (cd "$T/ci" && sh "$T/ci-job.sh")
  }
  decides() { { [ "$RC" = "$1" ] && grep -q "^ci $2 " <<<"$LAST"; } && ok "$3" || { no "$3 (rc=$RC)"; shown; }; }
  silent() { { [ "$RC" != 0 ] && [ -z "$LAST" ]; } && ok "$1" || { no "$1 (rc=$RC)"; shown; }; }
  sgate() { gate run --repo "$R" --ledger "$T/LCI" --private-root "$PR" --key "$KEY" --profiles "$P" --commit "$S1" --checks "$1" --remote "$bo"; }
  run job "$bo"; decides 1 rejected "the CI job of gate.md, no record on the server: rejected"
  run sgate "$T/pass"; { [ "$RC" = 0 ] && word pass; } || { no "(setup) a pass on the remote (rc=$RC)"; shown; }
  git -C "$bo" update-ref "refs/heads/$OLDREF" "$(ocommit "$op")"
  run job "$bo"; decides 0 accepted "the CI job, a pass, and a branch whose name ends in the ref of version 1: accepted"
  run job "$T/nowhere.git"; silent "the CI job, the server does not answer, with the refs of an earlier job there: no decision"
  git -C "$bo" update-ref "$OLDREF" "$(ocommit '' "$(ocommit "$op")")"
  run job "$bo"; decides 1 rejected "the CI job, a fail of version 1 that a commit on top took away: rejected"; grep -q 'check-record/1/' "$T/o" || no "the reason does not name the ref of version 1"
  git -C "$bo" update-ref -d "$OLDREF"
  run job "$bo"; silent "the CI job, the repository has a ref that the server does not have: no decision"
  git -C "$T/ci" update-ref -d "$OLDREF"; run job "$bo"; decides 0 accepted "(setup) the same job again: accepted"
  run sgate "$T/fail"; word fail || no "(setup) a fail on the remote"
  run job "$bo"; decides 1 rejected "the CI job after a fail of other checks reached the server: rejected"
  git -C "$bo" update-ref -d "refs/check-record/2/$TREE_S1"
  run job "$bo"; silent "the CI job, the record ref is gone on the server and not here: no decision"
else
  echo "skip the CI job of gate.md: unprivileged namespaces (bwrap) are not available here"
fi

# what the gate writes, judged by the reference verifier and by the check with ssh-keygen alone
g cat-file -e "$S1" && for l in "$T/LR1" "$T/LMO4" "$T/LS3"; do
  while IFS= read -r kd; do
    run python3 -I "$CRD/verify-record.py" key "$kd" --repo "$R" --require-objects
    { [ "$RC" = 0 ] && [ "$(grep -c '^ok ' "$T/o")" = "$(recs_of "$kd" | wc -l)" ]; } && ok "the reference verifier takes the records of ${kd##*/check-record-2/}" || { no "the reference verifier on $kd (rc=$RC)"; shown; }
    while IFS= read -r f; do sh "$CRD/golden/check-record-2/check.sh" "$f" "$R/.check-record/allowed_signers" 2>"$T/e" | cmp -s - <(stm "$f") || { no "check.sh on $f"; sed 's/^/    | /' "$T/e"; }; done < <(recs_of "$kd")
  done < <(recs_of "$l" | xargs -r -n 1 dirname | sort -u)
  run python3 -I "$CRD/verify-record.py" audit "$l"; [ "$RC" = 0 ] || { no "the audit of $l (rc=$RC)"; shown; }
done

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

if [ -c /dev/full ]; then
  python3 -c 'import os, sys
sys.path.insert(0, sys.argv[1])
import gate
g = gate.Gate.__new__(gate.Gate)
g.log_fd = os.open("/dev/full", os.O_WRONLY)
g._note("step a: output lost \udcff")' "$ROOT/lib" 2>"$T/e" && grep -qx 'qargi gate: step a: output lost ?' "$T/e" && ok "a note that the log does not take is said on standard error" || no "note: $(cat "$T/e")"
  # with standard error full as well the run still writes its fail record
  printf 'a echo lost\n' > "$T/lost"
  python3 -c 'import os, sys
sys.path.insert(0, sys.argv.pop(1))
import gate
real = os.open
def full(path, *a, **k):   # the log is made, and takes nothing
    fd = real(path, *a, **k)
    if str(path).endswith(".log"):
        os.close(fd)
        fd = real("/dev/full", os.O_WRONLY)
    return fd
os.open = full
sys.exit(gate.main(sys.argv[1:]))' "$ROOT/lib" run --repo "$R" --ledger "$T/LN" --private-root "$PR" --key "$KEY" --profiles "$P" \
    --commit "$S1" --checks "$T/lost" --sandbox none >"$T/o" 2>/dev/full
  got=$(rj '.result + " " + .reason' "$(find "$T/LN" -name '*.fail.json')")
  [ "$got" = "fail error" ] && ok "a step whose output is lost gets its fail record when standard error takes nothing either" || { no "records: $(find "$T/LN" -name '*.json') [$got]"; shown; }
fi

exit "$fail"
