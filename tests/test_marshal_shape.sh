#!/usr/bin/env bash
# The shape of a shared marshal record in 0.3.11 and what it does with the shape before: no OS user and no host name in any record, a lead is the pair
# (instance id, lead id), the records live in refs/qargi/r2/, old switches, refs, local files and provisional claims are refused or ignored with a warning
# and never converted, a state that moved reads but does not lead. Hermetic: a scratch bare origin, machines with their own HOME, QARGI_CONF, QARGI_STATE
# and clone of it, and a git shim first on PATH that logs every push. Nothing leaves the temp dir.
# Run: tests/test_marshal_shape.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
trap 'jobs -p | xargs -r kill 2>/dev/null; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
unset GIT_TERMINAL_PROMPT
REALGIT=$(command -v git)
git() { "$REALGIT" "$@"; }
ORIGIN=$T/origin.git; LOG=$T/shim.log; : > "$LOG"
WORDS="the shared records are fine for this project"
mkdir -p "$T/m" "$T/shimbin" "$T/slow" "$T/hooks"
git_shim "$T/shimbin" "$LOG" "$REALGIT" "$T"     # the shim runs $T/hooks/KEY once right after that machine's next fetch (KEY: its HOME with / as _)
export PATH=$T/shimbin:$PATH
make_origin "$ORIGIN"

# XE MACHINE [VAR=val...] ARGS...: qargi as that machine, output in $T/o and $T/e, the exit status returned
XE() {
  local m=$1; shift; local -a ev=()
  while [[ ${1:-} =~ ^[A-Z_]+= ]]; do ev+=("$1"); shift; done
  env HOME="$T/m/$m/home" QARGI_CONF="$T/m/$m/c" QARGI_STATE="$T/m/$m/s" "${ev[@]}" "$DA" "$@" >"$T/o" 2>"$T/e"
}
S() { echo "$T/m/$1/s"; }
EN() { echo "$(S "$1")/marshal/app.enabled"; }
INST() { echo "$(S "$1")/marshal/instance.json"; }
iid() { jq -r .id "$(INST "$1")" 2>/dev/null; }                 # the instance id of a machine
OG() { git --git-dir="$ORIGIN" "$@"; }
oref() { OG rev-parse -q --verify "$1" 2>/dev/null || echo none; }
orec() { OG cat-file -p "$1:record.json" 2>/dev/null; }
hook_after_fetch() { # TARGET SRC ARGS...: right after TARGET's next fetch, run qargi as SRC with ARGS
  local t=$1 s=$2; shift 2
  { printf 'env HOME=%q QARGI_CONF=%q QARGI_STATE=%q QARGI_PROJECT=app %q' "$T/m/$s/home" "$T/m/$s/c" "$T/m/$s/s" "$DA"; printf ' %q' "$@"; echo; } > "$T/hooks/$(printf '%s' "$T/m/$t/home" | tr / _)"
}
npush() { local n; n=$(grep -c "^push	" "$LOG" 2>/dev/null); echo "${n:-0}"; }
OWN() { # MACHINE ARGS...: an owner verb of the marshal, the plan and then the apply with the token and the words
  local m=$1 tk; shift
  XE "$m" marshal "$@"; tk=$(tokof)
  [ -n "$tk" ] || return 97
  XE "$m" marshal "$@" --plan "$tk" --approved "$WORDS"
}
mach() { # NAME: a machine with branches feature/a .. f, z and the ones the cases use
  local n; make_machine "$1"
  for n in a b c d e f z aa g1 g2 g3 g4 g5 g6 ts s1 s2 w1 w2 u1 pr1 pr2 x1 x2 x3 x4 fin1 lb1 lb2 lb3 mv1 mv2 hb1 hb2 lr1; do git -C "$T/m/$1/app" branch "feature/$n" develop; done
}
code_is() { # CODE EXIT: the last call exited EXIT and its contract line names CODE
  local line; [ "${RC:-x}" = "$2" ] || return 1
  line=$(grep -m1 '^qargi-refusal/1 ' "$T/e") || return 1
  [ "$(printf '%s\n' "${line#qargi-refusal/1 }" | jq -r '[.code, .exit] | @tsv')" = "$(printf '%s\t%s' "$1" "$2")" ]
}
rk() { RC=0; XE "$@" || RC=$?; }
valid() { python3 -I "$TOOL/lib/jsonkind.py" validate "$1" "$T/o" 2>"$T/v"; }
blob() { printf '%s' "$1" | OG hash-object -w --stdin; }
plant() { # REF JSON: a commit holding JSON as record.json at REF of the origin
  local b t c
  b=$(blob "$2"); t=$(printf '100644 blob %s\trecord.json\n' "$b" | OG mktree); c=$(OG commit-tree -m planted "$t") && OG update-ref "$1" "$c"
}
old_rec() { # NAME LEAD: a record of the shape before 0.3.11 (a lead with a user and a host, no record key)
  jq -nc --arg f "$1" --arg l "$2" '{feature:$f, project:"app", status:"active", goal:"old", rev:1, lead:{id:$l, user:"u", host:"h", since:"2026-01-01T00:00:00Z"}, renewed_at:"2026-01-01T00:00:00Z", updated_at:"2026-01-01T00:00:00Z"}'
}
new_rec() { # NAME LEAD: a record of this shape, planted by hand
  jq -nc --arg f "$1" --arg l "$2" '{record:2, feature:$f, project:"app", status:"active", goal:"planted", rev:1, lead:{id:$l, instance:"0123456789abcdef0123456789abcdef", since:"2026-01-01T00:00:00Z", worktree:"0123456789abcdef"}, renewed_at:"2026-01-01T00:00:00Z", updated_at:"2026-01-01T00:00:00Z", updated_by:$l}'
}

mach a; mach b; mach l; mach s; mach m

# ============================================================ (1) an old switch is refused; a re-enable keeps its integrity mode
mkdir -m 700 "$(S a)/marshal"; printf '{"backend": "refs", "remote": "origin", "enabled_at": "2026-01-01T00:00:00Z", "words": "w", "integrity": "advisory"}\n' > "$(EN a)"
for v in "claim a --as alice" "check a --as alice" "status a" "renew a --as alice" "set a --as alice --goal g" "finish a --as alice" "forget a"; do
  rk a marshal $v; { [ $RC = 1 ] && grep -q "marshal switch of app was written before 0.3.11; enable it again on this machine: qargi marshal enable --project app" "$T/e"; } \
    && ok "an old switch: marshal $v is refused (exit 1) with the way out" || no "SPEC marshal-switch-old for $v (rc=$RC): $(out)"
done
# signers is this machine's trust configuration: it works under an old switch (step 3 of the upgrade adds signers before step 4's enable)
ssh-keygen -q -t ed25519 -N '' -f "$T/oldsw.key" >/dev/null 2>&1; SL="pold namespaces=\"qargi-marshal\" $(cut -d' ' -f1,2 "$T/oldsw.key.pub")"
OWN a signers add --line "$SL" >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && grep -qF "$SL" "$(S a)/marshal/app.signers"; } && ok "an old switch: marshal signers add works (exit 0) and the signers file has the line" || no "SPEC signers add under an old switch (rc=$rc): $(cat "$(S a)/marshal/app.signers" 2>&1) $(out)"
rk a marshal signers list; { [ $RC = 0 ] && grep -q "^pold .*$(cut -d' ' -f2 "$T/oldsw.key.pub")" "$T/o"; } && ok "an old switch: marshal signers list works (exit 0) and shows the line" || no "SPEC signers list under an old switch (rc=$RC): $(out)"
OWN a signers remove pold >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && ! grep -q '^pold ' "$(S a)/marshal/app.signers"; } && ok "an old switch: marshal signers remove works (exit 0) and the line is gone" || no "SPEC signers remove under an old switch (rc=$rc): $(cat "$(S a)/marshal/app.signers" 2>&1) $(out)"
rk a marshal status a; code_is marshal-switch-old 1 && ok "status: the contract line names marshal-switch-old" || no "SPEC switch-old line: $(out)"
rk a marshal check a --json; { code_is marshal-switch-old 1 && [ ! -s "$T/o" ]; } && ok "check --json: marshal-switch-old and no document" || no "SPEC switch-old json: $(out)"
OWN a enable; rc=$?
{ [ $rc = 0 ] && jq -e '.switch == 2 and .remote == "origin" and .integrity == "advisory"' "$(EN a)" >/dev/null; } && ok "enable again: the switch is of version 2 and keeps the old integrity mode (advisory)" || no "SPEC re-enable of an old switch (rc=$rc): $(cat "$(EN a)") $(out)"
OWN a enable --integrity off >/dev/null 2>&1
OWN b enable >/dev/null 2>&1; OWN s enable >/dev/null 2>&1

