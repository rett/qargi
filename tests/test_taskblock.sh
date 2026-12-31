#!/usr/bin/env bash
# The task block `qargi local prepare` writes (RUN/task.md) for every runtime: golden files for a build and a review run, the refusals (a DONE
# that is not a command, an empty or linked task file), and SCOPE as the limit `qargi review check` applies. Run: tests/test_taskblock.sh
# UPDATE_GOLDEN=1 bash tests/test_taskblock.sh rewrites tests/golden/taskblock-*.md (read the diff before committing it).
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0
export QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T
Q=$PWD/bin/qargi; GOLD=$PWD/tests/golden
# shellcheck source=fixtures.sh
. tests/fixtures.sh
R=$T/fixrepo
git init -q -b main "$R" && mkdir -p "$R/tests" && printf '#!/bin/sh\nexit 0\n' > "$R/tests/check.sh" && chmod +x "$R/tests/check.sh"
git -C "$R" add -A && git -C "$R" -c user.name=t -c user.email=t@example.net commit -q -m one
# a read-only role is looked up through the repository's project (its local provider)
mkdir -p "$T/c/projects" "$T/c/profiles"
jq -n --arg p "$R" '{schema:1,project:"fixproj",repo:{url:"https://github.com/example/fixproj",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/fixproj.json"
printf '# Profile of fixrepo\n\nGates: `make test`.\nRule: no private names.\n' > "$T/c/profiles/fixrepo.md"
printf 'Add the flag --quiet to the tool.\n\nIt prints nothing on success.\n' > "$T/task.txt"
runs() { find "$T" -maxdepth 1 -name 'qargi.??????' | wc -l; }
# prep ARGS...: prepare in the fixture repository; sets RUN, TMPD and BSHA from its output
prep() { local out; out=$($Q local prepare --repo "$R" --base main --scratch "$T" "$@" 2>&1) || { echo "$out"; return 1; }
  PREP=$out; RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); TMPD=$(sed -n '1,/^$/s/^TMP=//p' <<<"$out"); BSHA=$(sed -n '1,/^$/s/^BASE_SHA=//p' <<<"$out"); }
# norm FILE: the paths and the SHA of a run replaced, so the golden file holds nothing of this machine
norm() { sed -e "s|$RUN|<RUN>|g" -e "s|$TMPD|<TMP>|g" -e "s|$BSHA|<BASE_SHA>|g" -e "s|^BOX: $PWD/bin/qargi |BOX: <TOOL>/bin/qargi |" "$1"; }
golden() { # NAME FILE: compare the normalised task block with tests/golden/NAME
  if [ -n "${UPDATE_GOLDEN:-}" ]; then mkdir -p "$GOLD"; norm "$2" > "$GOLD/$1"; fi
  if norm "$2" | diff -u "$GOLD/$1" - > "$T/golden.diff" 2>&1; then ok "task.md matches tests/golden/$1"; else no "task.md differs from tests/golden/$1"; head -30 "$T/golden.diff"; fi
}

# --- the golden files: a build run (task file, DONE, two scope paths, the repository's profile) and a review run (no scope)
prep --slug gold --role build --task-file "$T/task.txt" --done 'bash tests/check.sh' --scope lib/ --scope ./docs/guide.md || no "prepare with a task block failed"
[ -f "$RUN/task.md" ] && ok "prepare writes RUN/task.md when given --task-file" || no "no RUN/task.md"
golden taskblock-build.md "$RUN/task.md"
PREP_GOLD=$PREP
grep -qx "TASK_FILE=$RUN/task.md" <<<"$PREP" && ok "prepare prints TASK_FILE=RUN/task.md, the path the lead hands the member" || no "no TASK_FILE line"
grep -q "^BASE_SHA: $(git -C "$R" rev-parse main)$" "$RUN/task.md" && ok "the block names the base SHA" || no "base sha"
grep -q '^SCOPE: lib/, docs/guide.md$' "$RUN/task.md" && ok "SCOPE is one line, the paths comma separated" || no "scope line: $(grep SCOPE: "$RUN/task.md")"
# the stable part (the contract, the role and the profile, up to CARD:) is the same text for every run of the role, and names no path of a run, so a runtime
# can cache it; the part of the run follows: the card, the paths, then TASK, and DONE ends the block
G1=$RUN; stable() { sed '/^CARD:$/,$d' "$1/task.md"; }
prep --slug gold2 --role build --task-file "$T/task.txt" --done 'make test' --scope docs/ || no "a second build run"
{ [ "$(stable "$G1")" = "$(stable "$RUN")" ] && ! grep -qF -e "$G1" -e "$RUN" -e "$T" <<<"$(stable "$RUN")"; } && ok "the part before the card is the same for two runs and holds no path" || no "stable part differs: $(diff <(stable "$G1") <(stable "$RUN") | head)"
order=$(grep -nE '^(CARD:|BASE: |RUN_DIR: |TASK:|DONE: )' "$RUN/task.md" | cut -d: -f2 | tr '\n' ' ')
[ "$order" = "CARD BASE RUN_DIR TASK DONE " ] && [ "$(tail -n 1 "$RUN/task.md")" = 'DONE: make test' ] && ok "the card, the paths, TASK, then DONE as the last line" || no "order: $order / $(tail -n 1 "$RUN/task.md")"
[ "$(grep -c "^CLONE: $RUN/clone\$" "$RUN/task.md")" = 1 ] && [ "$(grep -c "$RUN/clone" "$RUN/task.md")" = 1 ] && ok "the block names the clone once" || no "clone named $(grep -c "$RUN/clone" "$RUN/task.md") times"
prep --slug goldrev --role review --task-file "$T/task.txt" --done 'bash tests/check.sh' || no "prepare of a review run with a task block failed"
golden taskblock-review.md "$RUN/task.md"
grep -q '^SCOPE: none$' "$RUN/task.md" && ok "without --scope the block says SCOPE: none" || no "scope none"

