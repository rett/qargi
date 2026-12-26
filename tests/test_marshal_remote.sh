#!/usr/bin/env bash
# qargi marshal enable --remote NAME: the shared records on a remote other than origin, and what a change of remote resets. Hermetic: scratch bare
# remotes in a temp dir (origin, up, and a name whose URL is nothing), machines with their own HOME, QARGI_CONF, QARGI_STATE and clone; nothing leaves
# the temp dir. The records live under refs/qargi/r2/ of the remote the switch names; the branches stay on origin.
# Run: tests/test_marshal_remote.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'jobs -p | xargs -r kill 2>/dev/null; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
unset GIT_TERMINAL_PROMPT
ORIGIN=$T/origin.git; UP=$T/up.git; UP2=$T/up2.git; GONE=$T/gone.git
WORDS="the shared records are fine on this remote"
mkdir -p "$T/m"
make_origin "$ORIGIN"; make_origin "$UP"; make_origin "$UP2"

# XE MACHINE [VAR=val...] ARGS...: qargi as that machine, output in $T/o and $T/e, the exit status returned
XE() {
  local m=$1; shift; local -a ev=()
  while [[ ${1:-} =~ ^[A-Z_]+= ]]; do ev+=("$1"); shift; done
  env HOME="$T/m/$m/home" QARGI_CONF="$T/m/$m/c" QARGI_STATE="$T/m/$m/s" "${ev[@]}" "$DA" "$@" >"$T/o" 2>"$T/e"
}
S() { echo "$T/m/$1/s"; }
EN() { echo "$(S "$1")/marshal/app.enabled"; }
STAMP() { echo "$(S "$1")/marshal/app.remote"; }
OBS() { echo "$(S "$1")/features/.observed-app.json"; }
MARKS() { echo "$(S "$1")/features/.accepted-r2-app.json"; }
KEY() { echo "$T/m/$1/c/credentials/marshal_ed25519"; }
OG() { git --git-dir="$1" "${@:2}"; }                   # OG REMOTE-DIR ARGS...
MG() { git -C "$T/m/$1/app" "${@:2}"; }                 # MG MACHINE ARGS...: git in the machine's clone
lrefs() { MG "$1" for-each-ref --format='%(refname)' refs/qargi | tr '\n' ' '; }
mach() { # NAME: a machine with the remotes up, up2 and gone (a URL that is no repository) beside origin, and branches feature/f1..f6
  make_machine "$1"
  MG "$1" remote add up "$UP"; MG "$1" remote add up2 "$UP2"; MG "$1" remote add gone "$GONE"
  local n; for n in f1 f2 f3 f4 f5 f6; do MG "$1" branch "feature/$n" develop; done
}
plan() { XE "$@"; tokof; }                                     # the plan token a verb printed
OWN() { # MACHINE ARGS...: an owner verb of the marshal, the plan and then the apply with the token and the words
  local m=$1 tk; shift
  XE "$m" marshal "$@"; tk=$(tokof)
  [ -n "$tk" ] || return 97
  XE "$m" marshal "$@" --plan "$tk" --approved "$WORDS"
}
code_is() { # CODE EXIT: the last call exited EXIT and its contract line names CODE
  local line; [ "${RC:-x}" = "$2" ] || return 1
  line=$(grep -m1 '^qargi-refusal/1 ' "$T/e") || return 1
  [ "$(printf '%s\n' "${line#qargi-refusal/1 }" | jq -r '[.code, .exit] | @tsv')" = "$(printf '%s\t%s' "$1" "$2")" ]
}
rk() { RC=0; XE "$@" || RC=$?; }                               # run, keep the status in RC

mach a; mach b; mach c; mach d; mach e

# ============================================================ (1) the plan names the remote and its URL, and the token covers it
XE a marshal enable; t0=$(tokof); p0=$(cat "$T/o")
XE a marshal enable --remote up; t1=$(tokof); p1=$(cat "$T/o")
{ [ -n "$t0" ] && [ -n "$t1" ] && [ "$t0" != "$t1" ]; } && ok "enable: the plan token differs for each remote" || no "SPEC token per remote: '$t0' '$t1'"
grep -q "remote origin ($ORIGIN)" <<<"$p0" && grep -q "remote up ($UP)" <<<"$p1" && ok "enable: the plan names the remote and its URL" || no "SPEC plan names the remote and its URL: $p0 / $p1"
grep -q "branches and the ref journal stay on origin" <<<"$p1" && ok "enable: the plan says that branches and the ref journal stay on origin" || no "SPEC plan origin line: $p1"
grep -q "will trust the first signed records it sees on up" <<<"$p1" && ok "enable: the first enable of this release says this machine trusts the first signed records it sees" || no "SPEC plan trust line: $p1"
XE a marshal enable --remote 'bad name'; rc=$?; r2=$(cat "$T/e")
XE a marshal enable --remote nosuch; rc2=$?
{ [ $rc = 1 ] && [ $rc2 = 1 ] && grep -q "no remote nosuch to keep the shared records on" "$T/e" && [ ! -e "$(EN a)" ]; } && ok "enable --remote: a remote the repository does not have is refused (exit 1) and nothing is written" || no "SPEC marshal-remote-absent at enable (rc $rc $rc2): $r2 / $(cat "$T/e")"

# ============================================================ (2) enable --remote up: the records on up, none on origin
OWN a enable --remote up; rc=$?
{ [ $rc = 0 ] && jq -e '.switch == 2 and .backend == "refs" and .remote == "up" and (.enabled_at | length) > 0 and .words == "'"$WORDS"'"' "$(EN a)" >/dev/null; } && ok "enable --remote up: the switch has switch 2, backend refs and remote up" || no "SPEC switch: rc=$rc $(cat "$(EN a)" 2>&1) $(out)"
jq -e '.remote == "up" and .fetched_at == null' "$(STAMP a)" >/dev/null && ok "enable: the stamp names up and has not fetched yet" || no "SPEC stamp after enable: $(cat "$(STAMP a)" 2>&1)"
[ "$(stat -c %a "$(STAMP a)")" = 600 ] && ok "the stamp is mode 600" || no "stamp mode $(stat -c %a "$(STAMP a)")"
XE a marshal claim f1 --as alice --goal "on up"; rc=$?
[ $rc = 0 ] && [ -n "$(OG "$UP" for-each-ref refs/qargi/r2/features/f1)" ] && [ -z "$(OG "$ORIGIN" for-each-ref refs/qargi)" ] && ok "claim: the record is refs/qargi/r2/features/f1 on up and nothing is on origin" || no "SPEC records on up (rc=$rc): up $(OG "$UP" for-each-ref refs/qargi) origin $(OG "$ORIGIN" for-each-ref refs/qargi): $(out)"
jq -e '.remote == "up" and (.fetched_at | type) == "string"' "$(STAMP a)" >/dev/null && ok "the first fetch set fetched_at in the stamp" || no "SPEC stamp after a fetch: $(cat "$(STAMP a)")"
XE a marshal status f1 --no-fetch --json; rc=$?
{ [ $rc = 0 ] && jq -e '.remote == "not-asked" and .features[0].lead.id == "alice" and .features[0].lead.instance == .instance' "$T/o" >/dev/null; } && ok "a read that fetches nothing answers once the stamp says it fetched from up" || no "SPEC --no-fetch after a fetch (rc=$rc): $(out)"

# ============================================================ (3) a re-enable without --remote keeps up; an unchanged remote resets nothing
cp "$(STAMP a)" "$T/stamp.a"; cp "$(OBS a)" "$T/obs.a"; refs_a=$(lrefs a)
XE a marshal enable; p=$(cat "$T/o"); tk=$(tokof)
{ grep -q "remote up ($UP)" <<<"$p" && ! grep -q "cache of the shared records is emptied" <<<"$p" && ! grep -q "move from" <<<"$p"; } && ok "re-enable without --remote: the plan names up again and resets nothing" || no "SPEC re-enable plan: $p"
XE a marshal enable --plan "$tk" --approved "$WORDS"; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .remote "$(EN a)")" = up ] && cmp -s "$(STAMP a)" "$T/stamp.a" && cmp -s "$(OBS a)" "$T/obs.a" && [ "$(lrefs a)" = "$refs_a" ] && ! grep -q "reset the cache" "$T/o"; } \
  && ok "re-enable on the same remote: the switch keeps up and the stamp, the observation cache and the cached refs are untouched byte for byte" || no "SPEC same-remote re-enable (rc=$rc): $(out)"
OWN a enable --integrity advisory; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .integrity "$(EN a)")" = advisory ] && [ "$(jq -r .remote "$(EN a)")" = up ] && cmp -s "$(STAMP a)" "$T/stamp.a" && cmp -s "$(OBS a)" "$T/obs.a" && [ "$(lrefs a)" = "$refs_a" ]; } \
  && ok "enable --integrity only: the remote stays and nothing is reset" || no "SPEC integrity-only enable (rc=$rc): $(out)"
