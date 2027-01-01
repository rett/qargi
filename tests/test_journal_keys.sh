#!/usr/bin/env bash
# The lines of the ref journal ($QARGI_STATE/ref-journal.jsonl) whose repo is of the older form: before the journal was keyed by the common Git directory, its
# writers wrote the resolved path of the project's checkout (repo.path). Every reader takes such a line as one of this repository while the path is a work tree
# of it today (lib/journal_keys.py): local verify and local clean of a run prepared before, the deletion steps of feature finish and branch prune, ref note,
# ref record --deleted and lib/merged.py. A line of another repository is never read: a clone at another path, a repository nested in the work tree, a path
# that the other merely starts with, a path that is gone, a bare repository's parent, a symlink as it was written; nor when git's own variables (GIT_DIR, as in
# an alias or a hook) name this repository while another stands at the path. Run: bash tests/test_journal_keys.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export QARGI_LEAD=lead HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm QARGI_PROJECT=app
export GIT_AUTHOR_NAME=lead GIT_AUTHOR_EMAIL=lead@example.net GIT_COMMITTER_NAME=lead GIT_COMMITTER_EMAIL=lead@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr"
J=$T/s/ref-journal.jsonl; Z=0000000000000000000000000000000000000000
A=$T/app; git init -q -b master "$A"; git init -q --bare "$T/origin.git"
mkdir -p "$A/internal"; echo 0.1.0 > "$A/VERSION"; printf '# Changelog\n\n## [Unreleased]\n\n- a change\n' > "$A/CHANGELOG.md"; echo a > "$A/internal/a.go"
git -C "$A" add -A && git -C "$A" commit -q -m base && git -C "$A" branch develop && git -C "$A" remote add origin "$T/origin.git" && git -C "$A" push -q origin master develop
git -C "$A" checkout -q -b parked
jq -n --arg p "$A" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
F="$DA feature"
C=$(readlink -f "$A/.git"); RA=$(readlink -f "$A")   # the key of today, and the one the writers wrote before
sha() { git -C "$A" rev-parse -q --verify "$1" 2>/dev/null || echo "$Z"; }
jn() { if [ -f "$J" ]; then wc -l < "$J"; else echo 0; fi; }
jhas() { [ -f "$J" ] && jq -Rc --arg r "$1" --arg o "$2" --arg n "$3" 'fromjson? | select((.ref | endswith($r)) and .old == $o and .new == $n)' "$J" | grep -q .; }
# gitstep REF-SUFFIX OLD NEW: the journal holds a step OLD -> NEW of that local branch that a deleting verb wrote for a commit made with git
gitstep() { jq -Re --arg r "$1" --arg o "$2" --arg n "$3" 'fromjson? | select((.ref | endswith($r)) and .old == $o and .new == $n and ((.why // "") | test("with git")) and (has("remote") | not))' "$J" >/dev/null 2>&1; }
mkrun() { $DA local prepare --done true --repo "$A" --base "${2:-develop}" --slug "$1" --scratch "$T/scr" | sed -n 's/^RUN=//p'; }
fresh() {
  local r out; r=$(mkrun "$1")
  out=$(QARGI_VERIFY_REFS_ONLY=1 $DA local verify "$r" 2>&1) || no "(setup) $1 does not pass the untouched refs check: $out"
  echo "$r"
}
hand() { git -C "$A" commit-tree -p "$1" -m "by hand" "$1^{tree}"; }
task() { # branch file text: a branch of one commit cut from develop, made with git
  local w; git -C "$A" branch "$1" develop; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$A" worktree add -q "$w" "$1"
  echo "$3" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "task $1"; git -C "$A" worktree remove --force "$w"; task_pass "$A" "$1"
}
byhand() { # branch file: a commit on the branch, made with git
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$A" worktree add -q "$w" "$1"
  echo "$2" > "$w/$2"; git -C "$w" add -A; git -C "$w" commit -q -m "by hand: $2"; git -C "$A" worktree remove --force "$w"
}
approve() { local p t; p=$("$@" 2>&1); printf '%s\n' "$p" > "$T/plan"; t=$(tok <<<"$p"); [ -n "$t" ] || { printf '%s\n' "$p"; return 1; }; "$@" --plan "$t" --approved go 2>&1; }
# oldform: every line of the journal so far as the writers wrote it before the journal was keyed by the common directory: repo is the resolved checkout
oldform() { jq -c --arg c "$C" --arg a "$RA" 'if .repo == $c then .repo = $a else . end' "$J" > "$J.new" && mv "$J.new" "$J"; }
newlines() { jq -r --arg c "$C" 'select(.repo == $c) | .ref' "$J" | wc -l; }