# --- the card is chosen by the runtime the run is prepared for and the role's class: a read-only run of a runtime that returns the member's final message as the
# report (the shipped codex: -o {final_message}, a read-only sandbox) gets the card that says so and asks for no write, OUT and TMP included; a write run of it gets the
# write card with the final message as the report. The in-session runs above get their class card and the shell envelope.
# The copy of the tool moves the place codex's sandbox hides (/dev) to a
# directory of the test, so a review run can be prepared wherever this test's directory lies, and declares the members' sign-in as a plain link to a fake one
# (a run is prepared, never started: nothing reaches the vendor).
CXHID=$(realpath "$T")/cxhid; copy_tool . "$T/tool"
jq --arg h "$CXHID" 'del(.dispatch.home.link[0].private) | .dispatch.hidden_paths.prefixes = [$h]' lib/providers/codex.json > "$T/tool/lib/providers/codex.json"
mkdir -p "$HOME/.codex-members" && printf '{"token": "fake"}\n' > "$HOME/.codex-members/auth.json"
R2=$T/cxrepo; git init -q -b main "$R2" && mkdir -p "$R2/tests" && cp "$R/tests/check.sh" "$R2/tests/" && git -C "$R2" add -A && git -C "$R2" -c user.name=t -c user.email=t@example.net commit -q -m one
jq -n --arg p "$R2" '{schema:1,project:"cxproj",repo:{url:"https://github.com/example/cxproj",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"codex",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/cxproj.json"
cxprep() { local out; out=$("$T/tool/bin/qargi" local prepare --repo "$R2" --base main --scratch "$T" --task-file "$T/task.txt" --done 'bash tests/check.sh' "$@" 2>&1) || { echo "$out"; return 1; }
  RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); }
cardof() { awk 'f && /^$/ {exit} f {print} /^CARD:$/ {f=1}' "$1"; }   # the card is one block: the lines after CARD: up to the blank line
if cxprep --slug cxrev --role review; then
  card=$(cardof "$RUN/task.md")
  [ "$card" = "$(python3 -I lib/rolecard.py run-card review "$RUN" codex cxproj)" ] && ok "a review run of codex carries the card of its runtime and class" || no "codex review card: $card"
  { grep -qF 'Your final message is the report, published as OUT/report.md' <<<"$card" && grep -qF 'write nothing, not even in OUT or TMP' <<<"$card" \
    && ! grep -qF -e 'write only OUT' -e 'qargi local report' -e 'cp -a' -e "$RUN/out" -e 'TMP/' <<<"$card"; } \
    && ok "that card names the final message as the report and asks for no write to OUT or TMP" || no "codex review card text: $card"
  [ "$card" != "$(python3 -I lib/rolecard.py card review --run "$RUN")" ] && ok "and it is not the card of the guard's read-only class" || no "codex review card is the guard's"
else no "prepare of a codex review run failed"; fi
if cxprep --slug cxbuild --role build; then
  card=$(cardof "$RUN/task.md")
  [ "$card" = "$(python3 -I lib/rolecard.py run-card build "$RUN" codex cxproj)" ] && ok "a build run of codex carries the write card of its runtime" || no "codex build card: $card"
  { grep -qF 'Your final message is the report: qargi publishes it as OUT/report.md when the run ends, over any report.md there' <<<"$card" \
    && grep -qF 'patches and manifest go in OUT' <<<"$card" && ! grep -qF 'patches, report and manifest' <<<"$card"; } \
    && ok "that card says the final message is the report and patches still go in OUT" || no "codex build card text: $card"
else no "prepare of a codex build run failed"; fi
guard_card() {
  local card base
  card=$(cardof "$RUN/task.md")
  base=$(python3 -I lib/rolecard.py card "$1" --run "$RUN")
  { [ "$card" = "$(python3 -I lib/rolecard.py run-card "$1" "$RUN" claude-code fixproj)" ] &&
    [[ "$card" == "$base"$'\n'* ]] && grep -Fxq "BOX: $Q __box $RUN <<'QARGI_BOX'" <<<"$card"; } \
    && ok "the in-session $1 card keeps the class limits and names this run's shell envelope" || no "guard $1 card: $card"
}
prep --slug ccrev --role review --task-file "$T/task.txt" --done 'bash tests/check.sh' || no "prepare of a claude-code review run failed"
guard_card review
prep --slug ccbuild --role build --task-file "$T/task.txt" --done 'bash tests/check.sh' || no "prepare of a claude-code build run failed"
guard_card build

# --- a run without the flags is as before: no task.md
prep --slug plain --done true || no "plain prepare failed"
[ ! -e "$RUN/task.md" ] && ok "without --task-file there is no task.md (as before)" || no "task.md without the flag"

# --- the repository profile a run gets (lib/project_profile.py resolve, the one resolver): prepare prints REPO_PROFILE= after the blank line, and the registry
# row keeps repo_profile, which the outcome receipt copies. In a project the name is the project's (repo.path's directory, else repo.url's last part); a
# repository in no project keeps the name of its --repo directory
row() { jq -c --arg r "$1" "select(.run == \$r) | $2" "$T/s/local-runs.jsonl"; }
fsum=$(sha256sum < "$T/c/profiles/fixrepo.md" | cut -c1-64)
{ grep -qxF "REPO_PROFILE=$T/c/profiles/fixrepo.md (sha256 ${fsum:0:12}), in the task block" <<<"$(sed '1,/^$/d' <<<"$PREP_GOLD")" \
  && [ "$(row "$G1" .repo_profile)" = "{\"file\":\"fixrepo.md\",\"sha256\":\"$fsum\"}" ]; } \
  && ok "a run whose block carries the profile prints REPO_PROFILE= with its file and sha256, and the registry row keeps {file, sha256}" || no "REPO_PROFILE of the golden run: $PREP_GOLD $(row "$G1" .repo_profile)"
{ grep -qxF 'REPO_PROFILE=none: no task block is written (no --task-file), so no profile is given to the member' <<<"$PREP" \
  && [ "$(row "$RUN" .repo_profile)" = '{"file":null,"why":"no-task-block"}' ]; } \
  && ok "a run with no task block says none is given, and its row keeps the reason" || no "REPO_PROFILE without a task block: $PREP $(row "$RUN" .repo_profile)"
