#!/usr/bin/env bash
# A verb that cannot store what it says it stored ends non-zero, names the file and leaves nothing half done: members, packs and cloud verbs with a
# configuration that cannot be written, in several ways. Offline, a fake ant. Run: tests/test_store_fails.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$ROOT/bin/qargi
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
skip() { echo "skip $1"; }
export QARGI_CONF=$T/c QARGI_STATE=$T/s FAKE=$T/fake
mkdir -p "$T/c/projects" "$T/s" "$T/bin" "$T/w" "$FAKE"
cat > "$T/bin/ant" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/ant.log"
case "$1 ${2:-}" in
  "beta:sessions retrieve") jq -nc '{id: "sesn_a", status: "idle", updated_at: "t", budget: {max_list_cost: {amount: "3000"}}, usage: {list_cost: {amount: "1"}}}';;
  "beta:deployments retrieve") jq -nc '{id: "depl_B", resources: [], agent: {id: "agent_B", version: 2}}';;
  "beta:memory-stores create") echo '{"id": "memstore_new"}';;
  *) echo '{}';;
esac
EOS
chmod 755 "$T/bin/ant"; export PATH=$T/bin:$PATH
R=$T/repo; git init -q -b main "$R"
jq -n --arg p "$R" '{schema:1,project:"alpha",repo:{url:"https://github.com/example/alpha",path:$p,long_lived:["main"]},
  roles:{build:{base:"main",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/alpha.json"
cd "$T/w" || exit 1   # below a member's run directory the lead's verbs refuse
A=$R/.claude/agents
$DA agent add worker --project alpha >/dev/null 2>&1 && $DA agent add drifted --project alpha >/dev/null 2>&1 || no "(setup) agent add"
echo "by hand" >> "$A/drifted.md"
$DA skill new style --compatible any >/dev/null; $DA skill new other --compatible any >/dev/null
printf -- '---\nname: style\ndescription: Use when writing release notes in the house style.\n---\n# style\nBe brief.\n' > "$T/c/packs/skills/style/SKILL.md"
k=$($DA skill seal style | tok); $DA skill seal style --plan "$k" --approved test >/dev/null
$DA skill link style --scope project --project alpha >/dev/null && $DA skill disable alpha build off1 >/dev/null || no "(setup) skill link or disable"

snap() { { find "$R" "$T/c" ! -name '*.lock' ! -name .git -printf '%y %m %p\n'; find "$R" "$T/c" -type f ! -name '*.lock' -exec sha256sum {} +; } | LC_ALL=C sort; }
stored() { grep -cE '"(skill|tool)-(link|unlink|enable|disable|remove)"' "$T/s/audit.log"; }
# refuses HOW WORDS VERB...: non-zero, the file or folder below the configuration named, none of WORDS (what the verb says when it worked), nothing changed
refuses() {
  local how=$1 said=$2 out rc=0 n; shift 2
  snap > "$T/before"; n=$(stored)
  out=$("$DA" "$@" 2>&1) || rc=$?
  snap | diff "$T/before" - > "$T/diff"
  if [ "$rc" != 0 ] && grep -qF "$T/c/" <<<"$out" && ! grep -qE "$said" <<<"$out" && [ ! -s "$T/diff" ] && [ "$(stored)" = "$n" ] && ! grep -qE 'Traceback|command not found' <<<"$out"; then ok "$how: $1 $2 is refused and changes nothing"
  else no "$how: $* rc=$rc: $out; changed: $(head -12 "$T/diff")"; fi
}
cases() { # HOW
  local out rc=0
  refuses "$1" '^removed' agent remove worker --project alpha
  refuses "$1" '^renamed' agent rename worker carrier --project alpha
  refuses "$1" '^member ' agent add newone --project alpha
  refuses "$1" '^refreshed' agent refresh drifted --project alpha
  refuses "$1" 'packs_off:' skill disable alpha build style
  refuses "$1" 'packs_off:' skill enable alpha build off1
  refuses "$1" 'packs_off:' tool disable alpha build style
  refuses "$1" '^link:' skill link style --scope user
  refuses "$1" '^unlink:' skill unlink style --scope project --project alpha
  [ "$1" = "a full file system" ] || refuses "$1" '^removed' skill remove other   # a rename needs no space
  out=$("$DA" agent refresh worker --project alpha 2>&1) || rc=$?
  { [ "$rc" = 0 ] && [ "$out" = "member worker is current ($A/worker.md)" ]; } && ok "$1: refresh of a member that is current says that and nothing else" || no "$1: current: rc=$rc $out"
}
if [ "$(id -u)" = 0 ]; then skip "a configuration without write permission: root writes anyway"
else
  # project set makes the folder projects 700 again, so its lock is what cannot be written
  LK=$T/c/projects/.alpha.lock
  chmod 400 "$LK"; chmod 500 "$T/c" "$T/c/packs" "$T/c/packs/skills"; cases "a folder without write permission"; chmod 700 "$T/c" "$T/c/packs" "$T/c/packs/skills"; chmod 600 "$LK"
  cp -a "$T/c" "$T/c.keep"; chmod -R a-w "$T/c"; chmod 700 "$T/c/projects"; cases "nothing below it writable"; chmod -R u+w "$T/c"; rm -rf "$T/c"; mv "$T/c.keep" "$T/c"
fi
mounted() {
  unshare -rm bash -c 'eval "$1"; eval "$2" || { echo "FAIL (setup) $3"; exit 1; }; cases "$3"; exit "$fail"' _ \
    "$(declare -f ok no snap stored refuses cases); $(declare -p T R A DA); fail=0" "$2" "$1" || fail=1
}
if unshare -rm true 2>/dev/null; then
  # shellcheck disable=SC2016  # expanded in the namespace
  mounted "a read-only mount" 'mount --bind "$T/c" "$T/c" && mount -o remount,bind,ro "$T/c"'
  # shellcheck disable=SC2016
  mounted "a full file system" 'cp -a "$T/c" "$T/c.full" && mount -t tmpfs -o size=2m,mode=700 none "$T/c" && cp -a "$T/c.full/." "$T/c/" && { head -c 4m /dev/zero > "$T/c/filler" 2>/dev/null; true; }'
  rm -rf "$T/c.full"
else skip "a read-only mount and a full file system: this system lets no unprivileged user namespace mount one"; fi

{ $DA agent rename worker carrier --project alpha && $DA agent refresh drifted --project alpha && $DA agent remove carrier --project alpha && $DA skill disable alpha build style \
  && $DA skill remove other; } > "$T/o" 2>&1; rc=$?
{ [ $rc = 0 ] && [ "$(find "$A" "$T/c/agents" -type f -printf '%f ' )" = "drifted.md drifted.md " ] && [ ! -e "$T/c/packs/skills/other" ] && [ -z "$(find "$T/c" "$R" -name '*.qargi-undo.*' -o -name '*.removed.*')" ] \
  && ! grep -qx /.claude/agents/carrier.md "$R/.git/info/exclude"; } && ok "writable again: rename, refresh, remove, disable and skill remove work and leave no file set aside" || no "writable again: rc=$rc $(cat "$T/o"); $(find "$A" "$T/c" -name '.*')"

# cloud verbs: what is done in the cloud stays done, so the verb says so
if [ "$(id -u)" = 0 ]; then skip "the cloud verbs with a folder without write permission: root writes anyway"; exit "$fail"; fi
jq -n '{"alpha-build":{location:"cloud",deployment_id:"depl_B",environment_id:"env_1",agent:{id:"agent_B",version_pinned:1}}}' > "$T/c/instances.json"
jq -n '{sesn_a:{instance:"alpha-build",label:"x",created:"t",status:"idle",stop_reason:null,last_seen:"t",list_cost:null,budget:"3000",outputs_collected:true,review_state:"applied",closed_at:null,asked:"a"}}' > "$T/s/sessions.json"
: > "$T/s/sessions.json.lock"; : >> "$T/s/audit.log.lock"; : > "$T/c/instances.json.lock"
# half FOLDER FILE TEXT VERB...: with FOLDER unwritable the verb ends non-zero, names FILE and says TEXT, and FILE is as it was
half() {
  local d=$1 f=$2 text=$3 out rc=0; shift 3
  cp "$f" "$T/keep"; : > "$FAKE/ant.log"; chmod 500 "$d"
  out=$("$DA" "$@" 2>&1 </dev/null) || rc=$?
  chmod 700 "$d"
  { [ "$rc" != 0 ] && grep -qF "$f" <<<"$out" && grep -qF "$text" <<<"$out" && cmp -s "$f" "$T/keep"; } && ok "$1 with ${f##*/} that cannot be written: $text" || no "$*: rc=$rc $out"
}
TR=$T/s/sessions.json
half "$T/s" "$TR" "was not marked rejected" mark sesn_a rejected
half "$T/s" "$TR" "the interrupt was sent to sesn_a, but" stop sesn_a
half "$T/s" "$TR" "so nothing more was done" close sesn_a
grep -q archive "$FAKE/ant.log" && no "close archived a session it could not record" || ok "and close archived nothing"
half "$T/s" "$TR" "so nothing more was done" send alpha-build "do it" --label x --session sesn_a --asked x
grep -q 'events send' "$FAKE/ant.log" && no "send sent a task it could not record" || ok "and send sent nothing"
half "$T/s" "$TR" "the rows above are the ones of an earlier look" status
half "$T/s" "$TR" "the session sesn_n of alpha-build exists, but" track alpha-build sesn_n --asked x
half "$T/c" "$T/c/instances.json" "the reference store memstore_new exists and is attached to depl_B, but this could not be recorded" provision add-reference alpha-build --asked x --approved go
exit "$fail"
