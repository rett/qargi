#!/usr/bin/env bash
# A pass counts only for the exact tree it ran on. `feature merge` and `feature finish` take --expect-tree TREE: the merge, once built, is compared with TREE before
# any ref moves (lib/gitflow.sh merge_step, expect_tree_gate: merge-tree-unexpected), and the plan token covers TREE. `feature finish` also holds the merge into
# develop to the tree the whole suite passed on, with or without the option (lib/feature.sh finish_tree_gate: finish-tree-unverified): before the intent record,
# the push and any ref, and on the completion of a finish that was cut off after its push, before develop moves and its record is written.
# Hermetic: a scratch HOME, a bare origin, a git shim that kills the verb right after its push. Run: tests/test_expect_tree.sh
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
# a git that kills its parent (the verb's shell) right after the real git ran, once, when the call contains $DIE_AFTER and $DIE_FLAG is not there yet
REALGIT=$(command -v git); export REALGIT
cat > "$T/bin/git" <<'S'
#!/usr/bin/env bash
"$REALGIT" "$@"; rc=$?
if [ -n "${DIE_AFTER:-}" ] && [ ! -e "${DIE_FLAG:-/nonexistent}" ]; then
  case " $* " in *"$DIE_AFTER"*) : > "$DIE_FLAG"; kill -9 "$PPID";; esac
fi
exit $rc
S
chmod +x "$T/bin/git"; export PATH=$T/bin:$PATH
R=$T/app; O=$T/origin.git; git init -q -b master "$R"; git init -q --bare "$O"
echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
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

# --- 1. the option: a full tree id, and only for merge and finish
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

# --- 3. feature finish: the token covers TREE; a mismatch refuses with nothing moved; the matching tree lands
feat fx; fh=$(rev "$R" feature/fx); ft=$(tree feature/fx); d0=$(rev "$R" develop)
t0=$($F finish fx 2>&1 | tok); out=$($F finish fx --expect-tree "$ft" 2>&1); t1=$(tok <<<"$out")
t1b=$($F finish fx --expect-tree "$ft" 2>&1 | tok); t2=$($F finish fx --expect-tree "$(tree develop)" 2>&1 | tok)
[ -n "$t0" ] && [ -n "$t1" ] && [ -n "$t2" ] && [ "$t1" = "$t1b" ] && [ "$t0" != "$t1" ] && [ "$t1" != "$t2" ] && [ "$t0" != "$t2" ] \
  && ok "the plan token changes with TREE (none, one tree, another) and is stable for the same TREE" || no "tokens: [$t0] [$t1] [$t1b] [$t2]"
grep -qx "expect tree: $ft (a merge into develop of another tree is refused and nothing moves)" <<<"$out" && grep -q -- "--expect-tree $ft --plan $t1 " <<<"$out" \
  && ok "the plan shows the tree, and its apply line carries the option" || no "plan lines: $out"