[ "$(row "$RUN" 'has("effort")')" = false ] && ok "a run that asked for no effort level has no effort key in its row" || no "effort without a level: $(row "$RUN" .effort)"
# a run prepared with --repo-url of a project whose repo.path directory has another name gets the profile of that name, not of the URL's last part (the URL is
# rewritten to the fixture repository by git's own configuration, so nothing is fetched)
W=$T/Widget; git clone -q "$R" "$W"
jq -n --arg p "$W" '{schema:1,project:"wproj",repo:{url:"https://example.invalid/o/wurl.git",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/wproj.json"
printf 'Rule: the Widget profile.\n' > "$T/c/profiles/Widget.md"; printf 'Rule: the profile of the URL name.\n' > "$T/c/profiles/wurl.md"
out=$(GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="url.$W.insteadOf" GIT_CONFIG_VALUE_0=https://example.invalid/o/wurl.git \
  $Q local prepare --repo-url https://example.invalid/o/wurl.git --base main --scratch "$T" --slug purl --task-file "$T/task.txt" --done 'true' 2>&1); rc=$?
RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
{ [ "$rc" = 0 ] && grep -qx 'Rule: the Widget profile.' "$RUN/task.md" && ! grep -q 'URL name' "$RUN/task.md" && grep -qF "REPO_PROFILE=$T/c/profiles/Widget.md (sha256 " <<<"$out" \
  && [ "$(row "$RUN" .repo_profile.file)" = '"Widget.md"' ]; } \
  && ok "a run prepared with --repo-url in a project whose repo.path is .../Widget gets Widget.md, not the URL's name" || no "--repo-url in a project: rc=$rc $out"
# a project whose repo.path is a link to a directory of another name: prepare records the real path, and the profile is the one named after repo.path
L=$T/lreal; git clone -q "$R" "$L"; ln -s "$L" "$T/Lnk"
jq -n --arg p "$T/Lnk" '{schema:1,project:"lproj",repo:{url:"https://example.invalid/o/lproj",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/lproj.json"
printf 'Rule: the profile of the link.\n' > "$T/c/profiles/Lnk.md"; printf 'Rule: the profile of the real directory.\n' > "$T/c/profiles/lreal.md"
out=$($Q local prepare --repo "$L" --base main --scratch "$T" --slug plink --task-file "$T/task.txt" --done 'true' 2>&1); rc=$?
RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
{ [ "$rc" = 0 ] && grep -qx 'Rule: the profile of the link.' "$RUN/task.md" && ! grep -q 'real directory' "$RUN/task.md" && grep -qx 'PROJECT: lproj' "$RUN/task.md"; } \
  && ok "a run of a project whose repo.path is a link gets the profile named after repo.path, not after the directory it points to" || no "repo.path link: rc=$rc $out"
# a worktree at another path is in no project: it keeps the name of its own directory, and with no such profile says so
git -C "$R" worktree add -q "$T/fix-wt" -b wt-branch main
out=$($Q local prepare --repo "$T/fix-wt" --base main --scratch "$T" --slug pwt --task-file "$T/task.txt" --done 'true' 2>&1); rc=$?
RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
{ [ "$rc" = 0 ] && ! grep -q '^PROFILE:' "$RUN/task.md" && grep -qx 'PROJECT: fix-wt' "$RUN/task.md" \
  && grep -qxF "REPO_PROFILE=none: no $T/c/profiles/fix-wt.md (named after the directory of --repo; the repository is in no project)" <<<"$out" \
  && [ "$(row "$RUN" .repo_profile)" = '{"file":null,"why":"absent"}' ]; } \
  && ok "a worktree outside any project keeps the name of its directory: no fix-wt.md, said, and the row keeps why absent" || no "worktree: rc=$rc $out"
printf 'Rule: the worktree profile.\n' > "$T/c/profiles/fix-wt.md"
out=$($Q local prepare --repo "$T/fix-wt" --base main --scratch "$T" --slug pwt2 --task-file "$T/task.txt" --done 'true' 2>&1); RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out")
grep -qx 'Rule: the worktree profile.' "$RUN/task.md" && ok "and with fix-wt.md it gets that one" || no "worktree profile: $out"
git -C "$R" worktree remove --force "$T/fix-wt"
# a repository directory whose name is not UTF-8 (one byte 0xff): the block's PROJECT: line holds its bytes, and a profile of that name goes in
B=$T/$'od\xffd'; git clone -q "$R" "$B"
out=$($Q local prepare --repo "$B" --base main --scratch "$T" --slug pbytes --task-file "$T/task.txt" --done 'true' 2>&1); rc=$?
RUN=$(LC_ALL=C sed -n '1,/^$/s/^RUN=//p' <<<"$out")
{ [ "$rc" = 0 ] && LC_ALL=C grep -qxF $'PROJECT: od\xffd' "$RUN/task.md" && [ "$(row "$RUN" .repo_profile)" = '{"file":null,"why":"absent"}' ]; } \
  && ok "a directory whose name is not UTF-8 is named by its bytes in the PROJECT: line" || no "a name that is not UTF-8: rc=$rc $out"
printf 'Rule: the profile of the bytes.\n' > "$T/c/profiles/"$'od\xffd.md'; fsum=$(sha256sum < "$T/c/profiles/"$'od\xffd.md' | cut -c1-64)
out=$($Q local prepare --repo "$B" --base main --scratch "$T" --slug pbytes2 --task-file "$T/task.txt" --done 'true' 2>&1); rc=$?
RUN=$(LC_ALL=C sed -n '1,/^$/s/^RUN=//p' <<<"$out")
{ [ "$rc" = 0 ] && LC_ALL=C grep -qx 'Rule: the profile of the bytes.' "$RUN/task.md" && LC_ALL=C grep -qxF $'PROJECT: od\xffd' "$RUN/task.md" \
  && [ "$(row "$RUN" .repo_profile)" = "{\"file\":null,\"sha256\":\"$fsum\"}" ]; } \
  && ok "and the profile of that name goes into the block; the row keeps its sha256, not the name" || no "the profile of a name that is not UTF-8: rc=$rc $out"

# --- the refusals: each makes no run
refuse() { # LABEL EXPECTED-TEXT ARGS...
  local label=$1 want=$2 before out rc; shift 2; before=$(runs)
  out=$($Q local prepare --repo "$R" --base main --scratch "$T" "$@" 2>&1); rc=$?
  if [ "$rc" = 2 ] && grep -q -- "$want" <<<"$out" && [ "$(runs)" = "$before" ]; then ok "$label is refused (usage error, exit 2), and no run is made"; else no "$label: rc=$rc runs $before -> $(runs): $out"; fi
}
# the same for a refusal that takes its own arguments: prepare with neither --repo nor --repo-url, and a value of an option that cannot be right, are usage errors too
refuse_raw() { # LABEL EXPECTED-TEXT ARGS...: the whole of local prepare's arguments
  local label=$1 want=$2 before out rc; shift 2; before=$(runs)
  out=$($Q local prepare "$@" 2>&1); rc=$?
  if [ "$rc" = 2 ] && grep -q -- "$want" <<<"$out" && [ "$(runs)" = "$before" ]; then ok "$label is a usage error (exit 2), and no run is made"; else no "$label: rc=$rc runs $before -> $(runs): $out"; fi
}
refuse "a prose DONE" "reads as prose" --slug r1 --task-file "$T/task.txt" --done 'the output looks right'
refuse "an empty DONE" "needs --done" --slug r2 --task-file "$T/task.txt" --done ''
refuse "no DONE" "needs --done" --slug r3 --task-file "$T/task.txt"
refuse "a DONE with several lines" "one command line" --slug r4 --task-file "$T/task.txt" --done $'make test\nmake lint'
refuse "a DONE script that does not exist" "not an existing script" --slug r5 --task-file "$T/task.txt" --done './tests/nope.sh'
: > "$T/empty.txt"; printf ' \n\t\n' > "$T/blank.txt"
refuse "an empty task file" "is empty" --slug r6 --task-file "$T/empty.txt" --done 'bash tests/check.sh'
refuse "a blank task file" "is empty" --slug r7 --task-file "$T/blank.txt" --done 'bash tests/check.sh'
ln -s "$T/task.txt" "$T/link.txt"
refuse "a task file that is a link" "is a link" --slug r8 --task-file "$T/link.txt" --done 'bash tests/check.sh'
refuse "a task file that is not there" "no such file" --slug r9 --task-file "$T/missing.txt" --done 'bash tests/check.sh'
printf 'Do it.\nSCOPE: everything\n' > "$T/scoped.txt"
refuse "a task file with its own SCOPE: line" "starts SCOPE:" --slug r10 --task-file "$T/scoped.txt" --done 'bash tests/check.sh'
printf 'Do it.\n\000\n' > "$T/nul.txt"; yes 'Do it.' | head -c 1048577 > "$T/big.txt"
refuse "a task file with a NUL byte" "holds a NUL byte" --slug r12 --task-file "$T/nul.txt" --done 'bash tests/check.sh'
refuse "a task file over 1 MiB" "is over 1 MiB" --slug r13 --task-file "$T/big.txt" --done 'bash tests/check.sh'
refuse_raw "prepare with no --repo and no --repo-url" "needs --repo DIR" --base main --scratch "$T" --slug n1
refuse_raw "prepare with a --repo that is no git working tree" "must be a git working tree" --repo "$T" --base main --scratch "$T" --slug n2
refuse_raw "prepare with a --repo-url that is not https" "must be an https URL" --repo-url http://example.invalid/x.git --base main --scratch "$T" --slug n3
refuse_raw "prepare with a --repo-url that carries a user name" "must not carry a user name" --repo-url https://user@example.invalid/x.git --base main --scratch "$T" --slug n4
refuse_raw "prepare with a --credential-file that is not there" "no such file" --repo-url https://example.invalid/x.git --credential-file "$T/nocred" --base main --scratch "$T" --slug n5
refuse_raw "prepare with an unknown --role" "one of" --repo "$R" --role nosuchrole --base main --scratch "$T" --slug n6
refuse_raw "prepare with --role lead" "one of" --repo "$R" --role lead --base main --scratch "$T" --slug n7
refuse_raw "prepare with a --slug of capitals and a space" "lower-case letters" --repo "$R" --base main --scratch "$T" --slug 'Bad Slug'
refuse_raw "prepare with no --slug" "lower-case letters" --repo "$R" --base main --scratch "$T"
refuse_raw "prepare with no --base" "needs --base" --repo "$R" --scratch "$T" --slug n8
refuse_raw "prepare with an option it does not have" "unknown option" --repo "$R" --nosuch x
refuse "an absolute --scope" "relative" --slug r11 --task-file "$T/task.txt" --done 'bash tests/check.sh' --scope /etc
refuse "a --scope with .." "relative" --slug r12 --task-file "$T/task.txt" --done 'bash tests/check.sh' --scope ../x
refuse "a --scope with a comma" "relative" --slug r13 --task-file "$T/task.txt" --done 'bash tests/check.sh' --scope 'a,b'
refuse "--done of a read-only role without --task-file" "goes with --task-file" --slug r14 --role review --done 'bash tests/check.sh'
refuse "--scope without --task-file" "goes with --task-file" --slug r15 --done true --scope lib/
refuse "a prose DONE without --task-file" "reads as prose" --slug r16 --done 'the output looks right'
# what a DONE may be: an executable, a builtin, a script of the repository, with leading NAME=value words
n=0; for d in 'make test' 'true' 'FOO=1 bash tests/check.sh' './tests/check.sh' 'cd tests && ./check.sh'; do
  n=$((n+1)); prep --slug "d$n" --task-file "$T/task.txt" --done "$d" >/dev/null 2>&1 && grep -qxF "DONE: $d" "$RUN/task.md" && ok "DONE '$d' is accepted" || no "DONE '$d' refused"
done
# the ordinary command lines of a project are DONE lines: the isolated suite run, an assignment with a substitution, a subshell, a script the task creates (it is
# under --scope), a chain, an environment prefix, a negation. A compound line is accepted when bash parses it (only its syntax is checked).
# shellcheck disable=SC2016  # the lines are text for --done
dones=(
  # hermetic: allow tmp (text given to --done, a path the test never touches)
  'T=$(mktemp -d -p /dev/shm); mkdir $T/h; HOME=$T/h bash tests/run.sh'
  'HOME="$(mktemp -d)" bash tests/check.sh' '(cd lib && python3 -m pytest)' 'bash tests/check.sh && bash tests/check.sh' 'FOO=1 BAR=2 make test'
  '! grep -q x README.md' 'env -i make test' 'tests/new_test.sh' 'bash tests/never_made.sh && true' 'make test | tail -n 5' 'FOO="a b" bash tests/check.sh'
  'make test 2>&1 | tail -n 5' 'make test >/dev/null || true' 'diff <(true) <(true)' 'f() { :; }; f && make test' 'if make test; then true; fi' 'echo "a; b > c" && make test'
  'cd tests && ./not_here_after_cd.sh'
  # forms the scanner cannot read as commands: a test with [[, case patterns after ;;, an arithmetic for, a function keyword, an array, select, until, a group, exec, a dot, [ ]
  '[[ -f out.txt ]] && echo yes' 'case $x in a) make a;; b) make b;; esac' 'case "$(uname)" in Linux) make test;; *) true;; esac' 'for ((i=0;i<3;i++)); do echo $i; done'
  'function g { make; }; g' 'arr=(a b c); echo "${arr[@]}"' 'select x in a b; do echo $x; break; done' 'until make test; do sleep 1; done' '{ make; make test; }'
  'exec make test' '. tests/check.sh' '[ -x tests/check.sh ]' '[[ $x =~ ^(a|b)$ ]] && make test' '(( n > 1 )) && make' 'declare -a v=(1 2); make test' 'cd tests && case $x in a) ./check.sh;; esac')
for d in "${dones[@]}"; do
  n=$((n+1)); prep --slug "d$n" --task-file "$T/task.txt" --done "$d" --scope tests/new_test.sh >/dev/null 2>&1 && grep -qxF "DONE: $d" "$RUN/task.md" && ok "DONE '$d' is accepted" || no "DONE '$d' refused"
done
# what is plainly not a command line: prose (a sentence whose first word is a path that is not a script, one that bash cannot parse), and a script that is neither at BASE nor under a --scope path
# A line that merely contains an operator is prose too: every command word is checked, not only the first of a simple command (a word that is no command in the middle of
# a line, after ; & && || | or ( or $( ). 'coverage' is left out when the machine has such a command.
prose=('OUT/report.md ends with a verdict line' "the review is done and it's right" 'the output (looks right)' 'tests/never_made.sh' 'bash tests/check.sh; then' 'FOO=1 nothingtorun'
  'tests pass & lint is clean' 'speedup > 2x' 'make test && everything is clean' 'make test; the report has no errors' 'make test | nothingtoread' 'make test || nothing < in.txt'
  'nothingtorun && case $x in a) true;; esac' '[[ -f x ]] && nothingtorun' 'cd tests && [[ -f x ]] && nothingtorun' 'echo $(nothingtorun)' '(cd tests && nothingtorun)' '! nothingtorun' 'if nothingtorun; then true; fi' 'FOO=1 nothingtorun 2>&1' 'tests/never_made.sh && true')
type -P coverage >/dev/null || prose+=('coverage > 80%')
for d in "${prose[@]}"; do
  n=$((n+1)); before=$(runs); out=$($Q local prepare --repo "$R" --base main --scratch "$T" --slug "d$n" --task-file "$T/task.txt" --done "$d" --scope tests/new_test.sh 2>&1); rc=$?
  if [ $rc = 2 ] && [ "$(runs)" = "$before" ]; then ok "DONE '$d' is refused (usage error), and no run is made"; else no "DONE '$d': rc=$rc $out"; fi
done
# a script is looked up at BASE (the tip of the base branch), not in the lead's working tree: one that only the checkout has is refused, one that only BASE has is accepted
echo untracked > "$R/tests/untracked.sh"
refuse "a script that exists in the checkout but not at BASE" "not an existing script" --slug u1 --task-file "$T/task.txt" --done './tests/untracked.sh'
git -C "$R" checkout -q -b withx && echo x > "$R/tests/atbase.sh" && git -C "$R" add tests/atbase.sh && git -C "$R" -c user.name=t -c user.email=t@example.net commit -q -m x && git -C "$R" checkout -q main
[ ! -e "$R/tests/atbase.sh" ] || no "setup: the checkout has the script"
out=$($Q local prepare --repo "$R" --base withx --scratch "$T" --slug u2 --task-file "$T/task.txt" --done './tests/atbase.sh' 2>&1); rc=$?
[ $rc = 0 ] && ok "a script that exists at BASE is accepted although the checkout is on another branch without it" || no "script at BASE: rc=$rc $out"
refuse "that script on another base" "not an existing script" --slug u3 --task-file "$T/task.txt" --done './tests/atbase.sh'
rm -f "$R/tests/untracked.sh"

# --- P3: a run prepared with --scope; review check fails a patch outside it and passes one inside
sc() { # NAME FILES...: a run with --scope lib/, a member series that changes the given files, its OUT
  local name=$1 f; shift
  prep --slug "$name" --task-file "$T/task.txt" --done 'bash tests/check.sh' --scope lib/ || { no "prepare $name"; return; }
  G=$RUN/git; C=$RUN/clone
  for f in "$@"; do mkdir -p "$C/$(dirname "$f")"; echo x > "$C/$f"; done
  "$G" -C "$C" add -A; "$G" -C "$C" commit -q -m "change the files" -m "The files change because the task says so."
  mkdir -p "$RUN/out/patches"; "$G" -C "$C" format-patch -q -o "$RUN/out/patches" "$BSHA..HEAD"
  "$G" -C "$C" log --format='%H%x09%s' "$BSHA..HEAD" | jq -R -s -c '[split("\n")[] | select(length>0) | split("\t") | {sha:.[0], subject:.[1]}] as $c
    | {status:"DONE", done:{command:"bash tests/check.sh", exit_code:0}, commits:$c, gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}], commit_advice:($c|map(. + {why_separate:"x", depends_on:[], builds_alone:true})), patch_groups:[{name:"g", why:"one change", commits:($c|map(.sha))}]}' > "$RUN/out/manifest.json"
  echo "# series" > "$RUN/out/series.md"
}
sc inside lib/a.sh lib/sub/b.sh
out=$($Q review check "$RUN/out" 2>&1); rc=$?
[ "$rc" = 0 ] && ok "a patch inside the prepared SCOPE passes review check" || no "inside: rc=$rc $out"
sc outside lib/a.sh docs/other.md
out=$($Q review check "$RUN/out" 2>&1); rc=$?
[ "$rc" = 1 ] && grep -q 'outside SCOPE (lib/): docs/other.md' <<<"$out" && ok "a patch that touches another path fails review check, the path named" || no "outside: rc=$rc $out"
jq '.scope = ["lib/", "docs/"]' "$RUN/out/manifest.json" > "$RUN/out/m.json" && mv "$RUN/out/m.json" "$RUN/out/manifest.json"
$Q review check "$RUN/out" 2>&1 | grep -q 'outside SCOPE' && ok "the member's own scope[] does not widen the prepared SCOPE" || no "scope[] widened the limit"

