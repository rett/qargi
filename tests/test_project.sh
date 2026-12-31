#!/usr/bin/env bash
# Table tests for `qargi project validate|set` (no API). Run: tests/test_project.sh
set -u
# PART picks what runs (tests/suite.txt runs each as a step beside the others; tests/test_ci.py checks that each is named once). validate: the table of
# validate cases; set: the checks of the answers, gated keys, set, unset and init; env: verify.environment, the project id and the checked writer of
# the answers with its locks; link: link, unlink, remove and a repository without a remote. Every part runs the setup above its blocks; without PART, all of them.
PARTS="validate set env link"
PART=${1:-all}
[[ $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_project.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }   # a name not in PARTS stops the test
cd "$(dirname "$0")/.." || exit 1
export ROOT=$PWD   # exported: a few cases source lib/lib.sh in a child shell
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); mkdir -p "$T/h"; export HOME=$T/h QARGI_CONF=$T/c QARGI_STATE=$T/s
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
DA="$ROOT/bin/qargi"; fail=0; HANDSEAL=$ROOT/tests/handseal.py
base=$($DA project template demo | jq '.repo.url="https://github.com/example/demo"')
chk() { # name expected(0|1) jq-filter
  local f=$T/a.json; jq "$3" <<<"$base" > "$f"
  $DA project validate "$f" >/dev/null 2>&1; local rc=$?
  if [ "$rc" = "$2" ]; then echo "ok   $1"; else echo "FAIL $1 (exit $rc, wanted $2)"; fail=1; fi
}
# the helpers of the parts below: the tool the callers of set run, and the report and set helpers of the verify.environment and project id cases; VR: their repository
PROJECT_TOOL=$ROOT/bin/qargi
project_unset() { (cd "$T" && "$PROJECT_TOOL" project unset "$@"); }
vok() { echo "ok   $1"; }
vno() { echo "FAIL $1${2:+: $2}"; fail=1; }
VST=$T/s/verify-env.json; VAL=$T/s/audit.log
vsnap() { sha256sum "$T/c/projects/$1.json" "$VST" 2>/dev/null | cut -d' ' -f1 | paste -sd' '; }
vans() { jq -cS 'if (.verify | type) == "object" then .verify.environment else "no verify" end' "$T/c/projects/$1.json"; }       # the answers' declaration
vent() { jq -c --arg n "$1" '.projects[$n] | if . == null then "no entry" else .declared end' "$VST" 2>/dev/null || echo "no state"; }                                  # the approved declaration
vtok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
# the callers of set belong to the scratch fixture even when this test runs from an active member clone (set of verify.environment is refused in a member run,
# as unset is); the member cases below keep their run directory and mark
vset() { (cd "$T" && "$PROJECT_TOOL" project set "$@"); }
# a member's run directory, and a copy of lib/ whose marshal_refs.py cannot be imported: for the cases of the set and env parts that a member must not run
mkdir -p "$T/mrun/clone"; : > "$T/mrun/ability"; : > "$T/mrun/refs.before"
cp -r "$ROOT/lib" "$T/lib2"; printf 'raise RuntimeError("broken")\n' > "$T/lib2/marshal_refs.py"
VR=$T/vattrepo; git init -q -b main "$VR"; echo x > "$VR/README"; git -C "$VR" add -A; git -C "$VR" -c user.name=t -c user.email=t@example.net commit -q -m one
if part validate; then
chk "valid template"                0 '.'
chk "placeholder repo url"          1 '.repo.url="https://github.com/OWNER/REPO"'
L='.repo.path="/srv/demo" | .repo.url=""'
chk "no repo url: a local repository"         0 "$L"
chk "no repo url: a local runtime only"       0 "$L"' | .models.provider={local:"claude-code"}'
chk "no repo url: a name that serves local only" 0 "$L"' | .models.provider="claude-code"'
chk "no repo url: a cloud runtime"            1 "$L"' | .models.provider={local:"claude-code",cloud:"claude-platform"}'
chk "no repo url: a family that serves cloud" 1 "$L"' | .models.provider="claude"'
chk "no repo url: a provider that is not known" 1 "$L"' | .models.provider="nosuch"'
chk "no repo url: and no repo.path"           1 "$L"' | .repo.path=""'
chk "repo.url: null"                          1 "$L"' | .repo.url=null'
chk "repo.url: absent"                        1 "$L"' | del(.repo.url)'
chk "no long-lived branches"        1 '.repo.long_lived=[]'
chk "repo.detached: a branch name"  0 '.repo.detached=["docs-site","site/pages"]'
chk "repo.detached: not a list"     1 '.repo.detached="docs-site"'
chk "repo.detached: a git-flow name" 1 '.repo.detached=["develop"]'
chk "repo.detached: a feature name" 1 '.repo.detached=["feature/docs"]'
chk "repo.detached: a duplicate"    1 '.repo.detached=["docs","docs"]'
chk "repo.detached: a bad name"     1 '.repo.detached=["a b"]'
chk "repo.parking_branch: a name"   0 '.repo.parking_branch="rest"'
chk "repo.parking_branch: develop"  1 '.repo.parking_branch="develop"'
chk "repo.parking_branch: not a string" 1 '.repo.parking_branch=3'
chk "repo.parking_branch: long-lived" 1 '.repo.long_lived=["master","develop","rest"] | .repo.parking_branch="rest"'
chk "repo.parking_branch: detached" 1 '.repo.detached=["rest"] | .repo.parking_branch="rest"'
chk "branches: both keys"           0 '.branches={delete_merged:"local+remote",push_features:"when-shared"}'
chk "branches.delete_merged: bad"   1 '.branches={delete_merged:"remote"}'
chk "branches.push_features: bad"   1 '.branches={push_features:"yes"}'
chk "branches.push_develop: false"  0 '.branches={push_develop:false}'
chk "branches.push_develop: true"   0 '.branches={push_develop:true}'
chk "branches.push_develop: string" 1 '.branches={push_develop:"false"}'
chk "branches.push_develop: null"   1 '.branches={push_develop:null}'
chk "branches.develop_deploys: true"   0 '.branches={develop_deploys:true}'
chk "branches.develop_deploys: string" 1 '.branches={develop_deploys:"no"}'
chk "branches: unknown key"         1 '.branches={keep:true}'
chk "branches: not an object"       1 '.branches="local"'
chk "git.author: Name <email>"      0 '.git={author:"Example Author <author@example.com>"}'
chk "git.author: null (unset)"      0 '.git={author:null}'
chk "git.author: no email"          1 '.git={author:"Example Author"}'
chk "git.author: no name"           1 '.git={author:"<author@example.com>"}'
chk "git.author: empty"             1 '.git={author:""}'
chk "git.author: bad email"         1 '.git={author:"Example Author <author>"}'
chk "git.author: not a string"      1 '.git={author:3}'
chk "git.author: a newline"         1 '.git={author:"Example\nAuthor <author@example.com>"}'
chk "git: unknown key"              1 '.git={name:"x"}'
chk "git: not an object"            1 '.git="x"'
chk "review.keep_author: true"      0 '.review={keep_author:true}'
chk "review.keep_author: false"     0 '.review={keep_author:false}'
chk "review.keep_author: string"    1 '.review={keep_author:"true"}'
chk "review: unknown key"           1 '.review={keep:true}'
chk "review.scrub: a command line"  0 '.review={scrub:"scripts/scrub --strict"}'
chk "review.scrub: a word list"     0 '.review={scrub:["scripts/scrub","--strict"]}'
chk "review.scrub: empty"           1 '.review={scrub:""}'
chk "review.scrub: empty list"      1 '.review={scrub:[]}'
chk "review.scrub: a newline"       1 '.review={scrub:"a\nb"}'
chk "review.scrub: not a string"    1 '.review={scrub:3}'
chk "review.scrub: a bad word"      1 '.review={scrub:["ok",3]}'
chk "review.trailer_policy: reject" 0 '.review={trailer_policy:"reject"}'
chk "review.trailer_policy: none"   0 '.review={trailer_policy:"none"}'
chk "review.trailer_policy: other"  1 '.review={trailer_policy:"warn"}'
chk "review.scrub: null (unset)"    0 '.review={scrub:null}'
chk "review.trailer_policy: null (unset)" 0 '.review={trailer_policy:null}'
chk "review.keep_author: null (unset)" 0 '.review={keep_author:null}'
chk "backlog.file: null (unset)"    0 '.backlog={file:null}'
chk "gates: null (unset)"           0 '.gates=null'
chk "backlog.file: empty"           1 '.backlog={file:""}'
chk "backlog.archive: a directory"  0 '.backlog={file:"b.md",archive:"~/archive"}'
chk "backlog.archive: null (unset)" 0 '.backlog={file:"b.md",archive:null}'
chk "backlog.archive: empty"        1 '.backlog={file:"b.md",archive:""}'
chk "backlog.archive: not a string" 1 '.backlog={file:"b.md",archive:3}'
chk "backlog.section: a heading"    0 '.backlog={file:"b.md",section:"## Now"}'
chk "backlog.section: only #s"      1 '.backlog={file:"b.md",section:"##"}'
chk "backlog.section: a newline"    1 '.backlog={file:"b.md",section:"a\nb"}'
chk "backlog: unknown key"          1 '.backlog={file:"b.md",dir:"x"}'
chk "review.reject_trailers: keys"  0 '.review={trailer_policy:"reject",reject_trailers:["Signed-off-by","Change-Id","X-*"]}'
chk "review.reject_trailers: null"  0 '.review={reject_trailers:null}'
chk "review.reject_trailers: needs the policy" 1 '.review={reject_trailers:["Signed-off-by"]}'
chk "review.reject_trailers: policy none" 1 '.review={trailer_policy:"none",reject_trailers:["Signed-off-by"]}'
chk "review.reject_trailers: empty list" 1 '.review={trailer_policy:"reject",reject_trailers:[]}'
chk "review.reject_trailers: not a list" 1 '.review={trailer_policy:"reject",reject_trailers:"Signed-off-by"}'
chk "review.reject_trailers: a bad key" 1 '.review={trailer_policy:"reject",reject_trailers:["Signed off"]}'
chk "review.reject_trailers: only a star" 1 '.review={trailer_policy:"reject",reject_trailers:["*"]}'
chk "review.reject_trailers: a duplicate" 1 '.review={trailer_policy:"reject",reject_trailers:["Change-Id","change-id"]}'
chk "worktrees.root: absolute"      0 '.worktrees={root:"/srv/worktrees"}'
chk "worktrees.root: relative"      1 '.worktrees={root:"worktrees"}'
chk "worktrees.root: empty"         1 '.worktrees={root:""}'
chk "worktrees.root: unknown key"   1 '.worktrees={path:"/srv/x"}'
chk "worktrees.root: in the repo"   1 '.repo.path="/srv/qrepo" | .worktrees={root:"/srv/qrepo/wt"}'
chk "packs.none: true"              0 '.packs={none:true}'
chk "packs.none: false"             0 '.packs={none:false}'
chk "packs.none: not a boolean"     1 '.packs={none:"yes"}'
chk "runs.owned_refs: a pattern"    0 '.runs={owned_refs:["refs/heads/foo-*"]}'
chk "runs.owned_refs: several kinds" 0 '.runs={owned_refs:["refs/heads/foo-*","refs/notes/rt-?-*","refs/stash-keep/abc*"]}'
chk "runs.owned_refs: empty list"   0 '.runs={owned_refs:[]}'
chk "runs.owned_refs: not a list"   1 '.runs={owned_refs:"refs/heads/foo-*"}'
chk "runs.owned_refs: a bare glob"  1 '.runs={owned_refs:["refs/heads/*"]}'
chk "runs.owned_refs: short prefix" 1 '.runs={owned_refs:["refs/heads/fo*"]}'
chk "runs.owned_refs: glob namespace" 1 '.runs={owned_refs:["refs/*/foo-x"]}'
chk "runs.owned_refs: not a full ref" 1 '.runs={owned_refs:["foo-*"]}'
chk "runs.owned_refs: matches develop" 1 '.runs={owned_refs:["refs/heads/dev*"]}'
chk "runs.owned_refs: matches master" 1 '.runs={owned_refs:["refs/heads/mast?r"]}'
chk "runs.owned_refs: matches a long-lived branch" 1 '.repo.long_lived=["master","develop","stable"] | .runs={owned_refs:["refs/heads/sta*"]}'
chk "runs.owned_refs: git-flow branches" 1 '.runs={owned_refs:["refs/heads/feature/*"]}'
chk "runs.owned_refs: matches the flow prefix" 1 '.runs={owned_refs:["refs/heads/fea*"]}'
chk "runs.owned_refs: release glob in the middle" 1 '.runs={owned_refs:["refs/heads/rel*/0*"]}'
chk "runs.owned_refs: feature glob in the middle" 1 '.runs={owned_refs:["refs/heads/fea*/x-*"]}'
chk "runs.owned_refs: agent glob in the middle" 1 '.runs={owned_refs:["refs/heads/age*t/foo-*"]}'
chk "runs.owned_refs: hotfix glob in the middle" 1 '.runs={owned_refs:["refs/heads/hot*/0*"]}'
chk "runs.owned_refs: a ? inside the flow prefix" 1 '.runs={owned_refs:["refs/heads/releas?/*"]}'
chk "runs.owned_refs: tags"         1 '.runs={owned_refs:["refs/tags/v0.*"]}'
chk "runs.owned_refs: all tags"     1 '.runs={owned_refs:["refs/tags/*"]}'
chk "runs.owned_refs: close to a flow name, but not in it" 0 '.runs={owned_refs:["refs/heads/feature-*","refs/heads/releases-*","refs/heads/worktree-*"]}'
chk "runs.owned_refs: a space"      1 '.runs={owned_refs:["refs/heads/foo *"]}'
chk "runs.owned_refs: a duplicate"  1 '.runs={owned_refs:["refs/heads/foo-*","refs/heads/foo-*"]}'
chk "runs.owned_refs: not a string" 1 '.runs={owned_refs:[3]}'
chk "runs: an unknown key"          1 '.runs={owned:["refs/heads/foo-*"]}'
chk "packs: unknown key"            1 '.packs={off:true}'
chk "packs: not an object"          1 '.packs=true'
GO='{kind:"go",name:"github.com/acme/lint/cmd/acme-lint",version:"v1.2.0"}'
BIN='{kind:"binary",name:"acme-fmt",version:"2.0.1",url:"https://downloads.example.test/acme-fmt-2.0.1",sha256:"'"$(printf 'a%.0s' $(seq 64))"'"}'
SUB='{kind:"submodule",name:"acme-test",path:"vendor/acme-test"}'
chk "roles.R.tools: the three kinds" 0 ".roles.build.tools=[$GO,$BIN,$SUB]"
chk "roles.R.tools: empty"           0 '.roles.build.tools=[]'
chk "roles.R.tools: not a list"      1 '.roles.build.tools={}'
chk "roles.R.tools: apt is no kind"  1 '.roles.build.tools=[{kind:"apt",name:"jq"}]'
chk "roles.R.tools: go unpinned"     1 ".roles.build.tools=[$GO | .version=\"latest\"]"
chk "roles.R.tools: go version in name" 1 ".roles.build.tools=[$GO | .name=\"github.com/acme/lint@v1.2.0\"]"
chk "roles.R.tools: binary no sha256" 1 ".roles.build.tools=[$BIN | del(.sha256)]"
chk "roles.R.tools: binary bad sha256" 1 ".roles.build.tools=[$BIN | .sha256=\"abc\"]"
chk "roles.R.tools: binary url not http" 1 ".roles.build.tools=[$BIN | .url=\"ftp://x/y\"]"
chk "roles.R.tools: submodule no path" 1 ".roles.build.tools=[$SUB | del(.path)]"
chk "roles.R.tools: submodule path .." 1 ".roles.build.tools=[$SUB | .path=\"vendor/../x\"]"
chk "roles.R.tools: unknown key"     1 ".roles.build.tools=[$GO | .url=\"https://x\"]"
chk "roles.R.tools: twice"           1 ".roles.build.tools=[$GO,$GO]"
chk "roles.R.tools: same in two roles" 0 ".roles.build.tools=[$GO] | .roles.write.tools=[$GO]"
chk "roles.R.tools: two roles disagree" 1 ".roles.build.tools=[$GO] | .roles.write.tools=[$GO | .version=\"v1.3.0\"]"
chk "roles.R.go is gone"             1 '.roles.build.go=["github.com/acme/lint@v1.2.0"]'
chk "unknown role"                  1 '.roles.fresh=.roles.build'
chk "a base as a role entry"        0 '.roles.worker=.roles.build | .roles.reviewer=.roles.build'
chk "no roles"                      1 '.roles={}'
chk "push by coordinator refused"   1 '.roles.build.push={mode:"coordinator",branch_pattern:"agent/<slug>"}'
chk "push by agent refused"         1 '.roles.write.push={mode:"agent",branch_pattern:"docs/<slug>",credential:"vault:vlt_x"}'
chk "bad push mode"                 1 '.roles.build.push.mode="always"'
chk "bad effort"                    1 '.roles.build.effort="turbo"'
chk "bad model"                     1 '.models.provider={local:"claude-code",cloud:"claude-platform"} | .roles.build.model="gpt"'
chk "bad skill"                     1 '.roles.write.skills=["bash"]'
chk "zero budget"                   1 '.budget_cents=0'
chk "bad store id"                  1 '.memory.memory_store="x"'
chk "empty store ids allowed"       0 '.memory={memory_store:"",reference_store:""}'
SIGN='{key:"~/.ssh/relkey",verify_command:["make","release-verify"]}'
chk "release signing answers"       0 ".release={sign:$SIGN, assets:[\"dist/release/a.tar.gz\"], notes_file:\"dist/NOTES-{version}.md\"}"
chk "release: unknown key"          1 '.release={sing:{}}'
chk "release.sign: a public key"    1 ".release={sign:($SIGN|.key=\"~/.ssh/relkey.pub\")}"
chk "release.sign: a relative key"  1 ".release={sign:($SIGN|.key=\"relkey\")}"
chk "release.sign: a namespace"     1 ".release={sign:($SIGN|.namespace=\"file\")}"
jq ".release={sign:($SIGN|.namespace=\"file\")}" <<<"$base" > "$T/a.json"
if $DA project validate "$T/a.json" 2>&1 | grep -q 'release.sign.namespace: not an answer: release files are signed in the fixed namespace qargi-release-file/1'; then
  echo "ok   release.sign.namespace is refused with the name of the fixed namespace"
else echo "FAIL release.sign.namespace is refused with the name of the fixed namespace"; fail=1; fi
chk "release.sign: a file outside"  1 ".release={sign:($SIGN|.files=[\"../SHA256SUMS\"])}"
chk "release.sign: absolute file"   1 ".release={sign:($SIGN|.files=[\"/etc/passwd\"])}"
chk "release.sign: verify is text"  1 ".release={sign:($SIGN|.verify_command=\"make release-verify\")}"
OWN='{principal:"owner@example.org",application:"ssh:demo-owner",grant_application:"ssh:demo-grant"}'
chk "owner answers"                 0 ".owner=$OWN | .release={tag_sign:true} | .grants={enabled:true,epoch:2}"
chk "owner.principal: a pattern"    1 ".owner=($OWN|.principal=\"own*\")"
chk "owner.application: no ssh:"    1 ".owner=($OWN|.application=\"demo-owner\")"
chk "owner: one application twice" 1 ".owner=($OWN|.grant_application=\"ssh:demo-owner\")"
chk "owner.signers: not an answer"  1 ".owner=($OWN|.signers=\"/etc/qargi/owner_signers\")"
chk "release.tag_sign: not a bool"  1 ".owner=$OWN | .release={tag_sign:\"yes\"}"
chk "release.tag_sign: no owner"    1 '.release={tag_sign:true}'
chk "release.tag_sign: false alone" 0 '.release={tag_sign:false}'
chk "grants.epoch: negative"        1 '.grants={epoch:-1}'
chk "grants.enabled: no owner"      1 '.grants={enabled:true}'
chk "grants: unknown key"           1 '.grants={caps:{}}'
chk "release.assets: a label (#)"   1 '.release={assets:["a.tar.gz#label"]}'
chk "release.notes_file: absolute"  1 '.release={notes_file:"/srv/notes.md"}'
chk "release layout answers"        0 '.release={version_file:"none", changelog:{unreleased:"## {version} (unreleased)", released:"## {version} ({date})"}, man_pages:["docs/acme.1"], test_command:["make","check"], preflight:["make","check-release","{version}"]}'
chk "release.version_file: a path"  0 '.release={version_file:"conf/version.txt"}'
chk "release.version_file: outside" 1 '.release={version_file:"../VERSION"}'
chk "release.changelog: unknown"    1 '.release={changelog:{head:"## x"}}'
chk "changelog.numbered: true"      0 '.release={changelog:{numbered:true}}'
chk "changelog.numbered: not bool"  1 '.release={changelog:{numbered:"yes"}}'
chk "release.changelog: not object" 1 '.release={changelog:"## [Unreleased]"}'
chk "changelog.unreleased: no head" 1 '.release={changelog:{unreleased:"Unreleased"}}'
chk "changelog.unreleased: {date}"  1 '.release={changelog:{unreleased:"## Next {date}"}}'
chk "changelog.released: no version" 1 '.release={changelog:{released:"## Released {date}"}}'
chk "changelog.released: other {x}" 1 '.release={changelog:{released:"## {version} {when}"}}'
chk "release.man_pages: not a list" 1 '.release={man_pages:"man/acme.1"}'
chk "release.man_pages: outside"    1 '.release={man_pages:["../acme.1"]}'
chk "release.test_command: a line"  0 '.release={test_command:"make check"}'
chk "release.test_command: empty"   1 '.release={test_command:[]}'
chk "release.test_command: number"  1 '.release={test_command:5}'
chk "release.preflight: text"       1 '.release={preflight:"make check"}'
chk "release.preflight: empty list" 1 '.release={preflight:[]}'
chk "release.hotfix_preflight: list" 0 '.release={hotfix_preflight:["make","check-hotfix","{version}"]}'
chk "release.hotfix_preflight: line" 0 '.release={hotfix_preflight:"make check-hotfix"}'
chk "release.hotfix_preflight: []"   1 '.release={hotfix_preflight:[]}'
chk "release.hotfix_preflight: num"  1 '.release={hotfix_preflight:true}'
chk "release.finish_check: a list"  0 '.release={finish_check:["make","check-release","{version}"]}'
chk "release.finish_check: a line"  0 '.release={finish_check:"make check-release"}'
chk "release.finish_check: empty"   1 '.release={finish_check:[]}'
chk "release.finish_check: blank"   1 '.release={finish_check:" "}'
chk "release.finish_check: 2 lines" 1 '.release={finish_check:"make a\nmake b"}'
chk "release.finish_check: number"  1 '.release={finish_check:5}'
chk "upstream: remote and branch"   0 '.upstream={remote:"upstream",branch:"main"}'
chk "upstream: every key"           0 '.upstream={remote:"upstream",branch:"main",into:"vendor",overlay_check:["make","check"]}'
chk "upstream: absent is fine"      0 'del(.upstream)'
chk "upstream: not an object"       1 '.upstream="upstream"'
chk "upstream: unknown key"         1 '.upstream={remote:"upstream",branch:"main",url:"https://example.net/x"}'
chk "upstream: no remote"           1 '.upstream={branch:"main"}'
chk "upstream: no branch"           1 '.upstream={remote:"upstream"}'
chk "upstream.remote: a bad name"   1 '.upstream={remote:"up stream",branch:"main"}'
chk "upstream.branch: a bad name"   1 '.upstream={remote:"upstream",branch:"a..b"}'
chk "upstream.into: develop"        1 '.upstream={remote:"upstream",branch:"main",into:"develop"}'
chk "upstream.into: a feature name" 1 '.upstream={remote:"upstream",branch:"main",into:"feature/up"}'
chk "upstream.into: the parking branch" 1 '.upstream={remote:"upstream",branch:"main",into:"scratch"}'
chk "upstream.overlay_check: text"  1 '.upstream={remote:"upstream",branch:"main",overlay_check:"make check"}'
chk "upstream.overlay_check: empty word" 1 '.upstream={remote:"upstream",branch:"main",overlay_check:["make",""]}'
chk "bad memory.tiers key"        1 '.memory.tiers={bogus:{path:"/x"}}'
chk "absolute repo tier path"       1 '.memory.tiers={repo:{path:"/abs/mem"}}'
fi
if part set; then
# profiles: each bad shape is refused with its own message
chkm() { # name jq-filter expected-message-prefix
  local f=$T/a.json out; jq "$2" <<<"$base" > "$f"
  out=$($DA project validate "$f" 2>&1); local rc=$?
  if [ "$rc" != 0 ] && grep -qF -- "$3" <<<"$out"; then echo "ok   $1"; else echo "FAIL $1 (exit $rc, wanted message $3; got: $out)"; fail=1; fi
}
# roles: no roles is the one finding and no crash; the tools_off and skills checks run for every role, not only the last
chkm "roles: none enabled"          '.roles={}' 'roles: enable at least one role'
chkm "roles: key missing"           'del(.roles)' 'roles: enable at least one role'
jq '.roles={}' <<<"$base" > "$T/a.json"
if $DA project validate "$T/a.json" 2>&1 | grep -q 'Traceback\|NameError'; then echo "FAIL roles: none crashes"; fail=1; else echo "ok   roles: none does not crash"; fi
# a role whose value is no object is one finding, not a crash, and the other roles are still checked
for v in '"x"' null 3 '[]'; do
  jq --argjson v "$v" '.roles.build=$v | .roles.write.effort="nope"' <<<"$base" > "$T/a.json"
  out=$($DA project validate "$T/a.json" 2>&1); rc=$?
  if [ "$rc" != 0 ] && grep -qF 'roles.build: an object' <<<"$out" && grep -qF 'roles.write.effort: ' <<<"$out" && ! grep -q 'Traceback' <<<"$out"; then echo "ok   roles: build = $v is a finding, the other roles are still checked"; else echo "FAIL roles: build = $v (exit $rc): $out"; fail=1; fi
