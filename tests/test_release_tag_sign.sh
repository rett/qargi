#!/usr/bin/env bash
# release.tag_sign true: the finish of a release goes through the states prepared, signed, push-attempted and completed, one record per release under one
# lock (lib/release.sh ts_*). finish stops prepared (exit 4) with the merges held under refs/qargi/pending/VERSION/; release sign-tag has the owner sign the
# tag object, verifies it by its object id and creates the tag create-only; finish then shows the plan of the push, whose own token is needed (the
# preparation token and the cut's are refused), rechecks everything and makes the one atomic push of the three refs. Covered: a duplicate finish and
# sign-tag, the live owner context refusing a checkout run, a member or nested call, a foreign tag, changed pull-request checks across the pause, a lost
# answer of the push, a death between a record and its ref and after the push, an uncertain push, two push addresses, stale inputs and their plan, the
# cut, a hotfix, no origin. Signed on the owner's signing machine from a request (sign-tag --request, then --signature FILE): the request moves nothing and is
# the same bytes when written again; the payload file alone, signed by ssh-keygen -Y sign in another directory, makes the signed tag object byte for byte; an
# expired request or one whose tagger time is over 72 hours old, none, a used one, stale inputs (release head, master, a pending ref), a record altered since the request, the signature of a renewed
# request's predecessor and an sk signature without the PIN flag (tests/conformance/check-record/skforge.py) are refused; finish pushes as before. After the finish: release status at each state, and publish, assets and site, which take the tag by its object id (the
# owner's signed tag, verified now; the object the owner receipt records; for publish the same object at the publication repository, asked before and
# after the release is created). Offline: a bare repository is the origin, gh is a fake (its api answers the tag of the origin, or $T/pubtag). The owner's key is a software test key; the owner's terminal, key
# tool and trust are injected by function argument (tests/owner_sig_harness.py): a python3 first on PATH runs lib/release_sign.py's sign-tag and
# verify-tag through a driver that calls its main() with them (no variable of qargi relocates or loosens anything).
# Run: tests/test_release_tag_sign.sh [recovery|requests|all]
set -u
# Both parts start with the same fresh repository and keys. With no argument
# the blocks run in version order, sharing a single fixture as before.
shopt -u nocasematch  # Selector validation must be case-sensitive like part().
PARTS="recovery requests"
PART=${1-all}
[[ $# -le 1 && $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_release_tag_sign.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
# shellcheck source=fixtures.sh
. tests/fixtures.sh
trap 'rm -rf "$T" "$HERMETIC"' EXIT
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/bin" "$T/standin"
O=$T/origin.git
cat > "$T/bin/gh" <<G
#!/usr/bin/env bash
case "\$*" in *"pr "*|"api --hostname github.com "*) exec bash "$TOOL/tests/fixtures/release/gh" "\$@";; esac
echo "\$*" >> "$T/gh.log"
case "\$*" in
  *"release view"*) [ -e "$T/released-\$5" ] && exit 0; echo "release not found" >&2; exit 1;;
  *"release create"*) : > "$T/released-\$5"; [ ! -e "$T/swap-after-create" ] || cp "$T/swap-after-create" "$T/pubtag"; echo "https://example.net/acme/app/releases/tag/\$5";;
  "api repos/acme/app/git/ref/tags/"*)
    if [ -s "$T/pubtag" ]; then
      p=\$(cat "$T/pubtag")
      case \$p in absent) echo "gh: Not Found (HTTP 404)" >&2; exit 1;; error) echo "error connecting to api.github.com" >&2; exit 1;; esac
      echo "\$p"; exit 0
    fi
    git -C "$O" rev-parse -q --verify "refs/tags/\${2##*/}" || { echo "gh: Not Found (HTTP 404)" >&2; exit 1; };;
esac
G
# a git that, once per flag file: kills its parent (the verb's shell) before the real git runs when the call contains DIE_BEFORE, or right after it when it
# contains DIE_AFTER; with LOSE_PUSH (a flag file) it runs the push of a finish and then answers as if the connection broke (the answer is lost)
REALGIT=$(command -v git); export REALGIT
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
if [[ ${TIP_OUTAGE:-} == 1 && $* == *" ls-remote origin refs/heads/release/0.2.0" ]]; then
  exit 128
fi
if [ -n "${DIE_BEFORE:-}" ] && [ ! -e "${DIE_FLAG:-/nonexistent}" ]; then
  case " $* " in *"$DIE_BEFORE"*) : > "$DIE_FLAG"; kill -9 "$PPID"; exit 137;; esac
fi
if [ -n "${LOSE_PUSH:-}" ] && [ ! -e "$LOSE_PUSH" ]; then
  case " $* " in *" push --porcelain"*) : > "$LOSE_PUSH"; "$REALGIT" "$@" >/dev/null 2>&1; echo "fatal: the remote end hung up unexpectedly" >&2; exit 128;; esac
fi
"$REALGIT" "$@"; rc=$?
if [ -n "${DIE_AFTER:-}" ] && [ ! -e "${DIE_FLAG:-/nonexistent}" ]; then
  case " $* " in *"$DIE_AFTER"*) : > "$DIE_FLAG"; kill -9 "$PPID";; esac
fi
exit $rc
S
# the owner's side: a software ed25519 key (passphrase-encrypted, as R13 wants; the stand-in key tool signs with an unencrypted copy), and the owner signers
# file listing it for the namespaces git and qargi-release-file/1, below a scratch root
PYREAL=$(command -v python3)
"$PYREAL" -I - "$TOOL" "$T" <<'PY' || { echo "FAIL (setup) the owner's test key and signers file"; exit 1; }
import os, sys
sys.path[:0] = [os.path.join(sys.argv[1], "lib"), os.path.join(sys.argv[1], "tests")]
import owner_sig_harness as H
T = sys.argv[2]
k = os.path.join(T, "keys")
os.makedirs(k, mode=0o700)
priv, pub = H.software_key(k)
H.decrypted_copy(priv, os.path.join(k, "owner.plain"))
with open(os.path.join(k, "owner.line"), "w") as f:
    f.write(pub + "\n")
H.signers(os.path.join(T, "root"), ['owner@test.invalid namespaces="git,qargi-release-file/1" ' + pub])
PY
# the driver: lib/release_sign.py's main() with the harness's sign context (the stand-in key tool, a terminal, this checkout as the installed code) and
# the scratch trust root; $T/refuse-touch makes the key tool fail (the owner does not touch the key)
cat > "$T/driver.py" <<PY
import os, sys
T, TOOL = $(printf '%q' "$T" | jq -Rr '@json'), $(printf '%s' "$TOOL" | jq -Rr '@json')
sys.path[:0] = [os.path.join(TOOL, "lib"), os.path.join(TOOL, "tests")]
import owner_sig_harness as H
import release_sign
standin = H.StandIn(os.path.join(T, "standin"))
if os.path.exists(os.path.join(T, "refuse-touch")):
    standin.fail(1)
else:
    standin.twin(os.path.join(T, "keys", "owner.plain"))
ctx = H.context(keygen=standin.path, out=sys.stderr)
trust = {"root": os.path.join(T, "root"), "home": os.path.join(T, "root", "qargi-home"), "root_uid": os.geteuid()}
sys.exit(release_sign.main(sys.argv[3:], trust=trust, sign_context=ctx))
PY
# the python3 of the verbs: release_sign.py sign-tag, verify-tag, tag-state, signing-state and tag-accept go to the driver unless $T/live exists (then the live owner context answers)
cat > "$T/bin/python3" <<P
#!/bin/sh
if [ ! -e "$T/live" ] && [ "\$1" = -I ] && [ "\${2##*/}" = release_sign.py ]; then
  case "\${3:-}" in sign-tag|verify-tag|tag-state|signing-state|tag-accept) exec "$PYREAL" -I "$T/driver.py" "\$@";; esac
fi
exec "$PYREAL" "\$@"
P
chmod +x "$T/bin/gh" "$T/bin/git" "$T/bin/python3"; export PATH=$T/bin:$PATH
R=$T/app; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
mkdir -p "$R/.github/workflows" && echo "on: pull_request" > "$R/.github/workflows/ci.yml"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O"
git -C "$R" checkout -q -b parked; git -C "$R" push -q origin master develop
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true",
  owner:{principal:"owner@test.invalid", application:"ssh:app-owner"}, release:{tag_sign:true}}' > "$T/c/projects/app.json"
PS() { (cd "$R" && "$DA" plan show "$@"); }
# every verb runs in the repository: the tests' own checkout may be a member's run directory, where lead verbs are refused
REL() { (cd "$R" && "$DA" release "$@"); }
rev() { git -C "$1" rev-parse -q --verify "$2" 2>/dev/null || echo none; }
commit_on() { # BRANCH FILE: one commit on BRANCH, made in a temporary worktree
  local w rc=0
  w=$(mktemp -d "$T/w.XXXXXX") && git -C "$R" worktree add -q "$w" "$1" || return 1
  echo "$2" > "$w/$2" && git -C "$w" add -A && git -C "$w" commit -q -m "add $2" || rc=$?
  git -C "$R" worktree remove --force "$w" || return 1
  return "$rc"
}
setup() {
  local log
  log=$("$@" 2>&1) || { no "(setup) $*: rc=$? $log"; exit 1; }
}
apply_plan() {
  local plan t
  plan=$(REL "$@" 2>&1) && t=$(tok <<<"$plan") && [ -n "$t" ] || { printf '%s\n' "$plan"; return 1; }
  REL "$@" --plan "$t" --approved go
}
rstart() { setup apply_plan start "$@"; }
rpush() { setup apply_plan push "$@"; }
rec() { printf '%s/s/finish-intent/app-%s.json' "$T" "$1"; }   # KIND-VERSION -> the record
state() { jq -r '.state' "$(rec "$1")" 2>/dev/null || echo none; }
finish_refusal() {
  sed -n 's/^qargi-refusal\/1 //p' <<<"$out" |
    jq -se --arg code "$1" --arg detail "$2" \
      'length == 1 and (.[0] | .code == $code and .exit == 1 and .verb == "release finish" and .detail == $detail)' >/dev/null
}
prepare() { # VERSION [ARGS]: the preparation plan of finish and its apply, which stops awaiting the signature (exit 4)
  local v=$1; shift; local t; t=$(REL finish "$v" "$@" | tok); [ -n "$t" ] || return 1
  REL finish "$v" "$@" --plan "$t" --approved "prepare it" >/dev/null 2>&1; [ $? = 4 ]
}
sign() { REL sign-tag "$@" --key "$T/keys/owner"; }
unconfirmed_status() {
  local out
  out=$(REL status "$1" 2>&1) && grep -q "^tag_sign: $2. The preparation is kept" <<<"$out" &&
    ! grep -Eq "awaits the owner's signature|sign-tag|--signature|--request|--key|plan of the push|abandon|next in the cut|--plan" <<<"$out" &&
    ok "status keeps the $2 preparation without instructions: $3" || no "$3: $out"
}
moved_status() { # VERSION STATE LABEL: once the branch moved, status leads to the plan that gives the preparation up, and to nothing that signs or pushes it
  local out plan
  out=$(REL status "$1" 2>&1) && plan=$(REL finish "$1" 2>&1)
  grep -q "^tag_sign: $2. release/$1 moved after the preparation.*Run qargi release finish $1 .*separate plan to abandon" <<<"$out" &&
    ! grep -Eq "awaits the owner's signature|sign-tag|--signature|--request|--key|plan of the push|Resolve the pull request|next in the cut|--plan" <<<"$out" &&
    grep -q "what it was prepared from moved" <<<"$plan" && [ -n "$(tok <<<"$plan")" ] && [ "$(state "release-$1")" = "$2" ] &&
    ok "status names the plan to abandon the $2 preparation: $3" || no "$3: $out / $plan"
}
branch_moves() { # VERSION STATE: the same with a fix that is not pushed and with a pushed one; the branch is put back
  local ref=refs/heads/release/$1 was new
  was=$(rev "$R" "$ref") && new=$(git -C "$R" commit-tree -p "$was" -m fix "$was^{tree}") && git -C "$R" update-ref "$ref" "$new" || { no "(setup) move $ref"; return; }
  moved_status "$1" "$2" "a fix that is not pushed"
  if git -C "$R" remote get-url origin >/dev/null 2>&1; then
    git -C "$R" push -q origin "$ref"; moved_status "$1" "$2" "a pushed fix"
    git -C "$R" push -q --force origin "$was:$ref"; git -C "$R" fetch -q origin
  fi
  git -C "$R" update-ref "$ref" "$was"
}
resume() { # VERSION [ARGS]: the plan of the push and its apply
  local v=$1; shift; local t; t=$(REL finish "$v" "$@" | tok); [ -n "$t" ] || return 1
  REL finish "$v" "$@" --plan "$t" --approved "push it"
}

