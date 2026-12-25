#!/usr/bin/env bash
# `qargi project profile check [NAME] [--profile FILE]`: the profile of a repository still carries the shipped template header (exit 1), a gate command
# the repository does not know is a warning (exit 0), and `project validate` prints the header finding as a WARN line; and lib/project_profile.py resolve,
# the one resolver of the profile a run of qargi local prepare gets. Offline, hermetic.
# Run: tests/test_project_profile.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export QARGI_CONF=$T/c QARGI_STATE=$T/s HOME=$T/h
mkdir -p "$T/c/projects" "$T/c/profiles" "$T/s" "$T/h"
DA=$ROOT/bin/qargi
R=$T/acme-repo; PF=$T/c/profiles/acme-repo.md
mkdir -p "$R"
jq -n --arg r "$R" '{schema:1,project:"acme",repo:{url:"https://github.com/example/acme-repo",path:$r,long_lived:["main"]},
  roles:{build:{base:"@dispatcher",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]}},
  models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/acme.json"
printf 'lint:\n\techo lint\ntest build:\n\techo t\n.PHONY: lint test build\n' > "$R/Makefile"
printf '# acme\n\nRun the suite with `bash tests/run.sh`.\n' > "$R/CLAUDE.md"
snap() { find "$@" -type f -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum | sha256sum; }

