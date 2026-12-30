#!/usr/bin/env bash
# A join of two (lib/feature.sh join_*): two reviewed features merged into a join feature by `qargi feature merge JOIN feature/A` share one whole-suite run, one
# finish and one approval, and never more than two. Merge and finish refuse a member another lead holds, and a third feature (join-too-many); finish refuses
# while a run of a member is open (feature-runs-open) or a member moved since it was merged (join-member-moved), lists each member and its head under the plan
# token, and after the merge lands a member only when develop holds its head and it is the head of the plan: a member that moved before a cut-off finish was
# completed, to a head develop holds or not, is kept and named.
# A member that is a join itself, and the work of another feature that reaches the join another way (a task branch based on it, a merge with another subject),
# are refused at merge and finish (join-other-feature). A join with work of its own before its first member merge counts as one feature itself and takes
# one member only (join-too-many); a task merged after a member, and a sync with develop, count for nothing. status and list show the members. A plain feature that merged only task branches prints, records and keeps in the history what the tree before the join did
# (tests/fixtures/join-plain.golden). Offline: a bare repository is the origin. Scratch homes only.
# Run: tests/test_join.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; ROOT=$PWD
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/bin"
# PUSH_MODE=lie: the atomic push of finish reaches origin and git exits 1 (the answer was lost), so the finish is cut off after its push
REALGIT=$(command -v git); export REALGIT
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
case " $* " in *" push --porcelain --no-progress --atomic "*) [ "${PUSH_MODE:-}" != lie ] || { "$REALGIT" "$@"; exit 1; };; esac
exec "$REALGIT" "$@"
S
chmod +x "$T/bin/git"; export PATH=$T/bin:$PATH
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
P=$T/c/projects/app.json
$DA project template app | jq --arg p "$R" '.repo.url = "https://github.com/acme/app" | .repo.path = $p | .test_command = "true"' > "$P"
cd "$T" || exit 1   # outside any run directory: a verb run from below a member's run is a member run
F="$DA feature"
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
contract() { grep -m1 '^qargi-refusal/1 ' "$T/e"; }
tip() { git -C "$R" rev-parse -q --verify "$1" 2>/dev/null || echo none; }
commit_on() { # BRANCH FILE: one commit on BRANCH, made in a temporary worktree
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; echo "$2" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "add $2"; git -C "$R" worktree remove --force "$w"
}
task() { git -C "$R" branch "agent/$1" develop; commit_on "agent/$1" "$1.txt"; task_pass "$R" "agent/$1"; }
feat() { $F start "$1" >/dev/null 2>&1; task "$2"; $F merge "$1" "agent/$2" >/dev/null 2>&1; }   # NAME TASK: a feature with one task merged
mrec() { printf '%s' "$T/s/features/app-$1.json"; }   # the marshal's local record of a feature
HF=$T/s/history/app.jsonl

# --- 1. a plain feature that merged only task branches: plan, records and history as the tree before the join wrote them, byte for byte (normalised)
# JOIN_GOLDEN_WRITE=FILE JOIN_GOLDEN_ONLY=1 writes the file from the tree under test: only a deliberate change of what a plain feature prints may do that.
plainscen() {
  say() { echo "### $*"; "$DA" "$@" 2>&1; echo "rc=$?"; }
  feat plain p1
  say feature status plain; say feature list; say feature verify plain; say feature finish plain --without-review
  local t; t=$($F finish --without-review plain 2>/dev/null | tok)
  echo "### plan record"; jq -S 'del(.created, .expires)' "$T/s/plans/$t.json"
  say feature finish plain --without-review --plan "$t" --approved "go ahead"
  echo "### records"; jq -S 'del(.at, .seconds)' "$T/s/releases/app-feature_plain.json" "$T/s/releases/app-develop.json"
  echo "### history"; jq -cS 'del(.id, .started, .ended, .seconds, .load_start, .load_end, .log)' "$HF"
  echo "### marshal"; jq -S '{status, lead}' "$(mrec plain)"
  echo "### audit"; jq -c '{verb, detail, approved}' "$T/s/audit.log"
  echo "### journal"; jq -cS 'del(.at, .ts, .time, .by, .epoch)' "$T/s/ref-journal.jsonl"
  echo "### state"; (cd "$T/s" && find . -mindepth 1 -maxdepth 2 | sort | grep -v -e '^./marshal' -e '^./locks' -e '^./leases' -e '^./plans/')
}
plainnorm() { sed -e "s#$T#TMP#g" -e 's/[0-9]\{8\}T[0-9]\{6\}Z/AT/g' -e 's/ seconds [0-9][0-9]* / seconds N /g' -e 's/qargi [0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*/qargi VERSION/g' \
  -e 's/renewed [0-9][0-9]* min ago/renewed N min ago/g' -e 's/[0-9a-f]\{7,64\}/SHA/g' -e 's/ran [0-9TZ:-]*/ran AT/g' -e 's/took [0-9][0-9]*s/took Ns/g' -e 's/([0-9][0-9]*s)/(Ns)/g' \
  -e 's/[0-9]\{4\}-[0-9][0-9]-[0-9][0-9][T ][0-9][0-9]:[0-9][0-9]\(:[0-9][0-9]\)\{0,1\}\(\.[0-9]*\)\{0,1\}Z\{0,1\}/AT/g'; }