# --- a run prepared before: a finish journaled in the older form, then one journaled today; the chain of develop runs through both
$F start ka >/dev/null 2>&1; task agent/ka1 ka1.txt one; $F merge ka agent/ka1 >/dev/null 2>&1 || no "(setup) merge ka"
git -C "$A" branch -D agent/ka1 >/dev/null; $F verify ka >/dev/null 2>&1 || no "(setup) verify ka"
R1=$(fresh r-verify); R2=$(fresh r-clean); d0=$(sha develop)
out=$(approve $F finish --without-review ka) || no "(setup) finish ka: $out"
d1=$(sha develop); oldform
[ "$d1" != "$d0" ] && [ "$(newlines)" = 0 ] && jq -e --arg a "$RA" 'select(.repo == $a and .remote == "origin" and .ref == "refs/heads/develop")' "$J" >/dev/null \
  && ok "(setup) the first finish, its push of develop and the deletion of feature/ka are journaled in the older form" || no "(setup) old form: $(tail -n 3 "$J")"
$F start kb >/dev/null 2>&1; task agent/kb1 kb1.txt one; $F merge kb agent/kb1 >/dev/null 2>&1 || no "(setup) merge kb"
git -C "$A" branch -D agent/kb1 >/dev/null; $F verify kb >/dev/null 2>&1 || no "(setup) verify kb"
out=$(approve $F finish --without-review kb) || no "(setup) finish kb: $out"
d2=$(sha develop)
[ "$d2" != "$d1" ] && [ "$(newlines)" -gt 0 ] && jhas develop "$d1" "$d2" && ok "(setup) the second finish is journaled with the key of today, from where the older lines left develop" || no "(setup) new form: $(tail -n 3 "$J")"
out=$($DA local verify "$R1" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "develop moved by qargi feature finish" <<<"$out" && grep -q "develop on origin moved by qargi feature finish" <<<"$out" \
  && grep -q "feature/ka deleted by qargi feature finish" <<<"$out"; } \
  && ok "local verify of a run prepared before follows develop from lines of the older form into lines of today, and accepts and names the deletion of feature/ka and the push of develop journaled in the older form" \
  || no "verify across the two forms: rc=$rc $out"
