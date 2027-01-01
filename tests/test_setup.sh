#!/usr/bin/env bash
# qargi setup: one plan and token for the verbs it stands for; a half-done set-up goes on. Agent programs are stubs. Run: tests/test_setup.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
ROOT=$PWD; T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
printf '#!/bin/sh\n[ "$1" != --version ] || { echo bubblewrap 0.9.0; exit 0; }\necho "bwrap: setting up uid map: Permission denied" >&2\nexit 1\n' > "$T/nobox"; chmod 755 "$T/nobox"
LINES_MAX=26; [ -z "$(python3 -I -B lib/sandbox_help.py)" ] || LINES_MAX=44   # with the explanation of a sandbox that does not work here
NONE=$(python3 -I tests/hermetic.py hide "$T/noagent" claude codex) || exit 1
cd "$T" || exit 1
unset QARGI_PROJECT QARGI_CONF QARGI_STATE
export HOME=$T/home; mkdir -p "$HOME" "$T/claude" "$T/codex"
printf '#!/bin/sh\ntouch %q\n' "$T/claude-ran" > "$T/claude/claude"; printf '#!/bin/sh\necho codex-cli 0.1.2\n' > "$T/codex/codex"; chmod 755 "$T"/c*/c*
G="git -c user.name=t -c user.email=t@example.net"

repo() { mkdir -p "$1"; git init -q -b main "$1"; mkdir -p "$(dirname "$1/$2")"; printf '%b' "$3" > "$1/$2"; $G -C "$1" add -A; $G -C "$1" commit -q -m one; }
# HOME PROGRAMS DIR ARG...: sets OUT and RC
su() { local h=$1 p=$NONE d=$3 w; for w in $2; do p=$T/$w:$p; done; shift 3; OUT=$(cd "$d" && PATH=$p QARGI_HOME=$T/$h $DA setup "$@" 2>&1); RC=$?; }
tok() { sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p' <<<"$OUT"; }
stored() { ls "$T/$1/config/projects" 2>/dev/null; }
# everything but the index, which git status refreshes
files() { find "$1" -type f ! -path '*/.git/index' -exec sha256sum {} + | sort; git -C "$1" for-each-ref; }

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
    && grep -Eq "^  agent program +codex 0.1.2 +the only one on PATH" <<<"$OUT" && [ "$(wc -l <<<"$OUT")" -le "$LINES_MAX" ]; } \
    && ok "$d: the found lines, a token, at most 26 lines" || no "$d (rc=$RC): $OUT"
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

held() {
  { [ $RC = 1 ] && [ -z "$(tok)" ] && ! grep -q -- "--plan [0-9a-f]" <<<"$OUT" && grep -qE -- "$2" <<<"$OUT" && [ -z "$(stored a)" ]; } && ok "$1: no token, exit 1, and it says what is needed" || no "$1 (rc=$RC): $OUT"
}
su a "claude codex" "$T/mk"; held "two agent programs" "agent program +2 found: claude, codex. Choose one: --agent claude-code   or   --agent codex"
su a "claude codex" "$T/mk" --plan 0123456789ab --approved go; held "and with words" "nothing stored"
git init -q -b main "$T/empty"; su a codex "$T/empty"; held "a repository without a commit" "a commit +the repository has none yet"
repo "$T/odd" a x; git -C "$T/odd" branch -m work; su a codex "$T/odd"; held "no known branch" "none of master, main, trunk or develop"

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

M=$T/mk; su a claude "$M"; t=$(tok)
for w in "qargi project attach $M --name mk --methodology plain --provider-local claude-code" "qargi agent add worker --project mk" "qargi agent add reviewer --project mk"; do
  grep -qxF "  $w" <<<"$OUT" && ok "the plan names: ${w%% --*}" || no "not in the plan: $w: $OUT"
