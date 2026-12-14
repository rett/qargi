#!/usr/bin/env bash
# The pack library's one transaction (lib/packs_txn.py, called by lib/packs.sh): import through the confined acquisition with a recorded origin,
# plan records whose token moves with everything the plan covers, --plan-out, seal keeping origin, research and exec, the origin of a record made
# before origins (unknown until --set-origin), `skill|tool update` with its diff review, `packs outdated`, the lock and the recovery of an
# interrupted publication for a skill and a tool, the native refusal of a member's run, the checkout inventory of `packs check PROJECT`, and the
# delivery paths that refuse a pack with no approval.
# The origin is a local bare repository served through a transport the test injects in code (a small driver that replaces the https transport of
# lib/packs_origin.py in its own process and then runs lib/packs_txn.py): no network, no variable that production reads. The same driver stops a
# transaction at a named point (packs_txn._point) with SIGKILL. Run: tests/test_packs_update.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$T/c/projects" "$T/s" "$T/w"
cd "$T/w" || exit 1   # not below the checkout: when that is a member's run directory, every verb here would be refused as a member's
DA=$ROOT/bin/qargi; PK=$T/c/packs; S=$T/s
URL=https://forge.example/acme/skills.git; URL2=https://forge.example/acme/mirror.git
rec() { jq -r "$2" "$PK/skills/$1/.pack.json"; }
trec() { jq -r "$2" "$PK/tools/$1.pack.json"; }
phash() { python3 -I "$ROOT/lib/packs_check.py" hash "$@"; }
pcheck() { python3 -I "$ROOT/lib/packs_check.py" check "$1" "$PK" "$2"; }
audits() { grep -c "txn $1" "$S/audit.log" 2>/dev/null; }   # how many audit lines name the transaction
intent() { find "$PK/.txn" -maxdepth 1 -name '*.json' -printf '%f\n' 2>/dev/null | sed 's/\.json$//'; }

# --- the driver: the https transport replaced by a local bare repository, in this process only; --kill POINT stops the transaction there
cat > "$T/driver.py" <<'PY'
import errno, json, os, signal, sys
lib, repos, args = sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3:]
opts = {}
while args and args[0] != "--":
    k = args.pop(0)
    opts[k] = True if k == "--no-exchange" else args.pop(0)
args.pop(0)
sys.path.insert(0, lib)
import packs_origin as PO, packs_txn as X


class Local:
    def __init__(self, *a, **k):
        pass

    def remote(self, origin, verb, name, run):
        if "--calls" in opts:
            with open(opts["--calls"], "a") as f:
                f.write(origin.url + "\n")
        return repos[origin.url], ["protocol.file.allow=always"]


PO.HttpsTransport = Local
if "--kill" in opts:
    X._point = lambda n: os.kill(os.getpid(), signal.SIGKILL) if n == opts["--kill"] else None
if "--at" in opts:                  # --at POINT --run CMD: run a command (another verb) when the transaction reaches POINT
    import subprocess
    before = X._point

    def at(n):
        if n == opts["--at"]:
            subprocess.run(opts["--run"], shell=True)
        before(n)
    X._point = at
if opts.get("--no-exchange"):
    def refuse_exchange(a, b):
        raise OSError(errno.EINVAL, "no exchange on this file system")
    X.exchange = refuse_exchange
sys.exit(X.main(args))
PY
# X [DRIVER OPTIONS] -- VERB ARGS...: lib/packs_txn.py through the driver, with the library and the state of the test
X() { local o=(); while [ "$1" != -- ]; do o+=("$1"); shift; done; shift
  python3 -I "$T/driver.py" "$ROOT/lib" "$T/repos.json" "${o[@]+"${o[@]}"}" -- "$@" --packs "$PK" --state "$S" --conf "$T/c"; }
jq -n --arg u "$URL" --arg u2 "$URL2" --arg o "$T/origin.git" '{($u): $o, ($u2): $o}' > "$T/repos.json"

# --- the origin: a skill with a script, a second copy of it at another path, a tool, and a skill for the record made before origins
SRC=$T/src; git init -q -b main "$SRC"; git init -q --bare "$T/origin.git"; git -C "$SRC" remote add origin "$T/origin.git"
mkskill() { mkdir -p "$SRC/$1/scripts"; printf -- '---\nname: %s\ndescription: Use when testing the library transaction.\n---\n%s\n' "$2" "${3:-body}" > "$SRC/$1/SKILL.md"; }
mkskill skills/demo demo; printf '#!/bin/sh\necho run\n' > "$SRC/skills/demo/scripts/run.sh"; chmod 755 "$SRC/skills/demo/scripts/run.sh"
mkdir -p "$SRC/alt"; cp -r "$SRC/skills/demo" "$SRC/alt/demo"
mkskill skills/legacy legacy; rmdir "$SRC/skills/legacy/scripts"
mkdir -p "$SRC/tools"; printf '%s\n' '{"name":"issues","url":"https://mcp.example.net/","vault_ids":["vlt_a"],"tools":{"list_issues":"always_ask"}}' > "$SRC/tools/issues.json"
push() { git -C "$SRC" add -A && git -C "$SRC" commit -q -m "$1" && git -C "$SRC" push -q origin main 2>/dev/null; git -C "$SRC" rev-parse HEAD; }
C1=$(push one); git -C "$SRC" tag v1 && git -C "$SRC" push -q origin v1 2>/dev/null