# ============================================================ (2) refs of the namespace before: named in one warning, never read, never pushed to
XE s marshal status z --json; rc=$?
{ [ $rc = 0 ] && jq -e '.old_records == 0 and .backend == "refs"' "$T/o" >/dev/null && ! grep -q "ignoring" "$T/e"; } && ok "refs backend, no old ref on the remote: old_records is 0 and there is no warning" || no "SPEC old_records 0 with no old refs (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/e")"
for n in a b c d e; do plant "refs/qargi/features/$n" "$(old_rec "$n" "$([ "$n" = a ] && echo alice || echo zed)")"; done
plant refs/qargi/features/f '{"junk": true}'
OLDA=$(oref refs/qargi/features/a)
WARN='ignoring 6 records of the shape before 0.3.11 on origin (refs/qargi/features/: a, b, c, d, e, ...): a machine still on 0.3.10 may lead them, and this machine does not see it; once every machine of app runs 0.3.11, whoever owns the remote may delete them (git push origin --delete refs/qargi/features/NAME)'
for v in "status --all" "check" "check z" "claim z --as alice --goal first"; do
  rk a marshal $v; { [ $RC = 0 ] && [ "$(grep -c "^qargi: warning: $WARN\$" "$T/e")" = 1 ]; } && ok "marshal $v: one warning line with five names and the count of the six old refs" || no "SPEC old refs warning for $v (rc=$RC): $(out)"
