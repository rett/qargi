#!/usr/bin/env bash
# lib/changelog_section.sh: the notes of one version, and a loud failure when there are none.
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
S=lib/changelog_section.sh
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT
fail=0; ok() { echo "ok   $1"; }; no() { echo "FAIL $1"; fail=1; }
cat > "$T/c.md" <<'MD'
# Changelog

## [Unreleased]

### Added
- not yet

## [1.2.0] - 2026-01-02

### Added
- the new thing

### Fixed
- the old thing

## [1.1.0] - 2026-01-01
- earlier

## [1.0.0] - 2025-12-01

## [0.9.0] - 2025-11-01
- last
MD
out=$(bash $S 1.2.0 "$T/c.md"); rc=$?
[ $rc = 0 ] && [ "$(head -1 <<<"$out")" = "### Added" ] && [ "$(tail -1 <<<"$out")" = "- the old thing" ] && ! grep -q "earlier\|not yet" <<<"$out" && ok "the section of a version, without the neighbours and without blank lines at the ends" || no "1.2.0: rc=$rc $out"
out=$(bash $S 1.1.0 "$T/c.md"); [ "$out" = "- earlier" ] && ok "a section of one line" || no "1.1.0: $out"
out=$(bash $S 0.9.0 "$T/c.md"); [ "$out" = "- last" ] && ok "the last section" || no "0.9.0: $out"
bash $S 1.0.0 "$T/c.md" >/dev/null 2>&1; [ $? = 1 ] && ok "an empty section is refused" || no "empty section"
bash $S 9.9.9 "$T/c.md" >/dev/null 2>&1; [ $? = 1 ] && ok "a missing version is refused" || no "missing version"
bash $S 1.2 "$T/c.md" >/dev/null 2>&1; [ $? = 1 ] && ok "a prefix of a version is not a match" || no "prefix match"
bash $S >/dev/null 2>&1; [ $? = 2 ] && ok "no argument is a usage error" || no "usage"
out=$(bash $S 0.2.0 CHANGELOG.md 2>&1); [ $? = 0 ] && [ -n "$out" ] && ok "the repository's own 0.2.0 section is found" || no "own changelog: $out"
cat > "$T/t.md" <<'MD'
# Changes

## 1.2.0 (2026-01-02)

### Added
- templated new

## 1.2.01 (2026-01-01)
- not this one

# Older

## 1.1.0 (2025-12-01)
- other
MD
H='## {version} ({date})'
out=$(bash $S 1.2.0 "$T/t.md" "$H"); [ $? = 0 ] && [ "$(head -1 <<<"$out")" = "### Added" ] && [ "$(tail -1 <<<"$out")" = "- templated new" ] && ok "a heading template finds the section, whatever the heading looks like" || no "template 1.2.0: $out"
bash $S 1.2 "$T/t.md" "$H" >/dev/null 2>&1; [ $? = 1 ] && ok "a template match is not a prefix of a longer version" || no "template prefix"
bash $S 1.2.0 "$T/c.md" "$H" >/dev/null 2>&1; [ $? = 1 ] && ok "a heading the template does not describe is not found" || no "template mismatch"
out=$(bash $S 1.2.0 "$T/c.md" '## [{version}] - {date}'); [ "$(tail -1 <<<"$out")" = "- the old thing" ] && ok "the Keep a Changelog template reads a Keep a Changelog file" || no "kac template: $out"
out=$(bash $S 1.2.0 "$T/t.md" '# {version} ({date})' 2>&1); [ $? = 1 ] && ok "a template of another level does not match" || no "level: $out"
grep -q "tags:" .github/workflows/release.yml && grep -q "verify-tag" .github/workflows/release.yml && grep -q "is-ancestor" .github/workflows/release.yml && ok "the workflow runs on tags, verifies the tag and checks master" || no "workflow shape"
# lib/release_layout.py merged-section, the check of release finish: on master the released section of the merge is the tag's byte for byte, blank lines included;
# on develop the entries the merge adds are moved, with the blank lines inside them and beside them, when what is left is the tag's section exactly
L=lib/release_layout.py; echo '{}' > "$T/af.json"
cat > "$T/tag.md" <<'MD'
# Changelog

## [Unreleased]

## [0.2.0] - 2026-03-04

### Added
- a thing

  its second paragraph

### Fixed
- a fix

## [0.1.0] - 2026-01-01
- first
MD
ms() { rm -f "$T/new.md"; python3 -I "$L" merged-section "$T/tag.md" "$1" 0.2.0 "$T/af.json" "$T/new.md" "$2"; }
cp "$T/tag.md" "$T/same.md"
for mode in refuse move; do out=$(ms "$T/same.md" $mode); rc=$?; [ $rc = 0 ] && [ -z "$out" ] && ok "merged-section $mode: the same section is accepted" || no "same section $mode: rc=$rc $out"; done
awk '!(prev == "- a thing" && $0 == "") { print } { prev = $0 }' "$T/tag.md" > "$T/noblank.md"
for mode in refuse move; do
  out=$(ms "$T/noblank.md" $mode); rc=$?
  [ $rc = 1 ] && grep -q "^why	.*blank lines" <<<"$out" && [ ! -e "$T/new.md" ] && ok "merged-section $mode: a blank line removed between two paragraphs of the section is refused" || no "removed blank line, $mode: rc=$rc $out"
