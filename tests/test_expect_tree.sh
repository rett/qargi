#!/usr/bin/env bash
# A pass counts only for the exact tree it ran on. `feature merge` and `feature finish` take --expect-tree TREE: the merge, once built, is compared with TREE before
# any ref moves (lib/gitflow.sh merge_step, expect_tree_gate: merge-tree-unexpected), and the plan token covers TREE. `feature finish` also holds the merge into
# develop to the tree the whole suite passed on, with or without the option (lib/feature.sh finish_tree_gate: finish-tree-unverified), to one record that is a pass
# at the head (finish-suite-unproven), to a head with no replace ref (finish-head-replaced) and to a repository with no graft file (finish-graft-file): before the
# intent record, the push and any ref (no fetch either), and on every completion of a finish that was cut off, whatever steps it had done, before any step that is
# left.
# Hermetic: a scratch HOME, a bare origin, a git shim that kills the verb right after a given git call. Run: tests/test_expect_tree.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
unset GIT_NO_REPLACE_OBJECTS   # an outer verify of qargi sets it for its suite; the replace ref below needs git's replace objects active
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export QARGI_PROJECT=app QARGI_LEAD=lead-one
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/bin"
# a git that kills the verb's shell (the outermost of the ancestors in a row that run lib/feature.sh: a git called in a command substitution has the verb's
# subshell between; its parent when there is none) right after the real git ran, once, when the call contains $DIE_AFTER and $DIE_FLAG is not there yet; with
# $DIE_ARM only once a call that contains $DIE_ARM has run (the arm is $DIE_FLAG.arm), so the kill lands between two given calls
REALGIT=$(command -v git); export REALGIT
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
"$REALGIT" "$@"; rc=$?
verb_shell() {
  local p=$PPID v=''
  while [ "${p:-0}" -gt 1 ]; do
    if tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q 'lib/feature\.sh'; then v=$p; elif [ -n "$v" ]; then break; fi
    p=$(awk '{print $4}' "/proc/$p/stat" 2>/dev/null)
  done
  echo "${v:-$PPID}"
}
if [ -n "${DIE_AFTER:-}" ] && [ ! -e "${DIE_FLAG:-/nonexistent}" ]; then
  if [ -n "${DIE_ARM:-}" ] && [ ! -e "$DIE_FLAG.arm" ]; then
    case " $* " in *"$DIE_ARM"*) : > "$DIE_FLAG.arm";; esac
  else
    case " $* " in *"$DIE_AFTER"*) : > "$DIE_FLAG"; kill -9 "$(verb_shell)";; esac
  fi
fi
exit $rc
S
chmod +x "$T/bin/git"; export PATH=$T/bin:$PATH
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
# the suite passes unless $T/red exists: a run again at the same head can fail with the same command
jq -n --arg p "$R" --arg c "test ! -e $T/red" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:$c}' > "$T/c/projects/app.json"
setp() { jq "$1" "$T/c/projects/app.json" > "$T/p.json" && mv "$T/p.json" "$T/c/projects/app.json"; }   # FILTER: change the answers
F="$DA feature"
INTENT=$T/s/finish-intent
rev() { git -C "$1" rev-parse -q --verify "$2" 2>/dev/null || echo none; }
tree() { GIT_NO_REPLACE_OBJECTS=1 git -C "$R" rev-parse "$1^{tree}"; }
rec() { echo "$T/s/releases/app-$1.json"; }   # the whole-suite record of a branch (feature/x is feature_x)
task() { # NAME: agent/NAME with one commit, cut from develop
  git -C "$R" branch "agent/$1" develop; local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "agent/$1"
  echo "$1" > "$w/$1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$R" worktree remove --force "$w"
}
feat() { $F start "$1" >/dev/null 2>&1; task "t$1"; $F merge "$1" "agent/t$1" >/dev/null 2>&1; $F verify "$1" >/dev/null 2>&1; }   # NAME: a feature with one task, verified
refs() { { git -C "$R" for-each-ref --format='%(refname) %(objectname)'; git -C "$O" for-each-ref --format='origin %(refname) %(objectname)'; } | sort; }   # every ref here and on origin
refused() { grep -q "^qargi-refusal/1 {\"code\":\"$1\",\"exit\":1,\"verb\":\"$2\"" <<<"$3"; }   # CODE VERB OUTPUT: the contract line of the refusal
marked() { jq -r '.done | join(",")' "$INTENT/app-feature-$1.json" 2>/dev/null; }   # NAME: the steps the intent record of the finish marks done