done
XE a marshal status --all --json; rc=$?
{ [ $rc = 0 ] && valid qargi-marshal-status && jq -e '.old_records == 6 and ([.features[] | select(.feature == "a" or .feature == "b" or .feature == "f")] | all(.lead == null and .status == "unled" and .rev == 0))' "$T/o" >/dev/null && [ ! -s "$T/e" ]; } && ok "status --json: valid, old_records 6, an old ref is no record (its feature is unled, no lead, rev 0) and nothing is on stderr" || no "SPEC status json with old refs (rc=$rc): $(head -c 400 "$T/o") $(cat "$T/v" "$T/e")"
XE a marshal check a --json; rc=$?
{ [ $rc = 0 ] && valid qargi-marshal-check && jq -e '.old_records == 6 and .answer == "free" and .lead == null' "$T/o" >/dev/null && ! grep -q "ignoring" "$T/e"; } && ok "check a --json: valid, old_records 6, the answer is free (the old ref is not read), no warning line about the old records" || no "SPEC check json with old refs (rc=$rc): $(head -c 400 "$T/o") $(cat "$T/v" "$T/e")"
XE b marshal check a --as alice; rc=$?
{ [ $rc = 0 ] && grep -qx free "$T/o"; } && ok "check a as the lead of the old ref: free" || no "SPEC check a (rc=$rc): $(out)"
XE a marshal claim a --as alice --goal fresh; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r '.rev, .record, .goal' <(orec refs/qargi/r2/features/a) | tr '\n' ' ')" = "1 2 fresh " ] && [ "$(oref refs/qargi/features/a)" = "$OLDA" ]; } && ok "claim a: writes refs/qargi/r2/features/a at rev 1 and leaves the old ref as it was" || no "SPEC claim over an old ref (rc=$rc): $(orec refs/qargi/r2/features/a) $(out)"
XE a marshal check a --json --as alice; jq -e '.answer == "yours"' "$T/o" >/dev/null && ok "and the new record is the caller's (yours: the instance and the id)" || no "SPEC yours after the claim: $(out)"
XE s marshal status z --json; jq -e '.old_records == 6' "$T/o" >/dev/null 2>&1 && ok "refs backend: status of a feature that is not among the old refs still carries the full count (6)" || no "SPEC old_records is the full count for z: $(head -c 300 "$T/o")"
OWN l enable >/dev/null 2>&1; XE l marshal status --all --json
jq -e '.old_records == 6' "$T/o" >/dev/null 2>&1 && ok "a machine on the same remote sees the same count" || no "old_records on another machine: $(head -c 300 "$T/o")"

# no verb pushes under the namespace before
XE a marshal renew a --as alice >/dev/null 2>&1; XE a marshal set a --as alice --plan p >/dev/null 2>&1; XE a marshal release a --as alice --note n >/dev/null 2>&1
XE a marshal take a --as alice >/dev/null 2>&1; XE a marshal finish a --as alice >/dev/null 2>&1; XE a marshal claim a --as alice --goal again >/dev/null 2>&1
XE a marshal claim z --as alice >/dev/null 2>&1; XE a marshal finish z --as alice >/dev/null 2>&1
if ! grep -E "^push" "$LOG" | grep -E "(^|[ :])refs/qargi/(features|done)/" >/dev/null && grep -q "^push.*refs/qargi/r2/features/" "$LOG"; then ok "no push touched refs/qargi/features/ or refs/qargi/done/ (claim, renew, set, release, take, finish and a claim after finish all went to refs/qargi/r2/)"
else no "SPEC pushes: $(grep -E '^push' "$LOG" | grep -E 'refs/qargi/(features|done)/' | head -3)"; fi
[ "$(oref refs/qargi/features/a)" = "$OLDA" ] && [ "$(OG for-each-ref refs/qargi/done | wc -l)" = 0 ] && ok "the old ref and the old done namespace are as they were" || no "the old namespace changed: $(OG for-each-ref refs/qargi)"

# a lost create race: B reads the remote (no record), writes its provisional note and pushes create-only; A's claim lands between B's read and B's push (the hook runs right
# after B's fetch), so the push is rejected and B reads the remote again. The note is read again under the lock then: it is settled (dropped, the lead differs), not left on disk
hook_after_fetch b a marshal claim lr1 --as alice --goal first
rk b marshal claim lr1 --as bob --goal second
{ [ $RC = 1 ] && grep -q "led by" <(out) && grep -q alice <(out) && [ "$(orec refs/qargi/r2/features/lr1 | jq -r .goal)" = first ] && [ -e "$T/hooks/$(printf '%s' "$T/m/b/home" | tr / _).run" ]; } \
  && ok "a lost create race: the claim is refused (exit 1, led by alice) and the origin keeps the winner's record" || no "SPEC lost create race (rc=$RC): $(out) origin $(orec refs/qargi/r2/features/lr1 | head -c 200)"
[ ! -e "$(S b)/features/app-lr1.json" ] && ok "a lost create race: the loser's provisional note is not left on disk (it is read again under the lock and dropped)" || no "SPEC provisional note after a lost race: $(cat "$(S b)/features/app-lr1.json")"

