#!/usr/bin/env bash
# Roles: qargi role list|show|prompt|check, your own roles, the class a role gives a member and a local run, and the
# role text in a cloud prompt. Run: tests/test_role.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T
mkdir -p "$HOME" "$T/c/projects"
# there is no default provider: pbase is the project in effect, and its models.provider renders the members below, which belong to it
git init -q "$T/repop"
jq -n --arg p "$T/repop" '{schema:1,project:"pbase",repo:{url:"https://github.com/example/pbase",path:$p,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/pbase.json"
export QARGI_PROJECT=pbase

out=$($DA role list 2>&1)
for r in build write review test; do grep -q "^$r " <<<"$out" || no "list lacks $r: $out"; done
grep -q "^review .*read-only .*built-in" <<<"$out" && grep -q "^build .*write .*built-in" <<<"$out" && ok "list shows the four built-in roles with their class" || no "list: $out"
$DA role check >/dev/null 2>&1 && ok "the built-in roles check out" || no "check: $($DA role check 2>&1)"
$DA role show review 2>&1 | grep -q "^class: read-only" && ok "show prints the class" || no "show"
[ "$($DA role prompt build)" = "$(cat roles/build/ROLE.md)" ] && ok "prompt prints the role text as it is" || no "prompt"
$DA role prompt write | tr '\n' ' ' | tr -s ' ' | grep -q "Documentation follows the code: when the brief and the code disagree, follow the code and report the disagreement\." && ok "the write role says documentation follows the code and a disagreement is reported" || no "write role lacks the documentation-follows-the-code line"

# your own roles
mkdir -p "$T/c/roles/audit" "$T/c/roles/probe"
printf '{"class":"read-only","description":"Check dependencies."}\n' > "$T/c/roles/audit/role.json"; printf '# Role: audit\n\nList the dependencies.\n' > "$T/c/roles/audit/ROLE.md"
printf '{"class":"write","description":"Poke."}\n' > "$T/c/roles/probe/role.json"; printf '# Role: probe\n\nTry things.\n' > "$T/c/roles/probe/ROLE.md"
$DA role list | grep -q "^audit .*read-only .*user" && ok "a role under the config directory is listed" || no "user role not listed"
$DA role check audit >/dev/null 2>&1 && ok "a valid role of yours checks out" || no "check audit"
mkdir -p "$T/c/roles/lead" "$T/c/roles/Bad" "$T/c/roles/build2x"
for n in lead Bad; do printf '{"class":"write"}\n' > "$T/c/roles/$n/role.json"; echo x > "$T/c/roles/$n/ROLE.md"; done
$DA role list | grep -qE "^(lead|Bad) " && no "a reserved or malformed role name was listed" || ok "lead and a malformed name are not roles"
mkdir -p "$T/c/roles/build"; printf '{"class":"read-only"}\n' > "$T/c/roles/build/role.json"; echo hijack > "$T/c/roles/build/ROLE.md"
[ "$($DA role show build | sed -n 3p)" = "class: write" ] && ok "a built-in role cannot be shadowed" || no "shadowed: $($DA role show build | head -4)"
rm -rf "$T/c/roles/build" "$T/c/roles/lead" "$T/c/roles/Bad" "$T/c/roles/build2x"
printf '{"class":"sudo"}\n' > "$T/c/roles/probe/role.json"
$DA role check probe >/dev/null 2>&1 && no "an unknown class passed" || ok "an unknown class fails the check"
printf '{"class":"write","description":"Poke."}\n' > "$T/c/roles/probe/role.json"

# the verbs are one python process (lib/role.py) and read role.json themselves: a jq that records its calls is never run
mkdir -p "$T/fakejq"; printf '#!/bin/sh\necho "$*" >> "%s/jq.log"\nexec jq "$@"\n' "$T" > "$T/fakejq/jq"; sed -i "s|^exec jq|exec $(command -v jq)|" "$T/fakejq/jq"; chmod 755 "$T/fakejq/jq"
for v in "list" "show audit" "prompt audit" "check" "check audit"; do PATH=$T/fakejq:$PATH $DA role $v >/dev/null 2>&1; done
[ ! -e "$T/jq.log" ] && ok "role list, show, prompt and check start no jq" || no "jq was started: $(cat "$T/jq.log")"
[ -f lib/role.py ] && [ ! -e lib/role.sh ] && ok "the verbs are lib/role.py; lib/role.sh is gone" || no "lib/role.py / lib/role.sh"