if part recovery; then
# --- a release: prepared, signed, then pushed under the push's own plan
setup REL verify 0.2.0; setup commit_on develop dev-a.txt; setup REL verify 0.2.0
rstart 0.2.0 --date 2026-01-02; rpush 0.2.0
m0=$(rev "$R" master); d0=$(rev "$R" develop); h=$(rev "$R" release/0.2.0); om0=$(rev "$O" refs/heads/master); od0=$(rev "$O" refs/heads/develop)
out=$(REL finish 0.2.0 2>&1); rc=$?; t1=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t1" ] && grep -q "tag: signed by the owner (release.tag_sign, principal owner@test.invalid, application ssh:app-owner)" <<<"$out" && grep -q "stops (exit 4) before anything is tagged, moved or pushed" <<<"$out" \
  && [ "$(state release-0.2.0)" = none ] && ok "the plan of finish says the owner signs the tag and that its token covers the preparation only" || no "preparation plan: rc=$rc $out"
out=$(REL finish 0.2.0 --plan "$t1" --approved "prepare it" 2>&1); rc=$?
nm=$(rev "$R" refs/qargi/pending/0.2.0/master); ns=$(rev "$R" refs/qargi/pending/0.2.0/second)
[ $rc = 4 ] && grep -q "is prepared and awaits the owner's signature" <<<"$out" && grep -q "qargi release sign-tag 0.2.0 --key FILE" <<<"$out" && [ "$(state release-0.2.0)" = prepared ] \
  && [ "$(rev "$R" master)" = "$m0" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ "$(rev "$R" refs/tags/0.2.0)" = none ] && [ "$(rev "$O" refs/heads/master)" = "$om0" ] && [ "$(rev "$O" refs/tags/0.2.0)" = none ] \
  && [ "$(git -C "$R" rev-list --parents -n 1 "$nm")" = "$nm $m0 $h" ] && [ "$(git -C "$R" rev-list --parents -n 1 "$ns")" = "$ns $d0 $nm" ] \
  && [ "$(jq -r '.refs[0].new + " " + .refs[1].new' "$(rec release-0.2.0)")" = "$nm $ns" ] \
  && ok "the apply prepares: exit 4, the merges held under refs/qargi/pending/0.2.0/, the record prepared, nothing tagged, moved or pushed" || no "prepare: rc=$rc $out"
out=$(REL status 0.2.0 2>&1)
grep -q "^tag_sign: prepared: the finish of 0.2.0 awaits the owner's signature" <<<"$out" && grep -q "qargi release sign-tag 0.2.0 --key FILE" <<<"$out" \
  && ok "status: prepared, awaiting the owner's signature" || no "status prepared: $out"
out=$(REL finish 0.2.0 2>&1); rc=$?; out2=$(REL finish 0.2.0 --plan "$t1" --approved "prepare it" 2>&1); rc2=$?
[ $rc = 4 ] && [ $rc2 = 4 ] && grep -q "awaits the owner's signature" <<<"$out$out2" && [ "$(rev "$R" refs/qargi/pending/0.2.0/master)" = "$nm" ] && [ "$(state release-0.2.0)" = prepared ] && [ "$(rev "$R" refs/tags/0.2.0)" = none ] \
  && ok "finish again, with or without the token, changes nothing and exits 4 again" || no "finish while prepared: $rc $rc2 $out $out2"
: > "$T/live"; out=$(REL sign-tag 0.2.0 --key "$T/keys/owner" 2>&1); rc=$?; rm -f "$T/live"
[ $rc = 1 ] && grep -q "the owner signature is refused \[" <<<"$out" && grep -q "nothing was signed or recorded" <<<"$out" && [ "$(state release-0.2.0)" = prepared ] && [ "$(rev "$R" refs/tags/0.2.0)" = none ] \
  && ok "the live owner context (no installed code, no owner signers file at a trusted place here) refuses: nothing signed or recorded" || no "live sign-tag: rc=$rc $out"