# --- the DONE of the task block is the check the lead set: review check fails a manifest whose done.command is another command, and a DONE with none
sc doneok lib/a.sh; cp "$RUN/out/manifest.json" "$T/doneok.json"
jq 'del(.done)' "$T/doneok.json" > "$RUN/out/manifest.json"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'FAIL the manifest reports status DONE with no done.command and no done.exit_code: ' <<<"$out"; } && ok "a DONE manifest with no done fails review check, both parts of the proof named" || no "no done: rc=$rc $out"
jq '.status = "finished" | del(.done.command)' "$T/doneok.json" > "$RUN/out/manifest.json"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'WARN manifest has no done.command; the DONE of the task block is `bash tests/check.sh`' <<<"$out"; } && ok "a manifest with another status and no done.command gets a warning that names the DONE" || no "no done, another status: rc=$rc $out"
cp "$T/doneok.json" "$RUN/out/manifest.json"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
{ [ "$rc" = 0 ] && ! grep -q 'done.command' <<<"$out"; } && ok "a manifest whose done.command is the DONE of the task block passes, with no warning" || no "same done: rc=$rc $out"
jq '.done.command = "make test"' "$RUN/out/manifest.json" > "$RUN/out/m.json" && mv "$RUN/out/m.json" "$RUN/out/manifest.json"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'FAIL the manifest.s done.command (`make test`) is not the DONE of the task block (`bash tests/check.sh`)' <<<"$out"; } && ok "a manifest whose done.command is another command fails review check, both commands named" || no "other done: rc=$rc $out"
# the DONE and the SCOPE are those prepare registered: a task block edited afterwards is refused, with a manifest that agrees with the edit
G1ROW=$(row "$G1" '[.done, .scope, .task_block]'); [ "$G1ROW" = '["bash tests/check.sh",["lib/","docs/guide.md"],true]' ] && ok "the registry line of a run keeps its DONE and its SCOPE" || no "registry line: $G1ROW"
block_refused() { # LABEL PART: review check of RUN refuses its task block
  out=$($Q review check "$RUN/out" 2>&1); rc=$?
  { [ "$rc" = 1 ] && grep -qF "refused [task-block-changed] the task block task.md of $RUN is not the one that prepare wrote ($2)" <<<"$out"; } && ok "$1 is refused" || no "$1: rc=$rc $out"
}
cp "$T/doneok.json" "$RUN/out/manifest.json"; chmod u+w "$RUN/task.md"; cp "$RUN/task.md" "$T/block"
sed '$s/.*/DONE: true/' "$T/block" > "$RUN/task.md"; jq '.done.command = "true"' "$T/doneok.json" > "$RUN/out/manifest.json"
block_refused "a DONE line edited after prepare, quoted by the manifest," "done"
cp "$T/doneok.json" "$RUN/out/manifest.json"
sed 's/^SCOPE: .*/SCOPE: none/' "$T/block" > "$RUN/task.md"; block_refused "a SCOPE line edited after prepare" scope
rm -f "$RUN/task.md"; block_refused "a task block that is gone" missing
cp "$T/block" "$RUN/task.md"; out=$($Q review check "$RUN/out" 2>&1); [ $? = 0 ] && ok "and the block as prepare wrote it passes" || no "the block again: $out"
# a role that writes has a DONE from the start; it needs no task file, and a line that loses a failure gets a note
b=$(runs); out=$($Q local prepare --repo "$R" --base main --scratch "$T" --slug nodone 2>&1); rc=$?
{ [ "$rc" = 1 ] && [ "$(runs)" = "$b" ] && grep -q 'refused \[prepare-no-done\] role build writes' <<<"$out"; } && ok "a run of a write role without --done is refused, and no run is made" || no "no --done: rc=$rc $out"
prep --slug doneonly --done 'bash tests/check.sh' && [ "$(row "$RUN" '[.done, .task_block]')" = '["bash tests/check.sh",false]' ] && [ ! -e "$RUN/task.md" ] && ! grep -q "joins commands" <<<"$PREP" \
  && ok "--done without --task-file is recorded, and no task block is written" || no "--done alone: $PREP"