done
chkm "roles: first role, bad tools_off" '.roles.build.tools_off=["nope"]' 'roles.build.tools_off: '
chkm "roles: first role, bad skills"    '.roles.build.skills=["nope"]' 'roles.build.skills: '
chkm "roles: last role, bad tools_off"  '.roles.write.tools_off=["nope"]' 'roles.write.tools_off: '
chk  "roles: both roles good tools_off and skills" 0 '.roles.build.tools_off=["bash"] | .roles.write.skills=["pdf","docx"]'
chk  "valid project profile"        0 '.profiles.tiny={base:"reviewer",tier:"fast",model:"haiku",effort:"low",purpose:"small checks",abilities:["review"]}'
chk  "shipped profile, only tier"   0 '.profiles.build={tier:"deep"}'
chk  "profiles absent is fine"      0 'del(.profiles)'
chk  "full model id accepted"       0 '.profiles.tiny={base:"worker",model:"claude-sonnet-5-5"}'
chkm "profile name"                 '.profiles.Bad_Name={base:"worker"}' 'profiles.Bad_Name: '
chkm "profile not an object"        '.profiles.tiny="x"' 'profiles.tiny: '
chkm "project-only needs base"      '.profiles.tiny={tier:"fast"}' 'profiles.tiny.base: '
chkm "unknown base"                 '.profiles.tiny={base:"boss"}' 'profiles.tiny.base: '
chkm "bad tier"                     '.profiles.tiny={base:"worker",tier:"huge"}' 'profiles.tiny.tier: '
chkm "bad model alias"              '.models.provider={local:"claude-code",cloud:"claude-platform"} | .profiles.tiny={base:"worker",model:"gpt"}' 'profiles.tiny.model: '
chkm "bad effort (profile)"         '.profiles.tiny={base:"worker",effort:"turbo"}' 'profiles.tiny.effort: '
chkm "purpose not a string"         '.profiles.tiny={base:"worker",purpose:5}' 'profiles.tiny.purpose: '
chkm "purpose too long"             '.profiles.tiny={base:"worker",purpose:("x"*301)}' 'profiles.tiny.purpose: '
chkm "abilities not a list"         '.profiles.tiny={base:"worker",abilities:"build"}' 'profiles.tiny.abilities: '
chkm "abilities unknown role"       '.profiles.tiny={base:"worker",abilities:["nosuch"]}' 'profiles.tiny.abilities: '
chkm "abilities class conflict"     '.profiles.tiny={base:"worker",abilities:["review"]}' 'profiles.tiny.abilities: review is read-only, but base worker is write'
chkm "unknown profile key"          '.profiles.tiny={base:"worker",colour:"red"}' 'profiles.tiny.colour: '
# env: the overrides of the detected environment commands (lib/env.py)
chk  "env overrides"                 0 '.env={doctor_command:"make doctor",bootstrap_command:"make bootstrap",dry_run_command:"make -n bootstrap",known_failures:["expected: x"]}'
chkm "env not an object"            '.env="make"' 'env: '
chkm "env unknown key"              '.env={colour:"red"}' 'env.colour: unknown key'
chkm "env command not a string"     '.env={doctor_command:["make"]}' 'env.doctor_command: '
chkm "env command with a newline"   '.env={bootstrap_command:"a\nb"}' 'env.bootstrap_command: '
chkm "env known_failures not a list" '.env={known_failures:"x"}' 'env.known_failures: '
# models.accept_no_barrier: what `qargi provider accept` records, exactly {by, at, reason} per surface
ACC='{by:"owner",at:"2026-10-31T12:00:00Z",reason:"review on cloud, no barrier, my call"}'
chk  "accept_no_barrier recorded"   0 ".models.accept_no_barrier.cloud=$ACC"
chk  "accept_no_barrier, both"      0 ".models.accept_no_barrier={cloud:$ACC,local:$ACC}"
chk  "models.provider alone is fine" 0 '.models.provider={local:"claude-code",cloud:"claude-platform"}'
chkm "accept_no_barrier not an object" '.models.accept_no_barrier="yes"' 'models.accept_no_barrier: '
chkm "accept_no_barrier unknown surface" ".models.accept_no_barrier.moon=$ACC" 'models.accept_no_barrier.moon: '
chkm "accept_no_barrier record is a string" '.models.accept_no_barrier.cloud="yes"' 'models.accept_no_barrier.cloud: '
chkm "accept_no_barrier missing reason" '.models.accept_no_barrier.cloud={by:"owner",at:"2026-10-31T12:00:00Z"}' 'models.accept_no_barrier.cloud: '
chkm "accept_no_barrier extra field" ".models.accept_no_barrier.cloud=($ACC + {extra:1})" 'models.accept_no_barrier.cloud: '
chkm "accept_no_barrier empty by"   ".models.accept_no_barrier.cloud=($ACC | .by=\"\")" 'models.accept_no_barrier.cloud.by: '
chkm "accept_no_barrier bad time"   ".models.accept_no_barrier.cloud=($ACC | .at=\"yesterday\")" 'models.accept_no_barrier.cloud.at: '
chkm "accept_no_barrier empty reason" ".models.accept_no_barrier.cloud=($ACC | .reason=\"\")" 'models.accept_no_barrier.cloud.reason: '
# Only local write runs may have an acceptance, per runtime.
SBOX='{"by":"owner","at":"2026-12-12T12:00:00Z","reason":"local build"}'
SBOX_KEY=".models.accept_no_sandbox.local.codex=$SBOX"
chk  "accept_no_sandbox recorded"   0 "$SBOX_KEY"
chkm "accept_no_sandbox cloud"      ".models.accept_no_sandbox.cloud.codex=$SBOX" 'models.accept_no_sandbox: '
chkm "accept_no_sandbox bad runtime" ".models.accept_no_sandbox.local.Bad=$SBOX" 'models.accept_no_sandbox.local.Bad: '
chkm "accept_no_sandbox missing reason" "$SBOX_KEY | del(.models.accept_no_sandbox.local.codex.reason)" 'models.accept_no_sandbox.local.codex: exactly {by, at, reason}'
chkm "accept_no_sandbox extra field" "$SBOX_KEY | .models.accept_no_sandbox.local.codex.review=true" 'models.accept_no_sandbox.local.codex: exactly {by, at, reason}'
# models.runtime_exec.local.RUNTIME: the program the owner pinned for a runtime (written only by provider accept --executable): {program, sha256, script?, by, at}
XSHA=$(printf 'a pinned program' | sha256sum | cut -c1-64)
REXE="{\"program\":\"/opt/fake/bin/cli\",\"sha256\":\"$XSHA\",\"by\":\"owner\",\"at\":\"2026-12-12T12:00:00Z\"}"
REXE_KEY=".models.runtime_exec.local.codex=$REXE"
RX=.models.runtime_exec.local.codex
chk  "runtime_exec recorded"        0 "$REXE_KEY"
chk  "runtime_exec with a script"   0 "$REXE_KEY | $RX.script={path:\"/opt/fake/lib/cli.js\",sha256:\"$XSHA\",flags:[\"-E\",\"-s\"]}"
chkm "runtime_exec cloud"           ".models.runtime_exec.cloud.codex=$REXE" 'models.runtime_exec: '
chkm "runtime_exec bad runtime"     ".models.runtime_exec.local.Bad=$REXE" 'models.runtime_exec.local.Bad: '
chkm "runtime_exec relative program" "$REXE_KEY | $RX.program=\"bin/cli\"" 'models.runtime_exec.local.codex.program: '
chkm "runtime_exec program with .." "$REXE_KEY | $RX.program=\"/opt/fake/../bin/cli\"" 'models.runtime_exec.local.codex.program: '
chkm "runtime_exec bad sha256"      "$REXE_KEY | $RX.sha256=\"abc\"" 'models.runtime_exec.local.codex.sha256: '
chkm "runtime_exec missing by"      "$REXE_KEY | del($RX.by)" 'models.runtime_exec.local.codex: exactly {program, sha256, by, at}'
chkm "runtime_exec extra field"     "$REXE_KEY | $RX.reason=\"r\"" 'models.runtime_exec.local.codex: exactly {program, sha256, by, at}'
chkm "runtime_exec bad time"        "$REXE_KEY | $RX.at=\"today\"" 'models.runtime_exec.local.codex.at: '
chkm "runtime_exec script no sha"   "$REXE_KEY | $RX.script={path:\"/opt/fake/lib/cli.js\"}" 'models.runtime_exec.local.codex.script: exactly {path, sha256}'
chkm "runtime_exec five flags"      "$REXE_KEY | $RX.script={path:\"/opt/fake/lib/cli.js\",sha256:\"$XSHA\",flags:[\"-a\",\"-b\",\"-c\",\"-d\",\"-e\"]}" 'models.runtime_exec.local.codex.script.flags: '
chkm "runtime_exec a long flag"     "$REXE_KEY | $RX.script={path:\"/opt/fake/lib/cli.js\",sha256:\"$XSHA\",flags:[\"--eval\"]}" 'models.runtime_exec.local.codex.script.flags: '
# models.reads_ack.local.RUNTIME: the owner's acknowledgement of read exposure, exactly {by, at}, local only (written by the accept --reads and the extra-runtime enable)
RACK='{by:"owner",at:"2026-12-12T12:00:00Z"}'
chk  "reads_ack recorded"           0 ".models.reads_ack.local.codex=$RACK"
chk  "reads_ack, two runtimes"      0 ".models.reads_ack.local={codex:$RACK,\"other-cx\":$RACK}"
chkm "reads_ack not an object"      '.models.reads_ack="yes"' 'models.reads_ack: '
chkm "reads_ack unknown surface"    ".models.reads_ack.cloud.codex=$RACK" 'models.reads_ack: '
chkm "reads_ack local not an object" '.models.reads_ack.local="yes"' 'models.reads_ack.local: '
chkm "reads_ack record is a string" '.models.reads_ack.local.codex="yes"' 'models.reads_ack.local.codex: '
chkm "reads_ack bad runtime name"   ".models.reads_ack.local.\"Bad Name\"=$RACK" 'models.reads_ack.local.Bad Name: a runtime name'
chkm "reads_ack extra field"        ".models.reads_ack.local.codex=($RACK + {reason:\"x\"})" 'models.reads_ack.local.codex: exactly {by, at}'
chkm "reads_ack empty by"           ".models.reads_ack.local.codex=($RACK | .by=\"\")" 'models.reads_ack.local.codex.by: '
chkm "reads_ack bad time"           ".models.reads_ack.local.codex=($RACK | .at=\"yesterday\")" 'models.reads_ack.local.codex.at: '
# models.provider: the template has it, empty (there is no default provider); validate reports an empty or missing one as a finding
# line and still exits 0, so storing and every flow after it work as before
jq -e '.models.provider == ""' <<<"$base" >/dev/null && echo "ok   the template has models.provider as an empty string" || { echo "FAIL template models.provider"; fail=1; }
jq -e '.roles | all(.[]; has("model") and .model == null)' <<<"$base" >/dev/null && echo "ok   the template names no model for a role (the provider's tier applies once one is set)" || { echo "FAIL template role models"; fail=1; }
# lead.context_window: the template carries it as null (the window is derived from the model of the session); a number of tokens fixes it
jq -e '.lead | has("context_window") and .context_window == null' <<<"$base" >/dev/null && echo "ok   the template has lead.context_window as null (derive from the model)" || { echo "FAIL template lead.context_window"; fail=1; }
chk "lead.context_window: a number" 0 '.lead.context_window=1000000'
chk "lead.context_window: null"     0 '.lead.context_window=null'
chk "lead.context_window: too small" 1 '.lead.context_window=500'
chk "lead.context_window: a text"   1 '.lead.context_window="big"'
chk "lead.context_window: a boolean" 1 '.lead.context_window=true'
$DA project template demo | grep -qi claude && { echo "FAIL the template names a vendor"; fail=1; } || echo "ok   the template names no vendor"
fnd() { # name jq-filter wanted(yes|no): does validate print the models.provider finding, with exit 0?
  local f=$T/a.json out rc; jq "$2" <<<"$base" > "$f"
  out=$($DA project validate "$f" 2>&1); rc=$?
  local has=no; grep -qx 'finding: models.provider is not set and there is no default provider: qargi project set demo models.provider PROVIDER (qargi provider list)' <<<"$out" && has=yes
  if [ "$rc" = 0 ] && [ "$has" = "$3" ] && { [ "$3" = yes ] || ! grep -q '^finding:' <<<"$out"; }; then echo "ok   $1"
  else echo "FAIL $1 (exit $rc, finding wanted: $3; got: $out)"; fail=1; fi
}
fnd "validate: the template's empty provider is a finding"   '.'                         yes
fnd "validate: no models at all is a finding"                'del(.models)'              yes
fnd "validate: models without a provider is a finding"       '.models={}'                yes
fnd "validate: a blank provider is a finding"                '.models.provider="  "'     yes
fnd "validate: a provider that is not a string is a finding" '.models.provider=3'        yes
fnd "validate: a provider named is no finding"               '.models.provider={local:"claude-code",cloud:"claude-platform"}' no
# a pack linked to a role of the project that the library does not hold is a WARN line; validate still exits 0
mkdir -p "$T/c/packs/skills/present" "$T/c/packs/tools"
jq -n '{links:[{pack:"skill:present",scope:"user"},{pack:"skill:gone",scope:"project",project:"demo"},{pack:"tool:lost",scope:"project-role",project:"demo",role:"write"},
  {pack:"skill:other",scope:"project",project:"elsewhere"},{pack:"skill:norole",scope:"user-role",role:"fresh"},{pack:"skill:gone-all",scope:"user"}]}' > "$T/c/packs/links.json"
jq '.models.provider={local:"claude-code",cloud:"claude-platform"}' <<<"$base" > "$T/a.json"
out=$($DA project validate "$T/a.json" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qE '^WARN: skill:gone is linked to .*build.* of demo but is not in the pack library' <<<"$out" && grep -qE '^WARN: tool:lost is linked to write of demo ' <<<"$out" \
  && grep -qE '^WARN: skill:gone-all is linked to ' <<<"$out" && [ "$(grep -c '^WARN:' <<<"$out")" = 3 ] && grep -qx ok <<<"$out"; } \
  && echo "ok   validate warns of a linked pack the library does not hold (once per pack, with its roles) and still exits 0" || { echo "FAIL pack WARN (exit $rc): $out"; fail=1; }
mkdir -p "$T/c/packs/skills/gone" "$T/c/packs/skills/gone-all"; echo '{}' > "$T/c/packs/tools/lost.json"
out=$($DA project validate "$T/a.json" 2>&1); [ "$?" = 0 ] && ! grep -q '^WARN:' <<<"$out" && echo "ok   with the packs in the library the warnings are gone" || { echo "FAIL pack WARN gone: $out"; fail=1; }
rm -rf "$T/c/packs"
echo "$base" > $T/ok.json; $DA project init demo --answers $T/ok.json >/dev/null 2>&1 || { echo "FAIL init"; fail=1; }
out=$($DA project init demo --answers $T/ok.json --force 2>&1); grep -q '^finding: models.provider is not set' <<<"$out" && echo "ok   init tells that no provider is set" || { echo "FAIL init finding: $out"; fail=1; }
grep -q '^lead context window: derived from the model of the session (qargi project set demo lead.context_window TOKENS' <<<"$out" && echo "ok   init says the lead's context window is derived from the model" || { echo "FAIL init context window: $out"; fail=1; }
echo "$base" | jq '.lead.context_window=1000000' > $T/ok2.json; out=$($DA project init demo --answers $T/ok2.json --force 2>&1); grep -qx 'lead context window: 1000000 tokens' <<<"$out" && echo "ok   init says a fixed context window" || { echo "FAIL init fixed window: $out"; fail=1; }
echo "$base" > $T/ok.json; $DA project init demo --answers $T/ok.json --force >/dev/null 2>&1
grep -q 'role build: .*, provider tier/high' <<<"$out" && echo "ok   init says a role without a model takes its provider's tier" || { echo "FAIL init role line: $out"; fail=1; }
out=$($DA project validate demo 2>&1); [ "$?" = 0 ] && grep -q '^finding: models.provider is not set' <<<"$out" && echo "ok   validate NAME reads the stored answers and reports the finding" || { echo "FAIL validate NAME: $out"; fail=1; }
$DA project set demo models.provider.local claude-code >/dev/null 2>&1 && $DA project set demo models.provider.cloud claude-platform >/dev/null 2>&1 && out=$($DA project validate demo 2>&1) && ! grep -q '^finding:' <<<"$out" && echo "ok   project set models.provider clears the finding" || { echo "FAIL set provider: $out"; fail=1; }
msg=$($DA project set demo git.author 'Example Author <author@example.com>' 2>&1); msg=${msg%%$'\n'*}; [ "$msg" = 'demo: git.author = "Example Author <author@example.com>"' ] && [ "$(jq -r .git.author $T/c/projects/demo.json)" = "Example Author <author@example.com>" ] && echo "ok   set git.author (a plain string, no provision note)" || { echo "FAIL set git.author: $msg"; fail=1; }
msg=$($DA project set demo git.author 'no email here' 2>&1); rc=$?; [ $rc != 0 ] && grep -q "git.author: a name and an email" <<<"$msg" && [ "$(jq -r .git.author $T/c/projects/demo.json)" = "Example Author <author@example.com>" ] && echo "ok   set refuses a git.author that is not Name <email>, nothing changed" || { echo "FAIL set bad git.author: rc=$rc $msg"; fail=1; }
$DA project set demo review.keep_author true >/dev/null 2>&1 && [ "$(jq .review.keep_author $T/c/projects/demo.json)" = true ] && echo "ok   set review.keep_author true" || { echo "FAIL set review.keep_author"; fail=1; }
msg=$($DA project set demo review.keep_author maybe 2>&1); rc=$?; [ $rc != 0 ] && grep -q "review.keep_author: true" <<<"$msg" && [ "$(jq .review.keep_author $T/c/projects/demo.json)" = true ] && echo "ok   set refuses a review.keep_author that is not true or false" || { echo "FAIL set bad keep_author: rc=$rc $msg"; fail=1; }
$DA project set demo budget_cents 2500 >/dev/null 2>&1 && [ "$(jq .budget_cents $T/c/projects/demo.json)" = 2500 ] && echo "ok   set budget" || { echo "FAIL set budget"; fail=1; }
# the message follows the key: the provision note belongs to the answers a provision reads (provision_reads in lib/project.sh) and to no
# other; `deployment` (a methodology option, or the id of a cloud deployment) is read by no provision
pnote() { # KEY VALUE: ok when `project set` shows the provision note, FAIL when it should not have
  local msg da; da=$(realpath "$DA"); msg=$(cd / && "$da" project set demo "$1" "$2" 2>&1)   # from outside a run: some answers are refused in a member's directory, and a member runs these tests in its clone
  case $msg in *"applies to the next provision"*) [ "$3" = note ] && echo "ok   set $1 (a provision reads it) shows the provision note" || { echo "FAIL set $1 shows the provision note: $msg"; fail=1; };;
    "demo: $1 = "*) [ "$3" = quiet ] && echo "ok   set $1 (no provision reads it) says only what was set" || { echo "FAIL set $1 has no provision note: $msg"; fail=1; };;
    *) echo "FAIL set $1: $msg"; fail=1;; esac
}
pnote budget_cents 2600 note
pnote roles.build.effort high note
pnote roles.build.apt '["jq"]' note
pnote models.provider.cloud claude-platform note
pnote lead '{"model":"claude-opus-4-7","effort":"high"}' note
for v in github-release none dep_0123; do pnote deployment "$v" quiet; done
pnote lead.context_window 200000 quiet
pnote runs.owned_refs '["refs/heads/foo-*"]' quiet
pnote release.after_steps '["publish"]' quiet
pnote review.scrub scripts/scrub quiet
pnote lint_command true quiet
# repo.detached and site.* are read where they are used (the branch guards, the release), not by a provision: no provision note
msg=$($DA project set demo repo.detached '["gh-pages"]' 2>&1); msg=${msg%%$'\n'*}; [ "$msg" = 'demo: repo.detached = ["gh-pages"]' ] && echo "ok   set repo.detached says only what was set" || { echo "FAIL set repo.detached: $msg"; fail=1; }
msg=$($DA project set demo site.enabled true 2>&1); msg=${msg%%$'\n'*}; [ "$msg" = 'demo: site.enabled = true' ] && echo "ok   set site.enabled says only what was set" || { echo "FAIL set site.enabled: $msg"; fail=1; }
$DA project set demo roles.build.effort turbo >/dev/null 2>&1 && { echo "FAIL set invalid accepted"; fail=1; } || echo "ok   set refuses an invalid value"
[ "$(jq -r .roles.build.effort $T/c/projects/demo.json)" = high ] && echo "ok   refused set changed nothing" || { echo "FAIL set changed the file"; fail=1; }
# an empty segment of the path (two dots in a row, a dot at the end) is refused with the path named, and nothing is written
cp $T/c/projects/demo.json $T/before.json; AL0=$T/s/audit.log; nal=$(wc -l < "$AL0" 2>/dev/null || echo 0)
for k in roles..build roles.build. a..b a. roles.build.effort..x; do
  msg=$($DA project set demo "$k" 1 2>&1); rc=$?
  { [ $rc = 2 ] && grep -qF "PATH $k has an empty segment" <<<"$msg" && grep -q 'nothing changed' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json && [ "$(wc -l < "$AL0" 2>/dev/null || echo 0)" = "$nal" ]; } \
    && echo "ok   set refuses the path $k (an empty segment), names it and changes nothing" || { echo "FAIL set $k (rc=$rc): $msg"; fail=1; }