# --- no profile is fine
out=$($DA project profile check acme 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^no profile at $PF" <<<"$out"; } && ok "no profile: said, exit 0" || no "no profile (rc=$rc): $out"

# --- the shipped example, copied and not adapted
cp examples/myproject/profile.md "$PF"
before=$(snap "$T/c" "$R")
out=$($DA project profile check acme 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q '^FAIL line 1 still carries the shipped template header: "# Example profile' <<<"$out" && grep -q '^FAIL line 3 still carries the shipped template header: "Copy to' <<<"$out"; } \
  && ok "the template header is a finding (both lines named), exit 1" || no "template header (rc=$rc): $out"
[ "$(snap "$T/c" "$R")" = "$before" ] && ok "the check writes nothing" || no "the check changed a file"
out=$($DA project validate acme 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^WARN: the profile $PF still carries the shipped template header" <<<"$out"; } && ok "project validate prints the header finding as a warning (exit 0)" || no "validate (rc=$rc): $out"
out=$($DA project validate "$T/c/projects/acme.json" 2>&1); grep -q "^WARN: the profile .* template header" <<<"$out" && ok "and for an answers file" || no "validate file: $out"

# --- the same profile with the header replaced: its gates are looked up
sed '1,3d' examples/myproject/profile.md | sed '1i # Profile: acme' > "$PF"
out=$($DA project profile check acme 2>&1); rc=$?
{ [ "$rc" = 0 ] && ! grep -q "^FAIL" <<<"$out"; } && ok "an adapted profile has no header finding, exit 0" || no "adapted (rc=$rc): $out"
grep -q '^WARN line [0-9]*: gate `make gate-go` is not in the instruction files or the Makefile targets' <<<"$out" && ok "a make target the Makefile lacks is a warning" || no "gate-go: $out"
grep -q 'gate `make lint-sh`' <<<"$out" && ok "another missing target is a warning too" || no "lint-sh: $out"
grep -q 'gate `make lint`\|gate `make build`' <<<"$out" && no "a target the Makefile has was flagged: $out" || ok "make targets the Makefile defines (also in a multi-name rule and in .PHONY) are found"
grep -q "internal/\*\*\|README.md\|gate \`docs/\`" <<<"$out" && no "a path was taken for a command: $out" || ok "paths and globs in backticks are not gate commands"
grep -qE "^[0-9]+ warnings" <<<"$out" && ok "the warnings are counted" || no "count: $out"
out=$($DA project validate acme 2>&1); ! grep -q "^WARN: the profile" <<<"$out" && ok "validate prints no header warning for an adapted profile" || no "validate adapted: $out"

# --- a profile whose gates all exist
cat > "$PF" <<'EOF'
# Profile: acme

## Rules
- Use `make nothing-here` never (not in the gates section, so not looked up).

## Gates by path
- `src/**`: `make lint`, `make test`, `bash tests/run.sh`.
- `docs/`, `README.md`: `make lint`.
- Always: `make lint`.

## Review (coordinator)
- `make missing-target`
EOF
out=$($DA project profile check acme 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^ok   3 gate commands" <<<"$out" && ! grep -q "^WARN" <<<"$out"; } && ok "gates found in the Makefile targets and in CLAUDE.md pass, and only the Gates section is read" || no "all found (rc=$rc): $out"
# a script of the repository counts, and a command in AGENTS.md
mkdir -p "$R/tests/tools"; : > "$R/tests/tools/scrub.sh"
printf '## Gates\n- `tests/tools/scrub.sh` and `gofmt -l .` and `go vet ./...`\n' > "$PF"
printf 'Run `gofmt -l .` before you commit.\n' > "$R/AGENTS.md"
out=$($DA project profile check acme 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q 'gate `go vet ./...` is not in' <<<"$out" && ! grep -qE 'scrub\.sh|(^|[^[:alnum:]])gofmt([^[:alnum:]]|$)' <<<"$out"; } && ok "a script that exists and a command in AGENTS.md are found; an unknown one is a warning, exit 0" || no "script/agents (rc=$rc): $out"

# --- --profile FILE, the project from the current directory, no project at all
cp examples/myproject/profile.md "$T/other.md"
out=$($DA project profile check acme --profile "$T/other.md" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q "^profile: $T/other.md" <<<"$out"; } && ok "--profile reads the file given" || no "--profile (rc=$rc): $out"
out=$($DA project profile check --profile "$T/nope.md" acme 2>&1); rc=$?
{ [ "$rc" = 2 ] && grep -q "no such profile file" <<<"$out"; } && ok "a --profile file that is not there is a usage error (exit 2)" || no "missing --profile (rc=$rc): $out"
cp examples/myproject/profile.md "$PF"
out=$(cd "$R" && $DA project profile check 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q "^profile: $PF (repository acme-repo)" <<<"$out"; } && ok "inside the repository the project may be left out" || no "inferred (rc=$rc): $out"
git init -q -b main "$T/bare-repo"; printf '## Gates\n- `make lint`\n' > "$T/p2.md"; printf 'lint:\n\techo\n' > "$T/bare-repo/Makefile"
out=$(cd "$T/bare-repo" && $DA project profile check --profile "$T/p2.md" 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "^ok   1 gate commands" <<<"$out"; } && ok "with no project, the repository of the current directory is used" || no "no project (rc=$rc): $out"
# Keep a public invocation from the scratch directory independently of ancestor markers.
# The exact missing-repository semantics are checked by the controlled case below.
out=$(cd "$T" && $DA project profile check --profile "$T/p2.md" 2>&1); rc=$?
{ [ "$rc" = 0 ] && head -n 1 <<<"$out" | grep -Fq "profile: $T/p2.md"; } \
  && ok "public profile check loads the explicit profile from scratch ancestry" || no "scratch ancestry (rc=$rc): $out"
# Model NO-MARKERS independently of host ancestor markers. Only exists() calls for .git
# on the real cwd ancestry are mocked; profile reads and all other filesystem calls are real.
# repo_dir, check and main remain real. The CLI cases above still cover stored/inferred
# projects and an unregistered Git repo; the CLI usage cases below remain public invocations.
out=$(cd "$T" && python3 -I - "$ROOT/lib" "$QARGI_CONF" "$T/p2.md" 2>&1 <<'PY'
import os
import sys
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
import project_profile

markers = []
here = os.path.realpath(os.getcwd())
while True:
    markers.append(os.path.join(here, ".git"))
    up = os.path.dirname(here)
    if up == here:
        break
    here = up
exists = os.path.exists
observed = []

def no_markers(path):
    if path in markers:
        observed.append(path)
        return False
    return exists(path)

with patch.object(project_profile.os.path, "exists", side_effect=no_markers):
    rc = project_profile.main(["project_profile.py", "check", sys.argv[2], "", sys.argv[3]])
assert observed == markers, (observed, markers)
sys.exit(rc)
PY
); rc=$?
{ [ "$rc" = 0 ] && grep -Fxq "profile: $T/p2.md" <<<"$out" \
  && grep -Fxq 'WARN the repository directory is not known or not found, so the gate commands were not checked (answers repo.path)' <<<"$out" \
  && grep -q '^1 warning (gates are only looked for in those files;' <<<"$out"; } \
  && ok "outside any repository the gates are not checked, said as a warning" || no "no repo (rc=$rc): $out"

# --- resolve: the one resolver of the profile a run gets (qargi local prepare). With the answers of a project the name is its repository's
# (repo.path's directory, else repo.url's last part, else the project's name); without, the directory of --repo or the last part of --repo-url
RC=$T/rc; mkdir -p "$RC/profiles"
res() { python3 -I lib/project_profile.py resolve "$RC" "$@"; }
pj() { jq -n --arg n "$1" --argjson repo "$2" '{schema:1,project:$n,repo:$repo}' > "$T/$1.json"; }
pj widget '{"path":"/x/Widget/.","url":"https://example.invalid/o/other.git"}'
printf '# Profile\n\nGates: `make test`.\n' > "$RC/profiles/Widget.md"
sum=$(sha256sum < "$RC/profiles/Widget.md" | cut -c1-64)
out=$(res "$T/widget.json" "" https://example.invalid/o/other.git)
[ "$(jq -cS 'del(.says)' <<<"$out")" = "$(jq -ncS --arg p "$RC/profiles/Widget.md" --arg s "$sum" '{file:"Widget.md",path:$p,sha256:$s,why:null,name:"Widget"}')" ] \
  && [ "$(jq -r .says <<<"$out")" = "$RC/profiles/Widget.md (sha256 ${sum:0:12}), in the task block" ] \
  && ok "resolve: a run in a project gets the profile named after repo.path's directory (/x/Widget/. read as /x/Widget), whatever the URL, with its sha256" || no "resolve repo.path: $out"
pj tool '{"url":"https://example.invalid/o/Tool.git"}'
out=$(res "$T/tool.json" "" https://example.invalid/o/Tool.git)
{ [ "$(jq -c '[.file, .sha256, .why, .name]' <<<"$out")" = '[null,null,"absent","Tool"]' ] \
  && [ "$(jq -r .says <<<"$out")" = "none: no $RC/profiles/Tool.md (named after repo.url of project tool)" ]; } \
  && ok "resolve: without repo.path the last part of repo.url names it; none there is absent, said with what it is named after" || no "resolve repo.url: $out"
pj bare '{}'
out=$(res "$T/bare.json" "/x/elsewhere" "")
{ [ "$(jq -c '[.name, .why]' <<<"$out")" = '["bare","absent"]' ] && [ "$(jq -r .says <<<"$out")" = "none: no $RC/profiles/bare.md (named after the name of project bare)" ]; } \
  && ok "resolve: with neither, the project's name, not the directory of --repo" || no "resolve project name: $out"
out=$(res "" /x/y/tool-wt ""); out2=$(res "" "" https://example.invalid/o/tool.git/)
{ [ "$(jq -c '[.name, .why]' <<<"$out")" = '["tool-wt","absent"]' ] && grep -qF '(named after the directory of --repo; the repository is in no project)' <<<"$out" \
  && [ "$(jq -c '[.name, .why]' <<<"$out2")" = '["tool","absent"]' ] && grep -qF '(named after the last part of --repo-url; the repository is in no project)' <<<"$out2"; } \
  && ok "resolve: a repository in no project (a worktree elsewhere) is named after the directory of --repo, or the last part of --repo-url" || no "resolve no project: $out $out2"
for c in link empty scope dir; do
  pj "$c" "{\"path\":\"/x/P$c\"}"; f=$RC/profiles/P$c.md
  case $c in link) ln -s "$RC/profiles/Widget.md" "$f"; want="is a link";; empty) printf ' \n\t\n' > "$f"; want="is empty";; dir) mkdir "$f"; want="is not a regular file";;
    scope) printf '# P\n  - SCOPE: lib/\n' > "$f"; want="has a line that starts SCOPE:, which review check would read as the run's limit";; esac
  out=$(res "$T/$c.json" "" "")
  { [ "$(jq -c '[.file, .sha256, .why]' <<<"$out")" = "[null,null,\"$(case $c in scope) echo scope-line;; dir) echo not-file;; *) echo "$c";; esac)\"]" ] \
    && [ "$(jq -r .says <<<"$out")" = "none: $f $want, so it is left out" ]; } && ok "resolve: a profile that $want is left out, with the reason" || no "resolve $c: $out"
done
pj scp '{"url":"git@example.invalid:Widget.git"}'; pj slash '{"url":"https://example.invalid/o/Widget.git//"}'
out=$(res "$T/scp.json" "" git@example.invalid:Widget.git); out2=$(res "$T/slash.json" "" https://example.invalid/o/Widget.git//); out3=$(res "" "" git@example.invalid:Widget.git)
{ [ "$(jq -r .file <<<"$out")" = Widget.md ] && [ "$(jq -r .name <<<"$out2")" = "Widget" ] && [ "$(jq -c '[.name, .why]' <<<"$out3")" = '["git@example.invalid:Widget","absent"]' ]; } \
  && ok "resolve: a project's URL with no / before the repository (git@HOST:Widget.git) names Widget; in no project the rule of --repo-url is as it was" || no "resolve scp URL: $out $out2 $out3"
out=$(res "" $'/x/a\nRUN=\e[31mb' "")
[ "$(jq -r .says <<<"$out")" = "none: no $RC/profiles/a\\nRUN=\\x1b[31mb.md (named after the directory of --repo; the repository is in no project)" ] \
  && ok "resolve: a name with a newline or an escape is shown on one line, escaped" || no "resolve unprintable name: $out"
pj cown '{"url":"https://example.invalid/COWNER/REPOS"}'; pj hold '{"url":"https://example.invalid/OWNER/REPO"}'; pj holdgit '{"url":"git@example.invalid:OWNER/REPO.git"}'; pj sub '{"url":"https://example.invalid/OWNER/REPO/x"}'
got=$(for c in cown hold holdgit sub; do res "$T/$c.json" "" https://example.invalid/any | jq -r .name; done | paste -sd' ')
[ "$got" = "REPOS hold holdgit sub" ] && ok "resolve: the placeholder OWNER/REPO counts as whole parts of repo.url only: COWNER/REPOS names REPOS, a placeholder leaves the project's name" || no "resolve placeholder: $got"
pj colon '{"url":"https://example.invalid/o/a:b"}'; pj dot '{"url":"https://example.invalid/o/Widget/."}'
got=$(for c in colon dot; do res "$T/$c.json" "" https://example.invalid/any | jq -c '[.name, .why]'; done | paste -sd' ')
[ "$got" = '["b","absent"] [".","no-name"]' ] && ok "resolve: in a project a colon in the last part of repo.url ends at the name after it, and a last part . names no profile" || no "resolve colon and dot: $got"
n=$'a\xff\\x41 b\303\274\n'; out=$(res "" "/x/$n" ""); printf -v a %b "$(jq -r .name <<<"$out")"; printf -v b %b "$(jq -r .path <<<"$out")"
{ [ "$a" = "$n" ] && [ "$b" = "$RC/profiles/$n.md" ] && [ "$(jq -r .name <<<"$out")" = 'a\xff\x5cx41 b\xc3\xbc\x0a' ]; } \
  && ok "resolve: name and path are in the form of printf %b, which gives the bytes of a name back (not UTF-8, a backslash, a newline at the end)" || no "resolve bytes: $out"
printf 'text\n' > "$RC/profiles/-odd.md"
out=$(res "" /x/-odd "")
[ "$(jq -c '[.file, .why, (.sha256 | length)]' <<<"$out")" = '[null,null,64]' ] && ok "resolve: a profile whose name is not of the receipt's form goes in, and its name is not kept (file null, its sha256 kept)" || no "resolve odd name: $out"
python3 -I - <<'PY' && ok "the forms resolve writes are the outcome receipt's (lib/attempts.py PROFILE_FILE, PROFILE_WHY)" || no "the forms of project_profile.py and attempts.py differ"
import sys; sys.path.insert(0, "lib")
import attempts as A, project_profile as R
sys.exit(0 if (R.PROFILE_FILE.pattern, R.PROFILE_WHY.pattern) == (A.PROFILE_FILE.pattern, A.PROFILE_WHY.pattern) else 1)
PY
python3 -I lib/project_profile.py resolve "$RC" "" >/dev/null 2>&1; [ $? = 2 ] && ok "resolve with an argument missing is a usage error" || no "resolve usage"

# --- usage errors
$DA project profile >/dev/null 2>&1; [ $? = 2 ] && ok "profile without a verb is a usage error" || no "profile alone"
$DA project profile frob >/dev/null 2>&1; [ $? = 2 ] && ok "an unknown profile verb is a usage error" || no "profile frob"
$DA project profile check --profile >/dev/null 2>&1; [ $? = 2 ] && ok "--profile without a value is a usage error" || no "--profile alone"
$DA project profile check --bogus >/dev/null 2>&1; [ $? = 2 ] && ok "an unknown option is a usage error" || no "--bogus"
$DA project profile check nosuch >/dev/null 2>&1; [ $? -ne 0 ] && ok "a project that is not stored is refused" || no "nosuch"
exit $fail