out=$($F finish fx --expect-tree "$ft" --plan "$t0" --approved go 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'qargi-refusal/1 {"code":"plan-stale"' <<<"$out" && [ "$(rev "$R" develop)" = "$d0" ] && ok "the token of the plan without --expect-tree does not apply it" || no "stale token: rc=$rc $out"
before=$(refs)
out=$($F finish fx --expect-tree "$(tree develop)" --plan "$t2" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused merge-tree-unexpected "feature finish" "$out" && ok "feature finish: a merge of another tree is refused (exit 1, merge-tree-unexpected)" || no "finish mismatch: rc=$rc $out"
[ "$(refs)" = "$before" ] && [ ! -e "$INTENT/app-feature-fx.json" ] && [ "$(rev "$R" feature/fx)" = "$fh" ] \
  && ok "and develop, the feature branch and origin are unchanged, with no intent record" || no "finish mismatch moved: $(diff <(echo "$before") <(refs)) $(ls "$INTENT" 2>&1)"
out=$($F finish fx --expect-tree "$ft" --plan "$t1" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree develop)" = "$ft" ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] && [ "$(rev "$R" develop^2)" = "$fh" ] && [ "$(rev "$R" feature/fx)" = none ] \
  && ok "feature finish: the matching tree lands on develop and origin" || no "finish match: rc=$rc $out"
jq -e --arg s "$(rev "$R" develop)" --arg t "$ft" '.sha == $s and .tree == $t' "$(rec develop)" >/dev/null && ok "and develop's record is the run's, carried to the merge" || no "develop record: $(cat "$(rec develop)")"

# --- 4. without --expect-tree: the merge into develop has the tree the whole suite passed on
feat fr; d0=$(rev "$R" develop)
jq --arg t "$(tree develop)" '.tree = $t' "$(rec feature_fr)" > "$T/r.json" && mv "$T/r.json" "$(rec feature_fr)"   # a record that holds another tree than the head's
t=$($F finish fr 2>&1 | tok); before=$(refs)
out=$($F finish fr --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q '"detail":"[^"]*against=record-tree' <<<"$out" && [ "$(refs)" = "$before" ] && [ ! -e "$INTENT/app-feature-fr.json" ] \
  && ok "a record whose tree is not the merge's is refused (finish-tree-unverified, record-tree), nothing moved" || no "record tree: rc=$rc $out"
jq 'del(.tree)' "$(rec feature_fr)" > "$T/r.json" && mv "$T/r.json" "$(rec feature_fr)"   # a record that holds no tree (a checkout hook, an older record)
t=$($F finish fr 2>&1 | tok); out=$($F finish fr --plan "$t" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree develop)" = "$(tree "$(rev "$R" develop)^2")" ] && [ "$(rev "$O" develop)" = "$(rev "$R" develop)" ] \
  && ok "a record that holds no tree is held to the tree of its head alone, and the finish lands" || no "no tree: rc=$rc $out"
feat rr; rrh=$(rev "$R" feature/rr); d0=$(rev "$R" develop)
rrt=$({ git -C "$R" ls-tree "$rrh^{tree}"; printf '100644 blob %s\tzz-replaced.txt\n' "$(echo replaced | git -C "$R" hash-object -w --stdin)"; } | git -C "$R" mktree)
before=$(refs)   # read before the replace ref is made, and compared once it is removed
git -C "$R" replace "$rrh" "$(git -C "$R" commit-tree "$rrt" -p "$rrh^1" -p "$rrh^2" -m replacement)"
t=$($F finish rr 2>&1 | tok)
out=$($F finish rr --plan "$t" --approved go 2>&1); rc=$?
git -C "$R" replace -d "$rrh" >/dev/null 2>&1
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q '"detail":"[^"]*against=head' <<<"$out" && [ "$(refs)" = "$before" ] \
  && [ "$(rev "$R" develop)" = "$d0" ] && [ ! -e "$INTENT/app-feature-rr.json" ] \
  && ok "a replace ref of the head makes a merge of another tree: refused (finish-tree-unverified, head) before the push, nothing moved" || no "replaced head: rc=$rc $out"

# --- 5. the completion of a finish that was cut off after its push asserts the same, before develop moves and its record is written
feat fc; d0=$(rev "$R" develop); fct=$(tree feature/fc)
t=$($F finish fc 2>&1 | tok)
( DIE_AFTER="push --porcelain --no-progress --atomic" DIE_FLAG=$T/die-fc $F finish fc --plan "$t" --approved go; exit $? ) >/dev/null 2>&1; rc=$?   # a subshell that waits for it: the notice of the kill goes with its output
m=$(rev "$O" develop)
[ $rc != 0 ] && [ -e "$T/die-fc" ] && [ "$m" != "$d0" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] \
  && ok "(setup) the finish died after the push: origin has the merge, develop here does not" || no "setup resume: rc=$rc origin=$m local=$(rev "$R" develop) $(ls "$INTENT" 2>&1)"
devrec=$(cat "$(rec develop)" 2>/dev/null)
ra=$($F finish fc 2>&1 | tok); rb=$($F finish fc --expect-tree "$(tree "$d0")" 2>&1 | tok); out=$($F finish fc --expect-tree "$fct" 2>&1); rcc=$(tok <<<"$out")
[ -n "$ra" ] && [ -n "$rb" ] && [ -n "$rcc" ] && [ "$ra" != "$rb" ] && [ "$rb" != "$rcc" ] && [ "$ra" != "$rcc" ] && grep -qx "  expect tree: $fct (develop does not move to a merge of another tree)" <<<"$out" \
  && ok "the plan of the completion shows the tree, and its token changes with TREE" || no "resume tokens: [$ra] [$rb] [$rcc] $out"
cp "$(rec feature_fc)" "$T/fc.keep"
jq --arg t "$(tree "$d0")" '.tree = $t' "$T/fc.keep" > "$(rec feature_fc)"
before=$(refs)
out=$($F finish fc --plan "$ra" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused finish-tree-unverified "feature finish" "$out" && grep -q '"detail":"[^"]*against=record-tree' <<<"$out" && grep -q 'origin holds the merge already' <<<"$out" \
  && ok "the completion refuses a merge whose tree is not the record's (finish-tree-unverified), saying origin holds the merge" || no "resume record tree: rc=$rc $out"
[ "$(refs)" = "$before" ] && [ "$(rev "$R" develop)" = "$d0" ] && [ -f "$INTENT/app-feature-fc.json" ] && [ "$(cat "$(rec develop)" 2>/dev/null)" = "$devrec" ] \
  && ok "and develop, its whole-suite record and the intent record are as they were" || no "resume moved: $(diff <(echo "$before") <(refs)) $(cat "$(rec develop)")"
cp "$T/fc.keep" "$(rec feature_fc)"
out=$($F finish fc --expect-tree "$(tree "$d0")" --plan "$rb" --approved go 2>&1); rc=$?
[ $rc = 1 ] && refused merge-tree-unexpected "feature finish" "$out" && [ "$(refs)" = "$before" ] && [ -f "$INTENT/app-feature-fc.json" ] \
  && ok "the completion with another --expect-tree is refused (merge-tree-unexpected), nothing moved" || no "resume expect mismatch: rc=$rc $out"
out=$($F finish fc --expect-tree "$fct" --plan "$rcc" --approved go 2>&1); rc=$?
[ $rc = 0 ] && [ "$(rev "$R" develop)" = "$m" ] && [ "$(tree develop)" = "$fct" ] && [ ! -e "$INTENT/app-feature-fc.json" ] && [ "$(rev "$R" feature/fc)" = none ] \
  && jq -e --arg s "$m" --arg t "$fct" '.sha == $s and .tree == $t' "$(rec develop)" >/dev/null \
  && ok "the completion with the matching tree moves develop to what origin has and carries the record" || no "resume match: rc=$rc $out"

[ "$fail" = 0 ] && echo "all expect-tree tests passed"
exit "$fail"
