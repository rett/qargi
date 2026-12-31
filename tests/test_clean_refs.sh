#!/usr/bin/env bash
# Which changed refs verify and clean of a finished run accept, beyond the lead's own moves (tests/test_local.sh, tests/test_journal.sh) and the answers a run froze at
# prepare (tests/test_runs_close.sh).
# 1. The refs compared are those of the run's own repository, whatever repository, refs or history the caller's Git variables name.
# 2. A plain clean of a finished run accepts changes of refs that a tool keeps in a namespace of its own when the answer runs.owned_refs of today names them and
#    equals the copy recorded when the lead set it (lib/owned_approval.py): real runs of a stub runtime started by qargi local run, one refusal for each way the answer
#    can be there without the lead having set it, the namespaces it never covers, the kinds of runs it does not reach, and the bulk forms.
# Run: bash tests/test_clean_refs.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
umask 077
SRC=$PWD; T=$(mktemp -d); fail=0
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
DA=$SRC/bin/qargi
export QARGI_LEAD=lead HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm TMPDIR=$T/tmp QARGI_PROJECT=app
export GIT_AUTHOR_NAME=lead GIT_AUTHOR_EMAIL=lead@example.net GIT_COMMITTER_NAME=lead GIT_COMMITTER_EMAIL=lead@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr" "$T/scr2" "$T/scr3" "$T/scr4" "$T/scr5" "$T/scr6" "$T/tmp" "$T/s"
A=$T/app; F=$T/c/projects/app.json
make_repo "$A" || no "(setup) the repository"
hand() { git -C "$A" commit-tree -p "$1" -m "$2" "$1^{tree}"; }
jq -n --arg p "$A" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/example/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$F"
# prepared QARGI local prepare ARGS...: the prepare of a run a case only starts from, made once for one input (tests/prepared_run.py)
prepared() { python3 "$ROOT/tests/prepared_run.py" "$T/.prepared" "$@"; }
mkrun() { # SLUG [SCRATCH] -> a run of the lead's own session, verified, with nothing left to merge
  local r; r=$(prepared --also "echo '{}' > \"\$RUN/out/manifest.json\"; echo r > \"\$RUN/out/report.md\"; $DA local verify \"\$RUN\" >/dev/null 2>&1" \
    "$DA" local prepare --repo "$A" --base develop --slug "$1" --scratch "${2:-$T/scr}" 2>/dev/null) || no "(setup) the run $1 does not verify" >&2
  r=$(sed -n 's/^RUN=//p' <<<"$r")
  echo "$r"
}
there() { if [ -d "$1" ]; then echo kept; else echo gone; fi; }

# --- 1. the caller's Git variables
R=$(mkrun env); cp -r "$A/.git" "$T/old.git"
git -C "$A" update-ref refs/tool/check-env develop
out=$($DA local clean "$R" 2>&1); rc=$?
[ $rc != 0 ] && [ "$(there "$R")" = kept ] && ok "(setup) clean refuses the run for the changed ref" || no "setup, changed ref: rc=$rc $out"
for v in GIT_DIR GIT_COMMON_DIR; do
  out=$(env "$v=$T/old.git" "$DA" local verify "$R" 2>&1); rc=$?
  [ $rc = 2 ] && grep -q "ref created: refs/tool/check-env" <<<"$out" && ok "verify with $v at an older copy of the repository still finds it" || no "verify under $v: rc=$rc $out"
done
for v in "GIT_DIR=$T/old.git" "GIT_COMMON_DIR=$T/old.git" "GIT_REFERENCE_BACKEND=files://$T/old.git" "GIT_NAMESPACE=other" "GIT_WORK_TREE=$T"; do
  [ -d "$R" ] || { R=$(mkrun "env${RANDOM}"); git -C "$A" update-ref "refs/tool/check-env$RANDOM" develop; }
  out=$(env "$v" "$DA" local clean "$R" 2>&1); rc=$?
  [ $rc != 0 ] && [ "$(there "$R")" = kept ] && ok "clean with ${v%%=*} set keeps the run too" || no "clean under $v: rc=$rc run $(there "$R"): $out"