done
awk '{ print } $0 == "- a fix" { print "- a develop fix"; print ""; print "  its own second paragraph" }' "$T/tag.md" > "$T/twopara.md"
out=$(ms "$T/twopara.md" move); rc=$?
want=$(printf '## [Unreleased]\n\n### Fixed\n- a develop fix\n\n  its own second paragraph\n\n## [0.2.0] - 2026-03-04')
[ $rc = 3 ] && [ "$out" = "$(printf 'moved\t### Fixed\t- a develop fix')" ] && [ "$(sed -n '/^## \[Unreleased\]/,/^## \[0\.2\.0\]/p' "$T/new.md")" = "$want" ] \
  && cmp -s <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/new.md") <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/tag.md") \
  && ok "merged-section move: an added entry of two paragraphs goes under the unreleased heading whole, and the section is the tag's" || no "two-paragraph entry: rc=$rc $out; $(cat "$T/new.md" 2>&1)"
out=$(ms "$T/twopara.md" refuse); rc=$?
[ $rc = 1 ] && grep -q "^added	- a develop fix$" <<<"$out" && ok "merged-section refuse: the same entry on master is refused" || no "two-paragraph entry, refuse: rc=$rc $out"
awk '{ print } $0 == "- a fix" { print ""; print "- a loose fix" }' "$T/tag.md" > "$T/loose.md"
out=$(ms "$T/loose.md" move); rc=$?
[ $rc = 3 ] && cmp -s <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/new.md") <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/tag.md") && ok "merged-section move: an added entry with a blank line before it takes that separator along" || no "loose entry: rc=$rc $out"
awk '!(prev == "- a thing" && $0 == "") { print } { prev = $0 } $0 == "- a fix" { print "- a develop fix" }' "$T/tag.md" > "$T/both.md"
out=$(ms "$T/both.md" move); rc=$?
[ $rc = 1 ] && grep -q "^why	" <<<"$out" && [ ! -e "$T/new.md" ] && ok "merged-section move: an added entry beside a blank line removed elsewhere in the section is refused" || no "entry and a removed blank line: rc=$rc $out"
awk '{ print } $0 == "- a thing" { print "" }' "$T/tag.md" > "$T/extrablank.md"
out=$(ms "$T/extrablank.md" move); rc=$?
[ $rc = 1 ] && [ ! -e "$T/new.md" ] && ok "merged-section move: a blank line added with no entry is refused" || no "added blank line: rc=$rc $out"
# a tagged changelog with no released section of the version holds the merge to nothing: exit 4 and a why line, in either mode, and nothing is written
sed '/^## \[0\.2\.0\]/d' "$T/tag.md" > "$T/nosection.md"
for mode in refuse move; do
  rm -f "$T/new.md"; out=$(python3 -I "$L" merged-section "$T/nosection.md" "$T/same.md" 0.2.0 "$T/af.json" "$T/new.md" $mode); rc=$?
  [ $rc = 4 ] && grep -q "^why	the tagged changelog has no released section of 0.2.0$" <<<"$out" && [ ! -e "$T/new.md" ] \
    && ok "merged-section $mode: a tagged changelog without the released section exits 4 (nothing to hold the merge to)" || no "tag without the section, $mode: rc=$rc $out"
