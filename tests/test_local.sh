#!/usr/bin/env bash
# The local never-push barrier on a throwaway repository and remote. Run: tests/test_local.sh [PART]
set -u
# PART picks what runs: the suite runs the four parts as four steps beside each other (tests/suite.txt; tests/test_ci.py checks that it
# names each once). clean: prepare, the never-push check of verify, submodules, the TMP of a run and local clean with the files it keeps;
# refs: the lead-side moves verify accepts, refs/qargi/ and refs/check-record/, --discard, a recorded TMP that is a link or another run's, and the registry as the
# source of a run's repository; list: local list, clean --applied, --stale and --orphans, the render warning of prepare, --profile, the
# coordinator label and the ref journal's byte-for-byte paths; saved: the saved copy a verify makes, a run whose directory is gone and the
# cleanups that resume. Every part runs the setup and the fixture lines outside the `if part` blocks (the repositories r2 and r6 and the
# helpers more than one part uses) and makes its own runs; without PART, all of them in order.
PARTS="clean refs list saved"
PART=${1:-all}
[[ $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_local.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }   # a name not in PARTS stops the test
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# Lead-state fixtures use private modes and their own configured Git identities.
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0
# only for a run a case starts from, never for a case about prepare (tests/prepared_run.py)
prepared() { python3 "$ROOT/tests/prepared_run.py" "$T/.prepared" "$@"; }
export QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T
git init -q -b main "$T/r" && git -C "$T/r" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
git init -q --bare "$T/remote.git" && git -C "$T/r" remote add origin "$T/remote.git" && git -C "$T/r" push -q origin main
# a read-only role (or a profile) is looked up through the repository's project, and its models.provider (there is no default provider)
mkdir -p "$T/c/projects"
jq -n --arg p "$T/r" '{schema:1,project:"rproj",repo:{url:"https://github.com/example/rproj",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/rproj.json"
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
# A lead-created apply fixture accompanies the compatibility mirror.
record_applied() { # RUN BRANCH TIP
  mkdir -p "$T/s/apply"; chmod 700 "$T/s/apply"
  jq -nc --arg run "$1" --arg branch "$2" --arg tip "$3" \
    '{schema:1,run:$run,branch:$branch,tip:$tip,status:"done"}' > "$T/s/apply/${1##*/}.json"
}
if part clean; then
eval "$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r" --base main --slug demo --scratch "$T" | sed '/^$/,$d' | sed 's/^/export /')"
[ "$($GIT -C "$CLONE" branch --show-current)" = agent/demo ] && ok "clone is on agent/demo" || no "branch"
echo x > "$CLONE/f"; $GIT -C "$CLONE" add f && $GIT -C "$CLONE" commit -q -m work && ok "commit through the wrapper"
[ "$($GIT -C "$CLONE" log -1 --format=%an)" = qargi ] && ok "author is qargi" || no "author"
$GIT -C "$CLONE" push origin agent/demo >/dev/null 2>&1 && no "git push origin succeeded" || ok "git push origin fails"
git -C "$CLONE" remote -v | grep -q "$T/r" && no "the clone knows the real repository" || ok "the clone does not know the real repository path"
out=$("$ROOT/bin/qargi" local verify "$RUN" 2>&1); rc=$?
[ $rc = 1 ] && grep -q "OUT is empty: the member did not collect" <<<"$out" && ok "verify fails first when the clone has commits and OUT holds neither patches nor a report" || no "verify of an uncollected run (rc=$rc): $out"
echo "# report" > "$RUN/out/report.md"
out=$("$ROOT/bin/qargi" local verify "$RUN" 2>&1); rc=$?
[ "$rc" = 0 ] && ok "verify passes after a clean run" || no "verify clean: $out"
{ grep -q '^refs unchanged: observed snapshots only; scope and unavailable remotes: qargi help local verify$' <<<"$out" && ! grep -qiE 'nothing was pushed|no push|never pushed' <<<"$out"; } \
  && ok "unchanged success names snapshot coverage without a universal no-push assurance" || no "unchanged success claim: $out"
[ "$(cat "$RUN/ability")" = build ] && ok "the run records its ability (build by default)" || no "ability file"
R2=$("$ROOT/bin/qargi" local prepare --repo "$T/r" --base main --slug rev --scratch "$T" --role review | sed -n '1,/^$/s/^RUN=//p')
[ "$(cat "$R2/ability")" = review ] && ok "--role review is recorded for the guard" || no "review ability"
"$ROOT/bin/qargi" local prepare --done true --repo "$T/r" --base main --slug bad --scratch "$T" --role deploy >/dev/null 2>&1 && no "an unknown ability was accepted" || ok "an unknown ability is refused"
out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r" --base main --slug old --scratch "$T" --ability review 2>&1); rc=$?
[ $rc != 0 ] && grep -q "unknown option --ability" <<<"$out" && ok "--ability is gone: an unknown option" || no "--ability still accepted: $out"
git -C "$CLONE" push -q "$T/remote.git" agent/demo 2>/dev/null   # a bypass with plain git
"$ROOT/bin/qargi" local verify "$RUN" >/dev/null 2>&1 && no "verify missed a push to the remote" || ok "verify catches a push to the remote"
[ "$(jq -r 'select(.slug=="demo") | .run' "$T/s/local-runs.jsonl")" = "$RUN" ] && [ "$(wc -l < "$T/s/local-runs.jsonl")" = 2 ] && ok "prepare registers each run (one line, run directory, slug, ability, base, start)" || no "registry: $(cat "$T/s/local-runs.jsonl")"
grep -qiE '(^|[^[:alnum:]])token([^[:alnum:]]|$)|secret' "$T/s/local-runs.jsonl" && no "the registry holds a secret" || ok "the registry holds a repository path and no token"
[ "$(jq -r 'select(.slug=="demo") | .tmpdir' "$T/s/local-runs.jsonl")" = "$TMP" ] && [ "$(jq -r 'select(.slug=="demo") | .slug' "$T/s/local-runs.jsonl")" = demo ] \
  && ok "the registry names each run's temporary directory (and its slug): the lead's record of what clean removes" || no "registry tmpdir: $(cat "$T/s/local-runs.jsonl")"
# a submodule the role declares (roles.build.tools, kind submodule) is checked out in the clone from the lead's copy, offline, push disabled
git init -q -b main "$T/sub" && git -C "$T/sub" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
git -C "$T/r" -c protocol.file.allow=always submodule add -q "$T/sub" vendor/acme-test && git -C "$T/r" -c user.name=t -c user.email=t@example.net commit -qm sub
git -C "$T/sub" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m two; SUBSHA=$(git -C "$T/sub" rev-parse HEAD)
git -C "$T/r/vendor/acme-test" fetch -q origin && git -C "$T/r/vendor/acme-test" checkout -q "$SUBSHA" && git -C "$T/r" add vendor/acme-test && git -C "$T/r" -c user.name=t -c user.email=t@example.net commit -qm bump
cp "$T/c/projects/rproj.json" "$T/rproj.bak"; jq '.roles.build.tools=[{kind:"submodule",name:"acme-test",path:"vendor/acme-test"}]' "$T/rproj.bak" > "$T/c/projects/rproj.json"
out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r" --base main --slug sub1 --scratch "$T" 2>"$T/sub1.err"); S1=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
grep -q '^SUBMODULES=vendor/acme-test$' <<<"$out" && ok "prepare prints SUBMODULES=path for a declared submodule it checked out" || no "SUBMODULES line: $out"
[ "$(git -C "$S1/clone/vendor/acme-test" rev-parse HEAD 2>/dev/null)" = "$SUBSHA" ] && ok "the clone has the submodule at the commit HEAD records (fetched by nobody: the lead's copy)" || no "submodule checkout: $(cat "$T/sub1.err")"
[ "$(git -C "$S1/clone/vendor/acme-test" remote get-url --push origin)" = DISABLED ] && ok "the submodule's push URL is disabled" || no "submodule push url"
case $(git -C "$S1/clone/vendor/acme-test" remote get-url origin) in "$S1"/sub/*) ok "its origin is the run's own copy, not the lead's repository";; *) no "submodule origin: $(git -C "$S1/clone/vendor/acme-test" remote get-url origin)";; esac
git clone -q "$T/r" "$T/rs2"   # a lead's checkout that never initialised the submodule: no objects of it on this host
jq --arg p "$T/rs2" '.project="rs2proj" | .repo.path=$p | .repo.url="https://github.com/example/rs2proj"' "$T/c/projects/rproj.json" > "$T/c/projects/rs2proj.json"
out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/rs2" --base main --slug sub2 --scratch "$T" 2>"$T/sub2.err"); S2=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
[ -n "$S2" ] && ! grep -q '^SUBMODULES=' <<<"$out" && grep -q 'qargi: note: submodule vendor/acme-test is not initialised in' "$T/sub2.err" && grep -q 'nothing is fetched' "$T/sub2.err" \
  && ok "a submodule whose objects are not on this host is a note, nothing is fetched and the run is still made" || no "unavailable submodule: $out $(cat "$T/sub2.err")"
[ ! -e "$S2/clone/vendor/acme-test/.git" ] && ok "and the clone's submodule is left alone" || no "submodule fetched"
rm -rf "$S1" "$S2" "$T/c/projects/rs2proj.json"; mv "$T/rproj.bak" "$T/c/projects/rproj.json"; sed -i '/"slug":"sub[12]"/d' "$T/s/local-runs.jsonl"
# TMP is made, its identity read and its generation token written in one step, before the repository is cloned; the lifecycle record that follows the clones
# refuses a directory that took TMP's place in between (a lead-owned one of mode 700 got an identity and a token of its own, and both launch checks accepted it).
# The seam: a git first on PATH that, at prepare's bare clone, moves the TMP prepare made aside and puts another directory of mode 700 at its path
SWB=$T/swapbin; mkdir -p "$SWB" "$T/swp" "$T/swt"; REALGIT=$(command -v git)
printf '%s\n' '#!/usr/bin/env bash' \
  'if [ "${1:-}" = clone ] && [ "${2:-}" = -q ] && [ "${3:-}" = --bare ] && [ "${SWAP_TMP:-none}" != none ]; then' \
  '  run=${*: -1}; run=${run%/bare.git}; tmp=$(cat "$run/tmpdir")' \
  '  mv "$tmp" "$tmp.away" && mkdir -m 700 "$tmp"' \
  '  [ "$SWAP_TMP" != token ] || cp -p "$tmp.away/.qargi-generation" "$tmp/"' \
  'fi' \
  "exec $REALGIT \"\$@\"" > "$SWB/git"; chmod 755 "$SWB/git"
swprep() { # SWAP_TMP QARGI_RUN_TMP SLUG -> prepare through the seam; sets out, rc
  out=$(SWAP_TMP=$1 QARGI_RUN_TMP=$2 PATH="$SWB:$PATH" "$ROOT/bin/qargi" local prepare --done true --repo "$T/r" --base main --slug "$3" --scratch "$T/swp" 2>&1); rc=$?
}
nreg=$(wc -l < "$T/s/local-runs.jsonl"); nlc=$(find "$T/s/attempts" -mindepth 1 -maxdepth 1 -name 'qargi.*' | wc -l)
for mode in dir token; do
  swprep "$mode" "$T/swt" "swap-$mode"; ST=$(find "$T/swt" -mindepth 1 -maxdepth 1 -name 'qargi-run.??????' | head -1)
  { [ "$rc" = 1 ] && grep -q '^qargi-refusal/1 ' <<<"$out" && grep -qF 'refused [prepare-tmp-replaced]' <<<"$out" && grep -q 'was replaced by another directory since prepare made it' <<<"$out" \
    && [ "$(wc -l < "$T/s/local-runs.jsonl")" = "$nreg" ] && [ -z "$(ls -A "$T/swp")" ] \
    && [ "$(find "$T/s/attempts" -mindepth 1 -maxdepth 1 -name 'qargi.*' | wc -l)" = "$nlc" ] \
    && [ -n "$ST" ] && [ -d "$ST" ] && [ -d "$ST.away" ] && grep -qF "$ST is not the directory prepare made: it is left as it is" <<<"$out" && ! grep -q Traceback <<<"$out"; } \
    && ok "a TMP replaced while prepare clones ($mode) is refused [prepare-tmp-replaced]: nothing registered, no lifecycle state, the run removed, the directory there left" \
    || no "TMP swap during the clones ($mode, rc=$rc): $out; scratch $(ls -A "$T/swp"); tmp $(ls -A "$T/swt")"
  rm -rf "${T:?}/swt/"* "${T:?}/swp/"*
done
# the TMP made on disk in the run (no usable QARGI_RUN_TMP): the run is emptied but for the directory that took RUN/tmp's place
swprep dir "$T/no-such-tmp-parent" swap-disk; SD=$(find "$T/swp" -mindepth 1 -maxdepth 1 -name 'qargi.*' | head -1)
{ [ "$rc" = 1 ] && grep -qF 'refused [prepare-tmp-replaced]' <<<"$out" && [ "$(wc -l < "$T/s/local-runs.jsonl")" = "$nreg" ] \
  && [ -n "$SD" ] && [ "$(ls -A "$SD")" = tmp ] && [ -d "$SD/tmp" ] && [ -z "$(ls -A "$SD/tmp")" ]; } \
  && ok "a RUN/tmp replaced while prepare clones is refused too: nothing registered, the run emptied but for the directory there, which is left" \
  || no "RUN/tmp swap (rc=$rc): $out; run $(ls -A "$SD" 2>&1)"
rm -rf "${T:?}/swp/"*
# the same seam with nothing swapped: prepare records the TMP it made, with the token it wrote
swprep none "$T/swt" swap-none; SN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); STN=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
{ [ "$rc" = 0 ] && [ -n "$SN" ] && [ "$(jq -r .tmp.path "$T/s/attempts/${SN##*/}/work.json")" = "$STN" ] \
  && [ "$(jq -r .tmp.generation "$T/s/attempts/${SN##*/}/work.json")" = "$(cat "$STN/.qargi-generation")" ] \
  && [ "$(jq -r '.tmp.inode[1]' "$T/s/attempts/${SN##*/}/work.json")" = "$(stat -c %i "$STN")" ]; } \
  && ok "an ordinary prepare records the TMP it made: its path, inode and the token in it" || no "ordinary prepare through the seam (rc=$rc): $out"
QARGI_RUN_TMP=$T/swt "$ROOT/bin/qargi" local clean "$SN" --discard >/dev/null 2>&1; rm -rf "$SWB" "$T/swp" "$T/swt"
fi
# clean: collected output can be removed after its safety checks, without granting verification
git init -q -b main "$T/r2" && git -C "$T/r2" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
if part clean; then
out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug c1 --scratch "$T"); C1=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); TM=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
[ -d "$TM" ] && [ "$(cat "$C1/tmpdir")" = "$TM" ] && ok "prepare makes a private temporary directory and prints it as TMP" || no "TMP: $out"
case $TM in "$T"/qargi-run.*) ok "it is under QARGI_RUN_TMP (tmpfs by default)";; "$C1"/tmp) ok "it is inside the run when there is no tmpfs";; *) no "TMP place $TM";; esac
touch "$TM/sandbox-file"; mkdir -p "$TM/a/b"
"$ROOT/bin/qargi" local clean "$C1" >/dev/null 2>&1 && no "clean removed a run with no manifest" || ok "clean refuses a run whose output has no manifest"
[ -d "$C1" ] && [ -d "$TM" ] && ok "and removes nothing" || no "refused clean removed things"
echo '{}' > "$C1/out/manifest.json"
git -C "$T/r2" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m moved
"$ROOT/bin/qargi" local clean "$C1" >/dev/null 2>&1 && no "clean removed a run whose refs changed" || ok "clean refuses when the repository's refs changed (evidence)"
[ -d "$C1" ] && ok "the evidence stays" || no "evidence removed"
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug c2 --scratch "$T"); C2=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); TM2=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
echo '{}' > "$C2/out/p--manifest.json"; touch "$TM2/leftover"
mkdir -p "$TM2/ro/in" "$T/outside-ro"; touch "$TM2/ro/in/f"; ln -s "$T/outside-ro" "$TM2/ro/link"; chmod 500 "$TM2/ro/in" "$TM2/ro" "$T/outside-ro"
"$ROOT/bin/qargi" local clean "$C2" >/dev/null 2>&1 && [ ! -e "$C2" ] && [ ! -e "$TM2" ] && [ "$(stat -c %a "$T/outside-ro")" = 500 ] \
  && ok "clean removes the run and its temporary directory, with read-only directories in it, and changes nothing behind a link" || no "clean: $C2 $TM2"; chmod 700 "$T/outside-ro"
# in a user namespace, where this user may mount: the root of another filesystem in the tree keeps its mode, and what lies beside it goes
mkdir -p "$T/mnt/tree/ro" "$T/mnt/tree/m"; touch "$T/mnt/tree/ro/f"; chmod 500 "$T/mnt/tree/ro"
sed -n '/^gone() {/p; /^remove_tree() {/,/^}/p' "$ROOT/lib/local.sh" > "$T/mnt/fn.sh"
if unshare -rm true 2>/dev/null; then
  out=$(QARGI_TOOL=$ROOT unshare -rm bash -c 'mount -t tmpfs -o mode=0555 none "$1/tree/m" || exit 9; . "$1/fn.sh"; remove_tree "$1/tree"; stat -c %a "$1/tree/m"; ls "$1/tree"' _ "$T/mnt" 2>&1)
  { grep -qx 555 <<<"$out" && [ "$(tail -n 1 <<<"$out")" = m ] && ! grep -qx ro <<<"$out"; } && ok "a removal changes no mode on a filesystem mounted in the tree" || no "mounted filesystem: $out"
else echo "skip: this user may not mount in a namespace here, so the mounted filesystem is not tested"; fi
chmod -R u+rwx "$T/mnt"; rm -r "${T:?}/mnt"
[ -d "$TM" ] && ok "another run's temporary directory is untouched" || no "touched another run's tmp"
# the registry (one line per run) records the clean: the line stays, marked cleaned, so a cleaned run is never listed as an open task
fi
regline() { jq -c --arg r "$1" 'select(.run == $r)' "$T/s/local-runs.jsonl"; }
if part clean; then
[ "$(regline "$C2" | wc -l)" = 1 ] && [ -n "$(regline "$C2" | jq -r '.cleaned // ""')" ] && [ "$(regline "$C2" | jq -r '.verified // ""')" = "" ] \
  && ok "clean marks the run cleaned without granting verification, still one line per run" || no "registry after clean: $(regline "$C2")"
[ "$(stat -c %a "$T/s/local-runs.jsonl")" = 600 ] && ok "the registry keeps mode 600 after the mark" || no "registry mode $(stat -c %a "$T/s/local-runs.jsonl")"
[ -z "$(regline "$C1" | jq -r '.cleaned // ""')" ] && ok "a run clean refused is not marked cleaned" || no "refused clean marked: $(regline "$C1")"
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug c3 --scratch "$T"); C3=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
"$ROOT/bin/qargi" local clean "$C3" --discard >/dev/null 2>&1 && [ ! -e "$C3" ] && ok "--discard cleans a run that produced no manifest" || no "discard"
[ -n "$(regline "$C3" | jq -r '.cleaned // ""')" ] && ok "--discard marks the line cleaned too" || no "registry after discard: $(regline "$C3")"
"$ROOT/bin/qargi" local clean "$T" >/dev/null 2>&1 && no "clean accepted a directory that is not a run" || ok "clean refuses a directory that prepare did not make"
# clean never drops finished work that is not merged: a run whose clone holds commits needs them applied and merged first
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug c4 --scratch "$T"); C4=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); G4=$(sed -n '1,/^$/s/^GIT=//p' <<<"$out"); CL4=$(sed -n '1,/^$/s/^CLONE=//p' <<<"$out")
echo y > "$CL4/g"; $G4 -C "$CL4" add g && $G4 -C "$CL4" commit -q -m work; echo '{}' > "$C4/out/manifest.json"; echo r > "$C4/out/report.md"
"$ROOT/bin/qargi" local verify "$C4" >/dev/null 2>&1
"$ROOT/bin/qargi" local clean "$C4" >/dev/null 2>&1 && no "clean removed a run with commits that were never applied" || ok "clean refuses a run whose commits were never applied"
[ -d "$C4" ] && ok "and the finished work stays" || no "unapplied work was removed"
TREE=$(git -C "$T/r2" rev-parse 'main^{tree}'); AT=$(git -C "$T/r2" -c user.name=t -c user.email=t@example.net commit-tree -p main -m work "$TREE")
git -C "$T/r2" update-ref refs/heads/agent/c4 "$AT"; printf 'agent/c4 %s now\n' "$AT" > "$C4/applied"; record_applied "$C4" agent/c4 "$AT"
"$ROOT/bin/qargi" local clean "$C4" >/dev/null 2>&1 && no "clean removed an applied but unmerged run" || ok "clean refuses a run applied to agent/c4 but not merged into another branch"
git -C "$T/r2" update-ref refs/heads/feature/x "$AT"
"$ROOT/bin/qargi" local clean "$C4" >/dev/null 2>&1 && [ ! -e "$C4" ] && ok "clean removes it once the applied tip is on another branch" || no "clean after merge"
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug c5 --scratch "$T"); C5=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); G5=$(sed -n '1,/^$/s/^GIT=//p' <<<"$out"); CL5=$(sed -n '1,/^$/s/^CLONE=//p' <<<"$out")
echo z > "$CL5/h"; $G5 -C "$CL5" add h && $G5 -C "$CL5" commit -q -m work; echo '{}' > "$C5/out/manifest.json"; echo r > "$C5/out/report.md"; "$ROOT/bin/qargi" local verify "$C5" >/dev/null 2>&1
err=$("$ROOT/bin/qargi" local clean "$C5" --discard 2>&1) && [ ! -e "$C5" ] && grep -q 'dropped 1 unmerged commit' <<<"$err" && ok "--discard drops it on purpose and says how many commits" || no "discard: $err"
# clean removes OUT, but a file the member left beside the standard set (patches/, manifest.json, series.md, log.txt, run.bundle, report.md, transcript, transcript.err) is
# copied to the state first (STATE/runs-kept/RUN-ID/, at its path in OUT), one line each says where it went, and nothing else changes
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k1 --scratch "$T"); K1=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); KID=${K1##*/}
mkdir -p "$K1/out/patches" "$K1/out/notes"
for f in manifest.json series.md log.txt run.bundle report.md transcript transcript.err; do echo "std $f" > "$K1/out/$f"; done
echo 'diff one' > "$K1/out/proposed-one.diff"; echo 'note' > "$K1/out/notes/why.txt"; ln -s /nonexistent "$K1/out/side-link"
out=$("$ROOT/bin/qargi" local clean "$K1" 2>&1); rc=$?
KD=$T/s/runs-kept/$KID
{ [ "$rc" = 0 ] && [ ! -e "$K1" ] && [ "$(cat "$KD/proposed-one.diff")" = 'diff one' ] && [ "$(cat "$KD/notes/why.txt")" = note ] \
  && grep -qxF "kept proposed-one.diff: copied to $KD/proposed-one.diff" <<<"$out" && grep -qxF "kept notes/why.txt: copied to $KD/notes/why.txt" <<<"$out" \
  && [ "$(grep -c '^kept ' <<<"$out")" = 2 ] && [ "$(find "$KD" -type f | wc -l)" = 2 ]; } \
  && ok "clean copies the files a member left beside the standard set to the state (runs-kept/RUN-ID, at their paths) and prints one line for each" || no "clean side files (rc=$rc): $out $(find "$T/s/runs-kept" 2>&1)"
{ [ ! -e "$KD/manifest.json" ] && [ ! -e "$KD/report.md" ] && [ ! -e "$KD/series.md" ] && [ ! -e "$KD/log.txt" ] && [ ! -e "$KD/run.bundle" ] && [ ! -e "$KD/transcript.err" ] \
  && [ ! -e "$KD/patches" ] && [ ! -e "$KD/side-link" ] && [ ! -L "$KD/side-link" ]; } \
  && ok "the standard set, the patches and a link are not copied" || no "std files copied: $(find "$KD")"
[ "$(stat -c %a "$T/s/runs-kept")" = 700 ] && [ "$(stat -c %a "$KD")" = 700 ] && ok "the copies are private (mode 700 directories)" || no "runs-kept modes: $(stat -c '%n %a' "$T/s/runs-kept" "$KD")"
# An unverified collection is held even when the clone has no commits.
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug khold --scratch "$T"); KH=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
mkdir -p "$KH/out/patches"; echo only > "$KH/out/patches/0001-x.patch"; echo '{}' > "$KH/out/manifest.json"
out=$("$ROOT/bin/qargi" local clean "$KH" 2>&1); rc=$?
{ [ "$rc" != 0 ] && grep -q 'patches were never applied' <<<"$out" && [ "$(cat "$KH/out/patches/0001-x.patch")" = only ] && [ -d "$KH/clone" ]; } \
  && ok "unverified patches keep the run intact" || no "unverified collection: $out"
"$ROOT/bin/qargi" local clean "$KH" --discard >/dev/null 2>&1 && [ ! -e "$T/s/runs-kept/${KH##*/}/patches" ] || no "discard copies patches"
# a run with nothing beside the standard set: no line, no copy; --discard copies too
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k2 --scratch "$T"); K2=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
echo '{}' > "$K2/out/manifest.json"; echo r > "$K2/out/report.md"
out=$("$ROOT/bin/qargi" local clean "$K2" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K2" ] && ! grep -q '^kept ' <<<"$out" && [ ! -e "$T/s/runs-kept/${K2##*/}" ]; } && ok "a run with only the standard set copies nothing and prints no kept line" || no "clean without side files (rc=$rc): $out"
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k3 --scratch "$T"); K3=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
echo 'late' > "$K3/out/proposed-late.diff"
out=$("$ROOT/bin/qargi" local clean "$K3" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K3" ] && [ "$(cat "$T/s/runs-kept/${K3##*/}/proposed-late.diff")" = late ] && grep -q '^kept proposed-late.diff: copied to ' <<<"$out"; } \
  && ok "clean --discard keeps the side files too" || no "discard side files (rc=$rc): $out"
# a copy that cannot be made stops the clean before anything is removed
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k4 --scratch "$T"); K4=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); K4T=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
echo 'precious' > "$K4/out/proposed-x.diff"; echo '{}' > "$K4/out/manifest.json"
mv "$T/s/runs-kept" "$T/s/runs-kept.real"; ln -s "$T/s/runs-kept.real" "$T/s/runs-kept"
out=$("$ROOT/bin/qargi" local clean "$K4" 2>&1); rc=$?
{ [ "$rc" != 0 ] && grep -qF "$T/s/runs-kept is a link, so nothing can be kept in it: nothing was removed" <<<"$out" && [ -f "$K4/out/proposed-x.diff" ] && [ -d "$K4T" ]; } \
  && ok "a runs-kept that is a link stops clean: the run, its OUT and its TMP stay" || no "runs-kept link (rc=$rc): $out"
