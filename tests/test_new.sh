#!/usr/bin/env bash
# qargi project new: plan first, then the directory, the repository, the branches and the generic files.
# Run: tests/test_new.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
unset QARGI_PROJECT
mkdir -p "$HOME" "$T/c"
D=$T/acme

out=$($DA project new acme --dir "$D" --param test_command="make check" 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
[ -n "$tok" ] && grep -q "^    CHANGELOG.md" <<<"$out" && grep -q "github-release .*can be done for you" <<<"$out" && ok "the plan lists the files and the deployment options" || no "plan: $out"
[ ! -e "$D" ] && ok "showing the plan creates nothing" || no "created without approval"
$DA project new acme --dir "$D" --param test_command="make check" --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || ok "a wrong plan token is refused"
[ ! -e "$D" ] && ok "and creates nothing" || no "created on a wrong token"
$DA project new acme --dir "$D" --param test_command="make test" --plan "$tok" --approved go >/dev/null 2>&1 && no "options changed after the plan" || ok "the plan covers the options: a changed one is refused"

out=$($DA project new acme --dir "$D" --param test_command="make check" --deployment github-release --plan "$tok" --approved go 2>&1) && no "a changed --deployment was accepted with the old token" || ok "adding an option changes the plan"
out=$($DA project new acme --dir "$D" --param test_command="make check" --deployment github-release 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
out=$($DA project new acme --dir "$D" --param test_command="make check" --deployment github-release --plan "$tok" --approved "go ahead" 2>&1); rc=$?
[ $rc = 0 ] && [ -d "$D/.git" ] && ok "with the token and an approval the project is created" || no "create rc=$rc: $out"
[ "$(git -C "$D" branch --show-current)" = develop ] && git -C "$D" rev-parse -q --verify master >/dev/null && ok "master and develop exist and work starts on develop" || no "branches: $(git -C "$D" branch -a)"
[ "$(git -C "$D" log --oneline | wc -l)" = 1 ] && [ -z "$(git -C "$D" status --porcelain)" ] && ok "one first commit and a clean tree" || no "history"
grep -q 'run: make check' "$D/.github/workflows/test.yml" && grep -qx '0.1.0' "$D/VERSION" && ok "the parameters are filled in" || no "params"
# the one mention: the two lines of the CI workflow that the release check of a GitHub repository reads
grep -rhiE '(^|[^[:alnum:]])qargi([^[:alnum:]]|$)' "$D" --exclude-dir=.git | grep -vE '^(# qargi-release-checks: \["test"\]|run-name: .*qargi release PR \{0\} into \{1\} at \{2\})' | grep -q . && no "the project mentions qargi" || ok "nothing in the project mentions qargi but the two lines of the release check"
[ "$(grep -c '^# qargi-release-checks: ' "$D/.github/workflows/test.yml")" = 1 ] && [ "$(grep -c '^run-name: ' "$D/.github/workflows/test.yml")" = 1 ] && grep -qxF "$(python3 -I "$ROOT/lib/release_pr.py" run-name)" "$D/.github/workflows/test.yml" \
  && ok "the new project's workflow has the release-checks line and the run-name line that a release on GitHub reads" || no "release lines: $(grep -n 'qargi\|run-name' "$D/.github/workflows/test.yml")"
[ "$(head -1 "$D/CLAUDE.md")" = "@AGENTS.md" ] && grep -qx '## Development environment' "$D/AGENTS.md" && grep -q '`make bootstrap`' "$D/AGENTS.md" && grep -q '`make -n bootstrap`' "$D/AGENTS.md" \
  && grep -q '`make doctor`' "$D/AGENTS.md" && grep -q '`make check`' "$D/AGENTS.md" && ok "CLAUDE.md imports AGENTS.md, which has the Development environment section with the project's commands" || no "AGENTS.md: $(cat "$D/AGENTS.md")"
dout=$(make -C "$D" doctor 2>&1); drc=$?
[ "$drc" != 0 ] && grep -q '^missing: ' <<<"$dout" && make -C "$D" bootstrap 2>&1 | grep -q 'nothing is installed yet' && ok "the doctor stub exits non-zero with a missing line until it is filled in; the bootstrap stub says what to fill in" || no "stubs: rc=$drc $dout"
ev=$($DA env show --repo "$D" 2>&1)
grep -q "^section:.*AGENTS.md" <<<"$ev" && grep -q "^bootstrap:.*make bootstrap" <<<"$ev" && ! grep -q "^gap:" <<<"$ev" && ok "env show finds the section and the targets of a new project and no gap" || no "env show: $ev"
grep -q "gh release create" <<<"$out" && ok "the chosen deployment's instructions are printed" || no "instructions: $out"
[ ! -e "$T/c/projects/acme.json" ] && grep -q "no --url" <<<"$($DA project new other --dir "$T/o" 2>&1)" && ok "without --url no answers are stored" || no "answers stored without a url"

$DA project new acme --dir "$D" >/dev/null 2>&1 && no "an existing directory was reused" || ok "a directory that is not empty is refused"
mkdir "$T/empty"; $DA project new e1 --dir "$T/empty" >/dev/null 2>&1 && ok "an empty existing directory is accepted" || no "empty dir"
$DA project new Bad >/dev/null 2>&1 && no "a bad name was accepted" || ok "a malformed name is refused"
$DA project new zz --dir "$T/zz" --deployment nosuch >/dev/null 2>&1 && no "an unknown deployment option was accepted" || ok "an unknown deployment option is refused"

# with a URL the answers are stored too, and they validate
out=$($DA project new widget --dir "$T/widget" --url https://github.com/acme/widget 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA project new widget --dir "$T/widget" --url https://github.com/acme/widget --plan "$tok" --approved go >"$T/widget.out" 2>&1 \
  && jq -e '.project == "widget" and .repo.url == "https://github.com/acme/widget" and (.repo.long_lived | index("develop"))' "$T/c/projects/widget.json" >/dev/null \
  && $DA project validate widget >/dev/null 2>&1 && ok "with --url the answers are stored and validate" || no "url store"
# the set-up question: does a push to develop deploy or publish something. The plan and the end ask it until --develop-deploys answers it
q="does a push to the develop branch of widget deploy or publish anything"
grep -q 'question for the owner, once: does a push to develop deploy or publish anything? answer it with --develop-deploys yes|no' <<<"$out" && grep -q "$q" "$T/widget.out" \
  && grep -qxF "  no:  qargi project set widget branches.develop_deploys false   (prints a plan, which the owner's words apply)" "$T/widget.out" \
  && jq -e '(.branches // {}) | has("develop_deploys") | not' "$T/c/projects/widget.json" >/dev/null && ok "without the set-up answer the plan and the end ask for it, and nothing is stored for it" || no "set-up question: $out $(cat "$T/widget.out")"
for a in yes no; do
  new="project new dd$a --dir $T/dd$a --url https://github.com/acme/dd$a"
  t0=$($DA $new 2>&1 | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
  $DA $new --develop-deploys $a --plan "$t0" --approved go >/dev/null 2>&1 && no "a plan without the set-up answer covered the answer $a" || ok "the plan token covers the set-up answer ($a)"
  t1=$($DA $new --develop-deploys $a 2>&1 | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
  out=$($DA $new --develop-deploys $a --plan "$t1" --approved "the owner said $a" 2>&1); rc=$?
  want=$([ $a = yes ] && echo true || echo false)
  [ $rc = 0 ] && [ "$(jq -c .branches "$T/c/projects/dd$a.json")" = "{\"develop_deploys\":$want}" ] && ! grep -q 'question for the owner' <<<"$out" && ok "--develop-deploys $a is stored with the project, and nothing asks again" || no "$a: rc=$rc $out"
done
[ "$(jq -r 'select(.verb == "project:push-grant") | .approved + "|" + (.detail | split(" ") | .[0:2] | join(" "))' "$T/s/audit.log")" = "the owner said no|ddno branches.develop_deploys" ] \
  && ok "the answer no is recorded with the owner's words, the answer yes needs none" || no "grant lines: $(grep push-grant "$T/s/audit.log")"
for bad in "--develop-deploys maybe --url https://github.com/acme/x" "--develop-deploys no" "--develop-deploys no --methodology plain --url https://github.com/acme/x"; do
  $DA project new xx --dir "$T/xx" $bad >/dev/null 2>&1; [ $? = 2 ] && [ ! -e "$T/xx" ] && ok "project new $bad is a usage error" || no "accepted: $bad"
done
$DA project new pl --dir "$T/pl" --methodology plain --url https://github.com/acme/pl 2>&1 | grep -q 'deploy or publish' && no "a project without develop was asked" || ok "a project without a develop branch is not asked"
jq '.project = "ini" | del(.id)' "$T/c/projects/ddyes.json" > "$T/ini.json"
out=$($DA project init ini --answers "$T/ini.json" 2>&1) && ! grep -q 'question for the owner' <<<"$out" && [ "$(jq .branches.develop_deploys "$T/c/projects/ini.json")" = true ] && ok "project init takes the answer yes from the file" || no "init yes: $out"
jq '.project = "inn" | del(.id) | .branches.develop_deploys = false' "$T/c/projects/ddyes.json" > "$T/inn.json"
out=$($DA project init inn --answers "$T/inn.json" 2>&1) && no "project init stored the answer no without the owner's words" || ok "project init stores no answer no: it takes the owner's words"
jq '.project = "inq" | del(.id, .branches)' "$T/c/projects/ddyes.json" > "$T/inq.json"
out=$($DA project init inq --answers "$T/inq.json" 2>&1) && grep -q 'does a push to the develop branch of inq deploy' <<<"$out" && ok "project init asks when the file does not answer" || no "init question: $out"
jq -e 'has("gates") | not' "$T/c/projects/widget.json" >/dev/null && ok "without --param gates no gates are stored" || no "gates stored without being given"

# --param gates=JSON: the files name the gates, so the stored answers declare them too (feature verify and the CI scan read the answers)
GJ='[{"name":"lint","command":"make lint","tier":"feature"},{"name":"pack","command":["make","pack it"],"tier":"release"}]'
out=$($DA project new gw --dir "$T/gw" --url https://github.com/acme/gw --param "gates=$GJ" 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA project new gw --dir "$T/gw" --url https://github.com/acme/gw --param "gates=$GJ" --plan "$tok" --approved go >/dev/null 2>&1 \
  && grep -qx '  gate2:' "$T/gw/.github/workflows/test.yml" \
  && grep -qx '# qargi-release-checks: \["lint", "pack"\]' "$T/gw/.github/workflows/test.yml" && grep -qxF "$(python3 -I "$ROOT/lib/release_pr.py" run-name)" "$T/gw/.github/workflows/test.yml" \
  && jq -e --argjson g "$GJ" '.gates == $g' "$T/c/projects/gw.json" >/dev/null && $DA project validate gw >/dev/null 2>&1 \
  && ok "project new --param gates stores the gates in the answers, as the files name them" || no "gates not stored: $(jq -c .gates "$T/c/projects/gw.json" 2>&1)"
[ -z "$(python3 "$ROOT/lib/gates.py" scan "$T/c/projects/gw.json" "$T/gw")" ] && ok "the CI scan reads the stored gates and finds every job of the new project matched" || no "scan: $(python3 "$ROOT/lib/gates.py" scan "$T/c/projects/gw.json" "$T/gw")"
$DA project new gx --dir "$T/gx" --url https://github.com/acme/gx --param 'gates=[{"name":"a"}]' >/dev/null 2>&1 && no "invalid gates were accepted by project new" || ok "invalid gates are refused by project new before anything is created"
[ ! -e "$T/gx" ] && [ ! -e "$T/c/projects/gx.json" ] && ok "and nothing is created or stored" || no "gx created"
rm -rf "$T"
exit $fail
