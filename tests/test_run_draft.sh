#!/usr/bin/env bash
# A member's draft taken into the library from its run: qargi skill|tool import --from-run RUN --path .qargi-drafts/..., and qargi tool lint [--draft].
# Each run is prepared for real (qargi local prepare with a task block and its SCOPE), its clone commits the draft, its OUT holds the series, and the
# lead's qargi review apply verifies and applies it: the lead's private state (the registry, the lifecycle, the apply record) is what the import reads.
# Run: tests/test_run_draft.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# Lead-state fixtures use private modes and their own configured Git identities.
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr"
A=$T/app; git init -q -b master "$A"; git -C "$A" config user.name lead; git -C "$A" config user.email lead@example.net
# the base holds a draft of an earlier task (.qargi-drafts/skills/other): it is in the tip of every run, and outside the SCOPE of each
mkdir -p "$A/src" "$A/.qargi-drafts/skills/other"; echo a > "$A/src/a.txt"
printf -- '---\nname: other\ndescription: Use when a test needs a draft that lies outside the scope of a run.\n---\n\n# other\n\nNothing.\n' > "$A/.qargi-drafts/skills/other/SKILL.md"
git -C "$A" add -A; git -C "$A" commit -q -m base; git -C "$A" branch develop; git -C "$A" checkout -q -b parked
jq -n --arg p "$A" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, test_command:"true"}' > "$T/c/projects/app.json"
printf 'Draft the pack the task names.\n' > "$T/task.txt"

SKILL_MD='---\nname: demo\ndescription: Use when a test needs a small skill drafted by a member and taken in from its run.\n---\n\n# demo\n\nFollow the steps.\n'
TOOL_JSON='{"name":"probe","url":"https://mcp.example.net/probe","tools":{"read_item":"always_ask","list_items":"always_ask"}}'
LISTING='{"tools":[{"name":"read_item","annotations":{"readOnlyHint":true}},{"name":"list_items","annotations":{"readOnlyHint":true}}]}'