done
# a heading inside a fenced code block is an example, not a heading: the released section goes on past it, so an entry after the example that the merge drops is
# missing (it was not seen); and a version heading that is only in an example is no released section (has-section 1, section-empty 2)
printf '# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-03-04\n\n### Added\n- a thing, with an example:\n\n```\n## Example\n```\n\n- Fixed data loss\n\n## [0.1.0] - 2026-01-01\n- first\n' > "$T/fenced.md"
grep -vx -- '- Fixed data loss' "$T/fenced.md" > "$T/fenced-lost.md"
rm -f "$T/new.md"; out=$(python3 -I "$L" merged-section "$T/fenced.md" "$T/fenced-lost.md" 0.2.0 "$T/af.json" "$T/new.md" refuse); rc=$?
[ $rc = 1 ] && grep -q "^missing	- Fixed data loss$" <<<"$out" && ok "merged-section: a heading in a fenced example does not end the released section, so an entry after it that the merge drops is refused" || no "fenced heading in the section: rc=$rc $out"
printf '# Changelog\n\n## [Unreleased]\n\n- an entry, with an example of a release heading:\n\n```\n## [0.2.0] - 2026-03-04\n- not released\n```\n\n## [0.1.0] - 2026-01-01\n- first\n' > "$T/fenced-only.md"
python3 -I "$L" has-section "$T/fenced-only.md" 0.2.0 "$T/af.json"; rc1=$?
python3 -I "$L" section-empty "$T/fenced-only.md" 0.2.0 "$T/af.json"; rc2=$?
python3 -I "$L" has-section "$T/fenced.md" 0.2.0 "$T/af.json"; rc3=$?
[ $rc1 = 1 ] && [ $rc2 = 2 ] && [ $rc3 = 0 ] && ok "has-section and section-empty: a version heading only in a fenced example is no released section" || no "fenced-only heading: has-section $rc1 section-empty $rc2 (real section $rc3)"
# fences as CommonMark reads them: a tilde fence, and a fence of four backticks that holds a line of three (which does not close it), hide the heading of an example,
# so an entry after it that the merge drops is refused; a line of three backticks indented four spaces is indented code, no fence, and hides nothing
for kind in tilde four; do
  if [ $kind = tilde ]; then body='~~~\n## Example\n~~~'; else body='````\n```\n## Example\n```\n````'; fi
  printf "# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-03-04\n\n### Fixed\n- a fix, with an example:\n\n$body\n\n- Fixed data loss\n\n## [0.1.0] - 2026-01-01\n- first\n" > "$T/f-$kind.md"
  grep -vx -- '- Fixed data loss' "$T/f-$kind.md" > "$T/f-$kind-lost.md"
  rm -f "$T/new.md"; out=$(python3 -I "$L" merged-section "$T/f-$kind.md" "$T/f-$kind-lost.md" 0.2.0 "$T/af.json" "$T/new.md" refuse); rc=$?
  [ $rc = 1 ] && grep -q "^missing	- Fixed data loss$" <<<"$out" && ok "merged-section: a $kind fence hides the heading of its example, and the entry after it that the merge drops is refused" || no "$kind fence: rc=$rc $out"