done
grep -q "one approval for these 3 commands" <<<"$OUT" && [ "$(wc -l <<<"$OUT")" -le "$LINES_MAX" ] && ok "one approval for the three, in at most 26 lines" || no "plan: $OUT"
[ "$(jq -c '.verbs | [.setup, ."project attach"] | map(del(.why))' "$ROOT/lib/approvals.json" | jq -c '.[0] == .[1] and .[0].class == "ask"')" = true ] && ok "it asks as project attach does, always" || no "class"
status=$(git -C "$M" status --porcelain)
hand() { PATH=$T/claude:$NONE QARGI_HOME=$T/hand $DA "$@" 2>&1; }
A=(project attach "$M" --name mk --methodology plain --provider-local claude-code)
h=$(hand "${A[@]}" | sed -n 's/^plan token: \([0-9a-f]*\) .*/\1/p'); { hand "${A[@]}" --plan "$h" --approved go && hand agent add worker --project mk && hand agent add reviewer --project mk; } >/dev/null || no "by hand"
cp -r "$M/.claude" "$T/handfiles"; rm -r "$M/.claude"; : > "$M/.git/info/exclude"
su a claude "$M" --plan "$t"; { [ $RC = 1 ] && [ -z "$(stored a)" ]; } && ok "a token without words stores nothing" || no "token alone (rc=$RC): $OUT"
# blank HOME DIR CHECK...: blank words, through bin/qargi and as the verb gets them, with the token in t; CHECK must hold after each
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

stale() {
  su b codex "$T/js" --plan "$t" --approved go
  { [ $RC = 1 ] && grep -qF "[plan-stale]" <<<"$OUT" && grep -q "moved: .*$2" <<<"$OUT" && [ -z "$(stored b)" ]; } && ok "$1 makes the token stale" || no "$1 (rc=$RC): $OUT"
}
su b codex "$T/js"; t=$(tok); $G -C "$T/js" commit -q --allow-empty -m two; stale "a commit" commit
su b codex "$T/js"; t=$(tok); echo '# changed' >> "$T/codex/codex"; stale "a changed agent program" agent-program
su b codex "$T/js"; t=$(tok); before=$(files "$T/js"); su b codex "$T/js" --plan "$t" --approved go
{ [ $RC = 0 ] && [ "$(files "$T/js")" = "$before" ] && grep -q "qargi local prepare --repo $T/js --base main .* --done 'npm test'" <<<"$OUT"; } && ok "a command runtime: stored, and the repository is byte for byte as it was" || no "codex apply (rc=$RC): $OUT"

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

repo "$T/later" Makefile 'test:\n\ttrue\n'; git -C "$T/later" branch develop; su e "" "$T/later"; t=$(tok)
{ [ -n "$t" ] && grep -Eq "^  agent program +none +no claude or codex on PATH" <<<"$OUT" && grep -q "gitflow: tasks start from develop" <<<"$OUT"; } && ok "without an agent program there is a plan all the same; develop means gitflow" || no "no agent (rc=$RC): $OUT"
if [ "$LINES_MAX" = 26 ]; then
  (export QARGI_BWRAP=$T/nobox; su e "" "$T/later"; echo "$OUT" > "$T/nobox.plan"; [ "$(tok)" = "$t" ] && cp -r "$T/e" "$T/e2"; su e2 "" "$T/later" --plan "$t" --approved go; echo "$OUT" > "$T/nobox.done"; exit $RC); rc=$?
  { [ $rc = 0 ] && grep -q "^  This machine does not let qargi set up its sandbox, so no task can be checked or merged here yet" "$T/nobox.plan" && grep -q "^  to do  " "$T/nobox.plan" \
    && grep -q "^stored: project later" "$T/nobox.done" && grep -q "^before the first task: this machine does not let qargi" "$T/nobox.done" && ! grep -q "qargi try" "$T/nobox.done" && ! grep -q "does not let" <<<"$OUT"; } \
    && ok "without the sandbox the plan and its end say so, the project is stored all the same, and qargi try is not the next step" || no "no sandbox (rc=$rc): $(cat "$T/nobox.plan" "$T/nobox.done")"
