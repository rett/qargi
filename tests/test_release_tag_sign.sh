#!/usr/bin/env bash
# release.tag_sign true: the finish of a release goes through the states prepared, signed, push-attempted and completed, one record per release under one
# lock (lib/release.sh ts_*). finish stops prepared (exit 4) with the merges held under refs/qargi/pending/VERSION/; release sign-tag has the owner sign the
# tag object, verifies it by its object id and creates the tag create-only; finish then shows the plan of the push, whose own token is needed (the
# preparation token and the cut's are refused), rechecks everything and makes the one atomic push of the three refs. Covered: a duplicate finish and
# sign-tag, the live owner context refusing a checkout run, a member or nested call, a foreign tag, changed pull-request checks across the pause, a lost
# answer of the push, a death between a record and its ref and after the push, an uncertain push, two push addresses, stale inputs and their plan, the
# cut, a hotfix, no origin. After the finish: release status at each state, and publish, assets and site, which take the tag by its object id (the
# owner's signed tag, verified now; the object the owner receipt records; for publish the same object at the publication repository, asked before and
# after the release is created). Offline: a bare repository is the origin, gh is a fake (its api answers the tag of the origin, or $T/pubtag). The owner's key is a software test key; the owner's terminal, key
# tool and trust are injected by function argument (tests/owner_sig_harness.py): a python3 first on PATH runs lib/release_sign.py's sign-tag and
# verify-tag through a driver that calls its main() with them (no variable of qargi relocates or loosens anything).
# Run: tests/test_release_tag_sign.sh
set -u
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
echo "\$*" >> "$T/gh.log"
case "\$*" in
  *"pr create"*) echo https://example.net/acme/app/pull/1;;
  *"pr checks"*) if [ -e "$T/checks-fail" ]; then printf 'ci\tfail\t1m\thttps://example.net/c\n'; exit 1; fi; printf 'ci\tpass\t1m\thttps://example.net/c\n';;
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
# the python3 of the verbs: release_sign.py sign-tag and verify-tag go to the driver unless $T/live exists (then the live owner context answers)
cat > "$T/bin/python3" <<P
#!/bin/sh
if [ ! -e "$T/live" ] && [ "\$1" = -I ] && [ "\${2##*/}" = release_sign.py ]; then
  case "\${3:-}" in sign-tag|verify-tag) exec "$PYREAL" -I "$T/driver.py" "\$@";; esac
fi
exec "$PYREAL" "\$@"
P
chmod +x "$T/bin/gh" "$T/bin/git" "$T/bin/python3"; export PATH=$T/bin:$PATH
R=$T/app; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O"
git -C "$R" checkout -q -b parked; git -C "$R" push -q origin master develop
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true",
  owner:{principal:"owner@test.invalid", application:"ssh:app-owner"}, release:{tag_sign:true}}' > "$T/c/projects/app.json"
PS() { (cd "$R" && "$DA" plan show "$@"); }
# every verb runs in the repository: the tests' own checkout may be a member's run directory, where lead verbs are refused
REL() { (cd "$R" && "$DA" release "$@"); }
rev() { git -C "$1" rev-parse -q --verify "$2" 2>/dev/null || echo none; }
commit_on() { # BRANCH FILE: one commit on BRANCH, made in a temporary worktree
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; echo "$2" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "add $2"; git -C "$R" worktree remove --force "$w"
}
rstart() { local t; t=$(REL start "$@" 2>&1 | tok); [ -n "$t" ] && REL start "$@" --plan "$t" --approved go >/dev/null 2>&1; }
rpush() { local t; t=$(REL push "$@" | tok); REL push "$@" --plan "$t" --approved go >/dev/null 2>&1; }
rec() { printf '%s/s/finish-intent/app-%s.json' "$T" "$1"; }   # KIND-VERSION -> the record
state() { jq -r '.state' "$(rec "$1")" 2>/dev/null || echo none; }
prepare() { # VERSION [ARGS]: the preparation plan of finish and its apply, which stops awaiting the signature (exit 4)
  local v=$1; shift; local t; t=$(REL finish "$v" "$@" | tok); [ -n "$t" ] || return 1
  REL finish "$v" "$@" --plan "$t" --approved "prepare it" >/dev/null 2>&1; [ $? = 4 ]
}
sign() { REL sign-tag "$@" --key "$T/keys/owner"; }
resume() { # VERSION [ARGS]: the plan of the push and its apply
  local v=$1; shift; local t; t=$(REL finish "$v" "$@" | tok); [ -n "$t" ] || return 1
  REL finish "$v" "$@" --plan "$t" --approved "push it"
}

# --- a release: prepared, signed, then pushed under the push's own plan
REL verify 0.2.0 >/dev/null 2>&1; commit_on develop dev-a.txt; REL verify 0.2.0 >/dev/null 2>&1
rstart 0.2.0 --date 2026-01-02 && rpush 0.2.0 || no "(setup) start and push of 0.2.0"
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
: > "$T/checks-fail"; out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?; rm -f "$T/checks-fail"
[ $rc = 1 ] && grep -q "are failing now (they passed when the finish was prepared): nothing was pushed" <<<"$out" && [ "$(rev "$O" refs/tags/0.2.0)" = none ] && [ "$(state release-0.2.0)" = signed ] \
  && ok "checks of the pull request that fail across the pause refuse the push" || no "changed checks: rc=$rc $out"