rm -f "$T/s/runs-kept"; mv "$T/s/runs-kept.real" "$T/s/runs-kept"
"$ROOT/bin/qargi" local clean "$K4" >/dev/null 2>&1; [ ! -e "$K4" ] && [ "$(cat "$T/s/runs-kept/${K4##*/}/proposed-x.diff")" = precious ] && ok "and the clean after the fix keeps the file and removes the run" || no "clean after the link was fixed: $(ls "$K4" 2>&1)"
# the last line of the kept lines says to delete the directory when done; a file named transcript-notes.md is the member's and is kept (transcript and transcript.err are not)
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k9 --scratch "$T"); K9=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); K9D=$T/s/runs-kept/${K9##*/}
echo t > "$K9/out/transcript"; echo t > "$K9/out/transcript.err"; echo old > "$K9/out/report.md.previous"; echo 'my notes' > "$K9/out/transcript-notes.md"
out=$("$ROOT/bin/qargi" local clean "$K9" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$K9D/transcript-notes.md")" = 'my notes' ] && [ ! -e "$K9D/transcript" ] && [ ! -e "$K9D/transcript.err" ] && [ ! -e "$K9D/report.md.previous" ] && [ "$(grep -c '^kept ' <<<"$out")" = 1 ] \
  && [ "$(grep -n '^delete ' <<<"$out" | cut -d: -f1)" = "$(( $(grep -n '^kept ' <<<"$out" | cut -d: -f1) + 1 ))" ] \
  && grep -qxF "delete $K9D when you no longer need these files (qargi never removes it)" <<<"$out"; } \
  && ok "transcript and transcript.err are the standard names (not kept), transcript-notes.md is kept, and a last line names the directory to delete" || no "transcript names (rc=$rc): $out $(find "$K9D" 2>&1)"