echo '{}' > "$R2/out/manifest.json"; out=$($DA local clean "$R2" 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$R2" ] && grep -q "accepted, the lead's own move: develop moved by qargi feature finish" <<<"$out" \
  && grep -q "accepted, the lead's own move: develop on origin moved by qargi feature finish" <<<"$out" \
  && grep -q "accepted, the lead's own move: feature/ka deleted by qargi feature finish" <<<"$out"; } \
  && ok "plain local clean of a run prepared before accepts the same moves and names them" || no "clean across the two forms: rc=$rc $out"

# --- the deletion steps: lines of the older form are the branch's own, so the steps they hold are not journaled again as made with git, and those after them are
$F start kc >/dev/null 2>&1; c0=$(sha feature/kc)
task agent/kc1 kc1.txt one; task agent/kd1 kd1.txt one; $DA ref note agent/kc1 agent/kd1 >/dev/null 2>&1 || no "(setup) note agent/kc1 and agent/kd1"
k0=$(sha agent/kc1); kd0=$(sha agent/kd1)
$F merge kc agent/kc1 >/dev/null 2>&1 || no "(setup) merge kc"; c1=$(sha feature/kc)
task agent/ke ke.txt one; $DA ref note agent/ke >/dev/null 2>&1 || no "(setup) note agent/ke"; e0=$(sha agent/ke)   # not merged: prune keeps it
task agent/kf kf.txt one; $DA ref note agent/kf >/dev/null 2>&1 || no "(setup) note agent/kf"; f0=$(sha agent/kf)
oldform
R3=$(fresh r-steps)
byhand agent/kd1 kd2.txt; kd1=$(sha agent/kd1)
w=$(mktemp -d "$T/w.XXXXXX"); git -C "$A" worktree add -q "$w" feature/kc   # the lead merges agent/kd1 into the feature with git: no line of today for feature/kc
git -C "$w" merge -q --no-ff -m "merged by hand" agent/kd1 || no "(setup) merge agent/kd1 by hand"; git -C "$A" worktree remove --force "$w"
c2=$(sha feature/kc); $F verify kc >/dev/null 2>&1 || no "(setup) verify kc"
n=$(jn); out=$(approve $F finish --without-review kc) || no "(setup) finish kc: $out"; plan=$(cat "$T/plan")
grep -qF "journal: takes 1 commit made with git on feature/kc (${c1:0:7}..${c2:0:7})" <<<"$plan" && ! grep -q "no step will be journaled for feature/kc" <<<"$plan" \
  && ok "the plan of feature finish counts only the commit made with git after the lines of the older form" || no "finish plan: $(grep 'journal:' <<<"$plan")"
gitstep feature/kc "$c1" "$c2" && ! gitstep feature/kc "$c0" "$c1" && ! grep -q "does not lead to" <<<"$out" \
  && [ "$(jq -c 'select((.why // "") | test("with git"))' <(tail -n +"$((n + 1))" "$J") | wc -l)" = 1 ] \
  && ok "feature finish journals that one commit as made with git, not the merge an older line holds, and says nothing of a journal that does not lead to the tip" \
  || no "finish steps: $out $(tail -n +"$((n + 1))" "$J")"
n=$(jn); out=$(approve $DA branch prune) || no "(setup) prune: $out"; plan=$(cat "$T/plan")
{ grep -q "^deleted agent/kc1$" <<<"$out" && grep -q "^deleted agent/kd1$" <<<"$out" && jhas agent/kc1 "$k0" "$Z" && jhas agent/kd1 "$kd1" "$Z" && ! grep -q "does not lead to" <<<"$out" \
  && grep -qF "journal: takes 1 commit made with git on agent/kd1 (${kd0:0:7}..${kd1:0:7})" <<<"$plan" && ! grep -q "journal: .* on agent/kc1" <<<"$plan" \
  && gitstep agent/kd1 "$kd0" "$kd1" && [ "$(jq -c 'select((.why // "") | test("with git"))' <(tail -n +"$((n + 1))" "$J") | wc -l)" = 1 ]; } \
  && ok "branch prune deletes agent branches noted in the older form: no step for the one the note leads to, one for the commit made with git on the other" || no "prune: $out $(tail -n +"$((n + 1))" "$J")"
out=$($DA local verify "$R3" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -qF "feature/kc deleted by qargi feature finish (1 commit made with git, taken by the verb)" <<<"$out" \
  && grep -qF "agent/kd1 deleted by qargi branch prune (1 commit made with git, taken by the verb)" <<<"$out" && grep -q "agent/kc1 deleted by qargi branch prune$" <<<"$out"; } \
  && ok "a run prepared before the commits made with git verifies and names each verb with the commits it took" || no "verify after the steps: rc=$rc $out"
# --- ref note and ref record see an earlier note of the older form
byhand agent/ke more.txt; e1=$(sha agent/ke)
out=$($DA ref note agent/ke 2>&1); rc=$?
[ $rc = 0 ] && grep -qF "noted agent/ke: ${e0:0:12} to ${e1:0:12} (after your earlier note)" <<<"$out" && jhas agent/ke "$e0" "$e1" \
  && ok "ref note continues from an earlier note journaled in the older form" || no "ref note: rc=$rc $out"
byhand agent/kf more.txt; f1=$(sha agent/kf); git -C "$A" branch -D agent/kf >/dev/null
out=$($DA ref record --deleted agent/kf "$f1" --why "deleted by hand" 2>&1); rc=$?
[ $rc = 0 ] && gitstep agent/kf "$f0" "$f1" && jhas agent/kf "$f1" "$Z" && ! grep -q "does not lead to" <<<"$out" \
  && ok "ref record --deleted takes the commit made with git after a note of the older form, then the deletion" || no "ref record --deleted: rc=$rc $out $(grep agent/kf "$J")"

# --- lib/merged.py: a rewrite and a review apply journaled in the older form are this repository's
mkdir -p "$T/ms"; hc=$(hand develop); dv=$(sha develop)
jq -nc --arg r "$RA" --arg o "$hc" --arg n "$dv" '{verb:"ref:rewrite", repo:$r, ref:"refs/heads/agent/m", old:$o, new:$n}' > "$T/ms/ref-journal.jsonl"
python3 -I "$ROOT/lib/merged.py" "$A" "$hc" --state "$T/ms" && ok "merged.py follows a rewrite journaled in the older form" || no "merged.py ignored the older rewrite"
jq -nc --arg r "$RA" --arg n "$hc" '{verb:"review:apply", repo:$r, ref:"refs/heads/agent/m", old:"", new:$n}' > "$T/ms/ref-journal.jsonl"
python3 -I "$ROOT/lib/merged.py" "$A" "$dv" --state "$T/ms" --branch agent/m; rc=$?
[ $rc = 1 ] && ok "merged.py takes the tip of a review apply journaled in the older form over the run's own" || no "merged.py ignored the older review apply: rc=$rc"

# --- the advice of local clean for a branch rewritten by hand (rewrite_hint, taken from lib/local.sh) reads a review apply of the older form
{ sed -n '/^git_common() {/,/^}/p; /^journal_old_keys() {/,/^}/p; /^JOURNAL_REPO_JQ=/p' "$ROOT/lib/lib.sh"; sed -n '/^jq_exact() {.*}$/p; /^rewrite_hint() {/,/^}/p' "$ROOT/lib/local.sh"; } > "$T/rh.sh"
rx=$(hand develop); ry=$(git -C "$A" commit-tree -p develop -m "reworded by hand" "develop^{tree}"); git -C "$A" branch agent/rw "$ry"
hint() { jq -nc --arg r "$1" --arg n "$rx" '{verb:"review:apply", repo:$r, ref:"refs/heads/agent/rw", old:"", new:$n}' > "$T/ms/ref-journal.jsonl"
  DA_STATE=$T/ms QARGI_TOOL=$ROOT bash -c '. "$1"; rewrite_hint "$2" agent/rw "$3"' _ "$T/rh.sh" "$A" "$rx"; }
grep -qF "agent/rw is at $ry, not at the tip $rx that review apply journaled" <<<"$(hint "$RA")" && [ -z "$(hint "$RA/nested")" ] \
  && ok "the advice of local clean for a branch rewritten by hand reads a review apply of the older form, and not one of a nested repository" || no "rewrite_hint: [$(hint "$RA")] [$(hint "$RA/nested")]"
git -C "$A" branch -D agent/rw >/dev/null

# --- the keys: which paths are this repository's and which are not
keys() { python3 -I "$ROOT/lib/journal_keys.py" old "$1"; }
git clone -q "$A" "$T/app2"; git init -q "$A/nested"; git -C "$A/nested" commit -q --allow-empty -m n
ln -s "$A" "$T/link"; git -C "$A" worktree add -q --detach "$T/wt" develop; WT=$(readlink -f "$T/wt")
git -C "$T/origin.git" worktree add -q --detach "$T/bwt" develop; BWT=$(readlink -f "$T/bwt")
# has KEYS PATH: the JSON array KEYS holds PATH
has() { jq -e --arg p "$2" 'index([$p]) != null' <<<"$1" >/dev/null; }
ka=$(keys "$A")
has "$ka" "$RA" && has "$ka" "$WT" && ! has "$ka" "$C" && ! has "$ka" "$RA/nested" && [ "$(keys "$T/link")" = "$ka" ] && [ "$(keys "$T/wt")" = "$ka" ] \
  && ok "the keys of the older form are the resolved main work tree and its linked work tree, the same from each of them and through a symlink, and not the nested repository" || no "keys of app: $ka / $(keys "$T/link") / $(keys "$T/wt")"
[ "$(keys "$T/app2")" = "$(jq -cn --arg a "$(readlink -f "$T/app2")" '[$a]')" ] && [ "$(keys "$A/nested")" = "$(jq -cn --arg a "$RA/nested" '[$a]')" ] \
  && ok "a clone at a path that starts with the same text and a repository nested in the work tree have only their own" || no "keys of app2 and nested: $(keys "$T/app2") $(keys "$A/nested")"
[ "$(keys "$T/origin.git")" = "$(jq -cn --arg w "$BWT" '[$w]')" ] && ok "a bare repository has no key of the older form but its linked work tree" || no "keys of the bare: $(keys "$T/origin.git")"
rm -rf "$T/wt"; git init -q "$T/wt"
ka=$(keys "$A"); has "$ka" "$RA" && ! has "$ka" "$WT" && ok "a linked work tree that is gone, and another repository at its path, are not keys" || no "keys after the work tree went: $ka"
rm -rf "$T/wt"; git -C "$A" worktree prune; git -C "$A" worktree add -q --detach "$A/inner" develop; ki=$(keys "$A"); rm -rf "$A/inner"; mkdir "$A/inner"
ka=$(keys "$A"); has "$ki" "$RA/inner" && has "$ka" "$RA" && ! has "$ka" "$RA/inner" \
  && ok "a plain directory inside the main work tree, at the path of a linked work tree git still lists, is no key" || no "keys with a plain directory: $ki / $ka"
mkdir "$A/inner/.git"; ka=$(keys "$A"); has "$ka" "$RA" && ! has "$ka" "$RA/inner" && ok "nor is it with an empty .git, which git passes over for the repository above" || no "keys with an empty .git: $ka"
rm -rf "$A/inner"
git init -q --separate-git-dir "$T/sep.gitdir" "$T/sep"; git -C "$T/sep" commit -q --allow-empty -m s
[ "$(keys "$T/sep")" = "$(jq -cn --arg a "$(readlink -f "$T/sep")" '[$a]')" ] \
  && ok "a main work tree whose Git directory lies elsewhere, which git worktree list names by that directory, is a key" || no "keys of a separate Git directory: $(keys "$T/sep")"
keys "$T/none" >/dev/null 2>&1; [ $? = 1 ] && [ -z "$(keys "$T/none" 2>/dev/null)" ] && ok "a directory that is no repository has no keys (exit 1)" || no "keys of no repository"

# --- a foreign line never explains a move: the hand move of zz, then lines that would explain it, keyed by other repositories
git -C "$A" branch zz develop; R4=$(fresh r-foreign); z0=$(sha zz); z1=$(hand zz); git -C "$A" update-ref refs/heads/zz "$z1" "$z0"
for r in "$(readlink -f "$T/app2")" "$RA/nested" "$T/link" "$T" "$(readlink -f "$T/origin.git")/.." "$RA/" "$WT"; do
  jq -nc --arg r "$r" --arg o "$z0" --arg n "$z1" --argjson e "$(date +%s)" '{epoch:$e, verb:"feature:merge", project:"app", repo:$r, ref:"refs/heads/zz", old:$o, new:$n}' >> "$J"
done
out=$($DA local verify "$R4" 2>&1); rc=$?
[ $rc != 0 ] && grep -q "zz.*(not in the lead's ref journal)" <<<"$out" \
  && ok "verify refuses the move of zz that only lines of other repositories, of a gone work tree and of an unresolved path would explain" || no "foreign lines: rc=$rc $out"
jq -nc --arg r "$RA" --arg o "$z0" --arg n "$z1" --argjson e "$(date +%s)" '{epoch:$e, verb:"feature:merge", project:"app", repo:$r, ref:"refs/heads/zz", old:$o, new:$n}' >> "$J"
out=$($DA local verify "$R4" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "zz moved by qargi feature merge" <<<"$out" && ok "and accepts it from the line of this repository's work tree" || no "own old line: rc=$rc $out"
git -C "$A" worktree prune; git -C "$T/origin.git" worktree remove --force "$T/bwt"

# --- the caller's environment names a repository (GIT_DIR and its like), as git's own does for an alias or a hook that runs in a linked work tree: a listed path
# is still judged by what stands there. $CW is the path of a linked work tree removed by hand, which git still lists, and holds a clone of the repository now
git -C "$A" worktree add -q --detach "$T/lw" develop; LW=$(readlink -f "$T/lw")
git -C "$A" worktree add -q --detach "$T/cw" develop; CW=$(readlink -f "$T/cw"); rm -rf "$T/cw"; git clone -q "$A" "$T/cw"
# oldline REPO REF OLD NEW: a line of the older form
oldline() { jq -nc --arg r "$1" --arg f "refs/heads/$2" --arg o "$3" --arg n "$4" --argjson e "$(date +%s)" '{epoch:$e, verb:"feature:merge", project:"app", repo:$r, ref:$f, old:$o, new:$n}' >> "$J"; }
git -C "$A" config alias.q "!$DA"; git -C "$A" config alias.showdir '!printf "%s\n" "${GIT_DIR:-}"'
alias_q() { git -C "$LW" q "$@"; }
hook_q() { # the same from a pre-commit hook of a commit in the linked work tree; the hook fails, so nothing is committed. Its exit status is qargi's
  { printf '#!/usr/bin/env bash\nprintf "%%s\\n" "${GIT_DIR:-}" > %q\n' "$T/hook.dir"; printf '%q ' "$DA" "$@"; printf '\necho "$?" > %q; exit 1\n' "$T/hook.rc"; } > "$A/.git/hooks/pre-commit"
  chmod 755 "$A/.git/hooks/pre-commit"; rm -f "$T/hook.rc"
  git -C "$LW" commit -q --allow-empty -m "from a hook" 2>&1; rm -f "$A/.git/hooks/pre-commit"; return "$(cat "$T/hook.rc" 2>/dev/null || echo 99)"
}
vars_q() { GIT_DIR=$C GIT_WORK_TREE=$CW $DA "$@"; }
mkdir -p "$A/.git/hooks"; hook_q version >/dev/null
[ "$(git -C "$LW" showdir)" = "$C/worktrees/lw" ] && [ "$(cat "$T/hook.dir")" = "$C/worktrees/lw" ] && git -C "$A" worktree list --porcelain | grep -Fxq "worktree $CW" \
  && ok "(setup) git exports GIT_DIR to an alias and to a hook in a linked work tree, and still lists the path where a clone stands now" || no "(setup) GIT_DIR: [$(git -C "$LW" showdir)] [$(cat "$T/hook.dir")]"
# a run for each case: a verify or a clean that accepts the move leaves nothing for the next one to refuse
git -C "$A" branch zenv develop; declare -A RE=()
for c in va vv ch cv own-v own-c; do RE[$c]=$(mkrun "r-env-$c"); echo '{}' > "${RE[$c]}/out/manifest.json"; done
z0=$(sha zenv); z1=$(hand zenv); git -C "$A" update-ref refs/heads/zenv "$z1" "$z0"; oldline "$CW" zenv "$z0" "$z1"
for c in "va alias_q" "vv vars_q"; do
  read -r r how <<<"$c"; out=$($how local verify "${RE[$r]}" 2>&1); rc=$?
  [ $rc = 2 ] && grep -q "zenv.*(not in the lead's ref journal)" <<<"$out" \
    && ok "verify ($how) refuses a move that only a line of the clone at a listed path would explain" || no "verify ($how) of a foreign line: rc=$rc $out"
done
for c in "ch hook_q" "cv vars_q"; do
  read -r r how <<<"$c"; out=$($how local clean "${RE[$r]}" 2>&1); rc=$?
  [ $rc = 1 ] && [ -d "${RE[$r]}" ] && ! grep -q "accepted, the lead's own move" <<<"$out" && ok "plain clean ($how) refuses it as well and keeps the run" || no "clean ($how) of a foreign line: rc=$rc $out"
done
# envkeys VAR=VALUE...: the keys of the repository, asked with these variables
envkeys() { env "$@" python3 -I "$ROOT/lib/journal_keys.py" old "$A"; }
for e in "GIT_DIR=$C" "GIT_DIR=$C/worktrees/lw" "GIT_COMMON_DIR=$C" "GIT_DIR=$C GIT_WORK_TREE=$CW" "GIT_DIR=$C/worktrees/cw GIT_COMMON_DIR=$C"; do
  read -ra ev <<<"$e"; ka=$(envkeys "${ev[@]}")
  has "$ka" "$RA" && has "$ka" "$LW" && ! has "$ka" "$CW" && ok "the keys are the main and the linked work tree, not the clone, with ${e//$T/T}" || no "keys with $e: $ka"
done
git -C "$A" config core.worktree "$T/app2"; ka=$(envkeys "GIT_DIR=$C"); git -C "$A" config --unset core.worktree
has "$ka" "$LW" && ! has "$ka" "$(readlink -f "$T/app2")" && ok "nor is a clone that core.worktree of the repository names, with GIT_DIR" || no "keys with core.worktree: $ka"
# the repository's own older lines are read all the same: one keyed by the linked work tree the command runs in, one by the main work tree
oldline "$LW" zenv "$z0" "$z1"; out=$(alias_q local verify "${RE[own-v]}" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "zenv moved by qargi feature merge" <<<"$out" && ok "verify started from an alias reads the older line of the linked work tree it runs in" || no "own older line from an alias: rc=$rc $out"
z2=$(hand zenv); git -C "$A" update-ref refs/heads/zenv "$z2" "$z1"; oldline "$RA" zenv "$z1" "$z2"
out=$(hook_q local clean "${RE[own-c]}" 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "${RE[own-c]}" ] && grep -q "accepted, the lead's own move: zenv moved by qargi feature merge" <<<"$out" \
  && ok "plain clean started from a hook reads the older lines of both work trees" || no "own older lines from a hook: rc=$rc $out"
git -C "$A" config --unset alias.q; git -C "$A" config --unset alias.showdir; rm -rf "$T/cw"; git -C "$A" worktree prune

rm -rf "$T"
exit $fail