out=$(LOSE_PUSH=$T/lost REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
[ $rc = 1 ] && [ -e "$T/lost" ] && grep -q "reported a failure, and origin may hold it anyway" <<<"$out" && [ "$(state release-0.2.0)" = push-attempted ] \
  && [ "$(rev "$O" refs/heads/master)" = "$nm" ] && [ "$(rev "$O" refs/heads/develop)" = "$ns" ] && [ "$(rev "$O" refs/tags/0.2.0)" = "$tg" ] && [ "$(rev "$R" master)" = "$m0" ] \
  && ok "(setup) the push went through and its answer was lost: the record says push-attempted, nothing moved here" || no "lost answer: rc=$rc $out"
out=$(REL status 0.2.0 2>&1); o2=$(REL publish 0.2.0 2>&1); rc=$?
grep -q "^tag_sign: push attempted: the atomic push of 0.2.0 was sent and its outcome is not known here" <<<"$out" && [ $rc = 1 ] && grep -q "is past an attempted push" <<<"$o2" \
  && ok "status: push attempted; publish waits for the finish" || no "status push-attempted: $out / rc=$rc $o2"
out=$(REL finish 0.2.0 2>&1); rc=$?; t3=$(tok <<<"$out")
[ $rc = 0 ] && [ "$t3" = "$t2" ] && grep -q "push: done already: .* holds master, develop and the tag at the new ids (asked just now)" <<<"$out" && [ "$(rev "$R" master)" = "$m0" ] \
  && ok "finish asks the push address first: the push is done, and the plan of what is left has the same token" || no "observe after a lost answer: rc=$rc $out"
out=$(REL finish 0.2.0 --plan "$t2" --approved "push it" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" develop)" = "$ns" ] && [ "$(rev "$R" refs/tags/0.2.0)" = "$tg" ] && [ "$(rev "$R" release/0.2.0)" = none ] && [ ! -e "$(rec release-0.2.0)" ] \
  && [ "$(rev "$R" refs/qargi/pending/0.2.0/master)" = none ] && [ "$(rev "$R" refs/qargi/pending/0.2.0/second)" = none ] && [ "$(jq -r '.receipts.finish.object_id' "$rcp")" = "$tg" ] \
  && grep -q '"verb":"release:finish"' "$T/s/audit.log" && grep -q '"verb":"release:sign-tag"' "$T/s/audit.log" \
  && ok "the same plan completes: master, develop and the tag here, the branch deleted, the pending refs and the record gone, the receipt kept" || no "complete: rc=$rc $out"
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
commit_on develop dev-b.txt; REL verify 0.3.0 >/dev/null 2>&1; rstart 0.3.0 --date 2026-01-03 --allow-empty-notes && rpush 0.3.0 || no "(setup) 0.3.0"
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
out=$(REL finish 0.3.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" develop)" = "$ns" ] && [ ! -e "$(rec release-0.3.0)" ] && ok "the same plan completes it after looking at the push address" || no "complete after a death: rc=$rc $out"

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

# --- an uncertain push, two push addresses, a stale preparation and its plan
commit_on develop dev-c.txt; REL verify 0.4.0 >/dev/null 2>&1; rstart 0.4.0 --date 2026-01-04 --allow-empty-notes && rpush 0.4.0 || no "(setup) 0.4.0"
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

commit_on develop dev-d.txt; REL verify 0.5.0 >/dev/null 2>&1; rstart 0.5.0 --date 2026-01-05 --allow-empty-notes && rpush 0.5.0 || no "(setup) 0.5.0"
prepare 0.5.0 && sign 0.5.0 >/dev/null 2>&1 || no "(setup) prepare and sign 0.5.0"
tg=$(rev "$R" refs/tags/0.5.0); nm=$(jq -r '.refs[0].new' "$(rec release-0.5.0)")
commit_on develop dev-e.txt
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
REL verify 0.5.0 >/dev/null 2>&1; rpush 0.5.0
prepare 0.5.0 && sign 0.5.0 >/dev/null 2>&1 && resume 0.5.0 >/dev/null 2>&1 && [ "$(rev "$O" "refs/tags/0.5.0^{commit}")" = "$(rev "$R" master)" ] && ok "prepared again and signed again, the release goes out" || no "0.5.0 again"

# --- under the approved cut: the preparation runs under it, the push of the signed tag does not
commit_on develop dev-f.txt; REL verify 0.6.0 >/dev/null 2>&1
out=$(REL plan 0.6.0 --date 2026-01-06 --allow-empty-notes 2>&1); ct=$(tok <<<"$out")
grep -q "release.tag_sign: the cut's approval covers finish up to its preparation" <<<"$out" && ok "the plan of the cut says it covers the preparation, not the push of the signed tag" || no "cut plan: $out"
REL plan 0.6.0 --date 2026-01-06 --allow-empty-notes --plan "$ct" --approved "ship it" >/dev/null 2>&1; REL start 0.6.0 --plan "$ct" >/dev/null 2>&1; REL push 0.6.0 --plan "$ct" >/dev/null 2>&1
out=$(REL finish 0.6.0 --plan "$ct" 2>&1); rc=$?
[ $rc = 4 ] && [ "$(state release-0.6.0)" = prepared ] && ok "finish under the cut prepares (exit 4)" || no "finish under the cut: rc=$rc $out"
sign 0.6.0 >/dev/null 2>&1
out=$(REL finish 0.6.0 --plan "$ct" 2>&1); rc=$?
[ $rc = 1 ] && grep -q '"code":"cut-not-covering"' <<<"$out" && [ "$(rev "$O" refs/tags/0.6.0)" = none ] && [ "$(state release-0.6.0)" = signed ] && ok "the cut's token is refused for the push of the signed tag (cut-not-covering)" || no "cut token for the push: rc=$rc $out"
resume 0.6.0 >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && [ "$(rev "$O" "refs/tags/0.6.0^{commit}")" = "$(rev "$R" master)" ] && [ "$(jq -r '.done.finish != null' "$T/s/release/app-0.6.0.cut.json")" = true ] && ok "its own plan and the owner's words push it, and the cut records finish" || no "push after the cut: rc=$rc"

# --- a hotfix (into develop: no release is open)
REL verify 0.6.1 >/dev/null 2>&1; rstart 0.6.1 --hotfix --date 2026-01-07 --allow-empty-notes || no "(setup) hotfix start"
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" hotfix/0.6.1; echo fix > "$w/fix.txt"
awk 'index($0, "## [0.6.1]") == 1 { print; print ""; print "- the fix"; next } { print }' "$w/CHANGELOG.md" > "$w/CL.new" && mv "$w/CL.new" "$w/CHANGELOG.md"
git -C "$w" add -A; git -C "$w" commit -q -m fix; git -C "$R" worktree remove --force "$w"
rpush 0.6.1 --hotfix || no "(setup) hotfix push"
prepare 0.6.1 --hotfix && [ "$(state hotfix-0.6.1)" = prepared ] && ok "a hotfix prepares under the same machine" || no "hotfix prepare"
out=$(sign 0.6.1 --hotfix 2>&1); rc=$?
[ $rc = 0 ] && [ "$(state hotfix-0.6.1)" = signed ] && ok "sign-tag --hotfix signs it" || no "hotfix sign: rc=$rc $out"
out=$(resume 0.6.1 --hotfix 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$O" "refs/tags/0.6.1^{commit}")" = "$(rev "$R" master)" ] && [ "$(rev "$R" develop^2)" = "$(rev "$R" master)" ] && [ ! -e "$(rec hotfix-0.6.1)" ] && ok "and finish --hotfix pushes it; develop takes the tagged master commit" || no "hotfix push: rc=$rc $out"

# --- no origin: the push is the local moves
git -C "$R" remote remove origin
commit_on develop dev-g.txt; REL verify 0.7.0 >/dev/null 2>&1; rstart 0.7.0 --date 2026-01-08 --allow-empty-notes || no "(setup) 0.7.0"
REL verify 0.7.0 >/dev/null 2>&1
out=$(REL finish 0.7.0 2>&1); t=$(tok <<<"$out")
grep -q "push: no" <<<"$out" && prepare 0.7.0 && ok "without origin finish prepares too" || no "no origin prepare: $out"
out=$(sign 0.7.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "no push: the repository has no origin" <<<"$out" && ok "sign-tag shows that nothing is pushed" || no "no origin sign: rc=$rc $out"
out=$(REL finish 0.7.0 2>&1); grep -q "push: no, master and develop move here" <<<"$out" || no "no origin resume plan: $out"
nm=$(jq -r '.refs[0].new' "$(rec release-0.7.0)")
out=$(resume 0.7.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" master)" = "$nm" ] && [ "$(rev "$R" "refs/tags/0.7.0^{commit}")" = "$nm" ] && [ "$(git -C "$R" cat-file -t "$(rev "$R" refs/tags/0.7.0)")" = tag ] && [ ! -e "$(rec release-0.7.0)" ] \
  && ok "and its own plan moves master and develop here, with the signed tag" || no "no origin complete: rc=$rc $out"

# --- release.tag_sign false: one finish, as before (nothing awaits a signature)
jq '.release.tag_sign = false' "$T/c/projects/app.json" > "$T/a.tmp" && mv "$T/a.tmp" "$T/c/projects/app.json"
commit_on develop dev-h.txt; REL verify 0.8.0 >/dev/null 2>&1; rstart 0.8.0 --date 2026-01-09 --allow-empty-notes; REL verify 0.8.0 >/dev/null 2>&1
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

shellcheck -x -S warning tests/test_release_tag_sign.sh && ok "shellcheck clean" || no "shellcheck"
exit $fail