# a file over 64 MiB cannot be kept: a plain clean refuses, naming it and its size, and removes nothing (and copies nothing); --discard warns and drops it, keeping the rest
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k7 --scratch "$T"); K7=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); K7D=$T/s/runs-kept/${K7##*/}
echo small > "$K7/out/a-small.txt"; truncate -s 65M "$K7/out/b-huge.bin"; echo '{}' > "$K7/out/manifest.json"; truncate -s 65M "$K7/out/c"$'\t'"tab.bin"
out=$("$ROOT/bin/qargi" local clean "$K7" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$K7" ] && [ -f "$K7/out/b-huge.bin" ] && [ ! -e "$K7D" ] \
  && grep -qF "b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed. Move it out of OUT (or delete it), then clean again (qargi local clean $K7 --discard drops it with the run)" <<<"$out"; } \
  && ok "a plain clean refuses a file over 64 MiB, naming it and its size: nothing is removed and nothing is copied" || no "over the limit, plain (rc=$rc): $out"
rm -f "$K7/out/b-huge.bin"
out=$("$ROOT/bin/qargi" local clean "$K7" 2>&1); rc=$?
WANT=$(printf '%q' "c"$'\t'"tab.bin"); RAW="c"$'\t'"tab.bin"
{ [ "$rc" != 0 ] && [ -d "$K7" ] && grep -qF "$WANT is 68157440 bytes" <<<"$out" && ! grep -qF "$RAW" <<<"$out"; } \
  && ok "a name with a control character is shown in the form printf %q gives it" || no "control character name (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$K7" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K7" ] && [ -f "$K7D/a-small.txt" ] && [ ! -e "$K7D/b-huge.bin" ] \
  && grep -qF "qargi: warning: not kept: $WANT is 68157440 bytes, over the 64 MiB that clean keeps; it is dropped with " <<<"$out" \
  && grep -q '^kept a-small.txt: copied to ' <<<"$out"; } \
  && ok "clean --discard: a file over 64 MiB is a warning and goes with the run, the small file is kept" || no "over the limit, discard (rc=$rc): $out"
# a copy that fails midway (ulimit -f stops the write after 1 MiB, with SIGXFSZ ignored so cp gets an error): no partial file, no kept line, the run stays and the fix is named
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k5 --scratch "$T"); K5=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); K5D=$T/s/runs-kept/${K5##*/}
echo small > "$K5/out/a-small.txt"; echo '{}' > "$K5/out/manifest.json"; head -c 3145728 /dev/zero > "$K5/out/b-big.bin"
out=$( ( ulimit -f 1024; trap '' XFSZ; "$ROOT/bin/qargi" local clean "$K5" ) 2>&1 ); rc=$?
{ [ "$rc" != 0 ] && [ -f "$K5/out/b-big.bin" ] && [ -d "$K5" ] && [ ! -e "$K5D/b-big.bin" ] && ! grep -q '^kept ' <<<"$out" \
  && grep -q 'could not keep b-big.bin in ' <<<"$out" && grep -q "the files copied so far are in $K5D\$" <<<"$out" && grep -q "nothing was removed. Remove b-big.bin from $K5/out or move it out of the run, then clean again" <<<"$out"; } \
  && ok "a copy that fails leaves no partial file and prints no kept line (even for a file copied before it); the run stays and the message says to take the file out of OUT" || no "failed copy (rc=$rc): $out $(find "$K5D" -type f -printf '%p %s\n' 2>&1)"
rm -f "$K5/out/b-big.bin"
out=$("$ROOT/bin/qargi" local clean "$K5" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K5" ] && grep -qxF "kept a-small.txt: already in $K5D/a-small.txt" <<<"$out" && [ "$(cat "$K5D/a-small.txt")" = small ]; } \
  && ok "and once the file is out of OUT, clean finishes (the small file, copied by the clean that failed, is kept already)" || no "clean after the file was removed (rc=$rc): $out"
# the same under --discard: a warning, the discard goes on, the partial file is gone, the file that was copied is kept
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k6 --scratch "$T"); K6=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); K6D=$T/s/runs-kept/${K6##*/}
echo small > "$K6/out/a-small.txt"; head -c 3145728 /dev/zero > "$K6/out/b-big.bin"
out=$( ( ulimit -f 1024; trap '' XFSZ; "$ROOT/bin/qargi" local clean "$K6" --discard ) 2>&1 ); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K6" ] && [ ! -e "$K6D/b-big.bin" ] && [ -f "$K6D/a-small.txt" ] && grep -q "^qargi: warning: could not keep b-big.bin in .*; $K6 is dropped on purpose" <<<"$out" \
  && grep -q '^kept a-small.txt: copied to ' <<<"$out"; } \
  && ok "clean --discard: a failed copy is a warning, the discard goes on, no partial file is left" || no "discard failed copy (rc=$rc): $out $(find "$K6D" -type f 2>&1)"
# the refusal names the path that is a link: runs-kept/RUN-ID as well as runs-kept
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug k8 --scratch "$T"); K8=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); K8D=$T/s/runs-kept/${K8##*/}
echo x > "$K8/out/proposed-y.diff"; echo '{}' > "$K8/out/manifest.json"; mkdir -p "$T/kept-elsewhere"; ln -s "$T/kept-elsewhere" "$K8D"
out=$("$ROOT/bin/qargi" local clean "$K8" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$K8" ] && grep -qF "$K8D is a link, so nothing can be kept in it: nothing was removed" <<<"$out" && ! grep -q "$T/s/runs-kept is a link" <<<"$out" && [ -z "$(ls -A "$T/kept-elsewhere")" ]; } \
  && ok "a runs-kept/RUN-ID that is a link is named as the link, nothing is written through it and nothing is removed" || no "runs-kept/ID link (rc=$rc): $out"
rm -f "$K8D"; "$ROOT/bin/qargi" local clean "$K8" --discard >/dev/null 2>&1
# the inventory of OUT must be whole: a directory that cannot be read stops a plain clean with nothing removed and nothing copied, and --discard names it, keeps what it could read and goes on
kr() { prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug "$1" --scratch "$T" | sed -n '1,/^$/s/^RUN=//p'; }
K10=$(kr k10); K10D=$T/s/runs-kept/${K10##*/}
echo keepme > "$K10/out/proposed-a.diff"; echo '{}' > "$K10/out/manifest.json"; mkdir "$K10/out/locked"; chmod 000 "$K10/out/locked"
out=$("$ROOT/bin/qargi" local clean "$K10" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -f "$K10/out/proposed-a.diff" ] && [ -d "$K10/out/locked" ] && [ ! -e "$K10D" ] && grep -qF "could not inspect everything in $K10/out, so what it holds cannot be kept: nothing was removed." <<<"$out" \
  && grep -qF 'locked: cannot be opened (Permission denied)' <<<"$out" && [ -z "$(jq -r --arg r "$K10" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ]; } \
  && ok "a directory in OUT that cannot be read stops a plain clean: it is named, nothing is copied and nothing is removed" || no "unreadable directory, plain (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$K10" --discard 2>&1); rc=$?; tok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
{ [ "$rc" = 1 ] && [ -n "$tok" ] && [ -d "$K10/out/locked" ] && [ ! -e "$K10D" ] && grep -qF 'clean-archive-failed' <<<"$out"; } \
  && ok "clean --discard cannot archive it either: refused with a plan, nothing is removed" || no "unreadable directory, discard without words (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$K10" --discard --plan "$tok" --approved "go" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K10" ] && [ "$(cat "$K10D/proposed-a.diff")" = keepme ] && grep -qF 'qargi: warning: could not inspect locked: cannot be opened (Permission denied); whatever it holds is dropped with ' <<<"$out" \
  && grep -q '^kept proposed-a.diff: copied to ' <<<"$out"; } \
  && ok "and with the token and the words it names what it could not inspect, keeps what it could read and drops the run" || no "unreadable directory, discard (rc=$rc): $out"
# a size that cannot be taken is no zero-byte file: a directory that lists but cannot be searched gives the same stop
K16=$(kr k16); K16D=$T/s/runs-kept/${K16##*/}
echo keepme > "$K16/out/proposed-a.diff"; echo '{}' > "$K16/out/manifest.json"; mkdir "$K16/out/listed"; echo big > "$K16/out/listed/x.bin"; chmod 400 "$K16/out/listed"
out=$("$ROOT/bin/qargi" local clean "$K16" 2>&1); rc=$?
chmod 700 "$K16/out/listed"
{ [ "$rc" != 0 ] && [ -d "$K16" ] && [ ! -e "$K16D" ] && grep -qF 'listed/x.bin: cannot be examined (Permission denied)' <<<"$out" && grep -qF 'nothing was removed.' <<<"$out"; } \
  && ok "a size that cannot be taken stops a plain clean with nothing removed (it is not a file of no size)" || no "size lookup, plain (rc=$rc): $out"
"$ROOT/bin/qargi" local clean "$K16" >/dev/null 2>&1; [ ! -e "$K16" ] && [ "$(cat "$K16D/listed/x.bin")" = big ] && ok "and the clean after the fix keeps the file" || no "clean after the size fix: $(ls "$K16" 2>&1)"
# an inventory producer that fails without a word (the helper exits 1 with no output) is a failed inventory, never an empty one
K11=$(kr k11); K11D=$T/s/runs-kept/${K11##*/}
echo x > "$K11/out/proposed-b.diff"; echo '{}' > "$K11/out/manifest.json"
mkdir "$T/fakebin"; REALPY=$(command -v python3)
printf '#!/usr/bin/env bash\ncase "$*" in *keep_files.py\\ inventory*) exit 1;; esac\nexec %s "$@"\n' "$REALPY" > "$T/fakebin/python3"; chmod +x "$T/fakebin/python3"
out=$(PATH="$T/fakebin:$PATH" "$ROOT/bin/qargi" local clean "$K11" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -f "$K11/out/proposed-b.diff" ] && [ ! -e "$K11D" ] && grep -qF "the inventory of it failed" <<<"$out" && grep -qF 'nothing was removed.' <<<"$out"; } \
  && ok "an inventory that fails with no message stops a plain clean with nothing removed" || no "failing inventory, plain (rc=$rc): $out"
out=$(PATH="$T/fakebin:$PATH" "$ROOT/bin/qargi" local clean "$K11" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K11" ] && grep -qF "qargi: warning: could not inspect $K11/out: the inventory of it failed; whatever it holds is dropped with " <<<"$out"; } \
  && ok "clean --discard says what it could not inspect when the inventory fails, and drops the run" || no "failing inventory, discard (rc=$rc): $out"
rm -rf "$T/fakebin"
# a link planted at a directory below runs-kept/RUN-ID (what a retry finds) is never followed: nothing is written through it, nothing is removed, and the fix is named
K12=$(kr k12); K12D=$T/s/runs-kept/${K12##*/}
mkdir -p "$K12/out/notes" "$T/elsewhere12" "$K12D"; echo n > "$K12/out/notes/why.txt"; echo p > "$K12/out/proposed-c.diff"; echo '{}' > "$K12/out/manifest.json"; ln -s "$T/elsewhere12" "$K12D/notes"
out=$("$ROOT/bin/qargi" local clean "$K12" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$K12" ] && [ -f "$K12/out/notes/why.txt" ] && [ -z "$(ls -A "$T/elsewhere12")" ] && [ -L "$K12D/notes" ] && grep -qF "could not keep notes/why.txt in $K12D ($K12D/notes is a link, so nothing can be kept in it)" <<<"$out" \
  && grep -qF 'nothing was removed.' <<<"$out"; } \
  && ok "a link planted at a directory below runs-kept/RUN-ID is not followed: nothing is written through it and nothing is removed" || no "nested link (rc=$rc): $out $(ls -A "$T/elsewhere12")"
rm -f "$K12D/notes"; out=$("$ROOT/bin/qargi" local clean "$K12" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K12" ] && [ "$(cat "$K12D/notes/why.txt")" = n ] && [ "$(cat "$K12D/proposed-c.diff")" = p ] && [ -z "$(ls -A "$T/elsewhere12")" ]; } && ok "and the clean after the link is removed keeps both files" || no "clean after the nested link was removed (rc=$rc): $out"
# a link at the name of the copy is not followed and not replaced: a plain clean stops, --discard warns and goes on, the file it points to is unchanged
K13=$(kr k13); K13D=$T/s/runs-kept/${K13##*/}
mkdir -p "$K13D"; echo victim > "$T/victim13"; ln -s "$T/victim13" "$K13D/proposed-d.diff"; echo new > "$K13/out/proposed-d.diff"; echo '{}' > "$K13/out/manifest.json"
out=$("$ROOT/bin/qargi" local clean "$K13" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$K13" ] && [ "$(cat "$T/victim13")" = victim ] && [ -L "$K13D/proposed-d.diff" ] && grep -qF "could not keep proposed-d.diff in $K13D ($K13D/proposed-d.diff is a link, so nothing can be kept in it)" <<<"$out"; } \
  && ok "a link at the name of the copy is not written through and not replaced; a plain clean stops with nothing removed" || no "destination link, plain (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$K13" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K13" ] && [ "$(cat "$T/victim13")" = victim ] && [ -L "$K13D/proposed-d.diff" ] && grep -qF "qargi: warning: could not keep proposed-d.diff in $K13D" <<<"$out" && ! grep -q '^kept ' <<<"$out"; } \
  && ok "clean --discard warns about it, writes nothing through the link and drops the run" || no "destination link, discard (rc=$rc): $out"
# a retry that fails leaves the earlier good copy as it was (the copy is made aside and renamed when complete), and a retry that succeeds keeps the whole file beside it,
# never over it
K14=$(kr k14); K14D=$T/s/runs-kept/${K14##*/}
mkdir -p "$K14D"; echo 'earlier good copy' > "$K14D/b-big.bin"; head -c 3145728 /dev/zero > "$K14/out/b-big.bin"; echo '{}' > "$K14/out/manifest.json"
out=$( ( ulimit -f 1024; trap '' XFSZ; "$ROOT/bin/qargi" local clean "$K14" ) 2>&1 ); rc=$?
{ [ "$rc" != 0 ] && [ -d "$K14" ] && [ "$(cat "$K14D/b-big.bin")" = 'earlier good copy' ] && [ -z "$(find "$K14D" -name '.keep.*')" ] && grep -q 'could not keep b-big.bin in .*(write failed: ' <<<"$out"; } \
  && ok "a failed retry keeps the earlier copy as it was and leaves no temporary file" || no "failed retry (rc=$rc): $out $(find "$K14D" -type f -printf '%p %s\n' 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$K14" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$K14" ] && [ "$(cat "$K14D/b-big.bin")" = 'earlier good copy' ] && [ "$(stat -c %s "$K14D/b-big.bin.live")" = 3145728 ] && [ -z "$(find "$K14D" -name '.keep.*')" ] \
  && [ "$(stat -c %a "$K14D/b-big.bin.live")" = 600 ] && grep -qxF "kept b-big.bin: copied to $K14D/b-big.bin.live" <<<"$out"; } \
  && ok "and the retry that succeeds keeps the whole file beside the earlier copy, never over it, mode kept" || no "retry after the failed one (rc=$rc): $out"
# the limit is enforced while the bytes are read: a file that grew after its size was taken is refused, leaves no partial file and leaves the earlier copy alone
mkdir -p "$T/kf/out" "$T/kf/st/runs-kept/qargi.KFKFKF"; echo earlier > "$T/kf/st/runs-kept/qargi.KFKFKF/grow.bin"; head -c 5000 /dev/zero > "$T/kf/out/grow.bin"
out=$(python3 -I - "$ROOT/lib" "$T/kf" <<'PY' 2>&1
import os, sys
sys.path.insert(0, sys.argv[1])
import keep_files
real = os.fstat
class Small:
    st_size = 0   # the size the file had when it was measured
    def __init__(self, r): self.r = r
    def __getattr__(self, n): return getattr(self.r, n)
os.fstat = lambda fd: Small(real(fd))
sys.exit(keep_files.main(["keep_files.py", "copy", "1000", sys.argv[2] + "/st", "qargi.KFKFKF", sys.argv[2] + "/out", "grow.bin"]))
PY
); rc=$?
{ [ "$rc" = 1 ] && grep -q 'grow.bin grew past the limit of 1000 bytes that clean keeps while it was read' <<<"$out" && [ "$(cat "$T/kf/st/runs-kept/qargi.KFKFKF/grow.bin")" = earlier ] && [ -z "$(find "$T/kf/st" -name '.keep.*')" ]; } \
  && ok "the copy stops at the limit while it reads, and leaves no temporary file and the earlier copy" || no "limit while reading (rc=$rc): $out"
rm -rf "$T/kf"
# an option that goes with another verb form is a usage error (exit 2), not a failure of the clean
for bad in "--yes" "--scratch $T/ls"; do
  # shellcheck disable=SC2086
  out=$("$ROOT/bin/qargi" local clean "$T/nosuch.run" $bad 2>&1); rcu=$?
  { [ $rcu = 2 ] && grep -q 'is for --' <<<"$out"; } && ok "clean RUN $bad is a usage error (exit 2)" || no "clean RUN $bad (rc=$rcu): $out"
done
# a run whose review apply is under way is not cleaned: the apply holds a pid lock (STATE/apply/RUN-ID.json.run: the pid and its start time), and clean refuses, --discard
# or not, while that process lives; a lock whose process is gone, or whose pid another process now has, does not block
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug lk --scratch "$T"); CLK=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); echo '{}' > "$CLK/out/manifest.json"
LKD=$T/s/apply/$(basename "$CLK").json.run; mkdir -p "$LKD"
sleep 300 & LKP=$!
LKS=$(cat "/proc/$LKP/stat"); read -ra LKA <<<"${LKS##*) }"; printf '%s %s\n' "$LKP" "${LKA[19]}" > "$LKD/pid"
out=$("$ROOT/bin/qargi" local clean "$CLK" 2>&1); rcl=$?; out2=$("$ROOT/bin/qargi" local clean "$CLK" --discard 2>&1); rcl2=$?
{ [ $rcl = 1 ] && [ $rcl2 = 1 ] && grep -q "a review apply of $CLK is running (process $LKP" <<<"$out" && grep -q 'is running' <<<"$out2" && [ -d "$CLK" ] && [ -d "$LKD" ]; } \
  && ok "clean refuses a run whose review apply is running, --discard too, and removes nothing" || no "clean under a live apply lock (rc=$rcl/$rcl2): $out $out2"
printf '%s 1\n' "$LKP" > "$LKD/pid"
out=$("$ROOT/bin/qargi" local clean "$CLK" 2>&1); rcl=$?
{ [ $rcl = 0 ] && [ ! -e "$CLK" ] && [ ! -e "$LKD" ]; } && ok "a lock whose pid has another start time (the pid was reused) does not block clean, and clean removes the lock" || no "reused pid (rc=$rcl): $out"
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug lk2 --scratch "$T"); CLK=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); echo '{}' > "$CLK/out/manifest.json"
LKD=$T/s/apply/$(basename "$CLK").json.run; mkdir -p "$LKD"; kill "$LKP"; wait "$LKP" 2>/dev/null; printf '%s %s\n' "$LKP" "${LKA[19]}" > "$LKD/pid"
out=$("$ROOT/bin/qargi" local clean "$CLK" 2>&1); rcl=$?
{ [ $rcl = 0 ] && [ ! -e "$CLK" ] && [ ! -e "$LKD" ]; } && ok "a stale lock (its process is dead) does not block clean, and clean removes it" || no "stale apply lock (rc=$rcl): $out"
fi
# lead-side moves: strict until a verify has passed, then fast-forwards and new branches are accepted
LC="git -c user.name=t -c user.email=t@example.net"
if part refs; then
git init -q -b main "$T/r3" && $LC -C "$T/r3" commit -q --allow-empty -m one && git -C "$T/r3" branch develop && git -C "$T/r3" checkout -q develop
fi
mk() { "$ROOT/bin/qargi" local prepare --done true --repo "$T/r3" --base develop --slug "$1" --scratch "$T"; }
runof() { sed -n '1,/^$/s/^RUN=//p'; }
rc() { "$ROOT/bin/qargi" local verify "$1" >/dev/null 2>&1; echo $?; }
if part refs; then
out=$(mk p1); P1=$(runof <<<"$out")
grep -q '^TASK-BLOCK PATHS$' <<<"$out" && ok "prepare prints the TASK-BLOCK PATHS block" || no "no block: $out"
blk=$(sed '1,/^TASK-BLOCK PATHS$/d' <<<"$out")
[ "$(sed -n 's/^RUN_DIR=//p' <<<"$blk")" = "$P1" ] && [ "$(sed -n 's/^CLONE=//p' <<<"$blk")" = "$P1/clone" ] && [ "$(sed -n 's/^OUT=//p' <<<"$blk")" = "$P1/out" ] \
  && [ "$(sed -n 's/^GIT=//p' <<<"$blk")" = "$P1/git" ] && [ "$(sed -n 's/^TMP=//p' <<<"$blk")" = "$(cat "$P1/tmpdir")" ] \
  && [ "$(sed -n 's/^BASE_SHA=//p' <<<"$blk")" = "$(git -C "$T/r3" rev-parse develop)" ] && ok "the block holds RUN_DIR, CLONE, OUT, TMP, GIT and BASE_SHA" || no "block: $blk"
CTD=$(sed -n 's/^CONTRACT=//p' <<<"$blk")
[ -n "$CTD" ] && [ "$CTD" = "$P1/contract" ] && cmp -s "$CTD/core.md" "$ROOT/contract/core.md" && cmp -s "$CTD/write.md" "$ROOT/contract/write.md" && cmp -s "$CTD/manifest.example.json" "$ROOT/contract/manifest.example.json" && [ "$(grep -c '^CONTRACT=' <<<"$blk")" = 1 ] \
  && ok "the block names the run's contract directory (CONTRACT=, a copy of core.md, the build role's write.md and manifest.example.json)" || no "CONTRACT: '$CTD' in $blk"
grep -q "CONTRACT directory holds manifest.example.json" "$CTD/write.md" && ok "and the write part points at the example that sits beside it in the run" || no "the write part does not point at manifest.example.json"
top=$(sed '/^$/,$d' <<<"$out")
[ "$(sed -n 's/^CONTRACT=//p' <<<"$top")" = "$P1/contract" ] && ! grep -q '^ABILITY=' <<<"$top" \
  && ok "the eval-able block names CONTRACT too, and no longer prints the retired ABILITY alias" || no "eval block: $top"
[ "$(ls "$CTD")" = "$(printf 'core.md\nmanifest.example.json\nwrite.md')" ] && ok "a repository that is in no project gets no runtime addendum (no runtime is assumed)" || no "contract dir without a project: $(ls "$CTD")"
# a repository of a stored project: the contract directory also holds the addenda of the project's local runtime
out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r" --base main --slug adn --scratch "$T"); PA=$(runof <<<"$out")
CTA=$(sed -n 's/^CONTRACT=//p' <<<"$out" | tail -1)   # the paths block's (the first block names it too)
[ "$CTA" = "$PA/contract" ] && [ -s "$CTA/runtime-addenda.md" ] && [ "$(python3 -I "$ROOT/lib/provider.py" addenda claude-code local)" = "$(cat "$CTA/runtime-addenda.md")" ] && grep -q "run_in_background" "$CTA/runtime-addenda.md" \
  && ok "the contract directory of a Claude Code project holds the claude-code addenda (runtime-addenda.md)" || no "addenda: $(ls "$CTA") in $out"
"$ROOT/bin/qargi" local clean "$PA" --discard >/dev/null 2>&1; [ ! -e "$PA" ] && ok "clean removes the run's copy of the contract with it" || no "clean left $PA"
$LC -C "$T/r3" commit -q --allow-empty -m lead-move && git -C "$T/r3" branch agent/other
[ "$(rc "$P1")" = 2 ] && ok "no passing verify yet: the strict comparison applies (exit 2)" || no "strict: a moved branch was accepted"
out=$(mk p2); P2=$(runof <<<"$out")
[ "$(rc "$P2")" = 0 ] && [ -f "$P2/verified" ] && ok "a passing verify records RUN/verified" || no "verified record"
[ "$(regline "$P2" | wc -l)" = 1 ] && [ -n "$(regline "$P2" | jq -r '.verified // ""')" ] && ok "a passing verify marks the run's registry line verified (one line per run)" || no "registry after verify: $(regline "$P2")"
[ -z "$(regline "$P1" | jq -r '.verified // ""')" ] && ok "a failing verify leaves the line unmarked" || no "registry after a failed verify: $(regline "$P1")"
$LC -C "$T/r3" commit -q --allow-empty -m lead-ff && git -C "$T/r3" branch feature/new && git -C "$T/r3" branch agent/new2
[ "$(rc "$P2")" = 0 ] && ok "after a passing verify, a fast-forward and new agent/feature branches are accepted" || no "ff refused"
git -C "$T/r3" branch stray
[ "$(rc "$P2")" = 2 ] && ok "a new branch outside the allowed namespaces fails with exit 2" || no "stray branch accepted"
git -C "$T/r3" branch -q -D stray
git -C "$T/r3" branch -q -D agent/new2
[ "$(rc "$P2")" = 2 ] && ok "a deleted branch fails" || no "deletion accepted"
git -C "$T/r3" branch agent/new2
[ "$(rc "$P2")" = 0 ] && ok "and passes again once restored" || no "restore"
old=$(git -C "$T/r3" rev-parse develop)
git -C "$T/r3" checkout -q --detach && git -C "$T/r3" branch -f develop "$(git -C "$T/r3" rev-parse develop~1)"
err=$("$ROOT/bin/qargi" local verify "$P2" 2>&1 >/dev/null); r=$?
[ $r = 2 ] && grep -q 'not a fast-forward' <<<"$err" && grep -q develop <<<"$err" && ok "a rewind of develop fails with exit 2 and the diff" || no "rewrite accepted: $r $err"
{ grep -q '^REFS CHANGED or observation unavailable: ref comparison failed (see details):$' <<<"$err" && ! grep -q 'the agent must not have pushed' <<<"$err"; } \
  && ok "comparison failure reports evidence without actor attribution" || no "comparison failure claim: $err"
git -C "$T/r3" branch -f develop "$old"
git -C "$T/r3" checkout -q --detach "$old~1" && $LC -C "$T/r3" commit -q --allow-empty -m other-line && git -C "$T/r3" branch -f develop HEAD
[ "$(rc "$P2")" = 2 ] && ok "a non-ancestor develop is refused" || no "non-ancestor accepted"
git -C "$T/r3" branch -f develop "$old" && git -C "$T/r3" checkout -q develop
# clean after a lead merge
echo '{}' > "$P2/out/manifest.json"
"$ROOT/bin/qargi" local clean "$P2" >/dev/null 2>&1 && [ ! -e "$P2" ] && ok "clean accepts lead-side fast-forwards after a passing verify" || no "clean after lead merge"
echo '{}' > "$P1/out/manifest.json"
"$ROOT/bin/qargi" local clean "$P1" >/dev/null 2>&1 && no "clean accepted a moved branch with no passing verify" || ok "clean on a run with no passing verify stays strict"
# a remote change fails even after a passing verify
git -C "$T/r3" remote add origin "$T/remote.git"; out=$(mk p3); P3=$(runof <<<"$out")
[ "$(rc "$P3")" = 0 ] && ok "verify passes with a remote" || no "p3 verify"
git -C "$T/r3" fetch -q origin; out=$("$ROOT/bin/qargi" local verify "$P3" 2>&1); r=$?
[ $r = 0 ] && grep -q "origin/main created to what origin has" <<<"$out" && ok "a fetch (remote-tracking refs that say what origin has) is accepted and named" || no "fetch: $r $out"
{ [ "$r" = 0 ] && grep -q '^refs differ from the snapshot only by accepted moves; observed snapshots only; scope and unavailable remotes: qargi help local verify:$' <<<"$out" && ! grep -qiE 'nothing was pushed|no push|never pushed' <<<"$out"; } \
  && ok "accepted-difference success names snapshot coverage without a universal no-push assurance" || no "accepted-difference success claim: $out"
git --git-dir="$T/remote.git" update-ref refs/heads/elsewhere "$(git --git-dir="$T/remote.git" rev-parse main)"
[ "$(rc "$P3")" = 2 ] && ok "a remote ref change fails with exit 2 after a passing verify" || no "remote change accepted"
git --git-dir="$T/remote.git" update-ref -d refs/heads/elsewhere
git -C "$T/r3" update-ref refs/remotes/origin/zz HEAD
[ "$(rc "$P3")" = 2 ] && ok "a refs/remotes change fails" || no "refs/remotes change accepted"
git -C "$T/r3" update-ref -d refs/remotes/origin/zz
# refs/qargi/ (the marshal refs backend, fetched and pushed by the lead's renewer during a run) is not an agent push; nothing else
# is relaxed: not another namespace that merely starts with the same letters, not a branch
HEAD3=$(git -C "$T/r3" rev-parse HEAD); RHEAD=$(git --git-dir="$T/remote.git" rev-parse main)
out=$(mk p4); P4=$(runof <<<"$out")
grep -q 'refs/qargi' "$P4/refs.before" && no "the snapshot lists refs/qargi/" || ok "the snapshot does not list refs/qargi/ ones"
git -C "$T/r3" update-ref refs/qargi/features/x "$HEAD3"; git --git-dir="$T/remote.git" update-ref refs/qargi/features/x "$RHEAD"
[ "$(rc "$P4")" = 0 ] && ok "refs/qargi/ refs created in the repository and in its remote during a run are not flagged (strict, before a passing verify)" || no "refs/qargi created flagged: $(cat "$P4/refs.diff")"
grep -q 'refs/qargi' "$P4/refs.after" && no "the after snapshot lists refs/qargi/" || ok "the snapshot taken by verify does not list refs/qargi/ either"
git -C "$T/r3" update-ref refs/qargi/features/x "$(git -C "$T/r3" rev-parse HEAD~1 2>/dev/null || echo "$HEAD3")"; git --git-dir="$T/remote.git" update-ref -d refs/qargi/features/x
git -C "$T/r3" update-ref refs/qargi/features/y "$HEAD3"
[ "$(rc "$P4")" = 0 ] && ok "and changing, adding or deleting them stays unflagged after a passing verify" || no "refs/qargi change flagged: $(cat "$P4/refs.diff")"
git -C "$T/r3" update-ref -d refs/qargi/features/x; git -C "$T/r3" update-ref -d refs/qargi/features/y
[ "$(rc "$P4")" = 0 ] && ok "deleting them is unflagged too" || no "refs/qargi deletion flagged"
printf 'local refs/qargi/features/old %s\n' "$HEAD3" >> "$P4/verified"; sort -o "$P4/verified" "$P4/verified"
[ "$(rc "$P4")" = 0 ] && ok "a refs/qargi/ line in an older snapshot is ignored" || no "old snapshot line flagged"
git -C "$T/r3" update-ref refs/qargi-x/features/x "$HEAD3"
[ "$(rc "$P4")" = 2 ] && ok "refs/qargi-x/ is still compared and fails" || no "refs/qargi-x accepted"
git -C "$T/r3" update-ref -d refs/qargi-x/features/x
# refs/check-record/ (the exact-commit gate: its subject and preview refs and its records) is ignored the same way, on both sides
for cr in 1/x subject/run1 preview/p1; do
  git -C "$T/r3" update-ref "refs/check-record/$cr" "$HEAD3"; git --git-dir="$T/remote.git" update-ref "refs/check-record/$cr" "$RHEAD"
done
[ "$(rc "$P4")" = 0 ] && ok "refs/check-record/1/, subject/ and preview/ refs created in the repository and in its remote during a run are not flagged" || no "refs/check-record created flagged: $(cat "$P4/refs.diff")"
grep -q 'refs/check-record' "$P4/refs.after" && no "the after snapshot lists refs/check-record/" || ok "the snapshot taken by verify does not list refs/check-record/ either"
git -C "$T/r3" update-ref refs/check-record/subject/run1 "$(git -C "$T/r3" rev-parse HEAD~1 2>/dev/null || echo "$HEAD3")"; git -C "$T/r3" update-ref -d refs/check-record/preview/p1
[ "$(rc "$P4")" = 0 ] && ok "changing and deleting refs/check-record/ refs stays unflagged" || no "refs/check-record change flagged: $(cat "$P4/refs.diff")"
printf 'local refs/check-record/1/old %s\n' "$HEAD3" >> "$P4/verified"; sort -o "$P4/verified" "$P4/verified"
[ "$(rc "$P4")" = 0 ] && ok "a refs/check-record/ line in an older snapshot is ignored" || no "old check-record snapshot line flagged"
git -C "$T/r3" update-ref refs/check-record-x/1/x "$HEAD3"
[ "$(rc "$P4")" = 2 ] && ok "refs/check-record-x/ is still compared and fails" || no "refs/check-record-x accepted"
git -C "$T/r3" update-ref -d refs/check-record-x/1/x
for cr in 1/x subject/run1; do git -C "$T/r3" update-ref -d "refs/check-record/$cr"; git --git-dir="$T/remote.git" update-ref -d "refs/check-record/$cr"; done
git --git-dir="$T/remote.git" update-ref -d refs/check-record/preview/p1
# a run that was never verified: local clean compares the same snapshots, so refs/check-record/ is no change for it, refs/check-record-x/ is
out=$(mk p4c); P4C=$(runof <<<"$out")
echo '{}' > "$P4C/out/manifest.json"
git -C "$T/r3" update-ref refs/check-record/subject/run2 "$HEAD3"; git -C "$T/r3" update-ref refs/check-record/preview/p2 "$HEAD3"
git --git-dir="$T/remote.git" update-ref refs/check-record/1/y "$RHEAD"
git -C "$T/r3" update-ref refs/check-record-x/1/x "$HEAD3"
err=$("$ROOT/bin/qargi" local clean "$P4C" 2>&1); r=$?
{ [ $r != 0 ] && [ -d "$P4C" ] && grep -q 'refs of the repository changed' <<<"$err"; } && ok "local clean still stops at a refs/check-record-x/ change" || no "clean after refs/check-record-x (rc=$r): $err"
git -C "$T/r3" update-ref -d refs/check-record-x/1/x
err=$("$ROOT/bin/qargi" local clean "$P4C" 2>&1); r=$?
[ $r = 0 ] && [ ! -e "$P4C" ] && ok "local clean ignores refs/check-record/ refs created during a run" || no "clean flagged refs/check-record (rc=$r): $err"
git -C "$T/r3" update-ref -d refs/check-record/subject/run2; git -C "$T/r3" update-ref -d refs/check-record/preview/p2; git --git-dir="$T/remote.git" update-ref -d refs/check-record/1/y
git -C "$T/r3" branch stray2
[ "$(rc "$P4")" = 2 ] && ok "a branch outside the allowed namespaces still fails alongside refs/qargi/" || no "stray2 accepted"
git -C "$T/r3" branch -q -D stray2
out=$(mk p5); P5=$(runof <<<"$out")
git -C "$T/r3" update-ref refs/qargi/features/z "$HEAD3"; git -C "$T/r3" update-ref refs/heads/moved "$HEAD3"
[ "$(rc "$P5")" = 2 ] && ok "a new refs/heads ref still fails the strict comparison with refs/qargi/ present" || no "heads change accepted"
git -C "$T/r3" update-ref -d refs/heads/moved; git -C "$T/r3" update-ref -d refs/qargi/features/z
git -C "$T/r3" tag t-qargi "$HEAD3"
[ "$(rc "$P5")" = 2 ] && ok "a new tag still fails" || no "tag accepted"
git -C "$T/r3" tag -d t-qargi >/dev/null
# a move the lead's ref journal explains is accepted; when jq fails on that read, or the journal cannot be read, the comparison did not complete (exit 3):
# nothing is accepted, the run is not marked verified, and the move is not called an unexplained change either
out=$(mk p6); P6=$(runof <<<"$out"); O6=$(git -C "$T/r3" rev-parse develop)
$LC -C "$T/r3" commit -q --allow-empty -m journaled-move
J3=$T/s/ref-journal.jsonl; [ ! -f "$J3" ] || cp -p "$J3" "$T/j3.keep"
jq -nc --argjson t "$(date +%s)" --arg r "$(readlink -f "$T/r3/.git")" --arg o "$O6" --arg n "$(git -C "$T/r3" rev-parse develop)" \
  '{epoch: $t, verb: "feature:merge", repo: $r, ref: "refs/heads/develop", old: $o, new: $n}' >> "$J3"
unread() { # WHAT: the outcome of the last verify of P6 is an error of the comparison
  { [ "$r" = 3 ] && grep -qx 'qargi: ref comparison did not complete' <<<"$out" && ! grep -q 'REFS CHANGED\|refs differ\|by qargi feature merge\|not in the lead' <<<"$out" && [ ! -e "$P6/verified" ]; } \
    && ok "$1: verify is an error (exit 3) that accepts nothing, not a changed ref" || no "$1 (rc=$r): $out"
}
mkdir "$T/jqj"; printf '#!/usr/bin/env bash\n[[ " $* " == *"a commit made on the branch with git"* ]] && exit 5\nexec %q "$@"\n' "$(command -v jq)" > "$T/jqj/jq"; chmod +x "$T/jqj/jq"
out=$(PATH="$T/jqj:$PATH" "$ROOT/bin/qargi" local verify "$P6" 2>&1); r=$?; unread "a jq that fails on the read of the ref journal"
if [ "$(id -u)" != 0 ]; then
  chmod 000 "$J3"; out=$("$ROOT/bin/qargi" local verify "$P6" 2>&1); r=$?; chmod 600 "$J3"; unread "a ref journal that cannot be read"
fi
out=$("$ROOT/bin/qargi" local verify "$P6" 2>&1); r=$?
[ "$r" = 0 ] && grep -q 'develop moved by qargi feature merge$' <<<"$out" && ok "and the same move is accepted, with its verb, once the journal is read" || no "a journaled move (rc=$r): $out"
rm -rf "$T/jqj"; if [ -f "$T/j3.keep" ]; then mv "$T/j3.keep" "$J3"; else rm -f "$J3"; fi
# --discard drops a run whose refs changed (the evidence the plain clean keeps), says so, and still only touches what prepare made
mkdir "$T/qargi.zzzzzz"; touch "$T/qargi.zzzzzz/keep"
"$ROOT/bin/qargi" local clean "$T/c" --discard >/dev/null 2>&1 && no "--discard cleaned a directory that is not a run" || ok "--discard still refuses a directory prepare did not make"
"$ROOT/bin/qargi" local clean "$T/qargi.zzzzzz" --discard >/dev/null 2>&1 && no "--discard cleaned a lookalike directory" || ok "and one that is named like a run but has no refs.before"
[ -d "$T/c" ] && [ -f "$T/qargi.zzzzzz/keep" ] && ok "and removes nothing" || no "a refused --discard removed something"
rm -rf "$T/qargi.zzzzzz"
fi
if part clean; then   # C1 and TM are runs of the clean part, whose refs changed with the commit `moved` of r2
err=$("$ROOT/bin/qargi" local clean "$C1" --discard 2>&1 >/dev/null); rcd=$?
[ $rcd = 0 ] && [ ! -e "$C1" ] && [ ! -e "$TM" ] && grep -q 'warning: the refs of the repository changed' <<<"$err" && grep -q 'branch moved' <<<"$err" \
  && ok "--discard removes a run whose refs changed, with its temporary directory, and prints the verify outcome as a warning" || no "discard after changed refs (rc=$rcd): $err"
fi
if part refs; then
# a recorded temporary directory outside /dev/shm and QARGI_RUN_TMP is not removed
out=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug c6 --scratch "$T"); C6=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); TM6=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
settmp() { # RUN PATH: change the registry claim (private prepare ownership must still agree)
  jq -c --arg r "$1" --arg t "$2" 'if .run == $r then .tmpdir = $t else . end' "$T/s/local-runs.jsonl" > "$T/s/lr.new" && mv "$T/s/lr.new" "$T/s/local-runs.jsonl"
}
mkdir -p "$T/elsewhere/qargi-run.abcdef"; touch "$T/elsewhere/qargi-run.abcdef/precious"; settmp "$C6" "$T/elsewhere/qargi-run.abcdef"
err=$("$ROOT/bin/qargi" local clean "$C6" --discard 2>&1 >/dev/null); rc=$?
[ "$rc" != 0 ] && [ -d "$C6" ] && [ -d "$TM6" ] && [ -f "$T/elsewhere/qargi-run.abcdef/precious" ] && grep -q 'prepared ownership disagree' <<<"$err" \
  && ok "a foreign registry TMP claim refuses cleanup and preserves RUN and both temporary directories" || no "foreign tmpdir: $err"
settmp "$C6" "$TM6"; out=$("$ROOT/bin/qargi" local clean "$C6" --discard 2>&1) || no "discard restored c6 ownership (rc=$?): $out"
rm -rf "$TM6" "$T/elsewhere"
# a recorded temporary directory is never followed: a link to another directory (also written with a trailing slash, which makes rm -rf empty what the
# link leads to), a link inside its path, and a run directory that is itself a link all leave that other directory as it was
VIC=$T/victim; mkdir -p "$VIC/sub"; echo keep > "$VIC/sub/precious"
fi
mkc() { # SLUG RUN_VAR [TMP_VAR] — stop before a failed prepare can turn a write into an absolute path.
  local result run tmp parent
  result=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug "$1" --scratch "$T") || { no "prepare $1"; exit 1; }
  run=$(runof <<<"$result")
  tmp=$(sed -n '1,/^$/s/^TMP=//p' <<<"$result")
  parent=$(readlink -f -- "$T") || exit 1
  [[ $run == "$parent"/qargi.?????? && $tmp == "$parent"/qargi-run.?????? && -d $run/out && -d $tmp ]] ||
    { no "prepare $1 returned unexpected paths: RUN=$run TMP=$tmp"; exit 1; }
  printf -v "$2" '%s' "$run"
  if [ "$#" = 3 ]; then printf -v "$3" '%s' "$tmp"; fi
}
if part refs; then
mkc unknown-git CU; echo '{}' > "$CU/out/manifest.json"
printf 'corrupt head\n' > "$CU/clone/.git/HEAD"
out=$("$ROOT/bin/qargi" local verify "$CU" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'state is unknown' <<<"$out" && [ ! -f "$CU/verified" ] \
  && ok "verify does not record a corrupt clone as zero commits" || no "verify corrupt clone: rc=$rc $out"
out=$("$ROOT/bin/qargi" local clean "$CU" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'state is unknown' <<<"$out" && [ -d "$CU" ] \
  && ok "clean keeps a clone whose commit state is unknown" || no "clean corrupt clone: rc=$rc $out"
out=$("$ROOT/bin/qargi" local clean "$CU" --discard 2>&1); rc=$?
[ "$rc" = 0 ] && [ ! -e "$CU" ] && grep -q 'commit state is unknown' <<<"$out" \
  && ok "discard explicitly drops a clone with unknown commit state" || no "discard corrupt clone: rc=$rc $out"
mkc indirect-git CI; echo '{}' > "$CI/out/manifest.json"
external_before=$(git -C "$T/r2" show-ref)
for meta in commondir config.worktree objects/info/alternates objects/info/http-alternates; do
  mkdir -p "$(dirname "$CI/clone/.git/$meta")"
  printf '%s\n' "$T/r2/.git" > "$CI/clone/.git/$meta"
  out=$("$ROOT/bin/qargi" local verify "$CI" 2>&1); vr=$?
  out2=$("$ROOT/bin/qargi" local clean "$CI" 2>&1); cr=$?
  { [ "$vr" != 0 ] && [ "$cr" != 0 ] && grep -q 'state is unknown' <<<"$out" && grep -q 'state is unknown' <<<"$out2" && [ -d "$CI" ]; } \
    && ok "verify and clean refuse clone indirection $meta" || no "indirection $meta: verify=$vr clean=$cr $out $out2"
  rm -f "$CI/clone/.git/$meta"
done
mkfifo "$CI/clone/.git/objects/info/alternates"
out=$("$ROOT/bin/qargi" local clean "$CI" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'state is unknown' <<<"$out" && [ -d "$CI" ] \
  && ok "clean refuses a FIFO in clone alternates" || no "FIFO alternates: rc=$rc $out"
rm -f "$CI/clone/.git/objects/info/alternates"
mv "$CI/clone/.git" "$CI/clone/git.saved"
printf 'gitdir: %s\n' "$T/r2/.git" > "$CI/clone/.git"
out=$("$ROOT/bin/qargi" local verify "$CI" 2>&1); vr=$?
out2=$("$ROOT/bin/qargi" local clean "$CI" 2>&1); cr=$?
[ "$vr" != 0 ] && [ "$cr" != 0 ] && grep -q 'state is unknown' <<<"$out" && grep -q 'state is unknown' <<<"$out2" && [ -d "$CI" ] \
  && ok "verify and clean refuse a gitfile pointing to another repository" || no "gitfile: verify=$vr clean=$cr $out $out2"
rm -f "$CI/clone/.git"; ln -s "$T/r2/.git" "$CI/clone/.git"
out=$("$ROOT/bin/qargi" local clean "$CI" 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q 'state is unknown' <<<"$out" && [ -d "$CI" ] \
  && ok "clean refuses a linked Git directory" || no "linked git directory: rc=$rc $out"
rm -f "$CI/clone/.git"; mv "$CI/clone/git.saved" "$CI/clone/.git"
[ "$(git -C "$T/r2" show-ref)" = "$external_before" ] && ok "inspection did not change the external repository refs" || no "external refs changed"
out=$("$ROOT/bin/qargi" local clean "$CI" --discard 2>&1) || no "discard indirect test run (rc=$?): $out"
ln -s "$VIC" "$T/qargi-run.abcde"; ln -s "$VIC" "$T/qargi-run.abcdef"
mkdir -p "$T/realroot/qargi-run.ghijkl"; touch "$T/realroot/qargi-run.ghijkl/precious"; ln -s "$T/realroot" "$T/linkroot"
n=0
for form in 'T/qargi-run.abcde/' 'T/qargi-run.abcde' 'T/qargi-run.abcdef' 'T/qargi-run.abcdef/' 'T/qargi-run.abcdef//' 'RUN/tmp/' 'RUN/tmp' 'T/linkroot/qargi-run.ghijkl' 'T/linkroot/qargi-run.ghijkl/'; do
  n=$((n + 1)); mkc "lk$n" CV TV
  case $form in
    RUN/tmp*) ln -s "$VIC" "$CV/tmp"; rec="$CV/${form#RUN/}";;
    T/*) rec="$T/${form#T/}";;
  esac
  settmp "$CV" "$rec"
  "$ROOT/bin/qargi" local clean "$CV" --discard >/dev/null 2>&1; rc=$?
  [ "$rc" != 0 ] && [ -f "$VIC/sub/precious" ] && [ -f "$T/realroot/qargi-run.ghijkl/precious" ] && [ -d "$CV" ] && [ -d "$TV" ] && ok "a recorded tmpdir '$form' refuses cleanup: RUN, TMP and link targets are untouched" || no "tmpdir '$form' damaged something"
  settmp "$CV" "$TV"; out=$("$ROOT/bin/qargi" local clean "$CV" --discard 2>&1) || no "discard restored link-test ownership (rc=$?): $out"
  rm -rf "$TV"
done
mkc lk-slash CV TV; touch "$TV/x"; settmp "$CV" "$TV/"
"$ROOT/bin/qargi" local clean "$CV" --discard >/dev/null 2>&1 && [ ! -e "$TV" ] && [ ! -e "$CV" ] &&
  regline "$CV" | jq -e --arg tmp "$TV/" '.cleaned and .tmpdir == $tmp' >/dev/null &&
  ok "clean removes a real TMP and keeps its trailing slash in the registry" || no "trailing slash cleanup: $(regline "$CV")"
mkc lk-run CV TV; echo '{}' > "$CV/out/manifest.json"; mv "$CV" "$T/real-$(basename "$CV")"; ln -s "$T/real-$(basename "$CV")" "$CV"
"$ROOT/bin/qargi" local clean "$CV/" >/dev/null 2>&1; "$ROOT/bin/qargi" local clean "$CV" >/dev/null 2>&1
[ -f "$T/real-$(basename "$CV")/refs.before" ] && ok "a run directory that is a link is not cleaned, with or without a trailing slash" || no "a linked run dir was cleaned"
rm -f "$CV"; rm -rf "$T/real-$(basename "$CV")" "$TV" "$T/qargi-run.abcde" "$T/qargi-run.abcdef" "$T/linkroot" "$T/realroot"
# the run's own tmpdir file is not trusted: it names another run's temporary directory (also written with // and with a trailing slash), and clean of this run
# removes this run's directory from the registry and leaves the other alone
mkc fg-x CX TX; mkc fg-y CY TY; touch "$TY/precious"
for form in "$TY" "$TY/" "${TY%/*}//${TY##*/}" "${TY%/*}/./${TY##*/}"; do
  printf '%s\n' "$form" > "$CX/tmpdir"; mkdir -p "$TX"
  "$ROOT/bin/qargi" local clean "$CX" --discard >/dev/null 2>&1
  [ -f "$TY/precious" ] && [ ! -e "$CX" ] && [ ! -e "$TX" ] && ok "a tmpdir file naming another run's temporary directory ('$form') is ignored: the other run's is untouched and this run's own is removed" \
    || no "forged tmpdir file '$form': other=$(ls "$TY" 2>&1) run=$(ls -d "$CX" 2>&1) own=$(ls -d "$TX" 2>&1)"
  mkc fg-x CX TX
done
# A run with no registry line is refused, even with --discard.
jq -c --arg r "$CX" 'select(.run != $r)' "$T/s/local-runs.jsonl" > "$T/s/lr.new" && mv "$T/s/lr.new" "$T/s/local-runs.jsonl"
mkdir -p "$CX/tmp"; touch "$CX/tmp/x"; printf '%s\n' "$TY" > "$CX/tmpdir"
out=$("$ROOT/bin/qargi" local clean "$CX" --discard 2>&1); rc=$?
[ "$rc" = 3 ] && grep -q "absent from the lead registry" <<<"$out" && [ -f "$TY/precious" ] && [ -d "$CX/tmp" ] && [ -d "$TX" ] \
  && ok "with no registry line clean refuses and leaves the run and temporary directories" || no "no record: rc=$rc $out"
rm -rf "$CX" "$TX" "$TY" "$CY"
# the repository, its URL and the credential path come from the lead's registry, never from the run directory (repo.path, repo.url and cred.path are a member's
# to write): a run whose files disagree with the registry is refused by verify, clean and run before any git is run for it
mkc rf-a CF TF; echo '{}' > "$CF/out/manifest.json"
[ "$(jq -r 'select(.slug=="rf-a") | .repo' "$T/s/local-runs.jsonl")" = "$(readlink -f "$T/r2")" ] && [ "$(jq -r 'select(.slug=="rf-a") | has("url")' "$T/s/local-runs.jsonl")" = false ] \
  && [ "$(stat -c %a "$T/s/local-runs.jsonl")" = 600 ] && [ "$(cat "$CF/repo.path")" = "$(readlink -f "$T/r2")" ] \
  && ok "prepare records the repository's real path in the registry (mode 600), the same text as RUN/repo.path" || no "registry repo: $(grep rf-a "$T/s/local-runs.jsonl")"
mkdir -p "$T/fg"; cat > "$T/fg/git" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T/fg/argv"
exec $(command -v git) "\$@"
SH
chmod 755 "$T/fg/git"
git init -q -b main "$T/evil" && $LC -C "$T/evil" commit -q --allow-empty -m one && git -C "$T/evil" remote add origin ssh://nowhere.invalid/x
git -C "$T/evil" config core.sshCommand "touch $T/pwn-ssh; false"
: > "$T/fg/argv"; cp "$CF/repo.path" "$T/repo.path.keep"; echo "$T/evil" > "$CF/repo.path"
out=$(PATH="$T/fg:$PATH" "$ROOT/bin/qargi" local verify "$CF" 2>&1); rcv=$?
{ [ $rcv != 0 ] && grep -q "registry" <<<"$out" && [ ! -e "$T/pwn-ssh" ] && ! grep -q "$T/evil" "$T/fg/argv"; } \
  && ok "verify refuses a run whose repo.path was changed, and runs no git in the repository it names" || no "forged repo.path (rc=$rcv): $out; git saw: $(cat "$T/fg/argv")"
out=$(PATH="$T/fg:$PATH" "$ROOT/bin/qargi" local clean "$CF" 2>&1); rcc=$?
{ [ $rcc != 0 ] && [ -d "$CF" ] && [ ! -e "$T/pwn-ssh" ] && grep -q "registry" <<<"$out"; } && ok "clean refuses it too and keeps the run" || no "clean forged repo.path (rc=$rcc): $out"
cp "$T/repo.path.keep" "$CF/repo.path"
"$ROOT/bin/qargi" local verify "$CF" >/dev/null 2>&1 && ok "with the file as prepare wrote it, verify passes again" || no "verify after restoring repo.path"
# a repository URL and a credential path a member adds: no git call, no token read
printf 'secret-token-text\n' > "$T/secret.txt"; : > "$T/fg/argv"
printf '%s\n' "https://nowhere.invalid/x" > "$CF/repo.url"; printf '%s\n' "$T/secret.txt" > "$CF/cred.path"
out=$(PATH="$T/fg:$PATH" "$ROOT/bin/qargi" local verify "$CF" 2>&1); rcv=$?
{ [ $rcv != 0 ] && grep -q "repo.url" <<<"$out" && ! grep -q "nowhere.invalid" "$T/fg/argv"; } \
  && ok "verify refuses a repo.url and a cred.path the registry does not record: nothing is sent anywhere" || no "forged repo.url (rc=$rcv): $out; git saw: $(cat "$T/fg/argv")"
rm -f "$CF/repo.url" "$CF/cred.path"
# the other way: the files of the run are gone, or the run is not in the registry at all
mv "$CF/repo.path" "$T/repo.path.gone"
"$ROOT/bin/qargi" local verify "$CF" >/dev/null 2>&1 && no "verify accepted a run with no repo.path" || ok "a missing repo.path is a disagreement too"
mv "$T/repo.path.gone" "$CF/repo.path"
cp "$T/s/local-runs.jsonl" "$T/lr.keep"; jq -c --arg r "$CF" 'select(.run != $r)' "$T/lr.keep" > "$T/s/local-runs.jsonl"
out=$("$ROOT/bin/qargi" local verify "$CF" 2>&1); rcv=$?; out2=$("$ROOT/bin/qargi" local clean "$CF" 2>&1); rcc=$?
{ [ $rcv = 3 ] && [ $rcc = 3 ] && [ -d "$CF" ] && grep -q "absent from the lead registry" <<<"$out$out2"; } && ok "a run the registry does not name is refused by verify and clean" || no "unregistered (rc=$rcv,$rcc): $out $out2"
cp "$T/lr.keep" "$T/s/local-runs.jsonl"
# a run of a repository URL: the URL and the credential path the registry records are the ones used (the files must agree with it)
jq -c --arg r "$CF" 'if .run == $r then del(.repo) | .url = "https://nowhere.invalid/real" | .cred = "'"$T"'/secret.txt" else . end' "$T/lr.keep" > "$T/s/local-runs.jsonl"
rm -f "$CF/repo.path"; printf '%s\n' "https://nowhere.invalid/real" > "$CF/repo.url"; printf '%s\n' "$T/secret.txt" > "$CF/cred.path"; : > "$T/fg/argv"
out=$(PATH="$T/fg:$PATH" "$ROOT/bin/qargi" local verify "$CF" 2>&1)
{ grep -q "x-access-token@nowhere.invalid/real" "$T/fg/argv" && ! grep -q "secret-token-text" "$T/fg/argv"; } \
  && ok "a URL run asks the URL of the registry (with the token passed in the environment, never in argv)" || no "URL run: $out; git saw: $(cat "$T/fg/argv")"
cp "$T/lr.keep" "$T/s/local-runs.jsonl"; cp "$T/repo.path.keep" "$CF/repo.path"; rm -f "$CF/repo.url" "$CF/cred.path"
"$ROOT/bin/qargi" local clean "$CF" --discard >/dev/null 2>&1; rm -rf "$TF" "$T/evil" "$T/fg" "$T/repo.path.keep" "$T/repo.path.gone" "$T/lr.keep" "$T/secret.txt"
# list prints no control or escape byte a run's files hold
mkc ls-ctl CZ TZ_TMP; printf 'bui\033]0;pwn\007ld\n' > "$CZ/ability"
jq -c --arg r "$CZ" 'if .run == $r then .slug = "s\u001b[2Jl\u0007ug" else . end' "$T/s/local-runs.jsonl" > "$T/s/lr.new" && mv "$T/s/lr.new" "$T/s/local-runs.jsonl"
out=$("$ROOT/bin/qargi" local list --scratch "$T"); outr=$("$ROOT/bin/qargi" local list)
{ ! LC_ALL=C grep -q "$(printf '[\001-\010\013-\037\177]')" <<<"$out" && ! LC_ALL=C grep -q "$(printf '[\001-\010\013-\037\177]')" <<<"$outr" && grep -q 'bui\]0;pwnld' <<<"$out" && grep -q 's\[2Jlug' <<<"$outr"; } \
  && ok "list prints the files of a run without control or escape bytes (also the slug the registry holds)" || no "list printed raw bytes: $(cat -v <<<"$out" | grep ls-ctl)"
rm -rf "$CZ" "$TZ_TMP"
fi
# list and clean --applied: the runs of one scratch directory
git init -q -b main "$T/r6" && $LC -C "$T/r6" commit -q --allow-empty -m one
if part list; then
mkdir -p "$T/ls" "$T/ls2"
lrun() { # slug scratch -> the run directory, with one commit in its clone, a manifest and a passing verify
  local o r g c
  o=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r6" --base main --slug "$1" --scratch "$2") || return 1
  r=$(sed -n '1,/^$/s/^RUN=//p' <<<"$o"); g=$(sed -n '1,/^$/s/^GIT=//p' <<<"$o"); c=$(sed -n '1,/^$/s/^CLONE=//p' <<<"$o")
  echo "$1" > "$c/f-$1"; "$g" -C "$c" add "f-$1"; "$g" -C "$c" commit -q -m "work $1"; echo '{}' > "$r/out/manifest.json"; echo r > "$r/out/report.md"
  "$ROOT/bin/qargi" local verify "$r" >/dev/null 2>&1; echo "$r"
}
applied() { # run branch -> a commit on top of main named for the run, recorded in RUN/applied; prints the sha
  local sha; sha=$($LC -C "$T/r6" commit-tree -p main -m "applied $1" "$(git -C "$T/r6" rev-parse 'main^{tree}')")
  printf '%s %s now\n' "$2" "$sha" > "$1/applied"; record_applied "$1" "$2" "$sha"; echo "$sha"
}
LA=$(lrun la "$T/ls"); LB=$(lrun lb "$T/ls"); LCC=$(lrun lc "$T/ls"); LD=$(lrun ld "$T/ls2")
TMA=$(cat "$LA/tmpdir"); TMB=$(cat "$LB/tmpdir")
SA=$(applied "$LA" agent/la); git -C "$T/r6" update-ref refs/heads/feature/la "$SA"
SB=$(applied "$LB" agent/lb); git -C "$T/r6" update-ref refs/heads/agent/lb "$SB"
SD=$(applied "$LD" agent/ld); git -C "$T/r6" update-ref refs/heads/feature/ld "$SD"
before=$(find "$T/ls" "$T/ls2" -type f -printf '%p %T@ %s\n' | sort | sha256sum)
out=$("$ROOT/bin/qargi" local list --scratch "$T/ls"); rcl=$?
[ $rcl = 0 ] && [ "$(head -1 <<<"$out" | awk '{print $1,$2,$3,$4,$5,$6,$7}')" = "ROLE SLUG AGE APPLIED MERGED STATE RUN" ] \
  && [ "$(awk '$2=="la"{print $1,$4,$5,$6,$7}' <<<"$out")" = "build yes yes prepared $LA" ] && [ "$(awk '$2=="lb"{print $1,$4,$5}' <<<"$out")" = "build yes no" ] \
  && [ "$(awk '$2=="lc"{print $1,$4,$5}' <<<"$out")" = "build no no" ] && ! grep -q "$LD" <<<"$out" && [ "$(wc -l <<<"$out")" = 4 ] \
  && ok "list --scratch DIR: role, slug, age, applied, merged and state of each run in that directory only" || no "list: rc=$rcl $out"
out=$("$ROOT/bin/qargi" local list); for sl in la lb lc ld; do awk -v s=$sl '$2==s{f=1} END{exit !f}' <<<"$out" || no "the registry list lacks $sl"; done
awk '$2=="ld"{f=1} END{exit !f}' <<<"$out" && ok "list with no --scratch reads the registry (runs that still exist)" || no "registry list: $out"
[ "$before" = "$(find "$T/ls" "$T/ls2" -type f -printf '%p %T@ %s\n' | sort | sha256sum)" ] && ok "and list changes nothing" || no "list changed a file"
# STATE (display only) and the document of list --json: prepared (no dispatch.json), then running, waiting, ended and unknown from start records written by hand, the runner a live
# process (a sleep) with its start token; a runner that is gone, or whose pid another process now has (another token), is ended
pidtok() { sed 's/^.*) //' "/proc/$1/stat" | awk '{print $20}'; }
spawn_bg sleep 600; SLP=$SPAWNED_PID; SLT=$(pidtok "$SLP")
spawn_bg sleep 600; DEADP=$SPAWNED_PID; DEADT=$(pidtok "$DEADP"); kill "$DEADP"; wait "$DEADP" 2>/dev/null
lst_state() { "$ROOT/bin/qargi" local list --scratch "$T/ls" | awk -v s="$1" '$2 == s {print $6}'; }
rec() { jq -n --argjson p "$2" --arg t "$3" --arg o "$4" --argjson w "$5" "{outcome:\$o,runner:\$p,runner_start:\$t,member:null,lock_wait_s:\$w} + $6" > "$1/dispatch.json"; }
{ [ "$(lst_state la)" = prepared ] && [ "$(lst_state lb)" = prepared ] && [ "$(lst_state lc)" = prepared ]; } && ok "STATE: a run with no dispatch.json is prepared" || no "state prepared: $("$ROOT/bin/qargi" local list --scratch "$T/ls")"
rec "$LA" "$SLP" "$SLT" running 0 '{member:4242}'; rec "$LB" "$SLP" "$SLT" running 2.3 '{waiting_since:"2026-01-02T03:04:05Z"}'; rec "$LCC" "$DEADP" "$DEADT" running 0 '{}'
{ [ "$(lst_state la)" = running ] && [ "$(lst_state lb)" = waiting ] && [ "$(lst_state lc)" = ended ]; } \
  && ok "STATE: a live runner is running, or waiting when its record says waiting_since; a runner that is gone is ended" || no "state: $("$ROOT/bin/qargi" local list --scratch "$T/ls")"
rec "$LA" "$SLP" 1 running 0 '{}'; rec "$LB" "$SLP" "$SLT" ok 0 '{}'; echo 'not json' > "$LCC/dispatch.json"
{ [ "$(lst_state la)" = ended ] && [ "$(lst_state lb)" = ended ] && [ "$(lst_state lc)" = unknown ]; } \
  && ok "STATE: a pid that another process has now (another start token) is no runner, a finished record is ended, a record that cannot be read is unknown" || no "state: $("$ROOT/bin/qargi" local list --scratch "$T/ls")"
rec "$LA" "$SLP" "$SLT" running 0 '{member:4242}'; rec "$LB" "$SLP" "$SLT" running 2.3 '{waiting_since:"2026-01-02T03:04:05Z"}'; rec "$LCC" "$DEADP" "$DEADT" running 0 '{}'
"$ROOT/bin/qargi" local list --scratch "$T/ls" --json > "$T/lj.json" 2> "$T/lj.err"; rcj=$?
{ [ $rcj = 0 ] && [ ! -s "$T/lj.err" ] && python3 -I "$ROOT/lib/jsonkind.py" validate qargi-local-list "$T/lj.json" \
  && [ "$(jq -r '.mode + " " + (.runs | length | tostring)' "$T/lj.json")" = "runs 3" ] \
  && [ "$(jq -r '.runs[] | select(.slug == "la") | [.state, .role, .applied, .merged, .runtime == null, .lock_wait_s, .directory_gone, .run == "'"$LA"'", .repo_path_lead_stated == "'"$T/r6"'"] | join(" ")' "$T/lj.json")" = "running build yes yes true 0 false true true" ] \
  && [ "$(jq -r '.runs[] | select(.slug == "lb") | [.state, .applied, .merged, .lock_wait_s] | join(" ")' "$T/lj.json")" = "waiting yes no 3" ] \
  && [ "$(jq -r '.runs[] | select(.slug == "lc") | .state' "$T/lj.json")" = ended ] && [ "$(jq '[.runs[] | .age_seconds | type] | unique' -c "$T/lj.json")" = '["number"]' ]; } \
  && ok "list --json: one document of the kind qargi-local-list that the registry file accepts: run, role, slug, age, applied, merged, runtime, state, lock_wait_s (whole seconds, rounded up) and the repository path the lead recorded" || no "list --json (rc=$rcj): $(head -c 600 "$T/lj.json") $(cat "$T/lj.err")"
"$ROOT/bin/qargi" local list --lanes --json > "$T/lj2.json" 2>&1; rcj=$?
{ [ $rcj = 0 ] && python3 -I "$ROOT/lib/jsonkind.py" validate qargi-local-list "$T/lj2.json" && [ "$(jq -r '.mode + " " + (.lanes | length | tostring) + " " + (has("runs") | tostring)' "$T/lj2.json")" = "lanes 0 false" ]; } \
  && ok "list --lanes --json: the lanes under their own key of the same kind (none here: no runtime shares a sign-in lock)" || no "list --lanes --json (rc=$rcj): $(cat "$T/lj2.json")"
"$ROOT/bin/qargi" local list --json --lanes > "$T/lj3.json" 2>&1; rcj=$?
{ [ $rcj = 0 ] && python3 -I "$ROOT/lib/jsonkind.py" validate qargi-local-list "$T/lj3.json" && cmp -s "$T/lj2.json" "$T/lj3.json"; } \
  && ok "list --json --lanes: the same document as --lanes --json (the two options in either order)" || no "list --json --lanes (rc=$rcj): $(cat "$T/lj3.json")"
out=$("$ROOT/bin/qargi" local list --lanes --scratch "$T/ls" --json 2>&1); rcj=$?
{ [ $rcj = 2 ] && grep -qF -e '--lanes takes no other option' <<<"$out"; } && ok "--json with --lanes takes no other option either" || no "lanes with --scratch and --json: rc=$rcj $out"
bad=''
for args in "--json --lanes --scratch $T/ls" "--json --lanes extra" "--lanes --lanes" "--lanes extra --json"; do
  # shellcheck disable=SC2086  # the words are the test's own, none holds a space
  out=$("$ROOT/bin/qargi" local list $args 2>&1); rcj=$?
  { [ $rcj = 2 ] && grep -qF -e '--lanes takes no other option' <<<"$out"; } || bad="$bad [$args: rc=$rcj $out]"
done
[ -z "$bad" ] && ok "--lanes with anything but --json, in either order, is refused (exit 2)" || no "lanes with other words:$bad"
out=$("$ROOT/bin/qargi" local list --scratch "$T/nonexistent" --json 2>&1); rcj=$?
{ [ $rcj != 0 ] && ! grep -q '"kind"' <<<"$out"; } && ok "list --json of a directory that does not exist prints no document" || no "json of a missing directory: rc=$rcj $out"
kill "$SLP" 2>/dev/null; rm -f "$LA/dispatch.json" "$LB/dispatch.json" "$LCC/dispatch.json" "$T/lj.json" "$T/lj2.json" "$T/lj3.json" "$T/lj.err"
# --timings: verify and clean print one timings: line only when asked; the seconds of each phase are recorded in the run's registry line either way (it outlives the run directory)
mkc timings TMR; echo '{}' > "$TMR/out/manifest.json"
PH='[0-9]+\.[0-9]{3}s'
out=$("$ROOT/bin/qargi" local verify "$TMR" 2>&1); rcv=$?
{ [ $rcv = 0 ] && ! grep -q 'timings' <<<"$out" && grep -qE "^checks=$PH registry=$PH snapshot=$PH compare=$PH save=$PH\$" <<<"$(jq -r --arg r "$TMR" 'select(.run == $r) | .verify_timings // ""' "$T/s/local-runs.jsonl")"; } \
  && ok "verify says nothing of timings unless asked, and records the seconds of its phases (checks, registry, snapshot, compare, save) in the run's registry line" || no "verify timings (rc=$rcv): $out $(jq -c --arg r "$TMR" 'select(.run == $r)' "$T/s/local-runs.jsonl")"
out=$("$ROOT/bin/qargi" local verify "$TMR" --timings 2>&1); rcv=$?
{ [ $rcv = 0 ] && [ "$(grep -c '^timings:' <<<"$out")" = 1 ] && grep -qE "^timings: checks=$PH registry=$PH snapshot=$PH compare=$PH save=$PH\$" <<<"$out"; } \
  && ok "verify --timings prints one timings: line" || no "verify --timings (rc=$rcv): $out"
out=$("$ROOT/bin/qargi" local clean "$TMR" --timings 2>&1); rcc=$?
{ [ $rcc = 0 ] && [ ! -e "$TMR" ] && [ "$(grep -c '^timings:' <<<"$out")" = 1 ] && grep -qE "^timings: checks=$PH removal=$PH prune=$PH\$" <<<"$out" \
  && grep -qE "^checks=$PH removal=$PH prune=$PH\$" <<<"$(jq -r --arg r "$TMR" 'select(.run == $r) | .clean_timings // ""' "$T/s/local-runs.jsonl")"; } \
  && ok "clean --timings prints one timings: line (checks, removal, prune), and the registry line of the removed run keeps the seconds" || no "clean --timings (rc=$rcc): $out $(jq -c --arg r "$TMR" 'select(.run == $r)' "$T/s/local-runs.jsonl")"
"$ROOT/bin/qargi" local list --scratch "$T/nonexistent" >/dev/null 2>&1 && no "list accepted a missing directory" || ok "list refuses a directory that does not exist"
for bad in "--applied" "--applied --scratch $T/ls $LA" "--applied --discard --scratch $T/ls" "--scratch $T/ls $LA" "--applied --scratch $T/nonexistent"; do
  # shellcheck disable=SC2086
  "$ROOT/bin/qargi" local clean $bad >/dev/null 2>&1 && no "clean $bad was accepted" || ok "clean $bad is refused"
done
[ -d "$LA" ] && [ -d "$LB" ] && [ -d "$LCC" ] && [ -d "$LD" ] && ok "and the refused calls removed nothing" || no "a refused call removed a run"
mkdir "$T/ls/qargi.zzzzzz"; touch "$T/ls/qargi.zzzzzz/keep"; ln -s "$LD" "$T/ls/qargi.linkdd"
out=$("$ROOT/bin/qargi" local clean --applied --scratch "$T/ls" 2>"$T/applied.err"); rca=$?
{ ! grep -q 'qargi-refusal/1 ' <<<"$out" && grep -q '^qargi-refusal/1 {"code":"clean-apply-unmerged","exit":1,' "$T/applied.err"; } \
  && ok "applied cleanup keeps the refusal record on stderr" || no "applied refusal: $out $(cat "$T/applied.err")"
[ ! -e "$LA" ] && [ ! -e "$TMA" ] && grep -q "^cleaned $LA" <<<"$out" && ok "clean --applied removes a run whose work is applied and merged, with its temporary directory" || no "applied+merged run: $out"
[ -d "$LB" ] && [ -d "$TMB" ] && [ $rca = 1 ] && grep -q "kept $LB: .*not merged into any branch" <<<"$out" && ok "an applied run that is not merged is kept, named, with the reason (exit 1)" || no "unmerged run (rc=$rca): $out"
[ -d "$LCC" ] && grep -q "kept $LCC: its work is not recorded applied" <<<"$out" && ok "a run that was never applied is kept" || no "unapplied run: $out"
[ -d "$LD" ] && [ -f "$T/ls/qargi.zzzzzz/keep" ] && [ -L "$T/ls/qargi.linkdd" ] && ok "nothing outside the directory's own run directories is touched (another scratch, a lookalike, a link)" || no "outside the scope: $out"
git -C "$T/r6" update-ref refs/heads/feature/lb "$SB"
out=$("$ROOT/bin/qargi" local clean --applied --scratch "$T/ls" 2>&1); rca=$?
[ ! -e "$LB" ] && [ ! -e "$TMB" ] && [ -d "$LCC" ] && [ $rca = 0 ] && ok "once merged it is removed, and a run still in progress is no failure (exit 0)" || no "after merge (rc=$rca): $out"
rm -f "$T/ls/qargi.linkdd"; rm -rf "$T/ls/qargi.zzzzzz"
git -C "$T/r6" tag t-evidence "$SA"
out=$("$ROOT/bin/qargi" local clean --applied --scratch "$T/ls2" 2>&1); rca=$?
[ $rca = 1 ] && [ -d "$LD" ] && grep -q "kept $LD: .*refs of the repository changed" <<<"$out" && ok "an applied and merged run whose refs changed is kept as evidence" || no "changed refs (rc=$rca): $out"
git -C "$T/r6" tag -d t-evidence >/dev/null
# the second word of RUN/applied (a member can write it) is a full hex commit name or nothing: an option-like word never reaches git
mkdir -p "$T/ls4" "$T/gl"; LX=$(lrun lx "$T/ls4")
cat > "$T/gl/git" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T/gl/argv"
exec $(command -v git) "\$@"
SH
chmod 755 "$T/gl/git"
for w in --merged=HEAD --no-contains --help abc1234 "$(printf 'a%.0s' $(seq 1 41))" 'x;y'; do
  printf 'agent/lx %s now\n' "$w" > "$LX/applied"; : > "$T/gl/argv"
  out=$(PATH="$T/gl:$PATH" "$ROOT/bin/qargi" local list --scratch "$T/ls4" 2>&1); rcl=$?
  { [ $rcl = 0 ] && [ "$(awk '$2=="lx"{print $4,$5}' <<<"$out")" = "yes ?" ] && ! grep -q -- "$w" "$T/gl/argv"; } \
    && ok "list: an applied word '$w' that is no full commit name is not passed to git (merged shows ?)" || no "list '$w' (rc=$rcl): $out; git saw: $(cat "$T/gl/argv")"
  : > "$T/gl/argv"
  out=$(PATH="$T/gl:$PATH" "$ROOT/bin/qargi" local clean "$LX" 2>&1); rcc=$?
  { [ $rcc = 3 ] && [ -d "$LX/clone" ] && [ "$(cat "$LX/applied")" = "agent/lx $w now" ] && grep -Fxq 'qargi: lifecycle: applied marker without private authority' <<<"$out" && [ ! -s "$T/gl/argv" ]; } \
    && ok "clean refuses it with a message and keeps the run ('$w')" || no "clean '$w' (rc=$rcc): $out; git saw: $(cat "$T/gl/argv")"
done
SX=$(applied "$LX" agent/lx); git -C "$T/r6" update-ref refs/heads/feature/lx "$SX"
out=$("$ROOT/bin/qargi" local list --scratch "$T/ls4" 2>&1)
[ "$(awk '$2=="lx"{print $4,$5}' <<<"$out")" = "yes yes" ] && ok "a full commit name still shows merged" || no "list after fix: $out"
# the registry decides what a run is: a directory a member makes beside its own run (refs.before, ability ...) is not listed and not cleaned, and what a
# run's files hold never reaches the lead's shell (`started` is read as a number; text in an array subscript would run a command substitution)
mkdir -p "$T/ls6"; LG=$(lrun lg "$T/ls6"); FG=$T/ls6/qargi.forged
mkdir -p "$FG/out"; cat "$LG/refs.before" > "$FG/refs.before"; echo build > "$FG/ability"; echo '{}' > "$FG/out/manifest.json"
printf 'a[$(touch %s/pwn-forged)]\n' "$T" > "$FG/started"; printf 'agent/lg %s now\n' "$(git -C "$T/r6" rev-parse main)" > "$FG/applied"
echo "$T/r6" > "$FG/repo.path"; cat "$FG/refs.before" > "$FG/verified"
LGS=$(applied "$LG" agent/lg); git -C "$T/r6" update-ref refs/heads/feature/lg "$LGS"
printf 'a[$(touch %s/pwn-reg)]\n' "$T" > "$LG/started"
out=$("$ROOT/bin/qargi" local list --scratch "$T/ls6" 2>&1); outr=$("$ROOT/bin/qargi" local list 2>&1)
{ [ ! -e "$T/pwn-forged" ] && [ ! -e "$T/pwn-reg" ] && ! grep -q forged <<<"$out$outr" && [ "$(awk '$2=="lg"{print $3}' <<<"$out")" = '?' ] && [ "$(awk '$2=="lg"{print $3}' <<<"$outr")" = '?' ]; } \
  && ok "list: a sibling directory the registry does not name is not listed, and a started file with a command substitution runs nothing (age ?)" || no "list forged: $out; $outr; $(find "$T" -maxdepth 1 -name "pwn-*")"
out=$("$ROOT/bin/qargi" local clean --applied --scratch "$T/ls6" 2>&1); out2=$("$ROOT/bin/qargi" local clean --stale 0 --scratch "$T/ls6" --yes 2>&1)
{ [ -d "$FG" ] && [ ! -e "$T/pwn-forged" ] && [ ! -e "$T/pwn-reg" ] && ! grep -q forged <<<"$out$out2"; } \
  && ok "clean --applied and --stale leave a directory the registry does not name alone" || no "clean forged: $out; $out2"
[ ! -e "$LG" ] && ok "and still clean the registered run" || no "the registered run was not cleaned: $out"
rm -rf "$FG" "$T/ls6"
# clean --stale DAYS --scratch DIR: a plan of the finished runs older than DAYS, cleaned only with --yes, each by the rules of clean
mkdir -p "$T/ls5"
SOLD=$(lrun so "$T/ls5"); SKEEP=$(lrun sk "$T/ls5"); SNEW=$(lrun sn "$T/ls5"); SPROG=$(lrun sp "$T/ls5"); rm -f "$SPROG/verified"
SOA=$(applied "$SOLD" agent/so); git -C "$T/r6" update-ref refs/heads/feature/so "$SOA"
TMSO=$(cat "$SOLD/tmpdir")
SNA=$(applied "$SNEW" agent/sn); git -C "$T/r6" update-ref refs/heads/feature/sn "$SNA"
for r in "$SOLD" "$SKEEP" "$SPROG"; do printf '%s\n' "$(( $(date +%s) - 20 * 86400 ))" > "$r/started"; done
for bad in "--stale" "--stale x --scratch $T/ls5" "--stale 5" "--stale 5 --scratch $T/nonexistent" "--stale 5 --applied --scratch $T/ls5" "--stale 5 --discard --scratch $T/ls5" "--stale 5 --scratch $T/ls5 $SOLD" "--yes --scratch $T/ls5" "--yes $SOLD"; do
  # shellcheck disable=SC2086
  "$ROOT/bin/qargi" local clean $bad >/dev/null 2>&1 && no "clean $bad was accepted" || ok "clean $bad is refused"
done
before=$(find "$T/ls5" -type f -printf '%p %T@ %s\n' | sort | sha256sum)
out=$("$ROOT/bin/qargi" local clean --stale 7 --scratch "$T/ls5" 2>&1); rcs=$?
{ [ $rcs = 0 ] && grep -q "^would clean $SOLD (applied, 20d old)\$" <<<"$out" && grep -q "^would clean $SKEEP (verified, 20d old)\$" <<<"$out" \
  && ! grep -q "$SNEW" <<<"$out" && ! grep -q "$SPROG" <<<"$out" && grep -q '^plan: 2 finished run(s) older than 7 day(s)' <<<"$out" \
  && [ "$before" = "$(find "$T/ls5" -type f -printf '%p %T@ %s\n' | sort | sha256sum)" ]; } \
  && ok "clean --stale is a plan: the finished runs older than DAYS are named, a newer run and one in progress are not, nothing changes" || no "stale plan (rc=$rcs): $out"
out=$("$ROOT/bin/qargi" local clean --stale 30 --scratch "$T/ls5" 2>&1); grep -q '^plan: 0 ' <<<"$out" && ok "no run is that old: an empty plan" || no "stale 30: $out"
out=$("$ROOT/bin/qargi" local clean --stale 7 --scratch "$T/ls5" --yes 2>"$T/stale.err"); rcs=$?
{ ! grep -q 'qargi-refusal/1 ' <<<"$out" && grep -q '^qargi-refusal/1 {"code":"clean-commits-uncovered","exit":1,' "$T/stale.err"; } \
  && ok "stale cleanup keeps the refusal record on stderr" || no "stale refusal: $out $(cat "$T/stale.err")"
{ [ $rcs = 1 ] && [ ! -e "$SOLD" ] && [ ! -e "$TMSO" ] && grep -q "^cleaned $SOLD" <<<"$out" && [ -d "$SKEEP" ] && grep -q "kept $SKEEP: .*never applied" <<<"$out" \
  && [ -d "$SNEW" ] && [ -d "$SPROG" ] && grep -q '^cleaned 1 run(s), kept 1' <<<"$out"; } \
  && ok "--yes cleans a stale applied and merged run, keeps and names a stale run whose work was never applied (exit 1), and leaves the new and the unfinished" || no "stale --yes (rc=$rcs): $out"
# a run with no started file, or one that is not a number, has an unknown age: it is named as skipped, never aged from another file's date
rm -f "$SKEEP/started"; touch -d '20 days ago' "$SKEEP/refs.before"
out=$("$ROOT/bin/qargi" local clean --stale 7 --scratch "$T/ls5" 2>&1); { ! grep -q "^would clean $SKEEP " <<<"$out" && grep -q "^skipped $SKEEP: no start time recorded" <<<"$out"; } && ok "a run with no started file is skipped by --stale (its age is unknown), and named" || no "no started: $out"
echo notanumber > "$SKEEP/started"
out=$("$ROOT/bin/qargi" local clean --stale 7 --scratch "$T/ls5" 2>&1); { ! grep -q "^would clean $SKEEP " <<<"$out" && grep -q "^skipped $SKEEP: no start time recorded" <<<"$out"; } && ok "so is one whose started file is not a number" || no "bad started: $out"
out=$("$ROOT/bin/qargi" local list --scratch "$T/ls5" 2>&1); [ "$(awk '$2=="sk"{print $3}' <<<"$out")" = '?' ] && ok "and list shows its age as ?" || no "list age: $out"
# a relative --repo and --scratch are recorded as real paths, and a QARGI_RUN_TMP written with a trailing slash still cleans; a URL with a user in it is refused
ROOTD=$ROOT; mkdir -p "$T/relscr"
out=$(cd "$T" && "$ROOTD/bin/qargi" local prepare --done true --repo ./r2 --base main --slug rel1 --scratch ./relscr 2>&1); RR=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
{ [ "$RR" = "$T/relscr/$(basename "$RR")" ] && [ "$(jq -r 'select(.slug=="rel1") | .run' "$T/s/local-runs.jsonl")" = "$RR" ] && [ "$(jq -r 'select(.slug=="rel1") | .repo' "$T/s/local-runs.jsonl")" = "$T/r2" ] && [ "$(cat "$RR/repo.path")" = "$T/r2" ]; } \
  && ok "a relative --repo and --scratch are recorded as real paths (the run directory, the registry and RUN/repo.path)" || no "relative prepare: $out; $(grep rel1 "$T/s/local-runs.jsonl")"
echo '{}' > "$RR/out/manifest.json"; out=$(cd "$T/relscr" && "$ROOTD/bin/qargi" local clean "$(basename "$RR")" 2>&1); [ ! -e "$RR" ] && ok "and a run prepared with relative paths is cleaned from another directory" || no "relative clean: $out"
out=$(QARGI_RUN_TMP="$T/" "$ROOT/bin/qargi" local prepare --done true --repo "$T/r2" --base main --slug slash1 --scratch "$T"); SR=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); STM=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out")
echo '{}' > "$SR/out/manifest.json"; QARGI_RUN_TMP="$T/" "$ROOT/bin/qargi" local clean "$SR" >/dev/null 2>&1
{ [ "$STM" = "$T/$(basename "$STM")" ] && [ ! -e "$SR" ] && [ ! -e "$STM" ]; } && ok "a QARGI_RUN_TMP with a trailing slash: the temporary directory is removed with the run" || no "trailing slash QARGI_RUN_TMP: TMP=$STM run=$(ls -d "$SR" 2>&1)"
nreg=$(wc -l < "$T/s/local-runs.jsonl")
for u in https://user@example.invalid/x.git https://user:pw@example.invalid/x.git https://x-access-token@example.invalid/x; do
  out=$("$ROOT/bin/qargi" local prepare --done true --repo-url "$u" --base main --slug ui --scratch "$T" 2>&1); rcu=$?
  { [ $rcu != 0 ] && grep -q "must not carry a user name" <<<"$out" && ! grep -q "pw@\|user@" <<<"$out" && [ "$(wc -l < "$T/s/local-runs.jsonl")" = "$nreg" ]; } && ok "--repo-url $u is refused, without echoing it and with no run made" || no "userinfo URL $u (rc=$rcu): $out"
done
for u in 'https://example.invalid/x?private_token=s3cr3t' https://example.invalid/x#s3cr3t; do
  out=$("$ROOT/bin/qargi" local prepare --repo-url "$u" --base main --slug ui --scratch "$T" 2>&1); rcu=$?
  { [ $rcu = 2 ] && grep -q "must be the plain address" <<<"$out" && ! grep -q s3cr3t <<<"$out" && [ "$(wc -l < "$T/s/local-runs.jsonl")" = "$nreg" ]; } && ok "--repo-url ${u/s3cr3t/SECRET} is refused, without echoing it and with no run made" || no "token URL ${u/s3cr3t/SECRET} (rc=$rcu): $out"
done
# a Claude Code render of the project (packs apply --target claude-code): prepare warns about drift, never fails, never changes the block
git init -q -b main "$T/r4" && $LC -C "$T/r4" commit -q --allow-empty -m one
mkdir -p "$T/c/projects"
jq -n --arg p "$T/r4" '{schema:1,project:"alpha",repo:{url:"https://github.com/example/x",path:$p,long_lived:["main"]},
  roles:{build:{base:"@dispatcher",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]}},
  models:{provider:"claude-code"},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/alpha.json"
mk4() { # stderr in $T/err, without the tmpfs warning (checked on its own below): $T may be on a tmpfs
  local rc=0; "$ROOT/bin/qargi" local prepare --done true --repo "$T/r4" --base main --slug "$1" --scratch "$T" 2>"$T/err.all" || rc=$?
  grep -v 'is on a tmpfs: a reboot loses the run' "$T/err.all" > "$T/err"; return $rc; }
tokof() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
out=$(mk4 w0); [ ! -s "$T/err" ] && ok "no render: prepare prints no warning" || no "no render: $(cat "$T/err")"
Q="$ROOT/bin/qargi"
$Q skill new s-w --compatible any >/dev/null; sed -i "s/^description: .*/description: Use for s-w./" "$T/c/packs/skills/s-w/SKILL.md"
$Q skill seal s-w --plan "$($Q skill seal s-w | tokof)" --approved test >/dev/null
$Q skill link s-w --scope project --project alpha >/dev/null
$Q packs apply --target claude-code alpha --plan "$($Q packs apply --target claude-code alpha | tokof)" --approved test >/dev/null
out=$(mk4 w1); [ -f "$T/s/render/alpha/claude-code/MANIFEST.json" ] && [ ! -s "$T/err" ] && ok "a clean render: no warning" || no "clean render: $(cat "$T/err")"
echo tamper >> "$T/s/render/alpha/claude-code/.claude/skills/s-w/SKILL.md"
out=$(mk4 w2); rcw=$?
grep -q '^WARNING: the Claude Code render of project alpha' "$T/err" && grep -q 'SKILL.md' "$T/err" && grep -q 'fix: qargi packs apply --target claude-code alpha' "$T/err" && [ $rcw = 0 ] \
  && ok "a drifted render: a WARNING with the findings and the fix, and prepare still succeeds" || no "drift: $rcw $(cat "$T/err")"
blk=$(sed '1,/^TASK-BLOCK PATHS$/d' <<<"$out"); W2=$(runof <<<"$out")
[ "$(sed -n '1p' <<<"$blk")" = "RUN_DIR=$W2" ] && [ "$(wc -l <<<"$blk")" = 7 ] && ! grep -q WARNING <<<"$out" && ok "the paths block is intact and the warning is not in stdout" || no "block: $blk"
rm -rf "$T/s/render/alpha/claude-code"; out=$(mk4 w3); [ ! -s "$T/err" ] && ok "no render again: no warning" || no "removed render: $(cat "$T/err")"
# a project with no provider: the check cannot run (there is no default provider), and the note says so in one line, not "out of date"
$Q packs apply --target claude-code alpha --plan "$($Q packs apply --target claude-code alpha | tokof)" --approved test >/dev/null
jq 'del(.models)' "$T/c/projects/alpha.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/alpha.json"
echo tamper >> "$T/s/render/alpha/claude-code/.claude/skills/s-w/SKILL.md"
out=$(mk4 w4); rcw=$?
[ "$(cat "$T/err")" = "note: project alpha has no provider (qargi project set alpha models.provider NAME); the render check was skipped" ] && [ $rcw = 0 ] && ! grep -q 'WARNING\|out of date\|altered' "$T/err" \
  && ok "no provider: one note line, the render check skipped, prepare still succeeds" || no "no provider: $rcw $(cat "$T/err")"
out=$(mk4 w4b); [ "$(wc -l < "$T/err")" = 1 ] && ok "(and only one line)" || no "lines: $(cat "$T/err")"
# the render is the local surface's: an object that names only a cloud runtime has no local provider, and the note names the surface
jq '.models = {provider: {cloud: "claude-platform"}}' "$T/c/projects/alpha.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/alpha.json"
out=$(mk4 w4c); rcw=$?
[ "$(cat "$T/err")" = "note: project alpha has no local provider (qargi project set alpha models.provider.local NAME); the render check was skipped" ] && [ $rcw = 0 ] \
  && ok "only a cloud provider: the note names the local surface and the command, the check is skipped" || no "cloud-only provider: $rcw $(cat "$T/err")"
jq '.models = {provider: "claude-code"}' "$T/c/projects/alpha.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/alpha.json"
rm -rf "$T/s/render/alpha/claude-code"
# an accepted skill of the checkout that drifted makes `packs check` exit 1, but the render is fine: no render warning
$Q packs apply --target claude-code alpha --plan "$($Q packs apply --target claude-code alpha | tokof)" --approved test >/dev/null
QA=$ROOT/bin/qargi; mkdir -p "$T/r4/.claude/skills/mine"; printf -- '---\nname: mine\ndescription: Use for mine.\n---\n' > "$T/r4/.claude/skills/mine/SKILL.md"
( cd "$T" && "$QA" skill accept alpha mine --plan "$("$QA" skill accept alpha mine | tokof)" --approved test ) >/dev/null 2>&1
echo drift >> "$T/r4/.claude/skills/mine/SKILL.md"
$Q packs check --target claude-code alpha >"$T/chk" 2>&1; rcc=$?
out=$(mk4 w5); [ $rcc = 1 ] && grep -qE '^ +drifted +mine ' "$T/chk" && [ ! -s "$T/err" ] \
  && ok "a drifted accepted skill fails the check but is not blamed on the render" || no "audit drift as render drift: check rc=$rcc, warning: $(cat "$T/err")"
echo tamper >> "$T/s/render/alpha/claude-code/.claude/skills/s-w/SKILL.md"
out=$(mk4 w6); grep -q '^WARNING: the Claude Code render of project alpha' "$T/err" && ! grep -q 'drifted' "$T/err" && ok "a tampered render still warns, without the skills section" || no "tampered render: $(cat "$T/err")"
rm -rf "$T/s/render/alpha/claude-code" "$T/r4/.claude"
# a local runtime that is set but does not resolve is refused (the contract addenda would be left out); none set, or no project, is not
setmodels() { jq --argjson m "$1" '.models = $m' "$T/c/projects/alpha.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/alpha.json"; }
setmodels '{"provider":{"local":"nosuchrt","cloud":"claude-platform"}}'
nrun=$(find "$T" -maxdepth 1 -name 'qargi.*' | wc -l); nreg=$(wc -l < "$T/s/local-runs.jsonl")
out=$(mk4 gh1); rcg=$?; out="$out$(cat "$T/err")"
{ [ $rcg != 0 ] && grep -q 'nosuchrt' <<<"$out" && grep -q 'contract addenda' <<<"$out" && [ "$(find "$T" -maxdepth 1 -name 'qargi.*' | wc -l)" = "$nrun" ] && [ "$(wc -l < "$T/s/local-runs.jsonl")" = "$nreg" ]; } \
  && ok "a local provider that is set but does not resolve: prepare fails with the reason, and makes no run" || no "unresolved provider (rc=$rcg): $out"
setmodels '{"provider":{"cloud":"claude-platform"}}'
out=$(mk4 gh2); rcg=$?; GH2=$(runof <<<"$out")
{ [ $rcg = 0 ] && [ "$(ls "$GH2/contract")" = "$(printf 'core.md\nmanifest.example.json\nwrite.md')" ]; } && ok "no local provider set: prepare goes on with the core's contract alone" || no "no local provider (rc=$rcg): $out"
setmodels '{"provider":"claude-code"}'

# prepare --profile: the resolver is asked before any clone; the run records the profile
Q="$ROOT/bin/qargi"
QARGI_PROJECT=rproj $Q agent add reviewer --project rproj >/dev/null 2>&1; QARGI_PROJECT=rproj $Q agent add worker --project rproj >/dev/null 2>&1
out=$($Q local prepare --repo "$T/r" --base main --slug pf1 --scratch "$T" --role review --profile advisor 2>&1); PR=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
[ "$(cat "$PR/profile" 2>/dev/null)" = advisor ] && grep -qx 'PROFILE=advisor' <<<"$out" && grep -qx 'MEMBER=reviewer' <<<"$out" && grep -qx 'MODEL=opus' <<<"$out" && grep -q '^EFFORT=.' <<<"$out" \
  && ok "--profile records RUN/profile and prints PROFILE, MEMBER, MODEL, EFFORT" || no "profile: $out"
hlp=$($Q help local prepare 2>&1); miss=''
for k in $(sed '/^$/,$d' <<<"$out" | grep -E '^[A-Z_]+=' | cut -d= -f1); do
  grep -qw "$k" <<<"$hlp" || miss="$miss help:$k"; grep -q "\`$k\`" "$ROOT/skills/qargi-task/SKILL.md" || miss="$miss skill:$k"
done
[ -z "$miss" ] && ok "every key prepare prints is named in the help text and in the qargi-task skill" || no "keys not documented:$miss"
[ "$(jq -r 'select(.slug=="pf1") | .profile' "$T/s/local-runs.jsonl")" = advisor ] && ok "the run line carries the profile" || no "jsonl profile"
n1=$(find "$T" -maxdepth 1 -name 'qargi.*' | wc -l)
out=$($Q local prepare --done true --repo "$T/r" --base main --slug pf2 --scratch "$T" --role build --profile auditor 2>&1); rcp=$?
[ "$rcp" != 0 ] && grep -q 'read-only' <<<"$out" && [ "$(find "$T" -maxdepth 1 -name 'qargi.*' | wc -l)" = "$n1" ] && ! grep -qw pf2 "$T/s/local-runs.jsonl" \
  && ok "a profile of the wrong class dies with the resolver's reason and leaves no run directory" || no "class conflict: $rcp $out"
out=$($Q local prepare --done true --repo "$T/r" --base main --slug pf3 --scratch "$T" --role build 2>&1); P3=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
grep -qx 'PROFILE=build' <<<"$out" && ! grep -q '^MODEL=' <<<"$out" && [ ! -e "$P3/profile" ] && [ "$(jq -r 'select(.slug=="pf3") | .profile' "$T/s/local-runs.jsonl")" = build ] \
  && ok "without --profile: PROFILE=<role> and nothing else changes" || no "no profile: $out"
# a pinned ID with no alias is dropped in session (the member's definition runs): prepare says so on standard error, once; a tier, a profile with no model and a model with an alias do not
cp "$T/c/projects/rproj.json" "$T/rproj.pin"
jq '.profiles = {pinold:{base:"reviewer",model:"claude-opus-5-5",effort:"high"}, pintier:{base:"reviewer",tier:"deep",effort:"high"}, pinnone:{base:"reviewer",effort:"high"}, pinalias:{base:"reviewer",model:"opus",effort:"high"}}' "$T/rproj.pin" > "$T/c/projects/rproj.json"
for pp in pinold pintier pinnone pinalias; do
  $Q local prepare --repo "$T/r" --base main --slug "$pp" --scratch "$T" --role review --profile "$pp" >"$T/pp.out" 2>"$T/pp.err"; rcp=$?
  nw=$(grep -c 'qargi: warning: the pinned model' "$T/pp.err")
  case $pp in
    pinold) { [ $rcp = 0 ] && [ "$nw" = 1 ] && grep -q 'the pinned model claude-opus-5-5 of profile pinold is not used' "$T/pp.err" && grep -q 'definition of member reviewer applies' "$T/pp.err" \
      && grep -qx 'MODEL=-' "$T/pp.out" && ! grep -q 'warning' "$T/pp.out"; } \
      && ok "prepare --profile: a pinned ID with no alias is named on standard error with the member whose definition applies, once, and MODEL stays -" || no "pinned id (rc=$rcp, $nw warnings): $(cat "$T/pp.err") $(cat "$T/pp.out")";;
    *) { [ $rcp = 0 ] && [ "$nw" = 0 ]; } && ok "prepare --profile $pp: no pinned-ID warning" || no "$pp warned (rc=$rcp, $nw): $(cat "$T/pp.err")";;
  esac
done
cp "$T/rproj.pin" "$T/c/projects/rproj.json"
fi

if part saved; then
# --- runs that survive a reboot
# a --scratch on a tmpfs is warned about (the risk and a disk directory); one that is not, is not
git init -q -b main "$T/r7" && $LC -C "$T/r7" commit -q --allow-empty -m one
# hermetic: allow tmp (the warning is for a tmpfs, and /dev/shm is the one: the test makes its own directory in it and removes it)
if [ "$(stat -f -c %T /dev/shm 2>/dev/null)" = tmpfs ]; then
  SHMS=$(mktemp -d -p /dev/shm qargi-test-scratch.XXXXXX)   # hermetic: allow tmp (see above)
  out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r7" --base main --slug tf1 --scratch "$SHMS" 2>&1 >/dev/null); rcw=$?
  { [ $rcw = 0 ] && grep -q "warning: --scratch $SHMS is on a tmpfs: a reboot loses the run" <<<"$out" && grep -q "directory on disk" <<<"$out"; } \
    && ok "prepare warns that a --scratch on a tmpfs is lost on a reboot, and suggests a disk directory" || no "tmpfs warning (rc=$rcw): $out"
  for d in "$SHMS"/qargi.??????; do "$ROOT/bin/qargi" local clean "$d" --discard >/dev/null 2>&1; done; rm -rf "$SHMS"
else ok "(no tmpfs at the shared memory directory: the tmpfs warning is not checked here)"; fi
out=$("$ROOT/bin/qargi" local prepare --done true --repo "$T/r7" --base main --slug tf2 --scratch "$T" 2>&1 >/dev/null)
if [ "$(stat -f -c %T "$T")" = tmpfs ]; then grep -q "is on a tmpfs" <<<"$out" && ok "(the test directory is a tmpfs: warned too)" || no "tmpfs \$T not warned: $out"
else ! grep -q "is on a tmpfs" <<<"$out" && ok "a --scratch on disk is not warned about" || no "disk scratch warned: $out"; fi
# a passing verify saves OUT, the bundle and the snapshots in the state; the copy outlives the run directory
mkdir -p "$T/rb"
rbrun() { # slug -> a run under $T/rb with one commit, a manifest, a bundle beside OUT, and a passing verify (its output in $T/vout)
  local o r g c
  o=$(prepared "$ROOT/bin/qargi" local prepare --done true --repo "$T/r7" --base main --slug "$1" --scratch "$T/rb" 2>/dev/null) || return 1
  r=$(sed -n '1,/^$/s/^RUN=//p' <<<"$o"); g=$(sed -n '1,/^$/s/^GIT=//p' <<<"$o"); c=$(sed -n '1,/^$/s/^CLONE=//p' <<<"$o")
  echo "$1" > "$c/f-$1"; "$g" -C "$c" add "f-$1"; "$g" -C "$c" commit -q -m "work $1"; echo '{"status":"DONE"}' > "$r/out/manifest.json"; echo r > "$r/out/report.md"
  "$g" -C "$c" bundle create -q "$r/run.bundle" main..HEAD 2>/dev/null
  ln -s /etc/hostname "$r/out/link-out"
  [ -z "${RBX:-}" ] || eval "$RBX"   # a command that puts more in OUT before verify saves it (a saved copy is never refreshed by a later verify)
  "$ROOT/bin/qargi" local verify "$r" > "$T/vout" 2>&1; echo "$r"
}
RB1=$(rbrun rb1); ID1=$(basename "$RB1"); SV1=$T/s/runs/$ID1
{ [ -f "$SV1/out/manifest.json" ] && [ -f "$SV1/run.bundle" ] && [ -f "$SV1/refs.before" ] && [ -f "$SV1/verified" ] && [ -f "$SV1/started" ] && [ "$(cat "$SV1/class")" = write ] \
  && [ "$(jq -r .slug "$SV1/record.json")" = rb1 ] && grep -q "saved a copy of the run's output in $SV1" "$T/vout"; } \
  && ok "a passing verify copies OUT, the run bundle, the snapshots and the registry's record to <state>/runs/<run id>/" || no "saved copy: $(ls -A "$SV1" 2>&1); $(cat "$T/vout")"
"$ROOT/bin/qargi" local verify "$RB1" >/dev/null 2>&1
[ -L "$SV1/out/link-out" ] && ok "a link in OUT is copied as a link, never followed" || no "link in OUT: $(ls -l "$SV1/out")"
# a run without a lifecycle record whose save fails (the directory of the saved copies cannot be written) is not verified: verify fails and marks nothing (no
# RUN/verified, no saved copy, no verified mark in the registry); it exited 0 with a warning and marked the run verified with no copy to apply from
unmarked() { jq -c --arg r "$1" 'if .run == $r then del(.lifecycle) else . end' "$T/s/local-runs.jsonl" > "$T/reg.new" && chmod 600 "$T/reg.new" && mv "$T/reg.new" "$T/s/local-runs.jsonl"; }
RBS=$(RBX='mv "$T/s/attempts/${r##*/}" "$T/rbs-attempt"; unmarked "$r"; chmod 500 "$T/s/runs"' rbrun rbsave); chmod 700 "$T/s/runs"
nomark() { [ ! -e "$1/verified" ] && [ ! -e "$T/s/runs/${1##*/}" ] && [ "$(jq -r --arg r "$1" 'select(.run == $r) | has("verified")' "$T/s/local-runs.jsonl")" = false ]; }
chmod 500 "$T/s/runs"; out=$("$ROOT/bin/qargi" local verify "$RBS" 2>&1); rc=$?; chmod 700 "$T/s/runs"
{ [ -n "$RBS" ] && [ $rc = 1 ] && grep -q "could not save a copy of $RBS" <<<"$out" && grep -q 'this verify marked nothing verified' <<<"$out" && ! grep -q '^refs unchanged' <<<"$out" && nomark "$RBS"; } \
  && ok "a verify of a run without a lifecycle record whose save fails fails, with nothing marked verified" || no "save failure: rc=$rc $out; first verify: $(cat "$T/vout")"
out=$("$ROOT/bin/qargi" local verify "$RBS" 2>&1); rc=$?
{ [ $rc = 0 ] && [ -f "$RBS/verified" ] && cmp -s "$RBS/verified" "$T/s/runs/${RBS##*/}/verified" && [ "$(jq -r --arg r "$RBS" 'select(.run == $r) | has("verified")' "$T/s/local-runs.jsonl")" = true ]; } \
  && ok "and the next verify, whose save succeeds, marks it verified with the saved copy" || no "verify after the save failure: rc=$rc $out"
# the save publishes the new copy before it retires the previous one, and retires one that holds a read-only directory: OUT/patches of mode 0555 with a patch
# in it, which the copy keeps. A repeat verify of the unchanged output passes; its save could not remove the previous copy (rm stopped at the read-only
# directory, part of the copy removed already) and failed
SVS=$T/s/runs/${RBS##*/}
mkdir -p "$RBS/out/patches"; echo patch > "$RBS/out/patches/0001-x.patch"; chmod 555 "$RBS/out/patches"
runs0=$(ls -A "$T/s/runs")   # the saved copies and nothing aside, as after each verify below
out=$("$ROOT/bin/qargi" local verify "$RBS" 2>&1); rc=$?; out2=$("$ROOT/bin/qargi" local verify "$RBS" 2>&1); rc2=$?
{ [ $rc = 0 ] && [ $rc2 = 0 ] && [ "$(cat "$SVS/out/patches/0001-x.patch" 2>/dev/null)" = patch ] && [ "$(stat -c %a "$SVS/out/patches")" = 555 ] \
  && [ "$(ls -A "$T/s/runs")" = "$runs0" ]; } \
  && ok "a repeat verify of a run whose OUT holds a read-only directory saves again, retiring the previous copy whole" || no "repeat verify, read-only OUT/patches: rc=$rc/$rc2 $out2"
# the same on a file system that cannot exchange two directories (the hook says so for the exchange): the previous copy is renamed aside, the new one into
# place, and the previous one removed, nothing left aside
cat > "$T/save-fail.sh" <<'S'
python3() {
  if [ "${FUNCNAME[1]:-}" = dir_exchange ] && [ -n "${SAVE_NOX:-}" ]; then return 3; fi
  if [ "${FUNCNAME[1]:-}" = dir_exchange ] && [ -n "${SAVE_FAIL:-}" ]; then return 1; fi
  command python3 "$@"
}
mv() {
  if [ "${FUNCNAME[1]:-}" = save_run ] && [ -n "${SAVE_FAIL:-}" ] && [[ ${3:-} == */.save.* ]]; then return 1; fi
  command mv "$@"
}
S
out=$(SAVE_NOX=1 BASH_ENV=$T/save-fail.sh "$ROOT/bin/qargi" local verify "$RBS" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(cat "$SVS/out/patches/0001-x.patch" 2>/dev/null)" = patch ] && [ "$(stat -c %a "$SVS/out/patches")" = 555 ] && cmp -s "$RBS/verified" "$SVS/verified" \
  && [ "$(ls -A "$T/s/runs")" = "$runs0" ]; } \
  && ok "with no exchange of directories, a repeat verify renames the previous copy aside, the new one into place, and removes the previous one" || no "repeat verify, no exchange: rc=$rc $out"
# a publication of the new copy that fails (the hook fails the exchange, or with no exchange the rename into place) leaves the previous saved copy byte for byte,
# RUN/verified and the verified mark in the registry as they were, and nothing aside; the previous copy was removed before the rename was tried
svtree() { (cd "$1" && find . -printf '%p %y %m %s %l\n' | LC_ALL=C sort && find . -type f -exec sha256sum {} + | LC_ALL=C sort); }
for nox in '' 1; do
  before=$(svtree "$SVS"); vmark=$(jq -r --arg r "$RBS" 'select(.run == $r) | .verified' "$T/s/local-runs.jsonl"); cp "$RBS/verified" "$T/verified.rbs"
  out=$(SAVE_NOX=$nox SAVE_FAIL=1 BASH_ENV=$T/save-fail.sh "$ROOT/bin/qargi" local verify "$RBS" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q "could not save a copy of $RBS" <<<"$out" && [ -n "$before" ] && [ "$(svtree "$SVS")" = "$before" ] && cmp -s "$T/verified.rbs" "$RBS/verified" \
    && [ "$(jq -r --arg r "$RBS" 'select(.run == $r) | .verified' "$T/s/local-runs.jsonl")" = "$vmark" ] \
    && [ "$(ls -A "$T/s/runs")" = "$runs0" ]; } \
    && ok "a save whose publication fails ($([ -n "$nox" ] && echo 'the rename, with no exchange' || echo 'the exchange')) leaves the previous saved copy byte for byte and writes no new verified mark" \
    || no "publication failure (nox '$nox'): rc=$rc $out; saved: $(ls -A "$SVS" 2>&1 | tr '\n' ' ')"
done
chmod -R u+w "$RBS/out/patches" "$SVS" 2>/dev/null
mv "$T/rbs-attempt" "$T/s/attempts/${RBS##*/}"
# its marker back, without the copy the unmarked verify saved (which the lifecycle did not make), to clean it
rm -rf "$T/s/runs/${RBS##*/}"; jq -c --arg r "$RBS" 'if .run == $r then .lifecycle = 1 else . end' "$T/s/local-runs.jsonl" > "$T/reg.new" && chmod 600 "$T/reg.new" && mv "$T/reg.new" "$T/s/local-runs.jsonl"
out=$("$ROOT/bin/qargi" local clean "$RBS" --discard 2>&1) || no "(teardown) clean $RBS: $out"
# the directory vanishes (a reboot that emptied a tmpfs): list and report say so and name the saved copy; clean keeps the work
TRB1=$(jq -r --arg r "$RB1" 'select(.run == $r) | .tmpdir' "$T/s/local-runs.jsonl"); rm -rf "$RB1" "$TRB1"
out=$("$ROOT/bin/qargi" local list); outs=$("$ROOT/bin/qargi" local list --scratch "$T/rb")
{ grep -q "^build .*rb1 .*$RB1  directory gone, saved copy $SV1 (qargi review apply --from-saved $ID1)" <<<"$out" && grep -q "$RB1  directory gone" <<<"$outs"; } \
  && ok "list (the registry's and --scratch) shows a vanished run as directory gone, with its saved copy" || no "list gone: $out / $outs"
out=$("$ROOT/bin/qargi" report 2>&1); grep -q "directory gone [1-9]" <<<"$out" && grep -q "review apply --from-saved $ID1" <<<"$out" && ok "report counts it as directory gone and names the saved copy" || no "report gone: $out"
out=$("$ROOT/bin/qargi" local clean "$RB1" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "never applied" <<<"$out" && grep -q "from-saved $ID1" <<<"$out" && [ -d "$SV1" ] && grep -q "$RB1" "$T/s/local-runs.jsonl" \
  && ok "clean of a vanished run whose saved work was never applied keeps the record and the copy, and says how to apply it" || no "clean gone, unapplied (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$RB1" --discard 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "cleaned $RB1 (directory gone) and its saved copy" <<<"$out" && [ ! -e "$SV1" ] && [ -n "$(jq -r --arg r "$RB1" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ] \
  && [ "$(stat -c %a "$T/s/local-runs.jsonl")" = 600 ] && ! grep -q "$RB1" <<<"$("$ROOT/bin/qargi" local list)"; } \
  && ok "clean --discard of a vanished run removes its copy and keeps a cleaned registry entry (mode 600)" || no "discard gone (rc=$rc): $out"
"$ROOT/bin/qargi" local clean "$RB1" --discard >/dev/null 2>&1 && ok "repeated cleanup is idempotent" || no "repeated cleanup refused"
# a clean of a run whose directory is gone keeps the side files of its saved copy (<state>/runs/RUN-ID/out) like those of a live OUT: a proposed diff may be left nowhere else
rbgone() { # slug OUT-COMMAND -> a run whose work is applied and merged, with what the command put in OUT in the saved copy, and no directory (the saved copy is all that is left of it)
  local r id tr a
  r=$(RBX=$2 rbrun "$1"); id=${r##*/}
  [ -n "$r" ] && [ -f "$T/s/runs/$id/out/manifest.json" ] || return 1
  a=$($LC -C "$T/r7" commit-tree -p main -m "applied $1" "$(git -C "$T/r7" rev-parse 'main^{tree}')"); git -C "$T/r7" update-ref "refs/heads/feature/$1" "$a"
  record_applied "$r" "agent/$1" "$a"; printf 'agent/%s %s now\n' "$1" "$a" > "$T/s/runs/$id/applied"
  tr=$(jq -r --arg r "$r" 'select(.run == $r) | .tmpdir' "$T/s/local-runs.jsonl"); rm -rf "$r" "$tr"
  echo "$r"
}
RB6=$(rbgone rb6 'echo "proposed only in the saved copy" > "$r/out/proposed-saved.diff"; mkdir -p "$r/out/notes"; echo n > "$r/out/notes/n.txt"'); ID6=${RB6##*/}; SV6=$T/s/runs/$ID6; RB6K=$T/s/runs-kept/$ID6
[ -n "$RB6" ] && [ ! -e "$RB6" ] && [ -f "$SV6/out/proposed-saved.diff" ] && ok "(fixture: a merged run with no directory whose saved copy holds a proposed diff)" || no "fixture rb6: $RB6 $(ls -A "$SV6/out" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$RB6" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$SV6" ] && [ "$(cat "$RB6K/proposed-saved.diff")" = "proposed only in the saved copy" ] && [ "$(cat "$RB6K/notes/n.txt")" = n ] \
  && grep -qxF "kept proposed-saved.diff: copied to $RB6K/proposed-saved.diff" <<<"$out" && grep -qxF "kept notes/n.txt: copied to $RB6K/notes/n.txt" <<<"$out" \
  && [ "$(grep -c '^kept ' <<<"$out")" = 2 ] && grep -qxF "delete $RB6K when you no longer need these files (qargi never removes it)" <<<"$out" && grep -q "^cleaned $RB6 (directory gone) and its saved copy" <<<"$out" \
  && [ ! -e "$RB6K/manifest.json" ] && [ ! -e "$RB6K/report.md" ] && [ ! -e "$RB6K/link-out" ] && [ -n "$(jq -r --arg r "$RB6" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ]; } \
  && ok "a plain clean of a vanished run copies the side files of its saved copy to runs-kept before the copy is removed (the standard set and links are not copied)" || no "clean gone keeps (rc=$rc): $out $(find "$RB6K" 2>&1)"
# the same rules as for a live OUT: a file over 64 MiB in the saved copy refuses a plain clean (nothing removed, the record and the copy stay) and --discard warns and drops it
RB7=$(rbgone rb7 'echo small > "$r/out/a-small.txt"; truncate -s 65M "$r/out/b-huge.bin"'); ID7=${RB7##*/}; SV7=$T/s/runs/$ID7; RB7K=$T/s/runs-kept/$ID7
[ -n "$RB7" ] && [ -f "$SV7/out/b-huge.bin" ] && ok "(fixture: a merged run with no directory whose saved copy holds a file over 64 MiB)" || no "fixture rb7: $RB7 $(ls -A "$SV7/out" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$RB7" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$SV7" ] && [ -f "$SV7/out/b-huge.bin" ] && [ ! -e "$RB7K" ] && [ -z "$(jq -r --arg r "$RB7" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ] \
  && grep -qF 'b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed.' <<<"$out"; } \
  && ok "a saved copy with a file over 64 MiB refuses a plain clean of the vanished run: nothing is removed, nothing is copied" || no "clean gone, over the limit (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$RB7" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$SV7" ] && [ "$(cat "$RB7K/a-small.txt")" = small ] && [ ! -e "$RB7K/b-huge.bin" ] && grep -qF 'qargi: warning: not kept: b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps; it is dropped with ' <<<"$out" \
  && grep -q '^kept a-small.txt: copied to ' <<<"$out"; } \
  && ok "clean --discard of a vanished run keeps the small side file of its saved copy and drops the large one with a warning" || no "discard gone, over the limit (rc=$rc): $out"
# a plain clean of a run that is still there keeps the side files of every generation of its output that it deletes, not only those of the live OUT: the saved copy that
# verify made (<state>/runs/RUN-ID/out) goes with the run, and a file of the member's may be left only there (removed or cut short in OUT after verify, which does not
# refresh the saved copy)
rvlive() { # slug OUT-COMMAND -> a read-only run under $T/rb whose OUT holds a report and what the command puts in it, and a passing verify (which saves them)
  local o r
  o=$(prepared "$ROOT/bin/qargi" local prepare --repo "$T/r" --base main --slug "$1" --scratch "$T/rb" --role review 2>/dev/null) || return 1
  r=$(sed -n '1,/^$/s/^RUN=//p' <<<"$o"); echo r > "$r/out/report.md"
  [ -z "${2:-}" ] || eval "$2"
  "$ROOT/bin/qargi" local verify "$r" >/dev/null 2>&1 || return 1
  echo "$r"
}
G1=$(rvlive g1 'echo precious > "$r/out/proposed.diff"; mkdir "$r/out/notes"; echo n > "$r/out/notes/n.txt"'); G1K=$T/s/runs-kept/${G1##*/}; G1S=$T/s/runs/${G1##*/}
rm -f "$G1/out/proposed.diff"
[ -n "$G1" ] && [ -f "$G1S/out/proposed.diff" ] && [ ! -e "$G1/out/proposed.diff" ] && ok "(fixture: a live run whose saved copy alone holds a proposed diff)" || no "fixture g1: $G1 $(ls -A "$G1S/out" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$G1" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G1" ] && [ ! -e "$G1S" ] && [ "$(cat "$G1K/proposed.diff")" = precious ] && [ "$(cat "$G1K/notes/n.txt")" = n ] \
  && grep -qxF "kept proposed.diff (saved copy): copied to $G1K/proposed.diff" <<<"$out" && grep -qxF "kept notes/n.txt: copied to $G1K/notes/n.txt" <<<"$out" \
  && [ "$(grep -c '^kept ' <<<"$out")" = 2 ] && [ "$(find "$G1K" -type f | wc -l)" = 2 ]; } \
  && ok "a plain clean of a live run keeps a side file that only its saved copy holds (and keeps one copy of a file both hold)" || no "saved-only side file (rc=$rc): $out $(find "$G1K" 2>&1)"
# the same name with other bytes in the live OUT and in the saved copy: both are kept, under distinct names, and neither tree is copied over the other
G2=$(rvlive g2 'echo original > "$r/out/proposed.diff"'); G2K=$T/s/runs-kept/${G2##*/}
echo changed > "$G2/out/proposed.diff"
out=$("$ROOT/bin/qargi" local clean "$G2" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G2" ] && [ "$(cat "$G2K/proposed.diff")" = changed ] && [ "$(cat "$G2K/proposed.diff.saved")" = original ] && [ "$(find "$G2K" -type f | wc -l)" = 2 ] \
  && grep -qxF "kept proposed.diff: copied to $G2K/proposed.diff" <<<"$out" && grep -qxF "kept proposed.diff (saved copy): copied to $G2K/proposed.diff.saved" <<<"$out"; } \
  && ok "a name with other bytes in OUT and in the saved copy is kept twice, the live bytes under the name and the saved bytes under a generation suffix" || no "conflicting bytes (rc=$rc): $out $(find "$G2K" -type f 2>&1)"
# a file that was cut short in OUT is no reason to lose what the saved copy holds
G3=$(rvlive g3 'echo original > "$r/out/proposed.diff"'); G3K=$T/s/runs-kept/${G3##*/}
: > "$G3/out/proposed.diff"
out=$("$ROOT/bin/qargi" local clean "$G3" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G3" ] && [ -f "$G3K/proposed.diff" ] && [ ! -s "$G3K/proposed.diff" ] && [ "$(cat "$G3K/proposed.diff.saved")" = original ]; } \
  && ok "a side file emptied in OUT after verify is kept as it is and the saved bytes are kept beside it" || no "truncated live file (rc=$rc): $out $(find "$G3K" -type f 2>&1)"
# the limit and the refusals are those of the live OUT: a file over 64 MiB that only the saved copy holds refuses a plain clean with nothing removed, and --discard warns and drops it
G4=$(rvlive g4 'echo small > "$r/out/a-small.txt"; truncate -s 65M "$r/out/b-huge.bin"'); G4K=$T/s/runs-kept/${G4##*/}; G4S=$T/s/runs/${G4##*/}
rm -f "$G4/out/b-huge.bin"
out=$("$ROOT/bin/qargi" local clean "$G4" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$G4" ] && [ -f "$G4S/out/b-huge.bin" ] && [ -f "$G4/out/a-small.txt" ] && [ ! -e "$G4K" ] && [ -z "$(jq -r --arg r "$G4" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ] \
  && grep -qF 'b-huge.bin (saved copy) is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed.' <<<"$out" && [ ! -e "$T/s/attempts/${G4##*/}.clean.json" ]; } \
  && ok "a file over 64 MiB that only the saved copy holds refuses a plain clean: nothing is copied, no cleanup is recorded and nothing is removed" || no "oversized saved-only file (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$G4" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G4" ] && [ "$(cat "$G4K/a-small.txt")" = small ] && [ ! -e "$G4K/b-huge.bin" ] && grep -qF 'qargi: warning: not kept: b-huge.bin (saved copy) is 68157440 bytes, over the 64 MiB that clean keeps; it is dropped with ' <<<"$out"; } \
  && ok "clean --discard keeps the small file and drops the large one of the saved copy with a warning" || no "oversized saved-only file, discard (rc=$rc): $out"
# the name for the second copy of a name with other bytes (NAME.LABEL) is never one that is a file of the output: a plain clean stops, naming it, and nothing is copied over
# another file; --discard warns, keeps the others and drops that copy with the run
G9=$(rvlive g9 'echo one > "$r/out/x"; echo two > "$r/out/x.saved"'); G9K=$T/s/runs-kept/${G9##*/}
echo three > "$G9/out/x"
out=$("$ROOT/bin/qargi" local clean "$G9" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$G9" ] && [ ! -e "$G9K" ] && grep -qF 'x (saved copy) has other bytes than the copy of the same name kept first, and x.saved, the name for a second copy, is a file of its own: nothing was removed.' <<<"$out"; } \
  && ok "a second copy whose name is a file of the output stops a plain clean instead of being written over it" || no "name collision (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$G9" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G9" ] && [ "$(cat "$G9K/x")" = three ] && [ "$(cat "$G9K/x.saved")" = two ] && grep -qF 'qargi: warning: not kept: x (saved copy) has other bytes' <<<"$out"; } \
  && ok "and --discard keeps the files that have their names and drops the one that has none, with a warning" || no "name collision, discard (rc=$rc): $out"
# a clean that stopped after it committed its cleanup intent and before it staged the run is finished by the next clean, which keeps what OUT holds now by the same rules
# (the files and the limit) unless the intent shows that exactly that was kept; a plain clean is never finished as a discard (--discard on its resume is refused), and one
# begun as a discard drops what it cannot keep only when the resume says --discard too
intent() { # RUN [DISCARD] -> commits the cleanup intent of RUN under the lifecycle lock and stops there (what a clean killed right after the intent leaves)
  python3 -I - "$ROOT/lib" "$1" "${2:-}" <<'PY'
import fcntl, os, sys
sys.path.insert(0, sys.argv[1])
import attempts
store = attempts.Store(sys.argv[2])
fd = store.open_lock()
os.dup2(fd, 7)
fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
store.clean_begin(discard=bool(sys.argv[3]))
PY
}
G5=$(rvlive g5 ''); G5K=$T/s/runs-kept/${G5##*/}
intent "$G5" && [ -f "$T/s/attempts/${G5##*/}.clean.json" ] && echo late > "$G5/out/proposed-late.diff"
out=$("$ROOT/bin/qargi" local clean "$G5" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G5" ] && [ "$(cat "$G5K/proposed-late.diff")" = late ] && grep -qxF "kept proposed-late.diff: copied to $G5K/proposed-late.diff" <<<"$out" && grep -q '^finished interrupted cleanup of ' <<<"$out"; } \
  && ok "a clean that resumes a recorded cleanup keeps a file that was added to OUT since" || no "resumed clean, added file (rc=$rc): $out"
G6=$(rvlive g6 ''); G6K=$T/s/runs-kept/${G6##*/}
intent "$G6"; echo small > "$G6/out/a-small.txt"; truncate -s 65M "$G6/out/b-huge.bin"
out=$("$ROOT/bin/qargi" local clean "$G6" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$G6" ] && [ -f "$G6/out/b-huge.bin" ] && [ -f "$T/s/attempts/${G6##*/}.clean.json" ] && [ ! -e "$G6K" ] && grep -qF 'b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed.' <<<"$out"; } \
  && ok "a resumed plain clean refuses a file that grew over 64 MiB since the intent: nothing is copied, the run and the recorded cleanup stay" || no "resumed clean, oversized file (rc=$rc): $out"
rm -f "$G6/out/b-huge.bin"
out=$("$ROOT/bin/qargi" local clean "$G6" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G6" ] && [ "$(cat "$G6K/a-small.txt")" = small ] && [ ! -e "$T/s/attempts/${G6##*/}.clean.json" ]; } \
  && ok "and the resumed clean after the file is moved out finishes and keeps the others" || no "resumed clean after the fix (rc=$rc): $out"
G7=$(rvlive g7 '')
intent "$G7"; truncate -s 65M "$G7/out/b-huge.bin"
out=$("$ROOT/bin/qargi" local clean "$G7" --discard 2>&1); rc=$?
{ [ "$rc" = 1 ] && [ -d "$G7" ] && [ -f "$G7/out/b-huge.bin" ] && grep -qF "qargi: refused [clean-plain-resume-discard] the cleanup of $G7 began as a plain clean" <<<"$out" \
  && grep -q '^qargi-refusal/1 {"code":"clean-plain-resume-discard","exit":1,"verb":"local clean",' <<<"$out" && [ -f "$T/s/attempts/${G7##*/}.clean.json" ]; } \
  && ok "a cleanup recorded by a plain clean is not finished as a discard: --discard on the resume is refused ([clean-plain-resume-discard]), naming the plain clean" || no "resumed plain with --discard (rc=$rc): $out"
rm -f "$G7/out/b-huge.bin"; "$ROOT/bin/qargi" local clean "$G7" >/dev/null 2>&1
[ ! -e "$G7" ] && ok "and the plain clean finishes it once the file is moved out" || no "resumed plain after the fix: $G7 is still there"
G8=$(rvlive g8 ''); G8K=$T/s/runs-kept/${G8##*/}
intent "$G8" 1; echo small > "$G8/out/a-small.txt"; truncate -s 65M "$G8/out/b-huge.bin"
out=$("$ROOT/bin/qargi" local clean "$G8" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$G8" ] && [ -f "$G8/out/b-huge.bin" ] && [ -f "$T/s/attempts/${G8##*/}.clean.json" ] && grep -qF 'b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed.' <<<"$out"; } \
  && ok "a cleanup recorded as a discard is not finished as one by a plain clean: a file over 64 MiB added since refuses it, with the run and the record left" || no "resumed discard, plain (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$G8" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G8" ] && [ "$(cat "$G8K/a-small.txt")" = small ] && [ ! -e "$G8K/b-huge.bin" ] && grep -qF 'qargi: warning: not kept: b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps; it is dropped with ' <<<"$out"; } \
  && ok "and --discard finishes it: the large file is a warning and the small one is kept" || no "resumed discard (rc=$rc): $out"
# a cleanup recorded by a clean that stopped, whose record shows what was kept, is finished without keeping again: only a change to what the generations hold is kept anew
G10=$(rvlive g10 'echo precious > "$r/out/proposed.diff"'); G10K=$T/s/runs-kept/${G10##*/}
mkdir "$T/fakebin"; REALPY=$(command -v python3)
printf '#!/usr/bin/env bash\ncase "$*" in *"/lib attempts clean-stage "*) exit 1;; esac\nexec %s "$@"\n' "$REALPY" > "$T/fakebin/python3"; chmod +x "$T/fakebin/python3"
out=$(PATH="$T/fakebin:$PATH" "$ROOT/bin/qargi" local clean "$G10" 2>&1); rc=$?
rm -rf "$T/fakebin"
{ [ "$rc" = 3 ] && [ -d "$G10" ] && [ "$(cat "$G10K/proposed.diff")" = precious ] && grep -qxF "kept proposed.diff: copied to $G10K/proposed.diff" <<<"$out" && [ -f "$T/s/attempts/${G10##*/}.clean.json" ] \
  && [ "$(jq -r '.kept | keys | join(",")' "$T/s/attempts/${G10##*/}.clean.json")" = live,saved ] && [ "$(jq -r .discard "$T/s/attempts/${G10##*/}.clean.json")" = false ]; } \
  && ok "a clean that stops after its intent leaves the intent with the decision to discard (false) and a digest of what it kept of each generation" || no "stopped clean (rc=$rc): $out $(cat "$T/s/attempts/${G10##*/}.clean.json" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$G10" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$G10" ] && grep -q '^finished interrupted cleanup of ' <<<"$out" && ! grep -q '^kept ' <<<"$out" && [ "$(cat "$G10K/proposed.diff")" = precious ]; } \
  && ok "and the clean that resumes it keeps nothing again: the record shows these contents were kept" || no "resumed clean, proved (rc=$rc): $out"
# a clean that keeps again (resumed, or run again after a refusal) never copies over a file runs-kept holds already: a file of other bytes there stays, and the copy takes the
# next free name (NAME.LABEL, NAME.LABEL.2, ...); one of the same bytes is kept already
stopped_clean() { # RUN [OPTION] -> a clean of RUN (plain, or with the option: --discard) that keeps its side files, records its intent and is stopped before it stages the run (exit 3)
  local rc=0
  mkdir "$T/fakebin" || return 1
  printf '#!/usr/bin/env bash\ncase "$*" in *"/lib attempts clean-stage "*) exit 1;; esac\nexec %s "$@"\n' "$(command -v python3)" > "$T/fakebin/python3"; chmod +x "$T/fakebin/python3"
  PATH="$T/fakebin:$PATH" "$ROOT/bin/qargi" local clean "$@" >/dev/null 2>&1 || rc=$?
  rm -rf "$T/fakebin"
  [ "$rc" = 3 ] && [ -f "$T/s/attempts/${1##*/}.clean.json" ]
}
R1=$(rvlive r1 'echo saved-bytes > "$r/out/proposed.diff"'); R1K=$T/s/runs-kept/${R1##*/}
echo live-edit > "$R1/out/proposed.diff"
stopped_clean "$R1" && [ "$(cat "$R1K/proposed.diff")" = live-edit ] && [ "$(cat "$R1K/proposed.diff.saved")" = saved-bytes ] \
  && ok "(fixture: a stopped clean kept the live bytes under the name and the saved bytes as proposed.diff.saved)" || no "fixture r1: $(grep -r . "$R1K" 2>&1)"
rm -f "$R1/out/proposed.diff"
out=$("$ROOT/bin/qargi" local clean "$R1" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$R1" ] && [ "$(cat "$R1K/proposed.diff")" = live-edit ] && [ "$(cat "$R1K/proposed.diff.saved")" = saved-bytes ] && [ "$(find "$R1K" -type f | wc -l)" = 2 ] \
  && grep -qxF "kept proposed.diff (saved copy): already in $R1K/proposed.diff.saved" <<<"$out"; } \
  && ok "a resumed clean whose live file is gone keeps the live bytes a stopped clean kept: the saved bytes are not copied over them" || no "re-keep over a kept file, live removed (rc=$rc): $out $(grep -r . "$R1K" 2>&1)"
R1T=$(rvlive r1t 'echo saved-bytes > "$r/out/proposed.diff"'); R1TK=$T/s/runs-kept/${R1T##*/}
echo live-edit > "$R1T/out/proposed.diff"
stopped_clean "$R1T"; echo cut > "$R1T/out/proposed.diff"
out=$("$ROOT/bin/qargi" local clean "$R1T" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$R1T" ] && [ "$(cat "$R1TK/proposed.diff")" = live-edit ] && [ "$(cat "$R1TK/proposed.diff.saved")" = saved-bytes ] && [ "$(cat "$R1TK/proposed.diff.live")" = cut ] \
  && grep -qxF "kept proposed.diff: copied to $R1TK/proposed.diff.live" <<<"$out"; } \
  && ok "a resumed clean whose live file was cut short keeps the new bytes under a free name and the earlier live and saved bytes as they were" || no "re-keep over a kept file, live cut (rc=$rc): $out $(grep -r . "$R1TK" 2>&1)"
R2=$(rvlive r2 'echo p > "$r/out/proposed.diff"'); R2K=$T/s/runs-kept/${R2##*/}
stopped_clean "$R2"; echo lead-notes >> "$R2K/proposed.diff"; echo new > "$R2/out/new.txt"; echo lead-2 > "$R2K/proposed.diff.live"
out=$("$ROOT/bin/qargi" local clean "$R2" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$R2" ] && [ "$(cat "$R2K/proposed.diff")" = "$(printf 'p\nlead-notes')" ] && [ "$(cat "$R2K/proposed.diff.live")" = lead-2 ] \
  && [ "$(cat "$R2K/proposed.diff.live.2")" = p ] && [ "$(cat "$R2K/new.txt")" = new ] && grep -qxF "kept proposed.diff: copied to $R2K/proposed.diff.live.2" <<<"$out"; } \
  && ok "a resumed clean never copies over a kept file the lead changed: the copy takes the next free name" || no "re-keep over the lead's edit (rc=$rc): $out $(grep -r . "$R2K" 2>&1)"
# the refusals of the resume of a cleanup begun as a plain clean do not offer --discard, which that resume refuses; those of one begun as a discard still do
R3=$(rvlive r3 ''); intent "$R3"; truncate -s 65M "$R3/out/huge.bin"
out=$("$ROOT/bin/qargi" local clean "$R3" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$R3" ] && grep -qF 'huge.bin is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed. Move it out of OUT (or delete it), then clean again' <<<"$out" && ! grep -qF -- '--discard' <<<"$out"; } \
  && ok "the refusal of a resumed plain clean does not offer --discard" || no "plain resume refusal offers --discard (rc=$rc): $out"
rm -f "$R3/out/huge.bin"; "$ROOT/bin/qargi" local clean "$R3" >/dev/null 2>&1
R3D=$(rvlive r3d ''); intent "$R3D" 1; truncate -s 65M "$R3D/out/huge.bin"
out=$("$ROOT/bin/qargi" local clean "$R3D" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$R3D" ] && grep -qF "then clean again (qargi local clean $R3D --discard drops it with the run)" <<<"$out"; } \
  && ok "and that of a resumed discard, which --discard finishes, still offers it, as the command with the run's path" || no "discard resume refusal (rc=$rc): $out"
rm -f "$R3D/out/huge.bin"; "$ROOT/bin/qargi" local clean "$R3D" >/dev/null 2>&1
# a clean stopped after it began to delete the saved copy and the retained copies (phase deleting) leaves their tombstones: the next clean inventories them before it
# removes them, so a file that only the saved copy holds and that the stopped clean did not record as kept is kept, not deleted unseen
lc_py() { # RUN STEP... -> runs the lifecycle steps under the run's lock, as a clean that is then killed leaves them (begin, stage, work, deleting, save-stage REL TEXT)
  python3 -I - "$ROOT/lib" "$@" <<'PY'
import fcntl, os, sys
sys.path.insert(0, sys.argv[1])
import attempts
store = attempts.Store(sys.argv[2])
fd = store.open_lock()
os.dup2(fd, 7)
fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
args = sys.argv[3:]
while args:
    step = args.pop(0)
    if step == "begin":
        store.clean_begin()
    elif step == "stage":
        store.clean_stage()
    elif step == "work":
        store.clean_work()
    elif step == "deleting":
        row = store.clean_pending()
        row["phase"] = "deleting"
        store._clean_commit(row)
    elif step == "save-stage":   # a save of verify cut off while it copied: the owned staging holds part of OUT
        rel, text = args.pop(0), args.pop(0)
        stage = store.stage_product()
        os.mkdir(stage + "/out", 0o700)
        with open(stage + "/out/" + rel, "w") as f:
            f.write(text)
PY
}
D1=$(rvlive d1 'echo saved-only > "$r/out/proposed.diff"'); D1K=$T/s/runs-kept/${D1##*/}; D1T=$T/s/runs/.clean.${D1##*/}
rm -f "$D1/out/proposed.diff"; lc_py "$D1" begin stage work deleting
{ [ ! -e "$D1" ] && [ "$(cat "$D1T/out/proposed.diff")" = saved-only ] && [ "$(jq -r .phase "$T/s/attempts/${D1##*/}.clean.json")" = deleting ]; } \
  && ok "(fixture: a cleanup stopped in phase deleting, RUN gone, the saved copy's tombstone holding a file no clean kept)" || no "fixture d1: $(ls -A "$T/s/runs" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$D1" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(cat "$D1K/proposed.diff")" = saved-only ] && grep -q '^kept proposed.diff.*: copied to ' <<<"$out" && grep -q '^finished interrupted cleanup of ' <<<"$out" \
  && [ ! -e "$D1T" ] && [ ! -e "$T/s/attempts/${D1##*/}.clean.json" ]; } \
  && ok "a clean that resumes a cleanup stopped while it deleted keeps what the tombstones still hold before it removes them" || no "resume in phase deleting (rc=$rc): $out $(find "$D1K" 2>&1)"
# a save of verify cut off while it copied leaves the owned save.stage of the state: clean inventories its out/ before the recovery of the staging removes it
S1=$(rvlive s1 ''); S1K=$T/s/runs-kept/${S1##*/}; S1S=$T/s/attempts/${S1##*/}/save.stage
lc_py "$S1" save-stage proposed-staged.diff staged-only
[ "$(cat "$S1S/out/proposed-staged.diff")" = staged-only ] && ok "(fixture: an owned save.stage holding a file nothing else holds)" || no "fixture s1: $(ls -A "$T/s/attempts/${S1##*/}" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$S1" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$S1" ] && [ "$(cat "$S1K/proposed-staged.diff")" = staged-only ] \
  && grep -qxF "kept proposed-staged.diff (copy of an interrupted save): copied to $S1K/proposed-staged.diff" <<<"$out"; } \
  && ok "a clean keeps a file that only the staging of an interrupted save holds, before that staging is removed" || no "staged save (rc=$rc): $out $(find "$S1K" 2>&1)"
# the same staging with a file over 64 MiB refuses a plain clean with nothing removed, the staging included
S2=$(rvlive s2 ''); S2S=$T/s/attempts/${S2##*/}/save.stage
lc_py "$S2" save-stage x x && truncate -s 65M "$S2S/out/huge.bin"
out=$("$ROOT/bin/qargi" local clean "$S2" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$S2" ] && [ -f "$S2S/out/huge.bin" ] && grep -qF 'huge.bin (copy of an interrupted save) is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed.' <<<"$out"; } \
  && ok "a file over 64 MiB in the staging of an interrupted save refuses a plain clean, and the staging stays" || no "staged save, over the limit (rc=$rc): $out"
"$ROOT/bin/qargi" local clean "$S2" --discard >/dev/null 2>&1
# a resume whose generations are as the intent recorded them still checks runs-kept: a kept file that was edited or removed there since is kept again (under the next free
# name when the name holds other bytes, never over them), before the original bytes are deleted
F1=$(rvlive f1 'echo precious > "$r/out/proposed.diff"'); F1K=$T/s/runs-kept/${F1##*/}
stopped_clean "$F1" && [ "$(jq -c '.kept_files' "$T/s/attempts/${F1##*/}.clean.json")" = "[[\"proposed.diff\",\"$(printf 'precious\n' | sha256sum | cut -d' ' -f1)\"]]" ] \
  && ok "a stopped clean records in its intent the names below runs-kept that hold what it kept, with their sha256" || no "kept_files of the intent: $(cat "$T/s/attempts/${F1##*/}.clean.json" 2>&1)"
echo lead-edit > "$F1K/proposed.diff"
out=$("$ROOT/bin/qargi" local clean "$F1" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$F1" ] && [ "$(cat "$F1K/proposed.diff")" = lead-edit ] && [ "$(cat "$F1K/proposed.diff.live")" = precious ] \
  && grep -qxF "kept proposed.diff: copied to $F1K/proposed.diff.live" <<<"$out" && grep -q '^finished interrupted cleanup of ' <<<"$out"; } \
  && ok "a resume whose generations are unchanged keeps again a kept file the lead edited since, under the next free name, and leaves the edit" || no "resume, kept file edited (rc=$rc): $out $(grep -r . "$F1K" 2>&1)"
F2=$(rvlive f2 'echo precious > "$r/out/proposed.diff"'); F2K=$T/s/runs-kept/${F2##*/}
stopped_clean "$F2"; rm -f "$F2K/proposed.diff"
out=$("$ROOT/bin/qargi" local clean "$F2" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$F2" ] && [ "$(cat "$F2K/proposed.diff")" = precious ] && grep -qxF "kept proposed.diff: copied to $F2K/proposed.diff" <<<"$out"; } \
  && ok "and keeps again under its name a kept file that was removed since" || no "resume, kept file removed (rc=$rc): $out $(grep -r . "$F2K" 2>&1)"
# a cleanup begun as a discard that dropped a file over 64 MiB: when a kept file is missing and the generations are as the discard saw them, a plain resume keeps it again
# as the discard decided (the large file is dropped with a warning), never refusing what the discard already decided on
F3=$(rvlive f3 'echo small > "$r/out/a-small.txt"; truncate -s 65M "$r/out/b-huge.bin"'); F3K=$T/s/runs-kept/${F3##*/}
stopped_clean "$F3" --discard && rm -f "$F3K/a-small.txt"
out=$("$ROOT/bin/qargi" local clean "$F3" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$F3" ] && [ "$(cat "$F3K/a-small.txt")" = small ] && [ ! -e "$F3K/b-huge.bin" ] && grep -qF 'qargi: warning: not kept: b-huge.bin' <<<"$out"; } \
  && ok "a plain resume of a discard whose generations are unchanged keeps again a missing kept file by the discard's decision" || no "resume of a discard, kept file removed (rc=$rc): $out"
# a name jq cannot carry as it is: a byte that is not UTF-8 (note-\xff) and the character U+FFFD (note-\xef\xbf\xbd) are one string to jq, so the intent records no names
# (null) rather than one name twice, and a resume after one kept copy was removed keeps both again instead of checking the other name twice
NFF=note-$'\xff'; NFD=note-$'\xef\xbf\xbd'
F4=$(rvlive f4 'printf same > "$r/out/$NFF"; printf same > "$r/out/$NFD"'); F4K=$T/s/runs-kept/${F4##*/}
{ stopped_clean "$F4" && [ "$(cat "$F4K/$NFF")" = same ] && [ "$(cat "$F4K/$NFD")" = same ] && [ "$(jq -c '.kept_files' "$T/s/attempts/${F4##*/}.clean.json")" = null ]; } \
  && ok "a stopped clean whose kept names do not come back from jq byte for byte records no names (kept_files null)" || no "kept_files of names jq cannot carry: $(cat "$T/s/attempts/${F4##*/}.clean.json" 2>&1)"
rm -f "$F4K/$NFF"
out=$("$ROOT/bin/qargi" local clean "$F4" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$F4" ] && [ "$(cat "$F4K/$NFF")" = same ] && [ "$(cat "$F4K/$NFD")" = same ] && grep -q '^finished interrupted cleanup of ' <<<"$out"; } \
  && ok "and a resume after the copy of the name that is not UTF-8 was removed keeps it again before the run is removed" || no "resume, name jq cannot carry (rc=$rc): $out $(ls "$F4K" 2>&1)"
# a plain resume of a discard drops again only what that discard dropped: a file it kept (in kept_files) whose copy is missing and cannot be made again (runs-kept/RUN-ID
# cannot be written) stops the clean with nothing removed, as a plain clean does; once the copy can be made it is kept again and the large file is dropped as decided
F5=$(rvlive f5 'echo small > "$r/out/a-small.txt"; truncate -s 65M "$r/out/b-huge.bin"'); F5K=$T/s/runs-kept/${F5##*/}
stopped_clean "$F5" --discard && rm -f "$F5K/a-small.txt" && chmod 500 "$F5K"
out=$("$ROOT/bin/qargi" local clean "$F5" 2>&1); rc=$?
chmod 700 "$F5K"
{ [ "$rc" != 0 ] && [ -d "$F5" ] && [ "$(cat "$F5/out/a-small.txt")" = small ] && [ -f "$F5/out/b-huge.bin" ] && [ -f "$T/s/attempts/${F5##*/}.clean.json" ] && [ ! -e "$F5K/a-small.txt" ] \
  && grep -qF "could not keep a-small.txt in $F5K" <<<"$out" && grep -qF 'nothing was removed' <<<"$out" && ! grep -q '^finished interrupted cleanup' <<<"$out" \
  && grep -qF "Make $F5K writable, then clean again, or clean again with --discard to drop it" <<<"$out" && ! grep -qF 'Remove a-small.txt from' <<<"$out"; } \
  && ok "a plain resume of a discard whose kept file cannot be copied again stops with nothing removed: the run, the file and the recorded cleanup stay" || no "resume of a discard, re-copy fails (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$F5" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$F5" ] && [ "$(cat "$F5K/a-small.txt")" = small ] && [ ! -e "$F5K/b-huge.bin" ] && grep -qF 'qargi: warning: not kept: b-huge.bin' <<<"$out" && grep -q '^finished interrupted cleanup of ' <<<"$out"; } \
  && ok "and with the copy possible again it keeps the file, drops the large one as the discard decided and finishes" || no "resume of a discard, re-copy possible (rc=$rc): $out"
# a discard whose record lists no kept names (kept_files null: names jq cannot carry) counts every file as kept: a plain resume whose generations are unchanged keeps them
# by the plain rules, so a file over 64 MiB stops it with nothing removed (it offers --discard, which drops the file on purpose) instead of being dropped unasked
F6=$(rvlive f6 'printf same > "$r/out/$NFF"; printf same > "$r/out/$NFD"; truncate -s 65M "$r/out/b-huge.bin"'); F6K=$T/s/runs-kept/${F6##*/}
{ stopped_clean "$F6" --discard && [ "$(jq -c '.kept_files' "$T/s/attempts/${F6##*/}.clean.json")" = null ]; } \
  && ok "(fixture: a discard stopped after it recorded no kept names and dropped a file over 64 MiB)" || no "fixture f6: $(cat "$T/s/attempts/${F6##*/}.clean.json" 2>&1)"
out=$("$ROOT/bin/qargi" local clean "$F6" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -d "$F6" ] && [ -f "$F6/out/b-huge.bin" ] && [ -f "$T/s/attempts/${F6##*/}.clean.json" ] && [ ! -e "$F6K/b-huge.bin" ] \
  && grep -qF 'b-huge.bin is 68157440 bytes, over the 64 MiB that clean keeps: nothing was removed.' <<<"$out" && grep -qF "(qargi local clean $F6 --discard drops it with the run)" <<<"$out" \
  && ! grep -qF 'qargi: warning: not kept: b-huge.bin' <<<"$out" && ! grep -q '^finished interrupted cleanup' <<<"$out"; } \
  && ok "a plain resume of a discard that recorded no kept names keeps by the plain rules: a file over 64 MiB stops it with nothing removed" || no "resume of a discard, no kept names, file over the limit (rc=$rc): $out"
out=$("$ROOT/bin/qargi" local clean "$F6" --discard 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$F6" ] && [ ! -e "$F6K/b-huge.bin" ] && grep -qF 'qargi: warning: not kept: b-huge.bin' <<<"$out" && grep -q '^finished interrupted cleanup of ' <<<"$out"; } \
  && ok "and a resume with --discard drops the large file on purpose and finishes" || no "discard resume, no kept names (rc=$rc): $out"
# a clean marks the registry's line cleaned and removes the saved copy: the run is not listed as gone afterwards
RB2=$(rbrun rb2); SV2=$T/s/runs/$(basename "$RB2")
"$ROOT/bin/qargi" local clean "$RB2" --discard >/dev/null 2>&1
{ [ ! -e "$RB2" ] && [ ! -e "$SV2" ] && [ -n "$(jq -r --arg r "$RB2" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ] && ! grep -q "$RB2" <<<"$("$ROOT/bin/qargi" local list)"; } \
  && ok "clean marks the run cleaned in the registry and removes its saved copy; list does not show it as gone" || no "clean marks: $(grep rb2 "$T/s/local-runs.jsonl")"
# clean --stale: vanished runs older than DAYS are cleaned too (they were left at 0 before), a saved copy that was never applied is kept
RB3=$(rbrun rb3); RB4=$(rbrun rb4); RB5=$(rbrun rb5); SV5=$T/s/runs/$(basename "$RB5")
rm -rf "$T/s/runs/$(basename "$RB3")"                                         # nothing saved of rb3
A5=$($LC -C "$T/r7" commit-tree -p main -m "applied rb5" "$(git -C "$T/r7" rev-parse 'main^{tree}')"); git -C "$T/r7" update-ref refs/heads/feature/rb5 "$A5"
record_applied "$RB5" agent/rb5 "$A5"
printf 'agent/rb5 %s now\n' "$A5" > "$SV5/applied"                            # applied (from the saved copy) and merged
old=$(date -u -d '20 days ago' +%Y-%m-%dT%H:%M:%SZ)
for r in "$RB3" "$RB4" "$RB5"; do jq -c --arg r "$r" --arg t "$old" 'if .run == $r then .started = $t else . end' "$T/s/local-runs.jsonl" > "$T/s/lr.new" && mv "$T/s/lr.new" "$T/s/local-runs.jsonl"; rm -rf "$r"; done
chmod 600 "$T/s/local-runs.jsonl"
out=$("$ROOT/bin/qargi" local clean --stale 7 --scratch "$T/rb" 2>&1); rcs=$?
{ [ $rcs = 0 ] && grep -q "^would drop the record of $RB3 (directory gone, 20d old)" <<<"$out" && grep -q "^would drop the record of $RB4 (directory gone, saved copy" <<<"$out" \
  && grep -q "^plan: 3 " <<<"$out" && grep -q "$RB3" "$T/s/local-runs.jsonl"; } && ok "clean --stale plans the vanished runs older than DAYS, and changes nothing" || no "stale gone plan (rc=$rcs): $out"
out=$("$ROOT/bin/qargi" local clean --stale 7 --scratch "$T/rb" --yes 2>&1); rcs=$?
{ [ $rcs = 1 ] && grep -q "kept $RB3: no current copy; retained lifecycle evidence" <<<"$out" && grep -q "cleaned $RB5 (directory gone) and its saved copy" <<<"$out" \
  && grep -q "kept $RB4: run has no completed authoritative apply record; work was never applied" <<<"$out" && grep -q '^cleaned 1 run(s), kept 2' <<<"$out" \
  && [ -n "$(jq -r --arg r "$RB5" 'select(.run == $r) | .cleaned // empty' "$T/s/local-runs.jsonl")" ] && grep -q "$RB3" "$T/s/local-runs.jsonl" && grep -q "$RB4" "$T/s/local-runs.jsonl"; } \
  && ok "stale cleanup keeps missing-current lifecycle evidence and unapplied work, and cleans only applied merged output" || no "stale gone --yes (rc=$rcs): $out"
rm -rf "$T/rb"
out=$("$ROOT/bin/qargi" local list --scratch "$T/rb" 2>&1); rcl=$?
[ $rcl = 0 ] && grep -q "$RB4  directory gone" <<<"$out" && ok "a scratch directory that is gone itself is still listed from the registry" || no "list of a gone scratch (rc=$rcl): $out"
"$ROOT/bin/qargi" local clean "$RB4" --discard >/dev/null 2>&1
fi

if part list; then
# clean --orphans: only owned fixtures, with $T as the default parent and $OS as the override.
# An old default-parent sentinel would be eligible if the override were ignored. Observe default
# entries only during override actions: earlier/later tests legitimately prepare and clean in $T.
OS=$T/shm-o; mkdir -p "$OS" "$T/os-scr"
DS=$T/qargi-run.OWNDEF; ADJ=$HERMETIC/adjacent
mkdir -p "$DS" "$ADJ/qargi-run.KEEPER"
printf 'default parent must survive\n' > "$DS/keep"
printf 'adjacent parent must survive\n' > "$ADJ/qargi-run.KEEPER/keep"
chmod 700 "$DS" "$ADJ/qargi-run.KEEPER"; chmod 600 "$DS/keep" "$ADJ/qargi-run.KEEPER/keep"
touch -d '10 days ago' "$DS/keep" "$DS" "$ADJ/qargi-run.KEEPER/keep" "$ADJ/qargi-run.KEEPER"
owned_snapshot() {
  find "$@" -printf '%p %y %m %T@ %l\n' | sort
  find "$@" -type f -print0 | sort -z | xargs -0 -r sha256sum
}
default_runs() {
  find "$T" -maxdepth 1 -name 'qargi-run.??????' -printf '%f %y %m %T@ %l\n' | sort
  owned_snapshot "$DS"
}
DEFAULT0=$(default_runs); ADJ0=$(owned_snapshot "$ADJ/qargi-run.KEEPER")
mkorph() { # NAME DAYS_OLD -> $OS/qargi-run.NAME, with a file in it, both that old
  mkdir -p "$OS/qargi-run.$1" && echo x > "$OS/qargi-run.$1/f" && touch -d "$2 days ago" "$OS/qargi-run.$1/f" "$OS/qargi-run.$1"
}
OL=$(QARGI_RUN_TMP=$OS "$ROOT/bin/qargi" local prepare --done true --repo "$T/r6" --base main --slug orlive --scratch "$T/os-scr" | sed -n '1,/^$/s/^RUN=//p')
OLT=$(cat "$OL/tmpdir")
case $OLT in "$OS"/qargi-run.??????) ;; *) no "prepare ignored the private parent: $OLT"; exit 1;; esac
touch -d "10 days ago" "$OLT"                                             # a live run's directory, old
OG=$(QARGI_RUN_TMP=$OS "$ROOT/bin/qargi" local prepare --done true --repo "$T/r6" --base main --slug orgone --scratch "$T/os-scr" | sed -n '1,/^$/s/^RUN=//p')
OGT=$(cat "$OG/tmpdir")
case $OGT in "$OS"/qargi-run.??????) ;; *) no "prepare ignored the private parent: $OGT"; exit 1;; esac
rm -rf "$OG"; touch -d "10 days ago" "$OGT"                                # its run directory is gone, the registry still names the temporary one
[ "$DEFAULT0" = "$(default_runs)" ] || { no "override prepare changed the default parent"; exit 1; }
mkorph AAAAAA 5; mkorph BBBBBB 3; mkorph NEWNEW 0; mkorph FRESHF 5; echo y > "$OS/qargi-run.FRESHF/g"; touch -d "5 days ago" "$OS/qargi-run.FRESHF"   # an old directory with a file that is new
mkdir -p "$T/victim" && echo v > "$T/victim/keep"; ln -s "$T/victim" "$OS/qargi-run.LINKED"; echo f > "$OS/qargi-run.AFILES"
OUTSIDE0=$(owned_snapshot "$T/victim")
orph() {
  local rc
  [ "$DEFAULT0" = "$(default_runs)" ] || { no "default parent changed before override clean"; return 1; }
  QARGI_RUN_TMP=$OS "$ROOT/bin/qargi" local clean --orphans "$@" 2>&1; rc=$?
  [ "$DEFAULT0" = "$(default_runs)" ] || { no "override clean changed the default parent"; return 1; }
  return "$rc"
}
# Refuse an unexpected plan immediately, before even a wrong/stale token can reach apply.
# Require the exact target and exact owned deletion set, excluding state-directory orphans too.
require_orphan_plan() { # OUTPUT OWNED_SUFFIX...
  local plan=$1 expected actual count; shift
  count=$#
  expected=$(printf "$OS/qargi-run.%s\n" "$@" | sort)
  actual=$(sed -n 's/^orphan \(.*\) ([0-9]*d old, .*$/\1/p' <<<"$plan" | sort)
  { [ "$actual" = "$expected" ] && [ "$(grep -c '^orphan ' <<<"$plan")" = "$count" ] \
    && grep -Fxq "plan: remove $count orphaned director(ies) under $OS (the ones marked orphan above); nothing changed" <<<"$plan" \
    && grep -Eq '^plan token: [0-9a-f]+ ' <<<"$plan"; } \
    || { no "unsafe or unexpected orphan plan; refusing cleanup: $plan"; exit 1; }
}
out=$(orph); rcs=$?
require_orphan_plan "$out" AAAAAA BBBBBB
tok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
{ [ $rcs = 0 ] && [ -n "$tok" ] && grep -q "^orphan $OS/qargi-run.AAAAAA (5d old, named by no registry)" <<<"$out" && grep -q "^orphan $OS/qargi-run.BBBBBB (3d old" <<<"$out" \
  && grep -q "^kept $OLT (10d old): named by the registry (its run directory $OL exists)" <<<"$out" && grep -q "^kept $OGT (10d old): named by the registry (the run directory $OG is gone)" <<<"$out" \
  && grep -q "^kept $OS/qargi-run.NEWNEW (0d old): named by no registry, but it or something in it changed within 2 day" <<<"$out" && grep -q "^kept $OS/qargi-run.FRESHF (5d old): named by no registry, but" <<<"$out" \
  && grep -q "^kept $OS/qargi-run.LINKED: not a directory" <<<"$out" && grep -q "^kept $OS/qargi-run.AFILES: not a directory" <<<"$out" && grep -q " 2 orphaned for more than 2 day" <<<"$out" \
  && ! grep -q "^orphan .*\(NEWNEW\|FRESHF\|LINKED\|AFILES\|$(basename "$OLT")\|$(basename "$OGT")\)" <<<"$out" \
  && [ -d "$OS/qargi-run.AAAAAA" ] && [ -d "$OS/qargi-run.BBBBBB" ] && [ -f "$T/victim/keep" ]; } \
  && ok "clean --orphans lists each directory with its age and whether the registry names it, prints a plan and a token, and removes nothing" || no "orphans plan (rc=$rcs): $out"
out=$(orph --approved "go"); rcs=$?
{ [ $rcs != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ -d "$OS/qargi-run.AAAAAA" ]; } && ok "--approved without the plan token removes nothing" || no "approved without plan (rc=$rcs): $out"
out=$(orph --plan 000000000000 --approved "go"); rcs=$?
{ [ $rcs != 0 ] && [ -d "$OS/qargi-run.AAAAAA" ] && [ -d "$OS/qargi-run.BBBBBB" ]; } && ok "a wrong token removes nothing" || no "wrong token (rc=$rcs): $out"
out=$(QARGI_NESTED=1 orph --approved "go"); rcs=$?
{ [ $rcs != 0 ] && grep -q "the plan changed or --plan is missing" <<<"$out" && [ -d "$OS/qargi-run.AAAAAA" ]; } && ok "QARGI_NESTED does not stand in for the token: --approved alone removes nothing" || no "nested, no token (rc=$rcs): $out"
out=$(QARGI_NESTED=1 orph --plan 000000000000 --approved "go"); rcs=$?
{ [ $rcs != 0 ] && [ -d "$OS/qargi-run.AAAAAA" ] && [ -d "$OS/qargi-run.BBBBBB" ]; } && ok "and a wrong token removes nothing under QARGI_NESTED either" || no "nested, wrong token (rc=$rcs): $out"
out=$(orph --days 4); tok4=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
require_orphan_plan "$out" AAAAAA
{ grep -q "^orphan $OS/qargi-run.AAAAAA" <<<"$out" && ! grep -q "^orphan $OS/qargi-run.BBBBBB" <<<"$out" && grep -q "^kept $OS/qargi-run.BBBBBB (3d old): named by no registry, but" <<<"$out" && [ "$tok4" != "$tok" ]; } \
  && ok "--days 4 lists only what is older than 4 days, with its own token" || no "days 4: $out"
out=$(orph --days 4 --plan "$tok" --approved "go"); rcs=$?
{ [ $rcs != 0 ] && [ -d "$OS/qargi-run.AAAAAA" ]; } && ok "the token of another plan is refused" || no "token of another plan (rc=$rcs): $out"
mkorph CCCCCC 9                                                                # a new orphan after the plan: the plan changed
current=$(orph); require_orphan_plan "$current" AAAAAA BBBBBB CCCCCC
out=$(orph --plan "$tok" --approved "go"); rcs=$?
{ [ $rcs != 0 ] && grep -q "the plan changed" <<<"$out" && [ -d "$OS/qargi-run.AAAAAA" ] && [ -d "$OS/qargi-run.CCCCCC" ]; } && ok "a directory that appeared since the plan changes it: nothing is removed" || no "plan changed (rc=$rcs): $out"
out=$(orph); tok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$out")
require_orphan_plan "$out" AAAAAA BBBBBB CCCCCC
# Controlled adjacent activity between plan and apply must neither invalidate the token nor
# change the default-parent observation. No shared host directory is observed or modified.
mkdir "$ADJ/qargi-run.NOISE1"; printf 'unrelated work\n' > "$ADJ/qargi-run.NOISE1/f"
adjacent_plan=$(orph); adjacent_tok=$(sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$adjacent_plan")
require_orphan_plan "$adjacent_plan" AAAAAA BBBBBB CCCCCC
{ [ "$adjacent_tok" = "$tok" ] && [ "$DEFAULT0" = "$(default_runs)" ]; } \
  && ok "an unrelated directory appearing in a controlled sibling leaves the plan and default parent unchanged" || { no "adjacent activity changed the plan"; exit 1; }
rm -rf "$ADJ/qargi-run.NOISE1"
out=$(orph --plan "$tok" --approved "the owner said go"); rcs=$?
{ [ $rcs = 0 ] && grep -q "^removed $OS/qargi-run.AAAAAA\$" <<<"$out" && grep -q "^removed $OS/qargi-run.BBBBBB\$" <<<"$out" && grep -q "^removed $OS/qargi-run.CCCCCC\$" <<<"$out" \
  && grep -q "removed 3 orphaned director" <<<"$out" && [ ! -e "$OS/qargi-run.AAAAAA" ] && [ ! -e "$OS/qargi-run.BBBBBB" ] && [ ! -e "$OS/qargi-run.CCCCCC" ]; } \
  && ok "with the token and the words, the orphans older than the limit are removed" || no "orphans apply (rc=$rcs): $out"
{ [ -d "$OLT" ] && [ -d "$OS/qargi-run.NEWNEW" ] && [ -d "$OS/qargi-run.FRESHF" ] && [ -L "$OS/qargi-run.LINKED" ] && [ -f "$T/victim/keep" ] && [ -f "$OS/qargi-run.AFILES" ] && [ -d "$OGT" ] && [ -d "$OL" ]; } \
  && ok "a live run's directory, a named one, a recent one, a link and a file are left alone" || no "orphans left alone: $(ls -A "$OS")"
jq -e 'select(.verb == "local:clean-orphans" and .approved == "the owner said go")' "$T/s/audit.log" >/dev/null 2>&1 && ok "the removal is in the audit log with the words" || no "audit: $(tail -2 "$T/s/audit.log" 2>&1)"
out=$(orph); grep -q "plan: nothing to remove" <<<"$out" && ok "and the next plan is empty" || no "second plan: $out"
for bad in "--orphans --scratch $T/os-scr" "--orphans $OL" "--orphans --discard" "--orphans --applied" "--orphans --stale 5" "--orphans --yes" "--orphans --days 0" "--orphans --days x" "--days 3" "--plan abc" "--approved go"; do
  # shellcheck disable=SC2086
  out=$(QARGI_RUN_TMP=$OS "$ROOT/bin/qargi" local clean $bad 2>&1); rcs=$?
  [ $rcs = 2 ] && [ -d "$OLT" ] && ok "clean $bad is a usage error" || no "clean $bad (rc=$rcs): $out"
done
{ [ "$DEFAULT0" = "$(default_runs)" ] && [ "$ADJ0" = "$(owned_snapshot "$ADJ/qargi-run.KEEPER")" ] && [ "$OUTSIDE0" = "$(owned_snapshot "$T/victim")" ]; } \
  && ok "override cleanup preserves default-parent entries and outside-parent sentinel contents and modes despite adjacent changes" || no "an owned outside-parent sentinel changed"
"$ROOT/bin/qargi" local clean "$OL" --discard >/dev/null 2>&1; rm -rf "$OS"
# --- the coordinator label (QARGI_ACTOR): prepare records it, list filters by it, verify --mine verifies the label's own runs
# The record is the lead's registry line (actor, feature), never a file of the run directory. A run prepared without a label has neither key.
git init -q -b main "$T/rc" && git -C "$T/rc" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
git -C "$T/rc" branch feature/alpha; git -C "$T/rc" branch feature/beta
jq --arg p "$T/rc" '.project="cproj" | .repo.path=$p | .repo.url="https://github.com/example/cproj"' "$T/c/projects/rproj.json" > "$T/c/projects/cproj.json"
LA1=lead-x:coord:alpha:1 LA2=lead-x:coord:alpha:2 LB1=lead-x:coord:beta:1 LC1=lead-x:coord:gamma:1
cprep() { # LABEL BASE SLUG -> the run directory (the label may be empty: a session with none)
  QARGI_ACTOR=$1 "$ROOT/bin/qargi" local prepare --done true --repo "$T/rc" --base "$2" --slug "$3" --scratch "$T" | sed -n '1,/^$/s/^RUN=//p'
}
rline() { jq -c --arg r "$1" 'select(.run == $r)' "$T/s/local-runs.jsonl"; }
A1=$(cprep "$LA1" feature/alpha coa1); A2=$(cprep "$LA2" feature/alpha coa2); B1=$(cprep "$LB1" feature/beta cob1); N1=$(cprep '' feature/alpha con1); M1=$(cprep '' main com1)
{ [ "$(rline "$A1" | jq -r '.actor')" = "$LA1" ] && [ "$(rline "$A1" | jq -r '.feature')" = alpha ] && [ "$(rline "$B1" | jq -r '.actor + " " + .feature')" = "$LB1 beta" ]; } \
  && ok "prepare under a label records the label and the feature in the lead's registry line" || no "labeled registry lines: $(rline "$A1") $(rline "$B1")"
{ [ -n "$N1" ] && [ -n "$M1" ] && ! rline "$N1" | jq -e 'has("actor") or has("feature")' >/dev/null && ! rline "$M1" | jq -e 'has("actor") or has("feature")' >/dev/null; } \
  && ok "a run prepared with no label (empty QARGI_ACTOR) has neither field" || no "unlabeled registry lines: $(rline "$N1") $(rline "$M1")"
n0=$(wc -l < "$T/s/local-runs.jsonl"); d0=$(find "$T" -maxdepth 1 -name 'qargi.*' | wc -l)
for bad in main develop feature/beta feature/alpha2; do
  out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local prepare --done true --repo "$T/rc" --base "$bad" --slug nope --scratch "$T" 2>&1); rcp=$?
  [ $rcp = 2 ] && grep -qF "refused under the coordinator label $LA1: a coordinator does not prepare a run on $bad" <<<"$out" && [ "$(wc -l < "$T/s/local-runs.jsonl")" = "$n0" ] && [ "$(find "$T" -maxdepth 1 -name 'qargi.*' | wc -l)" = "$d0" ] \
    && ok "prepare under a label refuses the base $bad, and makes no run" || no "prepare on $bad under a label (rc=$rcp): $out"
done
echo "$LB1" > "$A1/actor"; echo "$LB1" > "$A1/out/actor"
[ -z "$(grep -rlF "$LA1" "$A1" 2>/dev/null)" ] && ok "the run directory holds no copy of the label" || no "label in the run directory: $(grep -rlF "$LA1" "$A1")"
rmatch() { awk -v s="$1" '$2 == s' <<<"$2" | wc -l; }   # SLUG OUTPUT -> how many rows name the slug
lst() { "$ROOT/bin/qargi" local list "$@" 2>&1; }
slugs() { lst "$@" | awk 'NR > 1 && $2 ~ /^co[a-z][0-9]$/ {print $2}' | sort | paste -sd' '; }
out=$(lst); row=$(awk '$2 == "coa1"' <<<"$out"); rown=$(awk '$2 == "con1"' <<<"$out")
{ [[ $row == *"$A1  actor=$LA1 feature=alpha" ]] && [[ $rown == *"$N1" ]] && ! grep -q 'actor=' <<<"$rown"; } \
  && ok "list: a labeled run ends with actor= and feature=, an unlabeled run's row is as before" || no "list rows: $row | $rown"
{ [ "$(slugs --actor "$LA1")" = coa1 ] && [ "$(slugs --actor lead-x:coord:alpha:)" = "coa1 coa2" ] && [ "$(slugs --actor lead-x:coord:)" = "coa1 coa2 cob1" ] && [ "$(slugs --actor lead-x:)" = "coa1 coa2 cob1" ] && [ "$(slugs --actor "$LB1")" = cob1 ]; } \
  && ok "list --actor takes the whole label or a prefix that ends at a colon (a run with no label matches none)" || no "--actor: $(slugs --actor "$LA1") | $(slugs --actor lead-x:coord:alpha:) | $(slugs --actor lead-x:coord:) | $(slugs --actor lead-x:)"
{ [ -z "$(slugs --actor lead-x:coord:alpha)" ] && [ -z "$(slugs --actor lead-x:coord:al:)" ] && [ -z "$(slugs --actor lead-x:coord:alpha:1:)" ] && [ -z "$(slugs --actor "$LC1")" ] && [ -z "$(slugs --actor con1)" ]; } \
  && ok "a prefix that does not end at a colon, and a label nobody has, match nothing" || no "--actor misses: $(slugs --actor lead-x:coord:alpha) | $(slugs --actor lead-x:coord:al:)"
{ [ "$(slugs --feature alpha)" = "coa1 coa2 con1" ] && [ "$(slugs --feature beta)" = cob1 ] && [ "$(slugs --feature main)" = "" ] && [ "$(slugs --feature nosuch)" = "" ]; } \
  && ok "list --feature NAME: the feature a labeled prepare recorded, else the one the base feature/NAME names" || no "--feature: $(slugs --feature alpha) | $(slugs --feature beta)"
{ [ "$(slugs --actor lead-x:coord:alpha: --feature alpha)" = "coa1 coa2" ] && [ -z "$(slugs --actor lead-x:coord:alpha: --feature beta)" ] && [ "$(slugs --actor lead-x:coord: --feature beta)" = cob1 ] && [ "$(slugs --feature alpha --actor "$LA2")" = coa2 ]; } \
  && ok "both filters together are an AND" || no "AND: $(slugs --actor lead-x:coord:alpha: --feature alpha) | $(slugs --actor lead-x:coord:alpha: --feature beta)"
out=$(lst --feature alpha); [[ $(awk '$2 == "con1"' <<<"$out") == *"$N1  actor=- feature=alpha" ]] && ok "under a filter every row shows both fields (- for no label)" || no "filter fields: $out"
"$ROOT/bin/qargi" local list --actor >/dev/null 2>&1; r1=$?; "$ROOT/bin/qargi" local list --feature '' >/dev/null 2>&1; r2=$?; "$ROOT/bin/qargi" local list --actor '' >/dev/null 2>&1; r3=$?
{ [ $r1 = 2 ] && [ $r2 = 2 ] && [ $r3 = 2 ]; } && ok "--actor and --feature need a value (usage error)" || no "list option values: $r1 $r2 $r3"
out=$(lst --scratch "$T" --actor "$LA1"); [ "$(awk 'NR > 1' <<<"$out" | wc -l)" = 1 ] && ok "the filters work with --scratch too" || no "scratch filter: $out"

# the narrowing by feature, end to end: a coordinator of alpha does not touch the run of beta, and may clean a run of another coordinator of alpha
before=$(cat "$T/s/local-runs.jsonl")
for v in verify clean "run --dry-run"; do
  # shellcheck disable=SC2086
  out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local ${v%% *} "$B1" ${v#"${v%% *}"} 2>&1); rcv=$?
  [ $rcv = 2 ] && grep -qF "a coordinator does not run local ${v%% *} on a run based on feature/beta" <<<"$out" && [ "$before" = "$(cat "$T/s/local-runs.jsonl")" ] && ok "a coordinator of alpha does not run local ${v%% *} on a run of beta" || no "narrowing ${v%% *} rc=$rcv: $out"
done
out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local verify "$M1" 2>&1); [ $? = 2 ] && grep -q 'based on main' <<<"$out" && ok "nor on a run based on another branch" || no "narrowing main: $out"
out=$(QARGI_ACTOR=$LB1 "$ROOT/bin/qargi" local verify "$B1" 2>&1); [ $? = 0 ] && ok "the coordinator of beta verifies its own run" || no "beta verify: $out"
echo '{}' > "$A2/out/manifest.json"
QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local verify "$A2" >/dev/null 2>&1 && QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local clean "$A2" >/dev/null 2>&1 && [ ! -e "$A2" ] \
  && ok "a coordinator of alpha verifies and cleans a run of another coordinator of alpha: the narrowing is by feature, not by label" || no "clean of a predecessor's run"
out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local clean "$B1" --discard 2>&1); rcv=$?
[ $rcv = 2 ] && [ -d "$B1" ] && grep -qF "run local clean with --discard" <<<"$out" && ok "clean --discard stays the lead's" || no "discard under a label rc=$rcv: $out"

# verify --mine
out=$(QARGI_ACTOR=$LC1 "$ROOT/bin/qargi" local verify --mine 2>&1); rcm=$?
[ $rcm = 0 ] && [ "$out" = "no open run is recorded under $LC1" ] && ok "verify --mine with no run of the label says so and exits 0" || no "mine with no run (rc=$rcm): $out"
out=$(QARGI_ACTOR=$LB1 "$ROOT/bin/qargi" local verify --mine 2>&1); rcm=$?
{ [ $rcm = 0 ] && [ "$(wc -l <<<"$out")" = 1 ] && [[ $out == "pass  cob1  $B1" ]]; } && ok "verify --mine with one passing run: one line, exit 0" || no "mine passing (rc=$rcm): $out"
# the label, cleaned and closed of each run are read in the verb's own shell: a read of the registry line that fails (a jq that exits 3 with no output) fails the
# verb; it read as a run of no label, so the open run was skipped and the verb said none was recorded and exited 0
mkdir -p "$T/jqfail"; printf '#!/usr/bin/env bash\n[[ " $* " == *"$FAIL_JQ0"* ]] && exit 3\nexec %q "$@"\n' "$(command -v jq)" > "$T/jqfail/jq"; chmod +x "$T/jqfail/jq"
out=$(PATH="$T/jqfail:$PATH" FAIL_JQ0=keys_unsorted QARGI_ACTOR=$LB1 "$ROOT/bin/qargi" local verify --mine 2>&1); rcm=$?
{ [ $rcm = 1 ] && grep -q "could not read the line of .* in the lead's registry of runs" <<<"$out" && ! grep -q 'no open run is recorded' <<<"$out" && ! grep -q '^pass ' <<<"$out"; } \
  && ok "verify --mine whose read of a run's line fails fails, never skips the run and exits 0" || no "mine read failure (rc=$rcm): $out"
echo z > "$A1/clone/f"; "$A1/git" -C "$A1/clone" add f && "$A1/git" -C "$A1/clone" commit -q -m work   # coa1 holds a commit its member never collected
A3=$(cprep "$LA1" feature/alpha coa3)
out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local verify --mine 2>&1); rcm=$?
{ [ $rcm = 1 ] && [ "$(wc -l <<<"$out")" = 2 ] && grep -q "^fail (exit 1)  coa1  $A1: qargi: OUT is empty: the member did not collect" <<<"$out" && grep -qx "pass  coa3  $A3" <<<"$out"; } \
  && ok "verify --mine with a failing and a passing run: one line each, the worst exit status" || no "mine failing (rc=$rcm): $out"
out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local verify "$A1" 2>&1); rcv=$?
[ $rcv = 1 ] && grep -q 'OUT is empty' <<<"$out" && ok "which is what local verify RUN says of that run" || no "verify of coa1 (rc=$rcv): $out"
"$ROOT/bin/qargi" local clean "$A3" --discard >/dev/null 2>&1
out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local verify --mine 2>&1)
[ "$(wc -l <<<"$out")" = 1 ] && grep -q '^fail (exit 1)  coa1 ' <<<"$out" && ok "a cleaned run is no longer open: --mine leaves it out" || no "mine after clean: $out"
{ [ "$(slugs --actor "$LB1")" = cob1 ] && [ "$(rline "$B1" | jq -r '.verified // ""')" != "" ] && [ "$(rline "$A1" | jq -r '.actor')" = "$LA1" ]; } && ok "the runs of another label were not touched, and verify kept the record's label" || no "mine side effects: $(rline "$A1")"
for w in "--mine $A1" "--mine --saved ${A1##*/}" "$A1 --mine"; do
  # shellcheck disable=SC2086
  out=$(QARGI_ACTOR=$LA1 "$ROOT/bin/qargi" local verify $w 2>&1); rcm=$?
  [ $rcm = 2 ] && grep -q 'takes no RUN' <<<"$out" && ok "verify $w: --mine takes no RUN (usage error)" || no "mine with a run: $w (rc=$rcm): $out"
done
for v in unset empty; do
  if [ $v = unset ]; then out=$(env -u QARGI_ACTOR "$ROOT/bin/qargi" local verify --mine 2>&1); else out=$(QARGI_ACTOR='' "$ROOT/bin/qargi" local verify --mine 2>&1); fi; rcm=$?
  { [ $rcm = 2 ] && grep -q 'QARGI_ACTOR' <<<"$out" && grep -q 'qargi local list' <<<"$out" && grep -q 'qargi local verify RUN' <<<"$out"; } \
    && ok "verify --mine without a label ($v QARGI_ACTOR) is a usage error that says the lead uses local list and local verify RUN" || no "mine without a label ($v) rc=$rcm: $out"
done
out=$(QARGI_ACTOR=lead-x:coord:alpha "$ROOT/bin/qargi" local verify --mine 2>&1); rcm=$?
[ $rcm = 2 ] && grep -qF '<lead-id>:coord:<feature>:<n>' <<<"$out" && ok "verify --mine with a malformed label is a usage error that shows the form" || no "mine malformed rc=$rcm: $out"
"$ROOT/bin/qargi" local clean "$A1" --discard >/dev/null 2>&1; "$ROOT/bin/qargi" local clean "$B1" --discard >/dev/null 2>&1; "$ROOT/bin/qargi" local clean "$N1" --discard >/dev/null 2>&1; "$ROOT/bin/qargi" local clean "$M1" --discard >/dev/null 2>&1
fi

if part list; then
# the readers of the ref journal compare a repository path byte for byte: jq reads a byte that is not UTF-8 as U+FFFD, so the journal line of a repository whose name
# holds U+FFFD matched the repository whose name holds the byte ff in its place. rewrite_hint and journal_steps, taken from lib/local.sh, on two such repositories
sed -n '/^git_common() {/,/^}/p; /^journal_old_keys() {/,/^}/p; /^JOURNAL_REPO_JQ=/p' "$ROOT/lib/lib.sh" > "$T/jfns.sh"
sed -n '/^jq_exact() {.*}$/p; /^rewrite_hint() {/,/^}/p; /^declare -gA JSTEPS=()$/p; /^journal_steps() {/,/^}/p' "$ROOT/lib/local.sh" >> "$T/jfns.sh"
# shellcheck disable=SC2016  # the text of a function for the shell of jrun: the answer to one change, 1 when no line explains it, 3 when the journal or jq could not be read
echo 'one_step() { journal_steps "$@" || return; [ -n "${JSTEPS["$1 $2"]:-}" ] && printf "%s\n" "${JSTEPS["$1 $2"]}"; }' >> "$T/jfns.sh"
for f in jq_exact rewrite_hint journal_steps; do grep -q "^$f() {" "$T/jfns.sh" || no "lib/local.sh has no function $f to test"; done
RT=$(readlink -f "$T"); JB=$RT/$'enc\xffrepo' JU=$RT/$'enc�repo'; mkdir -p "$T/js"
for r in "$JB" "$JU"; do   # the same commits in both (one date), so that the tip the journal names is a commit of each
  git init -q -b main "$r" && GIT_AUTHOR_DATE=@1700000000 GIT_COMMITTER_DATE=@1700000000 git -C "$r" -c user.name=t -c user.email=t@example.net commit -q --allow-empty -m one
  git -C "$r" branch agent/x "$(GIT_AUTHOR_DATE=@1700000000 GIT_COMMITTER_DATE=@1700000000 git -C "$r" -c user.name=t -c user.email=t@example.net commit-tree -p main -m rewritten 'main^{tree}')"
done
JT=$(git -C "$JU" rev-parse main); JN=$(git -C "$JU" rev-parse agent/x)
jq -nc --arg r "$JU/.git" --arg t "$JT" '{epoch: 1, verb: "review:apply", repo: $r, ref: "refs/heads/agent/x", old: ("0" * 40), new: $t}' > "$T/js/ref-journal.jsonl"
jq -nc --arg r "$JU/.git" --arg t "$JT" --arg n "$JN" '{epoch: 1, verb: "feature:finish", repo: $r, ref: "refs/heads/agent/x", old: $t, new: $n}' >> "$T/js/ref-journal.jsonl"
jrun() { CODE=$1 DA_STATE=$T/js QARGI_TOOL=$ROOT bash -c '. "$1"; shift; eval "$CODE"' _ "$T/jfns.sh" "${@:2}"; }
hb=$(jrun 'rewrite_hint "$1" agent/x "$2"' "$JB" "$JT"); rhb=$?
hu=$(jrun 'rewrite_hint "$1" agent/x "$2"' "$JU" "$JT"); rhu=$?
hw=$(jrun 'rewrite_hint "$1" agent/x "$2"' "$JU" "$JN"); rhw=$?
ha=$(jrun 'rewrite_hint "$1" agent/x' "$JU"); rha=$?
[ "$rhb" = 0 ] && [ -z "$hb" ] \
  && ok "rewrite_hint ignores the U+FFFD journal line for the byte ff repository" || no "rewrite_hint for byte ff: [$rhb $hb]"
[ "$rhu" = 0 ] && grep -qF "agent/x is at $JN, not at the tip $JT that review apply journaled" <<<"$hu" \
  && ok "rewrite_hint reads the U+FFFD repository's own journal line" || no "rewrite_hint for U+FFFD: [$rhu $hu]"
[ "$rhw" = 0 ] && [ -z "$hw" ] \
  && ok "rewrite_hint gives no advice for a different private tip" || no "rewrite_hint with the wrong private tip: [$rhw $hw]"
[ "$rha" = 0 ] && [ -z "$ha" ] \
  && ok "rewrite_hint gives no advice without a private tip" || no "rewrite_hint without a private tip: [$rha $ha]"
sb=$(JSTART=0 jrun 'CREPO=$1 one_step local refs/heads/agent/x "$2" "$3"' "$JB" "$JT" "$JN"); rb=$?
su=$(JSTART=0 jrun 'CREPO=$1 one_step local refs/heads/agent/x "$2" "$3"' "$JU" "$JT" "$JN"); ru=$?
{ [ "$rb" = 1 ] && [ -z "$sb" ] && [ "$ru" = 0 ] && [ "$su" = "qargi feature finish" ]; } \
  && ok "journal_steps explains no move of a repository named with the byte ff by the lines of one named with U+FFFD, and still explains that repository's own" \
  || no "journal_steps of a name that is not UTF-8: [$rb $sb] [$ru $su]"
sf=$(JSTART=0 jrun 'jq() { return 5; }; CREPO=$1 one_step local refs/heads/agent/x "$2" "$3"' "$JU" "$JT" "$JN"); rf=$?
[ "$rf" = 3 ] && [ -z "$sf" ] && ok "a jq that fails is an error of journal_steps (3), not a name jq cannot give back (1)" || no "journal_steps with a failing jq: [$rf $sf]"

# the help of local clean and the page of members and providers say what a resume does when the record lists no kept names (kept_files null), and neither says that
# missing kept files are kept again by the decision of the record (a plain resume of a discard keeps what that discard kept by the plain rules)
# (the texts are compared with every space and line end taken out: the help is wrapped to the width of the terminal, and a line may end at a hyphen)
hc=$("$ROOT/bin/qargi" help local clean 2>&1 | tr -d ' \n'); dm=$(tr -d ' \n' < "$ROOT/docs/members-and-providers/README.md")
hn='When it could not list them (kept_files null: a name not valid UTF-8, or a list too long to record), nothing proves that runs-kept still holds them, and the resume keeps every file again by these rules, also when the generations are as recorded'
dn1='`kept_files` is null (a name not valid UTF-8, or a list too long to record), nothing proves that `runs-kept` still holds them, and every file is kept again'
dn2='a file the record lists as kept is kept again or the plain resume stops with nothing removed'
{ [[ $hc == *"${hn// /}"* ]] && [[ $dm == *"${dn1// /}"* ]] && [[ $dm == *"${dn2// /}"* ]] && [[ $dm != *bythedecisionoftherecord* ]]; } \
  && ok "the help of local clean and the members page say that a record with no kept names (kept_files null) keeps every file again, and no longer say 'by the decision of the record'" \
  || no "local clean help or members page on a resume: $(grep -o 'Whenitcouldnotlistthem.\{0,80\}' <<<"$hc")"
fi
exit $fail