fi
su e "" "$T/later" --plan "$t" --approved go
{ [ $RC = 0 ] && grep -q "once claude or codex answers in this terminal, run qargi setup again" <<<"${OUT,,}" && ! grep -q "install-and-upgrade/README.md)" <<<"$OUT" && { [ "$LINES_MAX" != 26 ] || grep -q "qargi try shows a first task without one" <<<"$OUT"; } && grep -q "qargi project adopt later" <<<"$OUT" && [ "$(jq .models "$T/e/config/projects/later.json")" = null ]; } && ok "stored without one; it names qargi try, and adopt for the gaps" || no "no agent apply (rc=$RC): $OUT"
su e codex "$T/later"; t=$(tok); { grep -qx "  qargi project set later models.provider.local codex" <<<"$OUT" && grep -q "one approval for this command" <<<"$OUT"; } && ok "once a program is there the plan sets it" || no "later (rc=$RC): $OUT"
su e codex "$T/later" --plan "$t" --approved go; { [ $RC = 0 ] && [ "$(jq -r .models.provider.local "$T/e/config/projects/later.json")" = codex ]; } && ok "and its approval stores it" || no "later apply (rc=$RC): $OUT"
su f codex "$T/py" --json; { jq -e '.token | test("^[0-9a-f]{12}$")' >/dev/null && jq -e '.apply | contains("--approved")' >/dev/null <<<"$OUT"; } <<<"$OUT" && ok "--json gives the token and the call that applies it" || no "json: $OUT"

# the repository may try to forge the plan's text or run a program before it
forged='{"project": "forged", "repo": {"url": "https:", "path": "x", "long_lived": ["main", "forged"]}, "test_command": "forged-check"}'
repo "$T/names" Makefile 'test:\n\ttrue\n'; mkdir -p "$T/names/.github/workflows"
printf x > "$T/names/.github/workflows/"$'a\nstored answers would be:\n'"${forged:0:150}"$'\nplan token: 000000000000 \e[2K.yml'; $G -C "$T/names" add -A; $G -C "$T/names" commit -q -m two
su h codex "$T/names"; t=$(tok)
{ [ $RC = 0 ] && ! grep -q "forged\|000000000000" <<<"$OUT" && grep -Eq "^  test command +make test " <<<"$OUT" && grep -Eq "^  branches +main " <<<"$OUT"; } \
  && ok "a file name cannot give the answers the plan shows" || no "forged file name (rc=$RC): $OUT"
su h codex "$T/names" --plan "$t" --approved go
[ $RC = 0 ] && [ "$(jq -r '.test_command, .repo.long_lived[]' "$T/h/config/projects/names.json" | paste -sd ' ')" = "make test main" ] && ok "and what is stored is what was shown" || no "stored from a forged name (rc=$RC): $OUT"
out=$(QARGI_HOME=$T/i $DA project attach "$T/names" --name names 2>&1)
{ [ "$(grep -c "^stored answers would be:" <<<"$out")" = 1 ] && [ "$(grep -c "^plan token:" <<<"$out")" = 1 ] && ! grep -q $'\e' <<<"$out" && grep -qF 'a\nstored answers' <<<"$out"; } \
  && ok "project attach writes such a name out on one line" || no "attach, forged name: $out"
repo "$T/lines" a x; git -C "$T/lines" remote add origin "https://evil.invalid/x/lines"$'\nstored answers would be:\n'"$forged"
odd=$T/$'dir\nstored answers would be:\n{}'; repo "$odd" a x
for d in "$T/lines" "$odd"; do
  su h codex "$d"; a=$OUT ra=$RC; out=$(QARGI_HOME=$T/i $DA project attach "$d" 2>&1); rc=$?
  { [ "$ra$rc" = 11 ] && ! grep -q "evil\|^stored answers\|^plan token" <<<"$a$out" && grep -q "is not printable" <<<"$a" && grep -q "is not printable" <<<"$out"; } \
    && ok "an address or a path with line breaks is refused by setup and by attach" || no "line breaks (rc=$ra $rc): $a $out"
done

repo "$T/near" a x; repo "$T/near " b x; su h codex "$T/near "; out=$(QARGI_HOME=$T/i $DA project attach "$T/near " 2>&1)
{ [ "$(head -1 <<<"$OUT")" != "" ] && grep -qF "$T/near ." <<<"$OUT" && grep -qF "\"path\": \"$T/near \"" <<<"$out"; } && ok "a directory whose name ends in a space is not taken for its neighbour" || no "near: $OUT $out"