done
printf '# Changelog\n\n## [Unreleased]\n\n- an entry with indented code:\n\n    ```\n\n## [0.2.0] - 2026-03-04\n\n- the release\n' > "$T/f-indented.md"
python3 -I "$L" has-section "$T/f-indented.md" 0.2.0 "$T/af.json"; rc1=$?
python3 -I "$L" section-empty "$T/f-indented.md" 0.2.0 "$T/af.json"; rc2=$?
[ $rc1 = 0 ] && [ $rc2 = 0 ] && ok "has-section and section-empty: a line of backticks indented four spaces is code, not a fence, and the dated heading after it is found" || no "indented backticks: has-section $rc1 section-empty $rc2"
python3 -I - "$PWD/lib" <<'P' && ok "headings_of_level: headings in tilde and four-backtick fences are left out, a heading after indented backticks is kept" || no "headings_of_level with CommonMark fences"
import sys
sys.path.insert(0, sys.argv[1])
from release_layout import headings_of_level as h
t = "## a\n~~~\n## b\n~~~\n````\n```\n## c\n```\n````\n    ```\n## d\n"
sys.exit(0 if [x[1] for x in h(t, 2)] == ["## a", "## d"] and h(t, 2)[1][0] == t.index("## d") else 1)
P
# a fence opened on a list-item or block-quote line belongs to that container: its closer, indented to the item's content, closes it and opens nothing, so the dated
# heading after it is found (the closer was read as an opener that hid the rest of the file); a line that leaves the container ends the fence with it
python3 -I - "$PWD/lib" <<'P' && ok "released_span: a fence on a list-item or block-quote line is closed in its container, and the dated heading after it is found at its own offset" || no "released_span with fences in containers"
import sys
sys.path.insert(0, sys.argv[1])
from release_layout import released_span, headings_of_level, DEFAULT_RELEASED
cases = [
    "- ~~~sh\n  echo hello\n  ~~~\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "- ```sh\n  echo hello\n  ```\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "1. ~~~\n   ## [0.3.18] - 2026-01-01\n   ~~~\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "* ````\n  ```\n  ````\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "- a\n  - ~~~\n    x\n\n    ~~~\n## [0.3.18] - 2026-12-04\n- notes\n",
    "> ~~~\n> ## [0.3.18] - 2026-01-01\n> ~~~\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "> - ~~~\n>   x\n>   ~~~\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "- ~~~\n  x\n## [0.3.18] - 2026-12-04\n- notes\n",
    "> ~~~\n> x\n\n## [0.3.18] - 2026-12-04\n- notes\n",
    "- ~~~sh\r\n  echo hello\r\n  ~~~\r\n\r\n## [0.3.18] - 2026-12-04\r\n- notes\r\n",
]
bad = []
for t in cases:
    s = released_span(t, DEFAULT_RELEASED, "0.3.18")
    if s is None or s[0] != t.index("\n## ") + 1 or t[s[1]:s[2]].strip() != "- notes" or [o for o, _ in headings_of_level(t, 2)] != [s[0]]:
        bad.append((t, s))
# the cases of a top-level fence still hold: a tilde fence and a four-backtick fence hide their example; backticks indented four spaces are code
t = "~~~\n## [0.3.18] - 2026-01-01\n~~~\n````\n```\n## [0.3.18] - 2026-01-02\n```\n````\n    ```\n## [0.3.18] - 2026-12-04\n- notes\n"
s = released_span(t, DEFAULT_RELEASED, "0.3.18")
if s is None or s[0] != t.index("## [0.3.18] - 2026-12-04"):
    bad.append((t, s))
for t, s in bad:
    print("  wrong span %r for %r" % (s, t))
sys.exit(1 if bad else 0)
P
printf '# Changelog\n\n## [Unreleased]\n\n- an entry with an example:\n\n- ~~~sh\n  echo hello\n  ~~~\n\n## [0.2.0] - 2026-03-04\n\n- the release\n' > "$T/f-listfence.md"
python3 -I "$L" has-section "$T/f-listfence.md" 0.2.0 "$T/af.json"; rc1=$?
python3 -I "$L" section-empty "$T/f-listfence.md" 0.2.0 "$T/af.json"; rc2=$?
[ $rc1 = 0 ] && [ $rc2 = 0 ] && ok "has-section and section-empty: the closer of a fence in a list item opens nothing, and the dated heading after it is found" || no "list-item fence: has-section $rc1 section-empty $rc2"
# a section that ends the file with no line ending, and an entry appended after its last line: the line ending that line gains is the separator of the entry and
# goes with it; a line ending gained with no entry after it is a change of the section
python3 -I - "$PWD/lib" <<'P' && ok "gives_back: the line ending an unterminated last line gains goes with the entry appended after it, and only with one" || no "gives_back at an unterminated end"
import sys
sys.path.insert(0, sys.argv[1])
from release_layout import gives_back as g
for sep in ("\n", "\r\n"):
    tag = ["- existing\n", "  "]
    assert g(tag, ["- existing\n", "  " + sep, "- new" + sep], {2})
    assert not g(tag, ["- existing\n", " " + sep, "- new" + sep], {2})
    assert not g(tag, ["- existing\n", "- new" + sep, "  " + sep], {1})
sys.exit(0 if g(["- existing"], ["- existing\n", "- new entry\n"], {1}) and g(["- existing"], ["- existing\n", "\n", "- new entry\n"], {2})
         and not g(["- existing"], ["- existing\n"], set()) and not g(["- existing"], ["- existing\n", "- new entry\n"], set())
         and not g(["- existing"], ["- existing \n", "- new entry\n"], {1}) else 1)
P
sed '/^## \[0\.1\.0\]/,$d' "$T/tag.md" > "$T/eof.md"; printf '%s' "$(cat "$T/eof.md")" > "$T/tageof.md"   # 0.2.0 ends the file, its last line with no line ending
cp "$T/tageof.md" "$T/eofadd.md"; printf '\n- a develop fix\n' >> "$T/eofadd.md"
mse() { rm -f "$T/new.md"; python3 -I "$L" merged-section "$T/tageof.md" "$1" 0.2.0 "$T/af.json" "$T/new.md" "$2"; }
out=$(mse "$T/eofadd.md" move); rc=$?
[ $rc = 3 ] && [ "$out" = "$(printf 'moved\t### Fixed\t- a develop fix')" ] && cmp -s <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/new.md") <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/tageof.md") \
  && [ "$(tail -c 7 "$T/new.md")" = "- a fix" ] && [ "$(sed -n '/^## \[Unreleased\]/,/^## \[0\.2\.0\]/p' "$T/new.md")" = "$(printf '## [Unreleased]\n\n### Fixed\n- a develop fix\n\n## [0.2.0] - 2026-03-04')" ] \
  && ok "merged-section move: an entry appended after a last line with no line ending goes under the unreleased heading, and the section is the tag's byte for byte" \
  || no "entry at an unterminated end: rc=$rc $out; $(cat "$T/new.md" 2>&1)"
out=$(mse "$T/eofadd.md" refuse); rc=$?
[ $rc = 1 ] && grep -q "^added	- a develop fix$" <<<"$out" && [ ! -e "$T/new.md" ] && ok "merged-section refuse: the same entry on master is refused" || no "entry at an unterminated end, refuse: rc=$rc $out"
cp "$T/tageof.md" "$T/eofnl.md"; printf '\n' >> "$T/eofnl.md"
out=$(mse "$T/eofnl.md" move); rc=$?
[ $rc = 1 ] && [ ! -e "$T/new.md" ] && ok "merged-section move: a line ending added to the last line with no entry is refused" || no "line ending added at the end: rc=$rc $out"
cp "$T/tageof.md" "$T/heading-only.md"; printf '\n### Added\n' >> "$T/heading-only.md"
sed '/^- a thing$/a- another thing' "$T/heading-only.md" > "$T/earlier-entry.md"
for input in heading-only earlier-entry; do
  out=$(mse "$T/$input.md" move); rc=$?
  [ "$rc" = 1 ] && [ ! -e "$T/new.md" ] && ok "merged-section refuses a trailing heading without an appended entry ($input)" || no "discarded a heading ($input): rc=$rc $out"