cp -a "$T/s" "$T/s0"; cp -a "$R" "$T/r0"; cp -a "$O" "$T/o0"
restore() { rm -rf "$T/s" "$R" "$O"; cp -a "$T/s0" "$T/s"; cp -a "$T/r0" "$R"; cp -a "$T/o0" "$O"; }
if [ -n "${JOIN_GOLDEN_WRITE:-}" ]; then plainscen 2>&1 | plainnorm > "$JOIN_GOLDEN_WRITE"; [ -z "${JOIN_GOLDEN_ONLY:-}" ] || exit 0; restore; fi
plainscen 2>&1 | plainnorm > "$T/plain.a"
if diff -u "$ROOT/tests/fixtures/join-plain.golden" "$T/plain.a" > "$T/plain.diff"; then ok "a plain feature: plan text, plan record, records, history, marshal and audit lines as before the join"
else no "a plain feature differs from the golden: $(cat "$T/plain.diff")"; fi
restore

# --- 2. merge: two features make a join; the merge says so, and status and list show the members
feat fa ta; feat fb tb; $F start jn >/dev/null 2>&1
run $F merge jn feature/fa
{ [ "$rc" = 0 ] && saw '^feature/jn is a join of feature/fa: one whole-suite run and one finish cover them; feature finish jn lands feature/fa when develop holds its head \(its branch deleted, its lease released\)$'; } \
  && ok "a feature merged into a feature makes a join, and the merge says what the finish will do with it" || no "merge fa: rc=$rc $(out)"
run $F merge jn feature/fb
{ [ "$rc" = 0 ] && saw '^feature/jn is a join of feature/fa, feature/fb: ' && ! saw 'also changes'; } && ok "a second feature joins it, and the join and its member are no overlap" || no "merge fb: rc=$rc $(out)"
ha=$(tip feature/fa) hb=$(tip feature/fb)
run $F status jn
{ [ "$rc" = 0 ] && saw '^join of 2 feature\(s\): one whole-suite run and one finish cover them; finish lands a member when develop holds its head$' \
    && saw "^  member: feature/fa at ${ha:0:7}, inside the join$" && saw "^  member: feature/fb at ${hb:0:7}, inside the join$"; } \
  && ok "status shows the join and each member with its head" || no "status: rc=$rc $(out)"
run $F list
{ saw '^feature/jn: .*\[lead lead-one\] \[join of feature/fa, feature/fb\]$' && saw '^feature/fa: ' && ! saw '^feature/fa: .*\[join of'; } \
    && ! saw "^overlap feature/fa / feature/jn" && ok "list shows the members of the join, and no overlap of a join with its member" || no "list: $(out)"

# --- 3. a third feature is refused, at merge and at finish
feat fc tc; j0=$(tip feature/jn)
run $F merge jn feature/fc
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-too-many","exit":1,"verb":"feature merge"' && contract | grep -q 'count=3"' \
    && saw '^qargi: refused \[join-too-many\] feature merge: feature/jn would join 3 features, and a join takes two at most; nothing was changed$' \
    && saw '^  more: feature/jn joins feature/fa feature/fb feature/fc; nothing was changed$' && [ "$(tip feature/jn)" = "$j0" ]; } \
  && ok "merge refuses a third feature (join-too-many), and the join does not move" || no "third at merge: rc=$rc $(out)"