# ============================================================ (3) what a pushed record holds: no user, no host, in no field and no signer
UN=$(id -un); HN=$(hostname -s 2>/dev/null || hostname)
leaks() { # FILE: lines of the record that hold the OS user or the short host name as a string or inside one, or a key user or host
  jq -r '[.. | (if type == "object" then keys[] else empty end)] | .[]' "$1" | grep -xE 'user|host' ; jq -r '[.. | strings] | .[]' "$1" | grep -F -e "$UN@" -e "@$HN" -e "$HN" || true
}
XE a marshal claim g1 --as alice --goal "no names"; XE a marshal set g1 --as alice --plan p >/dev/null 2>&1
orec refs/qargi/r2/features/g1 > "$T/g1.json"
[ -z "$(leaks "$T/g1.json")" ] && jq -e '.lead | keys == ["id","instance","since","worktree"]' "$T/g1.json" >/dev/null && ok "integrity off: the record holds no user and no host, and the lead is {id, instance, since, worktree}" || no "SPEC record without names: $(cat "$T/g1.json")"
jq -e '.lead.instance == "'"$(iid a)"'" and .updated_by == "alice" and .record == 2' "$T/g1.json" >/dev/null && ok "the lead's instance is the instance file's id, the record says record 2" || no "SPEC lead instance: $(cat "$T/g1.json") $(iid a)"
OWN s key init >/dev/null 2>&1; KL=$(grep -m1 'namespaces="qargi-marshal"' "$T/o" | sed 's/^[[:space:]]*//')
OWN s signers add --line "$KL" >/dev/null 2>&1; OWN s enable --integrity strict >/dev/null 2>&1; XE s marshal claim g2 --as sam --goal signed >/dev/null 2>&1
orec refs/qargi/r2/features/g2 > "$T/g2.json"
{ [ -n "$(jq -r .signer "$T/g2.json")" ] && [ -z "$(leaks "$T/g2.json")" ] && [ "$(jq -r .signer "$T/g2.json")" = "qargi-$(iid s | cut -c1-16)" ]; } && ok "strict: the signed record holds no user and no host either, and its signer is qargi- and the first 16 characters of the instance id" || no "SPEC signed record without names: $(cat "$T/g2.json") $(iid s)"

# strict integrity: a read about one feature warns about the old refs only when that feature is among them (b is, z is not); the count is the full one either way
OLDWARN='ignoring 6 records of the shape before 0.3.11 on origin'
XE s marshal status b; rc=$?
{ [ $rc = 0 ] && [ "$(grep -c "^qargi: warning: $OLDWARN" "$T/e")" = 1 ]; } && ok "strict: a read about b (an old ref) warns once about the 6 old refs" || no "SPEC strict warns for b (rc=$rc): $(out)"
XE s marshal status z; rc=$?
{ [ $rc = 0 ] && ! grep -q "$OLDWARN" "$T/e"; } && ok "strict: a read about z (no old ref) does not warn about them" || no "SPEC strict is silent for z (rc=$rc): $(out)"
XE s marshal check z --json; rc=$?
{ [ $rc = 0 ] && jq -e '.integrity == "strict" and .old_records == 6' "$T/o" >/dev/null; } && ok "strict: check z --json carries the full count (6) although z is not among the old refs" || no "SPEC strict old_records for check z (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/e")"
XE s marshal status b --json; rc=$?
{ [ $rc = 0 ] && jq -e '.integrity == "strict" and .old_records == 6' "$T/o" >/dev/null && [ ! -s "$T/e" ]; } && ok "strict: status b --json carries the full count (6) and prints no warning line" || no "SPEC strict old_records for status b (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/e")"

# ============================================================ (4) a record of this shape that breaks its rules is bad; a record without a work tree key is not
plant refs/qargi/r2/features/x1 "$(new_rec x1 mallory | jq -c 'del(.lead.instance)')"
plant refs/qargi/r2/features/x2 "$(new_rec x2 mallory | jq -c '.lead.user = "u" | .lead.host = "h"')"
plant refs/qargi/r2/features/x3 "$(new_rec x3 mallory | jq -c 'del(.record)')"
plant refs/qargi/r2/features/x4 "$(new_rec x4 trudy | jq -c 'del(.lead.worktree)')"
XE a marshal status --all --json; rc=$?
{ [ $rc = 0 ] && jq -e '([.features[] | select(.feature == "x1" or .feature == "x2" or .feature == "x3")] | length == 3 and all(.lead == null and .status == "unled")) and ([.features[] | select(.feature == "x4")] | length == 1 and (.[0].lead | has("worktree") | not) and .[0].lead.id == "trudy")' "$T/o" >/dev/null; } \
  && grep -q "ignoring refs/qargi/r2/features/x1 on the remote: its lead names no valid instance" "$T/e" && grep -q "ignoring refs/qargi/r2/features/x2 on the remote: its lead names a user or a host" "$T/e" && grep -q "ignoring refs/qargi/r2/features/x3 on the remote" "$T/e" \
  && ok "an r2 record with no lead.instance, with lead.user and host, or with no record key is ignored with a warning (its feature reads unled); one without worktree is a row with no worktree" || no "SPEC bad r2 records (rc=$rc): $(head -c 600 "$T/o") $(cat "$T/e")"
XE a marshal claim x1 --as alice >/dev/null 2>&1; rc=$?
[ $rc = 1 ] && ok "a claim over a ref that holds no valid record is refused" || no "SPEC claim over a bad ref (rc=$rc): $(out)"
for v in x1 x2 x3 x4; do OG update-ref -d "refs/qargi/r2/features/$v"; done

# ============================================================ (5) provisional claims of the shape before are dropped, never pushed
printf '%s\n' "$(old_rec pr1 alice | jq -c '. + {state: "provisional", done_seen: null}')" > "$(S a)/features/app-pr1.json"
XE a marshal enable; tk=$(tokof)
grep -q "provisional claim file(s) made before 0.3.11 (never pushed): pr1" "$T/o" && ok "the plan of enable lists the old provisional claim files" || no "SPEC plan lists provisional: $(out)"
XE a marshal enable --plan "$tk" --approved "$WORDS"
{ [ ! -e "$(S a)/features/app-pr1.json" ] && grep -q "dropped the provisional claim of pr1 made before 0.3.11" "$T/o"; } && ok "an applied enable removes it and says so" || no "SPEC enable drops provisional: $(ls "$(S a)/features") $(out)"
printf '%s\n' "$(old_rec pr2 alice | jq -c '. + {state: "provisional", done_seen: null}')" > "$(S a)/features/app-pr2.json"
P0=$(npush); XE a marshal set pr2 --as alice --goal x >/dev/null 2>&1
{ [ ! -e "$(S a)/features/app-pr2.json" ] && [ "$(oref refs/qargi/r2/features/pr2)" = none ] && [ "$(npush)" = "$P0" ] && grep -q "provisional claim of pr2 was made before 0.3.11 and was dropped, not pushed" "$T/e"; } && ok "one put back by hand is dropped by the next verb on it: nothing is pushed or adopted" || no "SPEC old provisional dropped (pushes $P0 -> $(npush)): $(ls "$(S a)/features") $(out)"