done
cp "$T/heading-only.md" "$T/heading-entry.md"; printf '%s\n' '- appended' >> "$T/heading-entry.md"
out=$(mse "$T/heading-entry.md" move); rc=$?
[ "$rc" = 3 ] && [ "$out" = "$(printf 'moved\t### Added\t- appended')" ] && cmp -s <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/new.md") <(sed -n '/^## \[0\.2\.0\]/,$p' "$T/tageof.md") \
  && ok "a trailing category with an entry moves that entry and preserves the dated section" || no "appended entry under a new heading: rc=$rc $out"
# the unreleased heading is looked for outside fenced code, as the released one is: an `## [Unreleased]` in a fenced example above the real heading is not the one
# the release renames, and the example is left as it is
cat > "$T/fenced-unrel.md" <<'MD'
# Changelog

An entry goes under the heading of the changes to come:

```markdown
## [Unreleased]

### Added
- an example
```

## [Unreleased]

### Added
- the real change

## [0.1.0] - 2026-01-01
- first
MD
awk '{print} /^## \[Unreleased\]$/ && seen++ {print ""; print "## [0.2.0] - 2026-03-04"}' "$T/fenced-unrel.md" > "$T/fenced-unrel.want"
cp "$T/fenced-unrel.md" "$T/fu.md"
out=$(python3 -IB "$L" changelog "$T/fu.md" 0.2.0 2026-03-04 "" "$T/af.json" 2>&1); rc=$?
[ $rc = 0 ] && cmp -s "$T/fu.md" "$T/fenced-unrel.want" && ok "changelog: an unreleased heading in a fenced example above the real one is not renamed; the real one gets the released section" \
  || no "fenced unreleased heading: rc=$rc $out; $(diff "$T/fenced-unrel.want" "$T/fu.md")"
python3 -IB - "$PWD/lib" "$T/fenced-unrel.md" <<'P' && ok "find_unreleased: the heading in a fenced example is skipped, the offset is the real heading's" || no "find_unreleased with a fenced example"
import sys; sys.path.insert(0, sys.argv[1]); import release_layout as R
t = open(sys.argv[2], encoding="utf-8").read()
m = R.find_unreleased(t, R.DEFAULT_UNRELEASED)
sys.exit(0 if m and m.start() == t.index("\n## [Unreleased]\n\n### Added\n- the real") + 1 and m.group(0) == "## [Unreleased]\n" else 1)
P
# a list item goes on past its first line (a line indented to its text, a blank line, a lazy line of its paragraph), and a fence opened on such a line is the
# item's: its closer is read inside the item, so one indented a space more than the opener (CommonMark allows it) closes it and the heading after it is found; a
# line that leaves the item (a heading, a line at the margin after a blank line) ends the item, and a fence there is the top level's again
python3 -IB - "$PWD/lib" <<'P' && ok "find_unreleased: a fence on a continuation line of a list item is read inside the item, and the heading after it is found at its own offset" || no "find_unreleased with fences on continuation lines"
import re, sys; sys.path.insert(0, sys.argv[1]); import release_layout as R
text = "1. Example\n\n   ```text\n   sample\n    ```\n\n## [Unreleased]\n\n- Entry\n"
m = R.find_unreleased(text, R.DEFAULT_UNRELEASED)
bad = [] if m and m.group(0) == "## [Unreleased]\n" else [(text, m)]
cases = [   # (text, which of the lines that start with the heading is the real one)
    ("1. Example\ncontinued on a lazy line\n   ```\n   sample\n    ```\n\n## [Unreleased]\n- Entry\n", 0),
    ("- a\n\n  1. b\n\n     ~~~\n     sample\n      ~~~\n\n## [Unreleased]\n- Entry\n", 0),
    ("- a\n\n  more of a\n\n  ```\n  sample\n   ```\n## [Unreleased]\n- Entry\n", 0),
    ("1. Example\n\n   ```\n   sample\n## [Unreleased]\n- Entry\n", 0),
    ("> a quote\n>\n> ```\n> sample\n>  ```\n\n## [Unreleased]\n- Entry\n", 0),
    ("- a\n\n      ```\n## [Unreleased]\n```\n", 0),
    ("1. Example\n\n```\n## [Unreleased]\n    ```\n```\n\n## [Unreleased]\n- Entry\n", 1),
    ("- Entry\n## [Older]\n   ```\n## [Unreleased]\n```\n\n## [Unreleased]\n- Entry\n", 1),
]
# the fences in containers that released_span reads, with the unreleased heading in place of the dated one
for t in ["- ~~~sh\n  echo hello\n  ~~~\n\n## X\n- notes\n", "- ```sh\n  echo hello\n  ```\n\n## X\n- notes\n", "1. ~~~\n   ## [Unreleased]\n   ~~~\n\n## X\n- notes\n",
          "* ````\n  ```\n  ````\n\n## X\n- notes\n", "- a\n  - ~~~\n    x\n\n    ~~~\n## X\n- notes\n", "> ~~~\n> ## [Unreleased]\n> ~~~\n\n## X\n- notes\n",
          "> - ~~~\n>   x\n>   ~~~\n\n## X\n- notes\n", "- ~~~\n  x\n## X\n- notes\n", "> ~~~\n> x\n\n## X\n- notes\n", "- ~~~sh\r\n  echo hello\r\n  ~~~\r\n\r\n## X\r\n- notes\r\n",
          "~~~\n## [Unreleased]\n~~~\n````\n```\n## [Unreleased]\n```\n````\n    ```\n## X\n- notes\n"]:
    cases.append((t.replace("## X", "## [Unreleased]"), t.count("\n## [Unreleased]") + t.startswith("## [Unreleased]")))