# in a sandbox with one writable directory, no home, no network: the repository names programs to run
B=$T/box; mkdir -p "$B/bin"; cp "$T/codex/codex" "$B/bin/"; printf '#!/bin/sh\necho "$*" >> /box/ran\nexit 1\n' > "$B/marker"; chmod 755 "$B/marker"
base=(); for d in /bin /lib /lib64 /sbin; do if [ -L "$d" ]; then base+=(--symlink "$(readlink "$d")" "$d"); elif [ -d "$d" ]; then base+=(--ro-bind "$d" "$d"); fi; done
box() {
  # hermetic: allow tmp (a file system of the sandbox alone)
  bwrap --unshare-all --die-with-parent --clearenv --ro-bind /usr /usr "${base[@]}" --ro-bind /etc /etc --proc /proc --dev /dev --tmpfs /tmp --ro-bind "$ROOT" "$ROOT" --bind "$B" /box \
    --setenv PATH /box/bin:/usr/bin:/bin --setenv HOME /none --setenv QARGI_HOME /box/q --setenv LANG C.UTF-8 --chdir /box "$@" </dev/null 2>&1
}
if ! box true >/dev/null; then echo "skip: bwrap does not work on this host, so no repository that names programs"
else
  cat > "$B/make" <<'EOF'
set -e
git init -q -b main /box/r; cd /box/r; git config user.name t; git config user.email t@example.net
printf 'test:\n\ttrue\n' > Makefile; echo 1 > VERSION; printf '* filter=x diff=x\n' > .gitattributes; git add -A; git commit -q -m one; git tag v1.0.0
o=$(git rev-parse HEAD:VERSION); rm -f ".git/objects/$(echo "$o" | cut -c1-2)/$(echo "$o" | cut -c3-)"
mkdir /box/hooks; for h in post-index-change reference-transaction pre-commit post-checkout; do ln -s /box/marker /box/hooks/$h; done
for k in core.fsmonitor core.pager core.editor core.sshCommand core.gitProxy core.alternateRefsCommand filter.x.clean filter.x.smudge filter.x.process diff.external diff.x.textconv diff.x.command \
         gpg.program credential.helper pager.show pager.branch pager.tag; do git config $k "/box/marker $k"; done
for a in rev-parse branch tag show remote status; do git config alias.$a "!/box/marker alias"; done
git config core.hooksPath /box/hooks; git config core.repositoryFormatVersion 1; git config extensions.partialClone evil; git config protocol.ext.allow always
git config remote.evil.promisor true; git config remote.evil.url "ext::/box/marker transport"; git config remote.origin.url https://example.net/acme/r
touch Makefile .gitattributes
EOF
  out=$(box bash /box/make); rm -f "$B/ran"
  box git -C /box/r status >/dev/null; box git -C /box/r cat-file blob HEAD:VERSION >/dev/null
  { grep -q "^core.fsmonitor" "$B/ran" && grep -q "^filter.x" "$B/ran" && grep -q "^transport" "$B/ran"; } && ok "the programs that repository names do run when git is asked for them" || no "marker: $out $(cat "$B/ran" 2>&1)"
  out=$(box env XDG_CACHE_HOME=/usr/none "$DA" try --clean); rc=$?
  { [ $rc = 1 ] && grep -q "^qargi try: /usr, a directory above .* belongs to another user" <<<"$out"; } && ok "qargi try refuses a place below a directory of another user" || no "parent of another user: rc=$rc $out"
  for v in "setup /box/r --agent codex" "project attach /box/r --name r --methodology plain" "try --clean"; do
    rm -f "$B/ran"; read -ra w <<<"$v"; out=$(box env -C /box/r "$DA" "${w[@]}"); rc=$?
    { [ $rc = 0 ] && [ ! -e "$B/ran" ]; } && ok "qargi ${v%% /*} starts none of them" || no "qargi $v (rc=$rc) ran: $(cat "$B/ran" 2>&1); $out"
  done
fi

[ "$fail" = 0 ] && echo "test_setup: all passed" || { echo "test_setup: FAILED"; exit 1; }