prep --slug joined --done 'true; bash tests/check.sh' && grep -q "note: the --done line joins commands with ';'" <<<"$PREP" && ok "a --done whose first command may fail unseen gets a note" || no "the note: $PREP"

# a task text with a line of its own that starts DONE: is not mistaken for the DONE of the block
printf 'Fix the thing.\nDONE: not the check\n\nMore text.\n' > "$T/task-done.txt"
prep --slug donetext --task-file "$T/task-done.txt" --done 'bash tests/check.sh' --scope lib/ || no "prepare donetext"
mkdir -p "$RUN/out/patches"; G=$RUN/git; C=$RUN/clone; mkdir -p "$C/lib"; echo x > "$C/lib/a.sh"; "$G" -C "$C" add -A; "$G" -C "$C" commit -q -m "change a file" -m "The file changes because the task says so."
"$G" -C "$C" format-patch -q -o "$RUN/out/patches" "$BSHA..HEAD"; echo "# series" > "$RUN/out/series.md"
"$G" -C "$C" log --format='%H%x09%s' "$BSHA..HEAD" | jq -R -s -c '[split("\n")[] | select(length>0) | split("\t") | {sha:.[0], subject:.[1]}] as $c
  | {status:"DONE", done:{command:"bash tests/check.sh", exit_code:0}, commits:$c, gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}], commit_advice:($c|map(. + {why_separate:"x", depends_on:[], builds_alone:true})), patch_groups:[{name:"g", why:"one change", commits:($c|map(.sha))}]}' > "$RUN/out/manifest.json"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
