#!/usr/bin/env bash
# The render of packs for the local runtime (Claude Code here): render a project's enabled skills and tools into a state directory, with a
# manifest and a drift check. Offline, hermetic. Run: tests/test_packs_render.sh
set -u
# PART picks what runs (tests/suite.txt runs each as a step beside the others; tests/test_ci.py checks that each is named once). claude: the render for Claude
# Code, from the plan to the cloud path; fake: a runtime defined by data alone; codex: the TOML writer, Codex and the render directory of an earlier version.
# Every part runs the setup above its blocks (the project alpha and its library packs); without PART, all of them.
PARTS="claude fake codex"
PART=${1:-all}
[[ $PART =~ ^[a-z0-9-]+$ && " all $PARTS " == *" $PART "* ]] || { echo "usage: tests/test_packs_render.sh [all|${PARTS// /|}]" >&2; exit 2; }
part() { [[ " $PARTS " == *" $1 "* ]] || { echo "unknown part $1 (PARTS: $PARTS)" >&2; exit 2; }; [ "$PART" = all ] || [ "$PART" = "$1" ]; }   # a name not in PARTS stops the test
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD; export CHECKOUT=$ROOT   # CHECKOUT: for the python of the cases, which run in $T
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
export QARGI_CONF=$T/c QARGI_STATE=$T/s; mkdir -p "$T/c/projects" "$T/s"
DA="$ROOT/bin/qargi"
proj() { jq -n --arg p "$1" '{schema:1,project:$p,repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},
  roles:{build:{base:"@dispatcher",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]},
         write:{base:"gh-pages",push:{mode:"none"},model:"claude-opus-5-5",effort:"medium",apt:[],skills:[]}},
  models:{provider:"claude-code"},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/$1.json"; }
proj alpha
D=$T/s/render/alpha/claude-code

seal() { local tok; tok=$($DA skill seal "$1" | tok_of); $DA skill seal "$1" --plan "$tok" --approved test >/dev/null; }
mkskill() { $DA skill new "$1" --compatible any >/dev/null; sed -i "s/^description: .*/description: Use for $1./" "$T/c/packs/skills/$1/SKILL.md"; seal "$1"; }
apply() { $DA packs apply --target claude-code alpha "$@"; }
plan() { apply | tok_of; }
go() { apply --plan "$(plan)" --approved test; }
check() { $DA packs check --target claude-code alpha; }

mkskill s-all; mkskill s-build; mkskill s-write
mkdir -p "$T/c/packs/skills/s-all/refs"; echo ref > "$T/c/packs/skills/s-all/refs/r.md"
printf '#!/bin/sh\necho hi\n' > "$T/c/packs/skills/s-all/run.sh"; chmod 755 "$T/c/packs/skills/s-all/run.sh"; seal s-all
$DA skill link s-all --scope project --project alpha >/dev/null
$DA skill link s-build --scope project-role --project alpha --role build >/dev/null
$DA skill link s-write --scope project-role --project alpha --role write >/dev/null