OWN a enable --integrity off >/dev/null 2>&1

# ============================================================ (4) a remote that is missing at run time is refused; one that cannot be reached is exit 3
mach_up() { OWN "$1" enable --remote up >/dev/null 2>&1; XE "$1" marshal status >/dev/null 2>&1; }
mach_up b
MG b remote remove up
rk b marshal claim f2 --as bob --goal g
{ [ $RC = 1 ] && grep -q "no remote up to keep the shared records on" "$T/e" && [ -z "$(OG "$UP" for-each-ref refs/qargi/r2/features/f2)" ]; } && ok "claim: a switch whose remote the repository lost is refused (exit 1) and nothing is pushed" || no "SPEC remote absent at claim (rc=$RC): $(out)"
rk b marshal check f1; { [ $RC = 1 ] && grep -q "marshal-remote-absent" "$T/e" && code_is marshal-remote-absent 1; } && ok "check: the same, with the contract line marshal-remote-absent" || no "SPEC remote absent at check (rc=$RC): $(out)"
rk b marshal status --no-fetch --json; code_is marshal-remote-absent 1 && ok "status --no-fetch: the remote is checked before the cache is read" || no "SPEC remote absent at a no-fetch read (rc=$RC): $(out)"
MG b remote add up "$UP"
MG b remote set-url up "$GONE"
rk b marshal check f1; { code_is marshal-remote-unreachable 3 && grep -q "remote not checked" "$T/e"; } && ok "check: a remote that cannot be asked is exit 3, marshal-remote-unreachable" || no "SPEC unreachable (rc=$RC): $(out)"
rk b marshal status f1; { [ $RC = 0 ] && grep -q "remote not checked" "$T/e" && grep -q alice "$T/o"; } && ok "status: it shows the cache with the notice, as before" || no "SPEC status from the cache (rc=$RC): $(out)"
MG b remote set-url up "$UP"