# a provisional file of record 2 whose lead has a user and a host (a hand edit; a 0.3.10 binary cannot make one) is of the shape before as well: never pushed, dropped
printf '%s\n' "$(new_rec pr1 alice | jq -c '.lead += {user: "u", host: "h"} | . + {state: "provisional", done_seen: null}')" > "$(S a)/features/app-pr1.json"
XE a marshal enable; grep -q "provisional claim file(s) made before 0.3.11 (never pushed): pr1" "$T/o" && ok "the plan of enable lists a provisional file of record 2 with a user and a host in its lead" || no "SPEC plan lists provisional with user/host: $(out)"
P0=$(npush); XE a marshal set pr1 --as alice --goal x >/dev/null 2>&1
{ [ ! -e "$(S a)/features/app-pr1.json" ] && [ "$(oref refs/qargi/r2/features/pr1)" = none ] && [ "$(npush)" = "$P0" ] && grep -q "provisional claim of pr1 was made before 0.3.11 and was dropped, not pushed" "$T/e"; } && ok "that file is dropped by the next verb on it like an old one: nothing is pushed" || no "SPEC provisional with user/host (pushes $P0 -> $(npush)): $(ls "$(S a)/features") origin $(oref refs/qargi/r2/features/pr1) $(out)"

# ============================================================ (6) the local backend: old files are not rows, a claim replaces one
mkdir -p "$(S l)/features"
OWN l disable >/dev/null 2>&1
jq -nc '{purpose:"legacy", started:"2026-01-01T00:00:00Z", feature:"lb1", project:"app", status:"active", rev:4, lead:{id:"zed", user:"u", host:"h", since:"2026-01-01T00:00:00Z"}, renewed_at:"2026-01-01T00:00:00Z"}' > "$(S l)/features/app-lb1.json"
jq -nc '{feature:"lb2", project:"app", status:"finished", rev:2, lead:null}' > "$(S l)/features/app-lb2.json"
git -C "$T/m/l/app" branch -D feature/lb2 >/dev/null 2>&1      # a finished feature has no branch
XE l marshal status --all --history --brief; rc=$?
{ [ $rc = 0 ] && ! grep -Eq '^lb2 ' "$T/o" && grep -Eq '^lb1 +lead=none +unled' "$T/o" && grep -q "^qargi: warning: ignoring 2 local records of the shape before 0.3.11 (lb1, lb2); remove them yourself: rm " "$T/e"; } && ok "local: an old open file is no lead and an old finished file is not in --history; one warning names both" || no "SPEC old local files (rc=$rc): $(out)"
XE l marshal status --all --history --json; rc=$?
{ [ $rc = 0 ] && valid qargi-marshal-status && jq -e '.old_records == 2 and ([.features[] | select(.lead != null)] | length == 0) and ([.features[].feature] | index("lb2") == null)' "$T/o" >/dev/null && [ ! -s "$T/e" ]; } && ok "local: status --json has old_records 2 and no stderr line" || no "SPEC local old json (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/e")"
XE l marshal claim lb1 --as carol --goal fresh; rc=$?
{ [ $rc = 0 ] && jq -e '.record == 2 and .rev == 1 and .purpose == "" and .lead.id == "carol" and (.lead | has("user") | not)' "$(S l)/features/app-lb1.json" >/dev/null; } && ok "local: a claim replaces the old open file, nothing carried over (rev 1, no purpose)" || no "SPEC claim over an old local file (rc=$rc): $(cat "$(S l)/features/app-lb1.json") $(out)"
XE l marshal status --all --history --json; jq -e '.old_records == 1' "$T/o" >/dev/null && ok "and the count is one now" || no "old_records after the claim: $(head -c 300 "$T/o")"
jq -nc '{purpose:"was mine", started:"2026-01-01T00:00:00Z"}' > "$(S l)/features/app-lb3.json"
XE l feature list; { grep -q "feature/lb3: .*no purpose recorded" "$T/o" && ! grep -q "was mine" "$T/o"; } && ok "feature list: the purpose of a local file of the old shape is not shown (no purpose recorded)" || no "SPEC feature list of an old file: $(out)"
XE l marshal claim lb3 --as carol --goal g >/dev/null 2>&1; jq '.purpose = "kept"' "$(S l)/features/app-lb3.json" > "$T/lb3.json" && cp "$T/lb3.json" "$(S l)/features/app-lb3.json"
XE l feature list; grep -q "feature/lb3: .*kept" "$T/o" && ok "feature list: the purpose of a record of this shape is shown" || no "SPEC feature list of a record of this shape: $(out)"
# a 0.3.10 binary on the same state keeps "record": 2 when it rewrites a file, and writes a lead of its own shape (user, host, no instance)
git -C "$T/m/l/app" branch feature/lb4 develop
jq -nc '{record:2, purpose:"", feature:"lb4", project:"app", status:"active", rev:3, renewed_at:"2026-01-01T00:00:00Z", lead:{id:"bob", user:"u", host:"h", since:"2026-01-01T00:00:00Z", worktree:"/w"}}' > "$(S l)/features/app-lb4.json"
XE l marshal status --all --history --json; rc=$?
{ [ $rc = 0 ] && valid qargi-marshal-status && jq -e '.old_records == 2 and ([.features[] | select(.feature == "lb4")] | all(.lead == null and .status == "unled" and .rev == 0))' "$T/o" >/dev/null && [ ! -s "$T/e" ]; } && ok "local: a file of record 2 whose lead has a user and a host and no instance is of the old shape: status --json is valid, old_records counts it, its feature is unled" || no "SPEC local r2 file of an old lead (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/v" "$T/e")"
XE l marshal check lb4 --json; rc=$?
{ [ $rc = 0 ] && valid qargi-marshal-check && jq -e '.answer == "free" and .lead == null and .old_records == 2' "$T/o" >/dev/null; } && ok "local: check of it is free, valid, and counts it" || no "SPEC local r2 file of an old lead, check (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/v" "$T/e")"
jq -nc '{record:2, purpose:"", feature:"lb4", project:"app", status:"active", rev:3, renewed_at:"2026-01-01T00:00:00Z", lead:{id:"bob", instance:"i-1", user:"u", since:"2026-01-01T00:00:00Z"}}' > "$(S l)/features/app-lb4.json"
XE l marshal status --all --history --json; rc=$?
{ [ $rc = 0 ] && valid qargi-marshal-status && jq -e '.old_records == 2 and ([.features[] | select(.feature == "lb4")] | all(.lead == null and .status == "unled" and .rev == 0))' "$T/o" >/dev/null; } && ok "local: a lead with an instance and also a user is of the old shape too" || no "SPEC local r2 file with a user (rc=$rc): $(head -c 300 "$T/o") $(cat "$T/v" "$T/e")"
rm -f "$(S l)/features/app-lb4.json"
OWN l enable >/dev/null 2>&1