[ "$rc" = 0 ] && ok "a DONE: line in the task text does not stand for the DONE of the block" || no "done in task text: rc=$rc $out"
# a run that returns no commits is held to the same command
printf '%s\n' '{"status":"BLOCKED","blocked_reason":"no","commits":[],"done":{"command":"make test"}}' > "$RUN/out/manifest.json"; rm -rf "$RUN/out/patches"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'is not the DONE of the task block' <<<"$out"; } && ok "a BLOCKED manifest with no commits is held to the DONE of the task block too" || no "blocked other done: rc=$rc $out"
printf '%s\n' '{"status":"BLOCKED","blocked_reason":"no","commits":[],"done":{"command":"bash tests/check.sh"}}' > "$RUN/out/manifest.json"
out=$($Q review check "$RUN/out" 2>&1); rc=$?
[ "$rc" = 0 ] && ok "and passes with the same command" || no "blocked same done: rc=$rc $out"

# --- the skills tell the lead to use the flags and to hand the member RUN/task.md, not to assemble a block
grep -q -- '--task-file' skills/qargi-task/SKILL.md && grep -q -- '--done' skills/qargi-task/SKILL.md && ok "qargi-task has the lead call prepare with --task-file and --done" || no "qargi-task does not name the flags"
grep -q 'RUN/task.md' skills/qargi-task/SKILL.md && ! grep -q 'ROLE_TEXT\|paste them into the task block' skills/qargi-task/SKILL.md && ok "qargi-task hands the member RUN/task.md; the hand assembly text is gone" || no "qargi-task still describes a hand-assembled block"
grep -q 'RUN_DIR/task.md' skills/qargi-verify/SKILL.md && ok "qargi-verify compares the manifest and the DONE check with RUN_DIR/task.md" || no "qargi-verify does not name task.md"
# the DONE that feature review gives the advisor, the tool by its path, is a command prepare accepts (a sentence is refused), also from a directory with a space in its name
ff=$(sed -n "s/^ *printf -v check '\([^']*\)' .*/\1/p" lib/feature_review.sh); ln -s "$PWD/bin" "$T/a tool"
for p in "$Q" "$T/a tool/qargi"; do
  # shellcheck disable=SC2059  # the format is the one of lib/feature_review.sh
  printf -v fd "$ff" "$p"; n=$((${n:-0}+1))
  [ -n "$ff" ] && prep --slug "flowdone$n" --task-file "$T/task.txt" --done "$fd" >/dev/null 2>&1 && grep -qxF "DONE: $fd" "$RUN/task.md" && [ "$(cd "$T" && bash -c "${fd%% review check*} version")" = "$("$Q" version)" ] \
    && ok "the DONE of the sign-off of feature review ('$ff', $p) is accepted by prepare and runs that qargi" || no "the DONE of the sign-off of feature review ('$fd') is not a command prepare accepts"