# ============================================================ (5) right after enable nothing was fetched: the reads that fetch nothing refuse, a fetch that fails is exit 3
OWN c enable --remote gone >/dev/null 2>&1
rk c marshal status --no-fetch; code_is marshal-remote-unfetched 1 && ok "status --no-fetch right after enable: marshal-remote-unfetched, exit 1" || no "SPEC unfetched (rc=$RC): $(out)"
rk c marshal check f1 --no-write; code_is marshal-remote-unfetched 1 && ok "check --no-write right after enable: marshal-remote-unfetched too" || no "SPEC unfetched no-write (rc=$RC): $(out)"
rk c marshal status; { code_is marshal-remote-unreachable 3; } && ok "status right after enable, with the remote unreachable: exit 3 (no cache to show), not the empty answer" || no "SPEC unreachable right after enable (rc=$RC): $(out)"
rk c marshal claim f3 --as carol; { [ $RC = 3 ] && [ -z "$(lrefs c)" ]; } && ok "claim right after enable on an unreachable remote: exit 3, nothing changed" || no "SPEC claim unreachable (rc=$RC): $(out)"
rk c marshal claim f3 --as carol --assume-unreachable-ok; [ $RC = 3 ] && ok "--assume-unreachable-ok does not apply before one fetch from the remote" || no "SPEC override before a fetch (rc=$RC): $(out)"

