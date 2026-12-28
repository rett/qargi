#!/usr/bin/env bash
# qargi changelog renumber (duplicate item numbers under the unreleased heading, cross-references) and the check that feature sync and
# feature finish run when the answer release.changelog.numbered is true. Run: tests/test_changelog_renumber.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects"
R=$T/app; git init -q -b master "$R"
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n1. first\n2. second\n\nfiller 1\nfiller 2\nfiller 3\nfiller 4\n\n### Changed\n\n## [0.1.0] - 2026-01-01\n\n### Added\n1. old\n1. old twin (a released section is not checked)\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop
git -C "$R" checkout -q -b parked
AF=$T/c/projects/app.json
answers() { jq -n --arg p "$R" --argjson n "$1" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true", release:{changelog:{numbered:$n}}}' > "$AF"; }
answers true
F="$DA feature"; C="$DA changelog"
W=$T/wt; git -C "$R" worktree add -q --detach "$W" develop
setcl() { printf '%b' "$1" > "$W/CHANGELOG.md"; }   # the changelog of the work tree, from printf text
inwt() { (cd "$W" && "$@"); }
HEAD0='# Changelog\n\n## [Unreleased]\n\n'

# --- the check and the rewrite
setcl "${HEAD0}### Added\n1. a\n2. b\n3. c\n\n## [0.1.0] - 2026-01-01\n1. old\n1. twin\n"
out=$(inwt $C renumber --check 2>&1); rc=$?
[ $rc = 0 ] && grep -q "no duplicate item numbers under '## \[Unreleased\]' (3 item(s))" <<<"$out" && ok "--check on numbers without a duplicate exits 0 (a released section is not read)" || no "no duplicate rc=$rc: $out"
cp "$W/CHANGELOG.md" "$T/before.md"; inwt $C renumber >/dev/null 2>&1; cmp -s "$W/CHANGELOG.md" "$T/before.md" && ok "and renumber then leaves the file as it is" || no "renumber changed a clean file"

setcl "${HEAD0}### Added\n1. first\n2. second\n3. from the feature (item 3)\n   continued, see (item 3) and (item 1)\n\n### Changed\n3. from develop (item 3)\n   read (item 2) and then (item 3)\nsee also (item 3), and (item 9) which no item has\n4. last\n\n## [0.1.0] - 2026-01-01\n(item 3)\n"
cp "$W/CHANGELOG.md" "$T/before.md"
out=$(inwt $C renumber --check 2>&1); rc=$?
[ $rc = 1 ] && grep -q "^  3: lines 8, 12$" <<<"$out" && cmp -s "$W/CHANGELOG.md" "$T/before.md" && ok "--check lists the duplicated number with the lines that hold it, exits 1 and writes nothing" || no "check rc=$rc: $out"
out=$(inwt $C renumber 2>&1); rc=$?
printf '%b' "${HEAD0}### Added\n1. first\n2. second\n3. from the feature (item 3)\n   continued, see (item 3) and (item 1)\n\n### Changed\n4. from develop (item 4)\n   read (item 2) and then (item 4)\nsee also (item 4), and (item 9) which no item has\n5. last\n\n## [0.1.0] - 2026-01-01\n(item 3)\n" > "$T/expected.md"
[ $rc = 0 ] && cmp -s "$W/CHANGELOG.md" "$T/expected.md" && ok "renumber numbers the items in file order and each cross-reference follows the nearest item it names (earlier first, then later); other sections are untouched" || { no "renumber rc=$rc: $out"; diff "$T/expected.md" "$W/CHANGELOG.md" | head -10; }
grep -q "renumbered 2 item(s)" <<<"$out" && grep -q "line 12: item 3 -> 4" <<<"$out" && grep -q "line 15: item 4 -> 5" <<<"$out" && ok "and reports what changed" || no "report: $out"
[ "$(git -C "$W" status --porcelain | wc -l)" = 1 ] && ok "the rewrite is left uncommitted" || no "status: $(git -C "$W" status --porcelain)"
inwt $C renumber --check >/dev/null 2>&1 && ok "after it --check passes" || no "check after renumber"
# a rewrite that hits the file size limit leaves the changelog as it was and no temporary file beside it (it used to truncate it)
setcl "${HEAD0}### Added\n1. a\n1. b (item 1)\n\n$(for i in $(seq 60); do printf 'filler line %02d of the unreleased section\\n' "$i"; done)"
cp "$W/CHANGELOG.md" "$T/before.md"
out=$( (trap '' XFSZ; ulimit -f 1; cd "$W" && $C renumber) 2>&1); rc=$?
{ [ $rc != 0 ] && [ "$(stat -c %s "$W/CHANGELOG.md")" -gt 1024 ] && cmp -s "$W/CHANGELOG.md" "$T/before.md" && grep -q "cannot write .*CHANGELOG.md" <<<"$out" \
  && [ -z "$(find "$W" -maxdepth 1 -name '.qargi-*')" ]; } \
  && ok "a renumber that hits the file size limit fails, keeps the changelog byte for byte and leaves no temporary file" \
  || no "size limit: rc=$rc $out; $(cmp "$W/CHANGELOG.md" "$T/before.md" 2>&1); $(find "$W" -maxdepth 1 -name '.qargi-*')"
# the rewrite replaces the file as a write in place would: a changelog the caller may not write is refused (the directory is writable), and the group
# and the owner are kept, or the rewrite is refused before anything is replaced
dupcl() { setcl "${HEAD0}### Added\n1. a\n1. b (item 1)\n"; cp "$W/CHANGELOG.md" "$T/before.md"; }
if [ "$(id -u)" != 0 ]; then
  dupcl; chmod 444 "$W/CHANGELOG.md"
  out=$(inwt $C renumber 2>&1); rc=$?
  { [ $rc != 0 ] && cmp -s "$W/CHANGELOG.md" "$T/before.md" && [ "$(stat -c %a "$W/CHANGELOG.md")" = 444 ] && grep -q "cannot write .*CHANGELOG.md" <<<"$out"; } \
    && ok "a changelog the caller may not write is refused and left as it was, though its directory is writable" || no "read-only changelog: rc=$rc $out; $(stat -c %a "$W/CHANGELOG.md")"
  chmod 644 "$W/CHANGELOG.md"
else ok "(running as root: the read-only changelog case is skipped)"; fi
og=$(other_group)
if [ -n "$og" ]; then
  dupcl; chgrp "$og" "$W/CHANGELOG.md"
  inwt $C renumber >/dev/null 2>&1; rc=$?
  { [ $rc = 0 ] && [ "$(stat -c %g "$W/CHANGELOG.md")" = "$og" ] && ! cmp -s "$W/CHANGELOG.md" "$T/before.md"; } && ok "the renumbered changelog keeps its group" || no "group: rc=$rc gid $(stat -c %g "$W/CHANGELOG.md"), want $og"
else ok "(the user has one group: the group case is skipped)"; fi
if [ "$(id -u)" != 0 ]; then
  # another owner, as the file's status says it: os.stat of the changelog reports another uid, so keeping it needs a chown the caller may not make
  dupcl
  out=$(python3 -I -c '
import os, sys
sys.path.insert(0, sys.argv[1])
import changelog_numbers as CN
target, real = os.path.realpath(sys.argv[2]), os.stat
def other_owner(p, *a, **k):
    r = real(p, *a, **k)
    if not isinstance(p, int) and os.path.realpath(p) == target:
        f = list(r); f[4] = r.st_uid + 1; return os.stat_result(f)
    return r
os.stat = other_owner
sys.exit(CN.main(["renumber", sys.argv[2], sys.argv[3]]))' "$PWD/lib" "$W/CHANGELOG.md" "$AF" 2>&1); rc=$?
  { [ $rc = 3 ] && cmp -s "$W/CHANGELOG.md" "$T/before.md" && grep -q "cannot write .*CHANGELOG.md: .*owner" <<<"$out" && [ -z "$(find "$W" -maxdepth 1 -name '.qargi-*')" ]; } \
    && ok "a changelog whose owner a replacement cannot keep is refused before anything is replaced" || no "other owner: rc=$rc $out"
else ok "(running as root: the other-owner case is skipped)"; fi
# the temporary name does not grow with the file's: a changelog that is a link to a file whose name is 250 bytes long is renumbered
mkdir -p "$T/long"; L=$T/long/$(printf 'c%.0s' {1..250})
dupcl; mv "$W/CHANGELOG.md" "$L"; ln -s "$L" "$W/CHANGELOG.md"
out=$(inwt $C renumber 2>&1); rc=$?
{ [ $rc = 0 ] && [ -L "$W/CHANGELOG.md" ] && grep -qx '2\. b (item 2)' "$L" && [ -z "$(find "$T/long" -name '.qargi-*')" ]; } \
  && ok "a changelog with a 250-byte name (through a link) is renumbered: the temporary name is bounded" || no "long name: rc=$rc $out"
rm -f "$W/CHANGELOG.md"; mv "$L" "$W/CHANGELOG.md"
# the access ACL is kept: a named user may write the changelog and its group may not (the mask, rw, is what the group bits show), and the renumbered changelog
# has that ACL, not the bits alone, which gave the whole group write; an ACL the new file inherits from a default ACL of the directory, which the changelog
# has not, is not kept; a replacement that cannot set the ACL is refused before anything is replaced
meta() { getfacl -cpn "$1" 2>&1; stat -c '%a %u %g' "$1"; }
if command -v setfacl >/dev/null && dupcl && setfacl -m u:65534:rw,g::---,m::rw "$W/CHANGELOG.md" 2>/dev/null; then
  meta "$W/CHANGELOG.md" > "$T/acl.before"
  out=$(inwt $C renumber 2>&1); rc=$?
  { [ $rc = 0 ] && grep -qx '2\. b (item 2)' "$W/CHANGELOG.md" && meta "$W/CHANGELOG.md" | cmp -s - "$T/acl.before"; } \
    && ok "the renumbered changelog keeps its access ACL (a named user may write it, its group may not)" || no "ACL: rc=$rc $out; $(meta "$W/CHANGELOG.md"); was $(cat "$T/acl.before")"
  dupcl
  out=$(python3 -I -c '
import errno, os, sys
sys.path.insert(0, sys.argv[1])
import changelog_numbers as CN
def refused(*a, **k):
    raise OSError(errno.EPERM, "Operation not permitted")
os.setxattr = refused
sys.exit(CN.main(["renumber", sys.argv[2], sys.argv[3]]))' "$PWD/lib" "$W/CHANGELOG.md" "$AF" 2>&1); rc=$?
  { [ $rc = 3 ] && cmp -s "$W/CHANGELOG.md" "$T/before.md" && meta "$W/CHANGELOG.md" | cmp -s - "$T/acl.before" && grep -q "cannot write .*CHANGELOG.md: .*extended attributes" <<<"$out" \
    && [ -z "$(find "$W" -maxdepth 1 -name '.qargi-*')" ]; } && ok "a changelog whose ACL a replacement cannot set is refused before anything is replaced" || no "ACL not set: rc=$rc $out"
  setfacl -b "$W/CHANGELOG.md"; dupcl; meta "$W/CHANGELOG.md" > "$T/acl.before"; setfacl -d -m u:65534:rwx "$W"
  out=$(inwt $C renumber 2>&1); rc=$?; setfacl -k "$W"
  { [ $rc = 0 ] && grep -qx '2\. b (item 2)' "$W/CHANGELOG.md" && meta "$W/CHANGELOG.md" | cmp -s - "$T/acl.before"; } \
    && ok "a changelog without an ACL gets none from the default ACL of its directory" || no "inherited ACL: rc=$rc $out; $(meta "$W/CHANGELOG.md")"
  setfacl -b "$W/CHANGELOG.md"
else ok "(setfacl is missing, or the file system has no ACLs: the ACL cases are skipped)"; fi

setcl "${HEAD0}- 1. dash item\n- 1. its twin (item 1)\n  - 7. indented, not an item\n\`\`\`\n1. inside a fence\n\`\`\`\n1. third\n"
inwt $C renumber >/dev/null 2>&1
[ "$(cat "$W/CHANGELOG.md")" = "$(printf '%b' "${HEAD0}- 1. dash item\n- 2. its twin (item 2)\n  - 7. indented, not an item\n\`\`\`\n1. inside a fence\n\`\`\`\n3. third\n")" ] && ok "items are 'N. ' or '- N. ' at the start of a line; indented lines and fenced code are not items" || no "dash format: $(cat "$W/CHANGELOG.md")"
# the fences are read as the changelog headings read them (CommonMark): a fence of four backticks is not closed by a line of three, and a fence opened inside a list
# item ends with the item, at a line that is not indented to the item's text; a toggle on every line that starts with three backticks or tildes read both the other way
setcl "${HEAD0}### Added\n1. a\n\`\`\`\`\n\`\`\`\n1. inside a four-backtick fence\n\`\`\`\`\n- 1. b\n  \`\`\`\n1. c leaves the item and its fence\n"
out=$(inwt $C renumber 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cat "$W/CHANGELOG.md")" = "$(printf '%b' "${HEAD0}### Added\n1. a\n\`\`\`\`\n\`\`\`\n1. inside a four-backtick fence\n\`\`\`\`\n- 2. b\n  \`\`\`\n3. c leaves the item and its fence\n")" ] \
  && ok "the items are read outside the fences as the changelog headings read them: by the fence's character and length, and a fence in a list item ends with the item" \
  || no "CommonMark fences: rc=$rc $out; $(cat "$W/CHANGELOG.md")"

setcl "# Changelog\n\n# Next\n\n5. x\n5. y\n\n# v1\n1. z\n1. w\n"
cp "$T/c/projects/app.json" "$T/app.json.keep"
jq '.release.changelog.unreleased = "# Next"' "$AF" > "$T/x.json" && mv "$T/x.json" "$AF"
inwt $C renumber >/dev/null 2>&1; [ "$(cat "$W/CHANGELOG.md")" = "$(printf '# Changelog\n\n# Next\n\n5. x\n6. y\n\n# v1\n1. z\n1. w')" ] && ok "the heading is release.changelog.unreleased, and the numbering starts at the first item's number" || no "custom heading: $(cat "$W/CHANGELOG.md")"
cp "$T/app.json.keep" "$AF"
setcl "# Changelog\n\n## [0.1.0] - 2026-01-01\n1. x\n"
out=$(inwt $C renumber 2>&1) && no "a changelog without the heading was accepted" || { grep -q "has no '## \[Unreleased\]' section" <<<"$out" && ok "a changelog without the unreleased heading exits 1 and says which heading" || no "no heading: $out"; }
mkdir "$T/plain"; out=$(cd "$T/plain" && $C renumber --check 2>&1) && no "outside a work tree was accepted" || { grep -q "is in no git work tree" <<<"$out" && ok "outside any work tree it refuses" || no "outside: $out"; }
git init -q "$T/other"; out=$(cd "$T/other" && $C renumber --check 2>&1) && no "another repository's work tree was accepted" || { grep -q "is not a work tree of app" <<<"$out" && ok "another repository's work tree is refused" || no "other repo: $out"; }
$C renumber --nope >/dev/null 2>&1; [ $? = 2 ] && $C >/dev/null 2>&1; [ $? = 2 ] && ok "an unknown option and a missing verb are usage errors (exit 2)" || no "usage exits"
$C renumber --project >/dev/null 2>&1; [ $? = 2 ] && ok "--project without a value is a usage error" || no "--project value"
git -C "$R" worktree remove --force "$W"

# --- feature sync warns and feature finish refuses while the answer is true
$F start cl --worktree >/dev/null 2>&1
FW=$T/s/worktrees/app/feature/cl
printf '%b' "${HEAD0}### Added\n1. first\n2. second\n3. from the feature (item 3)\n\nfiller 1\nfiller 2\nfiller 3\nfiller 4\n\n### Changed\n\n## [0.1.0] - 2026-01-01\n\n### Added\n1. old\n1. old twin (a released section is not checked)\n" > "$FW/CHANGELOG.md"
git -C "$FW" commit -q -am "feature item"
printf '%b' "${HEAD0}### Added\n1. first\n2. second\n\nfiller 1\nfiller 2\nfiller 3\nfiller 4\n\n### Changed\n3. from develop (item 3)\n\n## [0.1.0] - 2026-01-01\n\n### Added\n1. old\n1. old twin (a released section is not checked)\n" > "$T/dev.md"
DW=$T/dw; git -C "$R" worktree add -q --detach "$DW" develop; cp "$T/dev.md" "$DW/CHANGELOG.md"; git -C "$DW" commit -q -am "develop item"
git -C "$R" update-ref refs/heads/develop "$(git -C "$DW" rev-parse HEAD)"; git -C "$R" worktree remove --force "$DW"
out=$($F sync cl 2>&1); rc=$?
[ $rc = 0 ] && grep -q "warning: feature/cl has duplicate changelog item numbers" <<<"$out" && grep -q "^  *3: lines 8, 16$" <<<"$out" && ok "sync merges, then warns (exit 0) about the duplicate item numbers the merge produced" || no "sync rc=$rc: $out"
$F verify cl --checkpoint >/dev/null 2>&1
h0=$(git -C "$R" rev-parse feature/cl); d0=$(git -C "$R" rev-parse develop)
out=$($F finish --without-review cl 2>&1); rc=$?
[ $rc = 1 ] && grep -q "feature/cl has duplicate changelog item numbers" <<<"$out" && grep -q "3: lines 8, 16" <<<"$out" && grep -q "Nothing was changed" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(git -C "$R" rev-parse feature/cl)" = "$h0" ] && [ "$(git -C "$R" rev-parse develop)" = "$d0" ] && ok "finish refuses (exit 1) before it makes a plan, names the numbers, and changes nothing" || no "finish rc=$rc: $out"
answers false
out=$($F finish --without-review cl 2>&1); rc=$?
[ $rc = 0 ] && grep -q "plan token" <<<"$out" && ok "without the answer (false, the default) neither verb looks at the numbers" || no "numbered false rc=$rc: $out"
answers true
(cd "$FW" && $C renumber >/dev/null 2>&1) && git -C "$FW" commit -q -am "renumber"
grep -qx '4. from develop (item 4)' "$FW/CHANGELOG.md" && ok "renumber works in the feature's worktree" || no "worktree renumber: $(cat "$FW/CHANGELOG.md")"
$F verify cl >/dev/null 2>&1; out=$($F finish --without-review cl 2>&1); rc=$?
[ $rc = 0 ] && grep -q "plan token" <<<"$out" && ok "after the renumber is committed and verified, finish makes its plan" || no "finish after renumber rc=$rc: $out"
rm -rf "$T"
exit $fail