done

# --- the contract texts are read once, before anything is made: a core or a class part that cannot be read (a directory in its place: no read of it
# succeeds, whoever runs the test) fails prepare, and no run directory is left and none is registered
copy_tool "$PWD" "$T/tool"; QC=$T/tool/bin/qargi
regsum() { sha256sum < "$T/s/local-runs.jsonl"; }
for part in core.md write.md; do
  mv "$T/tool/contract/$part" "$T/part.orig"; mkdir "$T/tool/contract/$part"
  before=$(runs); reg=$(regsum)
  out=$($QC local prepare --repo "$R" --base main --scratch "$T" --slug "ct-${part%.md}" --task-file "$T/task.txt" --done 'bash tests/check.sh' 2>&1); rc=$?
  { [ "$rc" != 0 ] && grep -q "could not read the contract.s .*contract/$part; nothing was made" <<<"$out" && [ "$(runs)" = "$before" ] && [ "$(regsum)" = "$reg" ]; } \
    && ok "contract/$part that cannot be read fails prepare, naming it, with no run directory left and none registered" || no "unreadable $part: rc=$rc runs $before/$(runs) $out"
  rmdir "$T/tool/contract/$part"; mv "$T/part.orig" "$T/tool/contract/$part"
done
$QC local prepare --repo "$R" --base main --scratch "$T" --slug ct-ok --task-file "$T/task.txt" --done 'bash tests/check.sh' >/dev/null 2>&1 && ok "(and the copy of the tool prepares when they are back)" || no "copy of the tool: prepare failed"
# a contract text the block would carry with a line of its own that starts DONE: or SCOPE: (the core, the class part, the runtime's addenda) is refused before
# the run is made: no run directory, no line in the registry, so no open run is left to keep a feature from finishing
for c in "contract/core.md:DONE: true" "contract/write.md:SCOPE: lib/" "lib/providers/claude-code/local-run.md:DONE: true"; do
  f=$T/tool/${c%%:*}; cp "$f" "$T/text.orig"; printf '\n%s\n' "${c#*:}" >> "$f"
  before=$(runs); reg=$(regsum)
  out=$($QC local prepare --repo "$R" --base main --scratch "$T" --slug ct-line --task-file "$T/task.txt" --done 'bash tests/check.sh' 2>&1); rc=$?
  { [ "$rc" != 0 ] && grep -q 'has a line that starts SCOPE: or DONE:.*nothing was made' <<<"$out" && [ "$(runs)" = "$before" ] && [ "$(regsum)" = "$reg" ]; } \
    && ok "a '${c#*:}' line in ${c%%:*} is refused before the run is made: no run directory, the registry unchanged" || no "${c%%:*}: rc=$rc runs $before/$(runs) $out"
  cp "$T/text.orig" "$f"