# a role.json that is odd keeps the output it always gave (these once went through jq): an array, null, a number, an object, several values, nothing
mkdir -p "$T/c/roles/odd"; echo x > "$T/c/roles/odd/ROLE.md"
oddfile() { printf '%s' "$1" > "$T/c/roles/odd/role.json"; }
oddfile '{"class":"read-only","description":42}'
[ "$($DA role list | grep '^odd ')" = "odd          read-only  user      42" ] && [ "$($DA role show odd 2>/dev/null | sed -n 4p)" = "" ] && ok "a description that is a number is listed as it is, and show prints no description line for it" || no "number description: $($DA role show odd 2>&1 | head -5)"
oddfile '{"class":"write","description":false}'
[ "$($DA role show odd | sed -n 4p)" = "description: " ] && ok "a false description reads as none" || no "false description"
oddfile 'null'
[ "$($DA role list | grep '^odd ')" = "odd          write      user      " ] && ! $DA role check odd >/dev/null && [ "$($DA role check odd)" = "odd: role.json is not valid JSON" ] && ok "a role.json of null lists as write and fails the check" || no "null role.json"
oddfile '[1,2]'
out=$($DA role check odd 2>/dev/null); [ "$out" = "odd: class must be write or read-only (got 'none')" ] && ok "a role.json that is an array has no class" || no "array role.json: $out"
oddfile '{"class":"write"} {"class":"read-only"}'
[ "$($DA role check odd)" = "$(printf "odd: class must be write or read-only (got 'write\nread-only')")" ] && ok "a role.json with two values reads the class of both" || no "two values: $($DA role check odd)"
oddfile ''
[ "$($DA role check odd)" = "odd: role.json is not valid JSON" ] && ok "an empty role.json is not valid JSON" || no "empty role.json"
oddfile '{"class":"write"'
[ "$($DA role check odd 2>/dev/null)" = "odd: role.json is not valid JSON" ] && $DA role list >/dev/null 2>&1 && ok "a role.json that does not parse fails the check and the list goes on" || no "broken role.json"
# a name with a blank is two roles to check; an empty argument is all of them
[ "$($DA role check "build review")" = "roles: ok" ] && [ "$($DA role check "")" != "" ] && ok "role check takes a list of names in one argument and an empty argument means all" || no "check with a list"
$DA role prompt >/dev/null 2>&1; [ $? = 2 ] && $DA role show build extra >/dev/null 2>&1 && ok "a missing NAME is a usage error (2) and a further argument is ignored" || no "prompt without NAME"
$DA role show nosuch >/dev/null 2>&1; [ $? = 1 ] && ok "an unknown role is exit 1" || no "show nosuch"
rm -rf "$T/c/roles/odd"

