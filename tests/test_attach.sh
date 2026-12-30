#!/usr/bin/env bash
# qargi project attach: reads an existing repository, changes nothing in it, stores the answers only after approval.
# Run: tests/test_attach.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s
unset QARGI_PROJECT
mkdir -p "$HOME" "$T/c"
G="git -c user.name=t -c user.email=t@example.net"
R=$T/repo; git init -q -b main "$R"
printf 'test:\n\t@true\n' > "$R/Makefile"; echo 1.2.3 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
$G -C "$R" add -A && $G -C "$R" commit -q -m one && git -C "$R" tag v1.2.3 && git -C "$R" remote add origin git@github.com:acme/Widget-Tool.git
before=$(git -C "$R" status --porcelain; git -C "$R" for-each-ref; find "$R" -path "$R/.git" -prune -o -type f -print | sort | xargs cat | sha256sum)

out=$($DA project attach "$R" 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
[ -n "$tok" ] && grep -q "test command: make test" <<<"$out" && grep -q "version: VERSION 1.2.3" <<<"$out" && grep -q "(v<semver>)" <<<"$out" && ok "attach reads the test command, version and tag pattern" || no "detect: $out"
grep -q '"url": "https://github.com/acme/Widget-Tool"' <<<"$out" && grep -q '"project": "widgettool"' <<<"$out" && ok "the remote becomes an https URL and the name a project token" || no "answers: $out"
grep -q -- "- branch: develop" <<<"$out" && grep -q -- "- file: CONTRIBUTING.md" <<<"$out" && ! grep -q -- "- file: CHANGELOG.md" <<<"$out" && ok "the gaps name what is missing and not what is there" || no "gaps: $out"
[ ! -e "$T/c/projects/widgettool.json" ] && ok "showing the plan stores nothing" || no "stored without approval"
$DA project attach "$R" --plan deadbeef0000 --approved go >/dev/null 2>&1 && no "a wrong plan token was accepted" || ok "a wrong plan token is refused"
$DA project attach "$R" --plan "$tok" --approved "go ahead" >/dev/null 2>&1 && jq -e '.project == "widgettool" and .methodology == "gitflow" and .repo.path != ""' "$T/c/projects/widgettool.json" >/dev/null && ok "with the token and an approval the answers are stored" || no "store: $($DA project attach "$R" --plan "$tok" --approved x 2>&1)"
[ "$(stat -c %a "$T/c/projects/widgettool.json")" = 600 ] && ok "the stored file is private" || no "mode"
$DA project attach "$R" --plan "$tok" --approved "go ahead" >/dev/null 2>&1 && no "an existing project was replaced" || ok "an existing project is not replaced without --force"
after=$(git -C "$R" status --porcelain; git -C "$R" for-each-ref; find "$R" -path "$R/.git" -prune -o -type f -print | sort | xargs cat | sha256sum)
[ "$before" = "$after" ] && ok "the repository is exactly as it was" || no "the repository changed"
$DA project show widgettool >/dev/null 2>&1 && $DA project validate widgettool >/dev/null 2>&1 && ok "the stored answers validate" || no "validate"

# a repository with its own .claude/skills: a hint after the gaps, nothing else
mkdir -p "$R/.claude/skills/one" "$R/.claude/skills/two" "$R/.claude/skills/not-a-skill"; echo x > "$R/.claude/skills/one/SKILL.md"; echo x > "$R/.claude/skills/two/SKILL.md"
out=$($DA project attach "$R" 2>&1)
grep -qx "repo has its own .claude/skills (2 skills): qargi packs link widgettool offers to use the library's instead and shows which are new" <<<"$out" && ok "own skills in the repository get a hint naming the project" || no "hint: $out"
[ "$(grep -n "^repo has its own" <<<"$out" | cut -d: -f1)" -gt "$(grep -n -- "^gaps against" <<<"$out" | cut -d: -f1)" ] && ok "the hint comes after the gaps" || no "hint position"
rm -rf "$R/.claude"; out=$($DA project attach "$R" 2>&1)
! grep -q "repo has its own" <<<"$out" && ok "no hint without skills" || no "hint without skills"
mkdir -p "$T/elsewhere/s/one" "$R/.claude"; echo x > "$T/elsewhere/s/one/SKILL.md"; ln -s "$T/elsewhere/s" "$R/.claude/skills"
out=$($DA project attach "$R" 2>&1)
! grep -q "repo has its own" <<<"$out" && ok "a symlinked .claude/skills gets no hint" || no "hint for a symlink"
rm -rf "$R/.claude"
after=$(git -C "$R" status --porcelain; git -C "$R" for-each-ref; find "$R" -path "$R/.git" -prune -o -type f -print | sort | xargs cat | sha256sum)
[ "$before" = "$after" ] && ok "the hint changed nothing in the repository" || no "repository changed by the hint"

# declared gates are shown next to the test command: attach (stored project) and project show (standard error, so the JSON stays pipeable)
out=$($DA project attach "$R" 2>&1); ! grep -q "declared gates" <<<"$out" && ok "gates: without gates attach prints no gates" || no "gates absent: $out"
out=$($DA project show widgettool 2>&1 >/dev/null); [ -z "$out" ] && ok "gates: without gates project show prints only the JSON" || no "show absent: $out"
jq '.gates = [{name:"lint",command:"make lint",tier:"feature"},{name:"unit",command:["make","check"],tier:"feature"},{name:"pack",command:"make pack",tier:"release"}]' "$T/c/projects/widgettool.json" > "$T/g.json" && cp "$T/g.json" "$T/c/projects/widgettool.json"
out=$($DA project attach "$R" 2>&1)
grep -q "^test command: make test" <<<"$out" && grep -q "^declared gates (they replace the test command: feature verify and release verify run them in order and stop at the first failure):" <<<"$out" \
  && grep -qx "  feature  lint  make lint" <<<"$out" && grep -qx "  feature  unit  make check" <<<"$out" && grep -qx "  release  pack  make pack" <<<"$out" \
  && [ "$(grep -n "^declared gates" <<<"$out" | cut -d: -f1)" -gt "$(grep -n "^test command:" <<<"$out" | cut -d: -f1)" ] && ok "gates: attach lists the declared gates after the test command (tier, name, command)" || no "gates attach: $out"
[ "$(grep -c "^  [a-z]*  [a-z]*  " <<<"$out")" = 3 ] && ok "gates: one line per gate, feature tier first" || no "gates lines: $out"
$DA project show widgettool 2>"$T/show.err" | jq -e '.gates | length == 3' >/dev/null && grep -qx "  release  pack  make pack" "$T/show.err" && grep -q "^declared gates (they replace the test command" "$T/show.err" && ok "gates: project show keeps the JSON on standard output and names the gates on standard error" || no "gates show: $(cat "$T/show.err")"
jq '.gates[0].tier = "nope"' "$T/c/projects/widgettool.json" > "$T/g.json" && cp "$T/g.json" "$T/c/projects/widgettool.json"
out=$($DA project attach "$R" 2>&1); ! grep -q "declared gates" <<<"$out" && ok "gates: gates that are not valid are not listed (validate reports them)" || no "gates invalid: $out"
jq 'del(.gates)' "$T/c/projects/widgettool.json" > "$T/g.json" && cp "$T/g.json" "$T/c/projects/widgettool.json"

# no remote, no tests: it asks instead of guessing
N=$T/bare; git init -q -b trunk "$N"; $G -C "$N" commit -q --allow-empty -m x
out=$($DA project attach "$N" --name plain 2>&1)
grep -q "repo.url: the repository has no origin remote, so none is stored" <<<"$out" && grep -q "test_command: no test command was recognised" <<<"$out" && ok "what it cannot determine becomes a question" || no "questions: $out"
tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
tok=$($DA project attach "$N" --name nourl 2>&1 | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p')
$DA project attach "$N" --name nourl --plan "$tok" --approved go >/dev/null 2>&1; [ "$(jq -c .repo.url "$T/c/projects/nourl.json")" = '""' ] && ok "without a remote it stores an empty repository URL, never a placeholder" || no "no url: $(cat "$T/c/projects/nourl.json" 2>&1)"
out=$($DA project attach "$N" --name plain --url https://github.com/acme/plain 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA project attach "$N" --name plain --url https://github.com/acme/plain --plan "$tok" --approved go >/dev/null 2>&1 && ok "--url supplies the missing remote" || no "url"
$DA project attach "$T" >/dev/null 2>&1 && no "a directory that is not a repository was attached" || ok "a directory that is not a repository is refused"

# an address that holds a sign-in: refused as origin and as --url, and the secret is in no output and in no file of qargi
K=$T/signed; git init -q -b main "$K"; $G -C "$K" commit -q --allow-empty -m x; git -C "$K" remote add origin x
clean() { ! grep -q s3cr3t <<<"$out" && ! grep -rqs s3cr3t "$T/c" "$T/s" "$HOME"; }
refused() { [ $rc = 1 ] && grep -qF "[repo-url-sign-in]" <<<"$out" && ! grep -q "^plan token" <<<"$out" && clean; }
for u in https://me:s3cr3t@example.net/acme/x.git https://s3cr3t@example.net/acme/x HTTPS://me:s3cr3t@example.net https://me:s3cr3t/a@example.net/x 'https://example.net/x?private_token=s3cr3t' ssh://me:s3cr3t@example.net/x \
         https::https://me:s3cr3t@example.net/x ftp://s3cr3t@example.net/x https://example.net/x#s3cr3t ssh://me%3As3cr3t@example.net/x me:s3cr3t@example.net:acme/x me:s3cr3t@example.net/acme/x; do
  git -C "$K" remote set-url origin "$u"; w=${u//s3cr3t/SECRET}
  out=$($DA project attach "$K" 2>&1); rc=$?; refused && ok "origin $w is refused, and not shown" || no "origin $w: rc=$rc $out"
  out=$($DA project attach "$K" --name signed --plan 0123456789ab --approved go 2>&1); rc=$?; refused && [ ! -e "$T/c/projects/signed.json" ] && ok "with words too, and nothing is stored" || no "origin $w, approved: rc=$rc $out"
  git -C "$K" remote set-url origin https://example.net/acme/x
  out=$($DA project attach "$K" --name signed --url "$u" 2>&1); rc=$?; refused && ok "--url $w is refused, and not shown" || no "--url $w: rc=$rc $out"
done
for u in git@example.net:acme/x.git ssh://git@example.net/acme/x git+ssh://git@example.net/x 'ssh://[::1]/x' https://example.net:8443/@scope/x /srv/x@y.git example.net:/srv/x@y example.net:x/y@z '[::1]:x' ../x; do
  git -C "$K" remote set-url origin "$u"; out=$($DA project attach "$K" --name signed 2>&1); grep -q "^plan token" <<<"$out" && ok "$u holds none" || no "$u: $out"
done
git -C "$K" remote set-url origin https://me:s3cr3t@example.net/acme/x
A=(project attach "$K" --name signed --url https://example.net/acme/x)
out=$($DA "${A[@]}" 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out"); out+=$($DA "${A[@]}" --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 0 ] && clean && [ "$(jq -r .repo.url "$T/c/projects/signed.json")" = https://example.net/acme/x ]; } && ok "a plain --url beside such an origin is stored, and the origin is not shown" || no "plain --url: rc=$rc $out"
jq '.repo.url = "https://me:s3cr3t@example.net/acme/x"' "$T/c/projects/signed.json" > "$T/g.json" && cp "$T/g.json" "$T/c/projects/signed.json"
out=$($DA "${A[@]}" 2>&1); rc=$?; { [ $rc = 1 ] && grep -qF "[repo-url-sign-in]" <<<"$out" && ! grep -q s3cr3t <<<"$out"; } && ok "one in the stored answers is not shown either" || no "stored: rc=$rc $out"
out=$($DA project set signed repo.url https://example.net/acme/x 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "^was: (an address with a sign-in, not shown)" <<<"$out" && clean; } && ok "and project set takes it out without printing or logging it" || no "set: rc=$rc $out; $(grep -rl s3cr3t "$T/c" "$T/s")"
# the other verbs that store an address
E=$T/entry; mkdir "$E"; plain=$(cat "$T/c/projects/signed.json")
for u in https://me:s3cr3t@example.net/acme/x https://s3cr3t@example.net/acme/x 'https://example.net/x?private_token=s3cr3t' ssh://me:s3cr3t@example.net/x; do
  w=${u//s3cr3t/SECRET}
  jq --arg u "$u" '.project = "entry" | del(.id) | .repo.path = "/srv/entry" | .repo.url = $u' <<<"$plain" > "$E/a.json"
  out=$($DA project init entry --answers "$E/a.json" 2>&1); rc=$?; refused && [ ! -e "$T/c/projects/entry.json" ] && ok "init with $w is refused" || no "init $w: rc=$rc $out"
  out=$($DA project new made --dir "$E/n" --url "$u" 2>&1); rc=$?; refused && ok "new --url $w is refused" || no "new $w: rc=$rc $out"
  out=$($DA project new made --dir "$E/n" --url "$u" --plan 0123456789ab --approved go 2>&1); rc=$?; refused && [ ! -e "$E/n" ] && ok "with words too, and nothing is made" || no "new $w, approved: rc=$rc $out"
  out=$($DA project set signed repo.url "$u" 2>&1); rc=$?; refused && ok "set repo.url $w is refused" || no "set $w: rc=$rc $out"
  out=$($DA project set signed repo "$(jq -c --arg u "$u" '.repo | .url = $u' <<<"$plain")" 2>&1); rc=$?
  refused && [ "$(cat "$T/c/projects/signed.json")" = "$plain" ] && ok "and as a part of repo, with nothing changed" || no "set repo $w: rc=$rc $out"
done
jq '.repo.url = "https://example.net/acme/entry"' "$E/a.json" > "$E/b.json"; out=$($DA project init entry --answers "$E/b.json" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .repo.url "$T/c/projects/entry.json")" = https://example.net/acme/entry ]; } && ok "init with the plain address stores it" || no "init plain: rc=$rc $out"
jq '.repo.url = "https://me:s3cr3t@example.net/acme/x"' <<<"$plain" > "$T/c/projects/signed.json"
{ $DA project show signed && $DA project validate signed && $DA project set signed budget_cents 700; } >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .repo.url "$T/c/projects/signed.json")" = https://me:s3cr3t@example.net/acme/x ]; } && ok "one stored earlier is read, and another answer is set beside it" || no "old one: rc=$rc"
out=$($DA project set signed repo.url https://example.net/acme/x 2>&1); rc=$?; [ $rc = 0 ] && clean && ok "and the plain address replaces it" || no "replace: rc=$rc $out"

# detection reads the integration branch, not the checked-out working tree
S=$T/feat; git init -q -b master "$S"; mkdir -p "$S/.github/workflows"
printf 'test:\n\t@true\n' > "$S/Makefile"; echo 0.1.0 > "$S/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$S/CHANGELOG.md"
printf 'on: push\n' > "$S/.github/workflows/ci.yml"
$G -C "$S" add -A && $G -C "$S" commit -q -m base && git -C "$S" branch develop && git -C "$S" checkout -q -b feature/x develop
git -C "$S" remote add origin https://github.com/acme/feat.git
$G -C "$S" rm -q -r .github CHANGELOG.md && $G -C "$S" commit -q -m "drop ci and changelog on the feature"
out=$($DA project attach "$S" 2>&1)
grep -q "^read from: develop (the methodology's integration branch develop" <<<"$out" && grep -q "checked-out branch is feature/x" <<<"$out" && ok "attach says which ref it read" || no "ref: $out"
grep -q "CI workflows: ci.yml" <<<"$out" && ! grep -q -- "- ci:" <<<"$out" && ! grep -q -- "- file: CHANGELOG.md" <<<"$out" && ok "CI and changelog come from develop, not the feature checkout" || no "tree: $out"
printf 'dirty\n' > "$S/Makefile"; out=$($DA project attach "$S" 2>&1)
grep -q "test command: make test" <<<"$out" && ok "uncommitted changes in the working tree are not read" || no "dirty: $out"
git -C "$S" checkout -q -- Makefile
git -C "$S" branch -D develop -q; out=$($DA project attach "$S" 2>&1)
grep -q "^read from: master (the default branch master" <<<"$out" && grep -q -- "- ci:" <<<"$out" || { grep -q "CI workflows: ci.yml" <<<"$out" && grep -q "^read from: master" <<<"$out"; } && ok "without develop it falls back to the default branch" || no "fallback: $out"
git -C "$S" branch develop master

# the remote as read and the normalised url
out=$($DA project attach "$R" 2>&1)
grep -q "remote (origin as read): git@github.com:acme/Widget-Tool.git" <<<"$out" && grep -q "repo.url (normalised to https.*): https://github.com/acme/Widget-Tool$" <<<"$out" && ok "the origin as read and the normalised url are both printed" || no "remote: $out"
git -C "$S" remote set-url origin https://github.com/acme/feat
out=$($DA project attach "$S" 2>&1)
! grep -q "normalised" <<<"$out" && ok "no normalisation note when the origin is already the url" || no "note: $out"

# answers already stored: say so, diff, list missing fields, no plan token; --force keeps what cannot be detected
$DA project template feat | jq '.repo.url = "https://github.com/old/feat" | .repo.long_lived = ["master"] | .roles.build.model = "claude-opus-5-5" | .roles.build.effort = "low"
  | .memory = {memory_store: "memstore_keep", reference_store: "memstore_refkeep"} | .budget_cents = 900 | .cloud = {profile: "keepprof", workspace_id: "wrkspc_keep0123456789"} | .methodology = "gitflow"' > "$T/feat.json"
$DA project init feat --answers "$T/feat.json" >/dev/null 2>&1 || no "init feat"
out=$($DA project attach "$S" 2>&1)
grep -q "^ALREADY STORED" <<<"$out" && grep -q 'repo.url: stored "https://github.com/old/feat", detected "https://github.com/acme/feat"' <<<"$out" && grep -q 'repo.long_lived: stored "master", detected "master,develop"' <<<"$out" && ok "stored answers are announced with a diff of the detected values" || no "diff: $out"
grep -q -- "- test_command" <<<"$out" && ! grep -q "models\|roles.build.model: stored" <<<"$out" && ok "fields the schema wants and the file lacks are listed; undetected ones are not diffed" || no "missing: $out"
! grep -q "^plan token" <<<"$out" && ! grep -q "stored answers would be" <<<"$out" && ok "no plan token for an apply that would be refused" || no "token shown: $out"
before=$(cat "$T/c/projects/feat.json"); $DA project attach "$S" --plan x --approved go >/dev/null 2>&1 && no "applied without --force" || ok "approving without --force is refused"
[ "$before" = "$(cat "$T/c/projects/feat.json")" ] && ok "without --force nothing is stored" || no "stored changed"
out=$($DA project attach "$S" --force 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
[ -n "$tok" ] && grep -q "memstore_keep" <<<"$out" && ok "with --force the plan has a token and keeps the stored values" || no "force plan: $out"
$DA project attach "$S" --force --plan "$tok" --approved go >/dev/null 2>&1 || no "force apply"
jq -e '.roles.build.model == "claude-opus-5-5" and .roles.build.effort == "low" and .memory.memory_store == "memstore_keep" and .memory.reference_store == "memstore_refkeep"
  and .budget_cents == 900 and .cloud.workspace_id == "wrkspc_keep0123456789" and .repo.url == "https://github.com/acme/feat" and .repo.long_lived == ["master","develop"]
  and .test_command == "make test"' "$T/c/projects/feat.json" >/dev/null && ok "--force changes only the detected fields and keeps roles, cloud, memory and budget" || no "forced: $(cat "$T/c/projects/feat.json")"
out=$($DA project attach "$S" 2>&1)
grep -q "no difference" <<<"$out" && ! grep -q "wants and the stored file lacks" <<<"$out" && ok "after --force stored and detected agree" || no "again: $out"
rm -rf "$T"
exit $fail
