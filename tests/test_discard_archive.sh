#!/usr/bin/env bash
# What nobody merged is archived before it is removed: local clean RUN --discard (the commits, the uncommitted, untracked and ignored files and the output come back from the
# archive, no words asked; a run that cannot be archived stays until the token and the owner's words are given; a clean that was cut off goes on with the archive it made),
# local clean --orphans (the token alone; one that cannot be archived is kept), and skill and tool remove. The archive itself: tests/test_run_archive.py.
# Offline. Run: tests/test_discard_archive.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'chmod -R u+rwX "$T"; rm -rf "$T" "$HERMETIC"' EXIT; fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm
S=$T/s; DA=$PWD/bin/qargi; REPO=$T/r; SCR=$T/scr; AR=$S/runs-archive
mkdir -p "$T/c/projects" "$T/shm" "$SCR"
LC="git -c user.name=t -c user.email=t@example.net"
git init -q -b main "$REPO" && $LC -C "$REPO" commit -q --allow-empty -m one
git init -q --bare "$T/remote.git" && git -C "$REPO" remote add origin "$T/remote.git" && git -C "$REPO" push -q origin main

cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs below refuse
newrun() { # SLUG -> a run with a commit and its patch, a file changed after the commit, an untracked and an ignored file; G_RUN: the git to use in the clone
  local o r g c
  o=$($DA local prepare --done true --repo "$REPO" --base main --slug "$1" --scratch "$SCR" 2>/dev/null) || return 1
  r=$(sed -n '1,/^$/s/^RUN=//p' <<<"$o"); g=$(sed -n '1,/^$/s/^GIT=//p' <<<"$o"); c=$(sed -n '1,/^$/s/^CLONE=//p' <<<"$o")
  printf 'committed\n' > "$c/work.txt"; echo '*.log' > "$c/.gitignore"; "$g" -C "$c" add -A; "$g" -C "$c" commit -q -m "work $1"
  mkdir -p "$r/out/patches"; "$g" -C "$c" format-patch -q --binary main~0..HEAD -o "$r/out/patches" >/dev/null 2>&1 || "$g" -C "$c" format-patch -q --binary -1 -o "$r/out/patches" >/dev/null
  echo 'not committed' >> "$c/work.txt"; echo untracked > "$c/new file.txt"; echo ignored > "$c/build.log"
  echo "$r"
}
tok() { sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p'; }
arch() { find "$AR" -name "${1##*/}-*.tar.gz" 2>/dev/null; }
last() { jq -r "select(.verb == \"$1\") | .approved" "$S/audit.log" | tail -1; }

# --- 1. a discard asks for no words, and everything comes back
R=$(newrun one); [ -d "$R/clone" ] || { no "setup: no run"; exit 1; }
tip=$(GIT_CONFIG_NOSYSTEM=1 git -C "$R/clone" rev-parse HEAD)
$DA local clean "$R" >/dev/null 2>&1 && no "a plain clean removed unmerged work" || ok "a plain clean still refuses unmerged work"
[ -d "$R" ] && [ -z "$(arch "$R")" ] && ok "and makes no archive" || no "plain clean: $(arch "$R")"
side=$(git -C "$R/clone" -c user.name=t -c user.email=t@example.net commit-tree "HEAD^{tree}" -p HEAD -m side); git -C "$R/clone" update-ref refs/heads/side "$side"
out=$($DA local clean "$R" --discard 2>&1); rc=$?; A=$(arch "$R")
{ [ "$rc" = 0 ] && [ ! -e "$R" ] && [ -f "$A" ] && grep -qF "archived $R: $A (" <<<"$out" && grep -qF "restore it: tar -xzf $A -C " <<<"$out"; } \
  && ok "clean --discard archives the run, removes it, and names the archive and how to restore it" || no "discard (rc=$rc): $out"
[ "$(stat -c %a "$A" "$AR" | paste -sd' ')" = "600 700" ] && ok "the archive is private" || no "modes: $(stat -c %a "$A" "$AR" 2>&1)"
mkdir "$T/back"; tar -xzf "$A" -C "$T/back"; B=$T/back/${R##*/}
{ [ "$(cat "$B/clone/work.txt")" = "$(printf 'committed\nnot committed')" ] && [ "$(cat "$B/clone/new file.txt")" = untracked ] && [ "$(cat "$B/clone/build.log")" = ignored ]; } \
  && ok "the uncommitted, untracked and ignored files come back" || no "files: $(ls -A "$B/clone" 2>&1)"
grep -qF "git fetch DIRECTORY/clone HEAD 'refs/*:refs/restored/*'" <<<"$out" && git -C "$REPO" fetch -q "$B/clone" HEAD 'refs/*:refs/restored/*' 2>/dev/null && [ "$(git -C "$REPO" rev-parse refs/restored/heads/side)" = "$side" ] && [ "$(git -C "$REPO" rev-parse FETCH_HEAD)" = "$tip" ] && [ "$(git -C "$REPO" show "$tip:work.txt")" = committed ] \
  && ok "the commit that existed nowhere else is fetched from the restored clone" || no "fetch of $tip"
grep -q '^+committed' "$B"/out/patches/0001-*.patch && jq -e --arg r "$R" '.run == $r' "$B/record.json" >/dev/null && ok "the returned patch and the registry line come back" || no "out: $(ls -R "$B/out" 2>&1)"
{ [ ! -e "$B/home" ] && [ ! -e "$B/bare.git" ]; } && ok "no copy of a sign-in and no copy of the repository is in it" || no "$(ls -A "$B")"
[ "$(last local:clean-discard)" = "" ] && jq -e --arg a "$A" 'select(.verb == "local:clean-discard") | .detail | contains($a)' "$S/audit.log" >/dev/null && ok "the audit line has no words and names the archive" || no "audit: $(tail -2 "$S/audit.log")"

# --- 1b. a member run removes nothing, in no form of the verb; what is written while or after the archive is made is not lost
R=$(newrun mem); echo 1 > "$R/started"; cp "$R/refs.before" "$R/verified"; TM=$(jq -r --arg r "$R" 'select(.run == $r) | .tmpdir' "$S/local-runs.jsonl"); echo tmp > "$TM/f"
for form in "$R" "$R --discard" "$R --discard --plan 000000000000 --approved go" "--applied --scratch $SCR" "--applied --legacy --scratch $SCR --plan 000000000000" "--stale 0 --yes --scratch $SCR"; do
  # shellcheck disable=SC2086
  out=$(QARGI_MEMBER_RUN=$T/other $DA local clean $form 2>&1); rc=$?
  { [ "$rc" = 2 ] && grep -q '"code":"member-lead-verb"' <<<"$out" && [ -f "$R/clone/new file.txt" ] && [ -f "$TM/f" ] && [ -z "$(arch "$R")" ]; } && ok "a member run is refused: local clean ${form//$T/T}" || no "member, $form (rc=$rc): $out"
done
out=$(cd "$R/clone" && $DA local clean "$R" --discard 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ -f "$R/clone/new file.txt" ]; } && ok "and so is one from the clone of a run" || no "from the clone (rc=$rc): $out"
out=$(QARGI_MEMBER_RUN=$T/other $DA local clean --stale 0 --scratch "$SCR" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "nothing changed" <<<"$out"; } && ok "a member may read the plan of --stale" || no "stale plan (rc=$rc): $out"
mkdir -p "$T/late"; printf '#!/usr/bin/env bash\n%s "$@"; rc=$?\ncase "$*" in *"/run_archive.py run "*) eval "$LATE";; *"/run_archive.py path "*) eval "$LATEP";; esac\nexit $rc\n' "$(command -v python3)" > "$T/late/python3"; chmod +x "$T/late/python3"
# shellcheck disable=SC2016  # the shim expands them
for what in 'echo later > "$RD/clone/late"' 'echo "NOT committed" > "$RD/clone/work.txt"'; do
  out=$(PATH="$T/late:$PATH" RD=$R LATE=$what $DA local clean "$R" --discard 2>&1); rc=$?
  { [ "$rc" = 1 ] && grep -q '"code":"clean-archive-stale"' <<<"$out" && [ -f "$R/clone/new file.txt" ] && [ -d "$R/out/patches" ] && [ -f "$TM/f" ]; } && ok "written after the archive ($what): nothing is removed" || no "late write $what (rc=$rc): $out"
done
out=$($DA local clean "$R" --discard 2>&1); rc=$?; A=$(sed -n "s/^archived .*: \(.*\) ([0-9]* bytes.*/\1/p" <<<"$out")
{ [ "$rc" = 0 ] && [ ! -e "$R" ] && [ "$(tar -xzOf "$A" "${R##*/}/clone/late")" = later ] && [ "$(tar -xzOf "$A" "${R##*/}/clone/work.txt")" = "NOT committed" ]; } && ok "the same command then archives what was written, and removes the run" || no "after the late writes (rc=$rc): $out"
grep -qF "nor its TMP $TM" <<<"$out" && ok "and says that the TMP is not in the archive" || no "TMP: $out"

# --- 2. no archive, no removal without the token and the words
blocked() { # WHAT RUN REASON: the discard is refused with a plan, whatever is short of the token and the words; the run is whole. -> TK
  local o r q n=$1 run=$2
  o=$($DA local clean "$run" --discard 2>&1); r=$?; TK=$(tok <<<"$o")
  { [ "$r" = 1 ] && [ -n "$TK" ] && grep -qF "clean-archive-failed" <<<"$o" && grep -qE "$3" <<<"$o" && [ -f "$run/clone/work.txt" ] && [ -d "$run/out/patches" ]; } \
    && ok "$n: nothing is removed, the plan says why" || no "$n (rc=$r): $o"
  for q in "--plan $TK" "--approved go" "--plan 000000000000 --approved go"; do
    # shellcheck disable=SC2086
    $DA local clean "$run" --discard $q >/dev/null 2>&1 && no "$n: removed with $q" || { [ -f "$run/clone/work.txt" ] && ok "$n: $q is not enough"; }
  done
}
R=$(newrun two); mv "$AR" "$T/aside"; echo x > "$AR"
blocked "the archives cannot be written" "$R" 'not archived|no archive'
QARGI_MEMBER_RUN=1 $DA local clean "$R" --discard --plan "$TK" --approved go >/dev/null 2>&1 && no "a member run discarded without an archive" || { [ -f "$R/clone/work.txt" ] && ok "a member run is refused with the token and words"; }
echo later > "$R/clone/later.txt"
$DA local clean "$R" --discard --plan "$TK" --approved go >/dev/null 2>&1 && no "a stale token removed the run" || { [ -f "$R/clone/later.txt" ] && ok "the token of a run that changed since is refused"; }
TK=$($DA local clean "$R" --discard 2>&1 | tok)
out=$($DA local clean "$R" --discard --plan "$TK" --approved "drop it, I know" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$R" ] && [ "$(last local:clean-discard)" = "drop it, I know" ] && grep -q "removed with no archive" <<<"$out"; } \
  && ok "the token and the words remove it, and the words are in the audit log" || no "with words (rc=$rc): $out"
rm "$AR"; mv "$T/aside" "$AR"
R=$(newrun three); truncate -s 513M "$R/clone/huge.bin"
blocked "a run over the limit" "$R" '512 MiB'
[ -z "$(arch "$R")" ] && [ -z "$(find "$AR" -name '.*.tmp')" ] && ok "and nothing half made is left" || no "left: $(ls -A "$AR")"
rm "$R/clone/huge.bin"
if [ "$(id -u)" != 0 ]; then
  chmod 000 "$R/clone/new file.txt"
  blocked "a file that cannot be read" "$R" 'Permission denied'
  chmod 600 "$R/clone/new file.txt"
fi
out=$($DA local clean "$R" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -f "$(arch "$R")" ]; } && ok "what stopped it out of the way, the same command archives and removes the run" || no "after the cause is gone (rc=$rc): $out"

# --- 3. an archive that is there and cannot be read
R=$(newrun four)
mkdir "$T/fake"; printf '#!/usr/bin/env bash\ncase "$*" in *"/lib attempts clean-stage "*) exit 1;; esac\nexec %s "$@"\n' "$(command -v python3)" > "$T/fake/python3"; chmod +x "$T/fake/python3"
out=$(PATH="$T/fake:$PATH" $DA local clean "$R" --discard 2>&1); rc=$?
A=$(arch "$R")
{ [ "$rc" != 0 ] && [ -d "$R" ] && [ -f "$A" ]; } && ok "(setup) a discard cut off between the archive and the removal" || no "cut off (rc=$rc): $out"
cp "$A" "$T/good"; truncate -s 200 "$A"
out=$($DA local clean "$R" --discard 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -f "$R/clone/work.txt" ]; } && ok "an archive that cannot be read back is no archive: the run stays" || no "damaged archive (rc=$rc): $out"
cp "$T/good" "$A"
out=$($DA local clean "$R" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$R" ] && [ "$(arch "$R")" = "$A" ] && cmp -s "$A" "$T/good" && grep -qF "left of $R: $A (" <<<"$out"; } \
  && ok "a repeated discard goes on with the archive that was made, and makes no second one" || no "resume (rc=$rc): $out $(arch "$R")"

# --- 4. a cut in the middle of the removal: the archive holds what is gone already
R=$(newrun five)
printf '#!/usr/bin/env bash\ncase "$*" in *"/lib attempts clean-stage "*) rm -rf "%s/clone/work.txt"; exit 1;; esac\nexec %s "$@"\n' "$R" "$(command -v python3)" > "$T/fake/python3"
PATH="$T/fake:$PATH" $DA local clean "$R" --discard >/dev/null 2>&1; A=$(arch "$R")
out=$($DA local clean "$R" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$R" ] && [ "$(arch "$R")" = "$A" ] && tar -xzOf "$A" "${R##*/}/clone/work.txt" | grep -q 'not committed'; } \
  && ok "a rerun after a part is gone uses the archive that holds it" || no "half gone (rc=$rc): $out"

# --- 5. orphans
for n in AAAAAA BBBBBB; do mkdir "$T/shm/qargi-run.$n"; echo "left $n" > "$T/shm/qargi-run.$n/f"; done
truncate -s 513M "$T/shm/qargi-run.BBBBBB/huge"; touch -d '5 days ago' "$T"/shm/qargi-run.??????/* "$T"/shm/qargi-run.AAAAAA "$T"/shm/qargi-run.BBBBBB
out=$($DA local clean --orphans 2>&1); TK=$(tok <<<"$out")
{ [ -n "$TK" ] && ! grep -q -- "--approved \"" <<<"$out" && [ -f "$T/shm/qargi-run.AAAAAA/f" ]; } && ok "clean --orphans prints a plan whose token is enough, and removes nothing" || no "orphans plan: $out"
$DA local clean --orphans --plan 000000000000 >/dev/null 2>&1; rc=$?
{ [ "$rc" != 0 ] && [ -d "$T/shm/qargi-run.AAAAAA" ]; } && ok "a wrong token removes nothing" || no "orphans, wrong token"
QARGI_MEMBER_RUN=1 $DA local clean --orphans --plan "$TK" >/dev/null 2>&1; rc=$?
{ [ "$rc" != 0 ] && [ -d "$T/shm/qargi-run.AAAAAA" ]; } && ok "a member run is refused" || no "orphans, member"
grep -q "another state directory" <<<"$out" && ok "the plan warns of directories that only look orphaned" || no "orphans warning: $out"
out=$(PATH="$T/late:$PATH" LATEP="echo late > '$T/shm/qargi-run.AAAAAA/late'" $DA local clean --orphans --plan "$TK" 2>&1); rc=$?
{ [ "$rc" = 1 ] && [ -f "$T/shm/qargi-run.AAAAAA/f" ] && grep -q "^kept $T/shm/qargi-run.AAAAAA: it changed after its archive was made" <<<"$out"; } && ok "an orphan that something still writes to is kept" || no "late orphan (rc=$rc): $out"
rm "$T/shm/qargi-run.AAAAAA/late"; touch -d '5 days ago' "$T/shm/qargi-run.AAAAAA"; TK=$($DA local clean --orphans 2>&1 | tok)
find "$AR" -name 'qargi-run.AAAAAA-*' -delete
out=$($DA local clean --orphans --plan "$TK" 2>&1); rc=$?; A=$AR/$(basename "$(find "$AR" -name 'qargi-run.AAAAAA-*')")
{ [ ! -e "$T/shm/qargi-run.AAAAAA" ] && [ "$(tar -xzOf "$A" qargi-run.AAAAAA/f)" = "left AAAAAA" ] && [ "$(last local:clean-orphans)" = "" ]; } \
  && ok "the token alone archives an orphan, removes it and logs no words" || no "orphans apply (rc=$rc): $out"
{ [ -f "$T/shm/qargi-run.BBBBBB/huge" ] && grep -q "^kept $T/shm/qargi-run.BBBBBB: .*512 MiB" <<<"$out"; } && ok "one that cannot be archived is kept, and says why" || no "large orphan: $out"
TK=$($DA local clean --orphans 2>&1 | tok); $DA local clean --orphans --plan "$TK" --approved "yes, that one too" >/dev/null 2>&1
{ [ ! -e "$T/shm/qargi-run.BBBBBB" ] && [ "$(last local:clean-orphans)" = "yes, that one too" ]; } && ok "with the owner's words it goes" || no "large orphan with words"

# --- 6. a pack of the library
$DA skill new gone --compatible any >/dev/null 2>&1; echo "a text of my own" >> "$T/c/packs/skills/gone/SKILL.md"
printf '{"name":"gonetool","type":"url","url":"https://example.net/mcp"}\n' > "$T/c/packs/tools/gonetool.json" 2>/dev/null || { mkdir -p "$T/c/packs/tools"; printf '{"name":"gonetool"}\n' > "$T/c/packs/tools/gonetool.json"; }
echo '{"kind":"tool"}' > "$T/c/packs/tools/gonetool.pack.json"
mv "$AR" "$T/aside"; echo x > "$AR"
for k in "skill gone" "tool gonetool"; do
  # shellcheck disable=SC2086
  out=$($DA ${k% *} remove ${k#* } 2>&1); rc=$?
  { [ "$rc" != 0 ] && grep -q "was not removed" <<<"$out" && [ -f "$T/c/packs/skills/gone/SKILL.md" ] && [ -f "$T/c/packs/tools/gonetool.json" ]; } && ok "${k% *} remove removes nothing when it cannot be archived" || no "$k (rc=$rc): $out"
done
rm "$AR"; mv "$T/aside" "$AR"
out=$($DA skill remove gone 2>&1 && $DA tool remove gonetool 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$T/c/packs/skills/gone" ] && [ ! -e "$T/c/packs/tools/gonetool.json" ] && [ ! -e "$T/c/packs/tools/gonetool.pack.json" ] \
  && tar -xzOf "$(find "$AR" -name 'skill-gone-*')" skill-gone/SKILL.md | grep -q "a text of my own" && tar -tzf "$(find "$AR" -name 'skill-gone-*')" | grep -qx skill-gone/.pack.json \
  && tar -xzOf "$(find "$AR" -name 'tool-gonetool.json-*')" | grep -q gonetool && tar -xzOf "$(find "$AR" -name 'tool-gonetool.pack.json-*')" | grep -q kind; } \
  && ok "skill remove and tool remove archive the pack and its record first" || no "packs (rc=$rc): $out $(ls "$AR")"
grep -qF "move skill-gone from there to " <<<"$out" && ok "and say how to put it back" || no "restore of a skill: $out"
mkdir -p "$T/c/packs/skills/hollow"; out=$($DA skill remove hollow 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$T/c/packs/skills/hollow" ]; } && ok "an empty pack directory, which has nothing to archive, is removed" || no "empty pack (rc=$rc): $out"
exit $fail