# ============================================================ (6) a change of remote empties the cache, the marks and the observation cache
# machine a is enabled on up with a fetched cache; b's claim is on up too
XE b marshal claim f2 --as bob --goal gb >/dev/null 2>&1
XE a marshal status >/dev/null 2>&1
[ -n "$(lrefs a)" ] && [ -e "$(OBS a)" ] && ok "setup: a holds cached refs and an observation cache from up" || no "setup: refs '$(lrefs a)', observed $(ls "$(S a)/features" 2>&1)"
echo '{}' > "$(MARKS a)"
# the local copy of a record of up (what this machine's own claim wrote) and a provisional claim, which is this machine's own
XE a marshal claim f6 --as alice --goal g6 >/dev/null 2>&1
jq -nc '{record:2, state:"provisional", feature:"f3", project:"app", status:"active", rev:1, lead:{id:"zoe", instance:"i-1", since:"2026-01-01T00:00:00Z"}}' > "$(S a)/features/app-f3.json"
mirrors_a() { local f n=0; for f in "$(S a)"/features/app-*.json; do if [ -e "$f" ] && [ "$(jq -r '.state // ""' "$f")" != provisional ]; then n=$((n+1)); fi; done; echo "$n"; }
[ "$(mirrors_a)" -ge 1 ] && jq -e '.mirrored == true' "$(S a)/features/app-f6.json" >/dev/null && ok "setup: a holds a local copy of a record of up, marked mirrored" || no "setup: no local copy of a record: $(ls -a "$(S a)/features" 2>&1)"
XE a marshal enable --remote up2; p=$(cat "$T/o"); tk=$(tokof)
{ grep -q "move from up to up2" <<<"$p" || grep -q "records move from up to up2" <<<"$p"; } && grep -q "records on up are no longer read by this machine" <<<"$p" && grep -q "each open feature is claimed again on up2" <<<"$p" \
  && grep -q "a machine still enabled on up keeps its own records there" <<<"$p" && grep -q "will trust the first signed records it sees on up2" <<<"$p" \
  && grep -q "the accepted marks, and the local copies on this machine of the records of up (" <<<"$p" && ok "enable --remote up2: the plan says the records move from up to up2, that the cache is emptied and that the copies of the records of up go too" || no "SPEC change-of-remote plan: $p"
XE a marshal enable --remote up2 --plan "$tk" --approved "$WORDS"; rc=$?
{ [ $rc = 0 ] && [ -z "$(lrefs a)" ] && [ ! -e "$(OBS a)" ] && [ ! -e "$(MARKS a)" ] && jq -e '.remote == "up2" and .fetched_at == null' "$(STAMP a)" >/dev/null && [ "$(jq -r .remote "$(EN a)")" = up2 ]; } \
  && ok "the apply removed every local ref under refs/qargi/, the observation cache and the r2 marks, and reset the stamp to up2, not fetched" || no "SPEC reset (rc=$rc): refs '$(lrefs a)' $(ls -a "$(S a)/features" "$(S a)/marshal" 2>&1) stamp $(cat "$(STAMP a)"): $(out)"
