#!/usr/bin/env bash
# `qargi release status|verify` flag a tag with no GitHub release and a tagged commit without the release workflow, and
# `qargi release publish TAG` creates the GitHub release behind a plan token. gh is a stub (QARGI_GH); GitHub is never contacted.
# Run: tests/test_release_publish.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects"
REL="$DA release"
# the stub: logs its arguments; answers `release view` by the mode in $T/mode and copies the notes file of `release create`
cat > "$T/gh" <<G
#!/usr/bin/env bash
echo "\$*" >> "$T/gh.log"
case "\$*" in
  *"release view"*)
    case \$(cat "$T/mode") in
      found) echo "title: x"; exit 0;;
      missing) echo "release not found" >&2; exit 1;;
      unauth) echo "To get started with GitHub CLI, please run:  gh auth login" >&2; exit 4;;
    esac;;
  *"release create"*)
    : > "$T/upload.sha"
    while [ \$# -gt 0 ]; do case "\$1" in --notes-file) cp "\$2" "$T/notes.copy"; shift;; */.release-upload.*/*) (cd "\${1%/*}" && sha256sum "\${1##*/}") >> "$T/upload.sha";; esac; shift; done
    echo "https://github.com/acme/relpub/releases/tag/0.1.0"; exit 0;;
esac
G
chmod +x "$T/gh"; export QARGI_GH=$T/gh
mode() { echo "$1" > "$T/mode"; : > "$T/gh.log"; }
# a repository: 0.1.0 is tagged on a commit without the workflow; develop later gains it; 0.3.0's changelog section is empty
R=$T/relpub; git init -q -b master "$R"; echo 0.1.0 > "$R/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-01-01\n\n### Added\n- first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" tag -a 0.1.0 -m 0.1.0 && git -C "$R" branch develop
git -C "$R" checkout -q develop && mkdir -p "$R/.github/workflows" && echo "name: release" > "$R/.github/workflows/release.yml"
printf '# Changelog\n\n## [0.3.0] - 2026-02-01\n\n## [0.1.0] - 2026-01-01\n- first thing\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m two && git -C "$R" tag -a 0.3.0 -m 0.3.0 && git -C "$R" tag -a 0.2.0 -m 0.2.0
git -C "$R" checkout -q master
git init -q --bare "$T/origin.git"; git -C "$R" remote add origin "$T/origin.git"
jq -n --arg p "$R" '{schema:1, project:"relpub", methodology:"gitflow", repo:{url:"https://github.com/acme/relpub", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/relpub.json"
export QARGI_PROJECT=relpub

# --- status and verify: the two warnings
mode missing; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^warning: tag 0.1.0 has no GitHub release" <<<"$out" && ok "status warns about a tag without a GitHub release" || no "status missing: rc=$rc $out"
grep -q "^warning: tag 0.1.0 .* lacks .github/workflows/release.yml" <<<"$out" && ok "status warns about a tagged commit without the release workflow" || no "status workflow: $out"
grep -qx -- "-R acme/relpub release view 0.1.0" "$T/gh.log" && [ "$(wc -l < "$T/gh.log")" = 1 ] && ok "the only gh call is the read-only release view" || no "gh log: $(cat "$T/gh.log")"
mode found; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "no GitHub release" <<<"$out" && grep -q "lacks .github/workflows/release.yml" <<<"$out" && ok "a tag with its release is not flagged (the workflow warning stays)" || no "status found: rc=$rc $out"
mode unauth; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^note: gh is not authenticated" <<<"$out" && ! grep -q "has no GitHub release" <<<"$out" && ok "an unauthenticated gh is a note, not a failure" || no "status unauth: rc=$rc $out"
mode missing; out=$(QARGI_GH=$T/nogh $REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^note: gh is not installed" <<<"$out" && ok "a missing gh is a note, not a failure" || no "status no gh: rc=$rc $out"
mode missing; out=$($REL status 0.2.0 2>&1); rc=$?
! grep -q "lacks .github/workflows" <<<"$out" && grep -q "^warning: tag 0.2.0 has no GitHub release" <<<"$out" && ok "a tagged commit that has the workflow is not flagged for it" || no "status 0.2.0: rc=$rc $out"
mode missing; out=$($REL status 0.9.0 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q "warning:\|note:" <<<"$out" && [ ! -s "$T/gh.log" ] && ok "without a tag nothing is checked and GitHub is not asked" || no "status no tag: rc=$rc $out"
mode missing; out=$($REL verify 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^full suite: pass" <<<"$out" && grep -q "^warning: tag 0.1.0 has no GitHub release" <<<"$out" && grep -q "lacks .github/workflows/release.yml" <<<"$out" && ok "verify reports both warnings and keeps its exit status" || no "verify: rc=$rc $out"
# a project of this machine only: gh is asked nothing, since without a repository of the project it would answer for the one of the current directory
cp "$T/c/projects/relpub.json" "$T/withurl.json"; jq '.repo.url = ""' "$T/withurl.json" > "$T/c/projects/relpub.json"
mode found; out=$($REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "the project has no repo.url" <<<"$out" && [ ! -s "$T/gh.log" ] && ok "without a repository URL status says so and does not ask GitHub" || no "status, no url: rc=$rc $out $(cat "$T/gh.log")"
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && grep -qF "[project-no-url]" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ ! -s "$T/gh.log" ] && ok "and publish is refused, before a plan" || no "publish, no url: rc=$rc $out"
mv "$T/withurl.json" "$T/c/projects/relpub.json"
R2=$T/norigin; git init -q -b master "$R2"; echo 0.1.0 > "$R2/VERSION"; git -C "$R2" add -A && git -C "$R2" commit -q -m one && git -C "$R2" tag -a 0.1.0 -m 0.1.0 && git -C "$R2" branch develop
jq -n --arg p "$R2" '{schema:1, project:"norigin", methodology:"gitflow", repo:{url:"https://github.com/acme/norigin", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/norigin.json"
mode missing; out=$(QARGI_PROJECT=norigin $REL status 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && [ ! -s "$T/gh.log" ] && ok "a repository without origin is not asked about GitHub" || no "no origin: rc=$rc $out $(cat "$T/gh.log")"

# --- publish
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?; t=$(tok <<<"$out")
c=$(git -C "$R" rev-parse --short "0.1.0^{commit}")
[ $rc = 0 ] && [ -n "$t" ] && grep -q "$c" <<<"$out" && grep -q -- "- first thing" <<<"$out" && grep -q 'release create 0.1.0 --verify-tag --title "relpub 0.1.0" --notes-file' <<<"$out" && ok "the plan shows the tag, its commit, the notes and the command" || no "plan: rc=$rc $out"
! grep -q "release create" "$T/gh.log" && ok "planning creates nothing" || no "plan created: $(cat "$T/gh.log")"
$REL publish 0.1.0 --plan 000000000000 --approved go >/dev/null 2>&1 && no "a wrong token was accepted" || { ! grep -q "release create" "$T/gh.log" && ok "a wrong plan token refuses" || no "wrong token created"; }
$REL publish 0.1.0 --plan "$t" --approved "go ahead" > "$T/o" 2>&1; rc=$?
grep -q "release create 0.1.0 --verify-tag --title relpub 0.1.0 --notes-file" "$T/gh.log" && [ "$(cat "$T/notes.copy")" = "$(printf '### Added\n- first thing')" ] && [ $rc = 0 ] && grep -q "releases/tag/0.1.0" "$T/o" && ok "applied: gh release create runs with the changelog section as notes" || no "apply: rc=$rc $(cat "$T/o") $(cat "$T/gh.log")"
grep -q '"verb":"release:publish"' "$T/s/audit.log" && grep -q '"approved":"go ahead"' "$T/s/audit.log" && ok "the apply is audited" || no "audit: $(cat "$T/s/audit.log" 2>/dev/null)"
mode found; out=$($REL publish 0.1.0 2>&1) && no "published over an existing release" || { grep -q "already has a GitHub release" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "refuses when the release exists" || no "exists: $out"; }
mode missing; out=$($REL publish 0.9.0 2>&1) && no "published a missing tag" || { grep -q "no tag 0.9.0" <<<"$out" && ok "refuses when the tag is missing" || no "no tag: $out"; }
out=$($REL publish 0.3.0 2>&1) && no "published an empty section" || { grep -q "no changelog section for 0.3.0" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "refuses when the changelog section is empty" || no "empty: $out"; }
out=$(QARGI_GH=$T/nogh $REL publish 0.1.0 2>&1); t2=$(tok <<<"$out")
grep -q "^note: gh is not installed" <<<"$out" && [ -n "$t2" ] && ok "the plan is shown without gh, with a note" || no "plan no gh: $out"
QARGI_GH=$T/nogh $REL publish 0.1.0 --plan "$t2" --approved go >/dev/null 2>&1 && no "applied without gh" || ok "applying without gh refuses"
mode unauth; out=$($REL publish 0.1.0 --plan "$t" --approved go 2>&1) && no "applied unauthenticated" || ok "applying with an unauthenticated gh refuses"

# --- publish: the notes follow the answer release.changelog.released (a project that does not use Keep a Changelog headings)
R3=$T/reltpl; git init -q -b master "$R3"
printf '# Changes\n\n## v0.4.0 (2026-02-02)\n\n- the templated thing\n\n## v0.3.0 (2026-01-02)\n- older\n' > "$R3/CHANGELOG.md"
git -C "$R3" add -A && git -C "$R3" commit -q -m one && git -C "$R3" tag -a 0.4.0 -m 0.4.0 && git -C "$R3" tag -a 0.3.0 -m 0.3.0 && git -C "$R3" branch develop
jq -n --arg p "$R3" '{schema:1, project:"reltpl", methodology:"gitflow", repo:{url:"https://github.com/acme/reltpl", path:$p, long_lived:["master","develop"]}, test_command:"true", release:{changelog:{released:"## v{version} ({date})"}}}' > "$T/c/projects/reltpl.json"
mode missing; out=$(QARGI_PROJECT=reltpl $REL publish 0.4.0 2>&1)
grep -q -- "- the templated thing" <<<"$out" && ! grep -q -- "- older" <<<"$out" && ok "the notes are the section whose heading follows release.changelog.released" || no "templated notes: $out"
out=$(QARGI_PROJECT=reltpl $REL publish 0.5.0 2>&1) && no "published a version with no tag" || ok "a version the templated changelog lacks is not published"

# --- publish: a changelog section longer than a release page holds is shortened by lib/release_notes.py; the plan says so and shows what is sent
R4=$T/rellong; git init -q -b master "$R4"
python3 - "$R4/CHANGELOG.md" <<'PY'
import sys
s = ["# Changelog\n\n## [Unreleased]\n\n## [0.5.0] - 2026-03-01\n"]
for h in ("Added", "Changed", "Fixed"):
    s.append("\n### %s\n" % h)
    if h == "Changed":
        s.append("- **Action for every project:** run the upgrade step \u00e9 first.\n")
    s += ["- %s entry %d %s\n" % (h.lower(), i, "\u00fc" * 300) for i in range(150)]
s.append("\n## [0.4.0] - 2026-02-01\n- older\n")
open(sys.argv[1], "w", encoding="utf-8").write("".join(s))
PY
git -C "$R4" add -A && git -C "$R4" commit -q -m one && git -C "$R4" tag -a 0.5.0 -m 0.5.0 && git -C "$R4" branch develop
jq -n --arg p "$R4" '{schema:1, project:"rellong", methodology:"gitflow", repo:{url:"https://github.com/acme/rellong.git", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/rellong.json"
bash lib/changelog_section.sh 0.5.0 "$R4/CHANGELOG.md" > "$T/long.md"
full=$(python3 -I lib/release_notes.py size "$T/long.md" | cut -d' ' -f1)
python3 -I lib/release_notes.py fit "$T/long.md" "$T/long.want" --version 0.5.0 --repo-url https://github.com/acme/rellong > "$T/long.st"
read -r _ lim want _ <"$T/long.st"
mode missing; out=$(QARGI_PROJECT=rellong $REL publish 0.5.0 2>&1); rc=$?; t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && [ "$full" -gt "$lim" ] && [ "$want" -le "$lim" ] \
  && grep -q "^notes (the 0.5.0 section of CHANGELOG.md at the tag, shortened to $want of its $full characters because a GitHub release holds at most 125000: [0-9]* of its 451 entries are shown, [0-9]* are not, and the notes say where the full list is):" <<<"$out" \
  && [ "$(sed -n 's/^  | //p' <<<"$out")" = "$(cat "$T/long.want")" ] \
  && grep -qF "  | This list is shortened: a release page on GitHub holds at most 125000 characters" <<<"$out" \
  && grep -qF "[CHANGELOG.md at 0.5.0](https://github.com/acme/rellong/blob/0.5.0/CHANGELOG.md)" <<<"$out" \
  && grep -qF "  | - **Action for every project:** run the upgrade step" <<<"$out" \
  && ok "the plan says the section is shortened, to how many characters, and shows the shortened notes with the link to the section at the tag" || no "long plan: rc=$rc $(head -c 2000 <<<"$out")"
rm -f "$T/notes.copy"; QARGI_PROJECT=rellong $REL publish 0.5.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
[ $rc = 0 ] && cmp -s "$T/notes.copy" "$T/long.want" && [ "$(python3 -I lib/release_notes.py size "$T/notes.copy" | cut -d' ' -f1)" -le 125000 ] \
  && ok "the token of that plan applies and gh release create gets the shortened notes the plan showed" || no "long apply: rc=$rc $(cat "$T/o")"
# a notes file the lead wrote is never shortened: over the limit the plan refuses before anything is made; at the limit it is sent as it is
python3 -c 'import sys; open(sys.argv[1], "w", encoding="utf-8").write("\u00e9" * 124999 + "\n")' "$R4/AT.md"
python3 -c 'import sys; open(sys.argv[1], "w", encoding="utf-8").write("- " + "\u00e9" * 124998 + "\n")' "$R4/OVER.md"
mode missing; out=$(QARGI_PROJECT=rellong $REL publish 0.5.0 --notes-file OVER.md 2>&1); rc=$?
[ $rc = 1 ] && ! grep -q "plan token" <<<"$out" && ! grep -q "release create" "$T/gh.log" \
  && sed -n 's/^qargi-refusal\/1 //p' <<<"$out" | jq -e '.code == "release-notes-too-long" and .verb == "release publish"' >/dev/null \
  && grep -q "the notes file has 125001 characters, more than the 125000 a release page holds; it is not shortened" <<<"$out" \
  && grep -q "more: the notes file OVER.md (--notes-file) has 125001 characters" <<<"$out" \
  && ok "a notes file over the limit is refused in the plan (release-notes-too-long), with its size and the limit, and nothing is created" || no "notes file over: rc=$rc $out"
jq '.release.notes_file="OVER.md"' "$T/c/projects/rellong.json" > "$T/ans.tmp" && mv "$T/ans.tmp" "$T/c/projects/rellong.json"
mode missing; out=$(QARGI_PROJECT=rellong $REL publish 0.5.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "more: the notes file OVER.md (the answer release.notes_file) has 125001 characters" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && ok "release.notes_file over the limit is refused the same way" || no "answer notes over: rc=$rc $out"
mode missing; out=$(QARGI_PROJECT=rellong $REL publish 0.5.0 --notes-file AT.md 2>&1); t=$(tok <<<"$out"); rm -f "$T/notes.copy"
QARGI_PROJECT=rellong $REL publish 0.5.0 --notes-file AT.md --plan "$t" --approved go >/dev/null 2>&1
[ -n "$t" ] && grep -q "^notes (the file AT.md):" <<<"$out" && cmp -s "$T/notes.copy" "$R4/AT.md" && ok "a notes file of exactly the limit in characters (twice as many bytes) is sent as it is" || no "notes file at the limit: $(head -c 600 <<<"$out")"
# an https repo.url that is no SERVER/OWNER/REPO address (one path segment, a port that is not a number) costs only the link: notes under
# the limit are sent as they are, a long section names the file and the tag instead
for u in https://github.com:x/acme/relpub https://github.com/relpub; do
  jq -n --arg p "$R" --arg u "$u" '{schema:1, project:"relodd", methodology:"gitflow", repo:{url:$u, path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/relodd.json"
  mode missing; out=$(QARGI_PROJECT=relodd $REL publish 0.1.0 2>&1); rc=$?
  [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q "^notes (the 0.1.0 section of CHANGELOG.md at the tag):" <<<"$out" && grep -q "^  | - first thing" <<<"$out" \
    && ok "repo.url $u: notes under the limit are planned as they are" || no "odd url $u: rc=$rc $out"
  jq -n --arg p "$R4" --arg u "$u" '{schema:1, project:"relodd", methodology:"gitflow", repo:{url:$u, path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/relodd.json"
  mode missing; out=$(QARGI_PROJECT=relodd $REL publish 0.5.0 2>&1); rc=$?
  [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q "shortened to [0-9]* of its $full characters" <<<"$out" && grep -qF "  | This list is shortened" <<<"$out" \
    && grep -qF "The full list is the section 0.5.0 of \`CHANGELOG.md\` at the tag 0.5.0." <<<"$out" && ! grep -qF "](" <<<"$out" \
    && ok "repo.url $u: a long section is shortened with the file and the tag instead of a link" || no "odd url long $u: rc=$rc $(head -c 1500 <<<"$out")"
done

# --- publish: assets in the same create call, a notes file, and the signature gate
ROOT=$PWD; cd "$T" || exit 1   # the lead works outside any run directory (inside one, release sign is refused as a member's)
mkdir -p "$R/dist" "$T/fakebin"
echo "binary" > "$R/dist/a.tar.gz"; echo "other" > "$R/dist/b.zip"; printf 'Notes of 0.1.0.\n\n- the file notes\n' > "$R/dist/NOTES-0.1.0.md"; : > "$R/dist/EMPTY.md"
echo "abc  a.tar.gz" > "$R/dist/SHA256SUMS"
setans() { jq "$1" "$T/c/projects/relpub.json" > "$T/ans.tmp" && mv "$T/ans.tmp" "$T/c/projects/relpub.json"; }   # the fixture's answers are not a whole project
creates() { grep -c "release create" "$T/gh.log"; }
mode missing
out=$($REL publish 0.1.0 --asset dist/a.tar.gz 2>&1); t=$(tok <<<"$out")
sum=$(sha256sum < "$R/dist/a.tar.gz" | cut -d' ' -f1)
grep -q "^assets (1), attached by the same gh release create from a private snapshot of them" <<<"$out" && grep -q "| $sum  dist/a.tar.gz" <<<"$out" && grep -q "^run: .*--notes-file NOTES [^ ]*/\.release-upload\.[^/ ]*/a.tar.gz\$" <<<"$out" && ok "the plan lists the asset with its hash and the command that attaches its snapshot copy" || no "asset plan: $out"
$REL publish 0.1.0 --asset dist/a.tar.gz --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(creates)" = 1 ] && grep -Eq "release create 0.1.0 --verify-tag --title relpub 0.1.0 --notes-file [^ ]+ [^ ]*/\.release-upload\.[^/ ]*/a.tar.gz\$" "$T/gh.log" && [ "$(cat "$T/upload.sha")" = "$sum  a.tar.gz" ] \
  && [ -z "$(find "$T/s" -name '.release-upload.*')" ] && ok "the snapshot copy of the asset, the bytes the plan hashed, is attached in the one gh release create call, and the snapshot is removed" || no "asset apply: rc=$rc $(cat "$T/o") $(cat "$T/gh.log")"
mode missing
out=$($REL publish 0.1.0 --asset dist/a.tar.gz 2>&1); t=$(tok <<<"$out"); echo "changed" >> "$R/dist/a.tar.gz"
$REL publish 0.1.0 --asset dist/a.tar.gz --plan "$t" --approved go >/dev/null 2>&1 && no "applied a plan whose asset changed" || { [ "$(creates)" = 0 ] && ok "an asset that changed since the plan refuses the token" || no "changed asset created"; }
for bad in ../x.zip /etc/passwd dist/missing.bin dist; do
  out=$($REL publish 0.1.0 --asset "$bad" 2>&1) && no "accepted the asset $bad" || { ! grep -q "plan token" <<<"$out" && ok "the asset $bad is refused" || no "asset $bad: $out"; }
done
setans '.release.assets=["dist/b.zip"]'
out=$($REL publish 0.1.0 --asset dist/b.zip --asset dist/a.tar.gz 2>&1); t=$(tok <<<"$out")
grep -q "^assets (2)," <<<"$out" && ok "release.assets and --asset are joined, a file named twice once" || no "assets join: $out"
out=$($REL status 0.1.0 --asset dist/a.tar.gz 2>&1) && no "status took --asset" || { grep -q "belong to release publish" <<<"$out" && ok "--asset belongs to publish only" || no "status --asset: $out"; }
setans 'del(.release.assets)'
mode missing
out=$($REL publish 0.1.0 --notes-file dist/NOTES-0.1.0.md 2>&1); t=$(tok <<<"$out")
grep -q "^notes (the file dist/NOTES-0.1.0.md):" <<<"$out" && grep -q -- "- the file notes" <<<"$out" && ! grep -q "first thing" <<<"$out" && ok "--notes-file replaces the changelog section in the plan" || no "notes plan: $out"
$REL publish 0.1.0 --notes-file dist/NOTES-0.1.0.md --plan "$t" --approved go >/dev/null 2>&1
[ "$(cat "$T/notes.copy")" = "$(cat "$R/dist/NOTES-0.1.0.md")" ] && ok "gh release create gets the notes file's text" || no "notes copy: $(cat "$T/notes.copy")"
setans '.release.notes_file="dist/NOTES-{version}.md"'
mode missing; rm -f "$T/notes.copy"
out=$($REL publish 0.1.0 2>&1); t=$(tok <<<"$out"); $REL publish 0.1.0 --plan "$t" --approved go >/dev/null 2>&1
grep -q "^notes (the file dist/NOTES-0.1.0.md):" <<<"$out" && [ "$(cat "$T/notes.copy")" = "$(cat "$R/dist/NOTES-0.1.0.md")" ] && ok "release.notes_file with {version} is the notes without --notes-file" || no "answer notes: $out"
out=$($REL publish 0.1.0 --notes-file dist/EMPTY.md 2>&1) && no "an empty notes file was accepted" || { grep -q "notes file dist/EMPTY.md is empty" <<<"$out" && ok "an empty notes file is refused" || no "empty notes: $out"; }
out=$($REL publish 0.1.0 --notes-file /etc/passwd 2>&1) && no "a notes file outside the repository was accepted" || ok "a notes file outside the repository is refused"
setans 'del(.release.notes_file)'
# signing is opt-in: with no release.sign (the default) status has no line on the signature of the release files (the tag line, tag_sign:, is of the tag) and
# publish waits for nothing
mode missing; out=$($REL status 0.1.0 2>&1)
! grep -v '^tag_sign: ' <<<"$out" | grep -qi "signature\|signing\|awaiting" && ok "without release.sign, status has no signing line" || no "status without sign: $out"
out=$($REL publish 0.1.0 --asset dist/b.zip 2>&1); t=$(tok <<<"$out")
[ -n "$t" ] && ! grep -qi "signature\|awaiting" <<<"$out" && ok "without release.sign, the publish plan has no signature line and no gate" || no "plan without sign: $out"
$REL publish 0.1.0 --asset dist/b.zip --plan "$t" --approved go >/dev/null 2>&1 && [ "$(creates)" = 1 ] && ok "without release.sign, publish applies with no signature" || no "apply without sign: $(cat "$T/gh.log")"
mode missing
# the signature gate. release sign signs the list of the release files (relpub-0.1.0.SHA256SUMS: the tag object, its commit and every file of release.assets by
# name and sha256) through lib/owner_sig.py sign() with the owner's key: here a software ed25519 test key (passphrase-encrypted; the stand-in key tool of
# tests/owner_sig_harness.py signs with an unencrypted copy), listed for qargi-release-file/1 in an owner signers file below a scratch root. A python3 first on
# PATH runs release_sign.py sign-list, list-accept and check (the owner's signature of the list verified again by status and publish) through a driver that
# calls its main() with the harness's sign context (a terminal, this checkout as the installed code) and the scratch trust root, by function argument: no
# variable of qargi relocates anything.
PYREAL=$(command -v python3); mkdir -p "$T/standin"
"$PYREAL" -I - "$ROOT" "$T" <<'PY' || no "(setup) the owner's test key and signers file"
import os, sys
sys.path[:0] = [os.path.join(sys.argv[1], "lib"), os.path.join(sys.argv[1], "tests")]
import owner_sig_harness as H
T = sys.argv[2]
k = os.path.join(T, "keys")
os.makedirs(k, mode=0o700)
priv, pub = H.software_key(k)
H.decrypted_copy(priv, os.path.join(k, "owner.plain"))
stranger, _ = H.software_key(k, name="stranger")
H.decrypted_copy(stranger, os.path.join(k, "stranger.plain"))
H.signers(os.path.join(T, "root"), ['owner@test.invalid namespaces="qargi-release-file/1" ' + pub])
PY
cat > "$T/driver.py" <<PY
import os, sys
T, TOOL = $(printf '%s' "$T" | jq -Rr '@json'), $(printf '%s' "$ROOT" | jq -Rr '@json')
sys.path[:0] = [os.path.join(TOOL, "lib"), os.path.join(TOOL, "tests")]
import owner_sig_harness as H
import release_sign
standin = H.StandIn(os.path.join(T, "standin"))
standin.twin(os.path.join(T, "keys", "owner.plain"))
ctx = H.context(keygen=standin.path, out=sys.stderr)
trust = {"root": os.path.join(T, "root"), "home": os.path.join(T, "root", "qargi-home"), "root_uid": os.geteuid()}
sys.exit(release_sign.main(sys.argv[3:], trust=trust, sign_context=ctx))
PY
cat > "$T/fakebin/python3" <<P
#!/bin/sh
if [ "\$1" = -I ] && [ "\${2##*/}" = release_sign.py ]; then case "\${3:-}" in sign-list|check|list-accept) exec "$PYREAL" -I "$T/driver.py" "\$@";; esac; fi
exec "$PYREAL" "\$@"
P
chmod +x "$T/fakebin/python3"; PATH=$T/fakebin:$PATH
LIST=$R/relpub-0.1.0.SHA256SUMS; LN=relpub-0.1.0.SHA256SUMS
TOID=$(git -C "$R" rev-parse refs/tags/0.1.0); TCID=$(git -C "$R" rev-parse "0.1.0^{commit}")
digest() { sha256sum < "$1" | cut -d' ' -f1; }
# expect_list CREATED OUT: the list relpub 0.1.0 must be, byte for byte: the six header lines, then a.tar.gz and b.zip sorted by name (release.assets names them
# in the other order), LF line ends and a final newline
expect_list() { printf '# qargi-release-files/1\n# project relpub\n# version 0.1.0\n# tag %s\n# commit %s\n# created %s\n%s  a.tar.gz\n%s  b.zip\n' \
  "$TOID" "$TCID" "$1" "$(digest "$R/dist/a.tar.gz")" "$(digest "$R/dist/b.zip")" > "$2"; }
setans ".owner={principal:\"owner@test.invalid\", application:\"ssh:relpub-owner\"} | .release.assets=[\"dist/b.zip\",\"dist/a.tar.gz\"] | .release.sign={key:\"$T/keys/owner\", verify_command:[\"test\",\"-s\",\"$LN.sig\"]}"
"$PYREAL" -I "$ROOT/lib/release_sign.py" problems "$T/c/projects/relpub.json" >/dev/null && ok "release.sign without files, with release.assets, is a valid answer" || no "answers: $("$PYREAL" -I "$ROOT/lib/release_sign.py" problems "$T/c/projects/relpub.json")"
jq '.release.sign.files=["dist/SHA256SUMS"]' "$T/c/projects/relpub.json" > "$T/retired.json"
out=$("$PYREAL" -I "$ROOT/lib/release_sign.py" problems "$T/retired.json"); rc=$?
[ $rc = 1 ] && grep -q "^release.sign.files: retired: the release files are signed as one checksum list, PROJECT-VERSION.SHA256SUMS" <<<"$out" && ok "release.sign.files is refused: it is retired" || no "retired: rc=$rc $out"
jq 'del(.release.assets)' "$T/c/projects/relpub.json" > "$T/noassets.json"
out=$("$PYREAL" -I "$ROOT/lib/release_sign.py" problems "$T/noassets.json"); rc=$?
[ $rc = 1 ] && grep -q "^release.sign needs release.assets" <<<"$out" && ok "release.sign without release.assets is refused: the list would sign nothing" || no "no assets: rc=$rc $out"
mode missing
out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "awaiting signature: no signature is recorded" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(creates)" = 0 ] && ok "publish refuses until the release files are signed" || no "unsigned: rc=$rc $out"
grep -q "Sign 0.1.0 first (qargi release sign 0.1.0 in your terminal, or on your signing machine: --request, then --signature FILE)" <<<"$out" \
  && ok "publish, awaiting the signature, names signing here and on the signing machine" || no "unsigned hint: $out"
out=$($REL status 0.1.0 2>&1)
grep -q "^awaiting signature: no signature is recorded" <<<"$out" && grep -q "^0.1.0 is ready for signing: qargi release sign 0.1.0\$" <<<"$out" && ok "status says awaiting signature and that the release is ready for signing" || no "status unsigned: $out"
git -C "$R" checkout -q --detach 0.3.0
out=$($REL status 0.1.0 2>&1)
grep -q "^awaiting signature: " <<<"$out" && ! grep -q "is ready for signing" <<<"$out" && grep -q "^  not ready for signing: HEAD of .* not the tag 0.1.0" <<<"$out" && ok "status does not say ready when the repository is not at the tag" || no "status off tag: $out"
git -C "$R" checkout -q master
mode found; out=$($REL status 0.1.0 2>&1); ! grep -q "awaiting signature" <<<"$out" && ok "status is silent about signing once GitHub has the release" || no "status found: $out"
mode missing
SIGN="python3 $ROOT/tests/pty_run.py $ROOT/bin/qargi release sign 0.1.0"
out=$($SIGN 2>&1); rc=$?; rec=$T/s/release/relpub-0.1.0.sign.json
[ $rc = 0 ] && grep -q "an owner signature is asked for" <<<"$out" && grep -q "namespace   qargi-release-file/1" <<<"$out" && grep -q "file        $LN" <<<"$out" \
  && grep -q "the list names 2 file(s), each by its name and sha256:" <<<"$out" && grep -q "^      $(digest "$R/dist/b.zip")  b.zip\$" <<<"$out" \
  && [ "$(jq -c '.argv | index("-n") as $i | .[$i + 1]' "$T/standin/standin-record.json")" = '"qargi-release-file/1"' ] \
  && "$PYREAL" -c 'import json, sys; e = json.load(open(sys.argv[1]))["env"]; sys.exit(any(k.startswith(("SSH_", "GIT_", "LD_")) for k in e))' "$T/standin/standin-record.json" \
  && ssh-keygen -Y verify -f "$T/root/qargi-home/owner_signers" -I owner@test.invalid -n qargi-release-file/1 -s "$LIST.sig" < "$LIST" >/dev/null 2>&1 \
  && [ "$(jq -r '.owner.principal' "$rec")" = owner@test.invalid ] && [ "$(jq -r '.owner.software_key' "$rec")" = true ] && [ "$(jq -r '.result' "$rec")" = ok ] \
  && ok "release sign signs the list through the owner signing helper (namespace qargi-release-file/1, the list shown first, a clean environment); the signature verifies and the record names the owner key" || no "sign: rc=$rc $out | $(cat "$rec" 2>&1)"
created=$(sed -n 's/^# created //p' "$LIST"); expect_list "$created" "$T/list.expect"
grep -Eq '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$' <<<"$created" && cmp -s "$LIST" "$T/list.expect" && [ "$(jq -r '.tag_oid' "$rec")" = "$TOID" ] \
  && ok "the list's bytes: the six header lines exactly (project, version, the tag object, its commit, the time), then each file by sha256 and name, sorted" || no "list bytes: $(diff "$LIST" "$T/list.expect")"
(cd "$R/dist" && sha256sum -c --quiet "$LIST" >/dev/null 2>&1) && ok "sha256sum -c passes on the list (it skips the # lines)" || no "sha256sum -c: $(cd "$R/dist" && sha256sum -c "$LIST" 2>&1)"
if owner_tools "status and publish with the signed list"; then
out=$($REL status 0.1.0 2>&1)
grep -q "^signature: signed and verified at .* (the list $LN of 2 file(s), signed on this host)" <<<"$out" && ! grep -q "awaiting signature" <<<"$out" && ok "status shows the recorded signature" || no "status signed: $out"
out=$($REL publish 0.1.0 2>&1); t=$(tok <<<"$out")
grep -q "^signature: signed and verified at .*; 2 asset(s) covered by the signed list $LN, name and sha256" <<<"$out" && grep -q "^assets (4)," <<<"$out" && grep -q "  $LN\$" <<<"$out" && grep -q "  $LN.sig\$" <<<"$out" \
  && ok "the plan shows the signature, attaches the list and its .sig, and every other asset is in the list" || no "signed plan: $out"
$REL publish 0.1.0 --plan "$t" --approved go > "$T/o" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(creates)" = 1 ] && grep -q "[^ ]*/\.release-upload\.[^/ ]*/b.zip [^ ]*/\.release-upload\.[^/ ]*/a.tar.gz [^ ]*/\.release-upload\.[^/ ]*/$LN [^ ]*/\.release-upload\.[^/ ]*/$LN.sig\$" "$T/gh.log" \
  && ok "signed: publish attaches the files, the list and its signature" || no "signed apply: rc=$rc $(cat "$T/o") $(cat "$T/gh.log")"
fi
# publish (and status) verify the owner's signature of the list again, now, from what is uploaded (lib/owner_sig.py verify(), namespace
# qargi-release-file/1, the owner signers file read at that moment): the record and matching digests are not enough. forge SIG|none puts SIG in place of the
# list's signature and rewrites the record to its digest, as anything that runs as this user could
SG=$T/root/qargi-home/owner_signers; keep=$T/keep; mkdir -p "$keep" "$T/forge"
# the owner signers file here is the fallback of the qargi home (the harness's scratch root has no etc/qargi/owner_signers): sign, status and publish say,
# once each, that it is unprotected
UNPROT="^warning: the owner signers file $SG is unprotected: not protected from this user (the file of the qargi home"
out=$($SIGN 2>&1); rc=$?
[ $rc = 0 ] && [ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "release sign says once that the owner signers file is unprotected" || no "sign unprotected: rc=$rc $out"
if owner_tools "the warning of an unprotected signers file at status and publish"; then
out=$($REL status 0.1.0 2>&1)
grep -q "^signature: signed and verified at" <<<"$out" && [ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "release status says once that the owner signers file is unprotected" || no "status unprotected: $out"
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(grep -c "$UNPROT" <<<"$out")" = 1 ] && ok "the publish plan says once that the owner signers file is unprotected" || no "publish unprotected: rc=$rc $out"
t=$(tok <<<"$out"); out=$($REL publish 0.1.0 --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(creates)" = 1 ] && grep -q "$UNPROT" <<<"$out" && ok "the publish apply says it too, and publishes" || no "publish apply unprotected: rc=$rc $out"
fi
cp -p "$LIST" "$LIST.sig" "$rec" "$SG" "$keep/"
forge() {
  local s=null
  if [ "$1" = none ]; then rm -f "$LIST.sig"; else cp "$1" "$LIST.sig"; s="\"$(digest "$1")\""; fi
  jq --argjson s "$s" --arg n "$LN" '.files[$n].sig_sha256 = $s' "$keep/${rec##*/}" > "$rec"
}
unforge() { cp "$keep/$LN" "$keep/$LN.sig" "$R/"; cp "$keep/${rec##*/}" "$rec"; cat "$keep/owner_signers" > "$SG"; setans '.owner.application="ssh:relpub-owner"'; }
keysign() { # KEY NAMESPACE FILE: a signature by the plain test key KEY over FILE in NAMESPACE, made with the real ssh-keygen (no agent); prints FILE.sig
  rm -f "$3.sig"; ssh-keygen -q -Y sign -f "$1" -n "$2" "$3" >/dev/null 2>&1 && echo "$3.sig"
}
refused_publish() { # WHAT PATTERN [ASSET...]: publish refuses with PATTERN in its words, before any plan token, and nothing is uploaded
  local what=$1 pat=$2; shift 2
  mode missing; out=$($REL publish 0.1.0 "$@" 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "awaiting signature: .*$pat" <<<"$out" && grep -q "nothing was published" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(creates)" = 0 ] \
    && ok "publish refuses $what: nothing is uploaded" || no "$what: rc=$rc $out"
}
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?
fp=$(ssh-keygen -l -f "$T/keys/owner.pub" | cut -d' ' -f2)
if owner_tools "what the publish plan says of the signature verified now"; then
[ $rc = 0 ] && grep -qF "the owner signature of the list verified now: ssh-ed25519 $fp (software key: no touch or PIN), against $SG (sha256 $(digest "$SG"))" <<<"$out" \
  && ok "the publish plan says the owner signature of the list was verified now, by which key, against which signers file" || no "verified now: rc=$rc $out"
fi
cp "$keep/$LN" "$T/forge/list"
forge none
refused_publish "a list whose signature is missing (the record says there is none)" "$LN.sig is missing"
out=$($REL status 0.1.0 2>&1); grep -q "^awaiting signature: the owner signature is not verified: $LN.sig is missing" <<<"$out" && ok "status says awaiting signature when the signature is missing" || no "status missing sig: $out"
if owner_tools "signatures that publish verifies again and refuses"; then
echo "other bytes" > "$T/forge/other"; forge "$(keysign "$T/keys/owner.plain" qargi-release-file/1 "$T/forge/other")"
refused_publish "a forged signature (the owner key's signature over other bytes)" "$LN: the owner signature is refused \[sig-invalid\]"
printf 'not a signature\n' > "$T/forge/junk.sig"; forge "$T/forge/junk.sig"
refused_publish "a signature file that is no SSH signature" "$LN: the owner signature is refused \[sig-armor\]"
forge "$(keysign "$T/keys/owner.plain" git "$T/forge/list")"
refused_publish "a signature of the owner key in another namespace (git)" "$LN: the owner signature is refused \[sig-namespace\]"
forge "$(keysign "$T/keys/stranger.plain" qargi-release-file/1 "$T/forge/list")"
refused_publish "a signature by a key the owner signers file does not list" "$LN: the owner signature is refused \[sig-key\]"
unforge
printf 'owner@test.invalid namespaces="qargi-release-file/1" %s\n' "$(cut -d' ' -f1,2 "$T/keys/stranger.pub")" > "$SG"
refused_publish "the owner's own signature once its key's line is removed from the signers file (the file is read at publish)" "\[sig-key\]: the key $fp is not listed"
out=$($REL status 0.1.0 2>&1); grep -q "^awaiting signature: $LN: the owner signature is refused \[sig-key\]" <<<"$out" && ok "status says awaiting signature when the key is no longer listed" || no "status unlisted: $out"
unforge
# a security key's signature of the list must report the touch and the PIN: the test-only sk credential of tests/conformance/check-record/skforge.py signs
# the very list, with the flags it is told (OpenSSH decides that the signature is good)
FORGE=$ROOT/tests/conformance/check-record/skforge.py
printf 'owner@test.invalid namespaces="qargi-release-file/1" %s\n' "$("$PYREAL" -I "$FORGE" pub sk-ed25519 ssh:relpub-owner)" > "$SG"
"$PYREAL" -I "$FORGE" sign sk-ed25519 ssh:relpub-owner qargi-release-file/1 0x05 7 < "$T/forge/list" > "$T/forge/sk-05.sig"
"$PYREAL" -I "$FORGE" sign sk-ed25519 ssh:relpub-owner qargi-release-file/1 0x01 8 < "$T/forge/list" > "$T/forge/sk-01.sig"
forge "$T/forge/sk-05.sig"
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "the owner signature of the list verified now: sk-ssh-ed25519@openssh.com SHA256:[^ ]* (touch and PIN)" <<<"$out" && ok "a security key's signature of the list with the touch and the PIN verifies" || no "sk 05: rc=$rc $out"
forge "$T/forge/sk-01.sig"
refused_publish "a security key's signature without the PIN (touch only)" "$LN: the owner signature is refused \[sig-flags\]"
unforge
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && grep -q "plan token" <<<"$out" && ok "with the signature as it was made, publish plans again" || no "restored: rc=$rc $out"
fi
unforge; mode missing
echo "tampered" >> "$LIST"
out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "$LN changed since it was signed" <<<"$out" && [ "$(creates)" = 0 ] && ok "publish refuses when the list changed after the signature" || no "tampered: rc=$rc $out"
out=$($REL status 0.1.0 2>&1); grep -q "^awaiting signature: $LN changed since it was signed" <<<"$out" && ok "status says awaiting signature again after the list changed" || no "status tampered: $out"
unforge; echo "forged" > "$LIST.sig"
out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "$LN.sig changed since it was recorded" <<<"$out" && ok "publish refuses when the signature file changed" || no "forged sig: rc=$rc $out"
unforge
# a list made for another tag object is not this release's: the tag made again (another object on the same commit) refuses the recorded list
git -C "$R" tag -f -a 0.1.0 -m "0.1.0 again" "$TCID" >/dev/null 2>&1; NEWOID=$(git -C "$R" rev-parse refs/tags/0.1.0)
out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && [ "$NEWOID" != "$TOID" ] && grep -q "awaiting signature: the list $LN was signed for the tag object $TOID, and the tag 0.1.0 is now the object $NEWOID" <<<"$out" && [ "$(creates)" = 0 ] \
  && ok "a list signed for another tag object is refused by publish" || no "other tag object: rc=$rc $out"
git -C "$R" update-ref refs/tags/0.1.0 "$TOID"
# a key the owner signers file does not list for qargi-release-file/1 signs nothing: refused before the key tool is asked, nothing recorded as signed
setans ".release.sign.key=\"$T/keys/stranger\""; rm -f "$T/standin/standin-record.json"
out=$($SIGN 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the owner signature is refused \[" <<<"$out" && grep -q "signing failed: nothing is recorded as signed" <<<"$out" && [ ! -e "$T/standin/standin-record.json" ] \
  && [ ! -e "$LIST.sig" ] && [ "$(jq -r '.result' "$rec")" = sign-failed ] && ok "a key that is not the owner's listed key is refused: no signature, nothing recorded as signed" || no "stranger key: rc=$rc $out"
setans ".release.sign.key=\"$T/keys/owner\""
# release.sign.verify_command runs after the signing, confined: a minimal environment (no agent socket, no HOME of this user), stdin not a terminal, its output
# shown through a pipe; with bwrap on the host also no device but the standard ones and the signed files read-only
setans '.release.sign.verify_command=["sh","-c","env; [ -t 0 ] && echo stdin-tty || echo stdin-no-tty; ls /dev; (: > dist/written) 2>/dev/null && echo files-writable || echo files-read-only"]'
out=$(SSH_AUTH_SOCK=$T/agent.sock SSH_ASKPASS=/bin/false $SIGN 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^  | PATH=/usr/bin:/bin" <<<"$out" && ! grep -q "^  | SSH_\|^  | GIT_\|^  | QARGI_\|^  | HOME=$HOME" <<<"$out" && grep -q "^  | stdin-no-tty" <<<"$out" \
  && [ "$(jq -r '.result' "$rec")" = ok ] && ok "verify_command runs with a minimal environment and no terminal, its output shown" || no "verify confined: rc=$rc $out"
if grep -q "verify_command runs in a sandbox (bwrap)" <<<"$out"; then
  grep -q "^  | files-read-only" <<<"$out" && [ ! -e "$R/dist/written" ] && ! grep -qx "  | hidraw[0-9]*" <<<"$out" && ok "under bwrap the signed files are read-only and no security key device is there" || no "sandboxed verify: $out"
else
  grep -q "without a sandbox" <<<"$out" && grep -q "reach the device nodes" <<<"$out" && ok "without bwrap the output says that verify_command can still reach this user's files and the device nodes" || no "unsandboxed verify: $out"
  rm -f "$R/dist/written"
fi
# every asset but the list and its .sig must be in the signed list by its name and sha256, and nothing else is uploaded
setans ".release.sign.verify_command=[\"test\",\"-s\",\"$LN.sig\"]"
$SIGN >/dev/null 2>&1 || no "(setup) sign the list"
mode missing
out=$($REL publish 0.1.0 --asset dist/SHA256SUMS 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the asset SHA256SUMS is not in the signed list $LN: with a signed list, only what it lists is uploaded" <<<"$out" && ! grep -q "plan token" <<<"$out" && [ "$(creates)" = 0 ] \
  && ok "publish refuses an asset that is not in the signed list: nothing is uploaded" || no "not listed: rc=$rc $out"
cp "$R/dist/a.tar.gz" "$T/a.keep"; echo "other bytes" >> "$R/dist/a.tar.gz"
out=$($REL publish 0.1.0 2>&1); rc=$?
[ $rc = 1 ] && grep -q "the asset a.tar.gz has sha256 [0-9a-f]*, and the signed list $LN lists $(digest "$T/a.keep")" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && ok "an asset whose bytes are not the ones the signed list names is refused, though the list and its signature are unchanged" || no "digest differs: rc=$rc $out"
cp "$T/a.keep" "$R/dist/a.tar.gz"; mkdir -p "$R/other"; echo "not the signed one" > "$R/other/$LN"
out=$($REL publish 0.1.0 --asset "other/$LN" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "have the same base name $LN" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "an asset named like the list cannot be uploaded beside it" || no "same name: rc=$rc $out"
rm -rf "$R/other"

# --- the list signed on the owner's signing machine: release sign --request, then --signature FILE (no terminal, no key on this host)
REQD=$T/s/sign-requests/relpub-0.1.0-files; LREQ=$T/s/release/relpub-0.1.0.sign-request.json; PL=$REQD/$LN
cp -p "$LIST" "$T/list.before"; cp -p "$LIST.sig" "$T/sig.before"; cp -p "$rec" "$T/rec.before"
# the owner answer owner.signing is request from here to the end of the file: no key signs here, and the request and the signature below are not affected
# (the signing with release.sign.key above ran with the answer absent). The refusal comes before the terminal, the key file and the signing tool are looked at
rm -f "$T/standin/standin-record.json"; cp "$T/c/projects/relpub.json" "$T/relpub.nosigning"; setans '.owner.signing = "request"'
out=$($SIGN 2>&1); rc=$?; o2=$($REL sign 0.1.0 2>&1 </dev/null); rc2=$?
cp "$T/c/projects/relpub.json" "$T/relpub.request"; setans '.release.sign.key = "/nonexistent/owner-key"'; o3=$($REL sign 0.1.0 2>&1 </dev/null); rc3=$?; cp "$T/relpub.request" "$T/c/projects/relpub.json"
[ $rc = 1 ] && [ $rc2 = 1 ] && [ $rc3 = 1 ] && [ "$(grep -c "refused \[sign-on-host-off\] release sign does not sign with a key on this host: owner.signing is request" <<<"$out$o2$o3")" = 3 ] \
  && grep -q -- "--request" <<<"$o2" && grep -q -- "--signature FILE" <<<"$o2" && ! grep -q "needs a terminal\|is not a file\|an owner signature is asked for" <<<"$out$o2$o3" \
  && cmp -s "$LIST" "$T/list.before" && cmp -s "$LIST.sig" "$T/sig.before" && cmp -s "$rec" "$T/rec.before" && [ ! -e "$T/standin/standin-record.json" ] \
  && ok "owner.signing request: release sign with release.sign.key is refused (sign-on-host-off, exit 1, naming --request and --signature FILE), with or without a terminal and before the key is looked at; nothing signed or written" \
  || no "owner.signing request, sign: rc=$rc $out / rc=$rc2 $o2 / rc=$rc3 $o3"
out=$($REL sign 0.1.0 --request 2>&1 </dev/null); rc=$?
[ $rc = 0 ] && [ "$(stat -c %a "$REQD")" = 700 ] && [ -f "$PL" ] && [ -f "$PL.request" ] && [ "$(stat -c %a "$LREQ")" = 600 ] && cmp -s "$LIST" "$T/list.before" && cmp -s "$LIST.sig" "$T/sig.before" && cmp -s "$rec" "$T/rec.before" \
  && grep -q "^the signature request of the release files of relpub 0.1.0 is written: $REQD\$" <<<"$out" && grep -q "key         none here: signed elsewhere" <<<"$out" && grep -q "^next: qargi release sign 0.1.0 --signature FILE" <<<"$out" \
  && grep -q '"verb":"release:sign-request"' "$T/s/audit.log" && ok "--request (no terminal, no key) writes the list and its request in a directory of mode 0700, records it, and changes nothing beside the release files" || no "request: rc=$rc $out"
pcreated=$(sed -n 's/^created //p' "$PL.request"); expect_list "$pcreated" "$T/pl.expect"
cmp -s "$PL" "$T/pl.expect" && [ "$(sed -n 's/^payload-sha256 //p' "$PL.request")" = "$(digest "$PL")" ] && [ "$(jq -r .payload_sha256 "$LREQ")" = "$(digest "$PL")" ] \
  && ok "the payload is the list, byte for byte (its time is the request's), and the request and its record name its sha256" || no "payload: $(diff "$PL" "$T/pl.expect")"
(cd "$R/dist" && sha256sum -c --quiet "$PL" >/dev/null 2>&1) && ok "sha256sum -c passes on the payload" || no "sha256sum -c payload"
# the request as the checker on the signing machine reads it (bin/qargi-sign-check, kind release-files), against a remote that has the tag
"$PYREAL" -I - "$ROOT/bin/qargi-sign-check" "$REQD" "$TOID" "$TCID" <<'PY' && ok "bin/qargi-sign-check parses the request (every line, in its order) and finds the payload's sha256" || no "the checker cannot parse the request: $(cat "$PL.request")"
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("qargi_sign_check", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(m)
req, payload = m.load(sys.argv[2])
sys.exit(not (req["kind"] == "release-files" and req["project"] == "relpub" and req["version"] == "0.1.0" and req["release-kind"] == "release"
              and req["namespace"] == "qargi-release-file/1" and req["requires"] == "touch+pin" and req["principal"] == "owner@test.invalid"
              and req["application"] == "ssh:relpub-owner" and req["tag-object"] == sys.argv[3] and req["commit"] == sys.argv[4] and req["files"] == "2"
              and req["payload-file"] == "relpub-0.1.0.SHA256SUMS"))
PY
git -C "$R" push -q origin master refs/tags/0.1.0 >/dev/null 2>&1
out=$("$ROOT/bin/qargi-sign-check" check "$REQD" --remote "$T/origin.git" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "^PASS: payload sha256 $(digest "$PL")" <<<"$out" && grep -q "^file       $(digest "$R/dist/b.zip")  b.zip" <<<"$out" && grep -q "ssh-keygen -Y sign -f STUB -n qargi-release-file/1 $LN" <<<"$out" \
  && ok "bin/qargi-sign-check check passes on the request against the remote" || no "checker: rc=$rc $out"
cp "$PL" "$T/pl.1"; cp "$PL.request" "$T/plr.1"
out=$($REL sign 0.1.0 --request 2>&1 </dev/null); rc=$?
[ $rc = 0 ] && cmp -s "$PL" "$T/pl.1" && cmp -s "$PL.request" "$T/plr.1" && grep -q "is open already, shown again as it was written" <<<"$out" && ok "--request again gives the identical bytes" || no "request twice: rc=$rc $out"
mv "$rec" "$T/rec.away"; out=$($REL status 0.1.0 2>&1); mv "$T/rec.away" "$rec"
grep -q "^awaiting signature: no signature is recorded" <<<"$out" && grep -q "^  a signature request of the list is open (payload sha256 $(digest "$PL"), expires 20.*, in $REQD): qargi release sign 0.1.0 --signature FILE" <<<"$out" \
  && ok "status, awaiting the signature, says the request is open" || no "status request: $out"
grep -q "^0.1.0 is ready for signing: qargi release sign 0.1.0 --request, then --signature FILE\$" <<<"$out" && ! grep -q "^0.1.0 is ready for signing: qargi release sign 0.1.0\$" <<<"$out" \
  && ok "owner.signing request: status names --request, then --signature FILE as the way to sign, and not the plain command" || no "status ready, request: $out"
mv "$rec" "$T/rec.away"; out=$($REL publish 0.1.0 2>&1); rc=$?; mv "$T/rec.away" "$rec"
[ $rc = 1 ] && grep -q "awaiting signature: no signature is recorded. Sign 0.1.0 first (on your signing machine: qargi release sign 0.1.0 --request, then --signature FILE); nothing was published" <<<"$out" \
  && ! grep -q "in your terminal" <<<"$out" && [ "$(creates)" = 0 ] \
  && ok "owner.signing request: publish, awaiting the signature, names only --request, then --signature FILE" || no "publish hint, request: rc=$rc $out"
# the owner signs the payload alone, on the signing machine: plain ssh-keygen -Y sign over a copy of it in another directory
LAP=$T/laptop; mkdir -p "$LAP"; cp "$PL" "$LAP/"
lsign() { rm -f "$1.sig"; env -i PATH=/usr/bin:/bin HOME="$LAP" LANG=C ssh-keygen -q -Y sign -f "${2:-$T/keys/owner.plain}" -n qargi-release-file/1 "$1" >/dev/null 2>&1 && printf '%s\n' "$1.sig"; }
GOOD=$(lsign "$LAP/$LN"); cp "$GOOD" "$T/good.sig"; GOOD=$T/good.sig
SIGR() { $REL sign 0.1.0 --signature "$1" 2>&1 </dev/null; }
untouched() { cmp -s "$LIST" "$T/list.before" && cmp -s "$LIST.sig" "$T/sig.before" && cmp -s "$rec" "$T/rec.before" && [ "$(jq -r '.used_at // empty' "$LREQ")" = '' ]; }
out=$($REL sign 0.1.0 --request --signature "$GOOD" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "exclude each other" <<<"$out" && untouched && ok "--request and --signature exclude each other (exit 2)" || no "both: rc=$rc $out"
out=$($REL sign 0.1.0 --request --renew 2>&1); rc=$?
[ $rc = 2 ] && grep -q -- "--renew belongs to release sign-tag" <<<"$out" && ok "--renew belongs to release sign-tag" || no "renew: rc=$rc $out"
out=$(QARGI_NESTED=1 $REL sign 0.1.0 --signature "$GOOD" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "not available in a member run or a nested call" <<<"$out" && untouched && ok "--signature is refused in a nested call (exit 2)" || no "nested: rc=$rc $out"
# a listed file changed between the request and the signature
cp "$R/dist/b.zip" "$T/b.keep"; echo "more" >> "$R/dist/b.zip"
out=$(SIGR "$GOOD"); rc=$?; cp "$T/b.keep" "$R/dist/b.zip"
[ $rc = 1 ] && grep -q "the owner signature is refused \[sign-request-stale\]: b.zip changed since the list was made" <<<"$out" && grep -q "nothing was signed or recorded" <<<"$out" && untouched \
  && ok "a file changed between the request and the signature: sign-request-stale, nothing signed" || no "stale file: rc=$rc $out"
# the tag made again (another tag object) after the request
git -C "$R" tag -f -a 0.1.0 -m "0.1.0 again" "$TCID" >/dev/null 2>&1
out=$(SIGR "$GOOD"); rc=$?; git -C "$R" update-ref refs/tags/0.1.0 "$TOID"
[ $rc = 1 ] && grep -q "\[sign-request-stale\]: the list was made for the tag object $TOID on $TCID, and the tag 0.1.0 is now the object" <<<"$out" && untouched \
  && ok "a request made for another tag object: sign-request-stale, nothing signed" || no "stale tag: rc=$rc $out"
cp "$LREQ" "$T/lreq.keep"
jq '.created = "2001-01-01T00:00:00Z"' "$T/lreq.keep" > "$LREQ"
out=$(SIGR "$GOOD"); rc=$?; cp "$T/lreq.keep" "$LREQ"
[ $rc = 1 ] && grep -q "\[sign-request-mismatch\]" <<<"$out" && untouched && ok "a request record altered after the request: sign-request-mismatch, the good signature not used" || no "mismatch: rc=$rc $out"
# the list's created time, which the owner signs, bounds the signature's age whatever the record's expiry says: 73 hours old, with the record's payload
# digest made to match the list of that time and its expiry still ahead, it is refused before the signature is looked at
c73=$(date -u -d '-73 hours' +%Y-%m-%dT%H:%M:%SZ); s73=$(sed "s/^# created .*/# created $c73/" "$PL" | sha256sum | cut -c1-64)
jq --arg c "$c73" --arg s "$s73" '.created = $c | .payload_sha256 = $s' "$T/lreq.keep" > "$LREQ"
out=$(SIGR "$GOOD"); rc=$?; cp "$T/lreq.keep" "$LREQ"
[ $rc = 1 ] && grep -q "\[sign-request-expired\]: the created time of the list, $c73, is over 72 hours ago" <<<"$out" && untouched \
  && ok "a list created over 72 hours ago: sign-request-expired, though the record's expiry is ahead" || no "old list: rc=$rc $out"
jq '.expires = "2001-01-01T00:00:00Z"' "$T/lreq.keep" > "$LREQ"
out=$(SIGR "$GOOD"); rc=$?; mv "$rec" "$T/rec.away"; o2=$($REL status 0.1.0 2>&1); mv "$T/rec.away" "$rec"; cp "$T/lreq.keep" "$LREQ"
[ $rc = 1 ] && grep -q "\[sign-request-expired\]" <<<"$out" && untouched && grep -q "^  the signature request of the list expired at 2001-01-01T00:00:00Z" <<<"$o2" \
  && ok "an expired request: sign-request-expired, and status says it expired" || no "expired: rc=$rc $out / $o2"
mv "$LREQ" "$T/lreq.away"
out=$(SIGR "$GOOD"); rc=$?; mv "$T/lreq.away" "$LREQ"
[ $rc = 1 ] && grep -q "\[sign-request-none\]: the release files of relpub 0.1.0 have no signature request" <<<"$out" && untouched && ok "no request: sign-request-none" || no "none: rc=$rc $out"
cp "$LAP/$LN" "$LAP/s.list"; STR=$(lsign "$LAP/s.list" "$T/keys/stranger.plain")
echo "other bytes" > "$LAP/other"; OTHER=$(lsign "$LAP/other")
out=$(SIGR "$STR"); rc=$?
[ $rc = 1 ] && grep -q "\[sig-key\]" <<<"$out" && untouched && ok "a signature of the payload by a key the owner signers file does not list: sig-key" || no "stranger request: rc=$rc $out"
out=$(SIGR "$OTHER"); rc=$?
[ $rc = 1 ] && grep -q "\[sig-invalid\].*the signature is not of the open request (payload sha256 $(digest "$PL")" <<<"$out" && untouched && ok "the owner's signature of other bytes: sig-invalid, with the request it is not of" || no "other bytes: rc=$rc $out"
# --request and --signature FILE need no release.sign.key (a key signs only on this host, and under owner.signing request none does): release.sign is {} when every
# signature is made elsewhere. The open request is set aside, so that --request writes a fresh one with no key in the answers; release.sign itself stays required
cp "$T/c/projects/relpub.json" "$T/relpub.withkey"; mkdir "$T/aside"; mv "$REQD" "$T/aside/files"; mv "$LREQ" "$T/aside/lreq.json"
setans '.release.sign |= del(.key)'
out=$($REL sign 0.1.0 --request 2>&1 </dev/null); rc=$?
[ $rc = 0 ] && [ -f "$PL" ] && [ -f "$PL.request" ] && [ "$(stat -c %a "$LREQ")" = 600 ] && grep -q "^the signature request of the release files of relpub 0.1.0 is written: $REQD\$" <<<"$out" \
  && grep -q "^next: qargi release sign 0.1.0 --signature FILE" <<<"$out" && ! grep -q "release.sign.key\|is not set" <<<"$out" && cmp -s "$LIST" "$T/list.before" && cmp -s "$LIST.sig" "$T/sig.before" && cmp -s "$rec" "$T/rec.before" \
  && ok "owner.signing request, no release.sign.key (release.sign is {}): --request writes the list and its request, as with a key" || no "request without a key: rc=$rc $out"
out=$(SIGR "$OTHER"); rc=$?
[ $rc = 1 ] && grep -q "\[sig-invalid\]" <<<"$out" && ! grep -q "release.sign.key\|is not set\|not enabled" <<<"$out" && untouched \
  && ok "owner.signing request, no release.sign.key: --signature FILE is judged on the signature alone (sig-invalid for other bytes), not on the key answer" || no "signature without a key: rc=$rc $out"
out=$($REL sign 0.1.0 2>&1 </dev/null); rc=$?
[ $rc = 1 ] && grep -q "refused \[sign-on-host-off\]" <<<"$out" && ok "owner.signing request, no release.sign.key: signing here is still refused (sign-on-host-off)" || no "no key, sign here: rc=$rc $out"
setans 'del(.release.sign)'; out=$($REL sign 0.1.0 --request 2>&1 </dev/null); rc=$?
[ $rc = 2 ] && grep -q "signing is not enabled for this project" <<<"$out" && untouched && ok "without release.sign (not even {}) the project does not sign: --request is refused (exit 2)" || no "no release.sign: rc=$rc $out"
cp "$T/relpub.withkey" "$T/c/projects/relpub.json"; rm -rf "$REQD" "$LREQ"; mv "$T/aside/files" "$REQD"; mv "$T/aside/lreq.json" "$LREQ"
# the owner's signature of the payload: the list and its .sig written beside the files, recorded with origin request, and the request's directory
# removed. Before it, a move of the lead would lose the open request (lead move-check lists it); after it, nothing of the request is listed
mc_requests() { $DA lead move-check --project relpub --json 2>/dev/null | jq -r '[.lost[] | select(.what | test("sign-requests"))] | length'; }
[ "$(mc_requests)" = 1 ] && ok "lead move-check lists the open request of the release files before its signature is taken in" || no "move-check before: $($DA lead move-check --project relpub 2>&1)"
cp "$PL" "$T/pl.taken"
out=$(SIGR "$GOOD"); rc=$?
[ $rc = 0 ] && [ ! -e "$REQD" ] && [ -f "$LREQ" ] && [ "$(mc_requests)" = 0 ] && ok "the signature taken in removes the request's directory (the record keeps used_at), and lead move-check lists nothing of it" \
  || no "request directory after the signature: rc=$rc $(ls -la "$REQD" 2>&1 | head -3) $($DA lead move-check --project relpub 2>&1 | grep sign-requests)"
[ $rc = 0 ] && cmp -s "$LIST" "$T/pl.taken" && ssh-keygen -Y verify -f "$SG" -I owner@test.invalid -n qargi-release-file/1 -s "$LIST.sig" < "$LIST" >/dev/null 2>&1 \
  && [ "$(jq -r '.result' "$rec")" = ok ] && [ "$(jq -r '.origin' "$rec")" = request ] && [ "$(jq -r '.owner.origin' "$rec")" = request ] && [ "$(jq -r '.owner.payload_sha256' "$rec")" = "$(digest "$T/pl.taken")" ] \
  && [ -n "$(jq -r '.used_at // empty' "$LREQ")" ] && grep -q "took in the owner's signature of the list $LN" <<<"$out" && grep -q '"verb":"release:sign".*by request' "$T/s/audit.log" \
  && ok "--signature FILE takes the owner's signature in: the list and its .sig beside the files, recorded with origin request, the request used" || no "signature: rc=$rc $out"
mode missing; out=$($REL publish 0.1.0 2>&1); rc=$?
if owner_tools "publish of a list signed elsewhere"; then
[ $rc = 0 ] && grep -q "^signature: signed and verified at .* (the list $LN of 2 file(s), signed elsewhere, by request)" <<<"$out" && grep -q "plan token" <<<"$out" && ok "publish takes the list signed elsewhere" || no "publish by request: rc=$rc $out"
fi
cp -p "$rec" "$T/rec.signed"
out=$(SIGR "$GOOD"); rc=$?
[ $rc = 0 ] && grep -q "is signed already with this signature" <<<"$out" && cmp -s "$rec" "$T/rec.signed" && ok "the same signature again verifies and changes nothing" || no "again: rc=$rc $out"
out=$(SIGR "$OTHER"); rc=$?
[ $rc = 1 ] && grep -q "\[sign-request-used\]" <<<"$out" && cmp -s "$rec" "$T/rec.signed" && ok "another signature of a request taken in already: sign-request-used, nothing changed" || no "used: rc=$rc $out"
cd "$ROOT" || exit 1
shellcheck -x -S warning tests/test_release_publish.sh >/dev/null 2>&1 && ok "shellcheck clean" || no "shellcheck"
rm -rf "$T"; exit $fail
