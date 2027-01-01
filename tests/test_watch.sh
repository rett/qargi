#!/usr/bin/env bash
# qargi watch: the early budget warning, and the reason of a stop. Offline (fake ant).
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export QARGI_CONF=$T/c QARGI_STATE=$T/s FAKE=$T/fake QARGI_WATCH_INTERVAL=0.2; mkdir -p "$T/bin" "$FAKE"
cat > "$T/bin/ant" <<'EOS'
#!/usr/bin/env bash
case $1 in
  auth) exit 0;;
  beta:sessions:events) [ ! -e "$FAKE/stop" ] || jq -nc '{type:"session.status_idle",processed_at:"t",stop_reason:{type:"budget_reached"}}';;
  beta:sessions) [ ! -e "$FAKE/unread" ] || exit 1
    jq -nc --arg c "$(cat "$FAKE/cost")" --arg st "$(cat "$FAKE/status")" '{status:$st,usage:{list_cost:{amount:$c}},budget:{max_list_cost:{amount:"3000"}}}'
    [ ! -e "$FAKE/then" ] || mv "$FAKE/then" "$FAKE/status";;
esac
EOS
chmod 755 "$T/bin/ant"; export PATH=$T/bin:$PATH
echo running > "$FAKE/status"
echo 2550 > "$FAKE/cost"; out=$(timeout 20 bin/qargi watch sesn_x 60 2>&1); rc=$?
[ "$rc" = 4 ] && [ "$out" = "QARGI WATCH sesn_x budget_tight 2550/3000" ] && ok "at 85 percent the watch ends early with the cost and the ceiling" || no "tight: rc=$rc $out"
echo 2000 > "$FAKE/cost"; out=$(timeout 40 bin/qargi watch sesn_x 1 2>&1); rc=$?
[ "$rc" = 2 ] && echo "$out" | grep -q timeout && ok "below the threshold it keeps watching (here until its own timeout)" || no "below: rc=$rc $out"
echo 2900 > "$FAKE/cost"; out=$(timeout 40 bin/qargi watch sesn_x 1 --warn 0 2>&1); rc=$?
[ "$rc" = 2 ] && ok "--warn 0 turns the warning off" || no "warn 0: rc=$rc $out"
echo 2900 > "$FAKE/cost"; out=$(timeout 20 bin/qargi watch sesn_x --warn 95 60 2>&1); rc=$?
[ "$rc" = 4 ] && ok "--warn takes another percent, and the options can come in any order" || no "warn 95: rc=$rc $out"
out=$(QARGI_WATCH_INTERVAL=soon timeout 20 bin/qargi watch sesn_x 60 2>&1); rc=$?
[ "$rc" != 0 ] && [ "$rc" != 124 ] && grep -q 'QARGI_WATCH_INTERVAL is a number' <<<"$out" && ok "a poll interval that is not a number is refused" || no "interval: rc=$rc $out"
touch "$FAKE/unread"; out=$(timeout 20 bin/qargi watch sesn_x 1 2>&1); rc=$?
[ "$rc" = 2 ] && [ "$out" = "QARGI WATCH sesn_x timeout -" ] && ok "a session that cannot be read while the sign-in is valid ends the watch at its limit" || no "unread: rc=$rc $out"
rm "$FAKE/unread"
# rescheduling after running: the session goes on (lib/registry.sh and lib/report.py count it with the running ones)
echo running > "$FAKE/status"; echo rescheduling > "$FAKE/then"; echo 100 > "$FAKE/cost"
out=$(timeout 20 bin/qargi watch sesn_x 2 2>&1); rc=$?
[ "$rc" = 2 ] && [ "$out" = "QARGI WATCH sesn_x timeout -" ] && [ "$(cat "$FAKE/status")" = rescheduling ] && ok "a session that is rescheduling has not stopped: the watch goes on" || no "rescheduling: rc=$rc $out"
echo terminated > "$FAKE/then"; out=$(timeout 20 bin/qargi watch sesn_x 60 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "^QARGI WATCH sesn_x terminated " <<<"$out" && ok "and ends when it stops after that" || no "rescheduling, then terminated: rc=$rc $out"
# the words after the SID: those the help names are those the script and the skill know
want="idle|terminated|budget_reached|budget_tight|timeout|auth"
for f in "$(bin/qargi help watch)" "$(cat skills/qargi-task/cloud.md)"; do
  [ "$(tr '\n' ' ' <<<"$f" | tr -s ' ' | grep -oE 'QARGI WATCH <sid> ?[a-z_|]+' | sed 's/.*> *//' | sort -u)" = "$want" ] && ok "the text names the words the watch prints" || no "words: $(grep -o 'QARGI WATCH.*' <<<"$f")"
done
stop() { echo 1 > "$FAKE/cost"; echo running > "$FAKE/status"; echo idle > "$FAKE/then"; touch "$FAKE/stop"; out=$(timeout 40 bin/qargi watch sesn_x 60 2>"$T/e"); rc=$?; }
stop
{ [ "$rc" = 0 ] && [ "$out" = "QARGI WATCH sesn_x budget_reached budget_reached" ] && [ ! -s "$T/e" ] && [ "$(jq -r .sesn_x.stop_reason "$T/s/sessions.json")" = budget_reached ]; } \
  && ok "a session that its budget stopped: the line and the tracker say so" || no "budget stop: rc=$rc $out $(cat "$T/e")"
echo '{"sesn_x":{"stop_reason":"end_turn"}}' > "$T/s/sessions.json"; rm -f "$T/s/sessions.json.lock"; mkdir "$T/s/sessions.json.lock"
stop
{ [ "$rc" = 0 ] && [ "$out" = "QARGI WATCH sesn_x budget_reached budget_reached" ] && grep -qF "could not be stored in $T/s/sessions.json" "$T/e" && [ "$(jq -r .sesn_x.stop_reason "$T/s/sessions.json")" = end_turn ]; } \
  && ok "with a tracker that cannot be written the line says the same, and standard error names the tracker" || no "budget stop, no tracker: rc=$rc $out $(cat "$T/e")"
rm -rf "$T"; exit $fail
