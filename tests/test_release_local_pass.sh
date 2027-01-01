#!/usr/bin/env bash
# Release verbs do not count a suite record of another host (`remote`) where this host's pass is needed. Run: tests/test_release_local_pass.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects"
export QARGI_GH=false
REL="$DA release"
rec() { printf '%s/s/releases/lp-%s.json' "$T" "${1//\//_}"; }

elsewhere() { jq '. + {remote: {principal: "qargi-b", document: "{}", signature: "", reference: {}}}' "$(rec "$1")" > "$T/r.tmp" && mv "$T/r.tmp" "$(rec "$1")"; }
here() { jq 'del(.remote)' "$(rec "$1")" > "$T/r.tmp" && mv "$T/r.tmp" "$(rec "$1")"; }
refs() { git -C "$R" for-each-ref --format='%(refname) %(objectname)'; }
said() {
  grep -Fq "the passing run of the whole suite at ${2:0:12} was made on another host (qargi-b, by qargi feature verify --on), and such a run serves feature finish only, never a release: run the whole suite on this host (qargi release verify 0.2.0)" <<<"$1"
}
R=$T/lp; git init -q -b master "$R"; echo 0.1.0 > "$R/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n- a thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"lp", methodology:"gitflow", repo:{url:"https://github.com/acme/lp", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/lp.json"
export QARGI_PROJECT=lp

apply() { local p t; p=$($REL "$@" 2>&1); printf '%s\n' "$p"; t=$(tok <<<"$p"); [ -n "$t" ] || return 1; $REL "$@" --plan "$t" --approved go 2>&1; }

$REL verify 0.2.0 >/dev/null 2>&1 || no "(setup) verify develop"
elsewhere develop; was=$(refs)
out=$($REL status 0.2.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^no release/0.2.0 yet\. .*full suite: pass at this head' <<<"$out" && grep -q '^  note: the passing run of the whole suite at ' <<<"$out" && said "$out" "$(git -C "$R" rev-parse develop)" \
  && [ "$(refs)" = "$was" ] && ok "release status says that a pass of develop made on another host serves feature finish only, never a release" || no "status on a remote record of develop: rc=$rc $out"
out=$(apply start 0.2.0 --date 2026-03-04); rc=$?
[ $rc = 1 ] && said "$out" "$(git -C "$R" rev-parse develop)" && grep -q "qargi release verify 0.2.0), then start$" <<<"$out" && [ "$(refs)" = "$was" ] \
  && ok "release start refuses a pass of develop made on another host, names release verify and changes nothing" || no "start on a remote record: rc=$rc $out"
here develop
out=$(apply start 0.2.0 --date 2026-03-04); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/heads/release/0.2.0 >/dev/null && ok "the same record of a run of this host starts the release" || no "start on a local record: rc=$rc $out"

$REL verify 0.2.0 >/dev/null 2>&1 || no "(setup) verify release/0.2.0"
h=$(git -C "$R" rev-parse release/0.2.0)
elsewhere release/0.2.0; was=$(refs)
out=$($REL status 0.2.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^full suite: pass at this head' <<<"$out" && grep -q '^  note: the passing run of the whole suite at ' <<<"$out" && said "$out" "$h" \
  && ok "and so does release status on the release branch" || no "status on a remote record of the release branch: rc=$rc $out"
here release/0.2.0; out=$($REL status 0.2.0 2>&1)
! grep -q 'made on another host' <<<"$out" && ok "a pass of this host has no such note" || no "status on a local record: $out"
elsewhere release/0.2.0
out=$(apply finish 0.2.0); rc=$?
[ $rc = 1 ] && grep -q "^plan token: " <<<"$out" && grep -Fq "the repository has no origin, so no CI, and " <<<"$out" && said "$out" "$h" \
  && [ "$(refs)" = "$was" ] && ok "finish without origin refuses at the apply a pass made on another host and changes nothing" || no "finish no origin on a remote record: rc=$rc $out"

git clone -q --bare "$R" "$T/lp.git" && git -C "$R" remote add origin "$T/lp.git" && git -C "$R" fetch -q origin || no "(setup) origin"
was=$(refs)
out=$($REL finish 0.2.0 --ignore-checks "the forge is down" 2>&1); rc=$?
[ $rc = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -q "^qargi-refusal/1 .*\"code\":\"release-pr-checks\"" <<<"$out" \
  && grep -Fq -- "--ignore-checks also needs a passing run of the whole suite on this host at exactly the head that is released, and " <<<"$out" && said "$out" "$h" \
  && [ "$(refs)" = "$was" ] && ok "finish --ignore-checks refuses a pass made on another host (release-pr-checks) and gives no token" || no "ignore-checks on a remote record: rc=$rc $out"
here release/0.2.0
out=$($REL finish 0.2.0 --ignore-checks "the forge is down" 2>&1); rc=$?; t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "ignored on your word: the forge is down (the whole suite passed at ${h:0:12}" <<<"$out" \
  && ok "the record of a run of this host gives the plan as before" || no "ignore-checks on a local record: rc=$rc $out"

elsewhere release/0.2.0; was=$(refs)
out=$($REL finish 0.2.0 --ignore-checks "the forge is down" --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && said "$out" "$h" && [ "$(refs)" = "$was" ] && ok "and a record that turned remote after the plan is refused at the apply" || no "ignore-checks apply on a remote record: rc=$rc $out"
here release/0.2.0
git -C "$R" remote remove origin
out=$(apply finish 0.2.0); rc=$?
[ $rc = 0 ] && git -C "$R" rev-parse -q --verify refs/tags/0.2.0 >/dev/null && grep -q "the local whole-suite run stands in" <<<"$out" \
  && ok "without origin the record of a run of this host finishes the release as before" || no "finish no origin on a local record: rc=$rc $out"

shellcheck -x -S warning tests/test_release_local_pass.sh >/dev/null 2>&1 && ok "shellcheck clean" || no "shellcheck"
rm -rf "$T"; exit $fail