$F start nest >/dev/null 2>&1; $F merge nest feature/fc >/dev/null 2>&1
run $F merge jn feature/nest
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-too-many"' && contract | grep -q 'count=4"' && saw 'feature/nest \(of feature/fc\)' && [ "$(tip feature/jn)" = "$j0" ]; } \
  && ok "a join merged into a join counts its members too" || no "nested: rc=$rc $(out)"
# a third merged with git, past feature merge: finish and verify refuse it
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/jn; git -C "$w" merge -q --no-ff -m "Merge branch 'feature/fc' into feature/jn" feature/fc; git -C "$R" worktree remove --force "$w"
run $F finish --without-review jn
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-too-many","exit":1,"verb":"feature finish"' && ! saw '^plan token:'; } \
  && ok "finish refuses a join that holds three features" || no "third at finish: rc=$rc $(out)"
run $F verify jn
{ [ "$rc" = 1 ] && contract | grep -q '"code":"verify-not-finishable"' && contract | grep -q 'checks=join-too-many"' && saw '^  join-too-many: feature/jn joins 3 features, two at most; '; } \
  && ok "and verify refuses it before the run, as finish would (verify-not-finishable)" || no "third at verify: rc=$rc $(out)"
git -C "$R" update-ref refs/heads/feature/jn "$j0"

# --- 4. a member another lead holds is refused, at merge and at finish
QARGI_LEAD=lead-two $F start fd >/dev/null 2>&1; task td; QARGI_LEAD=lead-two $F merge fd agent/td >/dev/null 2>&1
$F start jo >/dev/null 2>&1; jo0=$(tip feature/jo)
run $F merge jo feature/fd
{ [ "$rc" = 1 ] && saw 'lead-two' && [ "$(tip feature/jo)" = "$jo0" ]; } && ok "merge refuses a member another lead holds, and the join does not move" || no "other lead at merge: rc=$rc $(out)"
$F verify jn >/dev/null 2>&1
"$DA" marshal release fb --as lead-one --note n >/dev/null 2>&1; "$DA" marshal claim fb --as lead-two >/dev/null 2>&1
run $F finish --without-review jn
{ [ "$rc" = 1 ] && saw 'lead-two' && ! saw '^plan token:'; } && ok "finish refuses a join whose member another lead holds now" || no "other lead at finish: rc=$rc $(out)"
"$DA" marshal release fb --as lead-two --note n >/dev/null 2>&1; "$DA" marshal claim fb --as lead-one >/dev/null 2>&1

# --- 5. an open run of a member refuses finish, and verify before its run
jq '.models = {provider: {local: "claude-code", cloud: "claude-platform"}}' "$P" > "$P.new" && mv "$P.new" "$P"
export QARGI_RUN_TMP=$T/shm; mkdir -p "$QARGI_RUN_TMP" "$T/scr"
prepared=$("$DA" local prepare --done true --repo "$R" --base feature/fa --slug fa-task --scratch "$(readlink -f "$T/scr")" 2>/dev/null); orun=$(awk '/^$/ {exit} /^RUN=/ {print substr($0, 5); exit}' <<<"$prepared")
run $F finish --without-review jn
{ [ -n "$orun" ] && [ "$rc" = 1 ] && contract | grep -q '"code":"feature-runs-open","exit":1,"verb":"feature finish"' \
    && saw '^  more: feature fa, a member of the join jn, has 1 open run\(s\); finish the join when they are taken in or dropped:$' && saw "^  $orun \(.* fa-task\): " && ! saw '^plan token:'; } \
  && ok "finish refuses while a run of a member is open, and names the member and the run" || no "member run at finish: rc=$rc run=$orun $(out)"
run $F verify jn
{ [ "$rc" = 1 ] && contract | grep -q 'checks=feature-runs-open"' && saw '^  feature-runs-open: 1 run\(s\) of the member feature/fa are open; clear it: '; } \
  && ok "verify refuses it before the run (verify-not-finishable)" || no "member run at verify: rc=$rc $(out)"
"$DA" local clean "$orun" --discard >/dev/null 2>&1