for t, n in cases:
    m = R.find_unreleased(t, R.DEFAULT_UNRELEASED)
    want = [x.start() for x in re.finditer(r"(?m)^## \[Unreleased\]", t)][n]
    if not m or m.start() != want:
        bad.append((t, m and m.start()))
for t, s in bad:
    print("  wrong heading %r for %r" % (s, t))
sys.exit(1 if bad else 0)
P
# a rewrite in place is whole or not at all: under a file size limit (RLIMIT_FSIZE, ulimit -f 1: 1 KiB) that the new text passes, the changelog of a release, the
# heading a hotfix adds and the .TH line of a manual page leave the file as it was, byte for byte, exit non-zero and leave no temporary file beside it
F=$T/fsz; mkdir -p "$F"
{ cat "$T/fenced-unrel.md"; for i in $(seq 1 120); do echo "- an older entry, number $i"; done; } > "$F/big.md"
{ echo '# Changes'; echo; echo '## 0.1.0 (2026-01-01)'; for i in $(seq 1 120); do echo "- an older entry, number $i"; done; } > "$F/hot.md"
echo '{"release": {"changelog": {"unreleased": "## {version} (unreleased)", "released": "## {version} ({date})"}}}' > "$F/af-hot.json"
{ echo '.TH QARGI 1 "2026-01-01" "qargi 0.1.0" "User Commands"'; for i in $(seq 1 120); do echo "a line of the page, number $i"; done; } > "$F/page.1"
chmod 640 "$F/page.1"
for f in big.md hot.md page.1; do cp -p "$F/$f" "$T/$f.orig"; done
fsz() { ( ulimit -f 1; exec python3 -IB "$L" "$@" ) 2>&1; }
out=$(fsz changelog "$F/big.md" 0.2.0 2026-03-04 "" "$T/af.json"); rc=$?
[ $rc != 0 ] && cmp -s "$F/big.md" "$T/big.md.orig" && grep -q "could not write .*big.md" <<<"$out" && ok "changelog under a file size limit: the file is as it was, and the verb says it could not write it" || no "changelog under RLIMIT_FSIZE: rc=$rc $out; $(wc -c < "$F/big.md") bytes"
out=$(fsz changelog "$F/hot.md" 0.2.0 2026-03-04 "" "$F/af-hot.json" hotfix); rc=$?
[ $rc != 0 ] && cmp -s "$F/hot.md" "$T/hot.md.orig" && ok "changelog of a hotfix that adds the heading, under a file size limit: the file is as it was" || no "hotfix heading under RLIMIT_FSIZE: rc=$rc $out; $(wc -c < "$F/hot.md") bytes"
out=$(fsz manpage "$F/page.1" page.1 0.2.0 2026-03-04 0.1.0); rc=$?
[ $rc != 0 ] && cmp -s "$F/page.1" "$T/page.1.orig" && ok "manpage under a file size limit: the page is as it was" || no "manpage under RLIMIT_FSIZE: rc=$rc $out; $(wc -c < "$F/page.1") bytes"
[ "$(find "$F" -mindepth 1 | wc -l)" = 4 ] && ok "no temporary file is left beside a rewrite that failed" || no "left in $F: $(ls -A "$F")"
python3 -IB "$L" manpage "$F/page.1" page.1 0.2.0 2026-03-04 0.1.0 && [ "$(head -1 "$F/page.1")" = '.TH QARGI 1 "2026-03-04" "qargi 0.2.0" "User Commands"' ] && [ "$(stat -c %a "$F/page.1")" = 640 ] \
  && [ "$(find "$F" -mindepth 1 | wc -l)" = 4 ] && ok "without the limit the rewrite is made, keeps the file's mode and leaves no temporary file" || no "manpage rewrite: $(head -1 "$F/page.1") mode $(stat -c %a "$F/page.1"); $(ls -A "$F")"