# members serve roles of yours; the class decides the guard
$DA agent add looker --project pbase --roles audit >/dev/null 2>&1 && grep -q 'command: qargi __guard --project pbase --roles audit --class read-only$' "$T/repop/.claude/agents/looker.md" && ok "a member of only read-only roles is read-only by class" || no "looker"
$DA agent add mixed --project pbase --roles audit,probe >/dev/null 2>&1 && ! grep -q -- '--class' "$T/repop/.claude/agents/mixed.md" && ok "a member with a write role names no class" || no "mixed"
$DA agent add audit --project pbase >/dev/null 2>&1 && no "a member took a role's name" || ok "a member cannot be named after a role"
$DA agent for audit >/dev/null 2>&1 && no "a member of another name served a role of yours: $($DA agent for audit)" || ok "agent for finds no member for a role of yours when only members of other names serve it"
$DA agent add reviewer --project pbase --roles audit >/dev/null 2>&1
# agent for prints the member line (MEMBER MODEL EFFORT PROFILE), then the SANDBOX line of the member sandbox: the member is the first word of the first line
[ "$($DA agent for audit | sed -n 1p | cut -d" " -f1)" = reviewer ] && ok "agent for finds the reviewer base for a role of yours" || no "for audit: $($DA agent for audit 2>&1)"
$DA agent add forge --project pbase --roles build >/dev/null 2>&1; $DA agent add judge --project pbase --roles review >/dev/null 2>&1
mkdir -p "$T/c/roles/lint"; printf '{"class":"read-only"}\n' > "$T/c/roles/lint/role.json"; echo "# Role: lint" > "$T/c/roles/lint/ROLE.md"
out=$($DA agent for lint 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -q 'include lint in --roles' <<<"$out"; } && ok "audit does not grant lint" || no "unregistered lint: $rc $out"
$DA agent remove reviewer --project pbase >/dev/null 2>&1 || no "remove reviewer"
$DA agent add reviewer --project pbase --roles audit,lint >/dev/null 2>&1 || no "register lint"
[ "$($DA agent for lint | sed -n 1p | cut -d" " -f1)" = reviewer ] && ok "a read-only role with no profile of its own uses the review row, served by the reviewer base" || no "for lint: $($DA agent for lint 2>&1)"
mkdir -p "$T/c/roles/gen"; printf '{"class":"write"}\n' > "$T/c/roles/gen/role.json"; echo "# Role: gen" > "$T/c/roles/gen/ROLE.md"
$DA agent for gen >/dev/null 2>&1 && no "forge served a write role: $($DA agent for gen)" || ok "a write role is served by the worker base only (forge is not one)"
$DA agent add worker --project pbase --roles build,gen >/dev/null 2>&1 || no "register gen"
[ "$($DA agent for gen | sed -n 1p | cut -d" " -f1)" = worker ] && ok "and once the worker exists it serves the write role through the build row" || no "for gen: $($DA agent for gen 2>&1)"
$DA agent for lead >/dev/null 2>&1 && no "agent for lead answered" || ok "lead is not a local role"

# a local run records the role and its class; the guard follows the class
git init -q "$T/repo" && git -C "$T/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init && git -C "$T/repo" branch -M main
mkdir -p "$T/scr"
# a read-only role needs its repository's project and that project's provider (there is no default one)
jq -n --arg r "$T/repo" '{schema:1,project:"prepo",repo:{url:"https://github.com/example/prepo",path:$r,long_lived:["main"]},roles:{build:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/prepo.json"
out=$($DA local prepare --repo "$T/repo" --base main --slug a1 --scratch "$T/scr" --role audit 2>&1); RUN=$(sed -n 's/^RUN=//p' <<<"$out")
[ "$(cat "$RUN/class" 2>/dev/null)" = read-only ] && [ "$(cat "$RUN/ability")" = audit ] && grep -q '^CLASS=read-only$' <<<"$out" && ok "prepare records the role and its class" || no "prepare: $out"
guard() { printf '{"tool_name":"Write","tool_input":{"file_path":"%s"},"cwd":"%s","agent_id":"%s"}' "$1" "$RUN/clone" "${RUN##*/}" | $DA __guard >/dev/null 2>&1; }
guard "$RUN/clone/x.txt"; [ $? = 2 ] && ok "under a read-only role of yours the clone is refused" || no "clone write allowed"
guard "$RUN/out/report.md"; [ $? = 0 ] && ok "and the report is allowed" || no "report refused"
guard "$RUN/class"; [ $? = 2 ] && ok "a member cannot change the run's class" || no "class file writable"
out=$($DA local prepare --done true --repo "$T/repo" --base main --slug a2 --scratch "$T/scr" --role probe 2>&1); RUN=$(sed -n 's/^RUN=//p' <<<"$out")
guard "$RUN/clone/x.txt"; [ $? = 0 ] && ok "under a write role the clone is writable" || no "write role refused"
$DA local prepare --done true --repo "$T/repo" --base main --slug a3 --scratch "$T/scr" --role nosuch >/dev/null 2>&1 && no "an unknown role was accepted" || ok "an unknown role is refused"
$DA local prepare --done true --repo "$T/repo" --base main --slug a4 --scratch "$T/scr" --role lead >/dev/null 2>&1 && no "lead was accepted as a local role" || ok "lead is refused as a local role"

# a cloud agent of your role gets its text; a read-only role has no edit tool by default
. lib/lib.sh
agent_prompt audit | grep -q "List the dependencies." && ok "the cloud prompt of a role carries its text" || no "prompt text"
tools_off audit "" | grep -qw edit && ! tools_off probe "" | grep -qw edit && ok "a read-only class turns the edit tool off in the cloud" || no "tools_off"

rm -rf "$T"
[ $fail = 0 ] && echo "role tests passed" || { echo "role tests FAILED"; exit 1; }