out=$(QARGI_NESTED=1 REL sign-tag 0.2.0 --key "$T/keys/owner" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "release sign-tag is not available in a member run or a nested call" <<<"$out" && [ "$(state release-0.2.0)" = prepared ] && ok "sign-tag in a nested call: exit 2, nothing signed" || no "nested sign-tag: rc=$rc $out"
mkdir -p "$T/memberrun"; : > "$T/memberrun/ability"; : > "$T/memberrun/refs.before"
out=$(cd "$T/memberrun" && "$DA" release sign-tag 0.2.0 --key "$T/keys/owner" 2>&1); rc=$?
[ $rc = 2 ] && [ "$(state release-0.2.0)" = prepared ] && ok "sign-tag in a member run: exit 2, nothing signed" || no "member sign-tag: rc=$rc $out"
out=$(REL sign-tag 0.2.0 2>&1); rc=$?
[ $rc = 2 ] && grep -q "needs --key" <<<"$out" && ok "sign-tag without --key is a usage error" || no "sign-tag without --key: rc=$rc $out"
: > "$T/refuse-touch"; out=$(sign 0.2.0 2>&1); rc=$?; rm -f "$T/refuse-touch"
[ $rc = 1 ] && grep -q "refused \[sign-failed\]" <<<"$out" && [ "$(state release-0.2.0)" = prepared ] && [ "$(rev "$R" refs/tags/0.2.0)" = none ] && ok "a key that does not sign (no touch): refused, still prepared" || no "sign-failed: rc=$rc $out"
# every case from here on builds on a tag the owner signed
owner_tools "every case after the first signature of a tag" || exit $fail
out=$(sign 0.2.0 2>&1); rc=$?; tg=$(rev "$R" refs/tags/0.2.0)
[ $rc = 0 ] && grep -q "^signed: the tag 0.2.0 of app is the object $tg on $nm" <<<"$out" && [ "$(git -C "$R" cat-file -t "$tg")" = tag ] && [ "$(rev "$R" "refs/tags/0.2.0^{commit}")" = "$nm" ] \
  && [ "$(state release-0.2.0)" = signed ] && [ "$(jq -r '.refs[2].new' "$(rec release-0.2.0)")" = "$tg" ] && git -C "$R" cat-file tag "$tg" | grep -q -- "-----BEGIN SSH SIGNATURE-----" \
  && [ "$(rev "$R" master)" = "$m0" ] && [ "$(rev "$O" refs/tags/0.2.0)" = none ] \
  && ok "sign-tag: the owner's signed tag object on the master merge, its id recorded (signed), the tag ref made; nothing pushed or moved" || no "sign-tag: rc=$rc $out"
sout=$out
out=$(REL status 0.2.0 2>&1)
grep -q "^tag_sign: signed, not pushed: the owner's tag object $tg of 0.2.0 is made here" <<<"$out" && ! grep -q "GitHub release" <<<"$out" && ! grep -q "^after the release" <<<"$out" \
  && ok "status: signed and not pushed, and no release checklist for a tag that is not released" || no "status signed: $out"
out=$(REL publish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the owner-signed finish of 0.2.0 is signed and not pushed" <<<"$out" && ! grep -q "release create" "$T/gh.log" 2>/dev/null \
  && ok "publish of a tag that is signed and not pushed is refused" || no "publish of a tag signed and not pushed: rc=$rc $out"
out=$sout
grep -q "^    project app, release 0.2.0$" <<<"$out" && grep -q "^    target $nm (the master merge commit)$" <<<"$out" && grep -q "^    merge into master: parents master $m0 and release/0.2.0 $h$" <<<"$out" \
  && grep -q "^    merge into develop $ns: parents develop $d0 and $nm$" <<<"$out" && grep -q "^    push to origin at $O: master, develop and the tag in one atomic push" <<<"$out" \
  && grep -q "an owner signature is asked for" <<<"$out" && [ "$(grep -n "an owner signature is asked for" <<<"$out" | cut -d: -f1)" -lt "$(grep -n "^signed: " <<<"$out" | cut -d: -f1)" ] \
  && ok "before the key is asked, it shows the project, the version, the full target id, the merge parents and the push destination" || no "sign-tag display: $out"
rcp=$T/s/release/app-0.2.0.owner.json
[ "$(jq -r '.tag.object' "$rcp")" = "$tg" ] && [ "$(jq -r '.receipts["sign-tag"].object_id' "$rcp")" = "$tg" ] && [ "$(jq -r '.receipts["sign-tag"].software_key' "$rcp")" = true ] \
  && ok "the owner receipt of 0.2.0 records the tag object and the verification of sign-tag" || no "receipt: $(cat "$rcp" 2>&1)"
out=$(sign 0.2.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "is signed already: the object $tg, verified again by its id" <<<"$out" && [ "$(rev "$R" refs/tags/0.2.0)" = "$tg" ] && ok "a second sign-tag verifies again and changes nothing" || no "sign-tag again: rc=$rc $out"
out=$(REL finish 0.2.0 2>&1); rc=$?; t2=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t2" ] && [ "$t2" != "$t1" ] && grep -q "the push of the owner-signed tag (release.tag_sign), state signed" <<<"$out" && grep -q "tag 0.2.0: the object $tg on $nm, signed by owner@test.invalid with ssh-ed25519" <<<"$out" \
  && grep -q "push: one atomic push to origin at '$O' of master, develop and the tag 0.2.0, each leased: master at $om0, develop at $od0, the tag absent" <<<"$out" && [ "$(rev "$O" refs/tags/0.2.0)" = none ] \
  && ok "finish after the signature shows the plan of the push, with a token of its own" || no "resume plan: rc=$rc $out"
# the owner signers file here is the fallback of the qargi home (the harness's scratch root has no etc/qargi/owner_signers): the plan says it is unprotected, once
UNPROT="^warning: the owner signers file $T/root/qargi-home/owner_signers is unprotected: not protected from this user"
[ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && [ "$(grep -n "$UNPROT" <<<"$out" | cut -d: -f1)" -lt "$(grep -n "^  push: " <<<"$out" | cut -d: -f1)" ] \
  && ok "the plan of the push says once, before the push line, that the owner signers file is the unprotected one of the qargi home" || no "push plan unprotected warning: $out"
grep -q "$UNPROT" <<<"$sout" && ok "sign-tag says that the owner signers file is unprotected" || no "sign-tag unprotected warning: $sout"
out=$(REL finish 0.2.0 --plan "$t1" --approved "push it" 2>&1); rc=$?
[ $rc = 1 ] && grep -q '"code":"plan-stale"' <<<"$out" && grep -q "is the token of the preparation" <<<"$out" && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && [ "$(state release-0.2.0)" = signed ] \
  && ok "the preparation token is refused for the push: nothing pushed" || no "preparation token for the push: rc=$rc $out"
for change in PR_TEST_BASE=develop PR_TEST_NUM=9; do
  out=$(export "${change?}"; REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
  # A confirmed replacement has its own abandonment plan. The old token
  # is stale there, while a wrong base blocks resume outright.
  case $change in
    PR_TEST_BASE=*) finish_refusal release-pr-identity phase=resume;;
    PR_TEST_NUM=*) grep -q '"code":"plan-stale"' <<<"$out";;
  esac &&
    [ $rc = 1 ] && grep -q "pull request identity changed since preparation" <<<"$out" && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && [ "$(state release-0.2.0)" = signed ] \
    && ok "signed resume refuses a changed PR ($change) and keeps the preparation" || no "PR identity: rc=$rc $out"
done
for mode in target head number unrelated; do
  out=$(PR_TEST_RUN=$mode REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
  [ "$rc" = 1 ] && finish_refusal release-pr-checks "phase=resume checks=rejected" && grep -q 'are rejected: nothing was pushed, and the signed tag and the preparation are kept' <<<"$out" && [ "$(state release-0.2.0)" = signed ] \
    && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && ok "signed push refuses $mode run evidence" || no "$mode: $out"
done
out=$(TIP_OUTAGE=1 REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
[ "$rc" = 1 ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" &&
  grep -Fq "cannot confirm release/0.2.0 at $h here and on origin: nothing was pushed" <<<"$out" &&
  [ "$(state release-0.2.0)" = signed ] && [ "$(rev "$R" refs/tags/0.2.0)" = "$tg" ] &&
  [ "$(rev "$O" refs/tags/0.2.0)" = none ] && [ "$(rev "$O" master)" = "$om0" ] &&
  ok "an unavailable final branch read keeps the signed finish" || no "tip outage: rc=$rc $out"
: > "$T/fail-next"
out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
[ "$rc" = 1 ] && finish_refusal release-pr-checks "phase=final checks=failing" && grep -q 'failing at final confirmation' <<<"$out" && [ "$(state release-0.2.0)" = signed ] \
  && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && ok "a late failure stops the signed push" || no "late failure: $out"
: > "$T/checks-fail"; out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?; rm -f "$T/checks-fail"
[ $rc = 1 ] && finish_refusal release-pr-checks "phase=resume checks=failing" && grep -q "are failing: nothing was pushed, and the signed tag and the preparation are kept" <<<"$out" && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && [ "$(state release-0.2.0)" = signed ] \
  && ok "checks of the pull request that fail across the pause refuse the push" || no "changed checks: rc=$rc $out"
printf '#!/bin/sh\nexit 1\n' > "$O/hooks/pre-receive"; chmod +x "$O/hooks/pre-receive"
out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
rm "$O/hooks/pre-receive"
[ "$rc" = 1 ] && [ "$(state release-0.2.0)" = push-attempted ] && [ "$(rev "$O" refs/tags/0.2.0)" = none ] \
  && ok "a rejected push leaves a retry" || no "rejected push: $out"
: > "$T/fail-next"
out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
rm -f "$T/checks-fail"
[ "$rc" = 1 ] && finish_refusal release-pr-checks "phase=final checks=failing" && grep -q 'failing at final confirmation' <<<"$out" && [ "$(state release-0.2.0)" = push-attempted ] \
  && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && ok "a late failure stops a signed retry" || no "late retry: $out"
out=$(LOSE_PUSH=$T/lost REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
[ $rc = 1 ] && [ -e "$T/lost" ] && grep -q "reported a failure, and origin may hold it anyway" <<<"$out" && [ "$(state release-0.2.0)" = push-attempted ] \
  && [ "$(rev "$O" refs/heads/master)" = "$nm" ] && [ "$(rev "$O" refs/heads/develop)" = "$ns" ] && [ "$(rev "$O" refs/tags/0.2.0)" = "$tg" ] && [ "$(rev "$R" master)" = "$m0" ] \
  && ok "(setup) the push went through and its answer was lost: the record says push-attempted, nothing moved here" || no "lost answer: rc=$rc $out"
out=$(REL status 0.2.0 2>&1); o2=$(REL publish 0.2.0 2>&1); rc=$?
grep -q "^tag_sign: push attempted: the atomic push of 0.2.0 was sent and its outcome is not known here" <<<"$out" && [ $rc = 1 ] && grep -q "is past an attempted push" <<<"$o2" \
  && ok "status: push attempted; publish waits for the finish" || no "status push-attempted: $out / rc=$rc $o2"
mv "$T/app.pr" "$T/closed.pr"
git -C "$R" config remote.origin.pushurl "$T/elsewhere.git"
out=$(REL finish 0.2.0 2>&1); rc=$?
git -C "$R" config --unset remote.origin.pushurl
[ "$rc" = 1 ] && finish_refusal push-recovery-destination "" && grep -q 'recorded destination' <<<"$out" && [ "$(state release-0.2.0)" = push-attempted ] \
  && [ "$(rev "$R" master)" = "$m0" ] && [ "$(rev "$R" refs/tags/0.2.0)" = "$tg" ] && [ "$(rev "$O" refs/tags/0.2.0)" = "$tg" ] \
  && ok "only the attempted destination can establish recovery" || no "changed destination: $out"
out=$(REL finish 0.2.0 2>&1); rc=$?; t3=$(tok <<<"$out")
[ $rc = 0 ] && [ "$t3" = "$t2" ] && grep -q "push: done already: .* holds master, develop and the tag at the new ids (asked just now)" <<<"$out" && [ "$(rev "$R" master)" = "$m0" ] \
  && ok "finish asks the push address first: the push is done, and the plan of what is left has the same token" || no "observe after a lost answer: rc=$rc $out"
out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" develop)" = "$ns" ] && [ "$(rev "$R" refs/tags/0.2.0)" = "$tg" ] && [ "$(rev "$R" release/0.2.0)" = none ] && [ ! -e "$(rec release-0.2.0)" ] \
  && [ "$(rev "$R" refs/qargi/pending/0.2.0/master)" = none ] && [ "$(rev "$R" refs/qargi/pending/0.2.0/second)" = none ] && [ "$(jq -r '.receipts.finish.object_id' "$rcp")" = "$tg" ] \
  && grep -q '"verb":"release:finish"' "$T/s/audit.log" && grep -q '"verb":"release:sign-tag"' "$T/s/audit.log" \
  && ok "the same plan completes: master, develop and the tag here, the branch deleted, the pending refs and the record gone, the receipt kept" || no "complete: rc=$rc $out"
mv "$T/closed.pr" "$T/app.pr"
out=$(REL finish 0.2.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "no branch release/0.2.0" <<<"$out" && [ ! -e "$(rec release-0.2.0)" ] && [ "$(rev "$R" refs/tags/0.2.0)" = "$tg" ] && ok "finish of a completed release is refused and changes nothing" || no "finish again: rc=$rc $out"
out=$(REL status 0.2.0 2>&1)
grep -qF "tag_sign: the tag 0.2.0 ($tg) verifies by its id as the owner's signed tag (owner@test.invalid, ssh-ed25519" <<<"$out" && grep -q "tag 0.2.0 has no GitHub release" <<<"$out" && grep -q "$UNPROT" <<<"$out" \
  && ok "status of the released tag: it verifies by its id as the owner's (against the unprotected signers file, it says), and its release is missing" || no "status completed: $out"
out=$(REL publish 0.2.0 2>&1); rc=$?; tp=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$tp" ] && grep -q "the tag 0.2.0 is the owner's signed tag object $tg (release.tag_sign), verified by its id just now (owner@test.invalid" <<<"$out" \
  && grep -q "the publication repository acme/app holds the same object for its tag 0.2.0 (asked just now)" <<<"$out" \
  && [ "$(PS "$tp" --json | jq -r '.lines[-1] | .label + ":" + .value')" = "tag-object:$tg" ] \
  && ok "the plan of publish names the owner's signed tag object, the same at the publication repository, and its token covers the object id" || no "publish plan: rc=$rc $out"
[ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "the plan of publish says once that the owner signers file is unprotected" || no "publish unprotected warning: $out"
out=$(REL publish 0.2.0 --plan "$tp" --approved "publish it" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "release create 0.2.0 --verify-tag" "$T/gh.log" && [ "$(jq -r '.receipts.publish.object_id' "$rcp")" = "$tg" ] && [ "$(jq -r '.receipts.publish.publication_repository' "$rcp")" = acme/app ] \
  && [ "$(jq -r '.receipts.finish.object_id' "$rcp")" = "$tg" ] && grep -q '"verb":"release:publish".*tag object '"$tg" "$T/s/audit.log" \
  && ok "the apply creates the release and records the verification in the owner receipt (receipts.publish)" || no "publish apply: rc=$rc $out"

# --- the owner retires the key that signed 0.2.0 (its line removed, then its valid-before passed): status reads the latest verification of the owner
# receipt, which records the same tag object, as `verified at T by KEY, currently unlisted`; publish still refuses the tag
sg=$T/root/qargi-home/owner_signers; cp -p "$sg" "$T/signers.kept"
ssh-keygen -q -t ed25519 -N '' -C "another key" -f "$T/keys/other" || no "(setup) another key"
printf 'owner@test.invalid namespaces="git,qargi-release-file/1" %s\n' "$(cut -d' ' -f1,2 "$T/keys/other.pub")" > "$sg"
at=$(jq -r '[.receipts[] | .verified_at] | sort | last' "$rcp"); fp=$(jq -r '.receipts.publish.key_fingerprint' "$rcp")
out=$(REL status 0.2.0 2>&1); o2=$(REL publish 0.2.0 2>&1); rc=$?
[ -n "$at" ] && [ "$at" != null ] && grep -qF "tag_sign: the tag 0.2.0 ($tg) was verified at $at by ssh-ed25519 $fp, currently unlisted (the owner receipt $rcp; now: " <<<"$out" \
  && grep -qF "[sig-key]" <<<"$out" && ! grep -q "is not the owner's signed tag" <<<"$out" && [ $rc = 1 ] && grep -q "does not verify as the owner's signed tag of 0.2.0" <<<"$o2" \
  && ok "a released tag whose key was removed: status says when and by which key the receipt verified it, currently unlisted; publish refuses it" || no "status after removal: $out / rc=$rc $o2"
printf 'owner@test.invalid namespaces="git,qargi-release-file/1",valid-before="20000101" %s\n' "$(cat "$T/keys/owner.line")" > "$sg"
out=$(REL status 0.2.0 2>&1)
grep -qF "tag_sign: the tag 0.2.0 ($tg) was verified at $at by ssh-ed25519 $fp, currently unlisted" <<<"$out" && grep -qF "[sig-expired]" <<<"$out" \
  && ok "a released tag whose key line's valid-before passed: the same, from the receipt" || no "status after valid-before: $out"
jq '.tag.object = "0000000000000000000000000000000000000000"' "$rcp" > "$T/rcp.other" && cp "$rcp" "$T/rcp.kept" && cp "$T/rcp.other" "$rcp"
out=$(REL status 0.2.0 2>&1); cp "$T/rcp.kept" "$rcp"
grep -qF "warning: tag_sign: the tag 0.2.0 ($tg) is not the owner's signed tag: " <<<"$out" && ! grep -q "currently unlisted (the owner receipt" <<<"$out" \
  && ok "a receipt that records another tag object backs nothing: status warns that the tag is not the owner's" || no "status, receipt of another object: $out"
cp -p "$T/signers.kept" "$sg"
out=$(REL status 0.2.0 2>&1)
grep -qF "tag_sign: the tag 0.2.0 ($tg) verifies by its id as the owner's signed tag" <<<"$out" && ok "(setup) the key listed again: the tag verifies" || no "status after restore: $out"

# --- a death between a record and its ref, then after the push; a foreign tag
setup commit_on develop dev-b.txt; setup REL verify 0.3.0; rstart 0.3.0 --date 2026-01-03 --allow-empty-notes; rpush 0.3.0
t=$(REL finish 0.3.0 | tok)
DIE_BEFORE="update-ref refs/qargi/pending/0.3.0/master" DIE_FLAG=$T/die-a REL finish 0.3.0 --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc != 0 ] && [ $rc != 4 ] && [ -e "$T/die-a" ] && [ "$(state release-0.3.0)" = prepared ] && [ "$(rev "$R" refs/qargi/pending/0.3.0/master)" = none ] && ok "(setup) a finish died between the record and the pending refs" || no "death before the pending ref: rc=$rc"
out=$(REL finish 0.3.0 2>&1); rc=$?; nm=$(jq -r '.refs[0].new' "$(rec release-0.3.0)"); ns=$(jq -r '.refs[1].new' "$(rec release-0.3.0)")
[ $rc = 4 ] && [ "$(rev "$R" refs/qargi/pending/0.3.0/master)" = "$nm" ] && [ "$(rev "$R" refs/qargi/pending/0.3.0/second)" = "$ns" ] && grep -q "made again at the recorded" <<<"$out" \
  && ok "the next finish makes the pending refs at the recorded ids and still awaits the signature" || no "repair of the pending refs: rc=$rc $out"
git -C "$R" tag -a 0.3.0 -m "not the owner's" "$nm"; foreign=$(rev "$R" refs/tags/0.3.0)
out=$(sign 0.3.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[tag-foreign\\]" <<<"$out" && [ "$(rev "$R" refs/tags/0.3.0)" = "$foreign" ] && [ "$(state release-0.3.0)" = prepared ] && ok "a foreign tag of the release's name refuses sign-tag and is kept" || no "foreign tag at sign-tag: rc=$rc $out"
out=$(REL finish 0.3.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[tag-foreign\\]" <<<"$out" && [ "$(rev "$R" refs/tags/0.3.0)" = "$foreign" ] && ok "and finish: refused, the foreign tag kept" || no "foreign tag at finish: rc=$rc $out"
git -C "$R" tag -d 0.3.0 >/dev/null
DIE_BEFORE="update-ref refs/tags/0.3.0" DIE_FLAG=$T/die-b sign 0.3.0 >/dev/null 2>&1; rc=$?; tg=$(jq -r '.refs[2].new' "$(rec release-0.3.0)")
[ $rc != 0 ] && [ -e "$T/die-b" ] && [ "$(state release-0.3.0)" = signed ] && [ -n "$tg" ] && [ "$(rev "$R" refs/tags/0.3.0)" = none ] && ok "(setup) sign-tag died between the record and the tag ref" || no "death before the tag ref: rc=$rc"
out=$(sign 0.3.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" refs/tags/0.3.0)" = "$tg" ] && grep -q "is made now" <<<"$out" && ok "the next sign-tag verifies the recorded object by its id and makes the tag ref" || no "repair of the tag ref: rc=$rc $out"
t=$(REL finish 0.3.0 | tok)
DIE_AFTER="push --porcelain" DIE_FLAG=$T/die-c REL finish 0.3.0 --plan "$t" --approved go >/dev/null 2>&1; rc=$?
[ $rc != 0 ] && [ -e "$T/die-c" ] && [ "$(state release-0.3.0)" = push-attempted ] && [ "$(rev "$O" refs/tags/0.3.0)" = "$tg" ] && [ "$(rev "$R" master)" != "$nm" ] && ok "(setup) a finish died after its push" || no "death after the push: rc=$rc"
w=$T/s/worktrees/app/release/0.3.0; setup git -C "$R" worktree add -q "$w" release/0.3.0; rm "$w/VERSION"   # as a removal that was cut off leaves it
out=$(REL finish 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" develop)" = "$ns" ] && [ ! -e "$(rec release-0.3.0)" ] && ok "the same plan completes it after looking at the push address" || no "complete after a death: rc=$rc $out"
grep -q "kept release/0.3.0 and its worktree $w: git did not remove it" <<<"$out" && [ "$(rev "$R" release/0.3.0)" != none ] && ok "a worktree of its branch with deleted files does not stop it, and stays" || no "torn worktree: $out"
setup git -C "$R" worktree remove --force "$w"; setup git -C "$R" branch -q -D release/0.3.0

# --- publish asks the publication repository which object its tag is (0.3.0 has an empty changelog section: the notes are a file)
PUB() { REL publish "$@" --notes-file NOTES.md; }
echo "the notes" > "$R/NOTES.md"
printf '%s\n' "$nm" > "$T/pubtag"   # the commit of 0.3.0: a lightweight tag there
out=$(PUB 0.3.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[tag-foreign\\]" <<<"$out" && grep -q "the tag 0.3.0 at the publication repository acme/app is the object $nm, not the owner's signed tag $tg" <<<"$out" && [ -z "$(tok <<<"$out")" ] \
  && ok "a tag at the publication repository that is another object (here a lightweight tag of the same commit) refuses publish (tag-foreign)" || no "foreign tag at the publication repository: rc=$rc $out"
echo absent > "$T/pubtag"; out=$(PUB 0.3.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the publication repository acme/app has no tag 0.3.0" <<<"$out" && ok "no tag at the publication repository: refused" || no "absent at the publication repository: rc=$rc $out"
echo error > "$T/pubtag"; out=$(PUB 0.3.0 2>&1); rc=$?; t=$(tok <<<"$out")
o2=$(PUB 0.3.0 --plan "$t" --approved go 2>&1); rc2=$?
[ $rc = 0 ] && [ -n "$t" ] && grep -q "could not ask the publication repository acme/app which object its tag 0.3.0 is" <<<"$out" && [ $rc2 = 1 ] && grep -q "could not ask the publication repository acme/app which object its tag 0.3.0 is (error connecting" <<<"$o2" \
  && ! grep -q "release create 0.3.0" "$T/gh.log" && ok "a question the publication repository does not answer: the plan says so and the apply refuses" || no "unchecked: rc=$rc $out / rc=$rc2 $o2"
rm -f "$T/pubtag"; t=$(PUB 0.3.0 | tok); printf '%s\n' "$nm" > "$T/swap-after-create"
out=$(PUB 0.3.0 --plan "$t" --approved go 2>&1); rc=$?; rm -f "$T/swap-after-create" "$T/pubtag"
[ $rc = 1 ] && grep -q "release create 0.3.0" "$T/gh.log" && grep -q "now gives its tag 0.3.0 as $nm, not the owner's signed tag $tg: the release may be of another tag" <<<"$out" \
  && [ -z "$(jq -r '.receipts.publish // empty' "$T/s/release/app-0.3.0.owner.json")" ] \
  && ok "a tag replaced at the publication repository while the release is created is said, and no publish receipt is written" || no "swap after create: rc=$rc $out"
rm -f "$R/NOTES.md"

# --- an uncertain push and two push addresses
setup commit_on develop dev-c.txt; setup REL verify 0.4.0; rstart 0.4.0 --date 2026-01-04 --allow-empty-notes; rpush 0.4.0
git -C "$R" remote set-url --add --push origin "$O"; git -C "$R" remote set-url --add --push origin "$T/other.git"
out=$(REL finish 0.4.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[push-dest-multiple\\]" <<<"$out" && [ -z "$(tok <<<"$out")" ] && ok "with two push addresses the plan is refused (one receiving repository)" || no "two push addresses: rc=$rc $out"
git -C "$R" config --unset-all remote.origin.pushurl
prepare 0.4.0 && sign 0.4.0 >/dev/null 2>&1 || no "(setup) prepare and sign 0.4.0"
nm=$(jq -r '.refs[0].new' "$(rec release-0.4.0)"); ns=$(jq -r '.refs[1].new' "$(rec release-0.4.0)"); tg=$(rev "$R" refs/tags/0.4.0); od=$(rev "$O" refs/heads/develop)
git -C "$R" remote set-url --add --push origin "$O"; git -C "$R" remote set-url --add --push origin "$T/other.git"
out=$(REL finish 0.4.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[push-dest-multiple\\]" <<<"$out" && [ "$(state release-0.4.0)" = signed ] && ok "a second push address added after the signature refuses the push too" || no "two push addresses after signing: rc=$rc $out"
git -C "$R" config --unset-all remote.origin.pushurl
t=$(REL finish 0.4.0 | tok); LOSE_PUSH=$T/lost2 REL finish 0.4.0 --plan "$t" --approved go >/dev/null 2>&1
git -C "$O" update-ref refs/heads/develop "$od"
out=$(REL finish 0.4.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[push-uncertain\\]" <<<"$out" && [ "$(state release-0.4.0)" = push-attempted ] && [ "$(rev "$R" refs/tags/0.4.0)" = "$tg" ] && [ "$(rev "$R" refs/qargi/pending/0.4.0/master)" = "$nm" ] \
  && [ "$(rev "$O" refs/heads/master)" = "$nm" ] && ok "a push address that holds part of the release is uncertain: refused, every ref and the record kept" || no "uncertain: rc=$rc $out"
git -C "$O" update-ref refs/heads/develop "$ns"
out=$(REL finish 0.4.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$ns" ] && [ ! -e "$(rec release-0.4.0)" ] && ok "once origin holds the three new ids the same plan completes" || no "complete after uncertain: rc=$rc $out"
git -C "$R" tag -f -a 0.4.0 -m "not the owner's" "$nm" >/dev/null; other=$(rev "$R" refs/tags/0.4.0)
out=$(REL publish 0.4.0 2>&1); rc=$?; o2=$(REL status 0.4.0 2>&1)
[ $rc = 1 ] && grep -q "refused \\[tag-foreign\\]" <<<"$out" && grep -q "the tag 0.4.0 here is the object $other, and the owner receipt of 0.4.0 .* records the signed object $tg" <<<"$out" \
  && grep -qF "warning: tag_sign: the tag 0.4.0 ($other) is not the owner's signed tag" <<<"$o2" \
  && ok "a local tag replaced by another annotated tag of the same commit: publish refuses (tag-foreign), status warns" || no "replaced local tag: rc=$rc $out / $o2"
git -C "$R" update-ref refs/tags/0.4.0 "$tg"
fi

if part requests; then
owner_tools "every case of a signed tag, its requests and its replacement" || exit $fail
# --- a stale preparation, its abandonment and a replacement PR
setup commit_on develop dev-d.txt; setup REL verify 0.5.0; rstart 0.5.0 --date 2026-01-05 --allow-empty-notes; rpush 0.5.0
prepare 0.5.0 && sign 0.5.0 >/dev/null 2>&1 || no "(setup) prepare and sign 0.5.0"
tg=$(rev "$R" refs/tags/0.5.0); nm=$(jq -r '.refs[0].new' "$(rec release-0.5.0)")
setup commit_on develop dev-e.txt
out=$(REL finish 0.5.0 2>&1); rc=$?; ts=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$ts" ] && grep -q "what it was prepared from moved:" <<<"$out" && grep -q "develop is at" <<<"$out" && grep -q "the signed tag object $tg was never pushed" <<<"$out" && [ "$(state release-0.5.0)" = signed ] \
  && ok "a second target that moved after the signature: the plan gives the preparation up and says the signed tag was never pushed" || no "stale plan: rc=$rc $out"
git -C "$R" tag -d 0.5.0 >/dev/null; git -C "$R" tag 0.5.0 "$nm"; foreign=$(rev "$R" refs/tags/0.5.0)
out=$(REL finish 0.5.0 --plan "$ts" --approved "give it up" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[tag-foreign\\]" <<<"$out" && [ "$(rev "$R" refs/tags/0.5.0)" = "$foreign" ] && [ "$(state release-0.5.0)" = signed ] && ok "a foreign tag (a lightweight one on the same commit) is never taken for the signed one, nor deleted" || no "foreign at stale: rc=$rc $out"
git -C "$R" tag -d 0.5.0 >/dev/null
out=$(REL finish 0.5.0 2>&1); ts=$(tok <<<"$out"); out=$(REL finish 0.5.0 --plan "$ts" --approved "give it up" 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "$(rec release-0.5.0)" ] && [ "$(rev "$R" refs/qargi/pending/0.5.0/master)" = none ] && [ "$(rev "$R" refs/tags/0.5.0)" = none ] && [ "$(rev "$O" refs/tags/0.5.0)" = none ] \
  && grep -q '"verb":"release:finish-drop"' "$T/s/audit.log" && ok "the plan applied removes the pending refs and the record by exact id; nothing reached origin" || no "stale drop: rc=$rc $out"
setup REL verify 0.5.0; rpush 0.5.0
prepare 0.5.0 && sign 0.5.0 >/dev/null 2>&1 || no "(setup) sign before replacing the PR"
before=$(rev "$R" master); branch=$(rev "$R" release/0.5.0); second=$(rev "$R" develop)
old=$(REL finish 0.5.0 | tok)
export PR_TEST_NUM=9
out=$(REL finish 0.5.0 --plan "$old" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'plan-stale' <<<"$out" && [ "$(state release-0.5.0)" = signed ] \
  && [ "$(rev "$O" refs/tags/0.5.0)" = none ] && ok "replacement invalidates signed approval" || no "replacement: $out"
out=$(REL finish 0.5.0 2>&1); drop=$(tok <<<"$out")
[ -n "$drop" ] && [ "$drop" != "$old" ] && grep -q 'identity changed since preparation.*#1 to .*#9' <<<"$out" \
  && ok "abandonment names the replacement" || no "drop plan: $out"
out=$(PR_TEST_NUM=10 REL finish 0.5.0 --plan "$drop" --approved drop 2>&1); rc=$?
[ "$rc" = 1 ] && [ "$(state release-0.5.0)" = signed ] && ok "drop binds the replacement" || no "changed again: $out"
out=$(REL finish 0.5.0 --plan "$drop" --approved drop 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(state release-0.5.0)" = none ] && [ "$(rev "$R" refs/tags/0.5.0)" = none ] \
  && [ "$(rev "$R" refs/qargi/pending/0.5.0/master)" = none ] && [ "$(rev "$R" refs/qargi/pending/0.5.0/second)" = none ] \
  && [ "$(rev "$R" master)" = "$before" ] && [ "$(rev "$R" develop)" = "$second" ] && [ "$(rev "$R" release/0.5.0)" = "$branch" ] \
  && [ "$(rev "$O" refs/tags/0.5.0)" = none ] && ok "abandon only the stale preparation" || no "drop: $out"
prepare 0.5.0 --ignore-checks "manual signed review" && sign 0.5.0 >/dev/null 2>&1 || no "(setup) prepare and sign again"
fresh=$(REL finish 0.5.0 | tok)
: > "$T/fail-next"
out=$(REL finish 0.5.0 --plan "$fresh" --approved go 2>&1); rc=$?
[ "$rc" = 1 ] && finish_refusal release-pr-checks "phase=final checks=failing" && [ "$(rev "$O" refs/tags/0.5.0)" = none ] && [ "$(state release-0.5.0)" = signed ] \
  && ok "words recorded while the checks passed do not cover a check that fails at the final confirmation of the signed push" || no "0.5.0 late failure: rc=$rc $out"
out=$(REL finish 0.5.0 2>&1); rc=$?
[ "$rc" = 1 ] && finish_refusal release-pr-checks "phase=resume checks=failing" && [ -z "$(tok <<<"$out")" ] && [ "$(state release-0.5.0)" = signed ] \
  && ok "nor at the resume, and the signed tag is kept" || no "0.5.0 resume on a failure: rc=$rc $out"
rm -f "$T/checks-fail"
out=$(REL finish 0.5.0 --plan "$fresh" --approved go 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(rev "$O" "refs/tags/0.5.0^{commit}")" = "$(rev "$R" master)" ] && ! grep -q "manual signed review" "$T/s/audit.log" \
  && ok "prepared and signed again, the release goes out once its checks pass, and the unused words are not recorded" || no "0.5.0 again: $out"
unset PR_TEST_NUM

# --- under the approved cut: the preparation runs under it, the push of the signed tag does not
setup commit_on develop dev-f.txt; setup REL verify 0.6.0
cp "$T/c/projects/app.json" "$T/app.pre"; jq '.owner.signing = "request"' "$T/app.pre" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"
out=$(REL plan 0.6.0 --date 2026-01-06 --allow-empty-notes 2>&1); cp "$T/app.pre" "$T/c/projects/app.json"
grep -q "the owner then signs the tag on their signing machine (qargi release sign-tag 0.6.0 --request, then --signature FILE), and the push of the signed tag" <<<"$out" && ! grep -q -- "--key" <<<"$out" \
  && ok "the plan of the cut names only --request then --signature FILE with owner.signing request" || no "cut plan hint under request: $out"
out=$(REL plan 0.6.0 --date 2026-01-06 --allow-empty-notes 2>&1); ct=$(tok <<<"$out")
grep -q "release.tag_sign: the cut's approval covers finish up to its preparation" <<<"$out" && ok "the plan of the cut says it covers the preparation, not the push of the signed tag" || no "cut plan: $out"
setup REL plan 0.6.0 --date 2026-01-06 --allow-empty-notes --plan "$ct" --approved "ship it"
out=$(REL plan 0.6.0 2>&1) && grep -qF "next in the cut $ct: qargi release start 0.6.0 --plan $ct" <<<"$out" &&
  ok "reopening the cut still offers start" || no "reopen before start: $out"
setup REL start 0.6.0 --plan "$ct"
out=$(REL plan 0.6.0 2>&1) && grep -qF "next in the cut $ct: qargi release push 0.6.0 --plan $ct" <<<"$out" &&
  ok "reopening the cut still offers push" || no "reopen before push: $out"
out=$(PR_TEST_REF_RC=1 REL push 0.6.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 1 ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q 'pushed release/0.6.0, but could not confirm' <<<"$out" &&
  grep -q 'no pull request was created' <<<"$out" && ! grep -q 'pr create .*--head release/0.6.0 ' "$T/gh.log" &&
  [ "$(rev "$O" refs/heads/release/0.6.0)" = "$(rev "$R" release/0.6.0)" ] &&
  jq -e '.done.push == null' "$T/s/release/app-0.6.0.cut.json" >/dev/null &&
  ok "failed hosted ref lookup leaves the cut push incomplete" || no "cut ref: rc=$rc $out"
out=$(REL push 0.6.0 --plan "$ct" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -qxF "next in the cut $ct: qargi release finish 0.6.0 --plan $ct" <<<"$out" &&
  ok "push under the cut offers finish on the approved target" || no "cut push: rc=$rc $out"
reopen_finish() {
  local report
  report=$(REL plan 0.6.0 2>&1) && grep -qxF '  finish: pending' <<<"$report" &&
    grep -qF 'qargi release status 0.6.0' <<<"$report" && ! grep -Eq 'next in the cut|--plan' <<<"$report" &&
    ok "reopening the cut points to status for $1" || no "reopen for $1: $report"
}
PR_TEST_NUM=9 reopen_finish "a replacement PR"
out=$(PR_TEST_NUM=9 REL status 0.6.0 2>&1); rc=$?
o2=$(QARGI_GH=false REL status 0.6.0 2>&1); rc2=$?
[ "$rc" = 0 ] && [ "$rc2" = 0 ] && grep -q '^pull request scope: .* #9$' <<<"$out" &&
  grep -q 'pull request recorded by the cut.*separate finish plan' <<<"$out" &&
  grep -q 'pull request recorded by the cut.*separate finish plan' <<<"$o2" &&
  ! grep -Eq 'next in the cut|--plan' <<<"$out$o2" &&
  ok "a replacement or unavailable PR withholds the cut token before preparation" || no "cut status: $out / $o2"
out=$(REL status 0.6.0 2>&1)
grep -qF "next in the cut $ct: qargi release finish 0.6.0 --plan $ct" <<<"$out" &&
  ok "the original PR still permits the cut's finish instruction" || no "original cut status: $out"
out=$(PR_TEST_NUM=9 REL finish 0.6.0 --plan "$ct" 2>&1); rc=$?
[ $rc = 1 ] && grep -q '"code":"cut-not-covering"' <<<"$out" && grep -q "pull request identity differs" <<<"$out" && [ "$(state release-0.6.0)" = none ] \
  && ok "the cut binds finish to the PR recorded by push" || no "cut PR changed: rc=$rc $out"
# A separately approved push can record a matching PR at a different target.
jq '.repo.url = "https://github.com/acme/other"' "$T/app.pre" > "$T/c/projects/app.json"
out=$(apply_plan push 0.6.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q 'separate finish plan' <<<"$out" && ! grep -Eq 'next in the cut|--plan' <<<"$out" &&
  ok "a separate push to another target withholds the cut token" || no "retargeted push: rc=$rc $out"
scope="github.com/acme/other master release/0.6.0 $(rev "$R" release/0.6.0) #1"
out=$(REL status 0.6.0 2>&1) &&
  jq -e --arg scope "$scope" '.pr_target == "github.com/acme/app master release/0.6.0" and
    .done.push.via == "own" and .done.push.pr_scope == $scope' "$T/s/release/app-0.6.0.cut.json" >/dev/null &&
  grep -qxF "pull request scope: $scope" <<<"$out" && grep -q 'pull request checks of release/0.6.0: all passed' <<<"$out" &&
  grep -q 'separate finish plan' <<<"$out" && ! grep -Eq 'next in the cut|--plan' <<<"$out" &&
  ok "matching the latest push alone cannot authorize a cut retry at another target" || no "changed cut target: $out"
reopen_finish "a different target"
cp "$T/app.pre" "$T/c/projects/app.json"
out=$(apply_plan push 0.6.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -qxF "next in the cut $ct: qargi release finish 0.6.0 --plan $ct" <<<"$out" &&
  ok "a separate push back to the approved target offers finish" || no "restored push: rc=$rc $out"
out=$(REL status 0.6.0 2>&1) && grep -qF "next in the cut $ct: qargi release finish 0.6.0 --plan $ct" <<<"$out" &&
  ok "a separate push to the approved target restores the finish instruction" || no "restored cut target: $out"
cp "$T/c/projects/app.json" "$T/app.pre"; jq '.owner.signing = "request"' "$T/app.pre" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"
out=$(REL finish 0.6.0 2>&1); cp "$T/app.pre" "$T/c/projects/app.json"; out2=$(REL finish 0.6.0 2>&1)
grep -q "the owner signs the tag on their signing machine (qargi release sign-tag 0.6.0 --request, then --signature FILE), and finish then shows the plan of the push" <<<"$out" && ! grep -q -- "--key" <<<"$out" \
  && grep -q "the owner signs the tag at their own terminal (qargi release sign-tag 0.6.0 --key FILE), and finish then shows the plan of the push" <<<"$out2" \
  && ok "the plan of finish names only --request then --signature FILE with owner.signing request, and --key FILE without it" || no "finish plan hint: $out / $out2"
out=$(REL finish 0.6.0 --plan "$ct" 2>&1); rc=$?
[ $rc = 4 ] && [ "$(state release-0.6.0)" = prepared ] && ok "finish under the cut prepares (exit 4)" || no "finish under the cut: rc=$rc $out"
reopen_finish "a prepared tag"
git -C "$R" remote rename origin saved
unconfirmed_status 0.6.0 prepared "origin missing under the cut"
git -C "$R" remote rename saved origin
out=$(PR_TEST_NUM=9 REL status 0.6.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q 'identity changed since preparation' <<<"$out" &&
  grep -q 'tag_sign: prepared.*qargi release finish 0.6.0.*separate plan to abandon' <<<"$out" &&
  ! grep -Eq "awaits the owner's signature|sign-tag|next in the cut|--plan" <<<"$out" &&
  ok "status offers only a separate abandonment plan for a replaced PR under the cut" || no "prepared status: $out"
branch_moves 0.6.0 prepared
sign 0.6.0 >/dev/null 2>&1
git -C "$R" branch -m release/0.6.0 saved
unconfirmed_status 0.6.0 signed "branch missing under the cut"
git -C "$R" branch -m saved release/0.6.0
branch_moves 0.6.0 signed
out=$(REL status 0.6.0 2>&1)
grep -q 'plan of the push' <<<"$out" && ! grep -Eq 'next in the cut|--plan' <<<"$out" &&
  ok "a signed push needs its own plan even on the original PR" || no "signed cut status: $out"
reopen_finish "a signed tag"
out=$(PR_TEST_NUM=9 REL status 0.6.0 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q 'tag_sign: signed.*qargi release finish 0.6.0.*separate plan to abandon' <<<"$out" &&
  ! grep -Eq 'plan of the push|next in the cut|--plan' <<<"$out" &&
  ok "status withholds signed push and cut retries after replacement" || no "signed status: $out"
out=$(REL finish 0.6.0 --plan "$ct" 2>&1); rc=$?
[ $rc = 1 ] && grep -q '"code":"cut-not-covering"' <<<"$out" && [ "$(rev "$O" refs/tags/0.6.0)" = none ] && [ "$(state release-0.6.0)" = signed ] && ok "the cut's token is refused for the push of the signed tag (cut-not-covering)" || no "cut token for the push: rc=$rc $out"
resume 0.6.0 >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(rev "$O" "refs/tags/0.6.0^{commit}")" = "$(rev "$R" master)" ] && [ "$(jq -r '.done.finish != null' "$T/s/release/app-0.6.0.cut.json")" = true ] && ok "its own plan and the owner's words push it, and the cut records finish" || no "push after the cut: rc=$rc"
out=$(REL plan 0.6.0 2>&1) && grep -qF "the cut $ct of 0.6.0 is complete" <<<"$out" &&
  ok "reopening the finished cut still reports completion" || no "reopen after finish: $out"
fi

if part recovery; then
# --- a hotfix (into develop: no release is open). It removes the project's one workflow, so no checks are reported and there are none to read: the owner's words
# and the local pass release it, at the preparation and at the resume, as long as the checks are in the state the words were given for
setup REL verify 0.6.1; rstart 0.6.1 --hotfix --date 2026-01-07 --allow-empty-notes
w=$(mktemp -d "$T/w.XXXXXX") || exit 1
setup git -C "$R" worktree add -q "$w" hotfix/0.6.1
echo fix > "$w/fix.txt"; git -C "$w" rm -q -r .github
awk 'index($0, "## [0.6.1]") == 1 { print; print ""; print "- the fix"; next } { print }' "$w/CHANGELOG.md" > "$w/CL.new" && mv "$w/CL.new" "$w/CHANGELOG.md"
git -C "$w" add -A; git -C "$w" commit -q -m fix; git -C "$R" worktree remove --force "$w"
rpush 0.6.1 --hotfix; setup REL verify 0.6.1 --hotfix
export PR_TEST_CHECKS="1 no checks reported on the 'hotfix/0.6.1' branch"
h=$(rev "$R" hotfix/0.6.1); words="this project has no CI any more"; gone="warning: master has the workflow .github/workflows/ci.yml, and the released head ${h:0:12} does not"
why="noci: no workflow under .github/workflows/ at the released head; the released head lacks workflow files that master has: .github/workflows/ci.yml"
out=$(REL finish 0.6.1 --hotfix 2>&1); rc=$?
[ $rc = 1 ] && finish_refusal release-pr-checks "phase=plan checks=noci" && grep -qxF "$gone" <<<"$out" && grep -qF 'release verify 0.6.1 --hotfix), and your own words at a new plan' <<<"$out" && ! grep -q "Make them readable" <<<"$out" \
  && ok "a hotfix that removes the last workflow refuses without words, names the file and does not ask to make checks readable" || no "hotfix without words: rc=$rc $out"
out=$(REL finish 0.6.1 --hotfix --ignore-checks "$words" 2>&1); t=$(tok <<<"$out")
grep -qxF "$gone" <<<"$out" && [ "$(PS "$t" --json | jq -r '.lines[-1] | .label + "=" + .value')" = "checks=$why" ] && ok "the plan with words names it too, and its token binds a reason that says so" || no "hotfix plan with words: $out $(PS "$t" --json)"
out=$(REL finish 0.6.1 --hotfix --ignore-checks "$words" --plan "$t" --approved "prepare it" 2>&1); rc=$?
[ $rc = 4 ] && [ "$(state hotfix-0.6.1)" = prepared ] && grep -F "cannot be read at final confirmation ($why)" <<<"$out" | grep -qF "$words" && [ "$(grep -cxF "$gone" <<<"$out")" = 3 ] \
  && ok "a hotfix prepares under the same machine, and the apply and the final confirmation name the removed workflow" || no "hotfix prepare: rc=$rc $out"
unconfirmed_status 0.6.1 prepared "hotfix inspected without --hotfix"
out=$(REL status 0.6.1 --hotfix 2>&1)
grep -q 'sign-tag 0.6.1 --hotfix' <<<"$out" && ok "status confirms the hotfix with --hotfix" || no "hotfix status: $out"
out=$(sign 0.6.1 --hotfix 2>&1); rc=$?
[ $rc = 0 ] && [ "$(state hotfix-0.6.1)" = signed ] && ok "sign-tag --hotfix signs it" || no "hotfix sign: rc=$rc $out"
t=$(REL finish 0.6.1 --hotfix 2>/dev/null | tok)
out=$(PR_TEST_CHECKS="124 no answer" REL finish 0.6.1 --hotfix 2>&1); rc=$?
out2=$(PR_TEST_CHECKS="124 no answer" REL finish 0.6.1 --hotfix --plan "$t" --approved "push it" 2>&1); rc2=$?
[ -n "$t" ] && [ $rc = 1 ] && [ $rc2 = 1 ] && [ -z "$(tok <<<"$out")" ] && grep -qF "do not cover this one (unreadable: no valid check results (gh pr checks exit 124)" <<<"$out" && ! grep -qF "$words" <<<"$out$out2" \
  && [ "$(state hotfix-0.6.1)" = signed ] && [ "$(rev "$O" refs/tags/0.6.1)" = none ] && ok "checks that cannot be read for another reason refuse the signed push, with its token too, and the preparation is kept" || no "resume, another state: rc=$rc $out / rc=$rc2 $out2"
out=$(REL finish 0.6.1 --hotfix --plan "$t" --approved "push it" 2>&1); rc=$?
[ "$(grep -cxF "$gone" <<<"$out")" = 2 ] && grep -qF "($why); ignored on the words recorded at the preparation: $words" <<<"$out" \
  && grep -F '"verb":"release:finish"' "$T/s/audit.log" | grep -F "checks ignored: $words" | grep -qF "(reason: $why; whole suite passed at $h)" \
  && ok "in the same state the signed push goes on, names the removed workflow, and the audit line has the words, the reason and the local pass" || no "resume, same state: rc=$rc $out $(tail -2 "$T/s/audit.log")"
unset PR_TEST_CHECKS
[ $rc = 0 ] && [ "$(rev "$O" "refs/tags/0.6.1^{commit}")" = "$(rev "$R" master)" ] && [ "$(rev "$R" develop^2)" = "$(rev "$R" master)" ] && [ ! -e "$(rec hotfix-0.6.1)" ] && ok "and finish --hotfix pushes it; develop takes the tagged master commit" || no "hotfix push: rc=$rc $out"
# The next hotfix has no workflow either, and another CI service reports its checks. The recorded words hold at the resume while every one of them passed.
setup REL verify 0.6.2; rstart 0.6.2 --hotfix --date 2026-01-07 --allow-empty-notes
w=$(mktemp -d "$T/w.XXXXXX") || exit 1
setup git -C "$R" worktree add -q "$w" hotfix/0.6.2
awk 'index($0, "## [0.6.2]") == 1 { print; print ""; print "- the next fix"; next } { print }' "$w/CHANGELOG.md" > "$w/CL.new" && mv "$w/CL.new" "$w/CHANGELOG.md"
git -C "$w" commit -q -am "the next fix"; git -C "$R" worktree remove --force "$w"
rpush 0.6.2 --hotfix; setup REL verify 0.6.2 --hotfix
export PR_TEST_RUN=none PR_TEST_CHECKS='0 [{"name":"ci/outside","bucket":"pass"}]'
h=$(rev "$R" hotfix/0.6.2); words="green on the other service"; why="outside: every reported check passed, and no workflow under .github/workflows/ at the released head can prove them"
t=$(REL finish 0.6.2 --hotfix --ignore-checks "$words" 2>/dev/null | tok)
out=$(REL finish 0.6.2 --hotfix --ignore-checks "$words" --plan "$t" --approved "prepare it" 2>&1); rc=$?
[ -n "$t" ] && [ $rc = 4 ] && [ "$(state hotfix-0.6.2)" = prepared ] && [ "$(jq -r .ctx.checks_for "$(rec hotfix-0.6.2)")" = "$why" ] && ok "passed checks of another service: the preparation records the state its words were given for" || no "outside prepare: rc=$rc $out"
setup sign 0.6.2 --hotfix
t=$(REL finish 0.6.2 --hotfix 2>/dev/null | tok)
while IFS='|' read -r code bucket want; do
  out=$(PR_TEST_CHECKS="$code [{\"name\":\"ci/outside\",\"bucket\":\"pass\"},{\"name\":\"ci/late\",\"bucket\":\"$bucket\"}]" REL finish 0.6.2 --hotfix --plan "$t" --approved "push it" 2>&1); rc=$?
  [ -n "$t" ] && [ $rc = 1 ] && finish_refusal release-pr-checks "phase=resume checks=$want" && ! grep -qF "$words" <<<"$out" && [ "$(state hotfix-0.6.2)" = signed ] && [ "$(rev "$O" refs/tags/0.6.2)" = none ] \
    && ok "the signed push refuses an outside check that is now $bucket" || no "outside resume $bucket: rc=$rc $out"
done <<'LATE'
1|fail|failing
8|pending|pending
1|cancel|failing
0|skipping|rejected
0|unheard-of|rejected
LATE
for late in 'FAILURE failing' 'IN_PROGRESS pending'; do
  echo "0 SUCCESS ${late% *}" > "$T/pr.combined"
  out=$(REL finish 0.6.2 --hotfix --plan "$t" --approved "push it" 2>&1); rc=$?; rm "$T/pr.combined"
  [ $rc = 1 ] && finish_refusal release-pr-checks "phase=resume checks=${late#* }" && [ "$(state hotfix-0.6.2)" = signed ] && [ "$(rev "$O" refs/tags/0.6.2)" = none ] \
    && ok "the signed push refuses a check that gh leaves out for another of its name (${late% *})" || no "outside resume, hidden $late: rc=$rc $out"
done
out=$(REL finish 0.6.2 --hotfix --plan "$t" --approved "push it" 2>&1); rc=$?
unset PR_TEST_RUN PR_TEST_CHECKS
[ $rc = 0 ] && [ "$(rev "$O" "refs/tags/0.6.2^{commit}")" = "$(rev "$R" master)" ] && grep -qF "($why); ignored on the words recorded at the preparation: $words" <<<"$out" \
  && grep -F '"verb":"release:finish"' "$T/s/audit.log" | grep -F "checks ignored: $words" | grep -qF "(reason: $why; whole suite passed at $h)" \
  && ok "and goes on while every outside check passed, with the words, the reason and the local pass in the audit line" || no "outside resume: rc=$rc $out $(tail -2 "$T/s/audit.log")"
fi

if part requests; then
# --- signed on the owner's signing machine, from a request: --request writes the payload and the request file and moves nothing; the owner signs the payload
# file alone with ssh-keygen -Y sign, in another directory, with no qargi code; --signature takes that signature in and makes the same signed transition as --key
LAPTOP=$T/laptop; mkdir -p "$LAPTOP"
lsign() { # FILE [NAME] -> the path of the .sig the laptop made: a copy of FILE (as NAME) signed there with the owner's test key, as a person runs it (no agent)
  local f=$LAPTOP/${2:-$(basename "$1")}; cp "$1" "$f"; rm -f "$f.sig"
  env -i PATH=/usr/bin:/bin HOME="$LAPTOP" LANG=C ssh-keygen -q -Y sign -f "$T/keys/owner.plain" -n git "$f" >/dev/null 2>&1 && printf '%s\n' "$f.sig"
}
snap() { # VERSION -> every ref here and at origin, HEAD, and the record of the finish without its request
  git -C "$R" for-each-ref --format='%(refname) %(objectname)'; git -C "$O" for-each-ref --format='%(refname) %(objectname)'; git -C "$R" rev-parse HEAD
  jq -S 'del(.request)' "$(rec "release-$1")"
}
SIG() { REL sign-tag "$1" --signature "$2"; }
nosign() { [ "$(state release-0.6.5)" = prepared ] && [ "$(rev "$R" refs/tags/0.6.5)" = none ] && [ "$(rev "$O" refs/tags/0.6.5)" = none ] && [ "$(rev "$R" master)" = "$m0" ]; }
setup commit_on develop dev-r.txt; setup REL verify 0.6.5; rstart 0.6.5 --date 2026-01-07 --allow-empty-notes; rpush 0.6.5; setup prepare 0.6.5
RD=$T/s/sign-requests/app-0.6.5-tag; PF=$RD/app-0.6.5.tag
# A signature request must stay with the PR that was prepared.
REL sign-tag 0.6.5 --request >/dev/null 2>&1 && pending_sig=$(lsign "$PF") || no "(setup) outstanding request"
before=$(snap 0.6.5)
cp "$(rec release-0.6.5)" "$T/request.record"; cp "$PF.request" "$T/request.kept"
git -C "$R" remote rename origin saved
unconfirmed_status 0.6.5 prepared "origin missing with an open request"
git -C "$R" remote rename saved origin
git -C "$R" branch -m release/0.6.5 saved
unconfirmed_status 0.6.5 prepared "branch missing with an open request"
git -C "$R" branch -m saved release/0.6.5
out=$(PR_TEST_NUM=9 REL status 0.6.5 2>&1); rc=$?
o2=$(QARGI_GH=false REL status 0.6.5 2>&1); rc2=$?
[ "$rc" = 0 ] && [ "$rc2" = 0 ] && grep -q 'separate plan to abandon' <<<"$out" &&
  grep -q 'preparation is kept' <<<"$o2" && ! grep -q 'abandon' <<<"$o2" &&
  ! grep -Eq 'sign-tag|--signature|--request|--key' <<<"$out$o2" &&
  ok "status suppresses stale signing instructions and an outage offers no abandonment" || no "request status: $out / $o2"
out=$(PR_TEST_NUM=9 SIG 0.6.5 "$pending_sig" 2>&1); rc=$?
o2=$(PR_TEST_NUM=9 REL sign-tag 0.6.5 --request --renew 2>&1); rc2=$?
o3=$(PR_TEST_NUM=9 sign 0.6.5 2>&1); rc3=$?
[ "$rc" = 1 ] && [ "$rc2" = 1 ] && [ "$rc3" = 1 ] && grep -Fq '[sign-request-stale]' <<<"$out" &&
  [ "$(grep -c 'identity changed since preparation.*#1 to .*#9' <<<"$out$o2$o3")" = 3 ] &&
  [ "$(snap 0.6.5)" = "$before" ] && cmp -s "$PF.request" "$T/request.kept" && cmp -s "$(rec release-0.6.5)" "$T/request.record" &&
  ok "a replacement stops signature acceptance, request renewal and key signing" || no "replacement: $out / $o2 / $o3"
out=$(PR_TEST_NUM=9 REL finish 0.6.5 2>&1); drop=$(tok <<<"$out")
out=$(QARGI_GH=false REL finish 0.6.5 --plan "$drop" --approved drop 2>&1); rc=$?
[ -n "$drop" ] && [ "$rc" = 1 ] && ! grep -q '^qargi-refusal/1 ' <<<"$out" && grep -q 'cannot confirm the prepared pull request identity' <<<"$out" &&
  cmp -s "$PF.request" "$T/request.kept" && cmp -s "$(rec release-0.6.5)" "$T/request.record" &&
  ok "an outage cannot consume the abandonment plan or request" || no "outage: $out"
out=$(PR_TEST_NUM=9 REL finish 0.6.5 --plan "$drop" --approved drop 2>&1); rc=$?
[ "$rc" = 0 ] && [ ! -e "$RD" ] && [ ! -e "$(rec release-0.6.5)" ] &&
  [ "$(rev "$R" refs/qargi/pending/0.6.5/master)" = none ] && [ "$(rev "$R" refs/qargi/pending/0.6.5/second)" = none ] &&
  [ "$(rev "$R" refs/tags/0.6.5)" = none ] && [ "$(rev "$O" refs/tags/0.6.5)" = none ] &&
  ok "approved abandonment removes the outstanding request and pending refs" || no "abandon: $out"
prepare 0.6.5 || no "(setup) prepare 0.6.5 again"
m0=$(rev "$R" master); h=$(rev "$R" release/0.6.5); nm=$(jq -r '.refs[0].new' "$(rec release-0.6.5)"); ns=$(jq -r '.refs[1].new' "$(rec release-0.6.5)")
out=$(REL sign-tag 0.6.5 --key "$T/keys/owner" --request 2>&1); rc=$?; o2=$(REL sign-tag 0.6.5 --request --signature "$T/x.sig" 2>&1); rc2=$?
o3=$(REL sign-tag 0.6.5 --renew 2>&1); rc3=$?; o4=$(REL finish 0.6.5 --request 2>&1); rc4=$?
[ $rc = 2 ] && [ $rc2 = 2 ] && grep -q "exclude each other" <<<"$out$o2" && [ $rc3 = 2 ] && grep -q -- "--renew belongs to --request" <<<"$o3" && [ $rc4 = 2 ] && grep -q "belong to release sign-tag" <<<"$o4" \
  && nosign && [ "$(jq -r '.request // "none"' "$(rec release-0.6.5)")" = none ] && ok "--key, --request and --signature exclude each other, --renew needs --request, and they belong to sign-tag (exit 2)" || no "usage: $rc $rc2 $rc3 $rc4 $out $o2 $o3 $o4"
printf 'not a signature\n' > "$T/x.sig"; out=$(SIG 0.6.5 "$T/x.sig" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[sign-request-none\\]" <<<"$out" && nosign && ok "--signature with no request: sign-request-none, nothing signed" || no "no request: rc=$rc $out"
before=$(snap 0.6.5)
out=$(REL sign-tag 0.6.5 --request 2>&1); rc=$?; psha=$(jq -r '.request.payload_sha256' "$(rec release-0.6.5)"); tagger=$(jq -r '.request.tagger' "$(rec release-0.6.5)")
[ $rc = 0 ] && [ "$(snap 0.6.5)" = "$before" ] && nosign && [ -f "$PF" ] && [ "$(stat -c %a "$RD")" = 700 ] && [ "$(stat -c %a "$PF")" = 600 ] && [ "$(stat -c %a "$PF.request")" = 600 ] \
  && [ "$(sha256sum < "$PF" | cut -c1-64)" = "$psha" ] && [ "$(cat "$PF")" = "$(printf 'object %s\ntype commit\ntag 0.6.5\ntagger %s\n\n0.6.5' "$nm" "$tagger")" ] && [ "$(tail -c1 "$PF" | od -An -c | tr -d ' ')" = '\n' ] \
  && grep -q "^the signature request of the tag 0.6.5 of app is written: $RD$" <<<"$out" && grep -q "payload .* sha256 $psha" <<<"$out" && grep -q "^    target $nm (the master merge commit)$" <<<"$out" \
  && grep -q "next: qargi release sign-tag 0.6.5 --signature FILE" <<<"$out" && [ "$(jq -r '.request.dir + " " + .request.kind + " " + .state' "$(rec release-0.6.5)")" = "$RD release-tag prepared" ] \
  && ok "--request writes the payload (the tag object without its signature) and the request in a directory of mode 0700, records them, and moves no ref: every ref and the record compared" || no "request: rc=$rc $out"
[ "$(cut -d' ' -f1 "$PF.request" | paste -sd' ')" = "qargi-sign-request/1 kind project release-kind version namespace principal application requires payload-file payload-sha256 object-format target target-commit master-before release-branch release-head second-branch second-before second-merge push-to created expires" ] \
  && grep -qx "kind release-tag" "$PF.request" && grep -qx "principal owner@test.invalid" "$PF.request" && grep -qx "payload-sha256 $psha" "$PF.request" && grep -qx "target $nm" "$PF.request" \
  && grep -qx "master-before $m0" "$PF.request" && grep -qx "release-head $h" "$PF.request" && grep -qx "second-merge $ns" "$PF.request" && grep -qx "push-to $O" "$PF.request" \
  && [ "$(awk '$1 == "target-commit" {print $2}' "$PF.request" | base64 -d | git hash-object -t commit --stdin)" = "$nm" ] \
  && ok "the request file: every line in its order, the merge commit's raw bytes that hash to the target, the parents and the push address" || no "request file: $(cat "$PF.request")"
# the request as the owner's checker reads it (bin/qargi-sign-check, as the owner runs it with the remote's URL): the project, the release branch of the
# version, the tagger and every other line are within its rules, and the commit is the mechanical merge of the remote's master and release head
out=$("$PYREAL" -I "$TOOL/bin/qargi-sign-check" check "$RD" --remote "$O" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^PASS: payload sha256 $psha" <<<"$out" && grep -q "identical to the release head of release/0.6.5 (the tree the pull request's checks ran on)" <<<"$out" \
  && ok "bin/qargi-sign-check passes the request --request wrote, against the origin" || no "the checker on the request: rc=$rc $out"
cp "$PF" "$T/pf.1"; cp "$PF.request" "$T/pfr.1"
# the record's project names the payload file: one that is not a project name as the checker reads it is refused before any file is written
cp "$(rec release-0.6.5)" "$T/rec.proj"
for bad in ../app app/x -app; do
  jq --arg p "$bad" '.project = $p' "$T/rec.proj" > "$(rec release-0.6.5)"
  out=$(REL sign-tag 0.6.5 --request --renew 2>&1); rc=$?; cp "$T/rec.proj" "$(rec release-0.6.5)"
  [ $rc = 1 ] && grep -q "holds the project '$bad', which is not a project name" <<<"$out" && [ ! -e "$T/s/sign-requests/app-0.6.5.tag" ] \
    && [ -z "$(find "$T/s/sign-requests" -name '*0.6.5.tag*' ! -path "$RD/*")" ] && cmp -s "$PF" "$T/pf.1" && cmp -s "$PF.request" "$T/pfr.1" \
    && ok "a record whose project is $bad: --request is refused, and no payload file is named after it" || no "record project $bad: rc=$rc $out"
done
out=$(REL sign-tag 0.6.5 --request 2>&1); rc=$?
[ $rc = 0 ] && cmp -s "$PF" "$T/pf.1" && cmp -s "$PF.request" "$T/pfr.1" && [ "$(jq -r '.request.tagger' "$(rec release-0.6.5)")" = "$tagger" ] && grep -q "is open already, shown again as it was written" <<<"$out" && [ "$(snap 0.6.5)" = "$before" ] \
  && ok "--request again gives the identical bytes (the tagger read once) and moves nothing" || no "request twice: rc=$rc $out"
out=$(REL status 0.6.5 2>&1)
grep -q "^tag_sign: prepared; a signature request is open (payload sha256 $psha, expires 20.*): $RD" <<<"$out" && ok "status: prepared, and the request is open" || no "status with a request: $out"
# a signature that lacks the PIN flag (an sk key forged with touch only) is refused from its own bytes
FORGE=$TOOL/tests/conformance/check-record/skforge.py; sg=$T/root/qargi-home/owner_signers; cp -p "$sg" "$T/signers.r"
printf 'owner@test.invalid namespaces="git" %s\n' "$("$PYREAL" -I "$FORGE" pub sk-ed25519 ssh:app-owner)" >> "$sg"
"$PYREAL" -I "$FORGE" sign sk-ed25519 ssh:app-owner git 0x01 9 < "$PF" > "$T/touch-only.sig"
out=$(SIG 0.6.5 "$T/touch-only.sig" 2>&1); rc=$?; cp -p "$T/signers.r" "$sg"
[ $rc = 1 ] && grep -q "refused \\[sig-flags\\]" <<<"$out" && nosign && ok "an sk signature of the request with touch and no PIN: sig-flags, nothing signed" || no "sig-flags: rc=$rc $out"
# the record altered, the request expired
cp "$(rec release-0.6.5)" "$T/rec.kept"; old=$(lsign "$PF")
jq --arg t "${tagger% * *} 1 +0000" '.request.tagger = $t' "$T/rec.kept" > "$(rec release-0.6.5)"
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?; cp "$T/rec.kept" "$(rec release-0.6.5)"
[ $rc = 1 ] && grep -q "refused \\[sign-request-mismatch\\]" <<<"$out" && nosign && ok "a record whose tagger was altered after the request: sign-request-mismatch, the good signature not used" || no "mismatch: rc=$rc $out"
# the tagger time the owner signs bounds the signature's age, whatever the record's expiry says: a tagger time 73 hours old, with the record's payload
# digest made to match it and its expiry still ahead, is refused before the signature is looked at
t73="${tagger% * *} $(( $(date +%s) - 73 * 3600 )) +0000"; s73=$(printf 'object %s\ntype commit\ntag 0.6.5\ntagger %s\n\n0.6.5\n' "$nm" "$t73" | sha256sum | cut -c1-64)
jq --arg t "$t73" --arg s "$s73" '.request.tagger = $t | .request.payload_sha256 = $s' "$T/rec.kept" > "$(rec release-0.6.5)"
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?; cp "$T/rec.kept" "$(rec release-0.6.5)"
[ $rc = 1 ] && grep -q "refused \\[sign-request-expired\\]: the tagger time of the tag, .*, is over 72 hours ago" <<<"$out" && grep -q -- "--request --renew writes a new request" <<<"$out" && nosign \
  && ok "a tagger time over 72 hours old: sign-request-expired, though the record's expiry is ahead" || no "old tagger: rc=$rc $out"
jq '.request.expires = "2001-01-01T00:00:00Z"' "$T/rec.kept" > "$(rec release-0.6.5)"
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?; o2=$(REL status 0.6.5 2>&1)
[ $rc = 1 ] && grep -q "refused \\[sign-request-expired\\]" <<<"$out" && nosign && grep -q "^tag_sign: prepared; the signature request expired at 2001-01-01T00:00:00Z" <<<"$o2" \
  && ok "an expired request: sign-request-expired, and status says it expired" || no "expired: rc=$rc $out / $o2"
out=$(REL sign-tag 0.6.5 --request 2>&1); rc=$?; t2=$(jq -r '.request.tagger' "$(rec release-0.6.5)")
[ $rc = 0 ] && grep -q "is written: $RD" <<<"$out" && [ "$t2" != "$tagger" ] && [ "${t2% * *}" = "${tagger% * *}" ] && ! cmp -s "$PF" "$T/pf.1" \
  && ok "an expired request is replaced by --request without --renew (a later tagger time)" || no "replace expired: rc=$rc $out"
cp "$T/rec.kept" "$(rec release-0.6.5)"; cp "$T/pf.1" "$PF"; cp "$T/pfr.1" "$PF.request"
# what the preparation was made of moved: the release head, master, a pending ref
setup commit_on release/0.6.5 late.txt
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?; o2=$(REL sign-tag 0.6.5 --request 2>&1); rc2=$?; git -C "$R" update-ref refs/heads/release/0.6.5 "$h"
[ $rc = 1 ] && grep -q "refused \\[sign-request-stale\\]" <<<"$out" && grep -q "release/0.6.5 is at .* not at the head" <<<"$out" && grep -q "the signature is not used" <<<"$out" && nosign \
  && [ $rc2 = 1 ] && grep -q "No request was written" <<<"$o2" && cmp -s "$PF" "$T/pf.1" && ok "the release head moved: --signature is sign-request-stale, --request writes nothing" || no "stale head: rc=$rc $out / rc=$rc2 $o2"
setup commit_on master late.txt
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?; git -C "$R" update-ref refs/heads/master "$m0"
[ $rc = 1 ] && grep -q "refused \\[sign-request-stale\\]" <<<"$out" && grep -q "master is at .* not at ${m0:0:12}" <<<"$out" && nosign && ok "master moved: sign-request-stale" || no "stale master: rc=$rc $out"
git -C "$R" update-ref -d refs/qargi/pending/0.6.5/second
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?; o2=$(REL sign-tag 0.6.5 --request 2>&1); rc2=$?
[ $rc = 1 ] && grep -q "refused \\[sign-request-stale\\]" <<<"$out" && grep -q "refs/qargi/pending/0.6.5/second is missing" <<<"$out" && [ $rc2 = 1 ] && [ "$(rev "$R" refs/qargi/pending/0.6.5/second)" = none ] && nosign \
  && ok "a pending ref removed: sign-request-stale, and neither --signature nor --request makes it again" || no "stale pending: rc=$rc $out / rc=$rc2 $o2"
REL finish 0.6.5 >/dev/null 2>&1; rc=$?
[ $rc = 4 ] && [ "$(rev "$R" refs/qargi/pending/0.6.5/second)" = "$ns" ] && ok "(setup) finish makes the pending ref again at the recorded id" || no "repair: rc=$rc"
[ "$(snap 0.6.5)" = "$before" ] || no "(setup) the refs and the record are back as they were prepared"
# renewed: the predecessor's signature fits nothing
out=$(REL sign-tag 0.6.5 --request --renew 2>&1); rc=$?; t2=$(jq -r '.request.tagger' "$(rec release-0.6.5)"); p2=$(jq -r '.request.payload_sha256' "$(rec release-0.6.5)")
[ $rc = 0 ] && [ "$t2" != "$tagger" ] && [ "$p2" != "$psha" ] && [ "$(sha256sum < "$PF" | cut -c1-64)" = "$p2" ] && [ "$(snap 0.6.5)" = "$before" ] && ok "--request --renew writes a new request, with a later tagger time, and moves nothing" || no "renew: rc=$rc $out"
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[sig-invalid\\]" <<<"$out" && grep -q "the signature is not of the open request (payload sha256 $p2" <<<"$out" && grep -q "was an older request signed" <<<"$out" && nosign \
  && ok "the signature of the renewed request's predecessor: sig-invalid, with the request it is not of" || no "predecessor: rc=$rc $out"
# owner.signing request: no key signs here (sign-on-host-off, exit 1, before the key file is looked at, so a key file that does not exist is refused the same way,
# also in the live owner context); --request and --signature are not affected; the answer absent, --key signs as before (below, for 0.6.5 and every later release)
ANS=$T/c/projects/app.json; cp "$ANS" "$T/app.kept"; bf=$(snap 0.6.5)
jq '.owner.signing = "request"' "$T/app.kept" > "$T/a.tmp" && mv "$T/a.tmp" "$ANS"
out=$(sign 0.6.5 2>&1); rc=$?; o2=$(REL sign-tag 0.6.5 --key "$T/keys/no-such-key" 2>&1); rc2=$?
: > "$T/live"; o3=$(REL sign-tag 0.6.5 --key "$T/keys/owner" 2>&1); rc3=$?; rm -f "$T/live"
[ $rc = 1 ] && [ $rc2 = 1 ] && [ $rc3 = 1 ] && [ "$(grep -c "refused \\[sign-on-host-off\\] release sign-tag does not sign with a key on this host: owner.signing is request" <<<"$out$o2$o3")" = 3 ] \
  && grep -q -- "--request" <<<"$out" && grep -q -- "--signature FILE" <<<"$out" && grep -q '"code":"sign-on-host-off"' <<<"$out" && ! grep -q "refused \\[sig-" <<<"$out$o2$o3" && nosign && [ "$(snap 0.6.5)" = "$bf" ] \
  && ok "owner.signing request: sign-tag --key is refused (sign-on-host-off, exit 1, naming --request and --signature FILE) before the key is looked at; nothing signed, nothing moved" || no "owner.signing request, --key: rc=$rc $out / rc=$rc2 $o2 / rc=$rc3 $o3"
out=$(REL sign-tag 0.6.5 --request 2>&1); rc=$?; p3=$(jq -r '.request.payload_sha256' "$(rec release-0.6.5)")
[ $rc = 0 ] && ! grep -q "sign-on-host-off" <<<"$out" && [ "$p3" = "$p2" ] && nosign && [ "$(snap 0.6.5)" = "$bf" ] \
  && ok "owner.signing request: --request still shows the open request, the same bytes, and moves nothing" || no "owner.signing request, --request: rc=$rc $out"
out=$(SIG 0.6.5 "$old" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "refused \\[sig-invalid\\]" <<<"$out" && ! grep -q "sign-on-host-off" <<<"$out" && nosign \
  && ok "owner.signing request: --signature is judged as before (the predecessor's signature is sig-invalid, not sign-on-host-off)" || no "owner.signing request, --signature: rc=$rc $out"
# owner.signing request: the hints offer no key that signs here, only --request then --signature FILE (finish awaiting, status, the usage error of sign-tag); with the answer absent
# they offer --key FILE too (the checks at the start of the file)
out=$(REL finish 0.6.5 2>&1); rc=$?; o2=$(REL status 0.6.5 2>&1); o3=$(REL sign-tag 0.6.5 2>&1); rc3=$?
[ $rc = 4 ] && grep -q "awaits the owner's signature" <<<"$out" && grep -q "^next: the owner, signed on the owner's signing machine (owner.signing is request): qargi release sign-tag 0.6.5 --request, then --signature FILE; then qargi release finish 0.6.5" <<<"$out" \
  && ! grep -q -- "--key" <<<"$out" && ok "owner.signing request: finish, awaiting the signature, names only --request then --signature FILE (no --key)" || no "awaiting hint under request: rc=$rc $out"
grep -q "^tag_sign: prepared: the finish of 0.6.5 awaits the owner's signature" <<<"$o2" && grep -q "Next: the owner signs a request on their signing machine (qargi release sign-tag 0.6.5 --request, then --signature FILE)" <<<"$o2" \
  && ! grep -q -- "--key" <<<"$o2" && ok "owner.signing request: status, prepared, names only --request then --signature FILE (no --key)" || no "status hint under request: $o2"
[ $rc3 = 2 ] && grep -q "release sign-tag needs --request, to write the request the owner signs on their signing machine, then --signature FILE, to take that signature in (owner.signing is request" <<<"$o3" \
  && ! grep -q -- "--key" <<<"$o3" && nosign && ok "owner.signing request: sign-tag without an option is a usage error that names only --request then --signature FILE (no --key)" || no "usage hint under request: rc=$rc3 $o3"
# the owner signs the payload file alone, elsewhere; --signature makes the signed transition
new=$(lsign "$PF" signed-on-laptop.tag)
out=$(SIG 0.6.5 "$new" 2>&1); rc=$?; tg=$(rev "$R" refs/tags/0.6.5)
[ $rc = 0 ] && grep -q "^signed: the tag 0.6.5 of app is the object $tg on $nm (ssh-ed25519 .*signed elsewhere), from the signed request (payload sha256 $p2), verified by its id" <<<"$out" \
  && [ "$(state release-0.6.5)" = signed ] && [ "$(jq -r '.refs[2].new' "$(rec release-0.6.5)")" = "$tg" ] && [ -n "$(jq -r '.request.used_at // empty' "$(rec release-0.6.5)")" ] \
  && cmp -s <(git -C "$R" cat-file tag "$tg") <(cat "$PF" "$new") && [ "$(rev "$R" master)" = "$m0" ] && [ "$(rev "$O" refs/tags/0.6.5)" = none ] \
  && [ "$(jq -r '.receipts["sign-tag"] | .origin + " " + .payload_sha256 + " " + .object_id' "$T/s/release/app-0.6.5.owner.json")" = "request $p2 $tg" ] \
  && grep -q '"verb":"release:sign-tag".*by request '"$p2" "$T/s/audit.log" \
  && ok "--signature (with owner.signing request): signed, the tag object is the payload and the armour byte for byte, the receipt says request; nothing pushed or moved" || no "signature: rc=$rc $out"
cp -p "$T/app.kept" "$ANS"     # owner.signing is absent again (the signature above was taken in with it set to request)
out=$(SIG 0.6.5 "$new" 2>&1); rc=$?; o2=$(SIG 0.6.5 "$old" 2>&1); rc2=$?; o3=$(REL sign-tag 0.6.5 --request 2>&1); rc3=$?
[ $rc = 0 ] && grep -q "is signed already: the object $tg, verified again" <<<"$out" && [ $rc2 = 1 ] && grep -q "refused \\[sign-request-used\\]" <<<"$o2" && [ $rc3 = 1 ] && grep -q "is signed already" <<<"$o3" \
  && [ "$(rev "$R" refs/tags/0.6.5)" = "$tg" ] && [ "$(state release-0.6.5)" = signed ] \
  && ok "the same signature again verifies and changes nothing; another one is sign-request-used; --request on a signed finish writes nothing" || no "used: rc=$rc $out / rc=$rc2 $o2 / rc=$rc3 $o3"
out=$(resume 0.6.5 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$O" refs/tags/0.6.5)" = "$tg" ] && [ "$(rev "$O" refs/heads/master)" = "$nm" ] && [ "$(rev "$O" refs/heads/develop)" = "$ns" ] && [ "$(rev "$R" master)" = "$nm" ] && [ ! -e "$(rec release-0.6.5)" ] && [ ! -e "$RD" ] \
  && ok "finish after --signature pushes as before: master, develop and the signed tag at origin; the record and the request directory gone" || no "push after --signature: rc=$rc $out"
out=$(SIG 0.6.5 "$new" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(rev "$O" refs/tags/0.6.5)" = "$tg" ] && ok "--signature after the finish is refused" || no "signature after finish: rc=$rc $out"
fi

if part recovery; then
# Keep the local releases with 0.2.0. The final checks compare that signed
# tag with the unsigned 0.8.0 made here after removing origin.
# --- no origin: the push is the local moves
setup git -C "$R" remote remove origin
setup commit_on develop dev-g.txt; setup REL verify 0.7.0; rstart 0.7.0 --date 2026-01-08 --allow-empty-notes
setup REL verify 0.7.0
out=$(REL finish 0.7.0 2>&1); t=$(tok <<<"$out")
grep -q "push: no" <<<"$out" && prepare 0.7.0 && ok "without origin finish prepares too" || no "no origin prepare: $out"
branch_moves 0.7.0 prepared
out=$(REL status 0.7.0 2>&1)
grep -q 'sign-tag 0.7.0' <<<"$out" && ok "a local preparation still offers signing" || no "local prepared: $out"
out=$(sign 0.7.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "no push: the repository has no origin" <<<"$out" && ok "sign-tag shows that nothing is pushed" || no "no origin sign: rc=$rc $out"
out=$(REL status 0.7.0 2>&1)
grep -q 'finish 0.7.0 to review the local moves' <<<"$out" && ! grep -q 'plan of the push' <<<"$out" &&
  ok "a signed local release needs only local moves" || no "local signed: $out"
# a pass of release/0.7.0 made on another host (the member `remote`, placed by hand) does not stand in for CI: the finish refuses it and changes nothing
lp=$T/s/releases/app-release_0.7.0.json; cp "$lp" "$T/lp.json" && jq '. + {remote: {principal: "qargi-b"}}' "$T/lp.json" > "$lp" || no "(setup) a remote record"
was=$(git -C "$R" for-each-ref --format='%(refname) %(objectname)'); st=$(cat "$(rec release-0.7.0)")
out=$(REL finish 0.7.0 2>&1); rc=$?
[ $rc = 1 ] && grep -Fq "the repository has no origin, so no CI, and the passing run of the whole suite at $(rev "$R" release/0.7.0 | cut -c1-12) was made on another host (qargi-b, by qargi feature verify --on), and such a run serves feature finish only, never a release: run the whole suite on this host (qargi release verify 0.7.0); nothing was moved" <<<"$out" \
  && [ "$(git -C "$R" for-each-ref --format='%(refname) %(objectname)')" = "$was" ] && [ "$(cat "$(rec release-0.7.0)")" = "$st" ] && [ -z "$(tok <<<"$out")" ] \
  && ok "a signed local release refuses a pass made on another host, names release verify and changes nothing" || no "signed local on a remote record: rc=$rc $out"
cp "$T/lp.json" "$lp"
out=$(REL finish 0.7.0 2>&1); grep -q "push: no, master and develop move here" <<<"$out" || no "no origin resume plan: $out"
nm=$(jq -r '.refs[0].new' "$(rec release-0.7.0)")
out=$(resume 0.7.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" "refs/tags/0.7.0^{commit}")" = "$nm" ] && [ "$(git -C "$R" cat-file -t "$(rev "$R" refs/tags/0.7.0)")" = tag ] && [ ! -e "$(rec release-0.7.0)" ] \
  && ok "and its own plan moves master and develop here, with the signed tag" || no "no origin complete: rc=$rc $out"

# --- release.tag_sign false: one finish, as before (nothing awaits a signature)
jq '.release.tag_sign = false' "$T/c/projects/app.json" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"
setup commit_on develop dev-h.txt; setup REL verify 0.8.0; rstart 0.8.0 --date 2026-01-09 --allow-empty-notes; setup REL verify 0.8.0
out=$(REL finish 0.8.0 2>&1); t=$(tok <<<"$out")
! grep -q "signed by the owner" <<<"$out" && out=$(REL finish 0.8.0 --plan "$t" --approved go 2>&1) && [ "$(git -C "$R" cat-file -t "$(rev "$R" refs/tags/0.8.0)")" = tag ] && [ ! -e "$(rec release-0.8.0)" ] \
  && ok "with release.tag_sign false finish tags and finishes in one step" || no "tag_sign false: $out"
out=$(REL sign-tag 0.8.0 --key "$T/keys/owner" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "release.tag_sign is not true" <<<"$out" && ok "and sign-tag is refused (exit 2)" || no "sign-tag with tag_sign false: rc=$rc $out"

# --- release.tag_sign true again: the steps after finish refuse a tag that is not the owner's signed one, and take the owner's
jq '.release.tag_sign = true | .release.assets_command = "true" | .site = {enabled: true, branch: "gh-pages"} | .repo.detached = ["gh-pages"]' "$T/c/projects/app.json" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"
for v in publish assets site; do
  out=$(REL "$v" 0.8.0 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "the tag 0.8.0 (.*) does not verify as the owner's signed tag of 0.8.0" <<<"$out" && ! grep -q "building the release files" <<<"$out" || no "release $v of an unsigned tag: rc=$rc $out"
done
ok "publish, assets and site of a tag that is not the owner's signed tag are refused"
out=$(REL site 0.2.0 2>&1); rc=$?; o2=$(REL assets 0.2.0 2>&1); rc2=$?
[ $rc = 1 ] && ! grep -q "does not verify" <<<"$out" && grep -q "no branch gh-pages" <<<"$out" && [ $rc2 = 0 ] && grep -q "building the release files of app 0.2.0" <<<"$o2" \
  && ok "the owner's signed tag passes: site goes on to its own checks, assets builds" || no "site and assets of the owner's tag: rc=$rc $out / rc=$rc2 $o2"
fi

shellcheck -x -S warning tests/test_release_tag_sign.sh && ok "shellcheck clean" || no "shellcheck"
exit $fail