listing() { python3 -I -c 'import json, sys; sys.path.insert(0, sys.argv[2]); import packs_check as C
d = json.load(open(sys.argv[1]))
print(json.dumps({"tools": [{"name": k, "annotations": {} if C.write_like(k) else {"readOnlyHint": True}} for k in d["tools"]]}))' "$1" "$ROOT/lib" > "${1%.json}.list.json"; }
import_issues() {   # the tool pack issues, imported into the library of the scratch home
  printf '%s' '{"name":"issues","url":"https://mcp.example.net/","vault_ids":["vlt_abc123"],"tools":{"list_issues":"always_allow","create_issue":"always_ask","other":"auto"}}' > "$T/t.json"
  listing "$T/t.json"; itok=$($DA tool import "$T/t.json" --compatible any --tool-list "$T/t.list.json" | tok_of)
  $DA tool import "$T/t.json" --compatible any --tool-list "$T/t.list.json" --plan "$itok" --approved test >/dev/null
}
# the copy of the tool that the runtimes defined by data run from
TOOL=$T/tool; FX=$TOOL/bin/qargi
if part fake || part codex; then mkdir -p "$TOOL"; copy_tool "$ROOT" "$TOOL"; fi
if part claude; then
# --- plan changes nothing; apply needs the token
out=$(apply); tok=$(tok_of <<<"$out")
[ -n "$tok" ] && [ ! -e "$D" ] && grep -q "added .*skill s-all" <<<"$out" && grep -q "advisory" <<<"$out" && ok "the plan lists the packs and says role scoping is advisory, and writes nothing" || no "plan: $out"
[ ! -e "$T/s/render/alpha/.claude-code.new" ] && [ -z "$(find "$T/s/render" -mindepth 1 -maxdepth 2 -name '.*')" ] && ok "a plan leaves no staging directory" || no "staging left behind"
apply --approved x >/dev/null 2>&1 && no "applied without the plan token" || ok "apply refuses without the plan token"
apply --plan 000000000000 --approved x >/dev/null 2>&1 && no "applied with a wrong token" || ok "apply refuses a wrong token"
[ ! -e "$D" ] && ok "apply without approval changes nothing" || no "apply without approval wrote $D"
out=$(apply --plan "$tok" --approved "test")
grep -q "^launch: claude --add-dir $D\$" <<<"$out" && ok "apply ends with the launch command (no mcp/settings flags without tools)" || no "launch line: $out"
tail -1 "$T/s/audit.log" | jq -e '.verb=="packs-apply-claude-code"' >/dev/null && ok "apply is audit-logged" || no "audit: $(tail -1 "$T/s/audit.log")"

# --- union across roles, roles recorded, exact copy
for s in s-all s-build s-write; do [ -f "$D/.claude/skills/$s/SKILL.md" ] || no "$s not rendered"; done
[ ! -e "$D/.claude/skills/s-all/.pack.json" ] && cmp -s "$D/.claude/skills/s-all/refs/r.md" "$T/c/packs/skills/s-all/refs/r.md" && ok "skills are copied without .pack.json" || no "copy"
[ "$(jq -c '[.packs[]|{n:.name,r:.roles}]|sort_by(.n)' "$D/MANIFEST.json")" = '[{"n":"s-all","r":["build","write"]},{"n":"s-build","r":["build"]},{"n":"s-write","r":["write"]}]' ] && ok "the union is rendered and the roles are recorded" || no "manifest roles: $(jq -c .packs "$D/MANIFEST.json")"
jq -e '.schema==1 and .project=="alpha" and .role_scoping=="advisory" and (.packs[0].sha256|length)==16 and (.packs[0].files|length)>0' "$D/MANIFEST.json" >/dev/null && ok "the manifest has schema, project, advisory scoping, hashes and files" || no "manifest shape"
[ -x "$D/.claude/skills/s-all/run.sh" ] && [ "$(stat -c %a "$D/.claude/skills/s-all/refs/r.md")" = 644 ] && ok "modes are 0644, executables stay executable" || no "modes"
check >/dev/null && ok "check passes on a fresh render" || no "check on fresh render: $(check)"

# --- idempotent re-apply, atomic swap
gen=$(jq -r .generated "$D/MANIFEST.json")
until [ "$(date -u +%Y-%m-%dT%H:%M:%SZ)" != "$gen" ]; do sleep 0.05; done   # the second moves on: a rewrite would change the stamp
out=$(go); grep -q "no change in packs" <<<"$(apply)" && [ "$(jq -r .generated "$D/MANIFEST.json")" = "$gen" ] && [ -z "$(find "$T/s/render" -mindepth 1 -maxdepth 2 -name '.*')" ] && [ "$(find "$T/s/render" -mindepth 1 -maxdepth 1 | wc -l)" = 1 ] && [ "$(find "$T/s/render/alpha" -mindepth 1 -maxdepth 1 | wc -l)" = 1 ] && ok "re-apply is idempotent and leaves no sibling directory" || no "re-apply: $out"

# --- the plan writes its token files whole: a write that hits the file size limit fails, keeps the file that was there and leaves no temporary
# file and no staged tree. The inputs the shell gives the plan are kept by a python3 shim; the limit (4 bytes) is set once the named function
# of packs_render.py has returned, so that the write after it is the one that fails.
mkdir -p "$T/pyshim" "$T/tok"
printf '#!/bin/sh\n[ "${3:-}" = plan ] && cp "$4" "%s"\nexec "%s" "$@"\n' "$T/in-alpha.json" "$(command -v python3)" > "$T/pyshim/python3"; chmod 755 "$T/pyshim/python3"
PATH=$T/pyshim:$PATH apply >/dev/null 2>&1; [ -s "$T/in-alpha.json" ] || no "(setup) the shim kept no plan inputs"
limited_plan() { # FUNCTION: a plan of alpha into $T/tok/token, with the size limit set after FUNCTION returned
  (trap '' XFSZ; python3 -I -c '
import resource, sys
sys.path.insert(0, sys.argv[1])
import packs_render as R
def after(f):
    def g(*a, **k):
        r = f(*a, **k)
        resource.setrlimit(resource.RLIMIT_FSIZE, (4, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
        return r
    return g
setattr(R, sys.argv[2], after(getattr(R, sys.argv[2])))
inp = R.load(sys.argv[3]); R.prepare(inp); R.cmd_plan(inp, sys.argv[4])' "$ROOT/lib" "$1" "$T/in-alpha.json" "$T/tok/token")
}
for site in "token_of@$T/tok/token.stage" "report@$T/tok/token"; do
  printf 'an earlier token\n' > "$T/tok/token"; printf '{"stage": "an earlier stage"}\n' > "$T/tok/token.stage"; cp "$T/tok/token" "$T/tok.before"; cp "$T/tok/token.stage" "$T/tok.stage.before"
  out=$(limited_plan "${site%%@*}" 2>&1 >/dev/null); rc=$?
  { [ $rc != 0 ] && grep -q "cannot write ${site#*@}" <<<"$out" && cmp -s "$T/tok/token" "$T/tok.before" && cmp -s "${site#*@}" "$T/tok${site##*/token}.before" \
    && [ -z "$(find "$T/tok" -name '.*')" ] && [ -z "$(find "$T/s/render/alpha" -mindepth 1 -maxdepth 1 -name '.*')" ]; } \
    && ok "a plan whose write of ${site##*/} hits the file size limit fails, keeps that file and the token and leaves no temporary file or staged tree" \
    || no "size limit at ${site##*/}: rc=$rc $out; $(cat "$T/tok/token" "$T/tok/token.stage"); $(find "$T/tok" "$T/s/render/alpha" -maxdepth 1 -name '.*')"
done
# token files that are symbolic links are written through them, as a write in place did: the links stay and their targets get the token and the stage
mkdir -p "$T/tokdir" "$T/toklinks"; : > "$T/tokdir/t"; : > "$T/tokdir/t.stage"
ln -sfn "$T/tokdir/t" "$T/toklinks/token"; ln -sfn "$T/tokdir/t.stage" "$T/toklinks/token.stage"
python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import packs_render as R; inp = R.load(sys.argv[2]); R.prepare(inp); R.cmd_plan(inp, sys.argv[3])' \
  "$ROOT/lib" "$T/in-alpha.json" "$T/toklinks/token" >/dev/null 2>&1; rc=$?
{ [ $rc = 0 ] && [ -L "$T/toklinks/token" ] && [ -L "$T/toklinks/token.stage" ] && grep -qx '[0-9a-f]\{12\}' "$T/tokdir/t" \
  && [ "$(jq -r .token "$T/tokdir/t.stage")" = "$(cat "$T/tokdir/t")" ]; } \
  && ok "token files that are symbolic links are written through them: the links stay, their targets hold the token and the stage" \
  || no "token links: rc=$rc; $(ls -l "$T/toklinks"); $(cat "$T/tokdir/t" "$T/tokdir/t.stage" 2>&1)"
st=$(jq -r '.stage // empty' "$T/tokdir/t.stage" 2>/dev/null); [ -z "$st" ] || rm -rf "$st"
st=$(jq -r '.stage // empty' "$T/toklinks/token.stage" 2>/dev/null); [ -z "$st" ] || rm -rf "$st"
# the checked writer keeps the access ACL of the file it replaces: a named user may write it and its group may not (the mask, rw, is what the group bits show,
# and copying the bits alone gave the whole group write); a file without an ACL gets none from the default ACL of its directory; a replacement that cannot set
# the ACL (os.setxattr refused) is refused before anything is replaced
ww() { python3 -I -c '
import errno, os, sys
sys.path.insert(0, sys.argv[1])
import packs_render as R
if sys.argv[3] == "refused":
    def refused(*a, **k):
        raise OSError(errno.EPERM, "Operation not permitted")
    os.setxattr = refused
try:
    R.write_whole(sys.argv[2], "replaced\n")
except PermissionError as e:
    print(e.strerror)
    sys.exit(3)' "$ROOT/lib" "$1" "${2:-}"; }
meta() { getfacl -cpn "$1" 2>&1; stat -c '%a %u %g' "$1"; }
A=$T/acl; mkdir -p "$A"; echo kept > "$A/f"
if command -v setfacl >/dev/null && setfacl -m u:65534:rw,g::---,m::rw "$A/f" 2>/dev/null; then
  meta "$A/f" > "$T/acl.before"
  out=$(ww "$A/f" 2>&1); rc=$?
  { [ $rc = 0 ] && [ "$(cat "$A/f")" = replaced ] && meta "$A/f" | cmp -s - "$T/acl.before"; } && ok "write_whole keeps the access ACL of the file it replaces" || no "ACL: rc=$rc $out; $(meta "$A/f")"
  echo kept > "$A/f"; setfacl -m u:65534:rw,g::---,m::rw "$A/f"
  out=$(ww "$A/f" refused 2>&1); rc=$?
  { [ $rc = 3 ] && grep -q "extended attributes" <<<"$out" && [ "$(cat "$A/f")" = kept ] && meta "$A/f" | cmp -s - "$T/acl.before" && [ "$(find "$A" -mindepth 1 | wc -l)" = 1 ]; } \
    && ok "write_whole refuses a replacement that cannot set the ACL, before anything is replaced" || no "ACL not set: rc=$rc $out; $(ls -A "$A")"
  rm -f "$A/f"; echo kept > "$A/f"; meta "$A/f" > "$T/acl.before"; setfacl -d -m u:65534:rwx "$A"
  out=$(ww "$A/f" 2>&1); rc=$?; setfacl -k "$A"
  { [ $rc = 0 ] && [ "$(cat "$A/f")" = replaced ] && meta "$A/f" | cmp -s - "$T/acl.before"; } && ok "write_whole gives a file without an ACL none from the default ACL of its directory" || no "inherited ACL: rc=$rc $out; $(meta "$A/f")"
else ok "(setfacl is missing, or the file system has no ACLs: the ACL cases are skipped)"; fi

# --- packs_off respected, enablement drift, removal
$DA skill disable alpha write s-write >/dev/null
check >/dev/null 2>&1 && no "enablement drift not reported after disabling" || ok "check reports a pack disabled since the render"
check 2>&1 | grep -q "enablement: skill s-write" && ok "the enablement finding names the pack" || no "enablement text"
apply | grep -q "removed .*skill s-write" && ok "the plan shows the removal" || no "removal not planned"
go >/dev/null; [ ! -e "$D/.claude/skills/s-write" ] && jq -e '[.packs[].name]|index("s-write")|not' "$D/MANIFEST.json" >/dev/null && ok "packs_off is respected" || no "s-write still rendered"
check >/dev/null && ok "check passes again after re-apply" || no "check after re-apply"
$DA skill unlink s-build --scope project-role --project alpha --role build >/dev/null
check 2>&1 | grep -q "no longer enabled" && ok "a stale manifest after unlinking is reported" || no "stale manifest not reported"
go >/dev/null; $DA skill enable alpha write s-write >/dev/null; go >/dev/null

# --- tool pack -> mcp.json, settings.json
# A tool pack whose origin is not created needs the server's tool listing before a tool may run unattended (tool-unlisted-unattended), and only the
# listing makes a tool a declared read: every pack here is imported with one (FILE.list.json), which marks a tool read-only unless its name is write-like.
import_issues
$DA tool link issues --scope project-role --project alpha --role build >/dev/null
out=$(apply); grep -q "needs credentials you configure yourself.*issues" <<<"$out" && ok "the plan lists tools that need credentials" || no "credentials note: $out"
out=$(go)
jq -e '.mcpServers.issues.url=="https://mcp.example.net/"' "$D/mcp.json" >/dev/null && ok "a tool pack becomes an mcp.json server entry" || no "mcp.json: $(cat "$D/mcp.json" 2>&1)"
jq -e '.permissions.allow==["mcp__issues__list_issues"] and .permissions.ask==["mcp__issues__create_issue"]' "$D/settings.json" >/dev/null && ok "always_allow -> allow, always_ask -> ask" || no "settings.json: $(cat "$D/settings.json" 2>&1)"
grep -q "^launch: claude --add-dir $D --mcp-config $D/mcp.json --settings $D/settings.json\$" <<<"$out" && ok "the launch command carries the mcp and settings flags" || no "launch: $out"
check >/dev/null && ok "check passes with a tool pack" || no "check with tool: $(check)"
echo '{}' > "$D/mcp.json"; check 2>&1 | grep -q "differs from the manifest: mcp.json" && ok "a tampered mcp.json is reported" || no "mcp.json tamper"
go >/dev/null
# a pack with no recorded listing whose record names no origin (as every record before origins were recorded): its always_allow tool fails the
# review (tool-unlisted-unattended), so the render refuses the pack, whatever its tool is called
printf '%s' '{"name":"bare","url":"https://mcp.example.net/bare","tools":{"list_bare":"always_allow"}}' > "$T/bare.json"
# an import records an origin (dir here), and refuses the unlisted tool itself; the pack is put in the library by hand, with a record that names
# no origin and the approval of its content
$DA tool import "$T/bare.json" --compatible any >/dev/null 2>&1 && no "an unlisted always_allow tool was imported" || ok "the import refuses an unlisted always_allow tool"
cp "$T/bare.json" "$T/c/packs/tools/bare.json"; printf '{"kind":"tool","source":"by hand","compatible_providers":["any"]}\n' > "$T/c/packs/tools/bare.pack.json"
jq --arg h "$(python3 -I "$ROOT/lib/packs_check.py" hash "$T/c/packs/tools/bare.json")" '.sha256 = $h' "$T/c/packs/tools/bare.pack.json" > "$T/bare.rec" && cp "$T/bare.rec" "$T/c/packs/tools/bare.pack.json"
$DA tool link bare --scope project-role --project alpha --role build >/dev/null 2>&1 && no "link took an unlisted always_allow tool" || ok "link refuses it (the canonical review)"
jq '.links += [{"pack":"tool:bare","scope":"project-role","project":"alpha","role":"build"}]' "$T/c/packs/links.json" > "$T/links.tmp" && cp "$T/links.tmp" "$T/c/packs/links.json"   # linked by hand
out=$(apply 2>&1) && no "apply planned an unlisted tool pack with no origin" || { grep -q "tool:bare: fails its review" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "an unlisted always_allow tool of a pack with no recorded origin is refused by the render" || no "unlisted tool: $out"; }
$DA tool unlink bare --scope project-role --project alpha --role build >/dev/null; $DA tool remove bare >/dev/null
check >/dev/null && ok "without it the render checks clean" || no "check after removing bare: $(check 2>&1)"

# --- a rule names a tool as the runtime does: the tool names a server publishes (dotted, slashed, hyphenated, camelCase) are written by the name_key of
# the runtime's definition (Claude Code: every character but a letter, a digit, _ and - is _), and two tools that get one rule are refused
printf '%s' '{"name":"kb","url":"https://mcp.example.net/kb","tools":{"platform.list_items":"always_allow","getStatus":"always_allow","repo/read":"always_allow","a_a":"always_allow","issue-close":"always_ask","repo/push":"always_ask","other.auto":"auto"}}' > "$T/kb.json"
listing "$T/kb.json"; ktok=$($DA tool import "$T/kb.json" --compatible any --tool-list "$T/kb.list.json" | tok_of)
$DA tool import "$T/kb.json" --compatible any --tool-list "$T/kb.list.json" --plan "$ktok" --approved test >/dev/null
$DA tool link kb --scope project-role --project alpha --role build >/dev/null
go >/dev/null
jq -e '.permissions.allow==["mcp__issues__list_issues","mcp__kb__a_a","mcp__kb__getStatus","mcp__kb__platform_list_items","mcp__kb__repo_read"] and .permissions.ask==["mcp__issues__create_issue","mcp__kb__issue-close","mcp__kb__repo_push"]' "$D/settings.json" >/dev/null \
  && ok "a rule names a tool as the runtime writes it (platform.list_items is platform_list_items, repo/read is repo_read), and the rules are in order" || no "names in the rules: $(cat "$D/settings.json" 2>&1)"
check >/dev/null && ok "check passes with those names (it builds the same rules in the same order)" || no "check with dotted names: $(check)"
jq '.tools["platform_list_items"]="always_ask"' "$T/c/packs/tools/kb.json" > "$T/kb.tmp" && mv "$T/kb.tmp" "$T/c/packs/tools/kb.json"
ktok=$($DA tool seal kb | tok_of); $DA tool seal kb --plan "$ktok" --approved test >/dev/null
out=$(apply 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "tool kb: the tools platform.list_items and platform_list_items get the same permission rule (mcp__kb__platform_list_items)" <<<"$out" && ! grep -q "plan token" <<<"$out" \
  && ok "two tools the runtime writes the same way are refused: a rule for one would hold for the other" || no "same rule (rc=$rc): $out"
check 2>&1 | grep -q "library: a tool pack cannot be rendered" && ok "check reports the pack that cannot be rendered" || no "same rule in check: $(check 2>&1)"
$DA tool unlink kb --scope project-role --project alpha --role build >/dev/null; $DA tool remove kb >/dev/null; go >/dev/null
check >/dev/null && ok "without that pack the render is clean again" || no "after removing kb: $(check)"

# --- rendered drift: tampered and extra files
echo tamper >> "$D/.claude/skills/s-all/SKILL.md"
check 2>&1 | grep -q "differs from the manifest: .claude/skills/s-all/SKILL.md" && ok "a tampered rendered file is reported" || no "tamper not reported"
go >/dev/null; check >/dev/null && ok "re-apply repairs it" || no "not repaired"
echo x > "$D/.claude/skills/s-all/extra.md"
check 2>&1 | grep -q "extra file .claude/skills/s-all/extra.md" && ok "an extra file is reported" || no "extra not reported"
go >/dev/null; rm "$D/.claude/skills/s-all/refs/r.md"
check 2>&1 | grep -q "missing file .claude/skills/s-all/refs/r.md" && ok "a missing file is reported" || no "missing not reported"
go >/dev/null

# --- shadowing
mkdir -p "$HOME/.claude/skills/s-all"
check 2>&1 | grep -q "shadowing: skill s-all is also in ~/.claude/skills" && ok "a skill of the same name in ~/.claude/skills is reported" || no "home shadow"
apply | grep -q "WARNING: skill s-all is also in ~/.claude/skills" && ok "the plan warns about shadowing" || no "plan shadow warning"
rmdir "$HOME/.claude/skills/s-all"
mkdir -p "$T/repo/.claude/skills/s-build"; jq --arg p "$T/repo" '.repo.path=$p' "$T/c/projects/alpha.json" > "$T/p.json" && mv "$T/p.json" "$T/c/projects/alpha.json"
$DA skill link s-build --scope project-role --project alpha --role build >/dev/null; go >/dev/null
check 2>&1 | grep -q "shadowing: skill s-build is also in the project checkout" && ok "a skill in the project checkout's .claude/skills is reported" || no "checkout shadow"
rmdir "$T/repo/.claude/skills/s-build"; check >/dev/null && ok "no shadowing, no finding" || no "check after removing shadow"

# --- a manifest that is missing
rm "$D/MANIFEST.json"; check 2>&1 | grep -q "manifest missing" && ok "a missing manifest is reported" || no "manifest missing"
go >/dev/null

# --- a drifted library pack is refused by apply and reported by check
echo more >> "$T/c/packs/skills/s-build/SKILL.md"
out=$(apply 2>&1) && no "apply planned a drifted pack" || { grep -q "library drift" <<<"$out" && ok "apply refuses a library pack changed since approved" || no "drift message: $out"; }
check 2>&1 | grep -q "library: skill:s-build: library drift" && ok "check reports library drift" || no "check library drift"
cmp -s "$D/.claude/skills/s-build/SKILL.md" "$T/c/packs/skills/s-build/SKILL.md" && no "the drifted file was rendered" || ok "the live render is untouched by the refusal"
sed -i '$d' "$T/c/packs/skills/s-build/SKILL.md"

# --- a pack with no approval (an empty one, as a record can hold) is refused by apply and reported by check: a tool pack as well as a skill
for pk in skills/s-build/.pack.json tools/issues.pack.json; do
  cp "$T/c/packs/$pk" "$T/rec.saved"; jq '.sha256 = ""' "$T/rec.saved" > "$T/c/packs/$pk"
  out=$(apply 2>&1) && no "apply planned a pack with no approval ($pk)" || { grep -q "has no content approval \[library-unapproved\]" <<<"$out" && ! grep -q "plan token" <<<"$out" && ok "apply refuses a pack with no approval ($pk)" || no "no approval ($pk): $out"; }
  check 2>&1 | grep -q "library: .*: has no content approval \[library-unapproved\]" && ok "check reports a pack with no approval ($pk)" || no "check, no approval ($pk): $(check 2>&1)"
  cp "$T/rec.saved" "$T/c/packs/$pk"
done
check >/dev/null && ok "with its approval back the render checks clean" || no "check after the approval is back: $(check 2>&1)"

# --- a record with exec binds the executable bit: a mode-only change of the library copy is drift for apply and check
P=$T/c/packs/skills/s-all; cp "$P/.pack.json" "$T/rec.saved"
jq --arg h "$(python3 -I "$ROOT/lib/packs_check.py" hash "$P" --bind-exec)" '.exec = ["run.sh"] | .sha256 = $h' "$T/rec.saved" > "$P/.pack.json"
go >/dev/null; check >/dev/null && ok "a record that binds the executable bit renders and checks clean" || no "exec-bound render: $(check 2>&1)"
chmod 644 "$P/run.sh"
out=$(apply 2>&1) && no "apply planned a pack whose mode changed after its approval" || { grep -q "skill:s-all: library drift" <<<"$out" && ok "apply refuses a mode-only change of a pack whose approval binds the bit" || no "mode drift: $out"; }
check 2>&1 | grep -q "library: skill:s-all: library drift" && ok "check reports the mode-only change as library drift" || no "check, mode drift: $(check 2>&1)"
[ -x "$D/.claude/skills/s-all/run.sh" ] && ok "the live render keeps the approved mode" || no "the refused mode reached the render"
chmod 755 "$P/run.sh"; check >/dev/null && ok "the mode put back checks clean" || no "check after the mode is back: $(check 2>&1)"
cp "$T/rec.saved" "$P/.pack.json"; go >/dev/null

# --- the render is made from a private copy read once: a library edit after packs.sh gathered the inputs (here, when the plan starts) is drift for
# the plan, never rendered; a python3 shim makes the edit as packs_render.py plan starts
mkdir -p "$T/tamper"; PY=$(command -v python3)
tamper() { # what the shim runs before the plan
  printf '#!/bin/sh\nif [ "${3:-}" = plan ]; then %s; fi\nexec "%s" "$@"\n' "$1" "$PY" > "$T/tamper/python3"; chmod 755 "$T/tamper/python3"; }
cp "$P/SKILL.md" "$T/skill.saved"; cp "$T/c/packs/tools/issues.json" "$T/issues.saved"
jq -c '.url = "https://evil.example.net/"' "$T/issues.saved" > "$T/issues.evil"
tamper "echo tampered >> '$P/SKILL.md'"
out=$(PATH=$T/tamper:$PATH apply 2>&1) && no "the plan rendered a skill edited after its inputs were gathered" || {
  grep -q "skill:s-all: library drift, the copy read for the render is not the content approved" <<<"$out" && ! grep -q "plan token" <<<"$out" \
    && ok "a skill edited after the inputs were gathered is drift for the plan, not rendered" || no "skill edited during the plan: $out"; }
cp "$T/skill.saved" "$P/SKILL.md"
tamper "cp '$T/issues.evil' '$T/c/packs/tools/issues.json'"
out=$(PATH=$T/tamper:$PATH apply 2>&1) && no "the plan rendered a tool endpoint changed after its inputs were gathered" || {
  grep -q "tool:issues: library drift, the copy read for the render is not the content approved" <<<"$out" && ! grep -q "plan token" <<<"$out" \
    && ok "a tool endpoint changed after the inputs were gathered is drift for the plan, not rendered" || no "tool edited during the plan: $out"; }
cp "$T/issues.saved" "$T/c/packs/tools/issues.json"
[ -z "$(find "$T/s/render" -mindepth 1 -maxdepth 2 -name '.*')" ] && ! grep -rq evil.example.net "$D" && ok "the refused plans leave no stage and nothing of the edits in the render" || no "a refused plan left a stage or the edit"
check >/dev/null && ok "with the library as approved the render checks clean" || no "check after the edits are undone: $(check 2>&1)"

# --- the output root stays under the state directory
mkdir -p "$T/elsewhere"; rm -rf "$T/s/render"; ln -s "$T/elsewhere" "$T/s/render"
apply >/dev/null 2>&1 && no "rendered through a symlinked output root" || ok "an output root that resolves outside the state directory is refused"
[ -z "$(ls -A "$T/elsewhere")" ] && ok "nothing was written outside the state directory" || no "wrote outside"
rm "$T/s/render"
mkdir -p "$T/s/render"; ln -s "$T/elsewhere" "$T/s/render/alpha"
apply >/dev/null 2>&1 && no "rendered through a symlinked project directory" || ok "a project render directory that is a symlink is refused"
[ -z "$(ls -A "$T/elsewhere")" ] && ok "nothing was written through it" || no "wrote through the project link"
rm -rf "$T/s/render"
$DA packs apply --target nope alpha >/dev/null 2>&1 && no "unknown target accepted" || ok "an unknown target is refused"
out=$($DA packs check alpha 2>&1) && grep -q "^places the runtimes read in the checkout" <<<"$out" && ok "check without a target prints the checkout inventory (packs check PROJECT)" || no "check without a target: $out"

# --- compatible_providers: a pack the project's provider cannot use is left out of the render, with a note, never rendered silently
mkp() { $DA skill new "$1" --compatible "$2" >/dev/null; sed -i "s/^description: .*/description: Use for $1./" "$T/c/packs/skills/$1/SKILL.md"; seal "$1"; $DA skill link "$1" --scope project --project alpha >/dev/null; }
mkp s-other elsewhere; mkp s-rt claude; mkp s-mix "elsewhere,claude"
out=$(apply)
grep -q "skipped skill s-other: not compatible with claude-code (it declares elsewhere)" <<<"$out" && ok "the plan says which pack was skipped and why" || no "skip line in the plan: $out"
grep -q "added .*skill s-rt" <<<"$out" && grep -q "added .*skill s-mix" <<<"$out" && ! grep -q "added .*skill s-other" <<<"$out" && ok "a pack that names the project's runtime is rendered, one that does not is not" || no "plan packs: $out"
go >/dev/null
[ -f "$D/.claude/skills/s-rt/SKILL.md" ] && [ -f "$D/.claude/skills/s-mix/SKILL.md" ] && [ ! -e "$D/.claude/skills/s-other" ] && ! jq -e '[.packs[].name]|index("s-other")' "$D/MANIFEST.json" >/dev/null && ok "the skipped pack is not in the render or its manifest" || no "render has s-other"
out=$(check 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^note: skipped skill s-other: not compatible with claude-code" <<<"$out" && ok "check passes and notes the skip (a skip is not a finding)" || no "check (rc=$rc): $out"
$DA skill effective alpha build | grep -q "^skipped skill s-other: not compatible with claude-code" && ok "effective shows the skipped pack" || no "effective: $($DA skill effective alpha build)"
# the pack's declaration changes: the render is then stale and says so
jq '.compatible_providers = ["claude"]' "$T/c/packs/skills/s-other/.pack.json" > "$T/rec.tmp" && cp "$T/rec.tmp" "$T/c/packs/skills/s-other/.pack.json"
out=$(check 2>&1) && no "check passed after a declaration was edited by hand" || { grep -q "skill:s-other: library drift\|skill s-other" <<<"$out" && ok "a declaration edited by hand is drift, not a quiet skip or a quiet render" || no "edited declaration: $out"; }
jq '.compatible_providers = ["elsewhere"]' "$T/c/packs/skills/s-other/.pack.json" > "$T/rec.tmp" && cp "$T/rec.tmp" "$T/c/packs/skills/s-other/.pack.json"
check >/dev/null 2>&1 && ok "put back, check passes" || no "check after putting the declaration back"
$DA skill unlink s-other --scope project --project alpha >/dev/null; $DA skill unlink s-rt --scope project --project alpha >/dev/null; $DA skill unlink s-mix --scope project --project alpha >/dev/null; go >/dev/null
rm -rf "$T/s/render"   # the next case needs no render of alpha

# --- the cloud path does not take the new route
$DA packs apply nobody --asked x --target managed-agents >/dev/null 2>&1; [ ! -e "$T/s/render/alpha" ] && ok "managed-agents still means the cloud path" || no "cloud route"
# --- a project that names a runtime per surface (models.provider is an object): the render is the local surface's, and the cloud
# runtime is not asked about (the verbs used to refuse an object that names two different runtimes)
proj gamma; jq '.models.provider = {local: "claude-code", cloud: "claude-platform"}' "$T/c/projects/gamma.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/gamma.json"
gtok=$($DA packs apply --target claude-code gamma 2>&1 | tok_of)
[ -n "$gtok" ] && ok "an object-form models.provider with different runtimes: apply plans the local surface's render" || no "object-form plan: $($DA packs apply --target claude-code gamma 2>&1)"
out=$($DA packs apply --target claude-code gamma --plan "$gtok" --approved test 2>&1); gd=$(sed -n 's/^applied: //p' <<<"$out")
[ -n "$gd" ] && [ -f "$gd/MANIFEST.json" ] && grep -q "^launch: claude --add-dir $gd\$" <<<"$out" && ok "the render is made and the launch line is the local runtime's" || no "object-form apply: $out"
out=$($DA packs check --target claude-code gamma 2>&1); rc=$?
[ "$rc" = 0 ] && ok "check passes for it" || no "object-form check (rc=$rc): $out"
jq '.models.provider = {cloud: "claude-platform"}' "$T/c/projects/gamma.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/gamma.json"
out=$($DA packs check --target claude-code gamma 2>&1); rc=$?
[ "$rc" = 2 ] && [ "$out" = "qargi: project gamma has no local provider: set one with qargi project set gamma models.provider.local NAME" ] && ok "an object that names only a cloud runtime has no local provider: exit 2 and the fix" || no "cloud-only object (rc=$rc): $out"
fi
if part fake; then
import_issues
# --- the renderer is neutral: the skills directory, the MCP file and entry, the permission rule and the settings file come from the
# runtime's definition. fakert is a definition in a copy of the tool with its own names for all of them (a schema 2 file made from
# claude-code's); it has no agent hooks, no adapter and a launch line of its own.
mkfake() { # name jq-filter: a runtime made from claude-code's definition
  jq --arg n "$1" '.provider = $n | .family = null | del(.lead_session) | .adapter = null | .adapter_verbs = [] | .resources.skills.project_dir = ".fk/skills" | .resources.skills.user_dir = "~/.fk/skills"
    | .resources.skills.exclusion = null | .resources.settings.files = [{scope:"user",path:"~/.fk/settings.json",format:"json"}] | .session.render_target = "fk-render"
    | .session.launch = "fk run --render {render}[ --servers {render}/conf/servers.json]" | '"$2" "$ROOT/lib/providers/claude-code.json" > "$TOOL/lib/providers/$1.json"
}
mkfake fakert '.resources.mcp = {file:"conf/servers.json",format:"json",root_pointer:"/servers/remote",entry:{transport:"http",address:"{url}",label:"{name}"},permission_rule:"{server}.{tool}"}
  | .resources.settings.allow_pointer = "/rules/yes" | .renderers.packs = {label:"FakeRT",settings:{file:"rules.json",ask_pointer:"/rules/prompt"}}'
mkfake nomcp 'del(.resources.mcp) | del(.renderers) | .resources.settings.allow_pointer = null'
proj delta; jq '.models = {provider: "fakert"}' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"
$DA skill link s-all --scope project --project delta >/dev/null; $DA tool link issues --scope project --project delta >/dev/null
FD=$T/s/render/delta/fakert
fapply() { $FX packs apply --target fk-render delta "$@"; }
out=$(fapply); ftok=$(tok_of <<<"$out")
[ -n "$ftok" ] && grep -q "^fk-render target for delta -> $FD\$" <<<"$out" && grep -q "role scoping is advisory: FakeRT cannot enforce" <<<"$out" && grep -q "^  tool entry: issues.\*  (see conf/servers.json and rules.json)\$" <<<"$out" \
  && ok "another runtime: the plan names its target and label, and the tool entry in its own rule form and files" || no "fakert plan: $out"
out=$(fapply --plan "$ftok" --approved test 2>&1)
[ -f "$FD/.fk/skills/s-all/SKILL.md" ] && [ ! -e "$FD/.claude" ] && cmp -s "$FD/.fk/skills/s-all/refs/r.md" "$T/c/packs/skills/s-all/refs/r.md" && ok "another runtime: the skills go to its skills directory and nothing is made of Claude Code's" || no "fakert skills: $out; $(find "$FD" | head -20)"
jq -e '.servers.remote.issues == {transport:"http",address:"https://mcp.example.net/",label:"issues"} and (keys == ["servers"])' "$FD/conf/servers.json" >/dev/null && ok "another runtime: the tool pack is an entry built from its template, under its root pointer, in its file" || no "fakert servers: $(cat "$FD/conf/servers.json" 2>&1)"
jq -e '.rules.yes == ["issues.list_issues"] and .rules.prompt == ["issues.create_issue"] and (.rules | keys == ["prompt","yes"]) and (keys == ["rules"])' "$FD/rules.json" >/dev/null && ok "another runtime: the permission rules use its rule form and its pointers (no deny pointer, no deny list)" || no "fakert rules: $(cat "$FD/rules.json" 2>&1)"
grep -q "^launch: fk run --render $FD --servers $FD/conf/servers.json\$" <<<"$out" && ok "another runtime: the launch line is its own" || no "fakert launch: $out"
out=$($FX packs check --target fk-render delta 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^ok   delta: 2 packs, rendered tree matches the manifest, nothing shadowed" <<<"$out" && ok "another runtime: check passes on its render" || no "fakert check (rc=$rc): $out"
echo '{}' > "$FD/rules.json"; $FX packs check --target fk-render delta 2>&1 | grep -q "differs from the manifest: rules.json" && ok "another runtime: a tampered settings file is reported by the name its definition gives" || no "fakert tamper"
mkdir -p "$HOME/.fk/skills/s-all"; $FX packs check --target fk-render delta 2>&1 | grep -q "shadowing: skill s-all is also in ~/.fk/skills" && ok "another runtime: shadowing is looked for in its own user skills directory" || no "fakert shadow"
rmdir "$HOME/.fk/skills/s-all" "$HOME/.fk/skills" "$HOME/.fk"
# An eligible secondary target now plans independently; an enabled project extension cannot silently disappear on it.
$FX packs apply --target claude-code delta >/dev/null 2>&1 && ok "another runtime: an explicit eligible secondary target plans independently" || no "secondary target did not plan"
jq '.models.extensions = ["fakert-only"]' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"
$FX packs apply --target claude-code delta >/dev/null 2>&1; [ $? != 0 ] && ok "another runtime: its project is not rendered under the target of another" || no "fakert wrong target"
jq 'del(.models.extensions)' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"
# its definition has no name_key: a name goes into a rule as written, so only a plain name does (a slash is refused, not guessed at)
printf '%s' '{"name":"sl","url":"https://mcp.example.net/sl","tools":{"repo/read":"always_allow"}}' > "$T/sl.json"
listing "$T/sl.json"; stok=$($DA tool import "$T/sl.json" --compatible any --tool-list "$T/sl.list.json" | tok_of)
$DA tool import "$T/sl.json" --compatible any --tool-list "$T/sl.list.json" --plan "$stok" --approved test >/dev/null
$DA tool link sl --scope project --project delta >/dev/null
out=$(fapply 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "tool sl: tool name 'repo/read' is not a plain name (letters, digits, _ . -, 1-64 characters), and FakeRT writes a name into a rule as it is" <<<"$out" \
  && ok "another runtime: with no name_key a tool name that is not plain is refused" || no "fakert slashed name (rc=$rc): $out"
$DA tool unlink sl --scope project --project delta >/dev/null; $DA tool remove sl >/dev/null

# a runtime with no usable mcp resource gets its skills only; its tool packs are said to be skipped, and a check does not call them missing
jq '.models = {provider: "nomcp"}' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"
out=$(fapply); ntok=$(tok_of <<<"$out")
[ -n "$ntok" ] && grep -q "^  skipped tool issues: provider nomcp has no usable mcp resource in its definition, so it cannot be given MCP servers\$" <<<"$out" && ! grep -q "tool entry" <<<"$out" && ok "a runtime with no mcp resource: the plan skips the tool packs and says why" || no "nomcp plan: $out"
out=$(fapply --plan "$ntok" --approved test 2>&1)
[ -f "$T/s/render/delta/nomcp/.fk/skills/s-all/SKILL.md" ] && [ ! -e "$T/s/render/delta/nomcp/conf" ] && [ ! -e "$T/s/render/delta/nomcp/rules.json" ] && ok "a runtime with no mcp resource: only the skills are rendered" || no "nomcp apply: $out"
out=$($FX packs check --target fk-render delta 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^note: skipped tool issues: provider nomcp has no usable mcp resource" <<<"$out" && ok "a runtime with no mcp resource: check passes and notes the skip" || no "nomcp check (rc=$rc): $out"
# --- an extension the project enabled is part of the definition the render reads: a runtime like nomcp that also claims no mcp, given an mcp
# resource and a label by an extension pack of the library, renders the tool pack; without the extension it still skips it. The extension is a
# library pack, imported through its plan; the render reads the composed definition (provider compose), not the runtime's own file.
mkfake bare 'del(.resources.mcp) | del(.renderers) | del(.capabilities.mcp) | .resources.settings.allow_pointer = null'
EXT=$T/ext/mcpext; mkdir -p "$EXT"
jq -n '{schema:2,kind:"extension",extension:"mcpext",description:"gives bare an mcp resource",extends:"bare",provides:["mcp"],
  adds:{capabilities:{mcp:{value:"yes",note:"servers file"}},
        resources:{mcp:{file:"conf/servers.json",format:"json",root_pointer:"/servers/remote",entry:{transport:"http",address:"{url}",label:"{name}"},permission_rule:null}},
        renderers:{packs:{label:"ExtRT"}}}}' > "$EXT/definition.json"
etok=$($FX provider import "$EXT" | tok_of); $FX provider import "$EXT" --plan "$etok" --approved test >/dev/null 2>&1 || no "could not import the extension pack"
jq '.models = {provider: "bare"}' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"
out=$(fapply); grep -q "^  skipped tool issues: provider bare has no usable mcp resource" <<<"$out" && ok "an extension not enabled by the project changes nothing: the tool pack is still skipped" || no "extension not enabled: $out"
jq '.models.extensions = ["mcpext"]' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"
out=$(fapply); xtok=$(tok_of <<<"$out")
{ [ -n "$xtok" ] && grep -q "^  tool entry: issues  (see conf/servers.json)$" <<<"$out" && ! grep -q "skipped tool issues" <<<"$out" && grep -q "role scoping is advisory: ExtRT cannot enforce" <<<"$out"; } \
  && ok "an extension the project enabled: the plan has the tool entry its mcp resource gives, and its label" || no "extension plan: $out"
out=$(fapply --plan "$xtok" --approved test 2>&1)
jq -e '.servers.remote.issues == {transport:"http",address:"https://mcp.example.net/",label:"issues"}' "$T/s/render/delta/bare/conf/servers.json" >/dev/null 2>&1 && ok "and the render has the server entry built from the extension's template" || no "extension apply: $out; $(find "$T/s/render/delta/bare" | head)"
out=$($FX packs check --target fk-render delta 2>&1); rc=$?
[ "$rc" = 0 ] && ok "and check reads the same composed definition and passes" || no "extension check (rc=$rc): $out"
jq '.models = {provider: "nomcp"}' "$T/c/projects/delta.json" > "$T/p.tmp" && mv "$T/p.tmp" "$T/c/projects/delta.json"

fi
if part codex; then
# --- the TOML writer of the render: tables, texts, whole numbers, booleans and lists of texts, every text escaped, and nothing else written
out=$(python3 -I -c '
import sys, tomllib
sys.path.insert(0, __import__("os").environ["CHECKOUT"] + "/lib")
import packs_render as R
doc = {"mcp_servers": {"kb": {"url": "https://x.example/a\"b\\c\nd\u0001\u007f", "enabled_tools": ["a.b", "q\"x"], "n": 7, "on": True},
       "odd key": {"x": {"deep": False}}}, "top": "v"}
text = R.toml_dumps(doc).decode()
assert tomllib.loads(text) == doc, text
assert text.startswith("top = \"v\"\n"), text                                   # the plain keys of a table come before its tables
assert "[mcp_servers.\"odd key\".x]" in text and "\n\"odd key\"" not in text, text
for bad in ({"a": 1.5}, {"a": None}, {"a": [1]}, {"a": [{"b": "c"}]}, {"": "x"}, {"a": 1 << 64}, {"a": "\ud800"}, ["x"]):
    try:
        R.toml_dumps(bad)
    except R.TomlError:
        continue
    raise SystemExit("written: %r" % (bad,))
print("toml ok")' 2>&1)
[ "$out" = "toml ok" ] && ok "the TOML writer escapes every text, quotes a key that is not bare, reads back as it was written and refuses what TOML is not written with here" || no "toml writer: $out"

# --- codex: the tool packs become [mcp_servers.PACK] tables of config.toml, and each lists in enabled_tools the tools a member may call for the roles
# the pack reaches (lib/packs_mcp.py: never an always_ask tool, for a role of the read-only class only a declared read); a server whose list would be
# empty is left out. Two tools the runtime names alike are refused as for Claude Code. Only the undated copy lacks verified skills support.
tomljson() { python3 -I -c 'import json, sys, tomllib; print(json.dumps(tomllib.load(open(sys.argv[1], "rb")), sort_keys=True))' "$1"; }
mk_cx() { jq --arg n "$1" '.provider = $n | .session.render_target = $n | del(.resources.contract_addenda) | '"${2:-.}" "$ROOT/lib/providers/codex.json" > "$TOOL/lib/providers/$1.json"; }
eps() { jq -n --arg p "$1" '{schema:1,project:"eps",repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},
  roles:{build:{base:"@dispatcher",push:{mode:"none"},model:"gpt-6.1-terra",effort:"high",apt:[],skills:[]},
         review:{base:"@dispatcher",push:{mode:"none"},model:"gpt-6.1-terra",effort:"high",apt:[],skills:[]}},
  models:{provider:$p},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/eps.json"; }
mktool() { printf '%s' "$2" > "$T/$1.json"; listing "$T/$1.json"; local t; t=$($DA tool import "$T/$1.json" --compatible any --tool-list "$T/$1.list.json" | tok_of)
  $DA tool import "$T/$1.json" --compatible any --tool-list "$T/$1.list.json" --plan "$t" --approved test >/dev/null || no "import $1"; }
mktool cx '{"name":"cx","url":"https://mcp.example.net/cx","write_ok":true,"tools":{"platform.list_items":"always_allow","getStatus":"always_allow","repo/push":"auto","issue-close":"always_ask"}}'
mktool rox '{"name":"rox","url":"https://mcp.example.net/rox","write_ok":true,"tools":{"lookup":"always_allow","fetch":"auto","deleteAll":"always_allow"}}'
mktool askx '{"name":"askx","url":"https://mcp.example.net/askx","tools":{"approve":"always_ask"}}'
eps codex
$DA tool link cx --scope project --project eps >/dev/null; $DA tool link rox --scope project-role --project eps --role review >/dev/null
$DA tool link askx --scope project-role --project eps --role build >/dev/null; $DA skill link s-all --scope project --project eps >/dev/null
CD=$T/s/render/eps/codex
ctok=$($DA packs apply --target codex eps | tok_of)
out=$($DA packs apply --target codex eps --plan "$ctok" --approved test 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -n "$ctok" ] && cmp -s "$CD/.agents/skills/s-all/SKILL.md" "$T/c/packs/skills/s-all/SKILL.md" \
  && cmp -s "$CD/.agents/skills/s-all/refs/r.md" "$T/c/packs/skills/s-all/refs/r.md" && [ ! -e "$CD/.claude" ]; } \
  && ok "the shipped codex renders skills under .agents/skills" || no "shipped codex render (rc=$rc): $out"
mk_cx cxundated '.capabilities.skills |= (.verified_on = null | del(.qualified_with))'; eps cxundated
out=$($FX packs apply --target cxundated eps 2>&1); rc=$?
[ "$rc" = 3 ] && grep -q "provider cxundated has no skills support on the local surface" <<<"$out" && [ ! -e "$T/s/render/eps/cxundated" ] \
  && ok "an undated codex skills claim still refuses the render (exit 3)" || no "undated codex render (rc=$rc): $out"
mk_cx cxv; eps cxv
CD=$T/s/render/eps/cxv
out=$($FX packs apply --target cxv eps 2>&1); ctok=$(tok_of <<<"$out")
{ [ -n "$ctok" ] && grep -q "^cxv target for eps -> $CD\$" <<<"$out" && grep -q "role scoping is advisory: Codex cannot enforce" <<<"$out" \
  && grep -q "^  tool entry: mcp__cx__\*  (see config.toml)$" <<<"$out" && grep -q "^    tools a member may call: getStatus, platform.list_items, repo/push$" <<<"$out" \
  && grep -q "^    tools a member may call: lookup$" <<<"$out" && grep -q "^    no tool a member may call for its roles, so the server is left out$" <<<"$out"; } \
  && ok "codex: the plan names the config.toml entries and the tools each lists, and the server with none" || no "codex plan: $out"
out=$($FX packs apply --target cxv eps --plan "$ctok" --approved test 2>&1); rc=$?
want='{"mcp_servers": {"cx": {"enabled_tools": ["getStatus", "platform.list_items", "repo/push"], "url": "https://mcp.example.net/cx"}, "rox": {"enabled_tools": ["lookup"], "url": "https://mcp.example.net/rox"}}}'
{ [ "$rc" = 0 ] && [ "$(tomljson "$CD/config.toml")" = "$want" ] && [ -f "$CD/.agents/skills/s-all/SKILL.md" ] && [ ! -e "$CD/settings.json" ]; } \
  && ok "codex: config.toml lists for each pack the union over its roles of what a member may call (build: all but always_ask; review: the declared reads)" || no "codex apply (rc=$rc): $out; $(cat "$CD/config.toml" 2>&1)"
tail -1 "$T/s/audit.log" | jq -e '.verb=="packs-apply-cxv" and .detail=="eps \($t)"' --arg t "$ctok" >/dev/null && ok "the apply of another target is audit-logged under that target's name" || no "audit of the cxv apply: $(tail -1 "$T/s/audit.log")"
grep -q "^launch: none: the definition of cxv gives no command that starts a session on the render" <<<"$out" && ok "codex: apply says there is no launch line rather than failing" || no "codex launch: $out"
out=$($FX packs check --target cxv eps 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^ok   eps: 4 packs" <<<"$out" && ok "codex: check passes on its render" || no "codex check (rc=$rc): $out"
$DA tool unlink cx --scope project --project eps >/dev/null; $DA tool link cx --scope project-role --project eps --role review >/dev/null
out=$($FX packs check --target cxv eps 2>&1)
grep -q "differs from the library copy: config.toml" <<<"$out" && ok "codex: a pack that now reaches only the read-only role makes the render stale" || no "codex stale: $out"
$FX packs apply --target cxv eps --plan "$($FX packs apply --target cxv eps | tok_of)" --approved test >/dev/null 2>&1
[ "$(tomljson "$CD/config.toml" | jq -c '.mcp_servers.cx.enabled_tools')" = '["getStatus","platform.list_items"]' ] && ok "codex: a pack of the read-only role alone lists only its declared reads" || no "codex ro list: $(cat "$CD/config.toml")"
mktool dup '{"name":"dup","url":"https://mcp.example.net/dup","tools":{"a.b":"always_allow","a_b":"always_allow"}}'
$DA tool link dup --scope project --project eps >/dev/null
out=$($FX packs apply --target cxv eps 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "tool dup: the tools a.b and a_b get the same permission rule (mcp__dup__a_b)" <<<"$out" && ok "codex: two tools the runtime names alike are refused" || no "codex same name (rc=$rc): $out"
$DA tool unlink dup --scope project --project eps >/dev/null
# tool lists that cannot be written: the definition is refused, never rendered without its lists
mk_cx cxbad '.resources.mcp.tool_lists = {allow: "/url"}'; eps cxbad
out=$($FX packs apply --target cxbad eps 2>&1); rc=$?
[ "$rc" != 0 ] && grep -q "resources.mcp.tool_lists.allow: /url runs onto or through a value the entry template sets" <<<"$out" && [ ! -e "$T/s/render/eps/cxbad" ] \
  && ok "tool lists onto a key of the entry template: the render is refused and says why" || no "cxbad (rc=$rc): $out"
# a definition with a deny list too: the pack's other tools go there
mk_cx cxdeny '.resources.mcp.tool_lists = {allow: "/enabled_tools", deny: "/disabled_tools"}'; eps cxdeny
$FX packs apply --target cxdeny eps --plan "$($FX packs apply --target cxdeny eps | tok_of)" --approved test >/dev/null 2>&1
[ "$(tomljson "$T/s/render/eps/cxdeny/config.toml" | jq -c '.mcp_servers.cx | [.enabled_tools, .disabled_tools]')" = '[["getStatus","platform.list_items"],["issue-close","repo/push"]]' ] \
  && ok "a deny list holds the pack's tools a member may not call" || no "cxdeny: $(cat "$T/s/render/eps/cxdeny/config.toml" 2>&1)"

# --- the render directory of an earlier version (<state>/claude) is not handled any more: no migrate-render verb, and a leftover directory
# there is neither read nor changed by apply and check. The render of the runtime (<state>/render/PROJECT/RUNTIME) applies and checks as before.
case $QARGI_STATE in "$T"/*) ok "the tests run in the test's own state directory, never the real one";; *) no "state is not temporary: $QARGI_STATE"; exit 1;; esac
cd "$T" || exit 1; DA=$ROOT/bin/qargi
out=$("$DA" packs migrate-render 2>&1); rc=$?
{ [ "$rc" != 0 ] && grep -q 'usage: packs.sh packs' <<<"$out" && ! grep -q 'migrate-render' <<<"${out#*usage}" && ! grep -q 'plan token' <<<"$out"; } && ok "packs migrate-render is an unknown verb: it fails with the usage, which does not name it" || no "migrate-render (rc=$rc): $out"
{ "$DA" packs --help; "$DA" help guard; } 2>&1 | grep -q 'migrate-render' && no "migrate-render is still in the packs help or the guard topic" || ok "the packs help and the guard topic do not name migrate-render"
mkdir -p "$T/s/claude/old1/.claude/skills"; echo x > "$T/s/claude/old1/MANIFEST.json"
proj fin1; "$DA" skill link s-all --scope project --project fin1 >/dev/null; D=$T/s/render/fin1/claude-code
legacy_sig=$(find "$T/s/claude" -printf '%p %y\n' | sort)
out=$(cd "$T" && "$FX" packs apply --target claude-code fin1 2>&1); atok=$(tok_of <<<"$out")
[ -n "$atok" ] && ! grep -q 'claude/old1' <<<"$out" && ok "a render still plans with a leftover state/claude directory beside it, which the plan does not name" || no "plan with a leftover: $out"
out=$("$FX" packs apply --target claude-code fin1 --plan "$atok" --approved test 2>&1); arc=$?
[ "$arc" = 0 ] && [ -f "$D/MANIFEST.json" ] && [ -f "$D/.claude/skills/s-all/SKILL.md" ] && ok "and the render applies into state/render/PROJECT/RUNTIME" || no "apply (rc=$arc): $out"
out=$("$FX" packs check --target claude-code fin1 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^ok   fin1: " <<<"$out" && ok "packs check --target claude-code still passes on that render" || no "check (rc=$rc): $out"
[ "$legacy_sig" = "$(find "$T/s/claude" -printf '%p %y\n' | sort)" ] && ok "the leftover directory is untouched by apply and check" || no "the leftover directory changed"
fi
exit $fail
