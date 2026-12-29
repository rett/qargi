#!/usr/bin/env bash
# qargi setup: what it finds, one plan and one token for every verb it stands for, the same stored answers as those verbs, and a set-up that
# stopped half way goes on. The agent programs are stubs. Run: tests/test_setup.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
ROOT=$PWD; T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
NONE=$(python3 -I tests/hermetic.py hide "$T/noagent" claude codex) || exit 1
cd "$T" || exit 1
unset QARGI_PROJECT QARGI_CONF QARGI_STATE
export HOME=$T/home; mkdir -p "$HOME" "$T/claude" "$T/codex"
printf '#!/bin/sh\ntouch %q\n' "$T/claude-ran" > "$T/claude/claude"; printf '#!/bin/sh\necho codex-cli 0.1.2\n' > "$T/codex/codex"; chmod 755 "$T"/c*/c*
G="git -c user.name=t -c user.email=t@example.net"
# repo DIR FILE TEXT: a repository of one commit
repo() { mkdir -p "$1"; git init -q -b main "$1"; mkdir -p "$(dirname "$1/$2")"; printf '%b' "$3" > "$1/$2"; $G -C "$1" add -A; $G -C "$1" commit -q -m one; }
# su HOME PROGRAMS DIR ARG...: OUT and RC of setup run in DIR, with those stubs on PATH and the data of that home
su() { local h=$1 p=$NONE d=$3 w; for w in $2; do p=$T/$w:$p; done; shift 3; OUT=$(cd "$d" && PATH=$p QARGI_HOME=$T/$h $DA setup "$@" 2>&1); RC=$?; }
tok() { sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$OUT"; }
stored() { ls "$T/$1/config/projects" 2>/dev/null; }
# files DIR: everything but the index, which git status refreshes
files() { find "$1" -type f ! -path '*/.git/index' -exec sha256sum {} + | sort; git -C "$1" for-each-ref; }

# --- what it finds
repo "$T/mk" Makefile '.PHONY: test\nlint test: x\nx:\n\ttrue\n'
repo "$T/js" package.json '{"scripts": {"test": "node t.js"}}\n'
repo "$T/py" pyproject.toml '[tool.pytest.ini_options]\n'
repo "$T/rs" Cargo.toml '[package]\nname = "x"\n'
repo "$T/no-ne" README.md 'x\n'
repo "$T/npm" package.json '{"scripts": {"test": "echo \\"Error: no test specified\\" \&\& exit 1"}}\n'
repo "$T/var" Makefile 'test := x\nall:\n\ttrue\n'
while IFS='|' read -r d name want; do
  before=$(files "$T/$d"); su a codex "$T/$d"
  { [ $RC = 0 ] && [ -n "$(tok)" ] && grep -Eq "^  name +$name " <<<"$OUT" && grep -Eq "^  test command +$want " <<<"$OUT" && grep -Eq "^  branches +main +plain: tasks start from main " <<<"$OUT" \
    && grep -Eq "^  agent program +codex 0.1.2 +the only one on PATH" <<<"$OUT" && [ "$(wc -l <<<"$OUT")" -le 25 ]; } \
    && ok "$d: the found lines, a token, at most 25 lines" || no "$d (rc=$RC): $OUT"
  { [ "$(files "$T/$d")" = "$before" ] && [ -z "$(stored a)" ]; } && ok "$d: a plan writes nothing in the repository and stores nothing" || no "$d changed"
done <<'EOF'
mk|mk|make test
js|js|npm test
py|py|python3 -m pytest
rs|rs|cargo test
no-ne|none|none +none recognised; tasks work without it
npm|npm|none
var|var|none
EOF

# --- no token while something is open
held() { # WHAT PATTERN
  { [ $RC = 1 ] && [ -z "$(tok)" ] && ! grep -q -- "--plan [0-9a-f]" <<<"$OUT" && grep -qE -- "$2" <<<"$OUT" && [ -z "$(stored a)" ]; } && ok "$1: no token, exit 1, and it says what is needed" || no "$1 (rc=$RC): $OUT"
}
su a "claude codex" "$T/mk"; held "two agent programs" "agent program +2 found: claude, codex. Choose one: --agent claude-code   or   --agent codex"
su a "claude codex" "$T/mk" --plan 0123456789ab --approved go; held "and with words" "nothing stored"
git init -q -b main "$T/empty"; su a codex "$T/empty"; held "a repository without a commit" "a commit +the repository has none yet"
repo "$T/odd" a x; git -C "$T/odd" branch -m work; su a codex "$T/odd"; held "no known branch" "none of master, main, trunk or develop"
# the steps the message gives, run as they are printed
route() { (cd "$T/odd" && PATH=$T/codex:$NONE QARGI_HOME=$T/g eval "$1" 2>&1); }
step=$(sed -n "s#^    qargi \\(project attach .*\\)#$DA \\1#p" <<<"$OUT"); name=$(sed -n "s#^    qargi \\(project set .*\\)#$DA \\1#p" <<<"$OUT")
t=$(route "$step" | sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p'); { route "$step --plan $t --approved go" && route "${name/BRANCH/work}"; } > "$T/route"
su g codex "$T/odd"; { [ $RC = 0 ] && [ -n "$(tok)" ] && grep -Eq "^  branches +work +plain: tasks start from work " <<<"$OUT"; } && ok "the steps that message gives lead to a plan" || no "route (rc=$RC): $(cat "$T/route") $OUT"
repo "$T/tokenurl" a x; git -C "$T/tokenurl" remote add origin https://me:s3cret@example.net/acme/x.git
su a codex "$T/tokenurl"; held "an origin with a sign-in" "--url https://HOST/OWNER/REPO"
grep -q s3cret <<<"$OUT" && no "the sign-in was printed" || ok "and the sign-in is not printed"
mkdir "$T/plaindir"; su a codex "$T/plaindir"; held "no repository" "not in a git repository"
su a codex "$T/mk" --agent stand-in; held "the stand-in of qargi try" "setup knows claude-code and codex"
su a codex "$T/mk" --agent claude-code; held "an agent program that is not on PATH" "not on PATH \(looked for claude\)"

# --- the plan names every step, and the stored answers are those of the verbs
M=$T/mk; su a claude "$M"; t=$(tok)
for w in "qargi project attach $M --name mk --methodology plain --provider-local claude-code" "qargi agent add worker --project mk" "qargi agent add reviewer --project mk"; do
  grep -qxF "  $w" <<<"$OUT" && ok "the plan names: ${w%% --*}" || no "not in the plan: $w: $OUT"
done
grep -q "one approval for these 3 commands" <<<"$OUT" && [ "$(wc -l <<<"$OUT")" -le 25 ] && ok "one approval for the three, in at most 25 lines" || no "plan: $OUT"
[ "$(jq -c '.verbs | [.setup, ."project attach"] | map(del(.why))' "$ROOT/lib/approvals.json" | jq -c '.[0] == .[1] and .[0].class == "ask"')" = true ] && ok "it asks as project attach does, always" || no "class"
status=$(git -C "$M" status --porcelain)
hand() { PATH=$T/claude:$NONE QARGI_HOME=$T/hand $DA "$@" 2>&1; }
A=(project attach "$M" --name mk --methodology plain --provider-local claude-code)
h=$(hand "${A[@]}" | sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p'); { hand "${A[@]}" --plan "$h" --approved go && hand agent add worker --project mk && hand agent add reviewer --project mk; } >/dev/null || no "by hand"
cp -r "$M/.claude" "$T/handfiles"; rm -r "$M/.claude"; : > "$M/.git/info/exclude"
su a claude "$M" --plan "$t"; { [ $RC = 1 ] && [ -z "$(stored a)" ]; } && ok "a token without words stores nothing" || no "token alone (rc=$RC): $OUT"
# blank HOME WHAT CHECK: blank words, through bin/qargi and as the verb itself gets them, with the token of the plan in t
blank() {
  local h=$1 d=$2 p; shift 2
  su "$h" claude "$d" --plan "$t" --approved '  '; { [ $RC = 1 ] && grep -qF "[approval-missing]" <<<"$OUT" && "$@"; } || return 1
  for p in '  ' $'\t'; do
    OUT=$(cd "$d" && PATH=$T/claude:$NONE QARGI_HOME=$T/$h python3 -I -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); import setup_project; sys.exit(setup_project.main(sys.argv[1:]))' "$ROOT/lib" --plan "$t" --approved "$p" 2>&1); RC=$?
    { [ $RC = 1 ] && grep -qF "[approval-missing]" <<<"$OUT" && "$@"; } || return 1
  done
}
unstored() { [ -z "$(stored a)" ] && [ ! -e "$M/.claude" ]; }
blank a "$M" unstored && ok "blank words are refused, and a new project is not stored" || no "blank words, new project (rc=$RC): $OUT"
su a claude "$M" --approved go; { [ $RC = 1 ] && grep -qF "[plan-missing]" <<<"$OUT" && [ -z "$(stored a)" ]; } && ok "words without a token store nothing" || no "words alone (rc=$RC): $OUT"
OUT=$(cd "$M" && QARGI_MEMBER_RUN=$T/run PATH=$T/claude:$NONE QARGI_HOME=$T/a $DA setup --plan "$t" --approved go 2>&1); RC=$?
{ [ $RC = 2 ] && grep -qF "[member-lead-verb]" <<<"$OUT" && [ -z "$(stored a)" ]; } && ok "a member run is refused" || no "member (rc=$RC): $OUT"
su a claude "$M" --plan "$t" --approved "store it"
{ [ $RC = 0 ] && grep -qx "stored: project mk (approved: store it)" <<<"$OUT" && grep -qF '/qargi-task "Describe one small change here." --done '"'make test'" <<<"$OUT"; } && ok "with the token and words it stores, and gives the first task" || no "apply (rc=$RC): $OUT"
ans() { jq -S 'del(.id)' "$T/$1/config/projects/mk.json"; }; mem() { jq -S 'del(.. | .created?)' "$T/$1/config/agents.json"; }
{ [ -n "$(ans a)" ] && [ "$(ans a)" = "$(ans hand)" ] && [ "$(mem a)" = "$(mem hand)" ] && diff -r "$M/.claude" "$T/handfiles" >/dev/null; } && ok "the answers, the members and their files are those of the verbs run by hand" || no "differ: $(diff <(ans a; mem a) <(ans hand; mem hand))"
{ [ "$(git -C "$M" status --porcelain)" = "$status" ] && [ -z "$status" ]; } && ok "git status of the repository is empty" || no "status: $(git -C "$M" status --porcelain)"
[ "$(jq -r 'select(.verb == "setup" or .verb == "project:attach") | .approved' "$T/a/state/audit.log" | sort | uniq -c | xargs)" = "2 store it" ] && ok "the words are in the audit lines of setup and of attach" || no "audit: $(cat "$T/a/state/audit.log")"
su a claude "$M"; { [ $RC = 0 ] && [ -z "$(tok)" ] && grep -q "set up already" <<<"$OUT"; } && ok "again: nothing left to store" || no "again (rc=$RC): $OUT"
su a claude "$M" --test "make all"; { [ $RC = 1 ] && grep -q "qargi project set mk test_command VALUE" <<<"$OUT"; } && ok "a stored answer is not changed" || no "stored answer (rc=$RC): $OUT"
[ ! -e "$T/claude-ran" ] && ok "a program without a version command in its definition was never run" || no "claude was run"
mkdir "$T/other"; repo "$T/other/mk" a x; su a codex "$T/other/mk"; { [ $RC = 1 ] && [ -z "$(tok)" ] && grep -q "mk is the project of $M. Choose another: --name NAME" <<<"$OUT"; } && ok "a name that another repository has is asked for" || no "name (rc=$RC): $OUT"

# --- what changes between the plan and the approval; a command runtime leaves the repository alone
stale() { # WHAT LABEL
  su b codex "$T/js" --plan "$t" --approved go
  { [ $RC = 1 ] && grep -qF "[plan-stale]" <<<"$OUT" && grep -q "moved: .*$2" <<<"$OUT" && [ -z "$(stored b)" ]; } && ok "$1 makes the token stale" || no "$1 (rc=$RC): $OUT"
}
su b codex "$T/js"; t=$(tok); $G -C "$T/js" commit -q --allow-empty -m two; stale "a commit" commit
su b codex "$T/js"; t=$(tok); echo '# changed' >> "$T/codex/codex"; stale "a changed agent program" agent-program
su b codex "$T/js"; t=$(tok); before=$(files "$T/js"); su b codex "$T/js" --plan "$t" --approved go
{ [ $RC = 0 ] && [ "$(files "$T/js")" = "$before" ] && grep -q "qargi local prepare --repo $T/js --base main .* --done 'npm test'" <<<"$OUT"; } && ok "a command runtime: stored, and the repository is byte for byte as it was" || no "codex apply (rc=$RC): $OUT"

# --- half way, and on
repo "$T/half" Makefile 'test:\n\ttrue\n'; echo x > "$T/half/.claude"; su c claude "$T/half"; t=$(tok); su c claude "$T/half" --plan "$t" --approved go
{ [ $RC = 1 ] && [ "$(stored c)" = half.json ] && grep -q "^stored: the answers of half" <<<"$OUT" && grep -q "^not done: qargi agent add worker --project half; qargi agent add reviewer" <<<"$OUT" && grep -q "with qargi setup: its plan then holds only what is left" <<<"$OUT"; } \
  && ok "a step that fails: what is stored, what is not, and how to go on" || no "half way (rc=$RC): $OUT"
rm "$T/half/.claude"; su c claude "$T/half"; t=$(tok)
{ [ $RC = 0 ] && ! grep -q "qargi project attach" <<<"$OUT" && grep -q "one approval for these 2 commands" <<<"$OUT"; } && ok "the next plan holds what is left" || no "next plan (rc=$RC): $OUT"
kept=$(cat "$T/c/config/agents.json" "$T/c/state/audit.log")
unchanged() { [ ! -e "$T/half/.claude" ] && [ "$(cat "$T/c/config/agents.json" "$T/c/state/audit.log")" = "$kept" ]; }
blank c "$T/half" unchanged && ok "blank words are refused with only the members left to add, and none is added" || no "blank words, stored project (rc=$RC): $OUT"
su c claude "$T/half" --plan "$t" --approved go; { [ $RC = 0 ] && [ -f "$T/half/.claude/agents/reviewer.md" ]; } && ok "and its approval completes the set-up" || no "completed (rc=$RC): $OUT"

repo "$T/own" .claude/agents/reviewer.md 'mine\n'; su d claude "$T/own"; t=$(tok); su d claude "$T/own" --plan "$t" --approved go
{ [ $RC = 0 ] && [ "$(cat "$T/own/.claude/agents/reviewer.md")" = mine ] && [ "$(jq -r '.projects.own | keys[]' "$T/d/config/agents.json")" = worker ] && grep -q "is left alone" <<<"$OUT"; } && ok "an agent file of the person is left alone, and said" || no "own file (rc=$RC): $OUT"

# --- no agent program; one that comes later; git-flow
repo "$T/later" Makefile 'test:\n\ttrue\n'; git -C "$T/later" branch develop; su e "" "$T/later"; t=$(tok)
{ [ -n "$t" ] && grep -Eq "^  agent program +none +no claude or codex on PATH" <<<"$OUT" && grep -q "gitflow: tasks start from develop" <<<"$OUT"; } && ok "without an agent program there is a plan all the same; develop means gitflow" || no "no agent (rc=$RC): $OUT"
su e "" "$T/later" --plan "$t" --approved go
{ [ $RC = 0 ] && grep -q "qargi try shows a first task without one" <<<"$OUT" && grep -q "qargi project adopt later" <<<"$OUT" && [ "$(jq .models "$T/e/config/projects/later.json")" = null ]; } && ok "stored without one; it names qargi try, and adopt for the gaps" || no "no agent apply (rc=$RC): $OUT"
su e codex "$T/later"; t=$(tok); { grep -qx "  qargi project set later models.provider.local codex" <<<"$OUT" && grep -q "one approval for this command" <<<"$OUT"; } && ok "once a program is there the plan sets it" || no "later (rc=$RC): $OUT"
su e codex "$T/later" --plan "$t" --approved go; { [ $RC = 0 ] && [ "$(jq -r .models.provider.local "$T/e/config/projects/later.json")" = codex ]; } && ok "and its approval stores it" || no "later apply (rc=$RC): $OUT"
su f codex "$T/py" --json; { jq -e '.token | test("^[0-9a-f]{12}$")' >/dev/null && jq -e '.apply | contains("--approved")' >/dev/null <<<"$OUT"; } <<<"$OUT" && ok "--json gives the token and the call that applies it" || no "json: $OUT"

[ "$fail" = 0 ] && echo "test_setup: all passed" || { echo "test_setup: FAILED"; exit 1; }
