#!/usr/bin/env bash
# Dispatch is decided before prepare creates a run. Both shapes use fake helper reports.
set -eu
cd "$(dirname "$0")/.."
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
# shellcheck source=fixtures.sh
. tests/fixtures.sh
T=$HERMETIC
export QARGI_RUN_TMP=$T/tmp QARGI_PROJECT=demo
export GIT_AUTHOR_NAME=fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=$GIT_AUTHOR_NAME GIT_COMMITTER_EMAIL=$GIT_AUTHOR_EMAIL
copy_tool . "$T/tool"
no_managed_settings "$T/tool"
fake_command_runtime . "$T/tool" fakecmd 'del(.dispatch.hidden_paths)'
mkdir -p "$HOME/.fakecmd-members"
printf '{}\n' > "$HOME/.fakecmd-members/auth.json"
DA=$T/tool/bin/qargi
make_repo "$T/repo"
mkdir -p "$QARGI_CONF/projects" "$T/runs" "$T/pass" "$T/fail"
fake_process_bwrap "$T/pass/bwrap"
fake_process_bwrap "$T/fail/bwrap"
touch "$T/fail/drop-probe"
printf 'Check VERSION.\n' > "$T/task"
answers=$QARGI_CONF/projects/demo.json
jq -n --arg p "$T/repo" '{schema:1, project:"demo", repo:{path:$p, long_lived:["master"]},
    roles:{build:{base:"master",push:{mode:"none"}}}, models:{provider:{local:"claude-code"}}, memory:{}}' > "$answers"
"$DA" agent add worker --project demo --roles build >/dev/null
"$DA" agent add reviewer --project demo --roles review >/dev/null

prepare() {
  "$DA" local prepare --repo "$T/repo" --base master --scratch "$T/runs" --slug "$1" --role "$2" \
    --task-file "$T/task" --done "test -s VERSION" "${@:3}"
}
refused() {
  local rc=0
  "$@" > "$T/o" 2> "$T/e" || rc=$?
  if [ "$rc" != 1 ] || ! grep -Fq 'refused [member-sandbox-off]' "$T/e"; then
    printf 'Expected member-sandbox-off, got exit %s from %s\n' "$rc" "$*" >&2
    cat "$T/o" "$T/e" >&2
    exit 1
  fi
  grep -Fq 'qargi provider accept NAME --surface local --no-sandbox' "$T/e"
}
update_answers() {
  jq "$1" "$answers" > "$T/new"
  mv "$T/new" "$answers"
}

export QARGI_BWRAP=$T/fail/bwrap
refused prepare denied build
refused "$DA" agent for build
test -z "$(ls -A "$T/runs")"
test ! -s "$QARGI_STATE/local-runs.jsonl"
ok "no sandbox and no acceptance refuses both verbs before registration"

update_answers '.models.accept_no_sandbox.local["claude-code"] = {by:"fixture",at:"2026-12-15T00:00:00Z",reason:"offline test"}'
weak='SANDBOX=weak (accepted by fixture at 2026-12-15T00:00:00Z)'
prepare accepted build > "$T/o"
grep -Fxq "$weak" "$T/o"
"$DA" agent for build > "$T/o"
grep -Fxq "$weak" "$T/o"
refused prepare review review
refused "$DA" agent for review --json
test "$(wc -l < "$QARGI_STATE/local-runs.jsonl")" = 1
ok "only writes use the recorded exception and report who accepted it and when"

export QARGI_BWRAP=$T/pass/bwrap
mkdir "$T/not plain"
ln -s "$T/not plain" "$T/alias"
for scratch in "$T/not plain" "$T/alias"; do
  rc=0
  prepare badpath build --scratch "$scratch" > "$T/o" 2> "$T/e" || rc=$?
  test "$rc" = 2
  grep -Fq 'plain absolute run path' "$T/e"
  test -z "$(ls -A "$scratch")"
done
jq -n --arg root "$T/not plain" '{tool_root:$root}' > "$QARGI_CONF/install.json"
rc=0
prepare badtool build > "$T/o" 2> "$T/e" || rc=$?
rm "$QARGI_CONF/install.json"
test "$rc" = 2
grep -Fq 'plain absolute tool path' "$T/e"
test "$(wc -l < "$QARGI_STATE/local-runs.jsonl")" = 1
test "$(ls -A "$T/runs" | wc -l)" = 1
ok "unusable envelope paths stop before a probe or run creation"
prepare boxed build --profile build > "$T/o"
# The guard lets this writer run bare commands, so a passing probe must not report strong.
grep -Fxq "$weak" "$T/o"
if grep -Fq SANDBOX=strong "$T/o"; then exit 1; fi
# One per-call probe exercises the namespace helper and then the member view.
test "$(wc -l < "$T/pass/calls")" = 2
run=$(sed -n 's/^RUN=//p' "$T/o")
jq -es 'all(.[]; .in_session_runtime == "claude-code" and .runtime == "claude-code" and (has("model_confirmed") or has("command_request") | not))' "$QARGI_STATE/local-runs.jsonl" >/dev/null
grep -Fxq "BOX: $DA __box $run <<'QARGI_BOX'" "$run/task.md"
"$DA" agent for review > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
test "$(wc -l < "$T/pass/calls")" = 4
"$DA" agent for build > "$T/o"
grep -Fxq "$weak" "$T/o"
"$DA" agent for build --json > "$T/o"
jq -e --arg weak "${weak#SANDBOX=}" '.sandbox == $weak' "$T/o" >/dev/null
prepare implicit build > "$T/o"
grep -Fxq "$weak" "$T/o"
prepare reviewed review > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
ok "in-session dispatch probes once, prints the envelope and reports an accepted writer weak even when the probe passes"