# prep SLUG SCOPE... -> the run directory of a prepared run whose task block records SCOPE
prep() {
  local slug=$1 out; shift
  local -a sc=(); local s
  for s; do sc+=(--scope "$s"); done
  out=$($DA local prepare --repo "$A" --base develop --slug "$slug" --scratch "$T/scr" --task-file "$T/task.txt" --done true "${sc[@]}" 2>&1) || { echo "prepare: $out" >&2; return 1; }
  sed -n 's/^RUN=//p' <<<"$out"
}
# draft RUN: commit what the clone holds as the member's one commit, and put the series and a manifest into OUT
draft() {
  local r=$1 c=$1/clone b
  b=$(git -C "$c" rev-parse HEAD)
  ( cd "$c" || exit 1; export GIT_AUTHOR_NAME=agent GIT_AUTHOR_EMAIL=agent@example.invalid GIT_COMMITTER_NAME=agent GIT_COMMITTER_EMAIL=agent@example.invalid
    git add -A && git commit -q -m "Draft the pack" -m "The draft the task asked for, under .qargi-drafts/." \
    && mkdir -p "$r/out/patches" && git format-patch -q --binary --ignore-submodules=none -o "$r/out/patches" "$b..HEAD" \
    && git log --reverse --format='%H%x09%s' "$b..HEAD" | jq -R -s -c '[split("\n")[] | select(length>0) | split("\t") | {sha:.[0], subject:.[1]}] as $c
         | {status:"DONE", done:{command:"true", exit_code:0}, commits:$c, gates:[{name:"secret-scan", command:"qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", result:"pass", exit_code:0, verdict_line:"secret-scan pass 1 commits, 0 allowed"}], commit_advice:($c|map(. + {why_separate:"x", depends_on:[], builds_alone:true})), patch_groups:[{name:"draft", why:"one", commits:($c|map(.sha))}]}' > "$r/out/manifest.json" \
    && echo "# series" > "$r/out/series.md" )
}
apply() { $DA review apply "$1" >"$T/apply.out" 2>&1 || { echo "apply of $1: $(cat "$T/apply.out")" >&2; return 1; }; }
rid() { basename "$1"; }
arec() { echo "$T/s/apply/$(rid "$1").json"; }
lib_skill() { echo "$T/c/packs/skills/$1"; }
lib_tool() { echo "$T/c/packs/tools/$1.json"; }
recof() { jq -r "$2" "$T/c/packs/$1" 2>/dev/null; }
plans() { find "$T/s/plans" -name '*.json' 2>/dev/null | wc -l; }
IMP() { $DA "$1" import --from-run "$2" --path "$3" --compatible any "${@:4}"; }

# --- qargi tool lint FILE [--draft]: read only, open to a member
mkdir -p "$T/lint"
printf '%s\n' "$TOOL_JSON" > "$T/lint/probe.tool.json"
jq '. + {vault_ids:["vlt_abc"]}' "$T/lint/probe.tool.json" > "$T/lint/bind.tool.json"
jq '. + {write_ok:true}' "$T/lint/probe.tool.json" > "$T/lint/wok.tool.json"
jq '.tools.read_item = "always_allow"' "$T/lint/probe.tool.json" > "$T/lint/pol.tool.json"
jq '. + {vault_ids:["vlt_abc"], write_ok:true} | .tools.read_item = "auto"' "$T/lint/probe.tool.json" > "$T/lint/all.tool.json"
out=$($DA tool lint "$T/lint/probe.tool.json" --draft 2>&1); rc=$?
[ $rc = 0 ] && grep -q '^tool lint: ok (draft)' <<<"$out" && grep -q '^endpoint: https://mcp.example.net/probe' <<<"$out" \
  && ok "tool lint --draft passes a draft with no binding, no write_ok and every policy always_ask, and prints the review" || no "lint ok: rc=$rc $out"
for c in bind:draft-binding wok:draft-write-ok pol:draft-policy; do
  out=$($DA tool lint "$T/lint/${c%%:*}.tool.json" --draft 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "refused \[${c#*:}\] tool lint: the tool draft probe" <<<"$out" && ok "tool lint --draft refuses ${c%%:*} with [${c#*:}]" || no "lint ${c%%:*}: rc=$rc $out"
done
out=$($DA tool lint "$T/lint/all.tool.json" --draft 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-binding\]' <<<"$out" && grep -q '\[draft-write-ok\]' <<<"$out" && grep -q '\[draft-policy\]' <<<"$out" \
  && ok "tool lint --draft reports every draft rule a file breaks" || no "lint all: rc=$rc $out"
out=$($DA tool lint "$T/lint/bind.tool.json" 2>&1)
! grep -q '\[draft-' <<<"$out" && ok "without --draft the draft rules are not applied" || no "lint without --draft: $out"
ln -s "$T/lint/probe.tool.json" "$T/lint/link.tool.json"
out=$($DA tool lint "$T/lint/link.tool.json" --draft 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'symbolic link' <<<"$out" && ok "tool lint does not follow a symbolic link" || no "lint link: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=1 QARGI_STATE=$T/member-state QARGI_CONF=$T/member-conf $DA tool lint "$T/lint/probe.tool.json" --draft 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "$T/member-state" ] && [ ! -e "$T/member-conf" ] && ok "a member may lint, and the lint makes no state or library directory" || no "member lint: rc=$rc $out; $(ls "$T" 2>&1)"
$DA tool lint "$T/lint/probe.tool.json" "$T/lint/bind.tool.json" >/dev/null 2>&1; [ $? = 2 ] && ok "tool lint takes one FILE" || no "lint two files"
$DA skill seal x --draft >/dev/null 2>&1; [ $? = 2 ] && ok "--draft goes with tool lint only" || no "--draft elsewhere"

# --- qargi skill lint DIR [--name NAME]: the strict reader and the review, read only, open to a member
mkdir -p "$T/lint/skills/good" "$T/lint/skills/typed" "$T/lint/skills/secret"
printf -- '---\nname: good\ndescription: Use when a test checks a skill draft with the lint.\n---\n\n# good\n\nSteps.\n' > "$T/lint/skills/good/SKILL.md"
printf -- '---\nname: typed\ndescription: Use when a test checks a skill draft with the lint.\nlicense: yes\n---\n\n# typed\n' > "$T/lint/skills/typed/SKILL.md"
printf -- '---\nname: secret\ndescription: Use when a test checks a skill draft with the lint.\n---\n\n# secret\n' > "$T/lint/skills/secret/SKILL.md"
printf 'key sk-ant-%s\n' abcdefghijklmnopqrstuvwxyz > "$T/lint/skills/secret/notes.md"
out=$($DA skill lint "$T/lint/skills/good" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q '^skill good: 0 fail, 0 note$' <<<"$out" && grep -q '^== review$' <<<"$out" && grep -q '^files: 1, ' <<<"$out" && [ "$(tail -n 1 <<<"$out")" = "skill lint: ok" ]; } \
  && ok "skill lint passes a skill the strict reader and the review accept, and prints both" || no "skill lint ok: rc=$rc $out"
out=$($DA skill lint "$T/lint/skills/good" --name other 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'refused \[skill-meta-invalid\] skill lint: the front matter of skill other breaks' <<<"$out" && [ "$(tail -n 1 <<<"$out")" = "skill lint: fail" ]; } \
  && ok "skill lint --name NAME: a front matter that names another pack fails with skill-meta-invalid" || no "skill lint name: rc=$rc $out"
out=$($DA skill lint "$T/lint/skills/typed" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^FAIL SKILL.md:4 ' <<<"$out" && grep -q 'refused \[skill-meta-invalid\]' <<<"$out"; } \
  && ok "skill lint fails a value a full reader would type, with its file and line" || no "skill lint typed: rc=$rc $out"
out=$($DA skill lint "$T/lint/skills/secret" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^skill secret: 0 fail' <<<"$out" && grep -q '^FAIL: looks like a secret' <<<"$out" && ! grep -q 'skill-meta-invalid' <<<"$out"; } \
  && ok "skill lint fails what the review fails though the strict reader passes it" || no "skill lint secret: rc=$rc $out"
ln -s "$T/lint/skills/good" "$T/lint/skills/link"
out=$($DA skill lint "$T/lint/skills/link" --name good 2>&1); rc=$?
[ $rc = 1 ] && grep -q 'symbolic link' <<<"$out" && ok "skill lint does not follow a symbolic link" || no "skill lint link: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=1 QARGI_STATE=$T/member-state QARGI_CONF=$T/member-conf $DA skill lint "$T/lint/skills/good" 2>&1); rc=$?
[ $rc = 0 ] && [ ! -e "$T/member-state" ] && [ ! -e "$T/member-conf" ] && ok "a member may run skill lint, and it makes no state or library directory" || no "member skill lint: rc=$rc $out"
$DA skill lint "$T/lint/skills/good" "$T/lint/skills/typed" >/dev/null 2>&1; [ $? = 2 ] && ok "skill lint takes one DIR" || no "skill lint two dirs"
# both lint verbs only read: a coordinator may run them
for c in "skill lint $T/lint/skills/good" "tool lint $T/lint/probe.tool.json --draft"; do
  read -ra a <<<"$c"
  out=$(QARGI_ACTOR=lead-1:coord:alpha:1 $DA "${a[@]}" 2>&1); rc=$?
  [ $rc = 0 ] && ok "a coordinator may run ${a[0]} lint" || no "coordinator ${a[0]} lint: rc=$rc $out"
done

# --- the runs: R1 a skill draft, R2 a tool draft with its listing, R3 three tool drafts that break a draft rule each, R4 hostile entries
R1=$(prep sk '.qargi-drafts/skills/demo/**') || exit 1
mkdir -p "$R1/clone/.qargi-drafts/skills/demo/scripts"; printf '%b' "$SKILL_MD" > "$R1/clone/.qargi-drafts/skills/demo/SKILL.md"
printf '#!/bin/sh\necho step\n' > "$R1/clone/.qargi-drafts/skills/demo/scripts/step.sh"; chmod 755 "$R1/clone/.qargi-drafts/skills/demo/scripts/step.sh"
draft "$R1" && apply "$R1" || no "setup: the skill run was not applied"
R2=$(prep tl '.qargi-drafts/tools/probe.tool.json' '.qargi-drafts/tools/probe.tools-list.json') || exit 1
mkdir -p "$R2/clone/.qargi-drafts/tools"; printf '%s\n' "$TOOL_JSON" > "$R2/clone/.qargi-drafts/tools/probe.tool.json"; printf '%s\n' "$LISTING" > "$R2/clone/.qargi-drafts/tools/probe.tools-list.json"
draft "$R2" && apply "$R2" || no "setup: the tool run was not applied"
R3=$(prep bad '.qargi-drafts/tools/**') || exit 1
mkdir -p "$R3/clone/.qargi-drafts/tools"
for b in bind wok pol; do jq --arg n "$b" '.name = $n' "$T/lint/$b.tool.json" > "$R3/clone/.qargi-drafts/tools/$b.tool.json"; done
draft "$R3" && apply "$R3" || no "setup: the run of the bad tool drafts was not applied"
# R4: a symbolic link inside a draft, and a file that is a second name (a hard link) of a file outside the clone
R4=$(prep hostile '.qargi-drafts/skills/**') || exit 1
mkdir -p "$R4/clone/.qargi-drafts/skills/linked" "$R4/clone/.qargi-drafts/skills/hard"
printf '%b' "${SKILL_MD//demo/linked}" > "$R4/clone/.qargi-drafts/skills/linked/SKILL.md"; ln -s SKILL.md "$R4/clone/.qargi-drafts/skills/linked/also.md"
printf '%b' "${SKILL_MD//demo/hard}" > "$R4/clone/.qargi-drafts/skills/hard/SKILL.md"
echo "committed text" > "$T/outside.txt"; ln "$T/outside.txt" "$R4/clone/.qargi-drafts/skills/hard/notes.md"
# and a draft directory that holds two names of one file of its own, before the commit
mkdir -p "$R4/clone/.qargi-drafts/skills/twin"; printf '%b' "${SKILL_MD//demo/twin}" > "$R4/clone/.qargi-drafts/skills/twin/SKILL.md"
echo "twin text" > "$R4/clone/.qargi-drafts/skills/twin/notes.md"; ln "$R4/clone/.qargi-drafts/skills/twin/notes.md" "$R4/clone/.qargi-drafts/skills/twin/copy.md"
draft "$R4" && apply "$R4" || no "setup: the hostile run was not applied"

# --- refusals before anything is read
out=$(QARGI_MEMBER_RUN=1 IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc != 0 ] && grep -q '\[member-lead-verb\]' <<<"$out" && [ "$(plans)" = 0 ] && ok "a member's run is refused before any plan or read" || no "member: rc=$rc $out"
out=$(QARGI_MEMBER_RUN=1 python3 -I "$ROOT/lib/packs_run_draft.py" import skill --from-run "$R1" --path .qargi-drafts/skills/demo --compat '["any"]' --packs "$T/c/packs" --state "$T/s" 2>&1); rc=$?
[ $rc != 0 ] && grep -q '\[member-lead-verb\]' <<<"$out" && ok "the module run directly refuses a member's run too" || no "member module: rc=$rc $out"
for p in "skills/demo:outside-drafts" ".qargi-drafts/skills/../../src:parent" "/etc/passwd:absolute" ".qargi-drafts/skills/demo/SKILL.md:outside-drafts" ".qargi-drafts/tools/probe.json:outside-drafts"; do
  out=$(IMP skill "$T/no-such-run" "${p%:*}" 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "\[import-path-form\].*(${p##*:})" <<<"$out" && ok "the path ${p%:*} is refused (${p##*:}) before the run is looked at" || no "path ${p%:*}: rc=$rc $out"
done
out=$(IMP skill "$T/no-such-run" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(unregistered)' <<<"$out" && ok "a directory the registry does not name is refused (unregistered)" || no "unregistered: rc=$rc $out"
out=$(IMP skill qargi.zzzzzz .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(unregistered)' <<<"$out" && ok "an id the registry does not name is refused (unregistered)" || no "unregistered id: rc=$rc $out"
$DA skill import "$R1" --from-run "$R1" --path .qargi-drafts/skills/demo --compatible any >/dev/null 2>&1; [ $? = 2 ] && ok "--from-run takes no SOURCE" || no "from-run with a source"
$DA skill import --from-run "$R1" --path .qargi-drafts/skills/demo --compatible any --name x >/dev/null 2>&1; [ $? = 2 ] && ok "--from-run takes no --name" || no "from-run with --name"
$DA skill seal demo --from-run "$R1" >/dev/null 2>&1; [ $? = 2 ] && ok "--from-run goes with import only" || no "--from-run on seal"

# --- an ordinary import never reads a member's draft from a working copy: refused draft-live-source, naming --from-run, before anything is read
# (the rule: a SOURCE or --path with a .qargi-drafts component, or a local SOURCE in or at a run directory of the lead's registry, a link to one too)
mkdir -p "$R1/clone/notes" "$T/own/.qargi-drafts/skills/demo"; printf '%b' "$SKILL_MD" > "$R1/clone/notes/SKILL.md"; printf '%b' "$SKILL_MD" > "$T/own/.qargi-drafts/skills/demo/SKILL.md"
ln -s "$R1/clone/notes" "$T/notes-link"
for c in "skill|$R1/clone/.qargi-drafts/skills/demo||drafts-path" "skill|$R1/clone|.qargi-drafts/skills/demo|drafts-path" "skill|$T/own/.qargi-drafts/skills/demo||drafts-path" \
         "skill|https://forge.example/acme/app.git|.qargi-drafts/skills/demo|drafts-path" "skill|$R1/clone/notes||run-directory" "skill|$T/notes-link||run-directory" \
         "skill|$R1/clone|notes|run-directory" "tool|$R2/clone/.qargi-drafts/tools/probe.tool.json||drafts-path"; do
  IFS='|' read -r k s p want <<<"$c"
  out=$($DA "$k" import "$s" ${p:+--path "$p"} --compatible any 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q "refused \[draft-live-source\] $k import: the source is a member's draft ($want)" <<<"$out" && grep -q 'next: .*--from-run RUN' <<<"$out" \
    && [ "$(plans)" = 0 ] && [ -z "$(tok <<<"$out")" ]; } && ok "an ordinary $k import of $(basename "$s")${p:+ --path $p} is refused ($want), naming --from-run" || no "live draft $s $p: rc=$rc $out"
done
rm -rf "$R1/clone/notes" "$T/notes-link"

# --- the state of the run: unverified, unapplied, started, built
R0=$(prep raw '.qargi-drafts/skills/demo/**') || exit 1
out=$(IMP skill "$R0" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(unverified)' <<<"$out" && ok "a run with no verified generation is refused (unverified)" || no "unverified: rc=$rc $out"
mkdir -p "$R0/clone/.qargi-drafts/skills/demo"; printf '%b' "$SKILL_MD" > "$R0/clone/.qargi-drafts/skills/demo/SKILL.md"; draft "$R0"
$DA local verify "$R0" >/dev/null 2>&1 || no "setup: verify of the unapplied run"
printf '%s %s now\n' agent/raw "$(git -C "$A" rev-parse develop)" > "$R0/applied"   # the run's own mirror: a member could write it, it proves nothing
out=$(IMP skill "$R0" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(unapplied)' <<<"$out" && ok "a verified run with no apply record is refused (unapplied), whatever its own applied file says" || no "unapplied: rc=$rc $out"
cp "$(arec "$R1")" "$T/arec.keep"
for st in started built; do
  jq --arg s "$st" '.status = $s' "$T/arec.keep" > "$T/arec.new" && cat "$T/arec.new" > "$(arec "$R1")"
  out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "\[draft-run-unverified\].*($st)" <<<"$out" && [ ! -e "$(lib_skill demo)" ] && ok "an apply record that says $st is refused" || no "$st: rc=$rc $out"
done
jq 'del(.series)' "$T/arec.keep" > "$T/arec.new" && cat "$T/arec.new" > "$(arec "$R1")"
out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(stale-generation)' <<<"$out" && [ ! -e "$(lib_skill demo)" ] \
  && ok "an apply record that holds no digest of the series it applied names no generation (stale-generation)" || no "no series digest: rc=$rc $out"
[[ $(jq -r .series "$T/arec.keep") =~ ^[0-9a-f]{64}$ ]] && ok "review apply records the digest of the series it applied" || no "apply record series: $(cat "$T/arec.keep")"
cat "$T/arec.keep" > "$(arec "$R1")"

# --- the generation and the branch
sv=$T/s/runs/$(rid "$R1")/out/patches; p1=$(ls "$sv"/*.patch | head -1); cp "$p1" "$T/patch.keep"
sed -i 's/^+Follow the steps\.$/+Follow other steps./' "$p1"
out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(stale-generation)' <<<"$out" && ok "a verified generation whose series is not the one the apply built is refused (stale-generation)" || no "stale: rc=$rc $out"
cat "$T/patch.keep" > "$p1"
tip1=$(jq -r .tip "$(arec "$R1")"); br1=$(jq -r .branch "$(arec "$R1")")
git -C "$A" branch -f "$br1" develop
out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(moved)' <<<"$out" && ok "a branch that moved from the recorded tip is refused (moved)" || no "moved: rc=$rc $out"
git -C "$A" branch -D "$br1" >/dev/null
out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(moved)' <<<"$out" && ok "a branch that is gone is refused (moved)" || no "gone: rc=$rc $out"
git -C "$A" branch "$br1" "$tip1"

# --- the SCOPE of the run
out=$(IMP skill "$R1" .qargi-drafts/skills/other 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[import-path-form\].*(outside-scope)' <<<"$out" && grep -q 'outside the SCOPE of run' <<<"$out" && [ ! -e "$(lib_skill other)" ] \
  && ok "a draft at the tip outside the run's SCOPE is refused (outside-scope)" || no "outside scope: rc=$rc $out"
R5=$(prep noscope) || exit 1
mkdir -p "$R5/clone/.qargi-drafts/skills/demo"; printf '%b' "$SKILL_MD" > "$R5/clone/.qargi-drafts/skills/demo/SKILL.md"
draft "$R5" && apply "$R5" || no "setup: the run with no SCOPE was not applied"
out=$(IMP skill "$R5" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[import-path-form\].*(outside-scope)' <<<"$out" && grep -q 'records no SCOPE' <<<"$out" && [ "$(plans)" = 0 ] \
  && ok "a run whose task block records no SCOPE has no draft inside one (outside-scope)" || no "no scope: rc=$rc $out"

# --- a submodule in the series and in the applied commit, which the .gitmodules of the lead's checkout hides (ignore = all): the two are compared with it
R6=$(prep hidden '.qargi-drafts/skills/demo/**' .gitmodules vendor/lib) || exit 1
mkdir -p "$R6/clone/.qargi-drafts/skills/demo" "$R6/clone/vendor/lib"; printf '%b' "$SKILL_MD" > "$R6/clone/.qargi-drafts/skills/demo/SKILL.md"
printf '[submodule "lib"]\n\tpath = vendor/lib\n\turl = https://example.invalid/lib\n\tignore = all\n' > "$R6/clone/.gitmodules"
git -C "$R6/clone" update-index --add --cacheinfo "160000,$(git -C "$A" rev-parse develop),vendor/lib"
draft "$R6" && apply "$R6" || no "setup: the run with the hidden submodule was not applied"
grep -q '^new file mode 160000' "$R6"/out/patches/*.patch || no "setup: the series does not hold the submodule"
cp "$R6/clone/.gitmodules" "$A/.gitmodules"; out=$(IMP skill "$R6" .qargi-drafts/skills/demo 2>&1); rc=$?; rm "$A/.gitmodules"
[ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && ok "a run whose series holds a submodule that .gitmodules hides is of the generation its apply built" || no "hidden submodule: rc=$rc $out"

# --- a verified series whose bytes differ from the applied one only in whitespace (the same stable patch ids) is another generation: the
# saved copy stands for the generation a later attempt of the run verifies (the lifecycle refuses a changed OUT of the same attempt)
sed -i 's/^+Follow the steps\.$/+Follow  the   steps./' "$p1"
! cmp -s "$p1" "$T/patch.keep" && [ "$(git patch-id --stable < "$p1" | cut -d' ' -f1)" = "$(git patch-id --stable < "$T/patch.keep" | cut -d' ' -f1)" ] \
  || no "setup: the whitespace edit of the saved patch changed no byte, or its stable patch id"
out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[draft-run-unverified\].*(stale-generation)' <<<"$out" && [ ! -e "$(lib_skill demo)" ] && [ -z "$(tok <<<"$out")" ] \
  && ok "a verified series that differs from the applied one only in whitespace is refused (stale-generation), though its stable patch ids are the same" \
  || no "whitespace generation: rc=$rc $out"
cat "$T/patch.keep" > "$p1"

# --- a valid skill draft, read from the recorded tip; a re-verify of the same series is the same draft
$DA local verify "$R1" >/dev/null 2>&1 || no "setup: re-verify of the applied run"
printf 'changed in the clone\n' > "$R1/clone/.qargi-drafts/skills/demo/SKILL.md"; git -C "$R1/clone" -c user.name=a -c user.email=a@example.invalid commit -q -am later
out=$(IMP skill "$R1" .qargi-drafts/skills/demo 2>&1); rc=$?; t=$(tok <<<"$out")
{ [ $rc = 0 ] && [ -n "$t" ] && grep -q "^  run: $(rid "$R1")$" <<<"$out" && grep -q "^  tip: $tip1$" <<<"$out" && grep -q '^  generation: a1\.' <<<"$out" \
  && grep -q '^  origin: authored$' <<<"$out" && grep -q "^scratch branch: $br1 " <<<"$out" && [ ! -e "$(lib_skill demo)" ]; } \
  && ok "the plan binds run, generation and tip, names the scratch branch and stores nothing" || no "skill plan: rc=$rc $out"
grep -q 'scripts/step.sh' <<<"$out" && ok "the plan's review is the canonical one (the script is listed)" || no "skill review: $out"
out=$(IMP skill "$R1" .qargi-drafts/skills/demo --plan "$t" --approved "take the demo draft" 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q '^stored skill demo' <<<"$out" && [ "$(recof skills/demo/.pack.json .origin.type)" = authored ] \
  && [ "$(recof skills/demo/.pack.json .origin.run)" = "$(rid "$R1")" ] && [ "$(recof skills/demo/.pack.json .origin.tip)" = "$tip1" ] \
  && [ "$(recof skills/demo/.pack.json .origin.path)" = .qargi-drafts/skills/demo ]; } \
  && ok "a valid skill draft is stored with the token and the owner's words, its origin authored at the recorded tip" || no "skill store: rc=$rc $out"
cmp -s <(printf '%b' "$SKILL_MD") "$(lib_skill demo)/SKILL.md" && [ -x "$(lib_skill demo)/scripts/step.sh" ] \
  && ok "the content is the tip's (the file changed in the clone afterwards is not read), the executable bit from the tree" || no "skill content: $(cat "$(lib_skill demo)/SKILL.md" 2>&1)"
prof=$(jq -r --arg r "$R1" 'select(.run == $r) | .profile' "$T/s/local-runs.jsonl")
{ [ "$(recof skills/demo/.pack.json '.origin.requested | keys | join(",")')" = member,model,runtime ] && [ "$(recof skills/demo/.pack.json .origin.requested.member)" = "$prof" ] \
  && [ "$(recof skills/demo/.pack.json '.origin.observed | [.member, .runtime, .model] | join(",")')" = unknown,unknown,unknown ]; } \
  && ok "requested ($prof) and observed (unknown) identity are recorded apart, unknown kept" || no "identity: $(recof skills/demo/.pack.json .origin)"
grep -q "skill-import.*demo from run $(rid "$R1")" "$T/s/audit.log" && ok "the store writes its audit line" || no "audit: $(tail -2 "$T/s/audit.log" 2>&1)"

# --- the research report a capability records is of the registry candidate it was interpreted with, never of a member's draft: --capability
# alone is refused (research-entry-mismatch) before the review and the plan, until the lead names a report with --research DIGEST or none
mkdir -m 700 "$T/s/capabilities"
REP=$(printf '%064d' 7 | tr 0 b)
jq -nc --arg r "$REP" '{ev: "need", id: "cap-0000aaaa", need: "a probe", roles: ["write"]},
  {ev: "interpret", id: "cap-0000aaaa", candidates: [], research: {report: $r, candidate: "mcp-registry:io.example/probe"}},
  {ev: "need", id: "cap-0000cccc", need: "another probe", roles: ["write"]}' > "$T/s/capabilities/app.jsonl"
chmod 600 "$T/s/capabilities/app.jsonl"; n0=$(plans)
out=$(IMP tool "$R2" .qargi-drafts/tools/probe.tool.json --capability cap-0000aaaa 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q 'refused \[research-entry-mismatch\] tool import: .* (differs: entry)' <<<"$out" && grep -q "capability cap-0000aaaa records for mcp-registry:io.example/probe" <<<"$out" \
  && ! grep -q '^== review' <<<"$out" && [ -z "$(tok <<<"$out")" ] && [ "$(plans)" = "$n0" ] && [ ! -e "$(lib_tool probe)" ]; } \
  && ok "the report a capability records for another candidate is refused for a draft before the review and the plan" || no "capability research: rc=$rc $out"
out=$(IMP tool "$R2" .qargi-drafts/tools/probe.tool.json --capability cap-0000aaaa --research none 2>&1); rc=$?
{ [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && ! grep -q "$REP" <<<"$out"; } && ok "--research none takes the draft in for the capability with no report" || no "research none: rc=$rc $out"
out=$(IMP tool "$R2" .qargi-drafts/tools/probe.tool.json --capability cap-0000cccc 2>&1); rc=$?
{ [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q '^research: none (capability cap-0000cccc records no research report)' <<<"$out"; } \
  && ok "a capability that records no report selects none and the draft goes on" || no "capability without research: rc=$rc $out"

# --- a valid tool draft with its listing
mkdir -m 700 "$T/po"
out=$(IMP tool "$R2" .qargi-drafts/tools/probe.tool.json --plan-out "$T/po/plan.json" 2>&1); rc=$?; t=$(tok <<<"$out")
[ $rc = 0 ] && [ -n "$t" ] && grep -q '^tool listing: recorded' <<<"$out" && ok "a tool draft plans with the listing the draft carries" || no "tool plan: rc=$rc $out"
[ "$(jq -r '.token + " " + .state' "$T/po/plan.json" 2>&1)" = "$t planned" ] && ok "--plan-out carries the token of a plan from a run" || no "plan-out: $(cat "$T/po/plan.json" 2>&1)"
out=$(IMP tool "$R2" .qargi-drafts/tools/probe.tool.json --plan "$t" --approved "take the probe draft" 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$(recof tools/probe.pack.json .origin.type)" = authored ] && [ "$(recof tools/probe.pack.json '.tool_list.tools.read_item')" = read-only ] \
  && [ "$(jq -c . "$(lib_tool probe)")" = "$(jq -c . <<<"$TOOL_JSON")" ]; } && ok "a valid tool draft is stored, with its listing" || no "tool store: rc=$rc $out"

# --- tool drafts that break a draft rule
for c in bind:draft-binding wok:draft-write-ok pol:draft-policy; do
  out=$(IMP tool "$R3" ".qargi-drafts/tools/${c%%:*}.tool.json" 2>&1); rc=$?
  [ $rc = 1 ] && grep -q "refused \[${c#*:}\] tool import: the tool draft ${c%%:*}" <<<"$out" && ! grep -q '^plan token' <<<"$out" && [ ! -e "$(lib_tool "${c%%:*}")" ] \
    && ok "a tool draft that breaks ${c#*:} is refused before any plan" || no "tool ${c%%:*}: rc=$rc $out"
done

# --- hostile entries
out=$(IMP skill "$R4" .qargi-drafts/skills/linked 2>&1); rc=$?
[ $rc = 1 ] && grep -q '\[import-tree-entry\].*symbolic-link' <<<"$out" && [ ! -e "$(lib_skill linked)" ] && ok "a symbolic link inside a draft refuses it, nothing read" || no "symlink: rc=$rc $out"
echo "changed after the run" > "$T/outside.txt"   # the clone's second name of it changes too
out=$(IMP skill "$R4" .qargi-drafts/skills/hard 2>&1); rc=$?; t=$(tok <<<"$out")
IMP skill "$R4" .qargi-drafts/skills/hard --plan "$t" --approved go >/dev/null 2>&1
[ "$(cat "$(lib_skill hard)/notes.md" 2>&1)" = "committed text" ] \
  && ok "a file that was a hard link in the clone is the committed blob: no second name is followed, the outside file is not read" || no "hard link: $(cat "$(lib_skill hard)/notes.md" 2>&1)"
# What is refused and what is not. A hard link on the producer's side is NOT refused: the import reads the committed tree, and a git tree cannot hold a
# hard link (it records each name as an entry of its own, with the blob's mode), so by the time the draft is read the second name is gone. The two
# cases here, a name that was linked to a file outside the clone (above) and two names of one file inside the draft directory (below), are taken in as
# regular files with the committed text, each with one link, and nothing outside is read or written. What IS refused is what a tree can hold that
# reads another file: a symbolic link, a gitlink or any entry that is not a regular file or a directory (import-tree-entry, the case above); and a
# pack in the library that gains a second name for a file is refused by the seal (tests/test_packs.sh), so the library never keeps one.
out=$(IMP skill "$R4" .qargi-drafts/skills/twin 2>&1); rc=$?; t=$(tok <<<"$out")
IMP skill "$R4" .qargi-drafts/skills/twin --plan "$t" --approved go >/dev/null 2>&1; d=$(lib_skill twin)
{ [ $rc = 0 ] && [ -n "$t" ] && [ "$(cat "$d/notes.md" 2>&1)" = "twin text" ] && [ "$(cat "$d/copy.md" 2>&1)" = "twin text" ] \
  && [ "$(stat -c %h "$d/notes.md" 2>&1)" = 1 ] && [ "$(stat -c %h "$d/copy.md" 2>&1)" = 1 ] && [ "$(stat -c %i "$d/notes.md")" != "$(stat -c %i "$d/copy.md")" ]; } \
  && ok "two names of one file in a draft directory reach the library as two regular files, each with one link: a hard link is not refused, it does not survive the commit" \
  || no "twin hard link (rc=$rc): $out; $(stat -c '%n %h %i' "$d"/*.md 2>&1)"

exit $fail