# a file the user may not write is refused as open(path, "w") refused it, though its directory is writable (a rename into it would replace the file): a read-only
# changelog, and a link to one, are left as they were, and nothing is left beside them
RO=$T/ro; mkdir -p "$RO"; cp "$T/fenced-unrel.md" "$RO/target.md"; chmod 444 "$RO/target.md"; ln -s target.md "$RO/CHANGELOG.md"
for f in target.md CHANGELOG.md; do
  if [ "$(id -u)" = 0 ]; then ok "read-only $f: not run as root (root writes a mode 444 file)"; continue; fi
  out=$(python3 -IB "$L" changelog "$RO/$f" 0.2.0 2026-03-04 "" "$T/af.json" 2>&1); rc=$?
  [ $rc != 0 ] && cmp -s "$RO/target.md" "$T/fenced-unrel.md" && [ "$(stat -c %a "$RO/target.md")" = 444 ] && [ -L "$RO/CHANGELOG.md" ] && [ "$(find "$RO" -mindepth 1 | wc -l)" = 2 ] \
    && grep -q "could not write .*$f" <<<"$out" && ok "changelog: a read-only $f is refused and left as it was" || no "read-only $f: rc=$rc $out; mode $(stat -c %a "$RO/target.md"); $(ls -A "$RO")"
done
# the temporary name does not grow with the file's: a manual page whose name is 250 bytes long (the file system allows 255) is rewritten, and nothing is left
LN=$T/longname; mkdir -p "$LN"; LP=$LN/$(printf 'p%.0s' {1..248}).1
echo '.TH QARGI 1 "2026-01-01" "qargi 0.1.0" "User Commands"' > "$LP"
out=$(python3 -IB "$L" manpage "$LP" "${LP##*/}" 0.2.0 2026-03-04 0.1.0 2>&1); rc=$?
[ $rc = 0 ] && [ "$(head -1 "$LP")" = '.TH QARGI 1 "2026-03-04" "qargi 0.2.0" "User Commands"' ] && [ "$(find "$LN" -mindepth 1 | wc -l)" = 1 ] \
  && ok "manpage: a page with a 250-byte name is rewritten, the temporary name is bounded" || no "250-byte page name: rc=$rc $out; $(ls -A "$LN")"
# the rewrite keeps what a write in place kept: the group of the page, its access ACL (a named user may write it and its group may not; the mask, rw, is what the
# group bits show, and copying the bits alone gave the whole group write), and no ACL that the new file inherits from a default ACL of the directory; an owner or
# an ACL that the replacement cannot give is refused before anything is replaced
K=$T/keep; mkdir -p "$K"; KP=$K/page.1
page() { rm -f "$KP"; echo '.TH QARGI 1 "2026-01-01" "qargi 0.1.0" "User Commands"' > "$KP"; cp "$KP" "$T/page.before"; }
meta() { getfacl -cpn "$1" 2>&1; stat -c '%a %u %g' "$1"; }
rewritten() { [ "$(head -1 "$KP")" = '.TH QARGI 1 "2026-03-04" "qargi 0.2.0" "User Commands"' ] && meta "$KP" | cmp -s - "$T/meta.before" && [ "$(find "$K" -mindepth 1 | wc -l)" = 1 ]; }
kept() { cmp -s "$KP" "$T/page.before" && meta "$KP" | cmp -s - "$T/meta.before" && [ "$(find "$K" -mindepth 1 | wc -l)" = 1 ]; }
mocked() {   # the manpage verb with one function of os replaced: $1 the replacement's body (its arguments are a and k)
  python3 -IB -c '
import errno, os, sys
sys.path.insert(0, sys.argv[1])
import release_layout as RL
real_stat = os.stat
def mock(*a, **k):
'"$1"'
os.'"$2"' = mock
sys.exit(RL.main(["manpage", sys.argv[2], "page.1", "0.2.0", "2026-03-04", "0.1.0"]))' "$PWD/lib" "$KP" 2>&1
}
og=$(id -G | tr ' ' '\n' | grep -vx "$(id -g)" | head -1)
if [ -n "$og" ]; then
  page; chgrp "$og" "$KP"; meta "$KP" > "$T/meta.before"
  out=$(python3 -IB "$L" manpage "$KP" page.1 0.2.0 2026-03-04 0.1.0 2>&1); rc=$?
  [ $rc = 0 ] && rewritten && ok "manpage: the rewritten page keeps its group" || no "group: rc=$rc $out; $(meta "$KP"), want $(cat "$T/meta.before")"
