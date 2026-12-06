#!/usr/bin/env bash
# The drafts of a member: qargi tool lint [--draft], the check of a tool draft, read only and open to a member.
# Run: tests/test_run_draft.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# Lead-state fixtures use private modes and their own configured Git identities.
umask 077
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_DATE
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0; DA=$PWD/bin/qargi
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm QARGI_PROJECT=app
mkdir -p "$HOME" "$T/c/projects" "$T/shm" "$T/scr"
TOOL_JSON='{"name":"probe","url":"https://mcp.example.net/probe","tools":{"read_item":"always_ask","list_items":"always_ask"}}'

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

exit $fail