done
# the task file is read once, before anything is made: a read that fails (a file removed or unreadable after it was found, here a cat that fails
# for it alone) fails prepare with no run directory left and the registry unchanged, so no open run is left behind
mkdir -p "$T/fakebin"; realcat=$(type -P cat)
printf '#!/bin/sh\nfor a in "$@"; do [ "$a" = "$FAIL_READ" ] && { echo "cat: $a: Input/output error" >&2; exit 1; }; done\nexec %s "$@"\n' "$realcat" > "$T/fakebin/cat"
chmod +x "$T/fakebin/cat"
before=$(runs); reg=$(regsum)
out=$(FAIL_READ=$T/task.txt PATH=$T/fakebin:$PATH $QC local prepare --repo "$R" --base main --scratch "$T" --slug tf-read --task-file "$T/task.txt" --done 'bash tests/check.sh' 2>&1); rc=$?
{ [ "$rc" != 0 ] && grep -q "could not read the task file .*task.txt; nothing was made" <<<"$out" && [ "$(runs)" = "$before" ] && [ "$(regsum)" = "$reg" ]; } \
  && ok "a task file whose read fails fails prepare, naming it, with no run directory left and the registry unchanged" || no "task file read: rc=$rc runs $before/$(runs) $out"
# the bytes prepare checks are the bytes the block carries: the usual readers on PATH are wrapped so that the first one to read the task file (named
# in its arguments) changes the file as soon as it has read it, emptied or with another text in it. Prepare then refuses with nothing made, or the
# block's task is the text that was read and checked; never an empty task, nor one no check read
mkdir -p "$T/chgbin"
for c in cat grep head tail wc tr sed awk cut cp dd od; do
  real=$(type -P "$c") || continue
  printf '#!/bin/sh\nfor a in "$@"; do\n  if [ "$a" = "$CHANGE_FILE" ] && [ ! -e "$CHANGE_FILE.changed" ]; then\n    %s "$@"; rc=$?\n    : > "$CHANGE_FILE.changed"; printf "%%s" "$CHANGE_TO" > "$CHANGE_FILE"; exit $rc\n  fi\ndone\nexec %s "$@"\n' "$real" "$real" > "$T/chgbin/$c"
  chmod +x "$T/chgbin/$c"
done
want=$(printf 'TASK:\n'; cat "$T/task.txt"; printf '\nDONE: bash tests/check.sh')
for to in '' $'Another task, which no check read.\n'; do
  cp "$T/task.txt" "$T/task-chg.txt"; rm -f "$T/task-chg.txt.changed"
  before=$(runs); reg=$(regsum)
  out=$(CHANGE_FILE=$T/task-chg.txt CHANGE_TO=$to PATH=$T/chgbin:$PATH $Q local prepare --repo "$R" --base main --scratch "$T" --slug tf-change --task-file "$T/task-chg.txt" --done 'bash tests/check.sh' 2>&1); rc=$?
  run=$(sed -n '1,/^$/s/^RUN=//p' <<<"$out"); label=${to:+rewritten}; label=${label:-emptied}
  if [ ! -e "$T/task-chg.txt.changed" ]; then no "task file $label after its first read: no wrapped reader read it, so nothing changed it (rc=$rc $out)"
  elif [ "$rc" = 0 ]; then
    [ -n "$run" ] && [ "$(sed -n '/^TASK:$/,$p' "$run/task.md")" = "$want" ] && ok "a task file $label after its first read: the block carries the text that was read and checked" \
      || no "task file $label after its first read: the block carries another task: $(sed -n '/^TASK:$/,$p' "$run/task.md" 2>&1)"
  else
    [ "$(runs)" = "$before" ] && [ "$(regsum)" = "$reg" ] && ok "a task file $label after its first read: prepare refuses with no run directory and the registry unchanged" \
      || no "task file $label after its first read: rc=$rc runs $before/$(runs) $out"
  fi
done

# --- SKILLS: and CHECKOUT_SKILLS=. A run given no managed member skills (here the opt-in is off) has no SKILLS line, and a clone that commits nothing under
# .agents/skills prints no CHECKOUT_SKILLS line. A clone that commits skills there at the base is listed (each entry that is not a plain file, and the name its
# SKILL.md front matter gives when that differs), and with nothing selected there is no collision to refuse
! grep -q '^SKILLS:' "$G1/task.md" && ok "a run given no managed member skills has no SKILLS line in its task block" || no "SKILLS line without delivery: $(grep '^SKILLS:' "$G1/task.md")"
prep --slug nockskills --role build --task-file "$T/task.txt" --done 'bash tests/check.sh' || no "prepare of a run whose clone commits no skills failed"
! grep -q '^CHECKOUT_SKILLS=' <<<"$PREP" && ok "a clone that commits no skills under .agents/skills prints no CHECKOUT_SKILLS line" || no "CHECKOUT_SKILLS without skills: $PREP"
git -C "$R" checkout -q -b with-skills
mkdir -p "$R/.agents/skills/quiet-flag" "$R/.agents/skills/plain"
printf -- '---\nname: quiet-flag\ndescription: Offline fixture\n---\nBody.\n' > "$R/.agents/skills/quiet-flag/SKILL.md"
printf -- '---\nname: renamed-skill\ndescription: Offline fixture\n---\nBody.\n' > "$R/.agents/skills/plain/SKILL.md"
printf 'Not a skill.\n' > "$R/.agents/skills/README.md"
git -C "$R" add -A && git -C "$R" -c user.name=t -c user.email=t@example.net commit -q -m skills && git -C "$R" checkout -q main
if prep --slug ckskills --base with-skills --role build --task-file "$T/task.txt" --done 'bash tests/check.sh'; then
  grep -qx 'CHECKOUT_SKILLS=plain,quiet-flag,renamed-skill' <<<"$PREP" && ok "prepare lists the skills the clone commits under .agents/skills at the base (CHECKOUT_SKILLS=), front-matter names included" \
    || no "CHECKOUT_SKILLS line: $(grep '^CHECKOUT_SKILLS' <<<"$PREP")"
  ! grep -q '^SKILLS:' "$RUN/task.md" && ok "with no managed skills selected, a committed skill refuses nothing and the block has no SKILLS line" || no "SKILLS line: $(grep '^SKILLS:' "$RUN/task.md")"
  jq -e '.prepared.checkout_skills == ["plain","quiet-flag","renamed-skill"]' "$T/s/attempts/${RUN##*/}/state.json" >/dev/null \
    && ok "the lifecycle record of the run holds the listed names (dispatch.json repeats them)" || no "checkout_skills in the record: $(jq -c .prepared "$T/s/attempts/${RUN##*/}/state.json" 2>&1)"
else no "prepare of a run whose clone commits skills, with none selected, failed"; fi

exit $fail