# The hook in the member file still guards an accepted writer. A stale file must not pass where the sandbox attaches.
member=$T/repo/.claude/agents/worker.md
cp "$member" "$T/worker.saved"
printf 'edited\n' >> "$member"
for format in "" --json; do
  rc=0
  "$DA" agent for build ${format:+"$format"} > "$T/o" 2> "$T/e" || rc=$?
  test "$rc" = 1
  test ! -s "$T/o"
  grep -Fq 'qargi agent refresh worker --project demo' "$T/e"
done
cp "$T/worker.saved" "$member"
update_answers 'del(.models.accept_no_sandbox)'
"$DA" agent for build > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
# The administrator's settings (no_managed_settings put them here) let only managed hooks run: the member's own hook may not hold it.
mkdir -p "$HERMETIC/none/etc/claude-code"
printf '{"allowManagedHooksOnly": true}\n' > "$HERMETIC/none/etc/claude-code/managed-settings.json"
unknown='SANDBOX=unknown (qargi doctor, managed-hooks: .*allowManagedHooksOnly'
"$DA" agent for build > "$T/o"
grep -q "^$unknown" "$T/o"
"$DA" agent for build --json > "$T/o"
jq -e '.sandbox | test("^unknown .*allowManagedHooksOnly")' "$T/o" >/dev/null
prepare managed build > "$T/o"
grep -q "^$unknown" "$T/o"
rm -r "$HERMETIC/none"
"$DA" agent for build > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
ok "where only managed hooks run, both verbs go on and print the sandbox as unknown with the setting"
rm "$T/pass/calls"
ok "an accepted writer still needs a current member file, and is strong again without the exception"

# One broken registration stops the members of every project. The refusal leads to doctor, which names the setting and a command that corrects it.
other=$QARGI_CONF/projects/other.json
mkdir "$T/worktrees"
jq '.project = "other" | .repo += {url:"https://example.net/acme/other", path:"/etc/passwd"} | .worktrees.root = "/etc/passwd/below" | .roles.build.effort = "low" | .budget_cents = 100' "$answers" > "$other"
refused prepare stopped build
grep -Fq 'qargi doctor PROJECT' "$T/e"
refused "$DA" agent for build
grep -Fq 'qargi doctor PROJECT' "$T/e"
"$DA" doctor demo > "$T/o" 2> "$T/e" || true
grep -Fq 'fail  member-sandbox-checkouts: project other: repo.path is not a directory; project other: worktrees.root cannot be resolved (ENOTDIR).' "$T/o"
corrected() { # KEY DIR: the command doctor printed, with DIR filled in
  grep -Eq "fix: (make the path reachable again, or )?qargi project set other $1 DIR" "$T/o"
  "$DA" project set other "$1" "$2" >/dev/null
}
corrected repo.path "$T/repo"
corrected worktrees.root "$T/worktrees"
"$DA" doctor demo > "$T/o" 2> "$T/e" || true
grep -q '  member-sandbox: ' "$T/o"
if grep -F member-sandbox-checkouts "$T/o" >&2; then exit 1; fi
"$DA" agent for build > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
jq '.worktrees.root = "/etc/passwd"' "$other" > "$T/new"
mv "$T/new" "$other"
refused "$DA" agent for build
"$DA" doctor demo > "$T/o" 2> "$T/e" || true
grep -Fq 'qargi project unset other worktrees.root)' "$T/o"
(cd "$T" && "$DA" project unset other worktrees.root >/dev/null)
"$DA" agent for build > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
rm "$other" "$T/pass/calls"
ok "a refusal for a broken registered checkout leads to doctor, and the commands it prints correct it"

update_answers '.models.provider.local = "fakecmd"'
for arg in --dry-run ""; do
  rc=0
  "$DA" local run "$run" ${arg:+"$arg"} > "$T/o" 2> "$T/e" || rc=$?
  test "$rc" = 2
  grep -Fq 'prepared for in-session dispatch' "$T/e"
  test ! -e "$run/dispatch.json"
done
ok "changing the provider cannot turn an in-session run into a command run"
export QARGI_BWRAP=$T/fail/bwrap
refused prepare different build
DA_NOSETUP=1 refused "$DA" agent for build --json
export QARGI_BWRAP=$T/pass/bwrap
prepare process build > "$T/o"
grep -Fxq SANDBOX=strong "$T/o"
test "$(wc -l < "$T/pass/calls")" = 1
run=$(sed -n 's/^RUN=//p' "$T/o")
test -s "$run/task.md"
jq -es 'last | .command_request == 1 and (has("in_session_runtime") | not)' "$QARGI_STATE/local-runs.jsonl" >/dev/null
if grep -q '^BOX:' "$run/task.md" || grep -q '^READS=not acknowledged' "$T/o"; then exit 1; fi
"$DA" agent for build --json > "$T/o"
jq -e '.sandbox == "strong"' "$T/o" >/dev/null
ok "a command runtime needs its own acceptance or process box and gets no shell envelope"