# ============================================================ (7) the lead has a work tree key, salted per instance; the same lead id on two instances is two leads
XE a marshal claim g3 --as alice --goal w >/dev/null 2>&1; XE a marshal claim g3 --as alice >/dev/null 2>&1
XE a marshal release g3 --as alice --note n >/dev/null 2>&1; XE b marshal take g3 --as bob >/dev/null 2>&1
jq -e '.lead.worktree | test("^[0-9a-f]{16}$")' <(orec refs/qargi/r2/features/g3) >/dev/null && ok "take: the new lead has a work tree key" || no "SPEC take worktree: $(orec refs/qargi/r2/features/g3)"
XE a marshal claim g4 --as alice --goal w >/dev/null 2>&1; w4a=$(orec refs/qargi/r2/features/g4 | jq -r .lead.worktree)
XE a marshal claim g5 --as alice --goal w >/dev/null 2>&1; w5a=$(orec refs/qargi/r2/features/g5 | jq -r .lead.worktree)
[ "$w4a" = "$w5a" ] && ok "claim: one instance gives one work tree key for one path" || no "SPEC worktree key is stable: $w4a $w5a"
mkdir -p "$T/s2"; env HOME="$T/m/a/home" QARGI_CONF="$T/m/a/c" QARGI_STATE="$T/s2" "$DA" marshal claim g6 --as alice --goal w >"$T/o" 2>"$T/e"; rc=$?
w6=$(jq -r '.lead.worktree // empty' "$T/s2/features/app-g6.json" 2>/dev/null)
{ [ $rc = 0 ] && [ -n "$w6" ] && [ "$w6" != "$w4a" ] && [ "$(jq -r .lead.instance "$T/s2/features/app-g6.json")" != "$(iid a)" ]; } && ok "the work tree key of one path differs between two instances (a second state, the same directory)" || no "SPEC worktree is salted per instance (rc=$rc): $w4a vs $w6: $(out)"
XE b marshal claim g1 --as alice; rc=$?
{ [ $rc = 1 ] && grep -q "is led by alice" "$T/e" && grep -q "instance $(iid a | cut -c1-12)" "$T/e"; } && ok "the same lead id on another instance is another lead: the claim is refused naming the lead's short instance" || no "SPEC same QARGI_LEAD on two instances (rc=$rc): $(out)"
XE b QARGI_LEAD=alice marshal check g1; rc=$?
[ $rc = 1 ] && ok "check as the same lead id on another instance: held by someone else" || no "SPEC check same id other instance (rc=$rc): $(out)"
XE b QARGI_LEAD=alice marshal renew g1; rc=$?
[ $rc = 1 ] && ok "renew as the same lead id on another instance is refused" || no "SPEC renew other instance (rc=$rc): $(out)"

# a member run with QARGI_INSTANCE set claims and renews nothing
mkdir -p "$T/run/work"; : > "$T/run/ability"; : > "$T/run/refs.before"
P0=$(npush); O0=$(OG for-each-ref refs/qargi | md5sum)
(cd "$T/run/work" && XE a QARGI_INSTANCE=0123456789abcdef0123456789abcdef marshal claim g1 --as alice; echo $? > "$T/rc1"; XE a QARGI_INSTANCE=0123456789abcdef0123456789abcdef marshal renew g1 --as alice; echo $? > "$T/rc2")
{ [ "$(cat "$T/rc1")" = 2 ] && [ "$(cat "$T/rc2")" = 2 ] && [ "$(npush)" = "$P0" ] && [ "$(OG for-each-ref refs/qargi | md5sum)" = "$O0" ]; } && ok "a member run with QARGI_INSTANCE set: claim and renew exit 2 and push nothing" || no "SPEC member run (rc $(cat "$T/rc1") $(cat "$T/rc2"), pushes $P0 -> $(npush))"