done
# marshal.lease_minutes is a project answer; the backend switch is not (it is set with a plan and an audit line by the marshal verbs)
$DA project set demo marshal.lease_minutes 20 >/dev/null 2>&1 && [ "$(jq .marshal.lease_minutes $T/c/projects/demo.json)" = 20 ] && echo "ok   set marshal.lease_minutes" || { echo "FAIL set marshal.lease_minutes"; fail=1; }
for bad in 0 -3 1441 abc 2.5 '"15"'; do
  $DA project set demo marshal.lease_minutes "$bad" >/dev/null 2>&1 && { echo "FAIL set marshal.lease_minutes $bad accepted"; fail=1; } || echo "ok   set refuses marshal.lease_minutes $bad"
done
[ "$(jq .marshal.lease_minutes $T/c/projects/demo.json)" = 20 ] && echo "ok   refused lease values changed nothing" || { echo "FAIL a refused lease value changed the file"; fail=1; }
cp $T/c/projects/demo.json $T/before.json
for k in marshal.backend marshal.lease_minutes.x marshal; do
  v=refs; [ "$k" = marshal ] && v='{"backend":"refs"}'
  msg=$($DA project set demo "$k" "$v" 2>&1) && { echo "FAIL set $k accepted"; fail=1; } || { grep -q "marshal enable" <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json && echo "ok   set refuses $k and points to the marshal verbs" || { echo "FAIL set $k: $msg"; fail=1; }; }