done
[ -d "$R" ] || R=$(mkrun env2)
out=$(env "GIT_DIR=$T/old.git" "$DA" local clean --stale 0 --yes --scratch "$T/scr" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(there "$R")" = kept ] && ok "clean --stale --yes with GIT_DIR set keeps it" || no "stale under GIT_DIR: rc=$rc run $(there "$R"): $out"
# prepare too: the base, the refs and the clone are of the repository --repo names
git -C "$T/old.git" update-ref refs/tool/only-old develop
R3=$(env "GIT_DIR=$T/old.git" "$DA" local prepare --repo "$A" --base develop --slug envprep --scratch "$T/scr2" 2>"$T/e" | sed -n 's/^RUN=//p')
git -C "$A" for-each-ref --format='local %(refname) %(objectname)' | LC_ALL=C sort > "$T/want"
[ -n "$R3" ] && grep '^local' "$R3/refs.before" | cmp -s - "$T/want" && ok "prepare with GIT_DIR set records the refs of the repository it is given" || no "prepare under GIT_DIR: $(cat "$T/e") $(diff "$T/want" "$R3/refs.before")"
OLDC=$(git -C "$A" rev-parse develop); NEWC=$(hand "$OLDC" newer); git -C "$A" update-ref refs/heads/develop "$NEWC"
R4=$(env "GIT_DIR=$T/old.git" "$DA" local prepare --repo "$A" --base develop --slug envbase --scratch "$T/scr2" 2>"$T/e" | sed -n 's/^RUN=//p')
[ -n "$R4" ] && [ "$(jq -r .prepared.base_sha "$T/s/attempts/${R4##*/}/state.json")" = "$NEWC" ] && ok "and its base commit" || no "base under GIT_DIR: $(cat "$T/e")"
git -C "$A" update-ref refs/heads/develop "$OLDC"
R2=$(mkrun envok "$T/scr2")
out=$(env "GIT_DIR=$T/old.git" "$DA" local clean "$R2" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(there "$R2")" = gone ] && ok "and a run with unchanged refs is cleaned, whatever GIT_DIR says" || no "unchanged refs under GIT_DIR: rc=$rc $out"

# --- 2. the answer of today
# a copy of the tool with a stub runtime that qargi local run starts: only such a run has a record that its member ended
TOOL=$T/tool; mkdir -p "$TOOL"; copy_tool "$SRC" "$TOOL"; DA=$TOOL/bin/qargi
# shellcheck source=fakeprov.sh
. "$ROOT/tests/fakeprov.sh"
fake_command_runtime "$SRC" "$TOOL" fakerun '.dispatch.argv[0] = "fakerun" | .dispatch.hidden_paths.prefixes = ["'"$T"'/hidden"] | .capabilities.per_dispatch_model_override.verified_on = "2026-11-02"'
export PATH=$TOOL/stubs:$PATH; mkdir -p "$HOME/.fakerun-members"; python3 "$ROOT/tests/dummy_signin.py" > "$HOME/.fakerun-members/auth.json"
B=$T/tooled; make_repo "$B"; BASE=$(git -C "$B" rev-parse develop); PAT='["refs/tool/check-*"]'
bans() { # the answers of the project, with an id, and no runs.owned_refs
  jq -n --arg p "$B" '{schema:1, project:"app", id:"0123456789abcdef0123456789abcdef", methodology:"gitflow", repo:{url:"https://github.com/example/app", path:$p, long_lived:["master","develop"]},
    test_command:"true", roles:{build:{base:"develop",effort:"high",push:{mode:"none"}}}, models:{provider:{local:"fakerun"}}, memory:{}, budget_cents:500}' > "$F"
  pin_stubs "$TOOL" "$F"
}
bans; rm -rf "$T/s"; mkdir -p "$T/s"
tooled() { # SLUG [SCRATCH] [open] -> a run whose member local run started and saw end, verified, and closed as taken in by hand (left open with a third word)
  local r out; r=$($DA local prepare --repo "$B" --base develop --slug "$1" --scratch "${2:-$T/scr}" 2>/dev/null | sed -n 's/^RUN=//p')
  printf 'TASK: change the thing\nDONE: it is changed\n' > "$r/task.md"
  out=$($DA local run "$r" 2>&1) || no "(setup) local run of $1: $out" >&2
  [ -f "$r/out/manifest.json" ] || echo '{}' > "$r/out/manifest.json"
  [ -f "$r/out/report.md" ] || echo r > "$r/out/report.md"
  mkdir -p "$r/out/patches"; ls "$r"/out/patches/*.patch >/dev/null 2>&1 || git -C "$r/clone" format-patch -q --binary -o "$r/out/patches" "$BASE"..HEAD
  out=$($DA local verify "$r" 2>&1) || no "(setup) verify of $1: $out" >&2
  [ -n "${3:-}" ] || out=$($DA local close "$r" --applied-by-am 2>&1) || no "(setup) close of $1: $out" >&2
  echo "$r"
}
ends() { printf '%s' "$(git -C "$B" commit-tree -p "$BASE" -m "$1" "$BASE^{tree}")"; }
OLD1=$(ends one); OLD2=$(ends two); NEW2=$(ends three)
before() { git -C "$B" update-ref refs/tool/check-gone "$OLD1"; git -C "$B" update-ref refs/tool/check-moved "$OLD2"; git -C "$B" for-each-ref --format='%(refname)' refs/tool | grep new | while read -r r; do git -C "$B" update-ref -d "$r"; done; }
after() { git -C "$B" update-ref -d refs/tool/check-gone; git -C "$B" update-ref refs/tool/check-moved "$NEW2"; git -C "$B" update-ref refs/tool/check-new "$BASE"; }
# from outside a run: these verbs refuse a member's directory, and a member runs these tests in its clone
lead() ( cd / && "$DA" "$@" )
setans() { lead project set app runs.owned_refs "$1" 2>&1; }
member_write() { jq --argjson p "$1" '.runs = {owned_refs: $p}' "$F" > "$F.m" && mv "$F.m" "$F"; }   # what a member without the sandbox can do: write the file, not the state
refused() { # RUN TEXT WHAT: a plain clean refuses, keeps the run and says TEXT
  local out rc; out=$($DA local clean "$1" 2>&1); rc=$?
  [ $rc != 0 ] && [ "$(there "$1")" = kept ] && grep -qF -- "$2" <<<"$out" && ok "clean refuses: $3" || no "clean, $3: rc=$rc run $(there "$1"): $out"
}
NOTE='qargi: note: the answer runs.owned_refs of today was not used: '
KEEP='the refs of the repository changed or could not be compared: keep'
before
R=$(tooled first); RV=$(tooled opened "$T/scr3" open); RS=$($DA local prepare --repo "$B" --base develop --slug never --scratch "$T/scr3" 2>/dev/null | sed -n 's/^RUN=//p')
echo '{}' > "$RS/out/manifest.json"; echo r > "$RS/out/report.md"; $DA local verify "$RS" >/dev/null 2>&1 || no "(setup) verify of the run never started"
$DA local close "$RS" --applied-by-am >/dev/null 2>&1 || no "(setup) close of the run never started"
RL=$(tooled legacy "$T/scr3")
RA=$(tooled applied "$T/scr4"); RT=$(tooled stale "$T/scr5")
jq -e '.attempts[-1].dispatch.ended != null' "$T/s/attempts/${R##*/}/state.json" >/dev/null && ok "(setup) the record of the run says that its member ended" || no "setup: the dispatch: $(find "$T/s/attempts/${R##*/}")"
after
refused "$R" "$KEEP" "no answer at all"
SET='qargi project set app runs.owned_refs JSON (qargi help local clean)'
APPROVE="; if you know every ref the answer names as the refs of another tool, approve it: "
OPEN='changed ref(s) outside refs/heads, refs/tags and refs/remotes are named by no pattern of runs.owned_refs. Find out first which tool writes them; refs that are that tool'"'"'s own can be named: '
out=$($DA local clean "$R" 2>&1)
grep -qF "$NOTE" <<<"$out" && no "a note about an answer that is not there" || ok "with no answer it says nothing of one"
grep -qxF "qargi: note: 3 $OPEN$SET" <<<"$out" && ! grep -q "check-" <<<"$out" && ok "but that such refs can be named, once the person knows which tool writes them, and suggests no pattern" || no "note, no answer: $out"
grep -qF "(qargi local verify $R lists the changes; it never reads today's runs.owned_refs, so it keeps reporting refs that clean accepts by it)" <<<"$out" && ok "and that local verify does not read the answer of today" || no "verify named: $out"
refused "$RS" "3 $OPEN$SET. That would count for later runs, not for this one: local run never started a member for the run" "no answer, a run that naming the refs would not help"
jq 'del(.id)' "$F" > "$F.m" && mv "$F.m" "$F"
refused "$R" "3 ${OPEN}qargi project id app, then $SET" "no answer and no project id"
member_write "$PAT"; refused "$R" "${NOTE}the lead has not approved it${APPROVE}qargi project id app, then $SET" "an answer never approved, in a project with no id"
out=$(setans "$PAT"); grep -qxF "not approved for the clean of finished runs: the project has no id. Next: qargi project id app, then $SET" <<<"$out" && ok "project set says that a project with no id needs one first" || no "set with no id: $out"
bans
git -C "$B" update-ref refs/tool/check-new develop; before; git -C "$B" update-ref refs/notes/other "$OLD1"
out=$($DA local clean "$R" 2>&1); rc=$?
[ $rc != 0 ] && ! grep -q "note:" <<<"$out" && ok "a changed ref that no pattern may name brings no such note" || no "refs/notes: rc=$rc $out"
git -C "$B" update-ref -d refs/notes/other; after

member_write "$PAT"
refused "$R" "${NOTE}the lead has not approved it$APPROVE$SET" "a pattern written into the answers file"
bans
jq --argjson p "$PAT" '.project = "aaa" | .id = "00000000000000000000000000000aaa" | .runs = {owned_refs: $p}' "$F" > "$T/c/projects/aaa.json"
refused "$R" "$KEEP" "a decoy project file for the same repository"
out=$(lead project set aaa runs.owned_refs "$PAT" 2>&1)
refused "$R" "$KEEP" "an answer the lead approved for another project of the same repository"
lead project unset aaa runs.owned_refs >/dev/null 2>&1; rm -f "$T/c/projects/aaa.json"

# the lead sets it
out=$(setans "$PAT"); rc=$?
CP=$T/s/approved/owned-refs.json
[ $rc = 0 ] && grep -qxF "approved: a plain qargi local clean of a finished run on $(readlink -f "$B/.git") accepts changes of refs/tool/check-*" <<<"$out" && [ "$(stat -c %a "$CP")" = 600 ] \
  && [ "$(jq -c .projects.app.patterns "$CP")" = "$PAT" ] && ok "project set records the approved copy and says so" || no "set: rc=$rc $out"
cp "$CP" "$T/copy.json"; cp "$F" "$T/approved-answers.json"
out=$($DA local verify "$RV" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "ref created: refs/tool/check-new" <<<"$out" && ! grep -q "answer of today" <<<"$out" && ok "local verify does not use the answer of today" || no "verify: rc=$rc $out"
out=$($DA local close "$RV" --applied-by-am 2>&1); rc=$?
[ $rc != 0 ] && grep -q "ref created: refs/tool/check-new" <<<"$out" && ok "nor does local close" || no "close: rc=$rc $out"
$DA local clean "$RV" --discard >/dev/null 2>&1 || no "(setup) the open run is discarded"
out=$(QARGI_MEMBER_RUN=$R $DA project set app runs.owned_refs "$PAT" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "not available in a member run" <<<"$out" && ok "project set of it is refused in a member run" || no "member set: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=$R python3 -I "$TOOL/lib/owned_approval.py" record app <<<'["refs/other/abc*"]' 2>&1); rc=$?
[ $rc = 2 ] && cmp -s "$CP" "$T/copy.json" && ok "and so is the script that records the copy" || no "member record: rc=$rc $out"

# the record of a run: a member's shell cannot make the lead's verify stand on a ref list of its own
RM=$(tooled member "$T/scr6" open); ST=$T/s/attempts/${RM##*/}/state.json; cp "$ST" "$T/state.json"
git -C "$B" update-ref refs/heads/mine "$OLD1"
{ git -C "$B" for-each-ref --format='local %(refname) %(objectname)'; grep '^remote' "$RM/refs.before"; } | LC_ALL=C sort | jq -Rsc '{refs: .}' > "$T/req.json"   # what verify would read now
locked() ( exec 7>>"$T/s/attempts/.locks/${RM##*/}.lock"; flock -n 7 || exit 9; "$@" < "$T/req.json" 2>&1 )   # holds the run's lock, as any process of the same user can
for how in script shell unmarked; do
  case $how in
    script) out=$(locked env QARGI_MEMBER_RUN="$RM" python3 -I "$TOOL/lib/attempts.py" save-product "$RM");;
    shell) out=$(locked env QARGI_MEMBER_RUN="$RM" bash -c '. "$1/lib/lib.sh"; lc save-product "$2"' _ "$TOOL" "$RM");;
    unmarked) out=$(cd "$RM/clone" && locked python3 -I "$TOOL/lib/attempts.py" save-product "$RM");;
  esac; rc=$?
  [ $rc = 2 ] && grep -q "save-product is not available in a member run" <<<"$out" && cmp -s "$ST" "$T/state.json" && ok "lib/attempts.py refuses a member that changes the record of a run ($how)" || no "attempts.py, $how: rc=$rc $out"
done
out=$(QARGI_MEMBER_RUN=$RM python3 -I "$TOOL/lib/attempts.py" base-sha "$RM" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(jq -r . <<<"$out")" = "$BASE" ] && ok "and still answers one that reads" || no "attempts.py base-sha: rc=$rc $out"
out=$($DA local verify "$RM" 2>&1); rc=$?
[ $rc = 2 ] && grep -q "refs/heads/mine" <<<"$out" && ok "the lead's verify then still finds the member's branch" || no "verify after the attempts: rc=$rc $out"
git -C "$B" update-ref -d refs/heads/mine
before; out=$(cd "$RM/clone" && $DA local verify "$RM" 2>&1); rc=$?; after
[ $rc = 0 ] && ok "the lead may start verify from a directory of the run" || no "verify from the clone: rc=$rc $out"
$DA local clean "$RM" --discard >/dev/null 2>&1 || no "(setup) the run is discarded"

# with the approved answer in place, each other change of the answers file, the copy, the project or the configuration
member_write '["refs/tool/check-*","refs/other/abc*"]'
refused "$R" "${NOTE}it differs from the copy the lead approved$APPROVE$SET" "a pattern added to the file after the approval"
cp "$T/approved-answers.json" "$F"; jq '.id = "ffffffffffffffffffffffffffffffff"' "$F" > "$F.m" && mv "$F.m" "$F"
refused "$R" "${NOTE}it was approved for another project, repository or configuration$APPROVE$SET" "another project id"
cp -r "$B" "$T/other"; jq --arg p "$T/other" '.repo.path = $p' "$T/approved-answers.json" > "$F"
refused "$R" "${NOTE}it was approved for another project, repository or configuration" "repo.path pointed at another repository"
out=$(setans "$PAT"); refused "$R" "${NOTE}the project's repo.path is not the repository of the run" "a project the lead approved for another repository"
cp "$T/approved-answers.json" "$F"; cp "$T/copy.json" "$CP"
cp -r "$T/c" "$T/c2"; out=$(QARGI_CONF=$T/c2 $DA local clean "$R" 2>&1); rc=$?
[ $rc != 0 ] && [ "$(there "$R")" = kept ] && grep -qF "${NOTE}it was approved for another project, repository or configuration" <<<"$out" && ok "clean refuses: a copy of the configuration at another place" || no "other QARGI_CONF: rc=$rc $out"
echo '{"projects": 3}' > "$CP"; refused "$R" "cannot be read as the approved copies of runs.owned_refs" "a damaged copy"
rm -f "$CP"; refused "$R" "${NOTE}the lead has not approved it" "the copy gone"
cp "$T/copy.json" "$CP"; echo '{' > "$F"; refused "$R" "" "answers that cannot be read"
rm -f "$F"; refused "$R" "$KEEP" "no answers file"
cp "$T/approved-answers.json" "$F"

# import: the plan names the change, nothing is approved by it, and the copy goes, so that importing the answers once approved does not bring the approval back
$DA export --only config --no-encrypt --out "$T/old.tar.gz" >/dev/null 2>&1 || no "(setup) export of the approved answers"
jq '.runs.owned_refs = ["refs/tool/che*"]' "$T/approved-answers.json" > "$F"
$DA export --only config --no-encrypt --out "$T/a.tar.gz" >/dev/null 2>&1 || no "(setup) export"
jq '.branches.push_features = "always"' "$F" > "$F.p" && mv "$F.p" "$F"; $DA export --only config --no-encrypt --out "$T/p.tar.gz" >/dev/null 2>&1 || no "(setup) export with a push answer"
cp "$T/approved-answers.json" "$F"; printf 'y\n' > "$T/in"; : > "$T/tty"
imp() { QARGI_TTY_IN=$T/in QARGI_TTY_OUT=$T/tty $DA import "$1" --only config --project app --mode overwrite 2>&1 </dev/null; }
GONE='the approved copy of runs.owned_refs of app is removed'
echo '{"projects": 3}' > "$CP"; out=$(imp "$T/a.tar.gz"); rc=$?
[ $rc != 0 ] && grep -q "could not be removed.*nothing was imported" <<<"$out" && cmp -s "$F" "$T/approved-answers.json" && ok "an import that cannot remove the approved copy stores nothing" || no "import, damaged copy: rc=$rc $out"
cp "$T/copy.json" "$CP"; out=$(imp "$T/old.tar.gz"); rc=$?
[ $rc = 0 ] && cmp -s "$CP" "$T/copy.json" && ! grep -q "$GONE" <<<"$out" && ok "an import that changes nothing of it leaves the copy" || no "import, same answer: rc=$rc $out"
out=$(imp "$T/a.tar.gz"); rc=$?
[ $rc = 0 ] && grep -qF 'runs.owned_refs of project app: ["refs/tool/check-*"] -> ["refs/tool/che*"]' <<<"$out" && [ "$(jq -c .runs.owned_refs "$F")" = '["refs/tool/che*"]' ] && grep -q "$GONE" <<<"$out" && [ -z "$(jq -r '.projects.app // empty' "$CP")" ] \
  && ok "the plan of an import names the change of runs.owned_refs, and the import removes the approved copy" || no "import: rc=$rc $out"
refused "$R" "${NOTE}the lead has not approved it" "an answer that an import brought"
# the push answers of the same archive are held (lib/transfer.py PUSH_HELD) while its runs.owned_refs is taken and loses its approval: each keeps its own rule
cp "$T/approved-answers.json" "$F"; cp "$T/copy.json" "$CP"
out=$(imp "$T/p.tar.gz"); rc=$?
[ $rc = 0 ] && [ "$(jq -c '[.runs.owned_refs, .branches.push_features]' "$F")" = '[["refs/tool/che*"],null]' ] && grep -q "$GONE" <<<"$out" && grep -q "branches.push_features, the push answers" <<<"$out" \
  && [ -z "$(jq -r '.projects.app // empty' "$CP")" ] && ok "an import that brings both holds the push answer and removes the approved copy" || no "import of both: rc=$rc $(jq -c '[.runs, .branches]' "$F") $out"
out=$(imp "$T/old.tar.gz"); rc=$?
[ $rc = 0 ] && [ "$(jq -c .runs.owned_refs "$F")" = "$PAT" ] || no "(setup) the second import: rc=$rc $out"
refused "$R" "${NOTE}the lead has not approved it" "the answer approved once, brought back by a second import"
cp "$T/approved-answers.json" "$F"; cp "$T/copy.json" "$CP"

# unset, init --force, attach --force and remove take the approval away, and the answers written back by hand do not bring it back
gone_after() { # WHAT
  [ -z "$(jq -r '.projects.app // empty' "$CP")" ] && ok "$1 forgets the approved copy" || no "$1 left the copy: $(cat "$CP")"
  cp "$T/approved-answers.json" "$F"; refused "$R" "${NOTE}the lead has not approved it" "the same answer written back after $1"
  cp "$T/copy.json" "$CP"
}
out=$(lead project unset app runs.owned_refs 2>&1); grep -q "the approved copy of runs.owned_refs of app is removed" <<<"$out" || no "unset says nothing: $out"
gone_after "project unset"
out=$(lead project init app --answers "$T/approved-answers.json" --force 2>&1) || no "init --force: $out"
gone_after "project init --force"
out=$(lead project attach "$B" --name app --url https://github.com/example/app --force 2>&1); t=$(tok <<<"$out")
out=$(lead project attach "$B" --name app --url https://github.com/example/app --force --plan "$t" --approved go 2>&1) || no "attach --force: $out"
gone_after "project attach --force"
out=$(lead project remove app 2>&1); t=$(tok <<<"$out")
grep -q "the approved copy of runs.owned_refs is forgotten with it" <<<"$out" && ok "the plan of project remove names the approved copy" || no "remove plan: $out"
out=$(lead project remove app --plan "$t" --approved go 2>&1) || no "remove: $out"
[ ! -e "$F" ] && [ -z "$(jq -r '.projects.app // empty' "$CP")" ] && ok "project remove forgets the approved copy" || no "remove left: $(cat "$CP")"
jq 'del(.id, .models.runtime_exec)' "$T/approved-answers.json" > "$T/again.json"; out=$(lead project init app --answers "$T/again.json" 2>&1) || no "init again: $out"
refused "$R" "${NOTE}the lead has not approved it" "a project removed and made again under the name, with the answer in its file"
cp "$T/copy.json" "$CP"; refused "$R" "${NOTE}it was approved for another project, repository or configuration" "even with the approval of the removed project left behind"
cp "$T/approved-answers.json" "$F"

# a change outside the pattern, with the approved answer in place
also() { refused "$R" "$KEEP" "$1"; }
git -C "$B" update-ref refs/heads/topic "$OLD1"; also "a new branch of another name"; git -C "$B" update-ref -d refs/heads/topic
git -C "$B" update-ref refs/heads/master "$(git -C "$B" commit-tree -m rewritten "$BASE^{tree}")"; also "a long-lived branch rewritten"; git -C "$B" update-ref refs/heads/master "$BASE"
listed() { # WHAT REF...: each of these new refs keeps the run, and the comparison clean asks for lists every one of them
  local what=$1 r out miss=''; shift
  for r; do git -C "$B" update-ref "$r" "$OLD1"; done
  out=$(QARGI_VERIFY_REFS_ONLY=clean $DA local verify "$R" 2>&1)
  for r; do grep -qE "(ref|tag|branch) created.*: $r " <<<"$out" || miss+=" $r"; done
  grep -q "refs/tool/check-new" <<<"$(sed '/^accepted/,$d' <<<"$out")" && miss+=" (the approved ref is listed too)"
  [ -z "$miss" ] && ok "$what: each is listed as a change that is not accepted" || no "$what: not listed:$miss: $out"
  also "$what"
  case " $* " in *" refs/tool/other "*) refused "$R" "note: 2 $OPEN$SET" "$what: the two that may be named are counted";; esac
  for r; do git -C "$B" update-ref -d "$r"; done
}
listed "new refs that the pattern does not cover" refs/tags/check-1 refs/remotes/origin/check-1 refs/replace/"$OLD2" refs/notes/check-1 refs/tool/other refs/Tool/check-1
out=$(setans '["refs/notes/check-*","refs/Replace/check-*","refs/heads/check-*","refs/tool/check-*"]')
grep -qxF "only for runs prepared from now on: refs/notes/check-*, refs/Replace/check-*, refs/heads/check-*" <<<"$out" && ok "project set names the patterns that the answer of today never covers" || no "forbidden patterns: $out"
listed "new refs of a namespace that is never covered, though a pattern names them" refs/notes/check-1 refs/Replace/check-1 refs/heads/check-1
out=$(setans "$PAT")
never='refs/heads/abc1 refs/Heads/abc1 refs/tags/abc1 refs/remotes/abc1 refs/replace/abc1 refs/notes/abc1 refs/stash/abc1 refs/bisect/abc1 refs/original/abc1 refs/qargi/abc1 refs/QARGI/abc1 refs/check-record/abc1 other/abc1/x refs/stash HEAD'
pats=$(jq -nc --arg n "$never" '[$n | split(" ")[] | sub("1.*$"; "*")] + ["refs/*/abc*", "refs/not?s/abc*", "refs/*", "*", "refs/tool/ab*"]')
out=$(tr ' ' '\n' <<<"$never" | python3 -I "$ROOT/lib/owned_approval.py" match "$pats" | sort -u)
[ "$out" = - ] && ok "no pattern covers a forbidden namespace or a name outside refs/, by its name, another letter case or a wildcard" || no "never: $out"

# the kinds of runs the rule does not reach
refused "$RS" "${NOTE}local run never started a member for the run" "a run that local run never started"
id=${RL##*/}; jq -c --arg r "$RL" 'if .run == $r then del(.lifecycle) else . end' "$T/s/local-runs.jsonl" > "$T/s/lr.new" && mv "$T/s/lr.new" "$T/s/local-runs.jsonl" && chmod 600 "$T/s/local-runs.jsonl"
rm -rf "$T/s/attempts/$id" "$T/s/runs/$id/attempt"; jq -c 'del(.lifecycle)' "$T/s/runs/$id/record.json" > "$T/rec" && mv "$T/rec" "$T/s/runs/$id/record.json"
refused "$RL" "${NOTE}the run has no lifecycle record" "a legacy run"

# accepted
out=$($DA local clean "$R" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(there "$R")" = gone ] \
  && grep -qxF "accepted: refs/tool/check-* (3 refs: 1 created, 1 moved, 1 deleted) (the answer of today, which equals the copy approved by the lead; per runs.owned_refs)" <<<"$out" \
  && grep -qxF "the former commits of the 2 ref(s) moved or deleted among them are in $T/s/audit.log (local:clean-refs)" <<<"$out" \
  && ok "with the approved answer the run is cleaned, the pattern named and its refs counted" || no "clean accepted: rc=$rc $out"
jq -e --arg a "refs/tool/check-gone was $OLD1, now deleted" --arg b "refs/tool/check-moved was $OLD2, now $NEW2" 'select(.verb == "local:clean-refs") | .detail | contains($a) and contains($b)' "$T/s/audit.log" >/dev/null \
  && ok "the audit log has the former commit of the deleted and of the moved ref" || no "audit: $(tail -n 3 "$T/s/audit.log")"
[ "$(git -C "$B" for-each-ref | wc -l)" = 4 ] && ok "and clean changed no ref" || no "refs: $(git -C "$B" for-each-ref)"

# the bulk forms decide alike
bans; out=$($DA local clean --applied --scratch "$T/scr4" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(there "$RA")" = kept ] && ok "clean --applied refuses without the answer" || no "applied, no answer: rc=$rc $out"
out=$($DA local clean --stale 0 --yes --scratch "$T/scr5" 2>&1); rc=$?
[ $rc = 1 ] && [ "$(there "$RT")" = kept ] && ok "clean --stale --yes refuses without the answer" || no "stale, no answer: rc=$rc $out"
out=$(setans "$PAT")
out=$($DA local clean --applied --scratch "$T/scr4" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(there "$RA")" = gone ] && grep -q "^accepted: refs/tool/check-\* (3 refs" <<<"$out" && ok "clean --applied accepts with it, and prints the line" || no "applied, answer: rc=$rc $out"
out=$($DA local clean --stale 0 --yes --scratch "$T/scr5" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(there "$RT")" = gone ] && grep -q "^accepted: refs/tool/check-\* (3 refs" <<<"$out" && ok "clean --stale --yes too" || no "stale, answer: rc=$rc $out"

[ $fail = 0 ] && echo "clean refs test passed" || echo "clean refs test failed"
exit $fail
