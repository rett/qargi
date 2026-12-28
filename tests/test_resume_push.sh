#!/usr/bin/env bash
# A push that exits non-zero may still have reached origin (the connection dropped after the server applied it). `feature finish` and `release finish`
# keep their intent record (and the release's local tag) when the push reports a failure, and say origin may hold the result; the re-run asks origin and
# either completes the finish (origin holds the new values) or starts it over (origin holds the old ones). A git shim makes the atomic push do the real
# push and exit 1 (PUSH_MODE=lie), or exit 1 without pushing (PUSH_MODE=fail). Offline: a bare repository is the origin, gh is a fake.
# Run: tests/test_resume_push.sh. The kill-after-push cases are in tests/test_resume.sh.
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
# PUSH_MODE=lie: the atomic push reaches origin and git exits 1 (the answer was lost); PUSH_MODE=fail: it exits 1 and origin is unchanged
REALGIT=$(command -v git); export REALGIT
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
case " $* " in *" push --porcelain --no-progress --atomic "*) case "${PUSH_MODE:-}" in lie) "$REALGIT" "$@"; exit 1;; fail) exit 1;; esac;; esac
exec "$REALGIT" "$@"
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

# --- a push that exits non-zero: it may have reached origin (the answer was lost) or not; the record (and the release's tag) stay, and the re-run asks origin
$F start lie >/dev/null 2>&1; commit_on feature/lie l1.txt; $F verify lie >/dev/null 2>&1
t=$($F finish --without-review lie | tok); d0=$(rev "$R" develop)
out=$(PUSH_MODE=lie $F finish --without-review lie --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ "$(rev "$O" develop)" != "$d0" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-lie.json" ] && grep -q "origin may hold the merge anyway" <<<"$out" && ! grep -q "nothing was changed locally or on origin" <<<"$out" \
  && ok "feature: a push that reached origin but exited 1 keeps the record and says origin may hold the merge" || no "feature lie: rc=$rc $out"
out=$($F finish --without-review lie 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "was cut off" <<<"$out" && ok "the re-run asks origin and offers to complete the finish" || no "feature lie re-run: rc=$rc $out"
out=$($F finish --without-review lie --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$(rev "$O" develop)" ] && [ ! -e "$INTENT/app-feature-lie.json" ] && ok "and the finish completes: develop here is what origin has, the record is gone" || no "feature lie apply: rc=$rc $out"
$F start bad >/dev/null 2>&1; commit_on feature/bad b1.txt; $F verify bad >/dev/null 2>&1
t=$($F finish --without-review bad | tok); d0=$(rev "$R" develop); od=$(rev "$O" develop); b1=$(rev "$R" feature/bad)
out=$(PUSH_MODE=fail $F finish --without-review bad --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ "$(rev "$O" develop)" = "$od" ] && [ -f "$INTENT/app-feature-bad.json" ] && ok "feature: a push that really failed also keeps the record" || no "feature bad: rc=$rc $out"
out=$($F finish --without-review bad 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "stopped before anything reached origin" <<<"$out" && ! grep -q "was cut off" <<<"$out" && [ -f "$INTENT/app-feature-bad.json" ] && ok "the re-run finds origin unchanged and starts over with a fresh plan (the plan alone keeps the record)" || no "feature bad re-run: rc=$rc $out"
grep -qxF "  journal: takes 1 commit made with git on feature/bad (${d0:0:7}..${b1:0:7}): journaled with the deletion, so a run prepared before it still verifies" <<<"$out" \
  && ok "and the fresh plan lists the commit made with git on the feature branch, which the deletion takes into the ref journal" || no "feature bad re-run, journal line: $out"
git -C "$R" update-ref refs/heads/develop "$(jq -r '.refs[0].new' "$INTENT/app-feature-bad.json")"; out=$($F finish --without-review bad 2>&1); git -C "$R" update-ref refs/heads/develop "$d0"
grep -q "stopped before anything reached origin, though develop here holds its merge; its record is removed when this plan is applied" <<<"$out" && ok "with develop here moved to the merge by hand, the note says so" || no "feature bad, moved by hand: $out"
out=$($F finish --without-review bad --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$(rev "$O" develop)" ] && [ "$(rev "$O" develop)" != "$od" ] && [ ! -e "$INTENT/app-feature-bad.json" ] && ok "and that finish goes through" || no "feature bad apply: rc=$rc $out"
rel_ready() { # VERSION: a release branch ready to finish
  commit_on develop "r$1.txt"; $REL verify "$1" >/dev/null 2>&1
  p=$($REL start "$1" --date 2026-02-01 --allow-empty-notes 2>&1); t=$(tok <<<"$p"); $REL start "$1" --date 2026-02-01 --allow-empty-notes --plan "$t" --approved go >/dev/null 2>&1
  t=$($REL push "$1" | tok); $REL push "$1" --plan "$t" --approved go >/dev/null 2>&1
}
rel_ready 0.4.0
t=$($REL finish 0.4.0 | tok); m0=$(rev "$R" master)
out=$(PUSH_MODE=lie $REL finish 0.4.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ "$(rev "$O" refs/tags/0.4.0)" != none ] && [ "$(rev "$R" refs/tags/0.4.0)" != none ] && [ "$(rev "$R" master)" = "$m0" ] && [ -f "$INTENT/app-release-0.4.0.json" ] && grep -q "origin may hold the release anyway" <<<"$out" \
  && ok "release: a push that reached origin but exited 1 keeps the record and the local tag" || no "release lie: rc=$rc $out"
out=$($REL finish 0.4.0 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "was cut off" <<<"$out" && ok "the re-run asks origin and offers to complete the release" || no "release lie re-run: rc=$rc $out"
out=$($REL finish 0.4.0 --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$(rev "$O" refs/heads/master)" ] && [ "$(rev "$R" master)" != "$m0" ] && [ ! -e "$INTENT/app-release-0.4.0.json" ] && ok "and the release finish completes" || no "release lie apply: rc=$rc $out"
rel_ready 0.5.0
t=$($REL finish 0.5.0 | tok); m0=$(rev "$R" master)
out=$(PUSH_MODE=fail $REL finish 0.5.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ "$(rev "$O" refs/tags/0.5.0)" = none ] && [ -f "$INTENT/app-release-0.5.0.json" ] && [ "$(rev "$R" refs/tags/0.5.0)" != none ] && ok "release: a push that really failed keeps the record and the tag too" || no "release bad: rc=$rc $out"
out=$($REL finish 0.5.0 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "stopped before anything reached origin" <<<"$out" && [ -f "$INTENT/app-release-0.5.0.json" ] && [ "$(rev "$R" refs/tags/0.5.0)" != none ] && ok "the re-run finds origin unchanged and plans afresh (the plan alone keeps the tag and the record)" || no "release bad re-run: rc=$rc $out"
out=$($REL finish 0.5.0 --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$(rev "$O" refs/heads/master)" ] && [ "$(rev "$R" master)" != "$m0" ] && [ "$(rev "$O" refs/tags/0.5.0)" != none ] && [ ! -e "$INTENT/app-release-0.5.0.json" ] && ok "and that release goes through" || no "release bad apply: rc=$rc $out"
# --- completing a cut-off finish asks the push address that is origin's fetch address through origin by its name, so the settings of remote origin apply to that
# question as they do to the push (here an upload-pack and a receive-pack program without which the address does not answer); another push address is asked by
# itself, and the plan says that the settings of remote origin do not apply to it
V=$T/virt.git; M=$T/second.git; git init -q --bare "$M"
printf '#!/bin/sh\ncase $1 in *virt.git) exec git-upload-pack %s;; *) exec git-upload-pack "$1";; esac\n' "$O" > "$T/up"
printf '#!/bin/sh\ncase $1 in *virt.git) exec git-receive-pack %s;; *) exec git-receive-pack "$1";; esac\n' "$O" > "$T/rp"
chmod +x "$T/up" "$T/rp"
git -C "$R" config remote.origin.url "$V"; git -C "$R" config remote.origin.uploadpack "$T/up"; git -C "$R" config remote.origin.receivepack "$T/rp"
git -C "$R" config remote.origin.pushurl "$V"; git -C "$R" config --add remote.origin.pushurl "$M"
$F start px >/dev/null 2>&1; commit_on feature/px p1.txt; $F verify px >/dev/null 2>&1
t=$($F finish --without-review px | tok); d0=$(rev "$R" develop)
out=$(PUSH_MODE=lie $F finish --without-review px --plan "$t" --approved go 2>&1); rc=$?
[ $rc != 0 ] && [ -f "$INTENT/app-feature-px.json" ] && [ "$(rev "$O" develop)" != "$d0" ] && [ "$(rev "$M" develop)" = "$(rev "$O" develop)" ] || no "(setup) the cut-off finish of px: rc=$rc $out"
out=$($F finish --without-review px 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "was cut off" <<<"$out" \
  && grep -qxF "  asked by their address, without the settings of remote origin (remote.origin.*: a proxy, an upload-pack program), which do not apply to them: '$M'" <<<"$out" \
  && ok "completing a cut-off finish asks origin's fetch address through origin, with its settings, and says which push address was asked without them" || no "resume through origin's settings: rc=$rc $out"
out=$($F finish --without-review px --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$(rev "$O" develop)" ] && [ ! -e "$INTENT/app-feature-px.json" ] && ok "and the finish completes" || no "resume through origin's settings, apply: rc=$rc $out"
git -C "$R" config --unset-all remote.origin.pushurl; git -C "$R" config --unset remote.origin.uploadpack; git -C "$R" config --unset remote.origin.receivepack
git -C "$R" config remote.origin.url "$O"
# --- the record of a finish cut off after its push that does not name the push addresses its plan covered (no ctx.dest, as a qargi before they were bound wrote
# it) is completed with a plan of its own: the plan shows the push addresses origin has now, each asked and holding what the finish pushed, and its token covers
# them; origin's release branch is not deleted, as the record names no addresses its approval covered
rel_ready 0.6.0
t=$($REL finish 0.6.0 | tok); m0=$(rev "$R" master)
out=$(PUSH_MODE=lie $REL finish 0.6.0 --plan "$t" --approved go 2>&1); rc=$?
RF=$INTENT/app-release-0.6.0.json
[ $rc != 0 ] && [ -f "$RF" ] && jq 'del(.ctx.dest, .ctx.dest_fp)' "$RF" > "$T/x.json" && mv "$T/x.json" "$RF" || no "(setup) the cut-off finish of 0.6.0: rc=$rc $out"
out=$($REL finish 0.6.0 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -q "was cut off" <<<"$out" \
  && grep -qxF "  push addresses: '$O' (the record of the interrupted finish does not name the push addresses its plan covered: these are origin's now, each asked just now and holding what the finish pushed; the approval covers them, and origin/release/0.6.0 is not deleted)" <<<"$out" \
  && ok "a cut-off finish whose record names no push addresses is planned for the push addresses origin has now, which the plan shows" || no "resume of a record without push addresses: rc=$rc $out"
git clone -q --bare "$O" "$T/mirror.git"; git -C "$R" config remote.origin.pushurl "$T/mirror.git"
out=$($REL finish 0.6.0 --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && [ "$(rev "$R" master)" = "$m0" ] && [ -f "$RF" ] \
  && ok "its token covers those push addresses: with another push address (one that holds the push too) the completion is refused, nothing moved" || no "resume of a record without push addresses, address changed: rc=$rc $out"
git -C "$R" config --unset remote.origin.pushurl
t3=$($REL finish 0.6.0 2>&1 | tok); out=$($REL finish 0.6.0 --plan "$t3" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$(rev "$O" refs/heads/master)" ] && [ "$(rev "$R" master)" != "$m0" ] && [ ! -e "$RF" ] && [ "$(rev "$O" refs/heads/release/0.6.0)" != none ] \
  && grep -qF "note: the record of this finish does not name the push addresses of origin its plan covered: origin/release/0.6.0 is not deleted" <<<"$out" \
  && ok "and with origin as the plan showed it the finish completes, leaving origin's release branch for the lead to delete" || no "resume of a record without push addresses, apply: rc=$rc $out"
# the same for a feature finish whose record names no push addresses
$F start fy >/dev/null 2>&1; commit_on feature/fy y1.txt; $F verify fy >/dev/null 2>&1
t=$($F finish --without-review fy | tok); d0=$(rev "$R" develop)
out=$(PUSH_MODE=lie $F finish --without-review fy --plan "$t" --approved go 2>&1); rc=$?
FF=$INTENT/app-feature-fy.json
[ $rc != 0 ] && [ -f "$FF" ] && jq 'del(.ctx.dest, .ctx.dest_fp)' "$FF" > "$T/x.json" && mv "$T/x.json" "$FF" || no "(setup) the cut-off finish of fy: rc=$rc $out"
out=$($F finish --without-review fy 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && grep -qxF "  push addresses: '$O' (the record of the interrupted finish does not name the push addresses its plan covered: these are origin's now, each asked just now and holding what the finish pushed; the plan token covers them)" <<<"$out" \
  && ok "a cut-off feature finish whose record names no push addresses is planned for the push addresses origin has now" || no "feature resume of a record without push addresses: rc=$rc $out"
git -C "$R" config remote.origin.pushurl "$T/mirror.git"; git -C "$T/mirror.git" fetch -q "$O" "+refs/heads/*:refs/heads/*"
out=$($F finish --without-review fy --plan "$t2" --approved go 2>&1); rc=$?; git -C "$R" config --unset remote.origin.pushurl
[ $rc = 1 ] && grep -q "plan-stale" <<<"$out" && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$FF" ] && ok "its token covers them: with another push address the completion is refused" || no "feature resume, address changed: rc=$rc $out"
t3=$($F finish --without-review fy 2>&1 | tok); out=$($F finish --without-review fy --plan "$t3" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$(rev "$O" develop)" ] && [ ! -e "$FF" ] && ok "and with origin as the plan showed it the feature finish completes" || no "feature resume of a record without push addresses, apply: rc=$rc $out"
exit $fail