done
# models.extensions and models.accept_no_barrier.* take a plan token and an approval through provider enable and provider accept: project set is not a way around them
cp $T/c/projects/demo.json $T/before.json
for kv in 'models.extensions|["x"]|provider enable' 'models.extensions.0|"x"|provider enable' 'models.accept_no_barrier.local|{"by":"a","at":"t","reason":"r"}|provider accept' \
          'models.accept_no_barrier|{"local":{"by":"a","at":"t","reason":"r"}}|provider accept' 'models|{"extensions":["x"]}|provider enable' 'models|{"accept_no_barrier":{}}|provider accept' \
          "models.accept_no_sandbox.local.codex|$SBOX|provider accept NAME --surface local --no-sandbox" \
          "models.accept_no_sandbox|{\"local\":{\"codex\":$SBOX}}|provider accept NAME --surface local --no-sandbox" \
          "models|{\"accept_no_sandbox\":{\"local\":{\"codex\":$SBOX}}}|provider accept NAME --surface local --no-sandbox" \
          "models.runtime_exec.local.codex|$REXE|provider accept NAME --surface local --executable PATH" \
          "models.runtime_exec|{\"local\":{\"codex\":$REXE}}|provider accept NAME --surface local --executable PATH" \
          "models|{\"runtime_exec\":{\"local\":{\"codex\":$REXE}}}|provider accept NAME --surface local --no-sandbox|--reads|--executable PATH" \
          'models.reads_ack.local.codex|{"by":"a","at":"2026-12-12T12:00:00Z"}|provider accept' 'models.reads_ack|{"local":{"codex":{"by":"a","at":"2026-12-12T12:00:00Z"}}}|provider accept' \
          'models|{"reads_ack":{}}|provider accept'; do
  IFS='|' read -r k v want <<<"$kv"
  msg=$($DA project set demo "$k" "$v" 2>&1); rc=$?
  { [ $rc = 2 ] && grep -q "qargi $want" <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   set refuses $k ($v) with exit 2 and points to qargi $want" || { echo "FAIL set $k $v (rc=$rc): $msg"; fail=1; }
done
$DA project set demo models.provider.local claude-code >/dev/null 2>&1 && [ "$(jq -r .models.provider.local $T/c/projects/demo.json)" = claude-code ] && echo "ok   set still takes models.provider.local" || { echo "FAIL set models.provider.local"; fail=1; }
# Replacing models must not drop a gated key by omission. Store each alone so one cannot hide a missing check for another.
plain_models=$(jq -c .models "$T/before.json")
refuse_models() { # stored key, replacement
  local msg rc
  cp "$T/gated.json" "$T/c/projects/demo.json"
  msg=$($DA project set demo models "$2" 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -qF 'qargi provider' <<<"$msg" && cmp -s "$T/gated.json" "$T/c/projects/demo.json"; } \
    && echo "ok   set models $2 cannot drop $1" || { echo "FAIL set models dropped $1 (rc=$rc): $msg"; fail=1; }
}
for f in "$SBOX_KEY" ".models.reads_ack.local.fake=$RACK" ".models.accept_no_barrier.local=$ACC" \
         '.models.extensions=["x"]' '.models.extra_runtimes.local=["fake"]' '.models.run_options.local={}'; do
  jq "$f" "$T/before.json" > "$T/gated.json"
  refuse_models "$f" "$plain_models"
done
runtime=$(jq -r .provider.local <<<"$plain_models")
jq --arg rt "$runtime" --argjson pin "$REXE" '.models.runtime_exec.local[$rt]=$pin' "$T/before.json" > "$T/gated.json"
for v in "$plain_models" '{}' null '[]' invalid '{"runtime_exec":null}'; do refuse_models runtime_exec "$v"; done
$DA project set demo models.provider "$(jq -c '.provider | del(.cloud)' <<<"$plain_models")" >/dev/null 2>&1 \
  && jq -e --arg rt "$runtime" --argjson pin "$REXE" '.models.provider == {local:$rt} and .models.runtime_exec.local[$rt] == $pin' "$T/c/projects/demo.json" >/dev/null \
  && echo "ok   set models.provider keeps the pin" || { echo "FAIL set models.provider with pin"; fail=1; }
rtok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
clear_pin() { local tool=$ROOT/bin/qargi; (cd "$T" && "$tool" provider accept "$runtime" --surface local --project demo --clear "$@"); }
cp "$T/c/projects/demo.json" "$T/pinned.json"
msg=$(clear_pin 2>&1); rc=$?
tok=$(rtok <<<"$msg")
{ [ "$rc" = 0 ] && [ -n "$tok" ] && cmp -s "$T/pinned.json" "$T/c/projects/demo.json" && clear_pin --plan "$tok" --approved "remove the pin" \
    && jq -e '.models | has("runtime_exec") | not' "$T/c/projects/demo.json" >/dev/null; } \
  && echo "ok   approved provider accept --clear removes the pin" || { echo "FAIL provider accept --clear: $msg"; fail=1; }
$DA project set demo models "$plain_models" >/dev/null 2>&1 && [ "$(jq -c .models "$T/c/projects/demo.json")" = "$plain_models" ] \
  && echo "ok   set models after clearing the pin" || { echo "FAIL set models after clear"; fail=1; }
cp "$T/before.json" "$T/c/projects/demo.json"
# render.owner (the key whose envelopes authorize spend) and render.broker (the broker's key and the program the lead's render gate runs): every change takes a plan
# token and the owner's words; a set that leaves both as stored is plain, and a member run is refused
ssh-keygen -q -t ed25519 -N '' -C owner -f "$T/rk-owner" && ssh-keygen -q -t ed25519 -N '' -C broker -f "$T/rk-broker" || { echo "FAIL (setup) ssh-keygen"; fail=1; }
rown=$(jq -nc --arg f "$(ssh-keygen -lf "$T/rk-owner.pub" | awk '{print $2}')" '{principal: "owner@example.org", fingerprint: $f}')
rbrk=$(jq -nc --arg k "$(cat "$T/rk-broker.pub")" '{key: $k, command: ["/usr/bin/true"]}')
# the callers of set belong to the scratch fixture even when this test runs from an active member clone (as vset below: a member run is refused)
rset() { local tool=$ROOT/bin/qargi; (cd "$T" && "$tool" project set "$@"); }
cp $T/c/projects/demo.json $T/before.json
for kv in "render.owner|$rown" "render.broker|$rbrk" "render|{\"owner\":$rown}"; do
  IFS='|' read -r k v <<<"$kv"
  msg=$(rset demo "$k" "$v" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q 'render-answer-unapproved' <<<"$msg" && [ -n "$(rtok <<<"$msg")" ] && cmp -s $T/before.json $T/c/projects/demo.json; } \
    && echo "ok   set $k with no token is refused (render-answer-unapproved) with a token, and changes nothing" || { echo "FAIL set $k unapproved (rc=$rc): $msg"; fail=1; }
done
t=$(rset demo render.owner "$rown" 2>/dev/null | rtok)
msg=$(rset demo render.owner "$rown" --plan "$t" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'render-answer-unapproved' <<<"$msg" && grep -q 'does not cover this change' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } \
  && echo "ok   set render.owner with the token and no owner's words is refused" || { echo "FAIL render.owner without words (rc=$rc): $msg"; fail=1; }
msg=$(rset demo render.owner "$rown" --plan 000000000000 --approved "the owner agreed" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'render-answer-unapproved' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } \
  && echo "ok   set render.owner with words and another token is refused" || { echo "FAIL render.owner other token (rc=$rc): $msg"; fail=1; }
msg=$(QARGI_MEMBER_RUN=1 rset demo render.owner "$rown" --plan "$t" --approved "the owner agreed" 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'not available in a member run' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } \
  && echo "ok   set render.owner in a member run is refused (exit 2), token and words or not" || { echo "FAIL render.owner member run (rc=$rc): $msg"; fail=1; }
msg=$(rset demo render.owner "$rown" --plan "$t" --approved "the owner agreed" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq -c .render.owner $T/c/projects/demo.json)" = "$(jq -c . <<<"$rown")" ] \
    && tail -n 1 "$T/s/audit.log" | jq -e '.verb == "project:set" and .approved == "the owner agreed" and (.detail | startswith("demo render.owner"))' >/dev/null; } \
  && echo "ok   set render.owner with its token and the owner's words stores it, and the audit line keeps the words" || { echo "FAIL render.owner approved (rc=$rc): $msg"; fail=1; }
msg=$(rset demo render.owner "$rown" 2>&1) && echo "ok   setting render.owner to the value stored is plain" || { echo "FAIL render.owner same value: $msg"; fail=1; }
cp $T/c/projects/demo.json $T/before.json
msg=$(rset demo render.broker "$rbrk" --plan "$t" --approved "the owner agreed" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'render-answer-unapproved' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } \
  && echo "ok   the token of render.owner does not cover render.broker" || { echo "FAIL render.broker with the owner's token (rc=$rc): $msg"; fail=1; }
t=$(rtok <<<"$msg")
rset demo render.broker "$rbrk" --plan "$t" --approved "the owner agreed" >/dev/null 2>&1 && [ "$(jq -c .render.broker.command $T/c/projects/demo.json)" = '["/usr/bin/true"]' ] \
  && echo "ok   set render.broker with its own token and the owner's words stores it" || { echo "FAIL render.broker approved"; fail=1; }
# init stores a whole answers file, so it is a route to the same two answers: a file that changes either (or has either when none is stored) is refused
# with the code of set and nothing is stored; one that keeps them as stored is plain
rinit() { local tool=$ROOT/bin/qargi; (cd "$T" && "$tool" project init "$@"); }
ssh-keygen -q -t ed25519 -N '' -C other -f "$T/rk-other" || { echo "FAIL (setup) ssh-keygen other"; fail=1; }
roth=$(jq -nc --arg f "$(ssh-keygen -lf "$T/rk-other.pub" | awk '{print $2}')" '{principal: "other@example.org", fingerprint: $f}')
cp $T/c/projects/demo.json $T/before.json
for f in '.render.owner = $o' '.render.broker.command = ["/usr/bin/false"]' 'del(.render)'; do
  jq --argjson o "$roth" "$f" $T/before.json > $T/r.json
  msg=$(rinit demo --answers $T/r.json --force 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q 'render-answer-unapproved' <<<"$msg" && grep -qF 'qargi project set demo render.owner|render.broker VALUE' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } \
    && echo "ok   init --force that changes the render answers ($f) is refused (render-answer-unapproved) and stores nothing" || { echo "FAIL init --force $f (rc=$rc): $msg"; fail=1; }
done
jq --argjson o "$rown" '.project = "rfresh" | del(.id) | .render = {owner: $o}' $T/before.json > $T/r.json
msg=$(rinit rfresh --answers $T/r.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'render-answer-unapproved' <<<"$msg" && grep -q 'render.owner of rfresh' <<<"$msg" && [ ! -e $T/c/projects/rfresh.json ]; } \
  && echo "ok   init of a new project whose answers carry a render answer is refused (render-answer-unapproved) and stores nothing" || { echo "FAIL fresh init with render (rc=$rc): $msg"; fail=1; }
jq '.budget_cents = 321' $T/before.json > $T/r.json
msg=$(rinit demo --answers $T/r.json --force 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq .budget_cents $T/c/projects/demo.json)" = 321 ] && [ "$(jq -S -c .render $T/c/projects/demo.json)" = "$(jq -S -c .render $T/before.json)" ]; } \
  && echo "ok   init --force with the render answers as stored stores the rest" || { echo "FAIL init --force with render unchanged (rc=$rc): $msg"; fail=1; }
cp $T/before.json $T/c/projects/demo.json
msg=$(rset demo budget_cents 5 --plan "$t" --approved "the owner agreed" 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'and to render.owner and render.broker' <<<"$msg"; } && echo "ok   --plan and --approved on another answer are a usage error" || { echo "FAIL budget_cents with --plan (rc=$rc): $msg"; fail=1; }
# no environment variable opens project set to the gated keys: QARGI_GATED_STORE was one, honoured from any caller, and is gone
cp $T/c/projects/demo.json $T/before.json
for k in models.extensions models.accept_no_barrier.local; do
  v='["x"]'; [ "$k" = models.accept_no_barrier.local ] && v='{"by":"a","at":"2026-11-02T00:00:00Z","reason":"r"}'
  for how in qargi script; do
    if [ $how = qargi ]; then msg=$(QARGI_GATED_STORE=1 $DA project set demo "$k" "$v" 2>&1); else msg=$(QARGI_GATED_STORE=1 "$ROOT/lib/project.sh" set demo "$k" "$v" 2>&1); fi; rc=$?
    { [ $rc != 0 ] && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   QARGI_GATED_STORE=1 opens nothing: $how project set $k is refused" || { echo "FAIL QARGI_GATED_STORE=1 $how project set $k (rc=$rc): $msg"; fail=1; }
  done
done
# set says what the answer was and writes an audit line; unset removes an answer with the same refusals, says what it was, and writes one
AL=$T/s/audit.log; rm -f "$AL"
$DA project set demo review.scrub null >/dev/null 2>&1
msg=$($DA project set demo review.scrub scripts/scrub 2>&1)
{ grep -qx 'was: null' <<<"$msg" && grep -q '"verb":"project:set"' "$AL" && grep -q 'demo review.scrub (was: null)' "$AL"; } && echo "ok   set prints was: and writes an audit line" || { echo "FAIL set was/audit: $msg"; fail=1; }
msg=$($DA project set demo review.scrub scripts/other 2>&1); grep -qx 'was: "scripts/scrub"' <<<"$msg" && echo "ok   set prints the old value as JSON" || { echo "FAIL set was value: $msg"; fail=1; }
msg=$($DA project set demo backlog.file /srv/b.md 2>&1); grep -qx 'was: (not set)' <<<"$msg" && echo "ok   set prints (not set) for a key that was absent" || { echo "FAIL set was absent: $msg"; fail=1; }
# Ordinary unset callers belong to the scratch fixture, even when this test
# runs from an active member clone. Explicit member-refusal cases below retain
# their member directory/mark; the production check is never bypassed.
rm -f "$AL"
msg=$(project_unset demo backlog.file 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qx 'demo: backlog.file removed' <<<"$msg" && grep -qx 'was: "/srv/b.md"' <<<"$msg" && ! jq -e '.backlog | has("file")' $T/c/projects/demo.json >/dev/null \
  && grep -q '"verb":"project:unset"' "$AL" && [ "$(jq -r .detail "$AL")" = 'demo backlog.file (was: "/srv/b.md")' ]; } && echo "ok   unset removes the key, prints was: and writes an audit line" || { echo "FAIL unset (rc=$rc): $msg"; fail=1; }
$DA project validate demo >/dev/null 2>&1 && echo "ok   the project is valid after unset" || { echo "FAIL validate after unset"; fail=1; }
cp $T/c/projects/demo.json $T/before.json
msg=$(project_unset demo backlog.file 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q 'backlog.file is not set; nothing to remove' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   unset of an absent key says so and changes nothing" || { echo "FAIL unset absent (rc=$rc): $msg"; fail=1; }
msg=$(project_unset nosuch backlog.file 2>&1); rc=$?
{ [ $rc = 2 ] && grep -qF "[project-remove-unknown]" <<<"$msg" && grep -qF "project unset is refused: no project named nosuch has stored answers" <<<"$msg"; } \
  && echo "ok   unset of an unknown project is refused with project-remove-unknown (exit 2), as it is after waiting on the lock" || { echo "FAIL unset unknown project (rc=$rc): $msg"; fail=1; }
msg=$(project_unset demo 2>&1); rc=$?; { [ $rc = 2 ] && grep -q 'unset needs NAME PATH' <<<"$msg"; } && echo "ok   unset without a path is a usage error" || { echo "FAIL unset usage (rc=$rc): $msg"; fail=1; }
msg=$(project_unset demo 'Bad Path' 2>&1); rc=$?; { [ $rc != 0 ] && grep -q 'PATH: dotted keys' <<<"$msg"; } && echo "ok   unset takes a dotted path only" || { echo "FAIL unset path (rc=$rc): $msg"; fail=1; }
cp $T/c/projects/demo.json $T/before.json
for k in roles..build roles.build. a..b a.; do
  msg=$(project_unset demo "$k" 2>&1); rc=$?
  { [ $rc = 2 ] && grep -qF "PATH $k has an empty segment" <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   unset refuses the path $k (an empty segment) and names it" || { echo "FAIL unset $k (rc=$rc): $msg"; fail=1; }
done
# an answer the project needs: validate refuses, nothing changes
for k in repo.url roles.build.base; do
  msg=$(project_unset demo "$k" 2>&1); rc=$?
  { [ $rc != 0 ] && grep -q 'that would make the project invalid' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   unset $k is refused by validate and changes nothing" || { echo "FAIL unset $k (rc=$rc): $msg"; fail=1; }
done
# the same gated paths as set, for every caller; and the marshal backend
$DA project set demo marshal.lease_minutes 20 >/dev/null 2>&1; cp $T/c/projects/demo.json $T/before.json
msg=$(project_unset demo marshal.backend 2>&1); rc=$?; { [ $rc != 0 ] && grep -q 'marshal enable' <<<"$msg"; } && echo "ok   unset refuses marshal.backend and points to the marshal verbs" || { echo "FAIL unset marshal.backend (rc=$rc): $msg"; fail=1; }
jq "$SBOX_KEY | $REXE_KEY"' | .models.extensions=["x"] | .models.accept_no_barrier={local:{by:"a",at:"2026-11-02T00:00:00Z",reason:"r"}} | .models.reads_ack={local:{codex:{by:"a",at:"2026-12-12T12:00:00Z"}}}' $T/c/projects/demo.json > $T/gated.json; cp $T/gated.json $T/c/projects/demo.json
for kw in 'models.extensions|provider enable' 'models.extensions.0|provider enable' 'models.accept_no_barrier.local|provider accept' 'models.accept_no_barrier|provider accept' 'models|provider enable' \
          'models.accept_no_sandbox.local.codex|provider accept NAME --surface local --no-sandbox' 'models.accept_no_sandbox|provider accept NAME --surface local --no-sandbox' \
          'models.runtime_exec.local.codex|provider accept NAME --surface local --executable PATH (or --clear)' 'models.runtime_exec|provider accept NAME --surface local --executable PATH' \
          'models.reads_ack.local.codex|provider accept' 'models.reads_ack|provider accept'; do
  IFS='|' read -r k want <<<"$kw"
  msg=$(project_unset demo "$k" 2>&1); rc=$?
  { [ $rc = 2 ] && grep -q "qargi $want" <<<"$msg" && cmp -s $T/gated.json $T/c/projects/demo.json; } && echo "ok   unset refuses $k with exit 2 and points to qargi $want" || { echo "FAIL unset $k (rc=$rc): $msg"; fail=1; }
done
cp $T/before.json $T/c/projects/demo.json
# a member never runs it: from a member's run directory, or with the member mark in the environment
$DA project set demo backlog.file /srv/b.md >/dev/null 2>&1; cp $T/c/projects/demo.json $T/before.json
msg=$(cd "$T/mrun/clone" && "$ROOT/bin/qargi" project unset demo backlog.file 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'not available in a member run' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   unset is refused in a member's run directory" || { echo "FAIL unset in a run dir (rc=$rc): $msg"; fail=1; }
msg=$(env "QARGI_MEMBER_""RUN=1" $DA project unset demo backlog.file 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'not available in a member run' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   unset is refused with the member mark in the environment" || { echo "FAIL unset with the mark (rc=$rc): $msg"; fail=1; }
# a check that cannot answer is a refusal, not "not a member": the same script from a copy of lib/ whose marshal_refs.py cannot be imported (python's message stays on stderr)
msg=$(cd "$T" && "$T/lib2/project.sh" unset demo backlog.file 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'could not tell whether this is a member run' <<<"$msg" && grep -q 'broken' <<<"$msg" && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   unset is refused when the member check fails (fail closed)" || { echo "FAIL unset with a failing check (rc=$rc): $msg"; fail=1; }
project_unset demo backlog.file >/dev/null 2>&1; cp $T/before.json $T/c/projects/demo.json
# the store the gated verbs use (provider enable|disable|accept) takes only those two keys, and only what the answers' own validation accepts
# (run from the scratch fixture: the store refuses the owner's answers in a member run, and a member's clone is one even when this test is the work)
ga() { local py=$ROOT/lib/gated_answers.py; (cd "$T" && python3 -I "$py" "$@"); }
GA=ga; cp $T/c/projects/demo.json $T/before.json
for kv in 'budget_cents|5' 'models.provider.local|"claude"' 'models|{}' 'roles.build.effort|"low"' 'models.accept_no_barrier.moon|{"by":"a","at":"2026-11-02T00:00:00Z","reason":"r"}' \
          'models.accept_no_barrier.local|{"by":"a"}' 'models.reads_ack|{"local":{}}' 'models.reads_ack.local|{}' 'models.reads_ack.cloud.codex|{"by":"a","at":"2026-12-12T12:00:00Z"}' \
          'models.reads_ack.local.codex|{"by":"a"}' 'models.reads_ack.local.codex|{"by":"a","at":"2026-12-12T12:00:00Z","reason":"r"}' 'models.reads_ack.local.Codex|{"by":"a","at":"2026-12-12T12:00:00Z"}'; do
  IFS='|' read -r k v <<<"$kv"
  msg=$($GA store demo "$k" "$v" 2>&1); rc=$?
  { [ $rc != 0 ] && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   gated_answers stores nothing for $k=$v" || { echo "FAIL gated_answers $k=$v (rc=$rc): $msg"; fail=1; }
done
$GA store demo models.extensions '["x"]' >/dev/null 2>&1 && [ "$(jq -c .models.extensions $T/c/projects/demo.json)" = '["x"]' ] && [ "$(stat -c %a $T/c/projects/demo.json)" = 600 ] \
  && echo "ok   gated_answers stores models.extensions" || { echo "FAIL gated_answers models.extensions"; fail=1; }
$GA store demo models.reads_ack.local.codex '{"by":"a","at":"2026-12-12T12:00:00Z"}' >/dev/null 2>&1 && [ "$(jq -c .models.reads_ack $T/c/projects/demo.json)" = '{"local":{"codex":{"by":"a","at":"2026-12-12T12:00:00Z"}}}' ] \
  && echo "ok   gated_answers stores models.reads_ack.local.RUNTIME" || { echo "FAIL gated_answers models.reads_ack.local.codex"; fail=1; }
# the pinned program of a runtime: only the exact path models.runtime_exec.local.RUNTIME, only a valid record; remove takes it out with the objects left empty
cp $T/c/projects/demo.json $T/held.json
for kv in "models.runtime_exec|{\"local\":{\"codex\":$REXE}}" "models.runtime_exec.local|{\"codex\":$REXE}" "models.runtime_exec.cloud.codex|$REXE" \
          "models.runtime_exec.local.codex.program|\"/opt/fake/bin/cli\"" "models.runtime_exec.local.codex|$(jq -c '.program="bin/cli"' <<<"$REXE")" \
          "models.runtime_exec.local.codex|$(jq -c '.script={path:"/opt/fake/lib/cli.js",sha256:.sha256,flags:["-EE"]}' <<<"$REXE")"; do
  IFS='|' read -r k v <<<"$kv"
  msg=$($GA store demo "$k" "$v" 2>&1); rc=$?
  { [ $rc != 0 ] && cmp -s $T/held.json $T/c/projects/demo.json; } && echo "ok   gated_answers stores nothing for $k=$v" || { echo "FAIL gated_answers $k=$v (rc=$rc): $msg"; fail=1; }
done
msg=$($GA remove demo models.runtime_exec.local.codex 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'models.runtime_exec.local.codex is not set for project demo' <<<"$msg" && cmp -s $T/held.json $T/c/projects/demo.json; } \
  && echo "ok   gated_answers remove of a path that is not set is refused and changes nothing" || { echo "FAIL gated_answers remove unset (rc=$rc): $msg"; fail=1; }
$GA store demo models.runtime_exec.local.codex "$REXE" >/dev/null 2>&1 && [ "$(jq -c .models.runtime_exec.local.codex $T/c/projects/demo.json)" = "$(jq -c . <<<"$REXE")" ] \
  && echo "ok   gated_answers stores models.runtime_exec.local.RUNTIME" || { echo "FAIL gated_answers models.runtime_exec.local.codex"; fail=1; }
$GA remove demo models.runtime_exec.local.codex >/dev/null 2>&1 && [ "$(jq -c '.models | has("runtime_exec")' $T/c/projects/demo.json)" = false ] \
  && echo "ok   gated_answers removes models.runtime_exec.local.RUNTIME and the objects left empty" || { echo "FAIL gated_answers remove models.runtime_exec.local.codex"; fail=1; }
msg=$(cd "$T" && env "QARGI_MEMBER_""RUN=1" python3 -I "$ROOT/lib/gated_answers.py" store demo models.runtime_exec.local.codex "$REXE" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'models.runtime_exec is not stored in a member run' <<<"$msg" && [ "$(jq -c '.models | has("runtime_exec")' $T/c/projects/demo.json)" = false ]; } \
  && echo "ok   gated_answers refuses models.runtime_exec in a member run" || { echo "FAIL gated_answers member run (rc=$rc): $msg"; fail=1; }
cp $T/before.json $T/c/projects/demo.json
# project init writes the whole answers file, so it is a route to the same keys: a file that carries models.extensions or models.accept_no_barrier is
# refused when it would add or change them (a fresh init: when it has them at all); the file is stored only if it leaves them as they are
GATEKEYS='.models.extensions=["x"]|.models.accept_no_barrier={local:{by:"a",at:"2026-11-02T00:00:00Z",reason:"r"}}|.models.reads_ack={local:{codex:{by:"a",at:"2026-12-12T12:00:00Z"}}}'"|$SBOX_KEY|$REXE_KEY"
for f in '.models.extensions=["x"]' '.models.accept_no_barrier={local:{by:"a",at:"2026-11-02T00:00:00Z",reason:"r"}}' '.models.reads_ack={local:{codex:{by:"a",at:"2026-12-12T12:00:00Z"}}}' "$SBOX_KEY" "$REXE_KEY"; do
  jq "$f | .project=\"fresh\"" <<<"$base" > $T/g.json
  msg=$($DA project init fresh --answers $T/g.json 2>&1); rc=$?
  { [ $rc != 0 ] && [ ! -e $T/c/projects/fresh.json ] && grep -q "qargi provider" <<<"$msg"; } && echo "ok   init of a new project refuses $f and names the verbs" || { echo "FAIL fresh init $f (rc=$rc): $msg"; fail=1; }
done
jq '.models.extensions=[] | .models.accept_no_barrier={} | .project="fresh"' <<<"$base" > $T/g.json
$DA project init fresh --answers $T/g.json >/dev/null 2>&1 && echo "ok   init takes empty gated keys (a project whose extensions were all disabled)" || { echo "FAIL init refused empty gated keys"; fail=1; }
rm -f $T/c/projects/fresh.json
cp $T/c/projects/demo.json $T/before.json
for f in '.models.extensions=["x"]' '.models.accept_no_barrier={local:{by:"a",at:"2026-11-02T00:00:00Z",reason:"r"}}' '.models.reads_ack={local:{codex:{by:"a",at:"2026-12-12T12:00:00Z"}}}' "$SBOX_KEY" "$REXE_KEY"; do
  jq "$f | .project=\"demo\"" <<<"$base" > $T/g.json
  msg=$($DA project init demo --answers $T/g.json --force 2>&1); rc=$?
  { [ $rc != 0 ] && cmp -s $T/before.json $T/c/projects/demo.json && grep -q "qargi provider" <<<"$msg"; } && echo "ok   init --force refuses to add $f" || { echo "FAIL init --force $f (rc=$rc): $msg"; fail=1; }
done
# once the stored answers hold them (a gated verb put them there), a file that keeps them as they are is fine, one that adds or changes an entry is not, and one that drops an entry is (that only narrows trust)
jq "$GATEKEYS" $T/c/projects/demo.json > $T/g.json && mv $T/g.json $T/c/projects/demo.json; cp $T/c/projects/demo.json $T/before.json
jq '.budget_cents = 777' $T/before.json > $T/g.json
$DA project init demo --answers $T/g.json --force >/dev/null 2>&1 && [ "$(jq .budget_cents $T/c/projects/demo.json)" = 777 ] && [ "$(jq -c .models.extensions $T/c/projects/demo.json)" = '["x"]' ] \
  && echo "ok   init --force with the gated keys unchanged stores the rest" || { echo "FAIL init --force with the gated keys unchanged"; fail=1; }
cp $T/c/projects/demo.json $T/before.json
for f in '.models.extensions=["x","y"]' '.models.accept_no_barrier.local.reason="other"' '.models.reads_ack.local.codex.at="2026-12-13T12:00:00Z"' '.models.accept_no_sandbox.local.codex.reason="other"' '.models.runtime_exec.local.codex.program="/opt/fake/bin/other"' '.models.runtime_exec.local.codex.by="other"'; do
  jq "$f" $T/before.json > $T/g.json
  msg=$($DA project init demo --answers $T/g.json --force 2>&1); rc=$?
  { [ $rc != 0 ] && cmp -s $T/before.json $T/c/projects/demo.json; } && echo "ok   init --force refuses to change the stored keys ($f)" || { echo "FAIL init --force $f (rc=$rc): $msg"; fail=1; }
done
# dropping a stored entry only narrows trust, so a file may do it
for f in 'del(.models.extensions)' 'del(.models.accept_no_barrier)' 'del(.models.accept_no_sandbox.local.codex)'; do
  jq "$f" $T/before.json > $T/g.json
  $DA project init demo --answers $T/g.json --force >/dev/null 2>&1 && [ "$(jq -c "$(sed 's/^del(\(.*\))$/\1/' <<<"$f")" $T/c/projects/demo.json)" = null ] \
    && echo "ok   init --force may drop a stored gated key ($f)" || { echo "FAIL init --force $f was not stored"; fail=1; }
  cp $T/before.json $T/c/projects/demo.json
done
# but not the pinned program: without it a member is started with what PATH holds, which is wider than the one file the owner approved
for f in 'del(.models.runtime_exec.local.codex)' 'del(.models.runtime_exec)'; do
  jq "$f" $T/before.json > $T/g.json
  msg=$($DA project init demo --answers $T/g.json --force 2>&1); rc=$?
  { [ $rc != 0 ] && cmp -s $T/before.json $T/c/projects/demo.json && grep -q 'models.runtime_exec' <<<"$msg"; } \
    && echo "ok   init --force refuses to drop the pinned program ($f)" || { echo "FAIL init --force $f (rc=$rc): $msg"; fail=1; }
done
# attach --force keeps the stored keys as they are (it replaces only what it detects)
AF=$T/afrepo; git init -q -b main "$AF"; echo x > "$AF/README"; git -C "$AF" -c user.name=t -c user.email=t@example.net add -A; git -C "$AF" -c user.name=t -c user.email=t@example.net commit -q -m one
out=$($DA project attach "$AF" --name afp --url https://github.com/example/afp 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA project attach "$AF" --name afp --url https://github.com/example/afp --plan "$tok" --approved go >/dev/null 2>&1
jq "$GATEKEYS" $T/c/projects/afp.json > $T/g.json && mv $T/g.json $T/c/projects/afp.json; cp $T/c/projects/afp.json $T/before.json
out=$($DA project attach "$AF" --name afp --url https://github.com/example/afp --force 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
$DA project attach "$AF" --name afp --url https://github.com/example/afp --force --plan "$tok" --approved go >/dev/null 2>&1
{ [ "$(jq -c .models.extensions $T/c/projects/afp.json)" = '["x"]' ] && [ "$(jq -c .models.accept_no_barrier $T/c/projects/afp.json)" = "$(jq -c .models.accept_no_barrier $T/before.json)" ]; } \
  && echo "ok   attach --force keeps the stored gated keys as they are" || { echo "FAIL attach --force changed the gated keys"; fail=1; }
# attach does not guess a provider and stores none; it says so, in the plan and after storing, and the stored answers still validate
AR=$T/arepo; git init -q -b main "$AR"; echo x > "$AR/README"; git -C "$AR" -c user.name=t -c user.email=t@example.net add -A
git -C "$AR" -c user.name=t -c user.email=t@example.net commit -q -m one
out=$($DA project attach "$AR" --name provless --url https://github.com/example/provless 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
grep -q '^finding: models.provider is not set and there is no default provider: qargi project set provless models.provider PROVIDER' <<<"$out" && echo "ok   the attach plan says no provider is set" || { echo "FAIL attach plan finding: $out"; fail=1; }
out=$($DA project attach "$AR" --name provless --url https://github.com/example/provless --plan "$tok" --approved go 2>&1)
grep -q '^finding: models.provider is not set' <<<"$out" && [ "$(jq -r '.models.provider // "none"' $T/c/projects/provless.json)" = none ] && echo "ok   attach stores no models.provider and says so" || { echo "FAIL attach stores a provider: $out"; fail=1; }
$DA project validate provless >/dev/null 2>&1 && echo "ok   the stored answers of an attached project validate" || { echo "FAIL attached project does not validate"; fail=1; }
# the hint about a repository's own skills names the provider's directory, and every provider's while the project has none
TOOL=$T/tool; mkdir -p "$TOOL"
copy_tool "$ROOT" "$TOOL"
# shellcheck source=fakeprov.sh
. "$ROOT/tests/fakeprov.sh"
fake_runtime "$ROOT" "$TOOL" agentx local '.adapter = null | .resources.skills.project_dir = ".agent/skills" | .session.render_target = "agentx-render"'
FX=$TOOL/bin/qargi
HR=$T/hrepo; git init -q -b main "$HR"; echo x > "$HR/README"; git -C "$HR" -c user.name=t -c user.email=t@example.net add -A; git -C "$HR" -c user.name=t -c user.email=t@example.net commit -q -m one
mkdir -p "$HR/.agent/skills/one" "$HR/.claude/skills/two"; echo x > "$HR/.agent/skills/one/SKILL.md"; echo x > "$HR/.claude/skills/two/SKILL.md"
out=$($FX project attach "$HR" --name hintp --url https://github.com/example/hintp 2>&1); tok=$(sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$out")
grep -qx "repo has its own .agent/skills (1 skill): qargi packs link hintp offers to use the library's instead and shows which are new" <<<"$out" && grep -qx "repo has its own .claude/skills (1 skill): qargi packs link hintp offers to use the library's instead and shows which are new" <<<"$out" \
  && echo "ok   no provider yet: the hint is given for the skills directory of every provider" || { echo "FAIL hint for every provider: $out"; fail=1; }
$FX project attach "$HR" --name hintp --url https://github.com/example/hintp --plan "$tok" --approved go >/dev/null 2>&1; $FX project set hintp models.provider agentx >/dev/null 2>&1
out=$($FX project attach "$HR" --name hintp 2>&1)
grep -qx "repo has its own .agent/skills (1 skill): qargi packs link hintp offers to use the library's instead and shows which are new" <<<"$out" && ! grep -q "repo has its own .claude/skills" <<<"$out" \
  && echo "ok   a project with a provider: the hint names that provider's skills directory only" || { echo "FAIL hint for the provider: $out"; fail=1; }

fi
if part env; then

# --- verify.environment: validation, the gated change and the approved declaration (lib/project.sh; the declaration and the state entry are lib/suite_env.py's)
# The answer is a declaration a whole-suite run is started under; `project set|unset` changes it (a loosening takes a plan token and the owner's words),
# the declaration last accepted is kept in the state (STATE/verify-env.json) and every route that stores a whole answers file must leave it as it is.
vcase() { # NAME EXPECTED-EXIT 'jq filter on the template answers' [GREP]: validate
  local f=$T/v.json; jq "$3" <<<"$base" > "$f"; local out rc=0; out=$($DA project validate "$f" 2>&1) || rc=$?
  if [ "$rc" = "$2" ] && { [ -z "${4:-}" ] || grep -q -- "$4" <<<"$out"; }; then vok "$1"; else vno "$1" "exit $rc, wanted $2: $out"; fi
}
# validation: the launcher's problems() decides; every line names verify-env-invalid
vcase "verify.environment: an empty object is valid (the defaults)"   0 '.verify={environment:{}}'
vcase "verify.environment: null is valid (off)"                       0 '.verify={environment:null}'
vcase "verify: no environment key is valid (off)"                     0 '.verify={}'
vcase "verify.environment: the example of the design is valid"        0 '.verify={environment:{fds:"ci-like",ci_fds:[142,145],cpu_quota:"200%",env_pass:["LANG"],env_set:{EXAMPLE_OFFLINE:"1"}}}'
vcase "verify.environment: cpu_quota max and null are valid"          0 '.verify={environment:{cpu_quota:"max"}} | .verify.environment.cpu_quota=null'
vcase "verify: not an object"                                         1 '.verify="x"' 'verify-env-invalid: verify: an object'
vcase "verify: an unknown key"                                        1 '.verify={environment:{},other:1}' 'verify-env-invalid: verify.other: unknown key'
vcase "verify.environment: not an object"                             1 '.verify={environment:true}' 'verify-env-invalid: verify.environment: '
vcase "verify.environment: an unknown key (signals)"                  1 '.verify={environment:{signals:"default"}}' "verify-env-invalid: verify.environment: unknown key 'signals'"
vcase "verify.environment: an unknown key (tty)"                      1 '.verify={environment:{tty:"none"}}' "unknown key 'tty'"
vcase "verify.environment: fds is neither close nor ci-like"          1 '.verify={environment:{fds:"open"}}' 'fds:'
vcase "verify.environment: ci_fds without ci-like"                    1 '.verify={environment:{ci_fds:[142,145]}}' 'ci_fds is accepted only with fds ci-like'
vcase "verify.environment: ci_fds of one number"                      1 '.verify={environment:{fds:"ci-like",ci_fds:[3]}}' 'ci_fds:'
vcase "verify.environment: ci_fds of three numbers"                   1 '.verify={environment:{fds:"ci-like",ci_fds:[3,4,5]}}' 'ci_fds:'
vcase "verify.environment: ci_fds of two equal numbers"               1 '.verify={environment:{fds:"ci-like",ci_fds:[4,4]}}' 'ci_fds:'
vcase "verify.environment: ci_fds out of range"                       1 '.verify={environment:{fds:"ci-like",ci_fds:[2,1024]}}' 'ci_fds:'
vcase "verify.environment: cpu_quota below the minimum"               1 '.verify={environment:{cpu_quota:"9%"}}' 'cpu_quota:'
vcase "verify.environment: cpu_quota above the maximum"               1 '.verify={environment:{cpu_quota:"12801%"}}' 'cpu_quota:'
vcase "verify.environment: cpu_quota as a number"                     1 '.verify={environment:{cpu_quota:200}}' 'cpu_quota:'
vcase "verify.environment: env_pass is not a list"                    1 '.verify={environment:{env_pass:"LANG"}}' 'env_pass:'
vcase "verify.environment: a name that is not a name"                 1 '.verify={environment:{env_pass:["1BAD"]}}' 'env_pass:'
vcase "verify.environment: PATH is always passed"                     1 '.verify={environment:{env_pass:["PATH"]}}' 'PATH always passes'
vcase "verify.environment: HOME is always passed"                     1 '.verify={environment:{env_set:{HOME:"/x"}}}' 'HOME always passes'
vcase "verify.environment: a QARGI_ name"                             1 '.verify={environment:{env_set:{QARGI_X:"1"}}}' 'no QARGI_\* name'
vcase "verify.environment: a cloud-binding name run_clean removes"    1 '.verify={environment:{env_pass:["ANTHROPIC_PROFILE"]}}' 'ANTHROPIC_PROFILE'
vcase "verify.environment: a name in both lists"                      1 '.verify={environment:{env_pass:["LANG"],env_set:{LANG:"C"}}}' 'LANG is in both env_pass and env_set'
vcase "verify.environment: a name twice in env_pass"                  1 '.verify={environment:{env_pass:["LANG","LANG"]}}' 'listed twice'
vcase "verify.environment: env_set is not an object"                  1 '.verify={environment:{env_set:["A"]}}' 'env_set:'
vcase "verify.environment: an env_set value with a line break"        1 '.verify={environment:{env_set:{A:"x\ny"}}}' 'env_set:'
vcase "verify.environment: an env_set value that is not a string"     1 '.verify={environment:{env_set:{A:1}}}' 'env_set:'

# off changes nothing: no verify answer, no state file; an unrelated set and unset read no state and leave it absent
echo "$base" | jq '.project="vdemo"' > $T/vd.json
$DA project init vdemo --answers $T/vd.json >/dev/null 2>&1 || vno "init vdemo"
vset vdemo budget_cents 600 >/dev/null 2>&1; vset vdemo review.scrub scripts/x >/dev/null 2>&1; project_unset vdemo review.scrub >/dev/null 2>&1
[ ! -e "$VST" ] && vok "off in both places: init, set and unset of other answers leave no state file" || vno "a state file was made for a project without the setting"

# a first declaration is plain: no token, the entry follows the answers and says which verb wrote it; the state file is mode 600
rm -f "$VAL"
msg=$(vset vdemo verify.environment '{"fds":"ci-like","cpu_quota":"200%"}' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(vans vdemo)" = '{"cpu_quota":"200%","fds":"ci-like"}' ] && [ "$(vent vdemo)" = '{"ci_fds":[142,145],"cpu_quota":"200%","env_pass":[],"env_set":{},"fds":"ci-like"}' ] \
  && [ "$(jq -r .projects.vdemo.by "$VST")" = set ] && [ "$(stat -c %a "$VST")" = 600 ] && ! grep -q verify-environment-loosened "$VAL" 2>/dev/null; } \
  && vok "set: a first declaration is plain; the entry holds the normalised declaration, the verb, mode 600; nothing is audited as a loosening" || vno "first declaration (rc=$rc)" "$msg; entry $(vent vdemo)"
grep -q '"verb":"project:set"' "$VAL" && vok "set: a change of verify.environment still writes the project:set audit line" || vno "no project:set audit line"
# the other answers do not read it: set of an unrelated key leaves the entry alone
before=$(cat "$VST"); vset vdemo budget_cents 601 >/dev/null 2>&1; [ "$(cat "$VST")" = "$before" ] && vok "set: an unrelated answer leaves the state untouched" || vno "state changed by an unrelated set"

# tightening is plain: the quota goes down, the key below the object works (set one key, the comparison is of the whole declaration)
msg=$(vset vdemo verify.environment.cpu_quota '"100%"' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(vans vdemo)" = '{"cpu_quota":"100%","fds":"ci-like"}' ] && [ "$(jq -c .projects.vdemo.declared.cpu_quota "$VST")" = '"100%"' ]; } && vok "set: a lower cpu_quota is plain, by the object or by the key below it" || vno "lower quota (rc=$rc)" "$msg"

# a loosening is refused with a token, in the answers and in the state nothing changes; the message names the code, the reason and the token
for c in 'verify.environment.cpu_quota|"300%"|a higher quota' 'verify.environment.cpu_quota|"max"|max is weaker than a quota' 'verify.environment.cpu_quota|null|no quota is weaker' \
         'verify.environment.fds|"close"|fds changes' 'verify.environment.env_pass|["LANG"]|env_pass changes' 'verify.environment.env_set|{"A":"1"}|env_set changes' \
         'verify.environment|null|removal' 'verify.environment|{}|a smaller declaration' 'verify|{}|verify as an object without the setting'; do
  IFS='|' read -r p v w <<<"$c"; before=$(vsnap vdemo)
  msg=$(vset vdemo "$p" "$v" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && [ -n "$(vtok <<<"$msg")" ] && [ "$before" = "$(vsnap vdemo)" ]; } && vok "set $p $v ($w): refused with the code and a token, nothing changed" || vno "set $p $v (rc=$rc)" "$msg"
done
msg=$(project_unset vdemo verify.environment 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ]; } && vok "unset verify.environment: refused as a removal, nothing changed" || vno "unset removal (rc=$rc)" "$msg"
msg=$(project_unset vdemo verify.environment.fds 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ]; } && vok "unset of a key below it: refused when that loosens (fds goes back to close)" || vno "unset fds (rc=$rc)" "$msg"
# an invalid declaration is refused by validate before any of that, with the code
msg=$(vset vdemo verify.environment '{"ci_fds":[1,2]}' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-invalid: verify.environment: ' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ]; } && vok "set: an invalid declaration is refused with verify-env-invalid, nothing changed" || vno "invalid declaration (rc=$rc)" "$msg"

# the token covers project, old id and new id: it is the same for the same change, other for another; a wrong or missing half is refused again
t1=$(vset vdemo verify.environment '{"fds":"close"}' 2>&1 | vtok); t1b=$(vset vdemo verify.environment '{"fds":"close"}' 2>&1 | vtok)
t2=$(vset vdemo verify.environment '{"env_pass":["LANG"]}' 2>&1 | vtok)
{ [ -n "$t1" ] && [ "$t1" = "$t1b" ] && [ "$t1" != "$t2" ]; } && vok "the token is stable for one change and differs for another" || vno "tokens: $t1 $t1b $t2"
# the token is a line of its own, the last of standard output, so --json reads it; the refusal and "nothing changed" stay on standard error
before=$(vsnap vdemo); out=$(vset vdemo verify.environment '{"fds":"close"}' 2>/dev/null); rc=$?
js=$(vset vdemo verify.environment '{"fds":"close"}' --json 2>/dev/null); rcj=$?
{ [ $rc = 1 ] && [ $rcj = 1 ] && [ "$(tail -n1 <<<"$out" | vtok)" = "$t1" ] && [ "$(jq -r '.token + " " + (.exit | tostring)' <<<"$js")" = "$t1 1" ] \
  && [ "$before" = "$(vsnap vdemo)" ]; } && vok "the loosening's token is the last line of standard output, and --json reads it" || vno "token line (rc=$rc/$rcj)" "$out / $js"
for args in "--plan $t2 --approved words" "--plan 000000000000 --approved words" "--plan $t1" "--approved words" "--plan $t1 --approved"; do
  before=$(vsnap vdemo)
  # shellcheck disable=SC2086
  msg=$(vset vdemo verify.environment '{"fds":"close"}' $args 2>&1); rc=$?
  case $args in "--plan $t1 --approved") want=2;; *) want=1;; esac
  { [ $rc = $want ] && [ "$before" = "$(vsnap vdemo)" ]; } && vok "set with '${args//$t1/T1}': refused, nothing changed" || vno "set with '$args' (rc=$rc, wanted $want)" "$msg"
done
grep -q 'does not cover this change' <<<"$(vset vdemo verify.environment '{"fds":"close"}' --plan "$t2" --approved words 2>&1)" && vok "a token for another change is said not to cover this one" || vno "no message for a token of another change"

# with the token and the owner's words the loosening is applied: answers, state, an audit line with the words
rm -f "$VAL"
msg=$(vset vdemo verify.environment '{"fds":"close"}' --plan "$t1" --approved "the owner agreed to close" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(vans vdemo)" = '{"fds":"close"}' ] && [ "$(vent vdemo)" = '{"cpu_quota":"max","env_pass":[],"env_set":{},"fds":"close"}' ]; } && vok "set --plan T --approved W applies a loosening to the answers and the state" || vno "approved loosening (rc=$rc)" "$msg"
line=$(grep '"verb":"project:verify-environment-loosened"' "$VAL" | tail -1)
{ [ -n "$line" ] && [ "$(jq -r .approved <<<"$line")" = "the owner agreed to close" ] && grep -q 'vdemo verify.environment (' <<<"$(jq -r .detail <<<"$line")" && grep -q 'fds changes' <<<"$(jq -r .detail <<<"$line")"; } \
  && vok "and writes audit_log project:verify-environment-loosened with the old and new id, the reasons and the words" || vno "audit line: $line"
# going from a declared quota to the default is a loosening; from max to a quota is plain again
msg=$(vset vdemo verify.environment '{"fds":"close","cpu_quota":"400%"}' 2>&1); [ $? = 0 ] && [ "$(vent vdemo | jq -c .cpu_quota)" = '"400%"' ] && vok "set: from max to a quota is plain" || vno "max to quota: $msg"

# removal: set null and unset with the token; the entry stores null (not no entry), so the removal is remembered
t=$(vset vdemo verify.environment null 2>&1 | vtok)
msg=$(vset vdemo verify.environment null --plan "$t" --approved "turn it off" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(vans vdemo)" = null ] && [ "$(vent vdemo)" = null ] && [ "$(jq -c .projects.vdemo.declared "$VST")" = null ]; } && vok "set null with the token removes the declaration; the entry stores declared null" || vno "removal (rc=$rc)" "$msg"
# from off, a declaration is a plain tightening again (nothing is declared)
msg=$(vset vdemo verify.environment '{"fds":"ci-like","env_pass":["LANG"]}' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq -c .projects.vdemo.declared.env_pass "$VST")" = '["LANG"]' ]; } && vok "set: a declaration where the approved one is off is plain" || vno "declaration after off (rc=$rc)" "$msg"
t=$(project_unset vdemo verify.environment 2>&1 | vtok)
msg=$(project_unset vdemo verify.environment --plan "$t" --approved "remove it" 2>&1); rc=$?
{ [ $rc = 0 ] && { [ "$(vans vdemo)" = '"no verify"' ] || [ "$(vans vdemo)" = null ]; } && [ "$(jq -c .projects.vdemo.declared "$VST")" = null ] && grep -q 'remove it' "$VAL"; } && vok "unset --plan T --approved W removes the key and records off" || vno "unset with the token (rc=$rc)" "$msg"
$DA project validate vdemo >/dev/null 2>&1 && vok "the project is valid after the removal" || vno "validate after removal"

# --plan and --approved belong to this answer: elsewhere they are a usage error, and an unknown option is too
for a in 'set vdemo budget_cents 5 --plan x' 'set vdemo budget_cents 5 --approved x' 'set vdemo budget_cents 5 --bogus' 'set vdemo verify.environment {} --bogus' 'set vdemo verify.environment {} --plan'; do
  # shellcheck disable=SC2086
  msg=$($DA project $a 2>&1); rc=$?; [ $rc = 2 ] && vok "project $a: usage error (exit 2)" || vno "project $a (rc=$rc)" "$msg"
done
msg=$(project_unset vdemo budget_cents --plan x 2>&1); rc=$?; [ $rc = 2 ] && grep -q 'apply only to verify.environment' <<<"$msg" && vok "unset of another answer with --plan: usage error" || vno "unset --plan elsewhere (rc=$rc)" "$msg"

# the approved declaration is the old side, never the answers file: a hand edit to off, then a plain set, does not count as a first declaration
vset vdemo verify.environment '{"fds":"ci-like","cpu_quota":"200%"}' >/dev/null 2>&1; apx=$(vent vdemo)
jq 'del(.verify)' "$T/c/projects/vdemo.json" > $T/hand.json && cp $T/hand.json "$T/c/projects/vdemo.json"
before=$(vsnap vdemo)
msg=$(vset vdemo verify.environment '{"fds":"close"}' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ] && [ "$(vent vdemo)" = "$apx" ]; } && vok "after a hand edit to off, a plain set is compared with the approved declaration, not with the file: it asks for the token" || vno "hand edit then set (rc=$rc)" "$msg"
# the same file, set back to the approved declaration, is plain (it restores what was approved)
msg=$(vset vdemo verify.environment '{"fds":"ci-like","cpu_quota":"200%"}' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(vans vdemo)" = '{"cpu_quota":"200%","fds":"ci-like"}' ] && [ "$(vent vdemo)" = "$apx" ]; } && vok "setting the approved declaration again restores the answers and leaves the entry as it is" || vno "restore (rc=$rc)" "$msg"

# the apply hint of a refused change names what the verb takes: set a VALUE, unset none
msg=$(vset vdemo verify.environment null 2>&1); tok=$(vtok <<<"$msg")
grep -q "apply with: qargi project set vdemo verify.environment VALUE --plan $tok " <<<"$msg" && vok "set: the apply hint names a VALUE" || vno "set apply hint" "$msg"
msg=$(project_unset vdemo verify.environment 2>&1); utok=$(vtok <<<"$msg")
# (the whole line, anchored at its end: nothing, no VALUE and no ellipsis, stands between the key and --plan)
grep -q "apply with: qargi project unset vdemo verify.environment --plan $utok --approved \"<the owner's words>\")\$" <<<"$msg" && vok "unset: the apply hint takes no value" || vno "unset apply hint" "$msg"

# a member run never changes the declaration, with the token or without: the token is printed to whoever asks, so the owner's words are the only barrier
# and an agent's words are no one's approval (as unset, and as the guard's refusal of project set of verify)
before=$(vsnap vdemo); rm -f "$VAL"
for pv in 'verify.environment|null' 'verify.environment.cpu_quota|"100%"' 'verify|{}' 'verify.environment|{"fds":"ci-like","cpu_quota":"200%"}'; do
  IFS='|' read -r p v <<<"$pv"
  msg=$(cd "$T/mrun/clone" && "$ROOT/bin/qargi" project set vdemo "$p" "$v" --plan "$tok" --approved a-member-wrote-this 2>&1); rc=$?
  { [ $rc = 2 ] && grep -q 'project set of verify.* is not available in a member run' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ] && [ ! -e "$VAL" ]; } \
    && vok "set $p $v in a member's run directory: refused with exit 2, nothing changed or audited" || vno "set $p $v in a run dir (rc=$rc)" "$msg"
done
msg=$(cd "$T" && env "QARGI_MEMBER_""RUN=1" "$ROOT/bin/qargi" project set vdemo verify.environment null --plan "$tok" --approved a-member-wrote-this 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'not available in a member run' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ]; } && vok "set of verify.environment with the member mark in the environment: refused, nothing changed" || vno "set with the mark (rc=$rc)" "$msg"
msg=$(cd "$T" && "$T/lib2/project.sh" set vdemo verify.environment null --plan "$tok" --approved a-member-wrote-this 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'could not tell whether this is a member run' <<<"$msg" && grep -q 'broken' <<<"$msg" && [ "$before" = "$(vsnap vdemo)" ]; } && vok "set of verify.environment when the member check fails: refused (fail closed), nothing changed" || vno "set with a failing check (rc=$rc)" "$msg"
msg=$(cd "$T/mrun/clone" && "$ROOT/bin/qargi" project set vdemo budget_cents 602 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq .budget_cents "$T/c/projects/vdemo.json")" = 602 ] && [ "$(vent vdemo | jq -c .cpu_quota)" = '"200%"' ]; } && vok "a member run still sets an answer that is not verify" || vno "member set of another answer (rc=$rc)" "$msg"

# one lock spans the comparison and both writes: while another change holds it a set waits (and, cut short, changes nothing); then it goes through
# (the holder keeps it until the test releases it, or for 30 seconds at most; the test waits until it holds it, with a deadline)
rm -f "$T/vheld" "$T/vrelease"
( flock 9; : > "$T/vheld"; for _ in $(seq 1 300); do [ -e "$T/vrelease" ] && break; sleep 0.1; done ) 9> "$T/s/verify-env.gate.lock" & hp=$!
for _ in $(seq 1 100); do [ -e "$T/vheld" ] && break; sleep 0.1; done
before=$(vsnap vdemo)
msg=$(cd "$T" && timeout 1 "$PROJECT_TOOL" project set vdemo verify.environment '{"fds":"ci-like","cpu_quota":"200%"}' 2>&1); rc=$?
{ [ $rc = 124 ] && [ "$before" = "$(vsnap vdemo)" ]; } && vok "set of verify.environment waits for the lock another change holds, and changes nothing when cut short" || vno "set while the lock is held (rc=$rc)" "$msg"
: > "$T/vrelease"; wait "$hp"
msg=$(vset vdemo verify.environment '{"fds":"ci-like","cpu_quota":"200%"}' 2>&1); rc=$?
[ $rc = 0 ] && vok "and goes through once the lock is free" || vno "set after the lock was free (rc=$rc)" "$msg"
# two plain sets at once, from "max": whichever runs second is judged against what the first stored, so the result is never the looser of the two
# (200% after 100% is a loosening and is refused); without one lock both could be judged against "max" and the later write win
for r in 1 2 3 4; do
  echo "$base" | jq --arg p "vrace$r" '.project = $p | .verify = {environment: {cpu_quota: "max"}}' > "$T/vr.json"
  $DA project init "vrace$r" --answers "$T/vr.json" >/dev/null 2>&1 || vno "init vrace$r"
  vset "vrace$r" verify.environment '{"cpu_quota":"100%"}' >"$T/ra.out" 2>&1 & pa=$!
  vset "vrace$r" verify.environment '{"cpu_quota":"200%"}' >"$T/rb.out" 2>&1 & pb=$!
  wait "$pa"; rca=$?; wait "$pb"; rcb=$?
  fin=$(vans "vrace$r"); st=$(vent "vrace$r" | jq -c .cpu_quota)
  { [ "$fin" = '{"cpu_quota":"100%"}' ] && [ "$st" = '"100%"' ] && [ $rca = 0 ] && { [ $rcb = 0 ] || [ $rcb = 1 ]; }; } \
    && vok "two plain sets at once (round $r): the answers and the entry agree on the tighter one (the other exited $rcb)" || vno "concurrent sets, round $r (a=$rca b=$rcb): answers $fin, entry $st" "$(cat "$T/ra.out" "$T/rb.out")"
done

# the routes that store a whole answers file leave the declaration as approved: init --force
cp "$T/c/projects/vdemo.json" $T/before.json; cp "$VST" $T/state.before
jq '.project = "vdemo"' $T/before.json > $T/g.json
for f in 'del(.verify)' '.verify.environment = null' '.verify.environment.fds = "close"' '.verify.environment.cpu_quota = "300%"' '.verify.environment.env_pass = ["LANG"]'; do
  jq "$f" $T/g.json > $T/g2.json
  msg=$($DA project init vdemo --answers $T/g2.json --force 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && grep -q 'qargi project set vdemo verify.environment JSON' <<<"$msg" && cmp -s $T/before.json "$T/c/projects/vdemo.json" && cmp -s $T/state.before "$VST"; } \
    && vok "init --force refuses a file that does not carry the approved declaration ($f), stores nothing" || vno "init --force $f (rc=$rc)" "$msg"
done
jq '.budget_cents = 888' $T/g.json > $T/g2.json
$DA project init vdemo --answers $T/g2.json --force >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq .budget_cents "$T/c/projects/vdemo.json")" = 888 ] && cmp -s $T/state.before "$VST"; } && vok "init --force with the declaration as approved stores the file and leaves the entry alone" || vno "init --force unchanged (rc=$rc)"
# the approved declaration spelled another way (defaults written out, keys in another order) is the same declaration
jq '.verify.environment = {cpu_quota:"200%", fds:"ci-like", ci_fds:[142,145], env_set:{}, env_pass:[]}' $T/g.json > $T/g2.json
$DA project init vdemo --answers $T/g2.json --force >/dev/null 2>&1 && vok "init --force: the same declaration with its defaults written out is accepted" || vno "init --force with defaults written out"
# a state entry that outlives the answers file: init with no project stored is compared too (no file, an entry)
rm -f "$T/c/projects/vdemo.json"
# (g.json is the stored answers, which carry the project's id; with no project stored a file that carries an id is refused, so the id is taken out)
jq 'del(.id)' $T/g.json > $T/g1.json
jq 'del(.verify)' $T/g1.json > $T/g2.json
msg=$($DA project init vdemo --answers $T/g2.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && [ ! -e "$T/c/projects/vdemo.json" ]; } && vok "init with no project stored, and an entry in the state: a file without the declaration is refused" || vno "init after the file was deleted (rc=$rc)" "$msg"
$DA project init vdemo --answers $T/g1.json >/dev/null 2>&1 && [ "$(vans vdemo)" = '{"cpu_quota":"200%","fds":"ci-like"}' ] && vok "and the file that carries it is stored" || vno "init with the approved declaration"
# the project is a new one with a new id: the later cases give init the stored answers, which carry it
jq --arg i "$(jq -r .id "$T/c/projects/vdemo.json")" '.id = $i' $T/g.json > $T/g.new && mv $T/g.new $T/g.json
# a first declaration through init: a project with no entry stores a file that declares one, and the entry follows
echo "$base" | jq '.project = "vfresh" | .verify = {environment: {fds: "ci-like"}}' > $T/vf.json
$DA project init vfresh --answers $T/vf.json >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .projects.vfresh.by "$VST")" = init ] && [ "$(vent vfresh | jq -c .fds)" = '"ci-like"' ]; } && vok "init: a file that declares one where there is no entry is a first declaration; the entry is written after it" || vno "init first declaration (rc=$rc)"
# new: a drafted file has no declaration, so an entry that is not off refuses it (nothing stored; the project's directory was made, which new says before)
python3 -I "$ROOT/lib/suite_env.py" approved set vnew '{"fds":"ci-like"}' --by test --state "$T/s" >/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
out=$($DA project new vnew --dir "$T/vnew" --url https://github.com/example/vnew 2>&1); tok=$(vtok <<<"$out")
msg=$($DA project new vnew --dir "$T/vnew" --url https://github.com/example/vnew --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && [ ! -e "$T/c/projects/vnew.json" ]; } && vok "new: the drafted answers carry no declaration, so an approved one in the state refuses them and nothing is stored" || vno "new with an entry (rc=$rc)" "$msg"
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
# new with no entry stores as before and writes no state
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
# a damaged store of the approved copies of runs.owned_refs stops project new before it makes anything
AS=$T/s/approved/owned-refs.json; mkdir -p "${AS%/*}"; [ ! -e "$AS" ] || cp "$AS" "$T/as.keep"
out=$($DA project new vnewd --dir "$T/vnewd" --url https://github.com/example/vnewd 2>&1); tok=$(vtok <<<"$out"); echo '{' > "$AS"
msg=$($DA project new vnewd --dir "$T/vnewd" --url https://github.com/example/vnewd --plan "$tok" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "cannot be read as the approved copies of runs.owned_refs" <<<"$msg" && grep -q "cannot be read; nothing was made" <<<"$msg" && [ ! -e "$T/vnewd" ] && vok "project new with a damaged store of approvals makes nothing" || vno "new with a damaged store of approvals (rc=$rc)" "$msg"
rm -f "$AS"; [ ! -e "$T/as.keep" ] || mv "$T/as.keep" "$AS"
out=$($DA project new vnew2 --dir "$T/vnew2" --url https://github.com/example/vnew2 2>&1); tok=$(vtok <<<"$out")
$DA project new vnew2 --dir "$T/vnew2" --url https://github.com/example/vnew2 --plan "$tok" --approved go >/dev/null 2>&1; rc=$?
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
{ [ $rc = 0 ] && [ -f "$T/c/projects/vnew2.json" ] && [ "$(vent vnew2)" = '"no entry"' ]; } && vok "new: with nothing approved the project is stored and no entry is written" || vno "new without an entry (rc=$rc)"
# attach --force keeps the declaration (the stored answers win the merge), and refuses when the stored answers no longer match the state
echo "$base" | jq '.project = "vatt" | .repo.path = ""' > $T/va.json
git -C "$VR" rev-parse -q --verify HEAD >/dev/null && vok "the attach repository has its commit (the identity is given on the command line)" || vno "the attach repository has no commit"
out=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt 2>&1); tok=$(vtok <<<"$out")
$DA project attach "$VR" --name vatt --url https://github.com/example/vatt --plan "$tok" --approved go >/dev/null 2>&1 || vno "attach vatt"
vset vatt verify.environment '{"fds":"ci-like"}' >/dev/null 2>&1; cp "$T/c/projects/vatt.json" $T/before.json
out=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt --force 2>&1); tok=$(vtok <<<"$out")
msg=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt --force --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(vans vatt)" = '{"fds":"ci-like"}' ] && [ "$(vent vatt | jq -c .fds)" = '"ci-like"' ]; } && vok "attach --force keeps the declaration and the entry" || vno "attach --force (rc=$rc)" "$msg"
jq 'del(.verify)' "$T/c/projects/vatt.json" > $T/hand.json && cp $T/hand.json "$T/c/projects/vatt.json"; cp "$T/c/projects/vatt.json" $T/before.json
out=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt --force 2>&1); tok=$(vtok <<<"$out")
msg=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt --force --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'verify-env-change-unapproved' <<<"$msg" && cmp -s $T/before.json "$T/c/projects/vatt.json"; } && vok "attach --force over answers edited by hand away from the approved declaration is refused, stores nothing" || vno "attach --force after a hand edit (rc=$rc)" "$msg"

# --- the project id (lib/project.sh id): made once by init, new and attach; kept by init --force and attach --force; never changed by set, unset or a file;
# every change of an answers file holds .NAME.lock. The callers run from $T, outside any member run directory, as vset does
HEX='^[0-9a-f]{32}$'; OTHERID=0123456789abcdef0123456789abcdef
pq() { (cd "$T" && "$PROJECT_TOOL" project "$@"); }
idn() { grep -c '"verb":"project:id"' "$VAL" 2>/dev/null || true; }       # the lines project id wrote
echo "$base" | jq '.project = "idp"' > $T/id1.json
msg=$(pq init idp --answers $T/id1.json 2>&1); rc=$?; id1=$(jq -r '.id // ""' $T/c/projects/idp.json)
{ [ $rc = 0 ] && grep -Eq "$HEX" <<<"$id1" && [ "$(stat -c %a $T/c/projects/idp.json)" = 600 ]; } && vok "id: init makes a 32-hex id" || vno "init makes an id (rc=$rc, id '$id1')" "$msg"
[ "$(pq show idp 2>/dev/null | jq -r .id)" = "$id1" ] && vok "id: show prints it" || vno "show prints the id"
[ "$(pq template idp | jq 'has("id")')" = false ] && vok "id: the template has none" || vno "the template holds an id"
pq init idp --answers $T/id1.json --force >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .id $T/c/projects/idp.json)" = "$id1" ]; } && vok "id: init --force of a file without id keeps the stored one" || vno "init --force keeps the id (rc=$rc)"
jq --arg i "$id1" '.id = $i | .budget_cents = 601' $T/id1.json > $T/id2.json
pq init idp --answers $T/id2.json --force >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .id $T/c/projects/idp.json)" = "$id1" ] && [ "$(jq .budget_cents $T/c/projects/idp.json)" = 601 ]; } && vok "id: init --force of a file with the stored id stores it" || vno "init --force with the same id (rc=$rc)"
# a file with another id: refused, exit 1, the file as it was
jq --arg i "$OTHERID" '.id = $i' $T/id1.json > $T/id3.json; cp $T/c/projects/idp.json $T/before.json
msg=$(pq init idp --answers $T/id3.json --force 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[project-id-change\]' <<<"$msg" && grep -q 'differs-from-stored' <<<"$msg" && cmp -s $T/before.json $T/c/projects/idp.json; } && vok "id: init --force of a file with another id is refused (project-id-change), nothing stored" || vno "init --force with another id (rc=$rc)" "$msg"
# no id stored: a file that carries one is refused, so answers printed by show cannot start a second project with the id of the first
pq show idp 2>/dev/null | jq '.project = "idq"' > $T/id4.json
msg=$(pq init idq --answers $T/id4.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[project-id-change\]' <<<"$msg" && grep -q 'none-stored' <<<"$msg" && [ ! -e $T/c/projects/idq.json ]; } && vok "id: a new init from a file that carries an id is refused (project-id-change), nothing stored" || vno "init from a file with an id (rc=$rc)" "$msg"
# set and unset never touch it
cp $T/c/projects/idp.json $T/before.json
for args in "set idp id $OTHERID" "set idp id.x 1" "unset idp id" "unset idp id.x"; do
  # shellcheck disable=SC2086
  msg=$(pq $args 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q '\[project-id-change\]' <<<"$msg" && grep -q 'set-or-unset' <<<"$msg" && cmp -s $T/before.json $T/c/projects/idp.json; } && vok "id: $args is refused (project-id-change), nothing changed" || vno "$args (rc=$rc)" "$msg"
done
# validate
for v in '"x"' '"0123456789ABCDEF0123456789abcdef"' '"0123456789abcdef0123456789abcde"' '5' '""'; do
  jq --argjson v "$v" '.id = $v' $T/id1.json > $T/idv.json; $DA project validate $T/idv.json >/dev/null 2>&1 && vno "validate accepted the id $v" || vok "id: validate refuses the id $v"
done
jq --arg i "$OTHERID" '.id = $i' $T/id1.json > $T/idv.json; $DA project validate $T/idv.json >/dev/null 2>&1 && vok "id: validate accepts 32 lower-case hex" || vno "validate refused a good id"
jq '.id = null' $T/id1.json > $T/idv.json; $DA project validate $T/idv.json >/dev/null 2>&1 && vok "id: validate accepts null (none yet)" || vno "validate refused a null id"
# stored without an id (a project stored before it existed): init --force leaves it so, project id makes it, once
echo "$base" | jq '.project = "idr"' > $T/idr.json
pq init idr --answers $T/idr.json >/dev/null 2>&1; jq 'del(.id)' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json
pq init idr --answers $T/idr.json --force >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq 'has("id")' $T/c/projects/idr.json)" = false ]; } && vok "id: init --force onto stored answers without an id leaves it unset" || vno "init --force onto an id-less project (rc=$rc)"
jq --arg i "$OTHERID" '.id = $i' $T/idr.json > $T/idr2.json; cp $T/c/projects/idr.json $T/before.json
msg=$(pq init idr --answers $T/idr2.json --force 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'none-stored' <<<"$msg" && cmp -s $T/before.json $T/c/projects/idr.json; } && vok "id: init --force of a file with an id onto stored answers without one is refused" || vno "init --force with an id onto an id-less project (rc=$rc)" "$msg"
rm -f "$VAL"
o1=$(pq id idr 2>&1); rc=$?
{ [ $rc = 0 ] && grep -Eq "$HEX" <<<"$o1" && [ "$(jq -r .id $T/c/projects/idr.json)" = "$o1" ] && [ "$(idn)" = 1 ] && [ "$(jq -r 'select(.verb == "project:id") | .detail' "$VAL")" = idr ] && [ "$(stat -c %a $T/c/projects/idr.json)" = 600 ]; } \
  && vok "id: project id makes the id of a project stored without one, stores it (mode 600) and writes one audit line" || vno "project id on an id-less project (rc=$rc)" "$o1"
o2=$(pq id idr 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$o2" = "$o1" ] && [ "$(idn)" = 1 ]; } && vok "id: the next call prints the same id and writes no line" || vno "project id twice (rc=$rc)" "$o2"
o3=$(pq id idp 2>&1); { [ "$o3" = "$id1" ] && [ "$(idn)" = 1 ]; } && vok "id: a project that has one prints it and writes no line" || vno "project id of idp" "$o3"
msg=$(pq id nosuch 2>&1); rc=$?
{ [ $rc = 2 ] && grep -qF "[project-remove-unknown]" <<<"$msg" && grep -qF "project id is refused: no project named nosuch has stored answers" <<<"$msg"; } \
  && vok "id: an unknown project is refused with project-remove-unknown (exit 2)" || vno "project id nosuch (rc=$rc)" "$msg"
msg=$(pq set nosuch budget_cents 5 2>&1); rc=$?
{ [ $rc = 2 ] && grep -qF "[project-remove-unknown]" <<<"$msg" && grep -qF "project set is refused: no project named nosuch has stored answers" <<<"$msg" && [ ! -e $T/c/projects/nosuch.json ]; } \
  && vok "id: set of an unknown project is refused with project-remove-unknown (exit 2), and makes no file" || vno "project set nosuch (rc=$rc)" "$msg"
msg=$(pq unset nosuch budget_cents 2>&1); rc=$?
{ [ $rc = 2 ] && grep -qF "[project-remove-unknown]" <<<"$msg" && grep -qF "project unset is refused: no project named nosuch has stored answers" <<<"$msg"; } \
  && vok "id: unset of an unknown project is refused with project-remove-unknown (exit 2)" || vno "project unset nosuch (rc=$rc)" "$msg"
msg=$(pq id 2>&1); rc=$?; { [ $rc = 2 ] && grep -q 'which project' <<<"$msg"; } && vok "id: without a name, outside a project's repository, asks which project" || vno "project id without a name (rc=$rc)" "$msg"
msg=$(pq id idp idr 2>&1); rc=$?; { [ $rc != 0 ]; } && vok "id: more than one name is refused" || vno "project id with two names (rc=$rc)" "$msg"
# two at once print one value: the file is read again under the lock
jq 'del(.id)' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json; rm -f "$VAL"
pq id idr > $T/o1 2>&1 & p1=$!; pq id idr > $T/o2 2>&1 & p2=$!; wait $p1; r1=$?; wait $p2; r2=$?
{ [ $r1 = 0 ] && [ $r2 = 0 ] && [ "$(cat $T/o1)" = "$(cat $T/o2)" ] && grep -Eq "$HEX" $T/o1 && [ "$(jq -r .id $T/c/projects/idr.json)" = "$(cat $T/o1)" ] && [ "$(idn)" = 1 ]; } \
  && vok "id: two calls at once print one value and write one line" || vno "two project id at once ($r1 $r2): $(cat $T/o1 $T/o2)"
# a member run never makes it (an id-less project, so a refusal changes something observable)
jq 'del(.id)' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json; cp $T/c/projects/idr.json $T/before.json
msg=$(cd "$T/mrun/clone" && "$ROOT/bin/qargi" project id idr 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'not available in a member run' <<<"$msg" && cmp -s $T/before.json $T/c/projects/idr.json; } && vok "id: refused in a member's run directory" || vno "project id in a run dir (rc=$rc)" "$msg"
msg=$(cd "$T" && env "QARGI_MEMBER_""RUN=1" "$ROOT/bin/qargi" project id idr 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q 'not available in a member run' <<<"$msg" && cmp -s $T/before.json $T/c/projects/idr.json; } && vok "id: refused with the member mark in the environment" || vno "project id with the mark (rc=$rc)" "$msg"
# the lock: while another process holds .NAME.lock, every change of the answers waits, and a set racing project id keeps the id
LK=$T/c/projects/.idr.lock
held() { # what to run (in the background) while the lock is held: waits for it, then checks both ended well and the file did not change meanwhile; with HELD_ID set, a project id
  # made by someone else is stored meanwhile (the file is changed under the lock the test holds, as project id would), so that what waited must read the answers again to keep it
  HELD=nolock HELDRC=x      # a verdict of an earlier call must not stand for this one when the lock cannot be held: no assertion reads these two as a pass
  hold_lock "$LK" || return 1
  "$@" >$T/held.out 2>&1 & local wp=$!
  if wait_lock_waiters "$LK" 1 $wp && cmp -s $T/before.json $T/c/projects/idr.json; then HELD=waited; else HELD=ran; fi
  if [ "$HELD" = waited ] && [ -n "${HELD_ID:-}" ]; then jq --arg i "$HELD_ID" '.id = $i' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json; fi
  release_lock; wait $wp; HELDRC=$?
}
held pq set idr budget_cents 777; { [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq .budget_cents $T/c/projects/idr.json)" = 777 ]; } && vok "id: project set waits for the lock of the answers" || vno "set under a held lock ($HELD, rc=$HELDRC)"
pq set idr backlog.file /srv/b.md >/dev/null 2>&1; cp $T/c/projects/idr.json $T/before.json
held pq unset idr backlog.file; { [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq '(.backlog // {}) | has("file")' $T/c/projects/idr.json)" = false ]; } && vok "id: project unset waits for the lock of the answers" || vno "unset under a held lock ($HELD, rc=$HELDRC)"
cp $T/c/projects/idr.json $T/before.json
held pq id idr; { [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq -r .id $T/c/projects/idr.json)" != null ]; } && vok "id: project id waits for the lock of the answers" || vno "id under a held lock ($HELD, rc=$HELDRC)"
jq 'del(.id)' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json; cp $T/c/projects/idr.json $T/before.json
held pq init idr --answers $T/idr.json --force; { [ "$HELD" = waited ] && [ $HELDRC = 0 ]; } && vok "id: init --force waits for the lock of the answers" || vno "init --force under a held lock ($HELD, rc=$HELDRC)"
# an id stored while a change waits (what a project id does under the lock) is kept: each of them reads the answers after it has the lock, not before, and writes back
# what it read. Without the lock none of them waits, so each of these fails with it taken out
ID2=fedcba9876543210fedcba9876543210
noid() { jq 'del(.id)' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json; cp $T/c/projects/idr.json $T/before.json; }
noid; HELD_ID=$ID2 held pq set idr budget_cents 780
{ [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq -r .id $T/c/projects/idr.json)" = $ID2 ] && [ "$(jq .budget_cents $T/c/projects/idr.json)" = 780 ]; } \
  && vok "id: a project set that waited for the lock keeps an id stored meanwhile and applies its change" || vno "set that waited, an id stored meanwhile ($HELD, rc=$HELDRC, id $(jq -r .id $T/c/projects/idr.json))" "$(cat $T/held.out)"
pq set idr backlog.file /srv/b.md >/dev/null 2>&1; noid; HELD_ID=$ID2 held pq unset idr backlog.file
{ [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq -r .id $T/c/projects/idr.json)" = $ID2 ] && [ "$(jq '(.backlog // {}) | has("file")' $T/c/projects/idr.json)" = false ]; } \
  && vok "id: a project unset that waited for the lock keeps an id stored meanwhile and applies its change" || vno "unset that waited, an id stored meanwhile ($HELD, rc=$HELDRC, id $(jq -r .id $T/c/projects/idr.json))" "$(cat $T/held.out)"
noid; HELD_ID=$ID2 held pq id idr
{ [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq -r .id $T/c/projects/idr.json)" = $ID2 ] && [ "$(cat $T/held.out)" = $ID2 ]; } \
  && vok "id: a project id that waited for the lock prints the id stored meanwhile and makes no other" || vno "id that waited, an id stored meanwhile ($HELD, rc=$HELDRC, id $(jq -r .id $T/c/projects/idr.json))" "$(cat $T/held.out)"
noid; HELD_ID=$ID2 held pq init idr --answers $T/idr.json --force
{ [ "$HELD" = waited ] && [ $HELDRC = 0 ] && [ "$(jq -r .id $T/c/projects/idr.json)" = $ID2 ]; } \
  && vok "id: init --force that waited for the lock keeps an id stored meanwhile" || vno "init --force that waited, an id stored meanwhile ($HELD, rc=$HELDRC, id $(jq -r .id $T/c/projects/idr.json))" "$(cat $T/held.out)"
# a set and a project id started together, both behind the lock: whichever goes first, the id and the answer both stand
jq 'del(.id)' $T/c/projects/idr.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idr.json
hold_lock "$LK" || vno "setup: the test could not hold the lock of idr"
pq set idr budget_cents 778 >/dev/null 2>&1 & p1=$!; pq id idr > $T/o1 2>&1 & p2=$!
wait_lock_waiters "$LK" 2 $p1 $p2; waiters=$?
[ $waiters = 0 ] || vno "a set and a project id started together did not both wait for the lock (wait_lock_waiters: $waiters)"
release_lock; wait $p1; r1=$?; wait $p2; r2=$?
{ [ $r1 = 0 ] && [ $r2 = 0 ] && [ "$(jq -r .id $T/c/projects/idr.json)" = "$(cat $T/o1)" ] && grep -Eq "$HEX" $T/o1 && [ "$(jq .budget_cents $T/c/projects/idr.json)" = 778 ]; } \
  && vok "id: a set racing project id keeps both" || vno "set racing id ($r1 $r2)" "$(cat $T/o1)"
# new and attach make it; attach --force keeps it, and leaves an id-less project without
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
out=$($DA project new idnew --dir "$T/idnew" --url https://github.com/example/idnew 2>&1); tok=$(vtok <<<"$out")
$DA project new idnew --dir "$T/idnew" --url https://github.com/example/idnew --plan "$tok" --approved go >/dev/null 2>&1; rc=$?
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
{ [ $rc = 0 ] && jq -r .id $T/c/projects/idnew.json | grep -Eq "$HEX" && [ "$(stat -c %a $T/c/projects/idnew.json)" = 600 ]; } && vok "id: new (with --url) stores the answers with an id" || vno "new makes an id (rc=$rc)"
out=$($DA project attach "$VR" --name idatt --url https://github.com/example/idatt 2>&1); tok=$(vtok <<<"$out")
$DA project attach "$VR" --name idatt --url https://github.com/example/idatt --plan "$tok" --approved go >/dev/null 2>&1; rc=$?
ida=$(jq -r '.id // ""' $T/c/projects/idatt.json)
{ [ $rc = 0 ] && grep -Eq "$HEX" <<<"$ida"; } && vok "id: attach stores the answers with an id" || vno "attach makes an id (rc=$rc, id '$ida')"
out=$($DA project attach "$VR" --name idatt --url https://github.com/example/idatt --force 2>&1); tok=$(vtok <<<"$out")
$DA project attach "$VR" --name idatt --url https://github.com/example/idatt --force --plan "$tok" --approved go >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .id $T/c/projects/idatt.json)" = "$ida" ]; } && vok "id: attach --force keeps the stored id" || vno "attach --force keeps the id (rc=$rc)"
jq 'del(.id)' $T/c/projects/idatt.json > $T/idr.tmp && cp $T/idr.tmp $T/c/projects/idatt.json
out=$($DA project attach "$VR" --name idatt --url https://github.com/example/idatt --force 2>&1); tok=$(vtok <<<"$out")
$DA project attach "$VR" --name idatt --url https://github.com/example/idatt --force --plan "$tok" --approved go >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(jq 'has("id")' $T/c/projects/idatt.json)" = false ]; } && vok "id: attach --force onto stored answers without an id leaves it unset" || vno "attach --force onto an id-less project (rc=$rc)"

# the stored answers (init, new, attach, id, set, unset) and json_update are written by the checked writer: a temporary file .qargi-*.tmp beside the file,
# synced, with the owner, group, mode and access ACL of the file it replaces, renamed over it; a step that fails says so and leaves the file as it was and
# no temporary file
WP=$T/c/projects
leftover() { find "$1" -maxdepth 1 \( -name '.qargi-*' -o -name '.set.*' -o -name '*.tmp' -o -name '*.tmp*' \) -printf '%f '; }
meta() { getfacl -cpn "$1" 2>&1; stat -c '%a %u %g' "$1"; }
echo "$base" | jq '.project = "wr"' > $T/wr.json
pq init wr --answers $T/wr.json >/dev/null 2>&1 || vno "setup: init wr"
{ [ "$(stat -c %a $WP/wr.json)" = 600 ] && [ -z "$(leftover "$WP")" ]; } && vok "write: init stores new answers with mode 600 and leaves no temporary file" || vno "init wr: $(stat -c %a $WP/wr.json) $(leftover "$WP")"
chmod 640 $WP/wr.json
for step in "set wr budget_cents 610" "set wr backlog.file /srv/w.md" "unset wr backlog.file" "init wr --answers $T/wr.json --force"; do
  # shellcheck disable=SC2086
  msg=$(pq $step 2>&1); rc=$?
  { [ $rc = 0 ] && [ "$(stat -c %a $WP/wr.json)" = 640 ] && [ -z "$(leftover "$WP")" ]; } && vok "write: $step keeps the mode of the stored answers and leaves no temporary file" \
    || vno "write: $step (rc=$rc, mode $(stat -c %a $WP/wr.json), left: $(leftover "$WP"))" "$msg"
done
jq 'del(.id)' $WP/wr.json > $T/wr.tmp && cp $T/wr.tmp $WP/wr.json
msg=$(pq id wr 2>&1); rc=$?
{ [ $rc = 0 ] && grep -Eq "$HEX" <<<"$msg" && [ "$(stat -c %a $WP/wr.json)" = 640 ] && [ -z "$(leftover "$WP")" ]; } && vok "write: project id keeps the mode of the stored answers" \
  || vno "write: project id (rc=$rc, mode $(stat -c %a $WP/wr.json), left: $(leftover "$WP"))" "$msg"
if command -v setfacl >/dev/null && setfacl -m u:65534:rw,g::---,m::rw $WP/wr.json 2>/dev/null; then
  meta $WP/wr.json > $T/acl.before
  msg=$(pq set wr budget_cents 611 2>&1); rc=$?
  { [ $rc = 0 ] && [ "$(jq .budget_cents $WP/wr.json)" = 611 ] && meta $WP/wr.json | cmp -s - $T/acl.before; } && vok "write: set keeps the access ACL of the stored answers" || vno "write: ACL after set (rc=$rc): $(meta $WP/wr.json)" "$msg"
  setfacl -b $WP/wr.json
else vok "(setfacl is missing, or the file system has no ACLs: the ACL case of the answers is skipped)"; fi
# answers you made read-only are refused, as a write in place would be, and stay as they were
chmod 400 $WP/wr.json; cp $WP/wr.json $T/before.json
msg=$(pq set wr budget_cents 612 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'could not write' <<<"$msg" && cmp -s $T/before.json $WP/wr.json && [ "$(stat -c %a $WP/wr.json)" = 400 ] && [ -z "$(leftover "$WP")" ]; } \
  && vok "write: set of answers made read-only is refused, the file is as it was and no temporary file is left" || vno "write: read-only answers (rc=$rc, left: $(leftover "$WP"))" "$msg"
chmod 600 $WP/wr.json
# a step that fails: a jq that fails where the id is added (init) or the answer is set (set) stores nothing, says so and leaves no temporary file
mkdir -p $T/fj; printf '#!/usr/bin/env bash\nfor a in "$@"; do case $a in *%s*) exit 5;; esac; done\nexec %s "$@"\n' '"$FJ_FAIL"' "$(command -v jq)" > $T/fj/jq; chmod 755 $T/fj/jq
echo "$base" | jq '.project = "wr2"' > $T/wr2.json
msg=$(FJ_FAIL='.id = $id end' PATH=$T/fj:$PATH pq init wr2 --answers $T/wr2.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'could not add the id' <<<"$msg" && ! grep -q 'stored in' <<<"$msg" && [ ! -e $WP/wr2.json ] && [ -z "$(leftover "$WP")" ]; } \
  && vok "write: init whose jq fails while it adds the id stores nothing, says so and leaves no temporary file" || vno "write: init with a failing jq (rc=$rc, left: $(leftover "$WP"))" "$msg"
cp $WP/wr.json $T/before.json
msg=$(FJ_FAIL='setpath(' PATH=$T/fj:$PATH pq set wr budget_cents 613 2>&1); rc=$?
{ [ $rc = 1 ] && cmp -s $T/before.json $WP/wr.json && [ -z "$(leftover "$WP")" ]; } && vok "write: set whose jq fails changes nothing and leaves no temporary file" || vno "write: set with a failing jq (rc=$rc, left: $(leftover "$WP"))" "$msg"
# json_update (lib/lib.sh): the same writer, under its lock
JU=$T/ju; mkdir -p $JU; echo '{"n":1}' > $JU/d.json; chmod 640 $JU/d.json
ju() { bash -c '. "$ROOT/lib/lib.sh"; json_update "$@"' ju "$@"; }
msg=$(ju $JU/d.json '.n = 2' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq -c . $JU/d.json)" = '{"n":2}' ] && [ "$(stat -c %a $JU/d.json)" = 640 ] && [ -z "$(leftover $JU)" ]; } && vok "write: json_update keeps the mode of the file and leaves no temporary file" \
  || vno "write: json_update (rc=$rc, mode $(stat -c %a $JU/d.json), left: $(leftover $JU))" "$msg"
if command -v setfacl >/dev/null && setfacl -m u:65534:rw,g::---,m::rw $JU/d.json 2>/dev/null; then
  meta $JU/d.json > $T/acl.before
  msg=$(ju $JU/d.json '.n = $v' --argjson v 3 2>&1); rc=$?
  { [ $rc = 0 ] && [ "$(jq .n $JU/d.json)" = 3 ] && meta $JU/d.json | cmp -s - $T/acl.before; } && vok "write: json_update keeps the access ACL of the file" || vno "write: json_update ACL (rc=$rc): $(meta $JU/d.json)" "$msg"
else vok "(setfacl is missing, or the file system has no ACLs: the ACL case of json_update is skipped)"; fi
cp $JU/d.json $T/before.json
msg=$(ju $JU/d.json '.n = ' 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q 'could not update' <<<"$msg" && cmp -s $T/before.json $JU/d.json && [ -z "$(leftover $JU)" ]; } && vok "write: json_update whose jq fails says so, leaves the file as it was and no temporary file" \
  || vno "write: json_update with a failing jq (rc=$rc, left: $(leftover $JU))" "$msg"
# its lock is opened without truncation and must be a regular file of this user with one name: a lock that is a second name of another file (a hard link)
# or a symbolic link is refused, and neither that file nor FILE changes
echo keep > $JU/other; ln -f $JU/other $JU/d.json.lock
msg=$(ju $JU/d.json '.n = 4' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $JU/d.json.lock is not a regular file of this user with one name" <<<"$msg" && [ "$(cat $JU/other)" = keep ] && cmp -s $T/before.json $JU/d.json; } \
  && vok "write: json_update refuses a lock file with a second name (a hard link) and truncates neither it nor the file" || vno "write: json_update hard-linked lock (rc=$rc, other: $(cat $JU/other))" "$msg"
rm -f $JU/d.json.lock; ln -s $JU/other $JU/d.json.lock
msg=$(ju $JU/d.json '.n = 4' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $JU/d.json.lock is a symbolic link" <<<"$msg" && [ "$(cat $JU/other)" = keep ] && cmp -s $T/before.json $JU/d.json; } \
  && vok "write: json_update refuses a lock that is a symbolic link and writes nothing through it" || vno "write: json_update symlinked lock (rc=$rc, other: $(cat $JU/other))" "$msg"
rm -f $JU/d.json.lock; echo held > $JU/d.json.lock
msg=$(ju $JU/d.json '.n = 5' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq .n $JU/d.json)" = 5 ] && [ "$(cat $JU/d.json.lock)" = held ]; } && vok "write: json_update takes an existing lock file as it is, without truncating it" || vno "write: json_update existing lock (rc=$rc): $(cat $JU/d.json.lock)" "$msg"
# the other locks of lib/lib.sh are opened the same way: the audit log's and the registry of runs' (reg_rewrite). A lock that is a hard link of another
# file is refused, that file keeps its bytes and nothing is written; a symbolic link is refused too
LK=$T/lk; mkdir -p $LK; echo keep > $LK/other; ln -f $LK/other $LK/audit.log.lock
msg=$(QARGI_STATE=$LK bash -c '. "$ROOT/lib/lib.sh"; audit_log test:verb detail' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $LK/audit.log.lock is not a regular file of this user with one name" <<<"$msg" && [ "$(cat $LK/other)" = keep ] && [ ! -e $LK/audit.log ]; } \
  && vok "write: audit_log refuses a lock that is a hard link of another file, truncates neither and writes no line" || vno "write: audit_log hard-linked lock (rc=$rc, other: $(cat $LK/other))" "$msg"
rm -f $LK/audit.log.lock; ln -s $LK/other $LK/audit.log.lock
msg=$(QARGI_STATE=$LK bash -c '. "$ROOT/lib/lib.sh"; audit_log test:verb detail' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $LK/audit.log.lock is a symbolic link" <<<"$msg" && [ "$(cat $LK/other)" = keep ] && [ ! -e $LK/audit.log ]; } \
  && vok "write: audit_log refuses a lock that is a symbolic link" || vno "write: audit_log symlinked lock (rc=$rc)" "$msg"
rm -f $LK/audit.log.lock; echo '{"run":"/r/a"}' > $LK/local-runs.jsonl; cp $LK/local-runs.jsonl $T/lk.before; ln -f $LK/other $LK/local-runs.jsonl.lock
msg=$(QARGI_STATE=$LK bash -c '. "$ROOT/lib/lib.sh"; drop1() { drop=1; }; reg_rewrite drop1' 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "the lock $LK/local-runs.jsonl.lock is not a regular file of this user with one name" <<<"$msg" && [ "$(cat $LK/other)" = keep ] && cmp -s $T/lk.before $LK/local-runs.jsonl; } \
  && vok "write: reg_rewrite refuses a hard-linked lock and leaves the registry as it was" || vno "write: reg_rewrite hard-linked lock (rc=$rc, other: $(cat $LK/other))" "$msg"
rm -f $LK/local-runs.jsonl.lock
msg=$(QARGI_STATE=$LK bash -c '. "$ROOT/lib/lib.sh"; drop1() { drop=1; }; reg_rewrite drop1 && audit_log test:verb detail' 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -s $LK/local-runs.jsonl ] && [ "$(jq -r .verb $LK/audit.log)" = test:verb ] && [ "$(stat -c %a $LK/audit.log.lock)" = 600 ]; } \
  && vok "write: with ordinary locks reg_rewrite and audit_log write as before" || vno "write: ordinary locks (rc=$rc)" "$msg"
# the opening of a lock (lock_open, lib/lib.sh) follows no link and never blocks: a FIFO, a symbolic link (to a file, or to nothing), a second name of another
# file and a directory are refused at once, nothing made or written through them; a lock is checked on the descriptor it holds by the numeric fields of stat
# alone (a locale that names the file type in another language does not matter), and again once flock holds it: a lock renamed over after it was opened is
# refused before anything is written
LO=$T/lo; mkdir -p $LO; echo keep > $LO/other; echo '{"n":1}' > $LO/d.json; cp $LO/d.json $T/lo.before
held9() { timeout 20 bash -c '. "$ROOT/lib/lib.sh"; ( lock_open9 "$1"; flock 9 || exit 4; lock_ok 9 "$1"; echo "the lock was taken" )' held9 "$1" 2>&1; }
for kind in fifo link dangling hardlink dir; do
  rm -rf $LO/k.lock $LO/nowhere
  case $kind in fifo) mkfifo $LO/k.lock;; link) ln -s $LO/other $LO/k.lock;; dangling) ln -s $LO/nowhere $LO/k.lock;; hardlink) ln $LO/other $LO/k.lock;; dir) mkdir $LO/k.lock;; esac
  msg=$(held9 $LO/k.lock); rc=$?
  case $kind in link|dangling) want="the lock $LO/k.lock is a symbolic link";; *) want="the lock $LO/k.lock is not a regular file of this user with one name";; esac
  { [ $rc = 1 ] && grep -q "$want" <<<"$msg" && ! grep -qx "the lock was taken" <<<"$msg" && [ "$(cat $LO/other)" = keep ] && [ ! -e $LO/nowhere ]; } \
    && vok "write: lock_open refuses a lock that is a $kind at once, and writes or makes nothing through it" || vno "write: lock_open $kind (rc=$rc)" "$msg"
done
rm -rf $LO/k.lock; mkfifo $LO/d.json.lock
msg=$(timeout 20 bash -c '. "$ROOT/lib/lib.sh"; json_update "$1" ".n = 2"' ju $LO/d.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $LO/d.json.lock is not a regular file of this user with one name" <<<"$msg" && cmp -s $T/lo.before $LO/d.json && [ -p $LO/d.json.lock ]; } \
  && vok "write: json_update refuses a lock that is a FIFO at once, without waiting for a reader, and leaves the file as it was" || vno "write: json_update FIFO lock (rc=$rc)" "$msg"
rm -f $LO/d.json.lock; mkfifo $LO/audit.log.lock
msg=$(QARGI_STATE=$LO timeout 20 bash -c '. "$ROOT/lib/lib.sh"; audit_log test:verb detail' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $LO/audit.log.lock is not a regular file of this user with one name" <<<"$msg" && [ ! -e $LO/audit.log ]; } \
  && vok "write: audit_log refuses a lock that is a FIFO at once and writes no line" || vno "write: audit_log FIFO lock (rc=$rc)" "$msg"
rm -f $LO/audit.log.lock
# a flock that runs after something renamed another file over the lock it was given: the descriptor holds the old file, the name the new one
mkdir -p $T/flk; printf '#!/bin/sh\necho swapped > "$LOCKSWAP.new" && mv -f "$LOCKSWAP.new" "$LOCKSWAP"\nexec %s "$@"\n' "$(command -v flock)" > $T/flk/flock; chmod +x $T/flk/flock
msg=$(LOCKSWAP=$LO/d.json.lock PATH=$T/flk:$PATH timeout 20 bash -c '. "$ROOT/lib/lib.sh"; json_update "$1" ".n = 2"' ju $LO/d.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $LO/d.json.lock was replaced or removed after it was opened" <<<"$msg" && cmp -s $T/lo.before $LO/d.json; } \
  && vok "write: json_update refuses a lock whose name was replaced after it was opened, and leaves the file as it was" || vno "write: json_update replaced lock (rc=$rc)" "$msg"
msg=$(QARGI_STATE=$LO LOCKSWAP=$LO/audit.log.lock PATH=$T/flk:$PATH timeout 20 bash -c '. "$ROOT/lib/lib.sh"; audit_log test:verb detail' 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "the lock $LO/audit.log.lock was replaced or removed after it was opened" <<<"$msg" && [ ! -e $LO/audit.log ]; } \
  && vok "write: audit_log refuses a lock whose name was replaced after it was opened and writes no line" || vno "write: audit_log replaced lock (rc=$rc)" "$msg"
rm -f $LO/d.json.lock $LO/audit.log.lock
# the locale: German names a regular file "reguläre Datei"; with that locale on the host it is used, else a stat that answers %F so stands in for it
if locale -a 2>/dev/null | grep -qix 'de_DE\.utf-\?8'; then loc=(env LC_ALL=de_DE.UTF-8); where="the de_DE.UTF-8 locale"
else
  mkdir -p $T/lstat; printf '#!/usr/bin/env bash\nset -o pipefail\n%s "$@" | sed "s/regular empty file/leere reguläre Datei/; s/regular file/reguläre Datei/"\n' "$(command -v stat)" > $T/lstat/stat; chmod +x $T/lstat/stat
  loc=(env "PATH=$T/lstat:$PATH"); where="a stat that names the file type in German"
fi
msg=$("${loc[@]}" bash -c '. "$ROOT/lib/lib.sh"; json_update "$1" ".n = 3"' ju $LO/d.json 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq .n $LO/d.json)" = 3 ]; } && vok "write: json_update takes a valid lock under $where" || vno "write: json_update under $where (rc=$rc)" "$msg"
msg=$(QARGI_STATE=$LO "${loc[@]}" bash -c '. "$ROOT/lib/lib.sh"; audit_log test:verb detail' 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq -r .verb $LO/audit.log)" = test:verb ]; } && vok "write: audit_log takes a valid lock under $where" || vno "write: audit_log under $where (rc=$rc)" "$msg"
# a file that is a symbolic link (answers kept as a template elsewhere): the write replaces the link itself, the named entry, as the rename always did, and
# the file it pointed at stays byte for byte
echo "$base" | jq '.project = "wl"' > $T/wl.json
pq init wl --answers $T/wl.json >/dev/null 2>&1 || vno "setup: init wl"
mkdir -p $T/tpl; mv $WP/wl.json $T/tpl/wl.json; ln -s $T/tpl/wl.json $WP/wl.json; cp $T/tpl/wl.json $T/tpl.before
msg=$(pq set wl budget_cents 620 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s $T/tpl.before $T/tpl/wl.json && [ ! -L $WP/wl.json ] && [ "$(jq .budget_cents $WP/wl.json)" = 620 ] && [ -z "$(leftover "$WP")" ]; } \
  && vok "write: set of answers that are a symbolic link replaces the link and leaves the file it pointed at as it was" || vno "write: set through a link (rc=$rc, link: $(ls -l $WP/wl.json))" "$msg"
echo '{"n":1}' > $JU/tpl.json; cp $JU/tpl.json $T/tpl.before; ln -s $JU/tpl.json $JU/l.json
msg=$(ju $JU/l.json '.n = 9' 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s $T/tpl.before $JU/tpl.json && [ ! -L $JU/l.json ] && [ "$(jq .n $JU/l.json)" = 9 ] && [ -z "$(leftover $JU)" ]; } \
  && vok "write: json_update of a symbolic link replaces the link and leaves the file it pointed at as it was" || vno "write: json_update through a link (rc=$rc, link: $(ls -l $JU/l.json))" "$msg"
# new and attach: a temporary file that cannot be made in the projects directory stores nothing and leaves no copy of the answers in the temporary directory
mkdir -p $T/fm $T/tmpd; printf '#!/usr/bin/env bash\nfor a in "$@"; do case $a in *.qargi-answers.*) exit 1;; esac; done\nexec %s "$@"\n' "$(type -P mktemp)" > $T/fm/mktemp; chmod 755 $T/fm/mktemp
out=$($DA project attach "$VR" --name wat --url https://github.com/example/wat 2>&1); tok=$(vtok <<<"$out")
msg=$(TMPDIR=$T/tmpd PATH=$T/fm:$PATH $DA project attach "$VR" --name wat --url https://github.com/example/wat --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'could not make a temporary file' <<<"$msg" && [ ! -e $WP/wat.json ] && [ -z "$(ls -A $T/tmpd)" ] && [ -z "$(leftover "$WP")" ]; } \
  && vok "write: attach that cannot stage the answers stores nothing and leaves no copy of them in the temporary directory" || vno "write: attach staging fails (rc=$rc, left: $(ls -A $T/tmpd))" "$msg"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
out=$($DA project new wnew --dir "$T/wnew" --url https://github.com/example/wnew 2>&1); tok=$(vtok <<<"$out")
msg=$(TMPDIR=$T/tmpd PATH=$T/fm:$PATH $DA project new wnew --dir "$T/wnew" --url https://github.com/example/wnew --plan "$tok" --approved go 2>&1); rc=$?
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
{ [ $rc = 1 ] && grep -q 'could not make a temporary file' <<<"$msg" && [ ! -e $WP/wnew.json ] && [ -z "$(ls -A $T/tmpd)" ] && [ -z "$(leftover "$WP")" ]; } \
  && vok "write: new that cannot stage the answers stores nothing and leaves no copy of them in the temporary directory" || vno "write: new staging fails (rc=$rc, left: $(ls -A $T/tmpd))" "$msg"
# the id a first init makes: a generator that fails stores nothing (never an empty id)
mkdir -p $T/fp; printf '#!/usr/bin/env bash\nfor a in "$@"; do case $a in *secrets.token_hex*) exit 1;; esac; done\nexec %s "$@"\n' "$(type -P python3)" > $T/fp/python3; chmod 755 $T/fp/python3
echo "$base" | jq '.project = "wid"' > $T/wid.json
msg=$(PATH=$T/fp:$PATH pq init wid --answers $T/wid.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'could not make a project id' <<<"$msg" && [ ! -e $WP/wid.json ] && [ -z "$(leftover "$WP")" ]; } \
  && vok "write: init whose id generator fails stores nothing" || vno "write: init with a failing id generator (rc=$rc, stored: $(jq -c '.id' $WP/wid.json 2>&1))" "$msg"
# instances remove: a registry it cannot write is a failure, not a removal it reports
printf -- '---\nname: wreg\nmodel: m\n---\nbody\n' > $T/wreg.md
(cd "$T" && "$PROJECT_TOOL" instances init --location local --agent $T/wreg.md --name wreg) >/dev/null 2>&1 || vno "setup: instances init wreg"
chmod 400 $T/c/instances.json; cp $T/c/instances.json $T/before.json
msg=$(cd "$T" && "$PROJECT_TOOL" instances remove wreg 2>&1); rc=$?
{ [ $rc != 0 ] && ! grep -q 'removed registry entry' <<<"$msg" && cmp -s $T/before.json $T/c/instances.json && jq -e '.wreg' $T/c/instances.json >/dev/null; } \
  && vok "write: instances remove that cannot write the registry fails and says nothing was removed" || vno "write: instances remove on a read-only registry (rc=$rc)" "$msg"
chmod 600 $T/c/instances.json

# a launcher upgrade is no change: the entry holds the hash of the declaration alone, so a raised LAUNCHER_VERSION refuses nothing. The hash stored (written
# under version 1) must equal the hash the raised launcher computes for that declaration, while the id, which does carry the version, differs: so the case
# fails if the hash ever takes the version in, which the comparison of the answers alone (it recomputes the stored side) would not show
rm -rf "$T/lib3"; cp -r "$ROOT/lib" "$T/lib3"; sed -i 's/^LAUNCHER_VERSION = 1 /LAUNCHER_VERSION = 7 /' "$T/lib3/suite_env.py"
grep -q '^LAUNCHER_VERSION = 7 ' "$T/lib3/suite_env.py" || vno "could not raise LAUNCHER_VERSION in the copy"
vd=$(jq -c .projects.vdemo.declared "$VST"); [ -n "$vd" ] && [ "$vd" != null ] || vno "no entry of vdemo to compare" "$vd"
{ [ "$(jq -r .projects.vdemo.decl "$VST")" = "$(python3 -I "$T/lib3/suite_env.py" hash "$vd")" ] && [ "$(python3 -I "$ROOT/lib/suite_env.py" hash "$vd")" = "$(python3 -I "$T/lib3/suite_env.py" hash "$vd")" ] \
  && [ "$(python3 -I "$ROOT/lib/suite_env.py" id "$vd")" != "$(python3 -I "$T/lib3/suite_env.py" id "$vd")" ]; } \
  && vok "the stored hash is the one a raised LAUNCHER_VERSION computes, and the id is not" || vno "the hash depends on LAUNCHER_VERSION (stored $(jq -r .projects.vdemo.decl "$VST"))"
cp "$T/c/projects/vdemo.json" $T/before.json
msg=$(cd "$T" && "$T/lib3/project.sh" init vdemo --answers $T/g.json --force 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s <(jq -S . $T/g.json) <(jq -S . "$T/c/projects/vdemo.json"); } && vok "a raised LAUNCHER_VERSION does not refuse the stored declaration" || vno "init under another LAUNCHER_VERSION (rc=$rc)" "$msg"

# a state file that cannot be read is never a first declaration: every route that compares refuses, and says so; unrelated answers still change
cp "$T/c/projects/vdemo.json" $T/before.json; cp "$VST" $T/state.good
for bad in 'not json' '{"version":1}' '[]'; do
  printf '%s\n' "$bad" > "$VST"; before=$(vsnap vdemo)
  msg=$(vset vdemo verify.environment '{"fds":"ci-like"}' 2>&1); rc=$?
  m2=$($DA project init vdemo --answers $T/g.json --force 2>&1); rc2=$?
  { [ $rc = 1 ] && [ $rc2 = 1 ] && grep -q 'cannot be read as the approved declarations' <<<"$msg" && grep -q 'cannot be read as the approved declarations' <<<"$m2" && [ "$before" = "$(vsnap vdemo)" ]; } \
    && vok "a damaged state file ($bad): set and init refuse, naming the file, and change nothing" || vno "damaged state $bad (rc=$rc/$rc2)" "$msg / $m2"
done
vset vdemo budget_cents 4242 >/dev/null 2>&1 && [ "$(jq .budget_cents "$T/c/projects/vdemo.json")" = 4242 ] && vok "a damaged state file does not stop a set of another answer" || vno "unrelated set with a damaged state"
cp $T/state.good "$VST"; cp $T/before.json "$T/c/projects/vdemo.json"
$DA project validate vdemo >/dev/null 2>&1 && vok "validate reads no state: it is unaffected" || vno "validate"
# the damaged file stops init, new and attach only for a file that declares verify.environment: a project that declares nothing proceeds (off changes nothing
# else), and the damaged file is left as it is
printf '%s\n' 'not json' > "$VST"; cp "$VST" $T/state.bad
echo "$base" | jq '.project = "vnodecl"' > $T/vn.json
msg=$($DA project init vnodecl --answers $T/vn.json 2>&1); rc=$?
{ [ $rc = 0 ] && [ -f "$T/c/projects/vnodecl.json" ] && cmp -s $T/state.bad "$VST"; } && vok "init of a file that declares nothing proceeds with a damaged state file, which is left as it is" || vno "init without a declaration, damaged state (rc=$rc)" "$msg"
echo "$base" | jq '.project = "vdecl" | .verify = {environment: {fds: "ci-like"}}' > $T/vd2.json
msg=$($DA project init vdecl --answers $T/vd2.json 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'cannot be read' <<<"$msg" && [ ! -e "$T/c/projects/vdecl.json" ] && cmp -s $T/state.bad "$VST"; } && vok "init of a file that declares verify.environment is refused with a damaged state file, nothing stored" || vno "init with a declaration, damaged state (rc=$rc)" "$msg"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
out=$($DA project new vnew4 --dir "$T/vnew4" --url https://github.com/example/vnew4 2>&1); tok=$(vtok <<<"$out")
msg=$($DA project new vnew4 --dir "$T/vnew4" --url https://github.com/example/vnew4 --plan "$tok" --approved go 2>&1); rc=$?
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
{ [ $rc = 0 ] && [ -f "$T/c/projects/vnew4.json" ] && cmp -s $T/state.bad "$VST"; } && vok "new proceeds with a damaged state file: its drafted answers declare nothing" || vno "new, damaged state (rc=$rc)" "$msg"
out=$($DA project attach "$VR" --name vatt3 --url https://github.com/example/vatt3 2>&1); tok=$(vtok <<<"$out")
msg=$($DA project attach "$VR" --name vatt3 --url https://github.com/example/vatt3 --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 0 ] && [ -f "$T/c/projects/vatt3.json" ] && cmp -s $T/state.bad "$VST"; } && vok "attach of a project that declares nothing proceeds with a damaged state file" || vno "attach, damaged state (rc=$rc)" "$msg"
# attach --force over stored answers that declare it: the entry of vatt is approved (the state is good again), the answers are restored to it, then the file is damaged
cp $T/state.good "$VST"; vset vatt verify.environment '{"fds":"ci-like"}' >/dev/null 2>&1; cp "$T/c/projects/vatt.json" $T/before.json; cp $T/state.bad "$VST"
out=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt --force 2>&1); tok=$(vtok <<<"$out")
msg=$($DA project attach "$VR" --name vatt --url https://github.com/example/vatt --force --plan "$tok" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'cannot be read' <<<"$msg" && [ "$(vans vatt)" = '{"fds":"ci-like"}' ] && cmp -s $T/before.json "$T/c/projects/vatt.json" && cmp -s $T/state.bad "$VST"; } && vok "attach --force over stored answers that declare verify.environment is refused with a damaged state file, nothing stored" || vno "attach --force with a declaration, damaged state (rc=$rc)" "$msg"
# init --force of a file that declares nothing over stored answers that declare it: with the state damaged nothing vouches for the approved declaration, and
# the file would drop it, so it is refused; over stored answers that declare nothing it proceeds
cp "$T/c/projects/vatt.json" $T/before.json
echo "$base" | jq '.project = "vatt"' > $T/vatt-nodecl.json
msg=$($DA project init vatt --answers $T/vatt-nodecl.json --force 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'cannot be read' <<<"$msg" && grep -q 'declare it while this file declares none' <<<"$msg" && [ "$(vans vatt)" = '{"fds":"ci-like"}' ] && cmp -s $T/before.json "$T/c/projects/vatt.json" && cmp -s $T/state.bad "$VST"; } \
  && vok "init --force of a file that declares nothing over stored answers that declare it is refused with a damaged state file, nothing stored" || vno "init --force dropping the declaration, damaged state (rc=$rc)" "$msg"
msg=$($DA project init vnodecl --answers $T/vn.json --force 2>&1); rc=$?
{ [ $rc = 0 ] && cmp -s $T/state.bad "$VST"; } && vok "init --force of a file that declares nothing over stored answers that declare nothing proceeds with a damaged state file" || vno "init --force over nothing, damaged state (rc=$rc)" "$msg"
cp $T/state.good "$VST"
# init, new and attach of a file that declares verify.environment hold the lock of project set from the comparison to the end of the verb: while another change holds it
# init waits (and, cut short, stores nothing); a file that declares nothing takes no lock
echo "$base" | jq '.project = "vlock" | .verify = {environment: {fds: "ci-like"}}' > $T/vlock.json
rm -f "$T/lk.ready" "$T/lk.release" "$T/lk.fifo"; mkfifo "$T/lk.fifo"
LK=$T/s/verify-env.gate.lock
# the holder waits with `read -t` on a fifo it opens for reading and writing (no child process: nothing else holds the lock file open)
( flock 9; : > "$T/lk.ready"; until [ -e "$T/lk.release" ]; do read -r -t 0.1 _ 0<>"$T/lk.fifo" || true; done ) 9> "$LK" & hp=$!
for _ in $(seq 1 300); do [ -e "$T/lk.ready" ] && break; sleep 0.1; done
# holds_lock: a process other than the holder has the lock file open (init opens it, then waits on it)
holds_lock() { local d l; for d in /proc/[0-9]*; do [ "${d#/proc/}" != "$hp" ] || continue; for l in "$d"/fd/*; do [ "$(readlink "$l" 2>/dev/null)" = "$LK" ] && return 0; done; done; return 1; }
$DA project init vlock --answers $T/vlock.json > "$T/lk.out" 2>&1 & ip=$!
for _ in $(seq 1 300); do holds_lock && break; kill -0 "$ip" 2>/dev/null || break; sleep 0.1; done
{ holds_lock && kill -0 "$ip" 2>/dev/null && [ ! -e "$T/c/projects/vlock.json" ] && [ "$(jq -c '.projects.vlock // "none"' "$VST")" = '"none"' ]; } \
  && vok "init of a file that declares verify.environment waits for the lock another change holds, and has stored nothing while it waits" || vno "init while the lock is held (still running: $(kill -0 "$ip" 2>/dev/null && echo yes || echo no))" "$(cat "$T/lk.out")"
echo "$base" | jq '.project = "vlock2"' > $T/vlock2.json
msg=$(timeout 60 $DA project init vlock2 --answers $T/vlock2.json 2>&1); rc=$?
{ [ $rc = 0 ] && [ -f "$T/c/projects/vlock2.json" ] && kill -0 "$ip" 2>/dev/null; } && vok "init of a file that declares nothing does not wait for that lock" || vno "init without a declaration while the lock is held (rc=$rc)" "$msg"
: > "$T/lk.release"; wait "$hp"; rc=0; wait "$ip" || rc=$?
{ [ $rc = 0 ] && [ "$(vent vlock | jq -r .fds)" = ci-like ]; } && vok "and the waiting init goes through once the lock is free" || vno "init after the lock was free (rc=$rc)" "$(cat "$T/lk.out")"

fi
if part link; then
mkdir -p "$T/c/projects"

# --- project link | unlink: skills, agents and memory, linked from ~/.qargi into the checkout and the runtime's memory directory
# One plan and one token for the lot; a worktree gets its links by running the verb inside it; nothing records the worktrees. A member's run
# never applies, so work from the temporary directory (this test may itself run in one).
DA=$ROOT/bin/qargi
# shellcheck source=fixtures.sh
. "$ROOT/tests/fixtures.sh"
cd "$T" || exit 1
G="git -c user.name=t -c user.email=t@example.net"
snap() { find "$@" \( -type l -printf 'L %p -> %l\n' \) -o \( -type f -printf 'F %p\n' \) -o \( -type d -printf 'D %p\n' \) 2>/dev/null | sort | sha256sum
         find "$@" -type f -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum | sha256sum; }
# a runtime defined by data alone: agents as TOML files linked one by one (entry-symlinks), memory in a directory named by a hash of the checkout
LIB=$T/c/packs/providers/fakelink; mkdir -p "$LIB"
jq -n '{schema:2, kind:"provider", provider:"fakelink", family:null, surface:"local",
  models:{pattern:"^fake-[a-z0-9.-]+$", tiers:{"*":{model:"fake-m", alias:null, verified_on:null, source:"test"}}, effort:{low:"l", medium:"m", high:"h", xhigh:null, max:null}},
  resources:{agents:{project_dir:".fake/agents", user_dir:"~/.fake/agents", items:"file-per-item", ext:".toml", link:{project:"entry-symlinks", user:"none"}},
             memory:{user_dir:"~/.fake/mem/{checkout_key}", checkout_key:"sha256-16", link:{user:"dir-symlink"}}},
  agents:{reserved_names:["fake-builtin"]},
  renderers:{agent:{engine:"map", format:"toml", path:"{name}.toml", fields:[
    {from:"name", to:"name", refuse_if_missing:true}, {from:"description", to:"description"},
    {from:"model", to:"model", refuse_if_missing:true}, {from:"effort", to:"effort", resolve:"effort"},
    {from:"tools", to:"tools", tool_map:{shell:"sh", read:"cat", edit:"ed", write:"tee"}}, {from:"class", to:"mode"},
    {from:"body", to:"prompt"}]}},
  dispatch:{mode:"in-session"}, barrier:{kind:"none"}}' > "$LIB/definition.json"
python3 -I "$HANDSEAL" "$LIB"                             # a library pack counts only once sealed
LR=$T/lrepo; git init -q -b main "$LR"; echo x > "$LR/README"; $G -C "$LR" add -A; $G -C "$LR" commit -q -m one
lproj() { jq -n --arg p "$1" --arg r "$2" --arg v "$3" '{schema:1,project:$p,repo:{url:"https://github.com/example/x",path:$r,long_lived:["main"]},
  roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:$v},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/$1.json"; }
lproj lp "$LR" fakelink
LM=$HOME/.qargi/memory/projects/lp; mkdir -p "$LM"; echo note > "$LM/a.md"
key() { python3 -c 'import hashlib,sys;print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:16])' "$1"; }
LD=$HOME/.fake/mem/$(key "$LR")                                 # where the runtime reads the memory of the checkout
MD=$T/s/render/lp/fakelink.agents                               # the member render: beside the runtime's render, which a packs render replaces whole
lgo() { local v=$1 p=$2 tok; shift 2; tok=$($DA project "$v" "$p" "$@" | tokp); [ -n "$tok" ] && $DA project "$v" "$p" "$@" --plan "$tok" --approved test; }

# the plan names every link, prints one token and writes nothing; no member is rendered yet, so agents is skipped and says why
before=$(snap "$T/s" "$HOME/.qargi" "$LR/.fake" "$HOME/.fake")
out=$($DA project link lp 2>&1); tok=$(tokp <<<"$out")
{ [ -n "$tok" ] && grep -q "== memory (dir-symlink)" <<<"$out" && grep -q "link:   $LD" <<<"$out" && grep -q "target: $LM" <<<"$out" && grep -q "^agents: not linked, no member of lp is rendered" <<<"$out" \
  && [ "$before" = "$(snap "$T/s" "$HOME/.qargi" "$LR/.fake" "$HOME/.fake")" ]; } && ok "project link: the plan names the link, prints a token and writes nothing; agents with no member yet is skipped with the reason" || no "plan: $out"
$DA project link lp --resource agents >/dev/null 2>&1; [ $? = 1 ] && ok "project link: a resource named whose source does not exist is refused" || no "named agents without members"
$DA project link lp --resource skills >/dev/null 2>&1; [ $? = 3 ] && ok "project link: a resource the runtime does not link is exit 3 when named" || no "named skills: $?"
$DA project link lp --resource bogus >/dev/null 2>&1 && no "a bogus resource was accepted" || ok "project link: --resource takes skills, agents, memory only"
$DA project link lp --approved x >/dev/null 2>&1 && no "applied without the plan token" || ok "project link: apply refuses without the plan token"
$DA project link lp --plan 000000000000 --approved x >/dev/null 2>&1 && no "applied with a wrong token" || ok "project link: apply refuses a wrong token"
[ ! -e "$LD" ] && ok "project link: a refused apply changes nothing" || no "refused apply linked"

# agents: a member of the project is rendered into the member render, and linking puts one link per member in the checkout
out=$($DA agent add smith --roles build --project lp 2>&1)
{ [ -f "$MD/smith.toml" ] && [ ! -e "$LR/.fake" ] && grep -q "project link lp --resource agents" <<<"$out"; } && ok "agent add --project: the file goes to the member render, not the checkout, and the note names the link verb" || no "agent add: $out $(ls -A "$LR")"
jq -e --arg f "$MD/smith.toml" '.projects.lp.smith | .file == $f and has("project") == false' "$T/c/agents.json" >/dev/null && ok "and the record says so" || no "record"
mkdir -p "$LR/.fake/agents"; echo mine > "$LR/.fake/agents/own.toml"                  # the user's own agent beside it
out=$(lgo link lp 2>&1)
{ [ -L "$LR/.fake/agents/smith.toml" ] && [ "$(readlink "$LR/.fake/agents/smith.toml")" = "$MD/smith.toml" ] && [ -f "$LR/.fake/agents/own.toml" ] && [ ! -L "$LR/.fake/agents/own.toml" ] \
  && [ -L "$LD" ] && [ "$(readlink "$LD")" = "$LM" ] && [ "$(cat "$LD/a.md")" = note ]; } && ok "project link: agents (entry-symlinks) beside the user's own file, and memory, in one apply" || no "link: $out"
tail -1 "$T/s/audit.log" | jq -e '.verb=="project:link" and .approved=="test"' >/dev/null && ok "project link is audit-logged" || no "audit: $(tail -1 "$T/s/audit.log")"
out=$($DA project link lp 2>&1); { grep -q "already linked: $LD" <<<"$out" && grep -q "already linked: $LR/.fake/agents -> $MD" <<<"$out" && [ -z "$(tokp <<<"$out")" ]; } && ok "project link: when everything is linked there is no plan to approve" || no "relink: $out"
# a member added later is picked up by the next link, and one removed is dropped
$DA agent add anvil --roles test --project lp >/dev/null 2>&1; lgo link lp >/dev/null 2>&1
[ -L "$LR/.fake/agents/anvil.toml" ] && ok "project link: a member added later is linked by the next run" || no "second member"
$DA agent remove anvil >/dev/null 2>&1; lgo link lp >/dev/null 2>&1
[ ! -e "$LR/.fake/agents/anvil.toml" ] && [ ! -L "$LR/.fake/agents/anvil.toml" ] && [ -L "$LR/.fake/agents/smith.toml" ] && ok "project link: a removed member's link is dropped, the others stay" || no "stale link: $(ls -la "$LR/.fake/agents")"
# unlink: only what was linked, and the checkout is as it was
out=$(lgo unlink lp 2>&1)
{ [ ! -e "$LD" ] && [ ! -L "$LD" ] && [ ! -L "$LR/.fake/agents/smith.toml" ] && [ -f "$LR/.fake/agents/own.toml" ] && [ -f "$MD/smith.toml" ] && [ -f "$LM/a.md" ]; } && ok "project unlink: the links go, the user's own file, the member render and the memory stay" || no "unlink: $out"
$DA project unlink lp >/dev/null 2>&1 && no "unlink with nothing linked succeeded" || ok "project unlink: nothing linked is refused"

# a real directory where the memory link goes is moved to a backup, and unlink puts it back
mkdir -p "$LD"; echo mine > "$LD/MEMORY.md"
out=$($DA project link lp --resource memory 2>&1)
grep -q "apply moves the directory to $LD.qargi-backup" <<<"$out" && ok "backup: the plan says a real memory directory is moved, not deleted" || no "backup plan: $out"
lgo link lp --resource memory >/dev/null 2>&1
{ [ -L "$LD" ] && [ "$(cat "$LD.qargi-backup/MEMORY.md")" = mine ]; } && ok "backup: the real directory is now $LD.qargi-backup, whole" || no "backup apply"
lgo unlink lp --resource memory >/dev/null 2>&1
{ [ -d "$LD" ] && [ ! -L "$LD" ] && [ "$(cat "$LD/MEMORY.md")" = mine ] && [ ! -e "$LD.qargi-backup" ]; } && ok "backup: unlink restores it" || no "backup restore"
rm -rf "$LD"

# a link that is not ours is refused, in every resource, and nothing is changed
mkdir -p "$T/elsewhere" "$(dirname "$LD")"; ln -s "$T/elsewhere" "$LD"
before=$(snap "$LR/.fake" "$(dirname "$LD")")
out=$($DA project link lp --resource memory 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "is a symbolic link to $T/elsewhere, not to this project's memory; refusing to replace it" <<<"$out" && [ "$(readlink "$LD")" = "$T/elsewhere" ]; } && ok "foreign link: a memory directory that links elsewhere is refused" || no "foreign memory: rc=$rc $out"
rm -f "$LD"
ln -s "$T/elsewhere" "$LR/.fake/agents/smith.toml"
out=$($DA project link lp --resource agents 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "is a symbolic link to $T/elsewhere, not into" <<<"$out" && [ "$(readlink "$LR/.fake/agents/smith.toml")" = "$T/elsewhere" ]; } && ok "foreign link: an agent entry that links elsewhere is refused" || no "foreign agent: rc=$rc $out"
$DA project unlink lp --resource agents >/dev/null 2>&1 && no "unlinked what is not ours" || ok "foreign link: unlink does not touch it either"
rm -f "$LR/.fake/agents/smith.toml"
# a symbolic link in the parents of the memory link is refused (the link would land somewhere else)
rm -rf "$HOME/.fake"; mkdir -p "$T/real-fake"; ln -s "$T/real-fake" "$HOME/.fake"
out=$($DA project link lp --resource memory 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "$HOME/.fake is a symbolic link; refusing" <<<"$out" && [ -z "$(ls -A "$T/real-fake")" ]; } && ok "a symbolic link above the memory link is refused and nothing is written through it" || no "parent link: rc=$rc $out"
rm -f "$HOME/.fake"

# the project memory must lie in the memory root by its real path: a link below the root that leads outside it is outside
mkdir -p "$T/mem-outside"; echo n > "$T/mem-outside/n.md"; ln -s "$T/mem-outside" "$HOME/.qargi/memory/vialink"
jq --arg p "$HOME/.qargi/memory/vialink" '.memory.tiers = {project:{path:$p}}' "$T/c/projects/lp.json" > "$T/lp.tmp" && cp "$T/lp.tmp" "$T/c/projects/lp.json"
out=$($DA project link lp --resource memory 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "is placed at" <<<"$out" && grep -q "outside" <<<"$out" && [ ! -e "$LD" ] && [ ! -L "$LD" ]; } && ok "a project memory path that is a link out of the memory root is refused as outside it" || no "memory via link: rc=$rc $out"
rm -f "$HOME/.qargi/memory/vialink" "$T/lp.tmp"; rm -rf "$T/mem-outside"; lproj lp "$LR" fakelink

# a worktree gets its links by running the verb inside it; nothing lists worktrees
$DA project link lp --resource memory,agents --plan "$($DA project link lp --resource memory,agents | tokp)" --approved test >/dev/null 2>&1
WT=$T/lwt; $G -C "$LR" worktree add -q "$WT" -b side
WD=$HOME/.fake/mem/$(key "$(realpath "$WT")")
before_main=$(snap "$LR/.fake" "$LD")
out=$(cd "$WT" && lgo link lp 2>&1)
{ [ -L "$WD" ] && [ "$(readlink "$WD")" = "$LM" ] && [ -L "$WT/.fake/agents/smith.toml" ] && [ "$before_main" = "$(snap "$LR/.fake" "$LD")" ]; } && ok "worktree: run inside it, the links land in that worktree (and its memory key) and the main checkout is untouched" || no "worktree link: $out"
! grep -rIl "$WT" "$T/s" "$T/c" 2>/dev/null | grep -q . && ok "worktree: no stored file names the worktree (the links are the record)" || no "a stored file names the worktree: $(grep -rIl "$WT" "$T/s" "$T/c" | head -3)"
out=$(cd "$WT" && $DA project link lp 2>&1); grep -q "already linked: $WD" <<<"$out" && ok "worktree: its own status is its own links" || no "worktree status: $out"
(cd "$WT" && lgo unlink lp >/dev/null 2>&1)
{ [ ! -e "$WD" ] && [ ! -L "$WT/.fake/agents/smith.toml" ] && [ -L "$LD" ] && [ -L "$LR/.fake/agents/smith.toml" ]; } && ok "worktree: unlink inside it removes only its links" || no "worktree unlink"
lgo unlink lp >/dev/null 2>&1
$G -C "$LR" worktree remove --force "$WT" 2>/dev/null

# a member's run never applies
RUN=$T/memberrun; mkdir -p "$RUN/clone"; : > "$RUN/ability"; : > "$RUN/refs.before"
tok=$($DA project link lp --resource memory | tokp)
out=$(cd "$RUN/clone" && $DA project link lp --resource memory --plan "$tok" --approved test 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "not available in a member run" <<<"$out" && [ ! -e "$LD" ] && [ ! -L "$LD" ]; } && ok "a member's run never applies project link" || no "member run: rc=$rc $out"

# an extension the project enabled is part of the definition project link reads: fakelink has no skills; an extension pack of the library gives
# it the skills resource, which is linked once the project enabled it and the extension has been checked (its skills capability is verified)
SX=$T/ext/skext; mkdir -p "$SX"
jq -n '{schema:2,kind:"extension",extension:"skext",description:"gives fakelink skills",extends:"fakelink",provides:["skills"],
  adds:{capabilities:{skills:{value:"yes",note:"n"}},resources:{skills:{project_dir:".fake/skills",items:"dir-per-item",entry:"SKILL.md",format:"skill-md",link:{project:"dir-symlink",user:"none"}}}}}' > "$SX/definition.json"
xt=$($DA provider import "$SX" | tokp); $DA provider import "$SX" --plan "$xt" --approved test >/dev/null 2>&1 || no "could not import the skills extension"
SRD=$T/s/render/lp/fakelink/.fake/skills; mkdir -p "$SRD/s1"; echo s > "$SRD/s1/SKILL.md"; SLD=$LR/.fake/skills
$DA project link lp --resource skills >/dev/null 2>&1; [ $? = 3 ] && ok "extension: a project that did not enable it still has no skills link (exit 3)" || no "skills before enabling: $?"
jq '.models.extensions = ["skext"]' "$T/c/projects/lp.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/lp.json"
$DA project link lp --resource skills >/dev/null 2>&1; [ $? = 3 ] && ok "extension: enabled but not checked, its skills capability is unverified and counts as no (exit 3)" || no "skills unverified: $?"
$DA provider check skext --project lp >/dev/null 2>&1 || no "check of the skills extension"
out=$($DA project link lp --resource skills 2>&1); xtok=$(tokp <<<"$out")
{ [ -n "$xtok" ] && grep -q "link:   $SLD" <<<"$out" && grep -q "target: $SRD" <<<"$out" && [ ! -e "$SLD" ]; } && ok "extension: verified, the plan links the checkout's skills directory to the render (from the composed resources)" || no "skills plan: $out"
out=$($DA project link lp --resource skills --plan "$xtok" --approved test 2>&1)
{ [ -L "$SLD" ] && [ "$(readlink "$SLD")" = "$SRD" ] && [ -f "$SLD/s1/SKILL.md" ]; } && ok "extension: and apply makes the link" || no "skills apply: $out"
lgo unlink lp --resource skills >/dev/null 2>&1; [ ! -e "$SLD" ] && [ -f "$SRD/s1/SKILL.md" ] && ok "extension: unlink drops the link and keeps the render" || no "skills unlink"
jq 'del(.models.extensions)' "$T/c/projects/lp.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/lp.json"

# the real runtime: skills (dir-symlink) and memory in one plan; agents are not linked by Claude Code's definition, so they are skipped
CR=$T/crepo; git init -q -b main "$CR"; echo x > "$CR/README"; $G -C "$CR" add -A; $G -C "$CR" commit -q -m one
lproj lc "$CR" claude-code
CM=$HOME/.qargi/memory/projects/lc; mkdir -p "$CM"; echo n > "$CM/b.md"
CRD=$T/s/render/lc/claude-code/.claude/skills; mkdir -p "$CRD/s1"; echo s > "$CRD/s1/SKILL.md"       # what packs apply makes
CD=$HOME/.claude/projects/$(sed 's/[^A-Za-z0-9]/-/g' <<<"$CR")/memory
out=$(lgo link lc 2>&1)
{ [ -L "$CR/.claude/skills" ] && [ "$(readlink "$CR/.claude/skills")" = "$CRD" ] && [ -L "$CD" ] && [ "$(readlink "$CD")" = "$CM" ] && grep -q "^agents: not linked, the runtime links no agents at project level" <<<"$out"; } && ok "claude: skills and memory linked in one apply, agents skipped with the reason" || no "claude link: $out"
$DA agent add jones --roles build --project lc >/dev/null 2>&1
{ [ -f "$CR/.claude/agents/jones.md" ] || [ -f "$CR/.claude/skills/../agents/jones.md" ]; } && ok "claude: a project member is still written into the checkout's agents directory, as before (its definition does not link agents)" || no "claude member location"
lgo unlink lc >/dev/null 2>&1
{ [ ! -e "$CR/.claude/skills" ] && [ ! -e "$CD" ] && [ -d "$CRD/s1" ] && [ -f "$CM/b.md" ]; } && ok "claude: unlink with no resource named undoes every one that is linked" || no "claude unlink"

# --- project remove writes agents.json back from jq's output read whole, its status checked before the first line is written
RM=$T/rmrepo; git init -q -b main "$RM"; echo x > "$RM/README"; $G -C "$RM" add -A; $G -C "$RM" commit -q -m one
lproj rmw "$RM" fakelink
$DA agent add hob --roles build --project rmw >/dev/null 2>&1 || no "setup rmw: agent add"
cp "$T/c/agents.json" "$T/agents.rmw"; jq 'del(.projects.rmw)' "$T/agents.rmw" > "$T/agents.without"
# a jq that prints the first line of agents.json without the project and then fails (a read cut off) stops the removal: agents.json is as it was
mkdir -p "$T/jqcut"
printf '#!/usr/bin/env bash\nfor a; do [ "$a" = %s ] && { %q "$@" | head -n 1; exit 3; }; done\nexec %q "$@"\n' "'del(.projects[\$p])'" "$(command -v jq)" "$(command -v jq)" > "$T/jqcut/jq"
chmod 755 "$T/jqcut/jq"
tok=$($DA project remove rmw | tokp)
out=$(PATH=$T/jqcut:$PATH $DA project remove rmw --plan "$tok" --approved "retire rmw" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "project remove stopped: the entries of the members in $T/c/agents.json could not be removed" <<<"$out" && cmp -s "$T/agents.rmw" "$T/c/agents.json" \
  && [ -f "$T/c/projects/rmw.json" ] && [ -z "$(find "$T/c" -maxdepth 1 -name 'agents.json.tmp*')" ]; } \
  && ok "project remove: a read of agents.json without the project that fails part way stops the removal; agents.json is as it was, no temporary file" \
  || no "project remove, jq cut off: rc=$rc $out; $(cmp "$T/agents.rmw" "$T/c/agents.json" 2>&1)"
# under load bash can lose the status of a process substitution that ends early, and a wait for it then fails ("not a child of this shell"): the removal
# stopped with the entries left in agents.json. The fixture is a shell in which that status is always gone by the time it is waited for: a wait for one
# pid, with no job of the shell running, first reaps every child (a plain wait). The removal waits for no reader, so it goes through.
printf '%s\n' 'wait() { if [ $# = 1 ] && [ -z "$(jobs -p)" ]; then builtin wait; fi; builtin wait "$@"; }' > "$T/reap.sh"
tok=$($DA project remove rmw | tokp)
out=$(BASH_ENV=$T/reap.sh $DA project remove rmw --plan "$tok" --approved "retire rmw, again" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q '^removed project rmw' <<<"$out" && cmp -s "$T/agents.without" "$T/c/agents.json" && [ ! -e "$T/c/projects/rmw.json" ] \
  && [ -z "$(find "$T/c" -maxdepth 1 -name 'agents.json.tmp*')" ]; } \
  && ok "project remove: a shell that has lost the status of a reader that ended early still removes the members' entries, every other line of agents.json written back byte for byte" \
  || no "project remove, reaped reader: rc=$rc $out; $(cmp "$T/agents.without" "$T/c/agents.json" 2>&1)"

# --- a repository without a remote: stored without --url, and refused by what needs a URL before anything outside is asked
NR=$T/norem; git init -q -b main "$NR"; $G -C "$NR" commit -q --allow-empty -m one
tok=$($DA project attach "$NR" --name norem --methodology plain --provider-local fakelink | tokp)
out=$($DA project attach "$NR" --name norem --methodology plain --provider-local fakelink --plan "$tok" --approved test 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(jq -c .repo.url "$T/c/projects/norem.json")" = '""' ] && $DA project validate norem >/dev/null 2>&1; } \
  && ok "attach stores a repository that has no origin without --url, and the project is valid" || no "attach without origin: rc=$rc $out"
mkdir -p "$T/noant"; printf '#!/bin/sh\necho called >> %q\nexit 1\n' "$T/ant.called" > "$T/noant/ant"; cp "$T/noant/ant" "$T/noant/gh"; chmod 755 "$T/noant/ant" "$T/noant/gh"
nourl() { # VERB ARG...
  local v=$1 out rc; shift
  out=$(cd "$T" && PATH=$T/noant:$PATH $DA "$@" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -qF "[project-no-url]" <<<"$out" && grep -qF "$v needs the URL" <<<"$out" && grep -qF "qargi project set norem repo.url URL" <<<"$out" && [ ! -e "$T/ant.called" ]; } \
    && ok "without a URL $v is refused, and names the answer to set" || no "no url, $v: rc=$rc $out"
}
nourl "provision plan" provision plan norem-build
nourl "provision apply" provision apply norem-build --asked "use norem-build" --plan x --approved test
nourl send send norem-build "do it" --label one --asked "use norem-build"
nourl start start norem-build --asked "use norem-build"
nourl "credential check" credential check norem
echo y > "$T/tty.in"; : > "$T/tty.out"
QARGI_TTY_IN=$T/tty.in QARGI_TTY_OUT=$T/tty.out nourl "lead grant" lead grant norem
[ ! -s "$T/tty.out" ] && ok "and lead grant put no question first" || no "lead grant asked: $(cat "$T/tty.out")"
# instances init learns the project from the deployment's name, so it reads that one record first: the stub answers it, and records every call
mkdir -p "$T/depant"; printf '#!/bin/sh\necho "$*" >> %q\ncase $* in "auth status") ;; *"deployments retrieve"*) echo %q;; *) exit 1;; esac\n' "$T/dep.log" '{"id": "depl_x", "name": "norem-build", "archived_at": null}' > "$T/depant/ant"; chmod 755 "$T/depant/ant"
cp "$T/c/instances.json" "$T/inst.before"
out=$(cd "$T" && PATH=$T/depant:$PATH $DA instances init --location cloud --deployment depl_x --asked "use norem-build" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -qF "[project-no-url]" <<<"$out" && grep -qF "instances init needs the URL" <<<"$out" && [ "$(grep -vc 'auth status\|deployments retrieve' "$T/dep.log")" = 0 ] && cmp -s "$T/inst.before" "$T/c/instances.json"; } \
  && ok "instances init is refused after the read of the deployment: nothing registered, nothing else called" || no "instances init: rc=$rc $out; $(cat "$T/dep.log")"
out=$($DA project set norem models.provider.cloud claude-platform 2>&1); rc=$?
{ [ $rc != 0 ] && grep -q "repo.url is required while the project has a cloud runtime (claude-platform)" <<<"$out" && ! jq -e .models.provider.cloud "$T/c/projects/norem.json" >/dev/null; } \
  && ok "a cloud runtime cannot be set while the project has no URL" || no "cloud without url: rc=$rc $out"
$DA project set norem repo.url https://github.com/example/norem >/dev/null 2>&1 && $DA project set norem models.provider.cloud claude-platform >/dev/null 2>&1 || no "setup: a URL, then the cloud runtime"
out=$($DA project set norem repo.url '""' 2>&1); rc=$?
{ [ $rc != 0 ] && [ "$(jq -r .repo.url "$T/c/projects/norem.json")" = https://github.com/example/norem ]; } && ok "nor can the URL be taken away while it has one" || no "url taken away: rc=$rc $out"
fi
exit $fail