SECTIONS=${1:-all}   # a comma list of section numbers (1 and 3-8, the numbers of the parts below; 1 holds parts 1 and 2), so that the suite runs them in steps beside each other: each uses features of its own
RAN=0; sec() { case ",$SECTIONS," in *,all,*|*,"$1",*) RAN=$((RAN + 1)); return 0;; esac; return 1; }

# --- 1. the option: a full tree id, and only for merge and finish
if sec 1; then
$F start fm >/dev/null 2>&1; task tfm
out=$($F merge fm agent/tfm --expect-tree abc123 2>&1); rc=$?
[ $rc = 2 ] && grep -q -- '--expect-tree takes the id of a tree in full' <<<"$out" && ok "an abbreviated tree is a usage error (exit 2)" || no "short tree: rc=$rc $out"
out=$($F sync fm --expect-tree "$(tree develop)" 2>&1); rc=$?
[ $rc = 2 ] && grep -q -- '--expect-tree belongs to feature merge and feature finish' <<<"$out" && ok "feature sync does not take it (exit 2)" || no "sync: rc=$rc $out"

# --- 2. feature merge: a mismatch refuses with every ref unchanged; the matching tree lands
want=$(tree agent/tfm)   # the task branch holds the feature's head (develop), so the merge has the task's tree
before=$(refs)
out=$($F merge fm agent/tfm --expect-tree "$(tree develop)" 2>&1); rc=$?
[ $rc = 1 ] && refused merge-tree-unexpected "feature merge" "$out" && grep -q "the merge of refs/heads/agent/tfm as built has the tree $want, and --expect-tree names $(tree develop)" <<<"$out" \
  && ok "feature merge: a merge of another tree is refused (exit 1, merge-tree-unexpected), naming both trees" || no "merge mismatch: rc=$rc $out"
[ "$(refs)" = "$before" ] && ok "and every ref, here and on origin, is unchanged" || no "refs moved: $(diff <(echo "$before") <(refs))"
out=$($F merge fm agent/tfm --expect-tree "$want" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree feature/fm)" = "$want" ] && [ "$(rev "$R" feature/fm^2)" = "$(rev "$R" agent/tfm)" ] && ok "feature merge: the matching tree lands" || no "merge match: rc=$rc $out"

fi
# --- 3. feature finish: the token covers TREE; a mismatch refuses with nothing moved; the matching tree lands
if sec 3; then
feat fx; fh=$(rev "$R" feature/fx); ft=$(tree feature/fx); d0=$(rev "$R" develop)
t0=$($F finish --without-review fx 2>&1 | tok); out=$($F finish --without-review fx --expect-tree "$ft" 2>&1); t1=$(tok <<<"$out")
t1b=$($F finish --without-review fx --expect-tree "$ft" 2>&1 | tok); t2=$($F finish --without-review fx --expect-tree "$(tree develop)" 2>&1 | tok)
[ -n "$t0" ] && [ -n "$t1" ] && [ -n "$t2" ] && [ "$t1" = "$t1b" ] && [ "$t0" != "$t1" ] && [ "$t1" != "$t2" ] && [ "$t0" != "$t2" ] \
  && ok "the plan token changes with TREE (none, one tree, another) and is stable for the same TREE" || no "tokens: [$t0] [$t1] [$t1b] [$t2]"