else ok "(the user has one group: the group case is skipped)"; fi
if [ "$(id -u)" != 0 ]; then
  page; meta "$KP" > "$T/meta.before"
  out=$(mocked '    r = real_stat(*a, **k)
    if a and not isinstance(a[0], int) and os.path.realpath(a[0]) == os.path.realpath(sys.argv[2]):
        f = list(r); f[4] = r.st_uid + 1; return os.stat_result(f)
    return r' stat); rc=$?
  [ $rc = 1 ] && kept && grep -q "could not write .*page.1 (its owner and group" <<<"$out" && ok "manpage: a page whose owner a replacement cannot keep is refused before anything is replaced" || no "other owner: rc=$rc $out"
else ok "(running as root: the other-owner case is skipped)"; fi
if command -v setfacl >/dev/null && page && setfacl -m u:65534:rw,g::---,m::rw "$KP" 2>/dev/null; then
  meta "$KP" > "$T/meta.before"
  out=$(python3 -IB "$L" manpage "$KP" page.1 0.2.0 2026-03-04 0.1.0 2>&1); rc=$?
  [ $rc = 0 ] && rewritten && ok "manpage: the rewritten page keeps its access ACL (a named user may write it, its group may not)" || no "ACL: rc=$rc $out; $(meta "$KP"), want $(cat "$T/meta.before")"
  page; setfacl -m u:65534:rw,g::---,m::rw "$KP"; meta "$KP" > "$T/meta.before"
  out=$(mocked '    raise OSError(errno.EPERM, "Operation not permitted")' setxattr); rc=$?
  [ $rc = 1 ] && kept && grep -q "could not write .*page.1 (its extended attributes" <<<"$out" && ok "manpage: a page whose ACL a replacement cannot set is refused before anything is replaced" || no "ACL not set: rc=$rc $out"
  page; meta "$KP" > "$T/meta.before"; setfacl -d -m u:65534:rwx "$K"
  out=$(python3 -IB "$L" manpage "$KP" page.1 0.2.0 2026-03-04 0.1.0 2>&1); rc=$?; setfacl -k "$K"
  [ $rc = 0 ] && rewritten && ok "manpage: a page without an ACL gets none from the default ACL of its directory" || no "inherited ACL: rc=$rc $out; $(meta "$KP")"
else ok "(setfacl is missing, or the file system has no ACLs: the ACL cases are skipped)"; fi
# the Unreleased section of a changelog: a blank line stands before a header, never before an entry, between a heading and its first entry or
# between two headings; a category heading and an entry line each stand once (what a damaged merge produced twice in 0.3.21). One line per fault: LINE: why
unreleased_faults() {
  awk '/^## /{u = ($0 ~ /^## \[Unreleased\]/); prev = ""; last = ""; split("", heads); split("", entries); next}
       u && /^### /{ if (prev == "" && last ~ /^### /) print NR ": a blank line between two category headings"
                     if ($0 in heads) print NR ": a repeated category heading (" $0 ")"
                     heads[$0] = 1 }
       u && /^- /{ if (prev == "") print NR ": a blank line " (last ~ /^### / ? "between a heading and its first entry" : "before an entry")
                   if ($0 in entries) print NR ": a repeated entry line"
                   entries[$0] = 1 }
       { prev = $0; if ($0 != "") last = $0 }' "$1"
}
faults=$(unreleased_faults CHANGELOG.md)
[ -z "$faults" ] && ok "CHANGELOG.md [Unreleased] has no blank line before an entry or after a heading, no repeated heading or entry line" || no "CHANGELOG.md [Unreleased]: $faults"
cat > "$T/u-good.md" <<'MD'
# Changelog

## [Unreleased]

### Added
- one
- two

### Fixed
- three

## [1.0.0] - 2026-01-01

### Added
- one
- two

### Fixed
- three
MD
[ -z "$(unreleased_faults "$T/u-good.md")" ] && ok "a well-formed Unreleased section (its entries repeated in a released one) has no fault" || no "good Unreleased: $(unreleased_faults "$T/u-good.md")"
# each damage of a merge, made from the good file, is named: damage NAME AFTER-LINE TEXT puts TEXT after the first line AFTER-LINE of the Unreleased section
damage() {
  awk -v find="$2" -v text="$3" '/^## /{u = ($0 ~ /^## \[Unreleased\]/)} {print} u && !done && $0 == find {printf "%s", text; done = 1}' "$T/u-good.md" > "$T/u-$1.md"
}
damage heading '- three' $'\n### Added\n- four\n'
damage entry '- two' $'- two\n'
damage headblank '### Added' $'\n'
damage twoheads '- two' $'\n\n### Changed\n\n### Removed\n'
damage entryblank '- one' $'\n'
for c in "heading:a repeated category heading" "entry:a repeated entry line" "headblank:a blank line between a heading and its first entry" \
         "twoheads:a blank line between two category headings" "entryblank:a blank line before an entry"; do
  f=${c%%:*}; want=${c#*:}; out=$(unreleased_faults "$T/u-$f.md")
  grep -q ": $want" <<<"$out" && ok "an Unreleased section with $want is refused" || no "damage $f not named ($want): [$out]"
done
shellcheck -x -S warning lib/changelog_section.sh tests/test_changelog_section.sh >/dev/null 2>&1 && ok "shellcheck clean" || no "shellcheck"
exit $fail
