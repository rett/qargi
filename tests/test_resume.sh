#!/usr/bin/env bash
# The finishing verbs are resumable. `feature finish` and `release finish` push origin first and move the local branches after it; a death between
# the two (simulated here by a git shim that kills the verb right after its atomic push) used to leave origin finished and the local refs not,
# and the next run died at "behind or differs from origin" / "the tag exists already". The verbs now write an intent record under the state
# before they tag or push (gitflow.sh, intent_*): a re-run that finds it asks origin, and completes the local steps when origin holds exactly what
# the record intended, starts again when origin holds the old values (the push never happened), and refuses, naming the ref, when it holds
# anything else. `review apply` is in tests/test_review.sh. Offline: a bare repository is the origin, gh is a fake. Run: tests/test_resume.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
trap 'rm -rf "$T" "$HERMETIC"' EXIT
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/bin"
cp "${DA%/bin/qargi}/tests/fixtures/release/gh" "$T/bin/gh"
# a git that kills its parent (the verb's shell) right after the real git ran, once, when the call contains $DIE_AFTER and $DIE_FLAG is not there yet. With TORN a removal of a
# worktree deletes VERSION in it and kills the verb, whose subshell the parent is
REALGIT=$(command -v git); export REALGIT
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
case "${TORN:-}: $* " in ?*:*" worktree remove "*/worktrees/app/*)
  p=$PPID; while read -r _ _ _ up _ < "/proc/$p/stat" && grep -qz 'lib/release\.sh$' "/proc/$up/cmdline"; do p=$up; done
  rm -f "${!#}/VERSION"; kill -9 "$p"; exit 1;;
esac
"$REALGIT" "$@"; rc=$?
if [ -n "${DIE_AFTER:-}" ] && [ ! -e "${DIE_FLAG:-/nonexistent}" ]; then
  case " $* " in *"$DIE_AFTER"*) : > "$DIE_FLAG"; kill -9 "$PPID";; esac
fi
exit $rc
S
chmod +x "$T/bin/gh" "$T/bin/git"; export PATH=$T/bin:$PATH
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
F="$DA feature"; REL="$DA release"
rev() { git -C "$1" rev-parse -q --verify "$2" 2>/dev/null || echo none; }
commit_on() { # BRANCH FILE: one commit on BRANCH, made in a temporary worktree
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; echo "$2" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "add $2"; git -C "$R" worktree remove --force "$w"
}
INTENT=$T/s/finish-intent
# takes NAME OLD NEW: the line of a finish plan that says the deletion of NAME takes one commit made with git, from OLD to NEW, into the ref journal
takes() { echo "  journal: takes 1 commit made with git on $1 (${2:0:7}..${3:0:7}): journaled with the deletion, so a run prepared before it still verifies"; }
# stepped NAME OLD NEW VERB: how many lines of the ref journal say VERB took the commit OLD -> NEW that git made on the branch NAME of the repository
stepped() {
  jq -rs --arg r "refs/heads/$1" --arg o "$2" --arg n "$3" --arg v "$4" \
    '[.[] | select(.ref == $r and .old == $o and .new == $n and .verb == $v and (has("remote") | not) and ((.why // "") | test("with git")))] | length' "$T/s/ref-journal.jsonl"
}

# --- feature finish, cut off after the push
$F start search >/dev/null 2>&1; commit_on feature/search s1.txt; $F verify search >/dev/null 2>&1
t=$($F finish --without-review search | tok); d0=$(rev "$R" develop); s1=$(rev "$R" feature/search)
DIE_AFTER="push --porcelain --no-progress --atomic" DIE_FLAG=$T/die-f $F finish --without-review search --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc != 0 ] && [ -e "$T/die-f" ] && [ "$(rev "$O" develop)" != "$d0" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-search.json" ] \
  && ok "(setup) the finish died after the push: origin has the merge, develop here does not, the intent record is there" || no "setup feature: rc=$rc origin=$(rev "$O" develop) local=$(rev "$R" develop) $(ls "$INTENT" 2>&1)"
out=$($F finish --without-review search 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "was cut off" <<<"$out" && [ "$(rev "$R" develop)" = "$d0" ] && ok "a re-run says the finish was cut off, prints a plan token and changes nothing" || no "feature resume plan: rc=$rc $out"
grep -q "^  merge into: develop; push: yes, to origin/develop (origin holds the merge already)$" <<<"$out" && ok "the plan of a cut-off feature finish names the merge destination and the push" || no "feature resume plan facts: $out"
# the feature's commit was made with git (commit_on), so no journal line moved the branch from where feature start made it: the deletion still to come takes it
grep -qxF "$(takes feature/search "$d0" "$s1")" <<<"$out" && ok "its plan lists the commit made with git on the feature branch, which the deletion still to come takes into the journal" || no "feature resume plan, journal line: $out"
out=$($F finish --without-review search --plan 000000000000 --approved go 2>&1); rc=$?
[ $rc != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ "$(rev "$R" develop)" = "$d0" ] && ok "a wrong token completes nothing" || no "feature resume wrong token: rc=$rc $out"
out=$($F finish --without-review search --plan "$t2" --approved "go on" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$(rev "$O" develop)" ] && [ "$(rev "$R" feature/search)" = none ] && [ ! -e "$INTENT/app-feature-search.json" ] \
  && ok "applying the plan moves develop to what origin has, deletes the feature branch and removes the record" || no "feature resume apply: rc=$rc $out"
[ "$(jq -rs '[.[] | select(.verb == "feature:finish")] | length' "$T/s/audit.log")" = 1 ] && ok "and the audit line is written once" || no "audit: $(cat "$T/s/audit.log")"
[ "$(jq -rs --arg r refs/heads/develop '[.[] | select(.ref == $r and .verb == "feature:finish" and .remote == "origin")] | length' "$T/s/ref-journal.jsonl")" = 0 ] \
  && [ "$(jq -rs --arg r refs/heads/develop '[.[] | select(.ref == $r and .verb == "feature:finish" and .remote == null)] | length' "$T/s/ref-journal.jsonl")" = 1 ] \
  && grep -q "the push of refs/heads/develop is not journaled: this finish kept no report of it" <<<"$out" \
  && ok "the ref journal has the local move, and no line for the push, whose report the finish cut off before it kept (it says so)" || no "journal: $out"
[ "$(stepped feature/search "$d0" "$s1" feature:finish)" = 1 ] && ok "and the commit made with git on the feature branch, taken by the finish, once" || no "journal step of feature/search: $(grep feature/search "$T/s/ref-journal.jsonl")"

# --- release finish, cut off after the push
commit_on develop late.txt
$REL verify 0.2.0 >/dev/null 2>&1
p=$($REL start 0.2.0 --date 2026-01-02 2>&1); t=$(tok <<<"$p"); $REL start 0.2.0 --date 2026-01-02 --plan "$t" --approved go >/dev/null 2>&1
rb0=$(rev "$R" release/0.2.0); commit_on release/0.2.0 relfix.txt; rb1=$(rev "$R" release/0.2.0)   # a fix the lead commits with git; release push takes it to origin
t=$($REL push 0.2.0 | tok); $REL push 0.2.0 --plan "$t" --approved go >/dev/null 2>&1
t=$($REL finish 0.2.0 | tok); m0=$(rev "$R" master)
DIE_AFTER="push --porcelain --no-progress --atomic" DIE_FLAG=$T/die-r $REL finish 0.2.0 --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc != 0 ] && [ -e "$T/die-r" ] && [ "$(rev "$O" refs/tags/0.2.0)" != none ] && [ "$(rev "$R" master)" = "$m0" ] && [ "$(rev "$R" refs/tags/0.2.0)" != none ] && [ -f "$INTENT/app-release-0.2.0.json" ] \
  && ok "(setup) the release finish died after the push: origin has master and the tag, master here does not, the record is there" || no "setup release: rc=$rc $(ls "$INTENT" 2>&1)"
out=$($REL finish 0.2.0 2>&1); rc=$?; t2=$(tok <<<"$out")
grep -q "the tag 0.2.0 exists already" <<<"$out" && no "the re-run died at the tag that exists already" || ok "the re-run does not die at \"the tag exists already\""
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "was cut off" <<<"$out" && [ "$(rev "$R" master)" = "$m0" ] && ok "it says the finish was cut off, prints a plan token and changes nothing" || no "release resume plan: rc=$rc $out"
grep -Eq "^  merge into: master \(tag 0\.2\.0\), then the tag into develop; push: yes, to origin/master, origin/develop and the tag 0\.2\.0 \(origin holds them already\)$" <<<"$out" && ok "the plan of a cut-off release finish names the merge destinations and the push" || no "release resume plan facts: $out"
! grep -q "journal: takes" <<<"$out" \
  && ok "its plan lists no commit made with git for the journal: release push took the fix, and journaled it, when it pushed" || no "release resume plan, journal line: $out"
out=$($REL finish 0.2.0 --plan "$t2" --approved "go on" 2>&1); rc=$?
nm=$(rev "$O" refs/heads/master)
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" develop)" = "$(rev "$O" refs/heads/develop)" ] && [ "$(rev "$R" release/0.2.0)" = none ] && [ ! -e "$INTENT/app-release-0.2.0.json" ] \
  && ok "applying the plan moves master and develop to what origin has, deletes the release branch and removes the record" || no "release resume apply: rc=$rc $out"
[ "$(rev "$R" "refs/tags/0.2.0^{commit}")" = "$nm" ] && ok "the tag stays on the merge origin has" || no "tag"
[ "$(jq -rs '[.[] | select(.verb == "release:finish")] | length' "$T/s/audit.log")" = 1 ] && ok "and the audit line is written once" || no "audit: $(cat "$T/s/audit.log")"
[ "$(jq -rs '[.[] | select(.ref == "refs/tags/0.2.0")] | length' "$T/s/ref-journal.jsonl")" = 1 ] && [ "$(jq -rs '[.[] | select(.verb == "release:finish" and .remote == "origin" and (.ref == "refs/heads/master" or .ref == "refs/tags/0.2.0"))] | length' "$T/s/ref-journal.jsonl")" = 0 ] \
  && grep -q "the push of refs/heads/master is not journaled: this finish kept no report of it" <<<"$out" \
  && ok "the ref journal has the tag's local line and no line of the push, whose report the finish cut off before it kept: a resume journals no move it did not observe" || no "journal: $(grep -c . "$T/s/ref-journal.jsonl") $out"
[ "$(stepped release/0.2.0 "$rb0" "$rb1" release:fix)" = 1 ] && [ "$(stepped release/0.2.0 "$rb0" "$rb1" release:finish)" = 0 ] \
  && ok "and the fix committed with git on the release branch, taken by release push as release:fix, once, and not again by the finish" || no "journal step of release/0.2.0: $(grep release/0.2.0 "$T/s/ref-journal.jsonl")"

# --- origin holds something else than the record intended: refused, and what differs is named
commit_on develop late2.txt   # the changelog has nothing under Unreleased now: the start is told so (--allow-empty-notes)
$REL verify 0.3.0 >/dev/null 2>&1
p=$($REL start 0.3.0 --date 2026-01-03 --allow-empty-notes 2>&1); t=$(tok <<<"$p"); $REL start 0.3.0 --date 2026-01-03 --allow-empty-notes --plan "$t" --approved go >/dev/null 2>&1
t=$($REL push 0.3.0 | tok); $REL push 0.3.0 --plan "$t" --approved go >/dev/null 2>&1
t=$($REL finish 0.3.0 | tok); m0=$(rev "$R" master); d0=$(rev "$R" develop)
DIE_AFTER="push --porcelain --no-progress --atomic" DIE_FLAG=$T/die-r2 $REL finish 0.3.0 --plan "$t" --approved go >/dev/null 2>&1
rm0=$(jq -r '.refs[0].origin_old' "$INTENT/app-release-0.3.0.json"); rd0=$(jq -r '.refs[1].origin_old' "$INTENT/app-release-0.3.0.json")
git -C "$O" update-ref refs/heads/master "$(rev "$O" refs/heads/develop)"
out=$($REL finish 0.3.0 2>&1); rc=$?
[ $rc != 0 ] && grep -q "origin refs/heads/master is" <<<"$out" && [ "$(rev "$R" master)" = "$m0" ] && [ -f "$INTENT/app-release-0.3.0.json" ] \
  && ok "when origin holds another master the finish is refused, the ref is named and nothing changes" || no "differs: rc=$rc $out"
grep -qF "rm $INTENT/app-release-0.3.0.json" <<<"$out" && grep -qF "git -C $R tag -d 0.3.0" <<<"$out" && [ "$(rev "$R" refs/tags/0.3.0)" != none ] \
  && ok "and the advice to give the record up names both commands: remove the record and the dead run's local tag" || no "advice: $out"
# --- origin at the old values: the push never happened, the record and the tag are dropped and the finish starts again
git -C "$O" update-ref refs/heads/master "$rm0"; git -C "$O" update-ref refs/heads/develop "$rd0"; git -C "$O" tag -d 0.3.0 >/dev/null
out=$($REL finish 0.3.0 2>&1); rc=$?; t=$(tok <<<"$out")
oldtag=$(rev "$R" refs/tags/0.3.0)
[ $rc = 0 ] && [ -n "$t" ] && grep -q "stopped before anything reached origin" <<<"$out" && grep -q "removed when this plan is applied" <<<"$out" && [ "$(rev "$R" master)" = "$m0" ] \
  && ok "origin at the old values: a fresh plan is made and says the old tag and record are removed when it is applied" || no "stale: rc=$rc $out"
[ -e "$INTENT/app-release-0.3.0.json" ] && [ "$oldtag" != none ] && ok "a plan alone removes neither the tag nor the record" || no "the plan removed the tag or the record: tag=$oldtag $(ls "$INTENT")"
out=$($REL finish 0.3.0 --plan 000000000000 --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ -e "$INTENT/app-release-0.3.0.json" ] && [ "$(rev "$R" refs/tags/0.3.0)" = "$oldtag" ] && ok "an apply with a wrong token removes neither the tag nor the record" || no "wrong token removed: rc=$rc $out"
$REL finish 0.3.0 --plan "$t" --approved go >/dev/null 2>&1
[ "$(rev "$R" master)" = "$(rev "$O" refs/heads/master)" ] && [ "$(rev "$R" master)" != "$m0" ] && [ "$(rev "$O" refs/tags/0.3.0)" != none ] && [ ! -e "$INTENT/app-release-0.3.0.json" ] \
  && ok "and the apply drops them and that finish goes through" || no "stale then finish: master=$(rev "$R" master) origin=$(rev "$O" refs/heads/master)"
# --- a release finish killed while git deletes the worktree of its branch: the rest of it has deleted files, and the completion keeps it with its branch
commit_on develop late3.txt; $REL verify 0.4.0 >/dev/null 2>&1
p=$($REL start 0.4.0 --date 2026-01-04 --allow-empty-notes 2>&1); t=$(tok <<<"$p"); $REL start 0.4.0 --date 2026-01-04 --allow-empty-notes --plan "$t" --approved go >/dev/null 2>&1
W=$T/s/worktrees/app/release/0.4.0; git -C "$R" worktree add -q "$W" release/0.4.0; rb0=$(rev "$R" release/0.4.0)
t=$($REL push 0.4.0 | tok); $REL push 0.4.0 --plan "$t" --approved go >/dev/null 2>&1
t=$($REL finish 0.4.0 | tok); TORN=1 $REL finish 0.4.0 --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc = 137 ] && [ ! -e "$W/VERSION" ] && [ "$(rev "$R" master)" = "$(rev "$O" refs/heads/master)" ] && [ -f "$INTENT/app-release-0.4.0.json" ] && ok "(setup) the release finish died while git deleted its worktree" || no "setup torn release: rc=$rc"
t=$($REL finish 0.4.0 | tok); out=$($REL finish 0.4.0 --plan "$t" --approved "go on" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" release/0.4.0)" = "$rb0" ] && [ "$(git -C "$W" symbolic-ref --short HEAD)" = release/0.4.0 ] && [ ! -e "$INTENT/app-release-0.4.0.json" ] && grep -q "kept release/0.4.0 and its worktree $W: git did not remove it" <<<"$out" \
  && ok "its completion ends the release and keeps the worktree and the branch, with the reason" || no "completion of a torn release: rc=$rc $out"
git -C "$R" worktree remove --force "$W"
# --- a finish that is running is not mistaken for one that was cut off: its lock names a live process, a dead one is taken over
$F start busy >/dev/null 2>&1
sleep 60 & sp=$!
mkdir -p "$INTENT/app-feature-busy.json.run"; echo "$sp" > "$INTENT/app-feature-busy.json.run/pid"
out=$($F finish --without-review busy 2>&1); rc=$?
[ $rc != 0 ] && grep -q "another finish of feature-busy is running" <<<"$out" && ok "a second finish of a name whose lock names a live process is refused" || no "lock live: rc=$rc $out"
kill "$sp"; wait "$sp" 2>/dev/null
out=$($F finish --without-review busy 2>&1); rc=$?
[ $rc != 0 ] && ! grep -q "another finish" <<<"$out" && [ ! -d "$INTENT/app-feature-busy.json.run" ] && ok "and once that process is gone the lock is taken over and removed at exit" || no "lock dead: rc=$rc $out"
# --- two takers of a stale lock cannot both get it: twelve verbs find a lock whose process is gone, at the same moment; one holds it (the others find its live
# pid and stop, or, started late, find the lock freed and take it in their turn), and none enters while another holds it. The functions are the ones of
# lib/gitflow.sh (from intent_file to intent_unlock), run as they are; the racer only wraps proc_alive (renamed real_proc_alive in its copy) to record
# which racer found the dead pid, and exactly one must.
# with the opening and the checks of a lock (lib/lib.sh), which pid_lock calls
{ sed -n '/^intent_file()/,/^intent_unlock()/p' lib/gitflow.sh | sed 's/^proc_alive()/real_proc_alive()/'
  sed -n '/^lock_check()/,/^}/p; /^lock_held()/p; /^lock_ok()/,/^}/p; /^lock_open()/,/^}/p; /^lock_open9()/p' lib/lib.sh; } > "$T/lockfns.sh"
cat > "$T/racer.sh" <<'R'
set -u
die() { exit 7; }
fail() { exit 7; }
DA_STATE=$1; PROJ=app; DEAD=$5; STALE=$6; . "$2"
# the racer's own evidence of a takeover: proc_alive is asked about the pid the lock holds; the racer that finds the dead pid there takes the stale lock
proc_alive() { real_proc_alive "$@" && return 0; [ "$1" != "$DEAD" ] || echo "$$" >> "$STALE"; return 1; }
: > "$3.up.$$"
while [ ! -e "$3" ]; do :; done
intent_lock race-key
# hermetic: allow sleep (the work done under the lock, which the other racers must find held)
echo "in $$" >> "$4"; sleep 0.5; echo out >> "$4"; intent_unlock
R
RL=$T/race/finish-intent/app-race-key.json.run; mkdir -p "$RL"; true & dead=$!; wait "$dead"; echo "$dead" > "$RL/pid"
for _ in $(seq 12); do bash "$T/racer.sh" "$T/race" "$T/lockfns.sh" "$T/race.gate" "$T/race.log" "$dead" "$T/race.stale" 2>/dev/null & done
# all twelve racers are up and spinning on the gate before it opens (a deadline of 60 s)
end=$((SECONDS + 60))
until [ "$(find "$T" -maxdepth 1 -name 'race.gate.up.*' | wc -l)" -ge 12 ] || [ "$SECONDS" -ge "$end" ]; do sleep 0.05; done
nup=$(find "$T" -maxdepth 1 -name 'race.gate.up.*' | wc -l)
# the gate opens in any case (the racers that are up spin on it until it does), but a case that did not have all twelve up fails
[ "$nup" -ge 12 ] || no "not all twelve racers came up ($nup of 12)"
: > "$T/race.gate"; wait
nin=$(grep -c '^in ' "$T/race.log" 2>/dev/null); nin=${nin:-0}
nout=$(grep -c '^out' "$T/race.log" 2>/dev/null); nout=${nout:-0}
# no overlap: the log alternates in, out, in, out (never two ins before an out); a racer that started late may find the lock freed and take it normally
alt=$(awk 'BEGIN { ok = 1; held = 0 } /^in / { if (held) ok = 0; held = 1; next } /^out/ { if (!held) ok = 0; held = 0 } END { print (ok && !held) ? "ok" : "bad" }' "$T/race.log" 2>/dev/null)
[ "$nin" -ge 1 ] && [ "$nin" = "$nout" ] && [ "$alt" = ok ] && ok "of twelve verbs that find the same stale lock none enters while another holds it" || no "stale lock race: $(tr '\n' ' ' < "$T/race.log")"
# exactly one racer found the dead pid in the lock and took it over, and that racer is one that entered
nstale=$(grep -c . "$T/race.stale" 2>/dev/null); nstale=${nstale:-0}
[ "$nstale" = 1 ] && grep -qx "in $(cat "$T/race.stale")" "$T/race.log" && ok "and exactly one of them takes over the stale lock" || no "stale lock race: $nstale racers found the dead pid ($(tr '\n' ' ' < "$T/race.stale" 2>/dev/null)); log: $(tr '\n' ' ' < "$T/race.log")"
[ ! -d "$RL" ] || no "its lock is left behind"
exit $fail