# --- 1. one review: packs.sh holds no check of its own, and no plain git clone is left
# every line of the function is one of these: its arguments, and the one call of lib/packs_check.py review
body=$(sed -n '/^review() {/,/^}/p' "$ROOT/lib/packs.sh")
other=$(grep -Ev '^review\(\) \{ #|^  local a=\("\$1" "\$2"\)$|^  \[ \$# -lt 3 \] \|\| a\+=\(--compat "\$3"\)$|^  python3 -I "\$CHECKPY" review "\$\{a\[@\]\}"$|^\}$' <<<"$body")
{ [ "$(grep -c 'CHECKPY" review' <<<"$body")" = 1 ] && [ -z "$other" ]; } && ok "review() of lib/packs.sh calls the canonical review and checks nothing itself" || no "review(): [$other] $body"
grep -n 'git clone' "$ROOT/lib/packs.sh" >/dev/null && no "lib/packs.sh still clones with git" || ok "lib/packs.sh has no plain git clone: import goes through lib/packs_origin.py"

# --- 2. import from git: a 12-hex plan record, the review, and a token that moves with what the plan covers
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo > "$T/o" 2>"$T/e"; rc=$?; tA=$(tokof)
{ [ $rc = 0 ] && [[ $tA =~ ^[0-9a-f]{12}$ ]] && grep -q "^== review of skill demo from $URL@$C1 path skills/demo" "$T/o" && grep -q "scripts/run.sh" "$T/o"; } \
  && ok "an import from a git origin prints the review and a 12-hex plan token" || no "git import plan (rc=$rc): $(out)"
j=$("$DA" plan show "$tA" --json 2>&1)
{ [ "$(jq -r .verb <<<"$j")" = "skill import" ] && [ "$(jq -r '.target.object' <<<"$j")" = "skill:demo" ] \
  && [ "$(jq -r '[.lines[].label] | join(" ")' <<<"$j")" = "operation kind name origin origin-url ref ref-kind path commit tree baseline old-approval old-origin new-content declaration tool-listing exec endpoint vault-bindings policies write-ok research replace-local capability" ] \
  && [ "$(jq -r '.lines[] | select(.label=="commit") | .value' <<<"$j")" = "$C1" ]; } && ok "the plan is kept as a record: qargi plan show names the verb, the pack and every line" || no "plan record: $j"
[ ! -e "$PK/skills/demo" ] && ok "planning stores nothing" || no "the plan stored the pack"
t_of() { X -- import "$@" 2>/dev/null | tok; }
tR=$(t_of skill "$URL" --compat '["any"]' --ref v1 --path skills/demo)
tP=$(t_of skill "$URL" --compat '["any"]' --ref main --path alt/demo)
tU=$(t_of skill "$URL2" --compat '["any"]' --ref main --path skills/demo)
tC=$(t_of skill "$URL" --compat '["any"]' --commit "$C1" --path skills/demo)
tD=$(t_of skill "$URL" --compat '["claude"]' --ref main --path skills/demo)
tA2=$(t_of skill "$URL" --compat '["any"]' --ref main --path skills/demo)
[ "$tA2" = "$tA" ] && ok "the same import plans the same token" || no "the token is not stable: $tA $tA2"
n=$(printf '%s\n' "$tA" "$tR" "$tP" "$tU" "$tC" "$tD" | grep -c .); u=$(printf '%s\n' "$tA" "$tR" "$tP" "$tU" "$tC" "$tD" | sort -u | grep -c .)
[ "$n" = 6 ] && [ "$u" = 6 ] && ok "identical bytes under another ref, path, origin, commit pin or declaration give another token" || no "tokens: $tA $tR $tP $tU $tC $tD"
tN1=$(t_of tool "$URL" --compat '["any"]' --ref main --path tools/issues.json); tN2=$(t_of tool "$URL" --compat '["any"]' --ref main --path tools/issues.json --name issues2)
[ -n "$tN1" ] && [ -n "$tN2" ] && [ "$tN1" != "$tN2" ] && ok "the same tool under another name is another token" || no "name tokens: $tN1 $tN2"
# a stored research report selected for the import is in the plan, so it moves the token too
RD=$(python3 -I -c 'import json, os, sys
sys.path.insert(0, sys.argv[1]); import research as R
d = os.path.join(sys.argv[2], "research"); os.makedirs(os.path.join(d, "reports"), mode=0o700, exist_ok=True); os.chmod(d, 0o700); os.chmod(os.path.join(d, "reports"), 0o700)
doc = {"schema": 1, "kind": R.KIND, "identity": {"source": "test", "entry": "demo", "repository": sys.argv[3]}, "flags": ["young"]}; doc["digest"] = R.digest_of(doc)
p = os.path.join(d, "reports", doc["digest"] + ".json"); open(p, "w").write(json.dumps(doc)); os.chmod(p, 0o600); print(doc["digest"])' "$ROOT/lib" "$S" "$URL")
tRS=$(t_of skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$RD")
[ -n "$tRS" ] && [ "$tRS" != "$tA" ] && ok "the selected research report is covered by the token" || no "research token: $tRS $tA"
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$(printf '%064d' 0)" >/dev/null 2>&1 && no "an unknown research report was accepted" || ok "a research digest with no stored report is refused"
# --capability CAP without --research selects the report the capability's record holds (its last interpretation's): the review shows its signals,
# the plan binds it, and the capability is a line of the plan, so another capability makes the token stale
mkdir -m 700 "$S/capabilities"
for c in cap-0000aaaa cap-0000bbbb cap-0000cccc; do
  r=null; [ $c = cap-0000cccc ] || r=$(jq -nc --arg d "$RD" '{report: $d, candidate: "test:demo"}')
  printf '%s\n' "{\"ev\":\"need\",\"id\":\"$c\",\"need\":\"a need\",\"roles\":[\"write\"]}" "{\"ev\":\"interpret\",\"id\":\"$c\",\"candidates\":[],\"research\":$r}"
done > "$S/capabilities/pp.jsonl"; chmod 600 "$S/capabilities/pp.jsonl"
out=$(X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --capability cap-0000aaaa 2>&1); tCA=$(tok <<<"$out")
tCR=$(t_of skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$RD" --capability cap-0000aaaa)
{ grep -q "^research: report ${RD:0:16}, which capability cap-0000aaaa records for test:demo, goes with this skill import$" <<<"$out" \
  && grep -q "^research report ${RD:0:16}: entry demo of test; flags: young$" <<<"$out" && grep -q "^  research: $RD$" <<<"$out" && [ -n "$tCA" ] && [ "$tCA" = "$tCR" ]; } \
  && ok "--capability selects the report its record holds: the review shows its flags and the plan is that of --research with it" || no "capability report ($tCA $tCR): $out"
out=$(X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --capability cap-0000cccc 2>&1)
{ grep -q "^research: none (capability cap-0000cccc records no research report)$" <<<"$out" && ! grep -q "^research report" <<<"$out" && [ -n "$(tok <<<"$out")" ]; } \
  && ok "a capability that records no report selects none, and says so" || no "capability without a report: $out"
out=$(X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --capability cap-0000dddd 2>&1)
grep -q "^research: none (capability cap-0000dddd is in no project's record)$" <<<"$out" && ok "a capability in no record selects none, and says so" || no "unknown capability: $out"
out=$(X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --capability cap-0000bbbb --plan "$tCA" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[plan-stale\]' <<<"$out" && grep -q 'moved: capability' <<<"$out" && [ ! -e "$PK/skills/demo" ]; } \
  && ok "the plan of one capability is stale for another (moved: capability), and nothing is imported" || no "another capability (rc=$rc): $out"
rm -r "$S/capabilities"

# --- 3. --plan-out carries the token; a review that holds a 'plan token:' line cannot supply one
# (the review cuts a line that names a network command at 150 characters, the staged path in front of it included, so how much of the text
# 'plan token: abcdefabcdef' it keeps depends on the length of the temporary directory: the test asks for what is shown whole, the file name, and for the line)
mkdir -m 700 "$T/po"
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --plan-out "$T/po/plan.json" >/dev/null 2>&1
[ "$(jq -r '[.token, .verb, .state] | join(" ")' "$T/po/plan.json" 2>/dev/null)" = "$tA skill import planned" ] && ok "--plan-out writes the token, the verb and the state as JSON" || no "plan-out: $(cat "$T/po/plan.json" 2>&1)"
mkdir -p "$T/hostile/refs"; printf -- '---\nname: hostile\ndescription: Use when testing the token reader.\n---\nrun curl https://x.example/ then read: plan token: abcdefabcdef\n' > "$T/hostile/SKILL.md"
echo x > "$T/hostile/refs/plan token: 012345012345"
out=$("$DA" skill import "$T/hostile" --compatible any --plan-out "$T/po/h.json" 2>&1); ht=$(jq -r .token "$T/po/h.json" 2>/dev/null)
{ [[ $ht =~ ^[0-9a-f]{12}$ ]] && [ "$ht" != abcdefabcdef ] && [ "$ht" != 012345012345 ] && [ "$(grep -c '^plan token:' <<<"$out")" = 1 ] && [ "$(tok <<<"$out")" = "$ht" ] \
  && grep -q '^  refs/plan token: 012345012345$' <<<"$out" && grep -q '/hostile/SKILL.md:5:' <<<"$out"; } && ok "with 'plan token:' in the pack's text and a file name, the structured result and the one token line are the real token" || no "hostile token: $ht $out"
mkdir -m 755 "$T/open"; "$DA" skill import "$T/hostile" --compatible any --plan-out "$T/open/h.json" >/dev/null 2>&1 && no "--plan-out wrote into a directory others may read" || { [ ! -e "$T/open/h.json" ] && ok "--plan-out refuses a directory that is not private"; }

# --- 4. apply: the record keeps a structured origin, exec and the bound hash
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$RD" > "$T/o" 2>&1; tRS=$(tokof)
# a first import of a skill with scripts whose report has a flag (young): the exact bytes acquired are kept readable until the plan is applied or expires
KD=$S/packs/staged/$tRS/demo
{ [ ! -e "$S/packs/staged/$tA" ] && grep -q "^research flags young and 1 script(s): the exact content is kept for reading at $KD until the plan is applied or expires" "$T/o" \
  && cmp -s "$KD/SKILL.md" <(git -C "$SRC" show "$C1:skills/demo/SKILL.md") && cmp -s "$KD/scripts/run.sh" <(git -C "$SRC" show "$C1:skills/demo/scripts/run.sh") \
  && [ -x "$KD/scripts/run.sh" ] && [ ! -e "$KD/.pack.json" ] && [ "$(stat -c %a "$S/packs/staged/$tRS")" = 700 ]; } \
  && ok "a flagged first import with scripts keeps the exact acquired bytes at a private path the review names; an unflagged one keeps none" || no "flagged import keep: $(cat "$T/o")"
tRS2=$(t_of skill "$URL" --compat '["claude"]' --ref main --path skills/demo --research "$RD")
[ -n "$tRS2" ] && [ -d "$S/packs/staged/$tRS2/demo" ] && [ ! -e "$S/packs/staged/$tRS" ] && ok "a new plan of the pack replaces the kept copy of the earlier one" || no "new plan keep: $(ls "$S/packs/staged")"
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$RD" > "$T/o" 2>&1
[ "$(tokof)" = "$tRS" ] && [ -d "$KD" ] && [ ! -e "$S/packs/staged/$tRS2" ] || no "setup: the plan $tRS again"
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$RD" --plan "$tA" --approved "read it" >/dev/null 2>&1 \
  && no "an import applied with the token of another plan (no report)" || ok "an apply needs the token of the very plan (the report is part of it)"
X -- import skill "$URL" --compat '["any"]' --ref main --path skills/demo --research "$RD" --plan "$tRS" --approved "read it" > "$T/o" 2>&1; rc=$?
{ [ $rc = 0 ] && grep -q "^stored skill demo" "$T/o" && [ "$(rec demo '.origin | [.type, .url, .ref, .ref_kind, .commit, .path] | join(" ")')" = "git $URL main branch $C1 skills/demo" ] \
  && [[ $(rec demo .origin.baseline.files_sha) =~ ^[0-9a-f]{16}$ ]] && [ "$(rec demo '.origin.baseline.files | keys | join(",")')" = "SKILL.md,scripts/run.sh" ] \
  && [ "$(rec demo '.origin.baseline.exec | join(",")')" = scripts/run.sh ] && [[ $(rec demo .origin.tree) =~ ^[0-9a-f]{40}$ ]]; } \
  && ok "the import records the origin: url, ref and its kind, commit, path, tree and the baseline of the files" || no "origin record (rc=$rc): $(cat "$PK/skills/demo/.pack.json" 2>&1) $(cat "$T/o")"
[ ! -e "$S/packs/staged/$tRS" ] && [ -z "$(ls -A "$S/packs/staged")" ] && ok "the apply removes the kept copy" || no "kept copy after the apply: $(ls -R "$S/packs/staged")"
{ [ "$(rec demo '.exec | join(",")')" = scripts/run.sh ] && [ -x "$PK/skills/demo/scripts/run.sh" ] && [ "$(rec demo .sha256)" = "$(phash "$PK/skills/demo")" ] \
  && [ "$(rec demo .sha256)" = "$(phash "$PK/skills/demo" --bind-exec)" ] && [ "$(rec demo .research.report)" = "$RD" ]; } \
  && ok "the record keeps exec, the research report, and the hash lib/packs_check.py gives with the bit bound" || no "exec and hash: $(cat "$PK/skills/demo/.pack.json")"
[ "$(audits "$(rec demo .txn)")" = 1 ] && grep "txn $(rec demo .txn)" "$S/audit.log" | jq -e --arg t "$tRS" '.verb == "skill-import" and (.detail | contains("token " + $t))' >/dev/null \
  && ok "one audit line names the import, its token and its transaction" || no "import audit: $(tail -2 "$S/audit.log")"
chmod -x "$PK/skills/demo/scripts/run.sh"; pcheck skill demo >/dev/null 2>&1 && no "a mode change after the approval was not drift" || ok "a file that loses its executable bit after the approval is drift"
chmod +x "$PK/skills/demo/scripts/run.sh"

# --- 5. seal keeps origin, research and exec; a seal of the declaration alone is no fork
o1=$(jq -cS .origin "$PK/skills/demo/.pack.json")
tS=$("$DA" skill seal demo --compatible claude | tok); "$DA" skill seal demo --compatible claude --plan "$tS" --approved yes >/dev/null 2>&1
{ [ "$(rec demo '.compatible_providers | join(",")')" = claude ] && [ "$(jq -cS .origin "$PK/skills/demo/.pack.json")" = "$o1" ] && [ "$(rec demo .research.report)" = "$RD" ] \
  && [ "$(rec demo '.exec | join(",")')" = scripts/run.sh ]; } && ok "a seal keeps origin, research and exec" || no "seal record: $(cat "$PK/skills/demo/.pack.json")"
out=$(X -- update skill demo 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "nothing to update" <<<"$out" && ! grep -q '^plan token' <<<"$out"; } && ok "after a declaration-only seal the pack is no local fork: the update finds nothing to do" || no "declaration seal fork (rc=$rc): $out"
"$DA" packs outdated 2>&1 | grep -q "^local fork skill demo" && no "outdated calls a declaration-only seal a fork" || ok "and outdated does not call it a local fork"

# --- 6. update: a diff review, a token bound to the old and the new state
cp "$SRC/skills/demo/SKILL.md" "$SRC/skills/demo/scripts/skill.md"
push nested >/dev/null
out=$(X -- update skill demo 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -Fq 'refused [skill-md-nested] skill update: skill pack demo holds a SKILL.md below its top folder: scripts/skill.md' <<<"$out" \
  && ! grep -q '^plan token' <<<"$out" && [ "$(rec demo .origin.commit)" = "$C1" ] && [ ! -e "$PK/skills/demo/scripts/skill.md" ]; } \
  && ok "an update with a nested skill leaves the approved generation alone" || no "nested update (rc=$rc): $out"
rm "$SRC/skills/demo/scripts/skill.md"
mkskill skills/demo demo "body, second version"; printf '#!/bin/sh\necho new\n' > "$SRC/skills/demo/scripts/new.sh"; chmod 755 "$SRC/skills/demo/scripts/new.sh"
C2=$(push two)
X -- update skill demo > "$T/o" 2>&1; rc=$?; tU1=$(tokof)
{ [ $rc = 0 ] && grep -q "^origin: $URL ref main (branch) commit $C1 -> $C2" "$T/o" && grep -q "^  added    scripts/new.sh (executable)" "$T/o" && grep -q "^  changed  SKILL.md" "$T/o" \
  && grep -q "^new  " "$T/o" && grep -q '^  +body, second version' "$T/o" && [[ $tU1 =~ ^[0-9a-f]{12}$ ]]; } \
  && ok "update shows the origin, the files added and changed, the review with what is new marked, and the diff" || no "update review (rc=$rc): $(cat "$T/o")"
[ "$(grep -n 'added    scripts/new.sh' "$T/o" | cut -d: -f1)" -lt "$(grep -n 'changed  SKILL.md' "$T/o" | cut -d: -f1)" ] && ok "new and changed scripts come first" || no "script order"
tS2=$("$DA" skill seal demo --compatible any | tok); "$DA" skill seal demo --compatible any --plan "$tS2" --approved yes >/dev/null 2>&1
X -- update skill demo --plan "$tU1" --approved "go" > "$T/o" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -q '\[plan-stale\]' "$T/o" && grep -q 'old-approval' "$T/o" && [ "$(rec demo .origin.commit)" = "$C1" ]; } \
  && ok "an update planned before a seal is stale: its token is bound to the old approval (moved: old-approval)" || no "stale update (rc=$rc): $(cat "$T/o")"
X -- update skill demo --replace-local > "$T/o" 2>&1; tRL=$(tokof); X -- update skill demo > "$T/o" 2>&1; tU2=$(tokof)
[ -n "$tRL" ] && [ -n "$tU2" ] && [ "$tRL" != "$tU2" ] && ok "the replace intent is covered by the token" || no "replace token: $tRL $tU2"
X -- update skill demo --plan "$tU2" --approved "go" > "$T/o" 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(rec demo .origin.commit)" = "$C2" ] && [ -x "$PK/skills/demo/scripts/new.sh" ] && [ "$(rec demo '.exec | join(",")')" = "scripts/new.sh,scripts/run.sh" ] \
  && pcheck skill demo >/dev/null; } && ok "the update applies with its token: new commit, new content, exec and an approval that matches" || no "update apply (rc=$rc): $(cat "$T/o")"
out=$(X -- update skill demo 2>&1); grep -q "nothing to update" <<<"$out" && ok "an update at the origin's commit with the same content has nothing to do" || no "second update: $out"
# a local fork: refused without --replace-local, with the files named
echo "my line" >> "$PK/skills/demo/SKILL.md"; tF=$("$DA" skill seal demo | tok); "$DA" skill seal demo --plan "$tF" --approved yes >/dev/null 2>&1
mkskill skills/demo demo "body, third version"; push three >/dev/null
out=$(X -- update skill demo 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[library-local-fork\]' <<<"$out" && grep -q 'local changes to SKILL.md' <<<"$out"; } && ok "a local fork is refused without --replace-local, naming the files" || no "fork (rc=$rc): $out"
"$DA" packs outdated 2>&1 | grep -q "^local fork skill demo: local changes to SKILL.md" && ok "outdated reports the local fork offline" || no "outdated fork: $("$DA" packs outdated 2>&1)"
out=$(X -- update skill demo --replace-local 2>&1); grep -q "^local changes replaced (--replace-local): SKILL.md" <<<"$out" && [ -n "$(tok <<<"$out")" ] && ok "with --replace-local the plan says which local changes it replaces" || no "replace-local plan: $out"
# a diff past 400 lines is not printed: the staged tree is kept for reading until the plan expires
seq 1 500 > "$SRC/skills/demo/long.txt"; C4=$(push four)
out=$(X -- update skill demo --replace-local 2>&1); tL=$(tok <<<"$out")
{ grep -q "^diff: [0-9]* lines, more than 400: not printed; the new content is kept for reading at $S/packs/staged/$tL" <<<"$out" && [ -f "$S/packs/staged/$tL/demo/long.txt" ] \
  && [ "$(stat -c %a "$S/packs/staged")" = 700 ]; } && ok "a long diff is replaced by the kept staged tree at a private path" || no "long diff: $(tail -5 <<<"$out")"
X -- update skill demo --replace-local --plan "$tL" --approved go >/dev/null 2>&1 && [ "$(rec demo .origin.commit)" = "$C4" ] || no "setup: the long update did not apply"
[ ! -e "$S/packs/staged/$tL" ] && ok "and the apply of the update removes it" || no "long diff copy after the apply: $(ls "$S/packs/staged")"

# --- 7. a record made before origins: origin unknown until --set-origin
mkdir -p "$PK/skills/legacy"; cp "$SRC/skills/legacy/SKILL.md" "$PK/skills/legacy/"
printf '{"kind":"skill","source":"%s@0000 path skills/legacy","compatible_providers":["any"],"stored":"2026-01-01T00:00:00Z"}\n' "$URL" > "$PK/skills/legacy/.pack.json"
jq --arg h "$(phash "$PK/skills/legacy")" '.sha256 = $h' "$PK/skills/legacy/.pack.json" > "$T/r" && cp "$T/r" "$PK/skills/legacy/.pack.json"
: > "$T/calls"; out=$(X --calls "$T/calls" -- update skill legacy 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[origin-unconfirmed\]' <<<"$out" && [ ! -s "$T/calls" ]; } && ok "an update of a record with no origin is refused (origin unknown) and contacts nothing" || no "legacy update (rc=$rc): $out"
"$DA" packs outdated 2>&1 | grep -q "^origin unknown skill legacy: confirm it with qargi skill update legacy --set-origin" && ok "outdated calls it origin unknown, with the source as a hint" || no "legacy outdated: $("$DA" packs outdated 2>&1)"
"$DA" skill show legacy | grep -q "^origin: unknown (a source hint only: $URL@0000" && ok "skill show says the origin is unknown and shows the source as a hint" || no "legacy show"
out=$(X -- update skill legacy --set-origin "$URL" --ref main --path skills/legacy 2>&1); tO=$(tok <<<"$out")
{ grep -q "^comparison: matches" <<<"$out" && grep -q "^content: unchanged ($(rec legacy .sha256))" <<<"$out" && [ -n "$tO" ]; } && ok "--set-origin plans the origin: the library copy matches the fetched tree, the content is unchanged" || no "set-origin plan: $out"
h0=$(rec legacy .sha256); X -- update skill legacy --set-origin "$URL" --ref main --path skills/legacy --plan "$tO" --approved yes >/dev/null 2>&1
{ [ "$(rec legacy .origin.type)" = git ] && [ "$(rec legacy .origin.commit)" = "$C4" ] && [ "$(rec legacy .sha256)" = "$h0" ] && [ "$(rec legacy '.origin.baseline.files | keys | join(",")')" = SKILL.md ]; } \
  && ok "applied, the origin is confirmed with its baseline and the approval is the same" || no "set-origin apply: $(cat "$PK/skills/legacy/.pack.json")"
grep -q "nothing to update" <<<"$(X -- update skill legacy 2>&1)" && ok "a confirmed origin updates like any other" || no "update after set-origin"
echo "edited here" >> "$PK/skills/legacy/SKILL.md"; tE=$("$DA" skill seal legacy | tok); "$DA" skill seal legacy --plan "$tE" --approved yes >/dev/null 2>&1
out=$(X -- update skill legacy --set-origin "$URL" --ref main --path skills/legacy 2>&1)
grep -q "^comparison: differs: the library copy is a local fork of that tree in SKILL.md" <<<"$out" && ok "--set-origin on a copy that differs records it as a local fork, with the files" || no "set-origin differs: $out"

# --- 7b. a record restored from an archive (qargi import marks its origin restored): refused and contacted by nothing until --set-origin
URL3=https://forge.example/acme/restored.git
mkdir -p "$PK/skills/kept"; cp "$SRC/skills/legacy/SKILL.md" "$PK/skills/kept/"
jq -n --arg u "$URL3" --arg c "$C4" '{kind: "skill", compatible_providers: ["any"], stored: "2026-01-01T00:00:00Z",
  origin: {type: "git", url: $u, ref: "main", ref_kind: "branch", commit: $c, path: "skills/legacy", restored: true}}' > "$PK/skills/kept/.pack.json"
jq --arg h "$(phash "$PK/skills/kept")" '.sha256 = $h' "$PK/skills/kept/.pack.json" > "$T/r" && cp "$T/r" "$PK/skills/kept/.pack.json"
: > "$T/calls"; out=$(X --calls "$T/calls" -- update skill kept 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[origin-unconfirmed\] skill update: the origin of pack kept is restored' <<<"$out" && [ ! -s "$T/calls" ]; } \
  && ok "an update of a restored origin is refused (origin-unconfirmed, restored) and contacts nothing" || no "restored update (rc=$rc): $out"
out=$("$DA" packs outdated 2>&1)
grep -q "^restored skill kept: restored from an archive, not contacted until confirmed: qargi skill update kept --set-origin URL --ref REF (the archive's origin, a hint only: $URL3)$" <<<"$out" \
  && ok "outdated calls it restored offline, with the archive's origin as a hint" || no "restored outdated: $out"
python3 -I "$ROOT/lib/packs_txn.py" outdated --json --packs "$PK" --state "$S" > "$T/odr.json"
{ jq -e '.packs[] | select(.name == "kept") | .state == "restored"' "$T/odr.json" >/dev/null \
  && python3 -I "$ROOT/lib/jsonkind.py" validate qargi-packs-outdated "$T/odr.json" >/dev/null 2>&1; } \
  && ok "outdated --json names the restored state, one of the kind's states" || no "restored outdated json: $(head -c 400 "$T/odr.json")"
: > "$T/calls"; out=$(X --calls "$T/calls" -- outdated --online 2>&1)
{ grep -q "^restored skill kept: " <<<"$out" && ! grep -qF "$URL3" "$T/calls"; } && ok "outdated --online asks no request of a restored origin" || no "restored online: $out / $(cat "$T/calls")"
out=$(X -- update skill kept --set-origin "$URL" --ref main --path skills/legacy 2>&1); tR=$(tok <<<"$out")
{ grep -q "^was: restored$" <<<"$out" && [ -n "$tR" ]; } && ok "--set-origin plans a confirmed origin for a restored one" || no "restored set-origin plan: $out"
X -- update skill kept --set-origin "$URL" --ref main --path skills/legacy --plan "$tR" --approved yes >/dev/null 2>&1
{ [ "$(rec kept .origin.restored)" = null ] && [ "$(rec kept .origin.type)" = git ] && [ "$(rec kept .origin.url)" = "$URL" ] \
  && ! "$DA" packs outdated 2>&1 | grep -q "^restored skill kept"; } && ok "the confirmed origin is no longer restored" || no "restored after set-origin: $(cat "$PK/skills/kept/.pack.json")"
rm -rf "$PK/skills/kept"

# --- 8. packs outdated: online only with --online, audited
: > "$T/calls"; X --calls "$T/calls" -- outdated >/dev/null 2>&1; [ ! -s "$T/calls" ] && ok "outdated without --online contacts no origin" || no "offline outdated reached the origin"
mkskill skills/demo demo "body, fifth version"; C5=$(push five)
out=$(X -- outdated --online 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^behind skill demo: $C4 -> $C5" <<<"$out" && tail -1 "$S/audit.log" | jq -e '.verb == "packs-outdated"' >/dev/null; } && ok "outdated --online reports a pack behind its origin (exit 1) and is audited" || no "outdated online (rc=$rc): $out"
out=$("$DA" packs outdated 2>&1); { grep -q "^origin check: last online run " <<<"$out" && grep -q "^behind skill demo: .* (checked [0-9]* seconds ago)$" <<<"$out"; } && ok "offline, outdated shows the last result with its age" || no "outdated offline: $out"
"$DA" packs outdated --json 2>/dev/null | jq -e . >/dev/null 2>&1 || python3 -I "$ROOT/lib/packs_txn.py" outdated --json --packs "$PK" --state "$S" > "$T/od.json"
python3 -I "$ROOT/lib/packs_txn.py" outdated --json --packs "$PK" --state "$S" > "$T/od.json"; python3 -I "$ROOT/lib/jsonkind.py" validate qargi-packs-outdated "$T/od.json" >/dev/null 2>&1 \
  && ok "outdated --json is a qargi-packs-outdated document" || no "outdated json: $(head -c 400 "$T/od.json")"
tU5=$(X -- update skill demo --replace-local 2>/dev/null | tok); X -- update skill demo --replace-local --plan "$tU5" --approved go >/dev/null 2>&1 || no "setup: update to C5"

# --- 9. the transaction: a kill at each point leaves a consistent pair, completed once by the next locked verb, for a skill and a tool
kill_seal() { # KIND NAME POINT [--no-exchange]: plan a seal with another declaration (and, for a tool, an edit of its file), then apply it through
  # the driver, killed at POINT
  local k=$1 n=$2 p=$3 c t; shift 3
  [ "$k" = skill ] || { jq --arg p "$p" '.note = $p' "$PK/tools/$n.json" > "$T/tool.tmp" && cp "$T/tool.tmp" "$PK/tools/$n.json"; }
  if [ "$(jq -r '.compatible_providers | join(",")' "$(if [ "$k" = skill ]; then echo "$PK/skills/$n/.pack.json"; else echo "$PK/tools/$n.pack.json"; fi)")" = any ]; then c=claude; else c=any; fi
  t=$("$DA" "$k" seal "$n" --compatible "$c" | tok)
  X --kill "$p" "$@" -- seal "$k" "$n" --compat "[\"$c\"]" --plan "$t" --approved "go" >/dev/null 2>&1; KRC=$?; KC=$c
}
tI=$(X -- import tool "$URL" --compat '["any"]' --ref main --path tools/issues.json | tok); X -- import tool "$URL" --compat '["any"]' --ref main --path tools/issues.json --plan "$tI" --approved go >/dev/null 2>&1
[ "$(trec issues .origin.path)" = tools/issues.json ] && pcheck tool issues >/dev/null && ok "a tool imports from its git origin as one file and a record" || no "tool import: $(cat "$PK/tools/issues.pack.json" 2>&1)"
for k in skill tool; do
  n=demo; [ $k = tool ] && n=issues
  for p in staged between published; do
    xo=(); [ "$k:$p" != skill:between ] || xo=(--no-exchange)
    kill_seal $k $n $p ${xo[@]+"${xo[@]}"}; id=$(intent)
    { [ "$KRC" = 137 ] && [ -n "$id" ]; } || { no "$k killed at $p: rc=$KRC intent=[$id]"; continue; }
    case $k:$p in
      skill:staged) pcheck skill demo >/dev/null && ok "skill killed before publication: a reader still sees the approved pair" || no "skill staged reader";;
      skill:between) pcheck skill demo >/dev/null 2>&1 && no "skill between the two renames read as sound" || ok "skill killed between the two renames (no exchange): a reader finds no pack, nothing false";;
      tool:between) out=$(pcheck tool issues 2>&1) && no "tool between the renames read as sound" || { grep -q "content changed since it was approved" <<<"$out" && ok "tool killed between the two renames (new content, old record): a reader sees drift and fails closed"; };;
      *:published) pcheck $k $n >/dev/null && [ "$(audits "$id")" = 0 ] && ok "$k killed after publication: the new pair is in place and the audit line is still pending" || no "$k published reader";;
      tool:staged) [ -f "$PK/.txn/$id/issues.json" ] && [ -f "$PK/.txn/$id/issues.pack.json" ] && [ "$(trec issues .txn)" != "$id" ] \
                     && ok "tool killed before publication: the staged pair is complete and the library pair is the old one" || no "tool staged pair";;
    esac
    out=$("$DA" $k seal $n 2>&1)   # a locked verb: it completes the transaction first
    { grep -q "completed the unfinished $k-seal of $k $n (transaction $id)" <<<"$out" && [ -z "$(intent)" ] && [ -z "$(find "$PK/.txn" -mindepth 1 -maxdepth 1 -type d)" ] \
      && pcheck $k $n >/dev/null && [ "$(audits "$id")" = 1 ] \
      && [ "$(jq -r '.compatible_providers | join(",")' "$(if [ $k = skill ]; then echo "$PK/skills/$n/.pack.json"; else echo "$PK/tools/$n.pack.json"; fi)")" = "$KC" ]; } \
      && ok "$k killed at $p: the next locked verb completes it, the pair matches and the audit line is written once" || no "$k recovery after $p: $out $(intent) audits=$(audits "$id")"
  done
done
# a kill before the intent is written leaves staging nobody owns: removed, nothing published
mkdir -m 700 "$PK/.txn/0123456789abcdef"; mkdir "$PK/.txn/0123456789abcdef/demo"; echo x > "$PK/.txn/0123456789abcdef/demo/SKILL.md"; h=$(rec demo .sha256)
"$DA" skill seal demo >/dev/null 2>&1; { [ ! -e "$PK/.txn/0123456789abcdef" ] && [ "$(rec demo .sha256)" = "$h" ]; } && ok "staging without an intent is removed and nothing of it is published" || no "orphan staging"
# a transaction whose library copy moved under it is rolled back, not forced
kill_seal skill demo staged; id=$(intent); h=$(rec demo .sha256)
jq '.sha256 = "0000000000000000"' "$PK/skills/demo/.pack.json" > "$T/r" && cp "$T/r" "$PK/skills/demo/.pack.json"
out=$("$DA" skill seal demo 2>&1); { grep -q "rolled back the unfinished skill-seal of skill demo (transaction $id)" <<<"$out" && [ "$(audits "$id")" = 0 ] && [ -z "$(intent)" ]; } \
  && ok "a transaction whose library copy changed after its plan is rolled back, with no audit line" || no "rollback: $out"
jq --arg h "$h" '.sha256 = $h' "$PK/skills/demo/.pack.json" > "$T/r" && cp "$T/r" "$PK/skills/demo/.pack.json"

# --- 10. a competing update and seal: the lock serializes them and the second is stale
# The seal must change the approval (a different --compatible list than the current one), or whichever takes the lock second would find nothing
# changed and apply too: the outcome would depend on which process wins the lock. With a changed approval and a changed library copy, exactly one
# of the two is stale in either order.
cc=$(rec demo '.compatible_providers | join(",")'); c1=claude; [ "$cc" != claude ] || c1=any
mkskill skills/demo demo "body, sixth version"; push six >/dev/null
tUp=$(X -- update skill demo --replace-local | tok); tSe=$("$DA" skill seal demo --compatible "$c1" | tok)
X -- update skill demo --replace-local --plan "$tUp" --approved go > "$T/u.out" 2>&1 & pu=$!
"$DA" skill seal demo --compatible "$c1" --plan "$tSe" --approved go > "$T/s.out" 2>&1 & ps=$!
wait $pu; ru=$?; wait $ps; rs=$?
{ [ $((ru + rs)) = 1 ] && grep -q '\[plan-stale\]' "$T/u.out" "$T/s.out" && pcheck skill demo >/dev/null && [ -z "$(intent)" ]; } \
  && ok "a competing update and seal: one applies, the other is stale, and the pair is consistent" || no "competing (update $ru, seal $rs): $(cat "$T/u.out" "$T/s.out")"
# the order the race may take either way, made explicit: the seal first (the update then finds the approval changed), then the update first
cc=$(rec demo '.compatible_providers | join(",")'); c1=claude; [ "$cc" != claude ] || c1=any
mkskill skills/demo demo "body, sixth and a half version"; push sixh >/dev/null
tUp=$(X -- update skill demo --replace-local | tok); tSe=$("$DA" skill seal demo --compatible "$c1" | tok)
"$DA" skill seal demo --compatible "$c1" --plan "$tSe" --approved go > "$T/s.out" 2>&1; rs=$?
X -- update skill demo --replace-local --plan "$tUp" --approved go > "$T/u.out" 2>&1; ru=$?
{ [ $rs = 0 ] && [ $ru = 1 ] && grep -q '\[plan-stale\]' "$T/u.out" && [ "$(rec demo '.compatible_providers | join(",")')" = "$c1" ] && pcheck skill demo >/dev/null; } \
  && ok "the seal first: it applies and the update planned before it is stale" || no "seal first (seal $rs, update $ru): $(cat "$T/s.out" "$T/u.out")"
cc=$(rec demo '.compatible_providers | join(",")'); c1=claude; [ "$cc" != claude ] || c1=any
mkskill skills/demo demo "body, sixth and three quarters version"; push sixq >/dev/null
tUp=$(X -- update skill demo --replace-local | tok); tSe=$("$DA" skill seal demo --compatible "$c1" | tok)
X -- update skill demo --replace-local --plan "$tUp" --approved go > "$T/u.out" 2>&1; ru=$?
"$DA" skill seal demo --compatible "$c1" --plan "$tSe" --approved go > "$T/s.out" 2>&1; rs=$?
{ [ $ru = 0 ] && [ $rs = 1 ] && grep -q '\[plan-stale\]' "$T/s.out" && pcheck skill demo >/dev/null; } \
  && ok "the update first: it applies and the seal planned before it is stale" || no "update first (update $ru, seal $rs): $(cat "$T/u.out" "$T/s.out")"
mkskill skills/demo demo "body, seventh version"; C7=$(push seven)
tUp=$(X -- update skill demo --replace-local | tok); tSe=$("$DA" skill seal demo --compatible any | tok)
X --kill staged -- update skill demo --replace-local --plan "$tUp" --approved go >/dev/null 2>&1; id=$(intent)
out=$("$DA" skill seal demo --compatible any --plan "$tSe" --approved go 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "completed the unfinished skill-update of skill demo (transaction $id)" <<<"$out" && grep -q '\[plan-stale\]' <<<"$out" && [ "$(rec demo .origin.commit)" = "$C7" ] \
  && pcheck skill demo >/dev/null && [ "$(audits "$id")" = 1 ]; } && ok "a seal after an update killed before publication completes the update first, then is stale" || no "killed update then seal (rc=$rc): $out"

# --- 11. a member's run: refused natively before any plan, fetch or change
plans() { find "$S/plans" -name '*.json' 2>/dev/null | wc -l; }
before=$(plans); lib0=$(find "$PK" -type f -newer "$T/repos.json" | sort | xargs -r sha256sum | sha256sum)
mkdir -p "$T/run/ability" "$T/run/sub"; rmdir "$T/run/ability"; : > "$T/run/ability"; : > "$T/run/refs.before"
for cmd in "skill import $T/hostile --compatible any" "skill seal demo" "skill update demo" "skill new fresh --compatible any" "skill link demo --scope user" \
           "skill remove legacy" "tool import $SRC/tools/issues.json --compatible any" "packs seed" "packs outdated --online"; do
  # shellcheck disable=SC2086  # the words of the command
  out=$(QARGI_MEMBER_RUN=1 "$DA" $cmd 2>&1); rc=$?
  # shellcheck disable=SC2086
  out2=$(cd "$T/run/sub" && "$DA" $cmd 2>&1); rc2=$?
  { [ $rc = 2 ] && [ $rc2 = 2 ] && grep -q '\[member-lead-verb\]' <<<"$out" && grep -q '\[member-lead-verb\]' <<<"$out2" && ! grep -q 'plan token\|== review' <<<"$out$out2"; } \
    && ok "a member's run is refused before any plan: qargi ${cmd%% $T*}" || no "member $cmd: $rc $rc2 $out $out2"
done
: > "$T/calls"; out=$(QARGI_MEMBER_RUN=1 X --calls "$T/calls" -- update skill demo 2>&1); { [ ! -s "$T/calls" ] && grep -q '\[member-lead-verb\]' <<<"$out"; } && ok "lib/packs_txn.py refuses a member on its own too, before any fetch" || no "txn member: $out"
{ [ "$(plans)" = "$before" ] && [ "$lib0" = "$(find "$PK" -type f -newer "$T/repos.json" | sort | xargs -r sha256sum | sha256sum)" ]; } && ok "the refusals stored no plan and changed nothing in the library" || no "a member refusal left something"
out=$(QARGI_MEMBER_RUN=1 "$DA" packs outdated 2>&1); { grep -q "^origin check: " <<<"$out" && ! grep -q 'member-lead-verb' <<<"$out"; } && ok "outdated offline is open to a member (it reads only)" || no "offline outdated refused to a member: $out"

# --- 12. packs check PROJECT: the inventory of the checkout, and the archive of unmanaged files with a plan, its token and the owner's words
R=$T/repo; git init -q -b main "$R"; echo x > "$R/README.md"; git -C "$R" add -A; git -C "$R" commit -q -m one
mkdir -p "$R/.claude/skills/stray"; printf -- '---\nname: stray\ndescription: Use when testing.\n---\n' > "$R/.claude/skills/stray/SKILL.md"
jq -n --arg r "$R" '{schema:1,project:"inv",repo:{url:"https://github.com/example/x",path:$r,long_lived:["main"]},
  roles:{build:{base:"main",push:{mode:"none"},model:"m",effort:"high",apt:[],skills:[]}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},
  memory:{memory_store:"",reference_store:""},budget_cents:5}' > "$T/c/projects/inv.json"
out=$("$DA" packs check inv 2>&1); rc=$?
{ [ $rc = 0 ] && grep -q "^places the runtimes read in the checkout $R:" <<<"$out" && grep -q "unmanaged.*\.claude/skills/stray" <<<"$out"; } && ok "packs check PROJECT prints the inventory section, unmanaged files report-only" || no "inventory (rc=$rc): $out"
out=$("$DA" packs check inv --archive-unmanaged 2>&1); ta=$(tok <<<"$out")
{ [ -n "$ta" ] && grep -q "move  .claude/skills/stray" <<<"$out" && [ -d "$R/.claude/skills/stray" ]; } && ok "--archive-unmanaged plans the move with a token and moves nothing" || no "archive plan: $out"
"$DA" packs check inv --archive-unmanaged --plan 000000000000 --approved yes >/dev/null 2>&1 && no "the archive took a wrong token" || ok "the archive needs the plan's token"
out=$("$DA" packs check inv --archive-unmanaged --plan "$ta" --approved "move them" 2>&1); rc=$?
{ [ $rc = 0 ] && [ ! -e "$R/.claude/skills/stray" ] && [ -f "$(find "$S/backups/checkout/inv" -path '*files/.claude/skills/stray/SKILL.md' | head -1)" ] \
  && tail -1 "$S/audit.log" | jq -e --arg t "$ta" '.verb == "packs-archive-unmanaged" and (.detail | contains($t)) and .approved == "move them"' >/dev/null; } \
  && ok "with the token and the owner's words the unmanaged path is moved to the backups, audited" || no "archive apply (rc=$rc): $out"

# --- 13. delivery needs a present approval: the cloud render and packs load refuse a pack with none, and deliver the approved bytes
jq -n '{schema:1,project:"dl",repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},
  roles:{build:{base:"main",push:{mode:"none"},model:"m",effort:"high",apt:[],skills:[]}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},
  memory:{memory_store:"",reference_store:""},budget_cents:5}' > "$T/c/projects/dl.json"
"$DA" skill link demo --scope project --project dl >/dev/null 2>&1 || no "setup: link demo"
"$DA" packs render dl build "$T/r1" >/dev/null 2>&1 && cmp -s "$T/r1/skills/demo/SKILL.md" "$PK/skills/demo/SKILL.md" && [ -x "$T/r1/skills/demo/scripts/run.sh" ] \
  && ok "the cloud render delivers the approved bytes and modes" || no "render of an approved pack"
# Simulate a pack approved before the nested-file check. Its matching hash must not authorize a cloud snapshot.
cp "$PK/skills/demo/SKILL.md" "$PK/skills/demo/scripts/Skill.MD"
nested_hash=$(phash "$PK/skills/demo")
jq --arg h "$nested_hash" '.sha256 = $h' "$PK/skills/demo/.pack.json" > "$T/r" && cp "$T/r" "$PK/skills/demo/.pack.json"
out=$("$DA" packs render dl build "$T/nested" 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -Fq 'refused [skill-md-nested] packs render: skill pack demo holds a SKILL.md below its top folder: scripts/Skill.MD' <<<"$out" \
  && [ ! -e "$T/nested/skills/demo" ] && [ ! -e "$S/packs/verified/skill-demo-$nested_hash" ]; } \
  && ok "cloud render publishes no snapshot containing a nested skill" || no "nested render (rc=$rc): $out"
out=$("$DA" packs load demo --project dl --role build 2>&1); rc=$?
{ [ "$rc" = 1 ] && grep -Fq 'refused [skill-md-nested] packs load:' <<<"$out" && [ ! -e "$S/packs/verified/skill-demo-$nested_hash" ]; } \
  && ok "packs load refuses the same nested skill" || no "nested load (rc=$rc): $out"
rm "$PK/skills/demo/scripts/Skill.MD"
jq 'del(.sha256)' "$PK/skills/demo/.pack.json" > "$T/r" && cp "$T/r" "$PK/skills/demo/.pack.json"
out=$("$DA" packs render dl build "$T/r2" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[library-unapproved\]' <<<"$out" && [ ! -e "$T/r2/skills/demo" ]; } && ok "the cloud render refuses a pack with no approval" || no "render without approval (rc=$rc): $out"
out=$("$DA" packs load demo --project dl --role build 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[library-unapproved\]' <<<"$out" && ! grep -q '^== skill demo' <<<"$out"; } && ok "packs load refuses a pack with no approval" || no "load without approval (rc=$rc): $out"
out=$("$DA" skill link demo --scope user 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[library-unapproved\]' <<<"$out"; } && ok "link refuses a pack with no approval" || no "link without approval (rc=$rc): $out"

# --- 14. the journal, the locks and the owner's words are checked, not trusted
tD=$("$DA" skill seal demo | tok); "$DA" skill seal demo --plan "$tD" --approved yes >/dev/null 2>&1 || no "setup: seal demo again"
# whitespace is no words: the apply is refused and nothing changes
h=$(rec demo .sha256); c0=$(rec demo '.compatible_providers | join(",")'); c1=claude; [ "$c0" != claude ] || c1=any
tW=$("$DA" skill seal demo --compatible "$c1" | tok)
out=$("$DA" skill seal demo --compatible "$c1" --plan "$tW" --approved "   " 2>&1); rc=$?
{ [ $rc = 2 ] && [ "$(rec demo .sha256)" = "$h" ] && [ "$(rec demo '.compatible_providers | join(",")')" = "$c0" ]; } && ok "--approved with only blanks is no owner's words: refused, nothing sealed" || no "blank approval (rc=$rc): $out"
out=$(X -- seal skill demo --compat "[\"$c1\"]" --plan "$tW" --approved "  " 2>&1); rc=$?
{ [ $rc = 2 ] && [ "$(rec demo '.compatible_providers | join(",")')" = "$c0" ]; } && ok "lib/packs_txn.py refuses blank words on its own too" || no "blank approval in packs_txn (rc=$rc): $out"
# a journal directory others may write is refused, not made private and trusted
chmod 755 "$PK/.txn"; out=$("$DA" skill seal demo 2>&1); rc=$?
{ [ $rc != 0 ] && [ "$(stat -c %a "$PK/.txn")" = 755 ] && ! grep -q '^plan token' <<<"$out"; } && ok "a journal directory of mode 755 is refused and left as it is" || no "permissive journal (rc=$rc, mode $(stat -c %a "$PK/.txn")): $out"
chmod 700 "$PK/.txn"
# a linked entry in the journal is refused, not followed or set aside
ln -s "$T/nowhere.json" "$PK/.txn/0123456789abcdef.json"; out=$("$DA" skill seal demo 2>&1); rc=$?
{ [ $rc != 0 ] && [ -L "$PK/.txn/0123456789abcdef.json" ] && [ ! -e "$PK/.txn/0123456789abcdef.bad" ] && ! grep -q '^plan token' <<<"$out"; } \
  && ok "a symbolic link in the journal is refused and left for the owner" || no "linked journal entry (rc=$rc): $out"
rm -f "$PK/.txn/0123456789abcdef.json"
# recovery publishes a staged generation only when it is the one its intent names
kill_seal skill demo staged; id=$(intent); h=$(rec demo .sha256)
echo "added after the approval" >> "$PK/.txn/$id/demo/SKILL.md"
out=$("$DA" skill seal demo 2>&1)
{ grep -q "rolled back the unfinished skill-seal of skill demo (transaction $id)" <<<"$out" && [ "$(rec demo .sha256)" = "$h" ] && ! grep -q "added after the approval" "$PK/skills/demo/SKILL.md" \
  && [ "$(audits "$id")" = 0 ]; } && ok "a staged generation changed after its intent was written is rolled back, not published" || no "tampered staging: $out"
# a lock name with a second link is refused and its other name is not truncated
echo keep > "$T/victim"; rm -f "$PK/.lock"; ln "$T/victim" "$PK/.lock"
"$DA" skill seal demo >/dev/null 2>&1 && no "the library lock with a second name was used" || ok "lib/packs_txn.py refuses a library lock with a second name"
"$DA" skill unlink demo --scope project --project dl >/dev/null 2>&1 && no "the shell used the library lock with a second name" || ok "lib/packs.sh refuses a library lock with a second name"
[ "$(cat "$T/victim")" = keep ] && ok "and the other name of the lock keeps its content" || no "the lock's other name was changed"
rm -f "$PK/.lock"
echo keep > "$T/victim2"; mkdir -p "$S/render"; rm -f "$S/render/.inv.lock"; ln "$T/victim2" "$S/render/.inv.lock"
out=$("$DA" packs check inv 2>&1); rc=$?
{ [ $rc != 0 ] && [ "$(cat "$T/victim2")" = keep ]; } && ok "packs check refuses a render lock with a second name and truncates nothing" || no "render lock (rc=$rc, victim: $(cat "$T/victim2")): $out"
rm -f "$S/render/.inv.lock"
# a tool update stopped between its two renames is completed by a retry of the same update
jq '.description = "second"' "$SRC/tools/issues.json" > "$T/i.json" && cp "$T/i.json" "$SRC/tools/issues.json"; CT=$(push tool-two)
tT=$(X -- update tool issues --replace-local | tok)
X --kill between -- update tool issues --replace-local --plan "$tT" --approved go >/dev/null 2>&1; id=$(intent)
out=$(X -- update tool issues --replace-local 2>&1); rc=$?
{ [ -n "$id" ] && grep -q "completed the unfinished tool-update of tool issues (transaction $id)" <<<"$out" && grep -q "nothing to update" <<<"$out" \
  && [ "$(trec issues .origin.commit)" = "$CT" ] && pcheck tool issues >/dev/null && [ "$(audits "$id")" = 1 ]; } \
  && ok "a retried update completes the update stopped between its renames before it looks at the library" || no "retried update (rc=$rc): $out"
# a tool's file is stored with a fixed mode: an executable bit of the source is not carried in under the approval
printf '%s\n' '{"name":"modetool","url":"https://mcp.example.net/m","tools":{"read_x":"always_ask"}}' > "$T/modetool.json"; chmod 755 "$T/modetool.json"
tM=$("$DA" tool import "$T/modetool.json" --compatible any | tok); "$DA" tool import "$T/modetool.json" --compatible any --plan "$tM" --approved go >/dev/null 2>&1
[ "$(stat -c %a "$PK/tools/modetool.json")" = 644 ] && ok "a tool file is stored mode 644 whatever the source's mode" || no "tool mode: $(stat -c %a "$PK/tools/modetool.json" 2>&1)"

# --- 15. an update applies against one old generation; listing evidence and research describe this candidate
# the research report must describe what was acquired: a report of another repository is refused before any plan
RX=$(python3 -I -c 'import json, os, sys
sys.path.insert(0, sys.argv[1]); import research as R
doc = {"schema": 1, "kind": R.KIND, "identity": {"source": "test", "entry": "demo", "repository": "https://forge.example/other/repo.git"}, "flags": []}
doc["digest"] = R.digest_of(doc)
p = os.path.join(sys.argv[2], "research", "reports", doc["digest"] + ".json"); open(p, "w").write(json.dumps(doc)); os.chmod(p, 0o600); print(doc["digest"])' "$ROOT/lib" "$S")
out=$(X -- import tool "$URL" --compat '["any"]' --ref main --path tools/issues.json --name issues3 --research "$RX" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '\[research-entry-mismatch\]' <<<"$out" && grep -q 'differs: repository' <<<"$out" && ! grep -q '^plan token' <<<"$out"; } \
  && ok "a research report of another repository is refused before any plan" || no "research mismatch (rc=$rc): $out"
# mkrep IDENTITY: a stored research report of that identity (JSON); its digest on standard output
mkrep() { python3 -I -c 'import json, os, sys
sys.path.insert(0, sys.argv[1]); import research as R
doc = {"schema": 1, "kind": R.KIND, "identity": json.loads(sys.argv[3]), "flags": []}; doc["digest"] = R.digest_of(doc)
p = os.path.join(sys.argv[2], "research", "reports", doc["digest"] + ".json"); open(p, "w").write(json.dumps(doc)); os.chmod(p, 0o600); print(doc["digest"])' "$ROOT/lib" "$S" "$1"; }
# a report keeps only the origin of a registry entry's remote URL: an endpoint with a path on that server is the server it names (the path is
# shown, not compared); an endpoint on another host, scheme or port is not. A report that names no entry keeps this server rule
RW=$(mkrep '{"source": "mcp-registry", "remote_url": "https://mcp.example.net"}')
printf '%s\n' '{"name":"weather","url":"https://MCP.example.net:443/weather/v1","tools":{"forecast":"always_ask"}}' > "$T/weather.json"
out=$(X -- import tool "$T/weather.json" --compat '["any"]' --research "$RW" 2>&1); rc=$?
{ [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q "^research report ${RW:0:16}: entry ? of mcp-registry" <<<"$out" \
  && grep -q "the endpoint's path /weather/v1 is not compared, it is yours to review" <<<"$out"; } \
  && ok "a report of the entry describes an endpoint with a path on the server it names: planned, the path shown" || no "path endpoint (rc=$rc): $out"
for other in https://mcp.example.org/weather/v1 http://mcp.example.net/weather/v1 https://mcp.example.net:8443/weather/v1 https://user@mcp.example.net/weather/v1; do
  jq --arg u "$other" '.url = $u' "$T/weather.json" > "$T/weather2.json"
  out=$(X -- import tool "$T/weather2.json" --compat '["any"]' --research "$RW" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q '\[research-entry-mismatch\]' <<<"$out" && grep -q 'differs: remote-url' <<<"$out" && [ -z "$(tok <<<"$out")" ]; } \
    && ok "an endpoint of another server ($other) is not the report's entry: refused before any plan" || no "other server $other (rc=$rc): $out"
done
# a report that names an entry is not held to a tool by its server alone: two entries of one server look alike, and a tool imported without
# --registry-entry has no entry id, recorded or given, to compare with (the gate of --registry-entry binds one)
for e in io.example/weather io.example/weather-two; do
  RN=$(mkrep "$(jq -nc --arg e "$e" '{source: "mcp-registry", entry: $e, remote_url: "https://mcp.example.net"}')")
  out=$(X -- import tool "$T/weather.json" --compat '["any"]' --research "$RN" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q '\[research-entry-mismatch\]' <<<"$out" && grep -q 'differs: entry)' <<<"$out" && [ -z "$(tok <<<"$out")" ] && [ ! -e "$PK/tools/weather.json" ]; } \
    && ok "a report of the entry $e on the tool's server is refused for a tool imported without --registry-entry (moved: entry)" || no "named entry $e (rc=$rc): $out"
done
# every entry of a skills index shares its repository: the report's entry must be the skill imported (its path in the index), not only its repository
mkskill skills/idx idx; mkdir -p "$SRC/alt/idx"; cp "$SRC/skills/idx/SKILL.md" "$SRC/alt/idx/SKILL.md"; push idx >/dev/null
RS1=$(mkrep "$(jq -nc --arg r "$URL" '{source: "anthropic-skills", entry: "idx", repository: $r}')")
RS2=$(mkrep "$(jq -nc --arg r "$URL" '{source: "anthropic-skills", entry: "pdf", repository: $r}')")
RS3=$(mkrep "$(jq -nc --arg r "$URL" '{source: "test", entry: "other", repository: $r}')")
out=$(X -- import skill "$URL" --compat '["any"]' --ref main --path skills/idx --research "$RS1" 2>&1); rc=$?
{ [ $rc = 0 ] && [ -n "$(tok <<<"$out")" ] && grep -q "^research report ${RS1:0:16}: entry idx of anthropic-skills" <<<"$out"; } \
  && ok "a skills index report of the entry at the path imported is accepted" || no "index entry (rc=$rc): $out"
for c in "$RS2 skills/idx" "$RS1 alt/idx" "$RS3 skills/idx"; do
  read -r rep sub <<<"$c"
  out=$(X -- import skill "$URL" --compat '["any"]' --ref main --path "$sub" --research "$rep" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q '\[research-entry-mismatch\]' <<<"$out" && grep -q 'differs: entry' <<<"$out" && [ -z "$(tok <<<"$out")" ]; } \
    && ok "a report of another entry of the same repository is refused (report ${rep:0:8}, path $sub)" || no "skill entry ($c, rc=$rc): $out"
done
# the old generation and its origin are taken under the lock and must be the same after the fetch: a set-origin applied meanwhile makes it stale
mkskill skills/demo demo "body, eighth version"; push eight >/dev/null
X -- update skill demo --replace-local --research "$RD" > "$T/u8" 2>&1; tU=$(tok < "$T/u8")
grep -q "^research report ${RD:0:16}: entry demo of test; flags: young" "$T/u8" && ok "a matching research report shows its signals before the review" || no "research signals: $(head -5 "$T/u8")"
out=$(X -- update skill demo --replace-local --online 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q -- '--online goes with the update of a tool whose origin is a registry entry' <<<"$out" && [ -z "$(tok <<<"$out")" ]; } \
  && ok "--online is refused for the update of a git origin (exit 2), which is fetched without it" || no "git update --online (rc=$rc): $out"
tO=$(X -- update skill demo --set-origin "$URL2" --ref main --path skills/demo | tok)
setcmd=$(printf '%q ' python3 -I "$T/driver.py" "$ROOT/lib" "$T/repos.json" -- update skill demo --set-origin "$URL2" --ref main --path skills/demo \
  --plan "$tO" --approved go --packs "$PK" --state "$S" --conf "$T/c")
c8=$(rec demo .origin.commit)
out=$(X --at acquired --run "$setcmd >/dev/null 2>&1" -- update skill demo --replace-local --research "$RD" --plan "$tU" --approved go 2>&1); rc=$?
{ [ -n "$tU" ] && [ -n "$tO" ] && [ $rc = 1 ] && grep -q '\[plan-stale\]' <<<"$out" && grep -q 'old-origin' <<<"$out" && [ "$(rec demo .origin.url)" = "$URL2" ] \
  && [ "$(rec demo .origin.commit)" != "" ] && [ "$c8" != "" ]; } \
  && ok "an origin set while the update fetched makes the update stale (moved: old-origin), and the new origin stays" || no "origin moved during update (rc=$rc): $out"
# a listing is evidence about the server it was taken from: a new endpoint drops it, and an unattended tool needs a new one
printf '%s\n' '{"name":"lister","url":"https://mcp.example.net/a","tools":{"list_x":"always_allow"}}' > "$SRC/tools/lister.json"; push lister >/dev/null
printf '%s\n' '{"tools":[{"name":"list_x","annotations":{"readOnlyHint":true}}]}' > "$T/lister-list.json"
tL=$(X -- import tool "$URL" --compat '["any"]' --ref main --path tools/lister.json --tool-list-file "$T/lister-list.json" | tok)
X -- import tool "$URL" --compat '["any"]' --ref main --path tools/lister.json --tool-list-file "$T/lister-list.json" --plan "$tL" --approved go >/dev/null 2>&1
[ "$(trec lister .tool_list_endpoint)" = https://mcp.example.net/a ] && ok "the record keeps the endpoint its listing was taken for" || no "listing endpoint: $(cat "$PK/tools/lister.pack.json" 2>&1)"
jq '.url = "https://mcp.example.net/b"' "$SRC/tools/lister.json" > "$T/l.json" && cp "$T/l.json" "$SRC/tools/lister.json"; push lister-b >/dev/null
out=$(X -- update tool lister 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^tool listing: dropped: it was recorded for the endpoint https://mcp.example.net/a' <<<"$out" && grep -q 'tool-unlisted-unattended' <<<"$out" \
  && ! grep -q '^plan token' <<<"$out"; } && ok "an update that moves the endpoint drops the old listing: the unattended tool is refused" || no "endpoint update (rc=$rc): $out"
out=$(X -- update tool lister --tool-list-file "$T/lister-list.json" 2>&1)
[ -n "$(tok <<<"$out")" ] && ok "with a listing given for the new endpoint the update plans" || no "update with a fresh listing: $out"
jq '.url = "https://mcp.example.net/c"' "$PK/tools/lister.json" > "$T/l.json" && cp "$T/l.json" "$PK/tools/lister.json"
out=$("$DA" tool seal lister 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q '^tool listing: dropped' <<<"$out" && grep -q 'tool-unlisted-unattended' <<<"$out"; } && ok "a seal after an endpoint edit drops the listing too" || no "endpoint seal (rc=$rc): $out"
# a review copy kept for a long diff is shown only while it is what the plan stages
seq 1 600 > "$SRC/skills/demo/long2.txt"; push long2 >/dev/null
out=$(X -- update skill demo --replace-local 2>&1); tK=$(tok <<<"$out"); kept=$S/packs/staged/$tK/demo
if [ -f "$kept/long2.txt" ]; then
  echo forged > "$kept/long2.txt"; X -- update skill demo --replace-local >/dev/null 2>&1
  cmp -s "$kept/long2.txt" "$SRC/skills/demo/long2.txt" && ok "a kept review copy changed since is made again from the staged tree" || no "the forged review copy was shown again"
else no "setup: no kept review copy ($out)"; fi

# --- 16. what members may not reach, and what a load points at
tD=$("$DA" skill seal demo | tok); "$DA" skill seal demo --plan "$tD" --approved yes >/dev/null 2>&1
grep -q '"pack":"skill:demo","scope":"project","project":"dl"' "$PK/links.json" || "$DA" skill link demo --scope project --project dl >/dev/null 2>&1
# packs render removes its output directory: a member's run is refused before that
mkdir -p "$T/victim-out"; echo keep > "$T/victim-out/file"
out=$(QARGI_MEMBER_RUN=1 "$DA" packs render dl build "$T/victim-out" 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q '\[member-lead-verb\]' <<<"$out" && [ "$(cat "$T/victim-out/file" 2>/dev/null)" = keep ]; } && ok "packs render refuses a member's run before it removes anything" || no "member render (rc=$rc): $out"
# lib/packs_txn.py snapshot refuses a member when it is run directly, before anything is read or made
out=$(QARGI_MEMBER_RUN=1 python3 -I "$ROOT/lib/packs_txn.py" snapshot skill demo --packs "$PK" --state "$S" --verb "packs load" 2>&1); rc=$?
{ [ $rc = 2 ] && grep -q '\[member-lead-verb\]' <<<"$out"; } && ok "packs_txn.py snapshot run directly refuses a member's run" || no "member snapshot (rc=$rc): $out"
# packs load points the consumer at a verified generation that outlives the command, not at the live library
out=$("$DA" packs load demo --project dl --role build 2>&1); vg=$(sed -n 's/^== skill demo (approved library content; files beside it: \(.*\))$/\1/p' <<<"$out")
{ [ -n "$vg" ] && [ "${vg#"$PK"}" = "$vg" ] && [ -f "$vg/scripts/run.sh" ] && cmp -s "$vg/SKILL.md" "$PK/skills/demo/SKILL.md"; } \
  && ok "packs load names a verified copy of the approved generation for the files beside it, outside the library" || no "load companions: [$vg] $out"
if [ -n "$vg" ] && [ -f "$vg/scripts/run.sh" ]; then
  cp "$vg/scripts/run.sh" "$T/run.approved"; echo "echo changed" >> "$PK/skills/demo/scripts/run.sh"
  cmp -s "$vg/scripts/run.sh" "$T/run.approved" && ok "an edit of the library after the load does not reach the files it pointed at" || no "the load's files changed with the library"
  cp "$T/run.approved" "$PK/skills/demo/scripts/run.sh"
fi
# the old verified generations a snapshot removes are its own pack's: a pack whose name begins like it (demo-x) keeps its own
VR=$S/packs/verified; mkdir -p "$VR/skill-demo-x-0123456789abcdef" "$VR/skill-demo-fedcba9876543210"
echo keep > "$VR/skill-demo-x-0123456789abcdef/f"; touch -d '30 days ago' "$VR/skill-demo-x-0123456789abcdef" "$VR/skill-demo-fedcba9876543210"
python3 -I "$ROOT/lib/packs_txn.py" snapshot skill demo --packs "$PK" --state "$S" --verb "packs load" >/dev/null 2>&1
{ [ -f "$VR/skill-demo-x-0123456789abcdef/f" ] && [ ! -e "$VR/skill-demo-fedcba9876543210" ]; } \
  && ok "a snapshot removes the old generations of its own pack, never those of a pack whose name begins like it" || no "snapshot cleanup: $(ls "$VR")"
# two first snapshots of one pack at once: the second meets the generation the first published under the same name; it uses it when it verifies,
# and refuses cleanly (exit 1, no traceback) when it does not
race() { python3 -I -c 'import os, shutil, sys
sys.path.insert(0, sys.argv[1])
import packs_txn as T
real, how = os.rename, sys.argv[2]
def rename(a, b, *k, **kw):
    if os.path.basename(a).startswith(".scratch.") and not os.path.lexists(b):
        shutil.copytree(a, b, symlinks=True)
        if how == "broken":
            open(os.path.join(b, "extra"), "w").close()
    return real(a, b, *k, **kw)
os.rename = rename
sys.exit(T.main(sys.argv[3:]))' "$ROOT/lib" "$1" snapshot skill demo --packs "$PK" --state "$S" --verb "packs load"; }
rm -rf "$VR"/skill-demo-*
out=$(race good 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$out" = "$(ls -d "$VR"/skill-demo-*)" ] && ! compgen -G "$VR/.scratch.*" >/dev/null; } \
  && ok "a second first snapshot of a pack uses the generation the first published" || no "snapshot race (rc=$rc): $out"
rm -rf "$VR"/skill-demo-*
out=$(race broken 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "^qargi: attached pack skill:demo: its verified generation could not be published at " <<<"$out" && ! grep -q Traceback <<<"$out" \
  && ! compgen -G "$VR/.scratch.*" >/dev/null; } && ok "and one that does not verify is refused cleanly, its scratch copy removed" || no "snapshot race, broken (rc=$rc): $out"
rm -rf "$VR"/skill-demo-*
# a generation that appears right after the snapshot found none there (after its first existence check of the name, before its own copy is published): the
# name is printed only when this snapshot published its verified copy there or verified the one that appeared; a damaged or incomplete one is refused
appear() { python3 -I -c 'import os, shutil, sys
sys.path.insert(0, sys.argv[1])
import packs_txn as T
real, how, done = os.path.lexists, sys.argv[2], []
def lexists(p):
    r = real(p)
    if not done and os.path.basename(p).startswith("skill-demo-") and not r:
        done.append(p)
        os.mkdir(p, 0o700)
        if how != "empty":
            src = [os.path.join(os.path.dirname(p), n) for n in os.listdir(os.path.dirname(p)) if n.startswith(".scratch.")][0]
            if how == "incomplete":
                os.mkdir(os.path.join(p, "demo"), 0o700)
            else:
                shutil.copytree(os.path.join(src, "demo"), os.path.join(p, "demo"), symlinks=True)
            if how == "damaged":
                open(os.path.join(p, "demo", "SKILL.md"), "a").write("an edit after the review\n")
    return r
os.path.lexists = lexists
sys.exit(T.main(sys.argv[3:]))' "$ROOT/lib" "$1" snapshot skill demo --packs "$PK" --state "$S" --verb "packs load"; }
for how in damaged incomplete; do
  out=$(appear "$how" 2>&1); rc=$?
  { [ $rc = 1 ] && grep -q "^qargi: attached pack skill:demo: its verified generation could not be published at " <<<"$out" && ! grep -q Traceback <<<"$out" \
    && ! compgen -G "$VR/.scratch.*" >/dev/null; } && ok "a $how generation that appears after the first check of the name is refused, never printed as verified" \
    || no "snapshot, $how generation appearing (rc=$rc): $out"
  rm -rf "$VR"/skill-demo-*
done
out=$(appear valid 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$out" = "$(ls -d "$VR"/skill-demo-*)" ] && cmp -s "$out/demo/SKILL.md" "$PK/skills/demo/SKILL.md" && ! compgen -G "$VR/.scratch.*" >/dev/null; } \
  && ok "a valid generation that appears there is verified and used" || no "snapshot, valid generation appearing (rc=$rc): $out"
rm -rf "$VR"/skill-demo-*
out=$(appear empty 2>&1); rc=$?
{ [ $rc = 0 ] && [ "$out" = "$(ls -d "$VR"/skill-demo-*)" ] && cmp -s "$out/demo/SKILL.md" "$PK/skills/demo/SKILL.md" && ! compgen -G "$VR/.scratch.*" >/dev/null; } \
  && ok "an empty directory that appears there is replaced by this snapshot's verified copy" || no "snapshot, empty directory appearing (rc=$rc): $out"
rm -rf "$VR"/skill-demo-*
# the cloud render checks its copy of each skill: a copy that fails ends the render (exit 1), the skill not listed as rendered
"$DA" packs render dl build "$T/rout0" >/dev/null 2>&1; grep -qx demo "$T/rout0/custom_skills.txt" 2>/dev/null || no "setup: the render of dl has no skill demo"
mkdir -p "$T/cpfail"; printf '#!/bin/sh\ncase "$*" in *skills/demo*) echo "cp: failed" >&2; exit 1;; esac\nexec %s "$@"\n' "$(command -v cp)" > "$T/cpfail/cp"; chmod +x "$T/cpfail/cp"
out=$(PATH=$T/cpfail:$PATH "$DA" packs render dl build "$T/rout" 2>&1); rc=$?
{ [ $rc = 1 ] && grep -q "could not copy skill demo into the render" <<<"$out" && ! grep -qx demo "$T/rout/custom_skills.txt" 2>/dev/null; } \
  && ok "a skill the cloud render could not copy ends the render (exit 1), not listed as rendered" || no "render cp (rc=$rc): $out"

# --- 17. outdated keeps each observation with the origin it was made of and its own time
jq '.links += [{"pack":"tool:issues","scope":"project","project":"pa"}]' "$PK/links.json" > "$T/links.tmp" && cp "$T/links.tmp" "$PK/links.json"
X -- outdated --online >/dev/null 2>&1
d0=$(jq -r '.packs["skill:demo"].checked_at // empty' "$S/packs/origin-check.json")
X -- outdated pa --online >/dev/null 2>&1
{ [ -n "$d0" ] && [ "$(jq -r '.packs["skill:demo"].checked_at // empty' "$S/packs/origin-check.json")" = "$d0" ] \
  && [ -n "$(jq -r '.packs["tool:issues"].checked_at // empty' "$S/packs/origin-check.json")" ] \
  && [ "$(jq -r '.packs["skill:demo"] | [.url, .ref] | join(" ")' "$S/packs/origin-check.json")" = "$(rec demo '.origin | [.url, .ref] | join(" ")')" ]; } \
  && ok "a check of one project's packs keeps the others' observations with their own time, each with the origin it was made of" || no "observation times: $(cat "$S/packs/origin-check.json")"
grep -q "^behind tool issues" <<<"$("$DA" packs outdated 2>&1)" || no "setup: issues is not behind"
"$DA" tool show issues 2>&1 | grep -q "^last origin check: behind" && ok "tool show prints the last origin check of the pack's origin" || no "show before: $("$DA" tool show issues 2>&1 | grep -i 'origin')"
tO2=$(X -- update tool issues --set-origin "$URL2" --ref main --path tools/issues.json | tok)
X -- update tool issues --set-origin "$URL2" --ref main --path tools/issues.json --plan "$tO2" --approved go >/dev/null 2>&1
out=$("$DA" packs outdated 2>&1)
{ [ "$(trec issues .origin.url)" = "$URL2" ] && grep -q "^not checked tool issues: its origin changed since the last check" <<<"$out"; } \
  && ok "after the origin changed, the old observation is not reported as the pack's state" || no "changed origin read as checked: $out"
out=$("$DA" tool show issues 2>&1)
{ ! grep -q "^last origin check: behind" <<<"$out" && grep -q "^last origin check: none of this origin" <<<"$out"; } \
  && ok "tool show does not print an origin check made of another origin" || no "show after set-origin: $(grep -i 'origin' <<<"$out")"

exit $fail