# ============================================================ (8) the bind word, the instance in the documents, a moved state
XE a marshal status --all --json; jq -e '.instance_state == "ok" and .instance_bind == "machine" and .instance == "'"$(iid a)"'"' "$T/o" >/dev/null && ok "status --json: instance, instance_state ok and instance_bind machine on a host with a machine id" || no "SPEC instance fields: $(jq -c '[.instance,.instance_state,.instance_bind]' "$T/o")"
XE a marshal check g1 --json --as alice; jq -e '.instance_bind == "machine" and .instance_state == "ok" and .answer == "yours"' "$T/o" >/dev/null && ok "check --json: the same" || no "SPEC check instance fields: $(head -c 300 "$T/o")"
mach n; OWN n enable >/dev/null 2>&1; XE n marshal status >/dev/null 2>&1; rm -f "$(INST n)"
XE n marshal status --all --json --no-write; jq -e '.instance == null and .instance_state == "none" and .instance_bind == null' "$T/o" >/dev/null && ok "with no instance file: instance null, instance_state none, instance_bind null" || no "SPEC none state: $(out)"
XE n marshal check e --json --no-write; jq -e '.instance == null and .instance_state == "none" and .instance_bind == null and .answer != "yours"' "$T/o" >/dev/null && ok "check --json: the same, and nothing is yours" || no "SPEC none state check: $(out)"
# the bind word none: a driver that empties the fingerprint files before the store's main (a state made with a machine bind reads moved there, so the state is fresh)
cat > "$T/drv.py" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import marshal_store as M
M.instance_mod().FINGERPRINT_FILES = ()
sys.exit(M.main(sys.argv[2:]))
PY
mkdir -p "$T/ns/features"; cp -a "$T/m/a/c" "$T/ns/c"
DRV() { (cd "$T/m/a/app" && python3 -I "$T/drv.py" "$TOOL/lib" "$@" --state "$T/ns" --project app --repo "$T/m/a/app" --conf "$T/ns/c" >"$T/o" 2>"$T/e"); }
DRV claim hb1 --as alice --goal g --backend local; rc=$?
DRV status --json --backend local
jq -e '.instance_bind == "none" and .instance_state == "ok" and (.instance | test("^[0-9a-f]{32}$"))' "$T/o" >/dev/null && ok "a state made where no machine fingerprint was found: instance_bind none, and ok does not mean checked" || no "SPEC instance_bind none (rc=$rc): $(out)"
DRV check hb2 --json --backend local; jq -e '.instance_bind == "none"' "$T/o" >/dev/null && ok "check --json: the same" || no "SPEC check instance_bind none: $(out)"
# a moved state: a copy of a machine's state whose bind was made for another machine
cp -a "$T/m/a/s" "$T/s.moved"; jq '.bind = "0123456789abcdef"' "$T/s.moved/marshal/instance.json" > "$T/inst.tmp" && cp "$T/inst.tmp" "$T/s.moved/marshal/instance.json"
MV() { local v=$1; shift; (cd "$T/m/a/app" && env HOME="$T/m/a/home" QARGI_CONF="$T/m/a/c" QARGI_STATE="$T/s.moved" "$DA" marshal "$v" "$@" >"$T/o" 2>"$T/e"); }
MV claim mv1 --as alice --goal g; RC=$?
{ [ $RC = 1 ] && grep -q "this qargi state was made on another machine (or another OS user)" "$T/e" && [ "$(oref refs/qargi/r2/features/mv1)" = none ]; } && ok "moved state: a claim refuses (exit 1) and writes nothing" || no "SPEC marshal-instance-moved at a claim (rc=$RC): $(out)"
MV status --all --json; rc=$?
{ [ $rc = 0 ] && jq -e '.instance == null and .instance_state == "moved" and ([.features[] | select(.lead != null)] | length) >= 1' "$T/o" >/dev/null && grep -q "another machine" "$T/e"; } && ok "moved state: status succeeds with the warning, and its document says instance null and instance_state moved" || no "SPEC moved status (rc=$rc): $(out)"
MV check g1 --json --as alice; rc=$?
{ [ $rc = 1 ] || [ $rc = 0 ]; } && ! jq -e '.answer == "yours"' "$T/o" >/dev/null 2>&1 && ok "moved state: nothing is yours, not even the lead id of the original machine" || no "SPEC moved check (rc=$rc): $(out)"
MV check g1 --as alice; { [ $? = 1 ] && grep -q "is led by alice" "$T/e"; } && ok "moved state: check as the original lead id is a refusal (held), not yours" || no "SPEC moved text check: $(out)"
MV check g1 --json; rc=$?
{ [ $rc = 0 ] || [ $rc = 1 ]; } && grep -q "anonymous identity (none: this qargi state moved" "$T/e" && ! grep -q "no instance id yet" "$T/e" && ok "moved state: the anonymous warning says the state moved, not that it has no instance id" || no "SPEC moved anonymous warning (rc=$rc): $(out)"
mkdir -p "$T/s.moved/marshal"; cp "$T/s.moved/marshal/instance.json" "$T/inst.moved"
XE a marshal status g1 >/dev/null 2>&1
# an applied enable in a moved state refuses and leaves everything as it was
cp -a "$T/s.moved" "$T/s.moved2"; refs_before=$(git -C "$T/m/a/app" for-each-ref refs/qargi | md5sum); sw_before=$(md5sum < "$T/s.moved2/marshal/app.enabled"); st_before=$(md5sum < "$T/s.moved2/marshal/app.remote")
MV enable; tk=$(tokof); RC=0
[ -z "$tk" ] && ok "enable in a moved state: even the plan refuses" || no "SPEC enable plan in a moved state: $(out)"
MV enable --plan 000000000000 --approved "$WORDS"; RC=$?
{ [ $RC = 1 ] && [ "$(git -C "$T/m/a/app" for-each-ref refs/qargi | md5sum)" = "$refs_before" ] && [ "$(md5sum < "$T/s.moved/marshal/app.enabled")" = "$sw_before" ] && [ "$(md5sum < "$T/s.moved/marshal/app.remote")" = "$st_before" ] && cmp -s "$T/s.moved/marshal/instance.json" "$T/inst.moved"; } && ok "enable in a moved state refuses (exit 1) and leaves the refs, the switch, the stamp and the instance file byte for byte" || no "SPEC enable in a moved state (rc=$RC): $(out)"
rm -rf "$T/s.moved" "$T/s.moved2"