grep -qx "expect tree: $ft (a merge into develop of another tree is refused and nothing moves)" <<<"$out" && grep -q -- "--expect-tree $ft --without-review --plan $t1 " <<<"$out" \
  && ok "the plan shows the tree, and its apply line carries the option" || no "plan lines: $out"
out=$($F finish --without-review fx --expect-tree "$ft" --plan "$t0" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'qargi-refusal/1 {"code":"plan-stale"' <<<"$out" && [ "$(rev "$R" develop)" = "$d0" ] && ok "the token of the plan without --expect-tree does not apply it" || no "stale token: rc=$rc $out"
before=$(refs)
out=$($F finish --without-review fx --expect-tree "$(tree develop)" --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused merge-tree-unexpected "feature finish" "$out" && ok "feature finish: a merge of another tree is refused (exit 1, merge-tree-unexpected)" || no "finish mismatch: rc=$rc $out"
[ "$(refs)" = "$before" ] && [ ! -e "$INTENT/app-feature-fx.json" ] && [ "$(rev "$R" feature/fx)" = "$fh" ] \
  && ok "and develop, the feature branch and origin are unchanged, with no intent record" || no "finish mismatch moved: $(diff <(echo "$before") <(refs)) $(ls "$INTENT" 2>&1)"
out=$($F finish --without-review fx --expect-tree "$ft" --plan "$t1" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree develop)" = "$ft" ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] && [ "$(rev "$R" develop^2)" = "$fh" ] && [ "$(rev "$R" feature/fx)" = none ] \
  && ok "feature finish: the matching tree lands on develop and origin" || no "finish match: rc=$rc $out"
jq -e --arg s "$(rev "$R" develop)" --arg t "$ft" '.sha == $s and .tree == $t' "$(rec develop)" >/dev/null && ok "and develop's record is the run's, carried to the merge" || no "develop record: $(cat "$(rec develop)")"

fi
# --- 4. without --expect-tree: the merge into develop has the tree the whole suite passed on
if sec 4; then
feat fr; d0=$(rev "$R" develop)
jq --arg t "$(tree develop)" '.tree = $t' "$(rec feature_fr)" > "$T/r.json" && mv "$T/r.json" "$(rec feature_fr)"   # a record that holds another tree than the head's
# origin has advanced since the last fetch, as this repository sees it (its remote-tracking ref of develop is older), and a fetch would also write a local branch
git -C "$R" update-ref refs/remotes/origin/develop "$(rev "$R" master)"; git -C "$R" config --add remote.origin.fetch '+refs/heads/develop:refs/heads/fetched-develop'; rm -f "$R/.git/FETCH_HEAD"
t=$($F finish --without-review fr 2>&1 | tok); before=$(refs)
out=$($F finish --without-review fr --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q '"detail":"[^"]*against=record-tree' <<<"$out" && [ "$(refs)" = "$before" ] && [ ! -e "$INTENT/app-feature-fr.json" ] \
  && ok "a record whose tree is not the merge's is refused (finish-tree-unverified, record-tree), nothing moved" || no "record tree: rc=$rc $out"
[ "$(rev "$R" refs/remotes/origin/develop)" = "$(rev "$R" master)" ] && [ "$(rev "$R" fetched-develop)" = none ] && [ ! -e "$R/.git/FETCH_HEAD" ] \
  && ok "and nothing was fetched: the remote-tracking ref of develop and the configured fetch destination are as they were, no FETCH_HEAD" || no "fetched: origin/develop $(rev "$R" refs/remotes/origin/develop) fetched-develop $(rev "$R" fetched-develop) $(ls "$R/.git/FETCH_HEAD" 2>&1)"
git -C "$R" config --fixed-value --unset remote.origin.fetch '+refs/heads/develop:refs/heads/fetched-develop'
# a pass that holds no tree (a record of an older qargi) shows no tree the suite ran on: refused (finish-suite-unproven), saying to verify again, whether the
# member is missing or null; verify again and the finish lands
cp "$(rec feature_fr)" "$T/fr.keep"
for nt in 'del(.tree)' '.tree = null'; do
  jq "$nt" "$T/fr.keep" > "$(rec feature_fr)"
  t=$($F finish --without-review fr 2>&1 | tok); before=$(refs)
  out=$($F finish --without-review fr --plan "$t" --approved go 2>&1); rc=$?
  [ $rc = 1 ] && refused finish-suite-unproven "feature finish" "$out" && grep -q 'is a pass that holds no tree .*verify again (qargi feature verify fr)' <<<"$out" \
    && [ "$(refs)" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ ! -e "$INTENT/app-feature-fr.json" ] \
    && ok "a pass that holds no tree ($nt) is refused (finish-suite-unproven) and the message says to verify again; nothing moved" || no "no tree ($nt): rc=$rc $out"
done
$F verify fr >/dev/null 2>&1
t=$($F finish --without-review fr 2>&1 | tok); out=$($F finish --without-review fr --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree develop)" = "$(tree "$(rev "$R" develop)^2")" ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] && jq -e --arg t "$(tree develop)" '.tree == $t' "$(rec develop)" >/dev/null \
  && ok "verified again, the record holds the tree and the finish lands" || no "no tree, verified again: rc=$rc $out"
# a finish whose push failed left a record (stale: origin never got the merge): a refused finish keeps it, and the removal comes only once the gates pass
feat fs; d0=$(rev "$R" develop)
printf '#!/bin/sh\nexit 1\n' > "$R/.git/hooks/pre-push"; chmod +x "$R/.git/hooks/pre-push"
t=$($F finish --without-review fs 2>&1 | tok); out=$($F finish --without-review fs --plan "$t" --approved go 2>&1); rc=$?
rm -f "$R/.git/hooks/pre-push"
[ $rc = 1 ] && [ -f "$INTENT/app-feature-fs.json" ] && [ "$(rev "$O" develop)" = "$d0" ] && [ "$(rev "$R" develop)" = "$d0" ] \
  && ok "(setup) a finish whose push failed left its record, and origin and develop are where they were" || no "(setup) stale record: rc=$rc $out $(ls "$INTENT" 2>&1)"
cp "$INTENT/app-feature-fs.json" "$T/fs.intent"; cp "$(rec feature_fs)" "$T/fs.keep"
jq --arg t "$(tree develop)" '.tree = $t' "$T/fs.keep" > "$(rec feature_fs)"
t=$($F finish --without-review fs 2>&1 | tok); before=$(refs)
out=$($F finish --without-review fs --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && [ "$(refs)" = "$before" ] && cmp -s "$INTENT/app-feature-fs.json" "$T/fs.intent" && ! grep -q 'its record is removed and this one starts again' <<<"$out" \
  && ok "a refused finish leaves the record of the earlier one as it was (removed only once the token and the tree gates pass), and every ref" || no "stale record removed before the gate: rc=$rc $out $(ls "$INTENT" 2>&1)"
cp "$T/fs.keep" "$(rec feature_fs)"
t=$($F finish --without-review fs 2>&1 | tok); out=$($F finish --without-review fs --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && grep -q 'its record is removed and this one starts again' <<<"$out" && [ ! -e "$INTENT/app-feature-fs.json" ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] && [ "$(rev "$R" develop^2)" = "$(jq -r .sha "$T/fs.keep")" ] \
  && ok "with the record back the finish removes the earlier record and lands" || no "stale then pass: rc=$rc $out"
feat rr; rrh=$(rev "$R" feature/rr); d0=$(rev "$R" develop)
rrt=$({ git -C "$R" ls-tree "$rrh^{tree}"; printf '100644 blob %s\tzz-replaced.txt\n' "$(echo replaced | git -C "$R" hash-object -w --stdin)"; } | git -C "$R" mktree)
before=$(refs)   # read before the replace ref is made, and compared once it is removed
git -C "$R" replace "$rrh" "$(git -C "$R" commit-tree "$rrt" -p "$rrh^1" -p "$rrh^2" -m replacement)"
t=$($F finish --without-review rr 2>&1 | tok)
out=$($F finish --without-review rr --plan "$t" --approved go 2>&1); rc=$?
git -C "$R" replace -d "$rrh" >/dev/null 2>&1
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q '"detail":"[^"]*against=head' <<<"$out" && [ "$(refs)" = "$before" ] \
  && [ "$(rev "$R" develop)" = "$d0" ] && [ ! -e "$INTENT/app-feature-rr.json" ] \
  && ok "a replace ref of the head makes a merge of another tree: refused (finish-tree-unverified, head) before the push, nothing moved" || no "replaced head: rc=$rc $out"

fi
# --- 5. the completion of a finish that was cut off after its push asserts the same, before develop moves and its record is written
if sec 5; then
feat fc; d0=$(rev "$R" develop); fct=$(tree feature/fc)
t=$($F finish --without-review fc 2>&1 | tok)
( DIE_AFTER="push --porcelain --no-progress --atomic" DIE_FLAG=$T/die-fc $F finish --without-review fc --plan "$t" --approved go; exit $? ) >/dev/null 2>&1; rc=$?   # a subshell that waits for it: the notice of the kill goes with its output
m=$(rev "$O" develop)
[ $rc != 0 ] && [ -e "$T/die-fc" ] && [ "$m" != "$d0" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] \
  && ok "(setup) the finish died after the push: origin has the merge, develop here does not" || no "setup resume: rc=$rc origin=$m local=$(rev "$R" develop) $(ls "$INTENT" 2>&1)"
devrec=$(cat "$(rec develop)" 2>/dev/null)
ra=$($F finish --without-review fc 2>&1 | tok); rb=$($F finish --without-review fc --expect-tree "$(tree "$d0")" 2>&1 | tok); out=$($F finish --without-review fc --expect-tree "$fct" 2>&1); rcc=$(tok <<<"$out")
[ -n "$ra" ] && [ -n "$rb" ] && [ -n "$rcc" ] && [ "$ra" != "$rb" ] && [ "$rb" != "$rcc" ] && [ "$ra" != "$rcc" ] && grep -qx "  expect tree: $fct (develop does not move to a merge of another tree)" <<<"$out" \
  && ok "the plan of the completion shows the tree, and its token changes with TREE" || no "resume tokens: [$ra] [$rb] [$rcc] $out"
cp "$(rec feature_fc)" "$T/fc.keep"
jq --arg t "$(tree "$d0")" '.tree = $t' "$T/fc.keep" > "$(rec feature_fc)"
before=$(refs)
out=$($F finish --without-review fc --plan "$ra" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q '"detail":"[^"]*against=record-tree' <<<"$out" && grep -q 'origin holds the merge already' <<<"$out" \
  && ok "the completion refuses a merge whose tree is not the record's (finish-tree-unverified), saying origin holds the merge" || no "resume record tree: rc=$rc $out"
[ "$(refs)" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] && [ "$(cat "$(rec develop)" 2>/dev/null)" = "$devrec" ] \
  && ok "and develop, its whole-suite record and the intent record are as they were" || no "resume moved: $(diff <(echo "$before") <(refs)) $(cat "$(rec develop)")"
cp "$T/fc.keep" "$(rec feature_fc)"
# the suite run again at the same head, and failing: the record names the same head and tree, and is no pass
touch "$T/red"; $F verify fc >/dev/null 2>&1; vrc=$?; rm -f "$T/red"
jq -e --arg h "$(rev "$R" feature/fc)" --arg t "$fct" '.result == "fail" and .sha == $h and .tree == $t' "$(rec feature_fc)" >/dev/null && [ "$vrc" = 1 ] \
  && ok "(setup) a run again at the same head fails: the record has its head and tree, result fail" || no "(setup) red rerun: rc=$vrc $(cat "$(rec feature_fc)")"
out=$($F finish --without-review fc --plan "$ra" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-suite-unproven "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] && [ "$(cat "$(rec develop)" 2>/dev/null)" = "$devrec" ] \
  && ok "the completion refuses a failed run at the head (finish-suite-unproven): develop, its record and the intent record are as they were" || no "red rerun carried: rc=$rc $out $(cat "$(rec develop)")"
cp "$T/fc.keep" "$(rec feature_fc)"
fch=$(rev "$R" feature/fc)
git -C "$R" replace "$fch" "$(git -C "$R" commit-tree "$fct" -p "$(rev "$R" "$fch^1")" -p "$(rev "$R" "$fch^2")" -m "same tree, another commit")"
before=$(refs)
out=$($F finish --without-review fc --plan "$ra" --approved go 2>&1); rc=$?; after=$(refs)
git -C "$R" replace -d "$fch" >/dev/null 2>&1
[ $rc = 1 ] && refused finish-head-replaced "feature finish" "$out" && [ "$after" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] \
  && ok "the completion refuses a head with a replace ref that keeps its tree (finish-head-replaced), nothing moved" || no "resume replaced: rc=$rc $out"
before=$(refs)
out=$($F finish --without-review fc --expect-tree "$(tree "$d0")" --plan "$rb" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused merge-tree-unexpected "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ -f "$INTENT/app-feature-fc.json" ] \
  && ok "the completion with another --expect-tree is refused (merge-tree-unexpected), nothing moved" || no "resume expect mismatch: rc=$rc $out"
gf=$(git -C "$R" rev-parse --path-format=absolute --git-path info/grafts)
echo "$fch $(rev "$R" "$fch^1")" > "$gf"   # any graft: it changes the parents git reads, replace objects off or on
before=$(refs)
out=$($F finish --without-review fc --expect-tree "$fct" --plan "$rcc" --approved go 2>&1); rc=$?; after=$(refs)
rm -f "$gf"
[ $rc = 1 ] && refused finish-graft-file "feature finish" "$out" && [ "$after" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] \
  && [ "$(cat "$(rec develop)" 2>/dev/null)" = "$devrec" ] && grep -q 'origin holds the merge already' <<<"$out" \
  && ok "the completion refuses a repository with a graft file (finish-graft-file): develop, its record and the intent record are as they were" || no "resume graft: rc=$rc $out"
out=$($F finish --without-review fc --expect-tree "$fct" --plan "$rcc" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$m" ] && [ "$(tree develop)" = "$fct" ] && [ ! -e "$INTENT/app-feature-fc.json" ] && [ "$(rev "$R" feature/fc)" = none ] \
  && jq -e --arg s "$m" --arg t "$fct" '.sha == $s and .tree == $t' "$(rec develop)" >/dev/null \
  && ok "the completion with the matching tree moves develop to what origin has and carries the record" || no "resume match: rc=$rc $out"

fi
# --- 6. a completion after develop moved here (the step refs is marked) still holds the merge to the tree and the run before it deletes a branch, here or on origin
if sec 6; then
setp '.branches.delete_merged = "local+remote"'
feat fd; d0=$(rev "$R" develop); fdh=$(rev "$R" feature/fd); fdt=$(tree feature/fd)
git -C "$R" push -q origin feature/fd
t=$($F finish --without-review fd 2>&1 | tok)
( DIE_ARM="update-ref refs/heads/develop" DIE_AFTER="rev-parse -q --verify refs/heads/feature/fd" DIE_FLAG=$T/die-fd $F finish --without-review fd --plan "$t" --approved go; exit $? ) >/dev/null 2>&1; rc=$?
m=$(rev "$O" develop)
[ $rc != 0 ] && [ -e "$T/die-fd" ] && [ "$m" != "$d0" ] && [ "$(rev "$R" develop)" = "$m" ] && [ "$(marked fd)" = journal,refs ] && [ "$(rev "$R" feature/fd)" = "$fdh" ] && [ "$(rev "$O" feature/fd)" = "$fdh" ] \
  && ok "(setup) the finish died after it moved develop here (refs marked), before it deleted the branch here and on origin" || no "(setup) refs marked: rc=$rc origin=$m local=$(rev "$R" develop) done=$(marked fd)"
ra=$($F finish --without-review fd 2>&1 | tok); rb=$($F finish --without-review fd --expect-tree "$(tree "$d0")" 2>&1 | tok); rmt=$($F finish --without-review fd --expect-tree "$fdt" 2>&1 | tok)
before=$(refs); devrec=$(cat "$(rec develop)")
out=$($F finish --without-review fd --expect-tree "$(tree "$d0")" --plan "$rb" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused merge-tree-unexpected "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ "$(rev "$R" feature/fd)" = "$fdh" ] && [ "$(rev "$O" feature/fd)" = "$fdh" ] && [ "$(marked fd)" = journal,refs ] \
  && ok "with another --expect-tree it is refused (merge-tree-unexpected): the branch here and on origin are kept, the record unchanged" || no "refs-marked expect mismatch: rc=$rc $out"
cp "$(rec feature_fd)" "$T/fd.keep"; jq --arg t "$(tree "$d0")" '.tree = $t' "$T/fd.keep" > "$(rec feature_fd)"
out=$($F finish --without-review fd --plan "$ra" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q 'cut off after it moved develop here to the merge: feature/fd and origin/feature/fd were not deleted' <<<"$out" \
  && [ "$(refs)" = "$before" ] && [ "$(marked fd)" = journal,refs ] && [ "$(cat "$(rec develop)")" = "$devrec" ] \
  && ok "a record whose tree is not the merge's is refused there too (finish-tree-unverified), saying what the cut-off finish had done, nothing deleted" || no "refs-marked record tree: rc=$rc $out"
jq '.result = "fail"' "$T/fd.keep" > "$(rec feature_fd)"
out=$($F finish --without-review fd --plan "$ra" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-suite-unproven "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ "$(marked fd)" = journal,refs ] \
  && ok "and so is a record that is no pass (finish-suite-unproven), nothing deleted" || no "refs-marked red record: rc=$rc $out"
cp "$T/fd.keep" "$(rec feature_fd)"
out=$($F finish --without-review fd --expect-tree "$fdt" --plan "$rmt" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" feature/fd)" = none ] && [ "$(rev "$O" feature/fd)" = none ] && [ ! -e "$INTENT/app-feature-fd.json" ] && [ "$(rev "$R" develop)" = "$m" ] \
  && ok "with the matching tree and the passing record the completion deletes the branch here and on origin" || no "refs-marked match: rc=$rc $out"
setp 'del(.branches)'

fi
# --- 7. a replace ref of the verified head that keeps its tree: the finish refuses it, and the ancestry with develop is read from the stored commits
if sec 7; then
feat fq; feat fp; fph=$(rev "$R" feature/fp); fpt=$(tree feature/fp); d0=$(rev "$R" develop)
git -C "$R" replace "$fph" "$(git -C "$R" commit-tree "$fpt" -p "$(rev "$R" "$fph^1")" -p "$(rev "$R" "$fph^2")" -m "same tree, another message")"
t=$($F finish --without-review fp 2>&1 | tok); before=$(refs)
out=$($F finish --without-review fp --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-head-replaced "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ "$(rev "$O" develop)" = "$d0" ] && [ ! -e "$INTENT/app-feature-fp.json" ] \
  && ok "a replace ref that keeps the head's tree: refused (finish-head-replaced) before the intent record and the push, nothing moved" || no "same-tree replacement: rc=$rc $out"
git -C "$R" replace -d "$fph" >/dev/null 2>&1
t=$($F finish --without-review fp 2>&1 | tok); out=$($F finish --without-review fp --plan "$t" --approved go 2>&1); rc=$?
d1=$(rev "$R" develop)
[ $rc = 0 ] && [ "$d1" != "$d0" ] && ok "(setup) with the replace ref gone it lands, and develop moved past where feature/fq was cut" || no "(setup) fp: rc=$rc $out"
fqh=$(rev "$R" feature/fq)
git -C "$R" replace "$fqh" "$(git -C "$R" commit-tree "$(tree feature/fq)" -p "$d1" -p "$(rev "$R" "$fqh^2")" -m "names the new develop as a parent")"
git -C "$R" merge-base --is-ancestor "$d1" feature/fq && ok "(setup) with replace objects on, feature/fq seems to contain the new develop" || no "(setup) the replacement does not reparent"
before=$(refs)
out=$($F finish --without-review fq 2>&1); rc=$?; after=$(refs)
git -C "$R" replace -d "$fqh" >/dev/null 2>&1
[ $rc = 1 ] && grep -q 'develop has moved on since feature/fq was cut' <<<"$out" && [ -z "$(tok <<<"$out")" ] && [ "$after" = "$before" ] \
  && ok "a replacement that names newer parents does not pass the ancestry check (read with replace objects off): no plan, nothing moved" || no "reparenting replacement: rc=$rc $out"

fi
# --- 8. a graft file changes the parents git reads even with replace objects off: the finish refuses it (finish-graft-file) before any ancestry is read, nothing moved
if sec 8; then
feat fg; feat fk; fgh=$(rev "$R" feature/fg); d0=$(rev "$R" develop)
t=$($F finish --without-review fg 2>&1 | tok)   # the plan while develop is where feature/fg was cut
tk=$($F finish --without-review fk 2>&1 | tok); $F finish --without-review fk --plan "$tk" --approved go >/dev/null 2>&1; d1=$(rev "$R" develop)
[ -n "$t" ] && [ "$d1" != "$d0" ] && ok "(setup) develop moved on past where feature/fg was cut" || no "(setup) fk: token [$t] develop $d0 -> $d1"
gf=$(git -C "$R" rev-parse --path-format=absolute --git-path info/grafts)
echo "$fgh $d1 $(rev "$R" "$fgh^2")" > "$gf"   # the head of feature/fg made to look as if it had merged the new develop
GIT_NO_REPLACE_OBJECTS=1 git -C "$R" merge-base --is-ancestor "$d1" "$fgh" 2>/dev/null && ok "(setup) with the graft, replace objects off, feature/fg seems to contain the new develop" || no "(setup) the graft does not reparent"
before=$(refs)
out=$($F finish --without-review fg 2>&1); rc=$?
[ $rc = 1 ] && refused finish-graft-file "feature finish" "$out" && [ -z "$(tok <<<"$out")" ] && [ "$(refs)" = "$before" ] && ! grep -q 'develop has moved on' <<<"$out" \
  && ok "the plan of a finish in a repository with a graft file is refused (finish-graft-file) before the ancestry check: no plan token, nothing moved" || no "graft plan: rc=$rc $out"
out=$($F finish --without-review fg --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-graft-file "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ "$(rev "$R" develop)" = "$d1" ] && [ "$(rev "$O" develop)" = "$d1" ] \
  && [ ! -e "$INTENT/app-feature-fg.json" ] && [ "$(rev "$R" feature/fg)" = "$fgh" ] \
  && ok "and so is its apply: develop here and on origin, the branch and every ref as they were, no intent record" || no "graft apply: rc=$rc $out"
: > "$gf"   # an empty graft file grafts nothing: the finish reads the stored parents and finds develop moved on
out=$($F finish --without-review fg 2>&1); rc=$?
[ $rc = 1 ] && ! refused finish-graft-file "feature finish" "$out" && grep -q 'develop has moved on since feature/fg was cut' <<<"$out" && [ "$(refs)" = "$before" ] \
  && ok "an empty graft file is no refusal: the ancestry check reads develop moved on" || no "empty graft: rc=$rc $out"
rm -f "$gf"

fi
[ "$fail" = 0 ] && echo "all expect-tree tests passed"
[ "$RAN" -gt 0 ] || { echo "no such section: $SECTIONS" >&2; exit 1; }
exit "$fail"