# --- 6. a member that moved since it was merged refuses finish and verify; the plan lists each member and its head under the token
commit_on feature/fa late.txt
run $F finish --without-review jn
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-member-moved","exit":1,"verb":"feature finish"' \
    && saw "^qargi: refused \[join-member-moved\] feature finish: the member feature/fa of feature/jn is at $(tip feature/fa | cut -c1-12), which the join does not hold; nothing was changed$" && ! saw '^plan token:'; } \
  && ok "finish refuses a member that moved since it was merged (join-member-moved)" || no "moved at finish: rc=$rc $(out)"
run $F verify jn
{ [ "$rc" = 1 ] && contract | grep -q 'checks=join-member-moved"' && saw '^  join-member-moved: feature/fa is at [0-9a-f]{12}, which the join does not hold \(it moved after it was merged\); clear it: qargi feature merge jn feature/fa$'; } \
  && ok "verify refuses it before the run" || no "moved at verify: rc=$rc $(out)"
run $F status jn
saw "^  member: feature/fa at $(tip feature/fa | cut -c1-7), merged at ${ha:0:7}: it moved since, and the join does not hold its head$" && ok "status names the member that moved" || no "status moved: $(out)"
git -C "$R" update-ref refs/heads/feature/fa "$ha"
# a graft file is refused before any ancestry of the join is read: a graft that gives the merge of feature/fa an older second parent would make the member look moved
git -C "$R" config advice.graftFileDeprecated false
gf=$(git -C "$R" rev-parse --git-path info/grafts); case $gf in /*) ;; *) gf=$R/$gf;; esac
ma=$(git -C "$R" log --first-parent --merges --format='%H %s' develop..feature/jn | awk '$0 ~ /feature\/fa. into feature\/jn$/ {print $1; exit}')
[ -n "$ma" ] && printf '%s %s %s\n' "$ma" "$(git -C "$R" rev-parse "$ma^1")" "$(git -C "$R" rev-parse "$ha^")" > "$gf"
run $F finish --without-review jn
{ [ -n "$ma" ] && [ "$rc" = 1 ] && contract | grep -q '"code":"finish-graft-file","exit":1,"verb":"feature finish"' && ! saw 'join-member-moved' && ! saw '^plan token:'; } \
  && ok "finish refuses a graft file before the join gate reads the members through it (finish-graft-file, not join-member-moved)" || no "graft before join: rc=$rc ma=$ma $(out)"
run $F verify jn
{ [ "$rc" = 1 ] && contract | grep -q 'checks=finish-graft-file[,"]'; } && ok "and verify names the graft file first, as finish does" || no "graft before join at verify: rc=$rc $(out)"
rm -f "$gf"
run $F finish --without-review jn
t=$(tokof)
{ [ "$rc" = 0 ] && [ -n "$t" ] && saw '^join of 2 feature\(s\): one finish covers each member at the head named here$' \
    && saw "^  member: feature/fa at ${ha:0:7}, inside the join: it lands with the join when develop holds its head \(feature/fa is deleted, its lease released\); a member that moves before then, or that is checked out outside the worktree root then, is kept and named$" \
    && saw "^  member: feature/fb at ${hb:0:7}, inside the join: " \
    && [ "$(jq -c '[.basis[] | select(.label == "member") | .lines[]]' "$T/s/plans/$t.json")" = "[\"feature/fa $ha -\",\"feature/fb $hb -\"]" ]; } \
  && ok "the plan lists each member with its head, and the token covers those lines" || no "plan: rc=$rc $(out) $(cat "$T/s/plans/$t.json" 2>&1)"

# --- 7. the finish is cut off after its push; a member moves; the completion lands the other member and keeps the one that moved, naming it
jq '.branches = {delete_merged: "local+remote"}' "$P" > "$P.new" && mv "$P.new" "$P"
git -C "$R" push -q origin feature/fa feature/fb feature/jn
run $F finish --without-review jn; t=$(tokof)
[ "$rc" = 0 ] && saw "^  member: feature/fb at ${hb:0:7}, inside the join: it lands with the join when develop holds its head \(feature/fb is deleted, origin/feature/fb \(${hb:0:7}\) is deleted, its lease released\)" \
  && ok "with delete_merged local+remote the plan names each member's tip on origin" || no "plan remote: rc=$rc $(out)"
PUSH_MODE=lie run $F finish --without-review jn --plan "$t" --approved "go ahead"
[ "$rc" != 0 ] && [ -f "$T/s/finish-intent/app-feature-jn.json" ] && [ "$(jq -c '[.ctx.members[].name]' "$T/s/finish-intent/app-feature-jn.json")" = '["fa","fb"]' ] \
  && ok "a finish cut off after its push keeps the members in its record" || no "cut off: rc=$rc $(out)"
commit_on feature/fa after.txt; ma=$(tip feature/fa)
run $F finish --without-review jn; t2=$(tokof)
{ [ "$rc" = 0 ] && [ -n "$t2" ] && saw 'was cut off' && saw "^  member: feature/fa at ${ha:0:7}: it lands when develop holds its head now"; } && ok "the completion lists the members of the record" || no "resume plan: rc=$rc $(out)"
run $F finish --without-review jn --plan "$t2" --approved "go ahead"
{ [ "$rc" = 0 ] && [ "$(tip feature/fa)" = "$ma" ] && [ "$(tip feature/fb)" = none ] && [ "$(tip feature/jn)" = none ] \
    && saw "^note: member feature/fa is at ${ma:0:7}, which develop does not hold \(it moved after it was merged into the join\): it is kept, and so is its lease; finish it on a run of its own$" \
    && saw "^landed member feature/fb \(develop holds its head ${hb:0:7}\); deleted feature/fb; its lease is released$" && saw '^deleted origin/feature/fb$' \
    && git -C "$O" rev-parse -q --verify refs/heads/feature/fa >/dev/null && ! git -C "$O" rev-parse -q --verify refs/heads/feature/fb >/dev/null \
    && [ "$(jq -r .status "$(mrec fb)")" = finished ] && [ "$(jq -r .status "$(mrec fa)")" = active ] && [ "$(jq -r .lead.id "$(mrec fa)")" = lead-one ]; } \
  && ok "the member that moved is kept with its lease and named; the other lands: branch deleted here and on origin, lease released" || no "resume apply: rc=$rc $(out)"

# --- 8. a whole join: one verify, one finish lands both members
feat ga ua; feat gb ub; $F start jg >/dev/null 2>&1; $F merge jg feature/ga >/dev/null 2>&1; $F merge jg feature/gb >/dev/null 2>&1
run $F verify jg
[ "$rc" = 0 ] && ok "one verify of the join" || no "verify jg: rc=$rc $(out)"
t=$($F finish --without-review jg 2>/dev/null | tok)
run $F finish --without-review jg --plan "$t" --approved "go ahead"
{ [ "$rc" = 0 ] && [ "$(tip feature/ga)" = none ] && [ "$(tip feature/gb)" = none ] && [ "$(tip feature/jg)" = none ] && saw '^landed member feature/ga ' && saw '^landed member feature/gb ' \
    && [ "$(jq -r .status "$(mrec ga)")" = finished ] && [ "$(jq -r .status "$(mrec gb)")" = finished ] && [ "$(jq -r .status "$(mrec jg)")" = finished ] \
    && git -C "$R" merge-base --is-ancestor agent/ua develop && git -C "$R" merge-base --is-ancestor agent/ub develop && ! saw 'also changes'; } \
  && ok "one finish lands the join and both members: their work is on develop, their branches deleted, their leases released; no overlap warning of the join and its members" || no "finish jg: rc=$rc $(out)"

# --- 9. a member that is a join itself is refused at merge; merged past feature merge, finish and verify refuse it, with a run open on the feature inside it
feat na wa; $F start nk >/dev/null 2>&1; $F merge nk feature/na >/dev/null 2>&1; $F start nj >/dev/null 2>&1; nj0=$(tip feature/nj)
run $F merge nj feature/nk
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-other-feature","exit":1,"verb":"feature merge"' \
    && saw '^qargi: refused \[join-other-feature\] feature merge: feature/nj would hold the work of feature/nk, which is a join itself or not a member of the join; nothing was changed$' \
    && saw '^  more: feature/nj holds a member that is a join itself \(feature/nk \(of feature/na\)\): ' && [ "$(tip feature/nj)" = "$nj0" ]; } \
  && ok "merge refuses a member that is a join itself (join-other-feature), though the count is two, and the join does not move" || no "join of a join at merge: rc=$rc $(out)"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/nj; git -C "$w" merge -q --no-ff -m "Merge branch 'feature/nk' into feature/nj" feature/nk; git -C "$R" worktree remove --force "$w"
prepared=$("$DA" local prepare --done true --repo "$R" --base feature/na --slug na-task --scratch "$(readlink -f "$T/scr")" 2>/dev/null); nrun=$(awk '/^$/ {exit} /^RUN=/ {print substr($0, 5); exit}' <<<"$prepared")
run $F finish --without-review nj
{ [ -n "$nrun" ] && [ "$rc" = 1 ] && contract | grep -q '"code":"join-other-feature","exit":1,"verb":"feature finish"' && ! saw '^plan token:'; } \
  && ok "finish refuses a join of a join, whose inner feature has a run open" || no "join of a join at finish: rc=$rc run=$nrun $(out)"
run $F verify nj
{ [ "$rc" = 1 ] && contract | grep -q 'checks=join-other-feature"' && saw '^  join-other-feature: feature/nj holds a member that is a join itself \(feature/nk \(of feature/na\)\)'; } \
  && ok "and verify refuses it before the run" || no "join of a join at verify: rc=$rc $(out)"
run $F status nj
saw '^  finish refuses it: it holds a member that is a join itself .*\(join-other-feature\)$' && ok "status says finish refuses it" || no "status join of a join: $(out)"
"$DA" local clean "$nrun" --discard >/dev/null 2>&1

# --- 10. the work of a third feature that reaches a join through a task branch, or by a merge with another subject, is refused
feat sa xa; feat sc xc; $F start sj >/dev/null 2>&1; $F merge sj feature/sa >/dev/null 2>&1; sj0=$(tip feature/sj)
git -C "$R" branch agent/xs feature/sc; commit_on agent/xs xs.txt; task_pass "$R" agent/xs
run $F merge sj agent/xs
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-other-feature","exit":1,"verb":"feature merge"' \
    && saw '^qargi: refused \[join-other-feature\] feature merge: feature/sj would hold the work of feature/sc, ' && saw '^  more: feature/sj holds the work of feature/sc, which reached it other than as a member ' \
    && [ "$(tip feature/sj)" = "$sj0" ]; } \
  && ok "merge refuses a task branch that brings another feature's work into a join" || no "stray at merge: rc=$rc $(out)"
$F start sp >/dev/null 2>&1
run $F merge sp agent/xs
[ "$rc" = 0 ] && ok "a plain feature still merges such a task branch, as before" || no "plain with stray: rc=$rc $(out)"
run $F merge sp feature/sa
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-other-feature"' && saw '^qargi: refused \[join-other-feature\] feature merge: feature/sp would hold the work of feature/sc, '; } \
  && ok "and refuses to make a join of it then" || no "plain then join: rc=$rc $(out)"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/sj; git -C "$w" merge -q --no-ff -m "bring in sc" feature/sc; git -C "$R" worktree remove --force "$w"
run $F finish --without-review sj
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-other-feature","exit":1,"verb":"feature finish"' && saw ' feature finish: feature/sj would hold the work of feature/sc, ' && ! saw '^plan token:'; } \
  && ok "finish refuses a join that holds a third feature merged with another subject" || no "stray at finish: rc=$rc $(out)"
run $F verify sj
{ [ "$rc" = 1 ] && contract | grep -q 'checks=join-other-feature"'; } && ok "and verify refuses it before the run" || no "stray at verify: rc=$rc $(out)"

# --- 11. a member reset after the plan to an older head that develop holds is kept and named: the approval named another head
feat ka va; feat kb vb; $F start jk >/dev/null 2>&1; $F merge jk feature/ka >/dev/null 2>&1; $F merge jk feature/kb >/dev/null 2>&1
git -C "$R" push -q origin feature/ka feature/kb feature/jk
$F verify jk >/dev/null 2>&1; t=$($F finish --without-review jk 2>/dev/null | tok); hkb=$(tip feature/kb)
PUSH_MODE=lie run $F finish --without-review jk --plan "$t" --approved "go ahead"
git -C "$R" update-ref refs/heads/feature/kb "$hkb^1"; okb=$(tip feature/kb)
t2=$($F finish --without-review jk 2>/dev/null | tok)
run $F finish --without-review jk --plan "$t2" --approved "go ahead"
{ [ -n "$t2" ] && [ "$rc" = 0 ] && git -C "$R" merge-base --is-ancestor "$okb" develop && [ "$(tip feature/kb)" = "$okb" ] && [ "$(tip feature/ka)" = none ] \
    && saw "^note: member feature/kb is at ${okb:0:7}, not at ${hkb:0:7}, the head the plan named: it is kept, and so is its lease$" && ! saw '^landed member feature/kb ' && saw '^landed member feature/ka ' \
    && git -C "$O" rev-parse -q --verify refs/heads/feature/kb >/dev/null && [ "$(jq -r .status "$(mrec kb)")" = active ]; } \
  && ok "a member reset after the plan to a head develop holds is kept with its lease and named, the other lands" || no "reset member: rc=$rc t2=$t2 $(out)"

# --- 12. a member whose conflict was resolved and committed by hand with a subject of its own is still a member: the merge gets the subject feature merge writes
ctask() { git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"; echo "$1" > "$w/conf.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "conf $1"; git -C "$R" worktree remove --force "$w"; task_pass "$R" "agent/$1"; }
$F start qj >/dev/null 2>&1; ctask cj; $F merge qj agent/cj >/dev/null 2>&1; $F start qa >/dev/null 2>&1; ctask ca; $F merge qa agent/ca >/dev/null 2>&1; hqa=$(tip feature/qa)
run $F merge qj feature/qa; cdir=$T/s/conflicts/app-feature-qj-merge-feature_qa
if [ "$rc" = 3 ] && [ -d "$cdir" ]; then echo both > "$cdir/conf.txt"; git -C "$cdir" add conf.txt; git -C "$cdir" commit -q -m "resolve conf with qa"; fi
run $F merge qj feature/qa --resolved
{ [ "$rc" = 0 ] && [ "$(git -C "$R" log -1 --format=%s feature/qj)" = "Merge branch 'feature/qa' into feature/qj" ] && [ "$(git -C "$R" log -1 --format=%B feature/qj | sed -n 3p)" = "resolve conf with qa" ] \
    && [ "$(git -C "$R" rev-parse feature/qj^2)" = "$hqa" ] && [ "$(git -C "$R" show feature/qj:conf.txt)" = both ] \
    && saw "^note: the merge of feature/qa has the subject \"Merge branch 'feature/qa' into feature/qj\" " && saw '^feature/qj is a join of feature/qa: '; } \
  && ok "a resolution committed by hand with its own subject gets the subject of feature merge, its tree, parents and message kept" || no "resolved own subject: rc=$rc $(out) $(git -C "$R" log -1 --format=%B feature/qj)"
run $F status qj
saw "^  member: feature/qa at ${hqa:0:7}, inside the join$" && ok "status names that member" || no "status resolved: $(out)"
prepared=$("$DA" local prepare --done true --repo "$R" --base feature/qa --slug qa-task --scratch "$(readlink -f "$T/scr")" 2>/dev/null); qrun=$(awk '/^$/ {exit} /^RUN=/ {print substr($0, 5); exit}' <<<"$prepared")
run $F finish --without-review qj
{ [ -n "$qrun" ] && [ "$rc" = 1 ] && contract | grep -q '"code":"feature-runs-open","exit":1,"verb":"feature finish"' && saw '^  more: feature qa, a member of the join qj, has 1 open run' && ! saw '^plan token:'; } \
  && ok "and finish refuses while a run of that member is open" || no "resolved member run at finish: rc=$rc run=$qrun $(out)"
"$DA" local clean "$qrun" --discard >/dev/null 2>&1

# --- 13. a member checked out outside the worktree root when the join lands is not deleted, and keeps its lease: its branch stays open
git -C "$R" worktree add -q "$T/outside" feature/qa
$F verify qj >/dev/null 2>&1; t=$($F finish --without-review qj 2>/dev/null | tok)
run $F finish --without-review qj --plan "$t" --approved "go ahead"
{ [ -n "$t" ] && [ "$rc" = 0 ] && [ "$(tip feature/qj)" = none ] && [ "$(tip feature/qa)" = "$hqa" ] && git -C "$R" merge-base --is-ancestor "$hqa" develop \
    && saw "^note: member feature/qa is checked out in $T/outside: it is not deleted, and so its lease is kept$" && ! saw '^landed member feature/qa ' \
    && [ "$(jq -r .status "$(mrec qa)")" = active ] && [ "$(jq -r .lead.id "$(mrec qa)")" = lead-one ]; } \
  && ok "a member checked out outside the worktree root is kept with its lease and named" || no "outside member: rc=$rc t=$t $(out) $(jq -c '{status, lead}' "$(mrec qa)")"
git -C "$R" worktree remove --force "$T/outside"

# --- 14. a join with work of its own before its first member merge counts as one feature itself: it takes one member, and refuses a second at merge and at
# finish; a task merged after the first member is free (the fix of a failed run), and a sync with develop is no work of its own
feat oa ow1; feat ob ow2; feat oc ow3
run $F merge oa feature/ob
{ [ "$rc" = 0 ] && saw '^feature/oa is a join of feature/ob: '; } && ok "a feature with work of its own takes one member" || no "own + one: rc=$rc $(out)"
o0=$(tip feature/oa)
run $F merge oa feature/oc
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-too-many","exit":1,"verb":"feature merge"' && contract | grep -q 'count=3"' \
    && saw '^qargi: refused \[join-too-many\] feature merge: feature/oa would join 3 features, and a join takes two at most; nothing was changed$' \
    && saw '^  more: feature/oa joins feature/ob feature/oc, and it holds work of its own before its first member merge \(from [0-9a-f]{12}\), which counts as one feature; nothing was changed$' \
    && [ "$(tip feature/oa)" = "$o0" ]; } \
  && ok "and refuses a second member: its own work counts as one feature (join-too-many), and the join does not move" || no "own + two at merge: rc=$rc $(out)"
task ow4
run $F merge oa agent/ow4
[ "$rc" = 0 ] && ok "a task merged after the first member is free" || no "task after member: rc=$rc $(out)"
run $F status oa
{ [ "$rc" = 0 ] && ! saw 'finish refuses it'; } && ok "and status names no refusal for it" || no "status own + one: rc=$rc $(out)"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" feature/oa; git -C "$w" merge -q --no-ff -m "Merge branch 'feature/oc' into feature/oa" feature/oc; git -C "$R" worktree remove --force "$w"
run $F finish --without-review oa
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-too-many","exit":1,"verb":"feature finish"' && contract | grep -q 'count=3"' && ! saw '^plan token:'; } \
  && ok "finish refuses a join with work of its own and two members merged past feature merge" || no "own + two at finish: rc=$rc $(out)"
run $F verify oa
{ [ "$rc" = 1 ] && contract | grep -q 'checks=join-too-many"' && saw '^  join-too-many: feature/oa joins 3 features, and it holds work of its own before its first member merge \(from [0-9a-f]{12}\), which counts as one feature, two at most; '; } \
  && ok "and verify refuses it before the run" || no "own + two at verify: rc=$rc $(out)"
run $F status oa
saw '^  finish refuses it: the join holds 3 features, and it holds work of its own .*\(join-too-many\)$' && ok "status says finish refuses it" || no "status own + two: $(out)"
feat pb pw1; feat pc pw2; $F start ps >/dev/null 2>&1; commit_on develop dv.txt
run $F sync ps
[ "$rc" = 0 ] || no "sync ps: rc=$rc $(out)"
run $F merge ps feature/pb
[ "$rc" = 0 ] || no "merge pb: rc=$rc $(out)"
run $F merge ps feature/pc
{ [ "$rc" = 0 ] && saw '^feature/ps is a join of feature/pb, feature/pc: '; } && ok "a sync with develop before the first member is no work of its own: the join takes two" || no "sync then two: rc=$rc $(out)"
# a merge of several branches at once, made by hand under the subject of a member merge, is no member (join_members) and is work of the join's own
feat xa xw1; feat xb xw2; $F start xj >/dev/null 2>&1; task xo1; task xo2
c=$(git -C "$R" commit-tree -p feature/xj -p agent/xo1 -p agent/xo2 -m "Merge branch 'feature/zz' into feature/xj" "agent/xo1^{tree}"); git -C "$R" update-ref refs/heads/feature/xj "$c"
run $F merge xj feature/xa
[ "$rc" = 0 ] || no "octopus, first member: rc=$rc $(out)"
run $F merge xj feature/xb
{ [ "$rc" = 1 ] && contract | grep -q '"code":"join-too-many","exit":1,"verb":"feature merge"' && saw "first member merge \(from ${c:0:12}\)"; } \
  && ok "a merge of several branches under a member's subject counts as the join's own work: a second member is refused" || no "octopus, second member: rc=$rc $(out)"

exit $fail