# ============================================================ (9) integrity strict: an r2 record at rev 1 is accepted whatever the old mark file holds
mkdir -p "$(S s)/features"; printf '{"g2": [9, "%s"]}\n' "$(oref refs/qargi/r2/features/g2)" > "$(S s)/features/.accepted-app.json"
XE s marshal status g2; rc=$?
{ [ $rc = 0 ] && ! grep -q "rollback" "$T/e" && grep -q sam "$T/o"; } && ok "strict: the old .accepted-app.json (g2 at rev 9) is never read: the r2 record at rev 1 is accepted" || no "SPEC old marks are not read (rc=$rc): $(out)"

# ============================================================ (10) an anonymous finish of an unled feature makes the instance file and writes updated_by
mach p; OWN p enable >/dev/null 2>&1; XE p marshal status >/dev/null 2>&1; rm -f "$(INST p)"
XE p marshal finish fin1; rc=$?
{ [ $rc = 0 ] && [ -f "$(INST p)" ] && [ "$(orec refs/qargi/r2/done/fin1 | jq -r .updated_by)" = "$(iid p)" ]; } && ok "refs: an anonymous finish of an unled feature makes the instance file and writes updated_by = its id" || no "SPEC anonymous finish on refs (rc=$rc): $(orec refs/qargi/r2/done/fin1) $(out)"
mach q; mkdir -p "$(S q)/features"
XE q marshal finish fin1; rc=$?
{ [ $rc = 0 ] && [ -f "$(INST q)" ] && [ "$(jq -r .updated_by "$(S q)/features/app-fin1.json")" = "$(iid q)" ]; } && ok "local: the same, on the local backend" || no "SPEC anonymous finish on local (rc=$rc): $(cat "$(S q)/features/app-fin1.json" 2>&1) $(out)"

# ============================================================ (11) mixed versions: a machine on 0.3.10 does not see a record of this release, and 0.3.11 only warns about the one it leaves
if git rev-parse -q --verify 0.3.10 >/dev/null 2>&1 && mkdir -p "$T/old" && git archive 0.3.10 bin lib | tar -x -C "$T/old"; then
  mach o
  XO() { local m=$1; shift; (cd "$T/m/$m/app" && env HOME="$T/m/$m/home" QARGI_CONF="$T/m/$m/c" QARGI_STATE="$T/m/$m/s" "$T/old/bin/qargi" "$@" >"$T/o" 2>"$T/e"); }
  XO o marshal enable; otk=$(tokof)
  XO o marshal enable --plan "$otk" --approved "$WORDS"
  XE a marshal claim aa --as alice --goal "new"; rc=$?
  XO o marshal status --all --brief; ost=$?
  ! grep -q '^aa .*lead=alice' "$T/o"; osn=$?
  XO o marshal check aa --as olga; ock=$?
  { [ $rc = 0 ] && [ "$ost" = 0 ] && [ "$osn" = 0 ] && [ "$ock" = 0 ] && grep -qx free "$T/o"; } && ok "mixed: after a 0.3.11 claim of aa, the 0.3.10 status does not show its lead and its check answers free" || no "SPEC old binary after a new claim (rc=$rc $ost $ock): $(out)"
  XO o marshal claim aa --as olga --goal old; orc=$?
  { [ $orc = 0 ] && [ "$(oref refs/qargi/features/aa)" != none ] && [ "$(orec refs/qargi/r2/features/aa | jq -r .lead.id)" = alice ]; } && ok "mixed: the 0.3.10 claim writes the old ref and leaves the r2 record as it was" || no "SPEC old claim (rc=$orc): $(out) old $(oref refs/qargi/features/aa)"
  XE a marshal check aa --as alice; rc=$?
  { [ $rc = 0 ] && grep -qx yours "$T/o" && grep -q "ignoring [0-9]* records of the shape before 0.3.11" "$T/e" && grep -qE "refs/qargi/features/: .*aa" "$T/e"; } && ok "mixed: 0.3.11 then warns naming aa and still answers yours" || no "SPEC new check after an old claim (rc=$rc): $(out)"
else
  echo "skipped: no tag 0.3.10"
fi

echo
[ $fail = 0 ] && echo "marshal shape: all ok" || echo "marshal shape: FAILURES"
exit $fail