[ -n "$(OG "$UP" for-each-ref refs/qargi/r2/features/f1)" ] && ok "nothing on up was changed by the reset" || no "the reset touched up"
{ [ "$(mirrors_a)" = 0 ] && [ "$(jq -r .state "$(S a)/features/app-f3.json")" = provisional ] && grep -q "app-f6.json" "$T/o"; } && ok "the apply also removed the local copies of up's records (not the provisional claim) and named them" || no "SPEC reset removes the local copies: $(ls -a "$(S a)/features" 2>&1): $(out)"
jq '.models = {provider: {local: "claude-code", cloud: "claude-platform"}}' "$T/m/a/c/projects/app.json" > "$T/m/a/p.tmp" && mv "$T/m/a/p.tmp" "$T/m/a/c/projects/app.json"
XE a marshal handoff --json; hrc=$?
{ [ $hrc = 0 ] && ! jq -e '.. | objects | select(.id? == "alice")' "$T/o" >/dev/null 2>&1; } && ok "a handoff before the first fetch from up2 names no lead of up" || no "SPEC handoff after a change of remote (rc=$hrc): $(head -c 600 "$T/o") $(cat "$T/e")"
rm -f "$(S a)/features/app-f3.json"
rk a marshal status --no-write --json; code_is marshal-remote-unfetched 1 && ok "status --no-write right after the change: marshal-remote-unfetched (exit 1) and no document, so no feature of up is shown" || no "SPEC unfetched after a change (rc=$RC): $(out)"
rk a marshal check f1 --no-fetch; code_is marshal-remote-unfetched 1 && ok "check --no-fetch right after the change: marshal-remote-unfetched" || no "SPEC unfetched check (rc=$RC): $(out)"
rk a marshal status --json; { [ $RC = 0 ] && jq -e '.features | map(select(.lead != null)) | length == 0' "$T/o" >/dev/null; } && ok "one fetching status answers: no lead of up is on up2" || no "SPEC fetching status after a change (rc=$RC): $(out)"
rk a marshal status --no-write --json; { [ $RC = 0 ] && jq -e '.remote == "not-asked"' "$T/o" >/dev/null; } && ok "the same read that fetches nothing answers after that one fetch" || no "SPEC no-write after a fetch (rc=$RC): $(out)"

# disable keeps the stamp; a later enable on another remote resets too, one on the same remote does not
XE e marshal enable >/dev/null 2>&1; OWN e enable --remote up >/dev/null 2>&1; XE e marshal claim f4 --as eve --goal ge >/dev/null 2>&1; XE e marshal claim f3 --as eve --goal g3 >/dev/null 2>&1
cp "$(STAMP e)" "$T/stamp.e"; cp "$(OBS e)" "$T/obs.e"
OWN e disable >/dev/null 2>&1
{ [ ! -e "$(EN e)" ] && cmp -s "$(STAMP e)" "$T/stamp.e"; } && ok "disable keeps the stamp" || no "SPEC disable and the stamp: $(ls "$(S e)/marshal" 2>&1)"
OWN e enable --remote up >/dev/null 2>&1
{ cmp -s "$(STAMP e)" "$T/stamp.e" && cmp -s "$(OBS e)" "$T/obs.e"; } && ok "disable, then enable on the same remote: the stamp and the observation cache are kept" || no "SPEC disable, enable on the same remote: $(cat "$(STAMP e)")"
OWN e disable >/dev/null 2>&1
# while the marshal is disabled the local backend writes its own records: a new one (f6) and a rewrite of a copy of up's record (f4, which then is a local record); f3 stays a copy
XE e marshal claim f6 --as eve --goal local-work >/dev/null 2>&1; XE e marshal set f4 --as eve --goal rewritten-locally >/dev/null 2>&1
{ jq -e '.mirrored == true' "$(S e)/features/app-f3.json" >/dev/null && jq -e '.goal == "local-work" and (has("mirrored") | not)' "$(S e)/features/app-f6.json" >/dev/null && jq -e '.goal == "rewritten-locally" and (has("mirrored") | not)' "$(S e)/features/app-f4.json" >/dev/null; } \
  && ok "setup: a copy of up's record is marked mirrored; a record the local backend wrote or rewrote while disabled is not" || no "SPEC mirror mark: $(cat "$(S e)"/features/app-f[346].json 2>&1)"
XE e marshal enable --remote up2; grep -q "records move from up to up2" "$T/o" && ok "disable, then enable --remote up2: the plan says the records move" || no "SPEC disable then another remote (plan): $(out)"
grep -q 'the local copies on this machine of the records of up (the files the refs backend marked "mirrored"; a record the local backend wrote while the marshal was disabled stays' "$T/o" && ok "the plan says which local files it removes: the copies the refs backend marked, not what the local backend wrote" || no "SPEC plan clause on the mirror copies: $(cat "$T/o")"
OWN e enable --remote up2 >/dev/null 2>&1
{ [ ! -e "$(S e)/features/app-f3.json" ] && [ -e "$(S e)/features/app-f4.json" ] && [ -e "$(S e)/features/app-f6.json" ] && grep -q "app-f3.json" "$T/o" && ! grep -q "app-f4.json\|app-f6.json" "$T/o"; } \
  && ok "the apply removed the copy (f3) and kept the records the local backend wrote while the marshal was disabled (f4 rewritten, f6), and named only the copy" || no "SPEC local records survive the move: $(ls -a "$(S e)/features" 2>&1): $(out)"
{ [ -z "$(lrefs e)" ] && [ ! -e "$(OBS e)" ] && jq -e '.remote == "up2" and .fetched_at == null' "$(STAMP e)" >/dev/null; } && ok "disable, then enable --remote up2: the cache, the observation cache and the marks are emptied and the stamp reset" || no "SPEC disable then another remote: refs '$(lrefs e)' $(ls -a "$(S e)/features" 2>&1)"

# ============================================================ (7) strict: the marks survive a same-remote re-enable and a disable and enable on the same remote
# machine d has a key, trusts it, and is enabled on up with integrity strict; it claims and sets, so the remote holds rev 1 and rev 2
OWN d key init --principal d@ms >/dev/null 2>&1
KL=$(printf '%s namespaces="qargi-marshal" %s\n' d@ms "$(cut -d' ' -f1,2 "$(KEY d).pub")")
OWN d signers add --line "$KL" >/dev/null 2>&1
OWN d enable --remote up --integrity strict >/dev/null 2>&1
XE d marshal claim f5 --as dora --goal first >/dev/null 2>&1; old=$(OG "$UP" rev-parse refs/qargi/r2/features/f5)
XE d marshal set f5 --as dora --goal second >/dev/null 2>&1; new=$(OG "$UP" rev-parse refs/qargi/r2/features/f5)
{ [ -n "$old" ] && [ -n "$new" ] && [ "$old" != "$new" ] && [ "$(jq -r '.f5[0]' "$(MARKS d)")" = 2 ]; } && ok "setup: d signed rev 1 and rev 2 on up and holds the mark of rev 2" || no "setup of the strict machine: $old $new $(cat "$(MARKS d)" 2>&1): $(out)"
OWN d enable --remote up --integrity strict >/dev/null 2>&1
OG "$UP" update-ref refs/qargi/r2/features/f5 "$old"
rk d marshal status f5; { grep -q "rollback detected" "$T/e" && grep -q second "$T/o"; } && ok "strict: an older signed record pushed back after a same-remote re-enable is a rollback (the newer one is shown)" || no "SPEC rollback after a re-enable (rc=$RC): $(out)"
OG "$UP" update-ref refs/qargi/r2/features/f5 "$new"
OWN d disable >/dev/null 2>&1; OWN d enable --remote up --integrity strict >/dev/null 2>&1
OG "$UP" update-ref refs/qargi/r2/features/f5 "$old"
rk d marshal status f5; { grep -q "rollback detected" "$T/e" && grep -q second "$T/o"; } && ok "strict: and after disable and enable on the same remote too" || no "SPEC rollback after disable and enable (rc=$RC): $(out)"

echo
[ $fail = 0 ] && echo "marshal --remote: all ok" || echo "marshal --remote: FAILURES"
exit $fail
