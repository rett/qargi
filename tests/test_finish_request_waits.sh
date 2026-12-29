#!/usr/bin/env bash
# While a finish waits for origin (lib/finish_request.sh): nobody else becomes the lead of its feature, the verbs that read and the start of a session name it, its record goes nowhere,
# and another session completes it. Offline, scratch homes only. Run: tests/test_finish_request_waits.sh
# shellcheck disable=SC2154  # rc and fail are set by the files sourced below
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_request_setup.sh
. tests/finish_request_setup.sh

W='the finish of feature/fa waits for origin \(sent\): qargi feature finish fa'
names() { # WHAT ARGS...: a verb that names the waiting finish and succeeds
  local what=$1; shift; run "$DA" "$@"; [ "$rc" = 0 ] && saw "$W" && ok "$what names it" || no "$what: rc=$rc $(out)"
}
start() { (cd "$R" && "$ROOT/lib/hook.sh" session-start --project app </dev/null 2>"$T/e") | jq -r '.hookSpecificOutput.additionalContext' > "$T/o"; }
stale() { jq '.renewed_at = "2026-01-01T00:00:00Z"' "$S/features/app-fa.json" > "$T/f" && cp "$T/f" "$S/features/app-fa.json"; }
other() { run env QARGI_LEAD=lead-two "$DA" marshal "$@"; }

# --- a project that pushes itself: a damaged record of a finish there holds nothing back
answers '.keep = .push_request | del(.push_request) | .models.provider = {local: "claude-code"}'; feature fz 'echo z > z.txt'; mkdir -p "$I"; echo '{' > "$I/app-feature-fz.json"
jq '.lead = null | .status = "released"' "$S/features/app-fz.json" > "$T/f" && cp "$T/f" "$S/features/app-fz.json"
other take fz; [ "$rc" = 0 ] && ok "a damaged record in a project that pushes itself does not stop marshal take" || no "take, damaged: rc=$rc $(out)"
run "$DA" lead state export --out "$T/own"; [ "$rc" = 0 ] && ok "  nor lead state export" || no "export, damaged: rc=$rc $(out)"
rm "$I/app-feature-fz.json"; git -C "$R" update-ref -d refs/heads/feature/fz; answers '.push_request = .keep | del(.keep, .models)'

ready fa 'echo a > a.txt'; run "$DA" feature list; saw 'waits for origin' && no "(setup) a finish waits: $(out)"; half fa
names "feature list" feature list; names "feature status" feature status fa; names "marshal status" marshal status fa; answers '.models.provider = {local: "claude-code"}'; names "marshal handoff" marshal handoff
start; saw "$W" && ok "the start of a session names it" || no "start: $(out)"
run "$DA" lead move-check; [ "$rc" = 1 ] && saw 'waits for origin' && ok "lead move-check lists it" || no "move-check: rc=$rc $(out)"
run "$DA" lead state export --out "$T/bundle"; [ "$rc" = 1 ] && [ "$(code)" = finish-request-waits ] && [ ! -e "$T/bundle" ] && saw 'feature/fa' && ok "lead state export is refused" || no "export: rc=$rc $(out)"
run "$DA" project unset app push_request; [ "$rc" = 1 ] && [ "$(code)" = finish-request-waits ] && [ "$(jq -r .push_request.role "$P")" = lead ] && ok "project unset of push_request is refused" || no "unset: rc=$rc $(out)"
cp "$P" "$T/answers"; jq '.push_request.role = "other"' "$P" > "$T/whole"
kept() { local what=$1; shift; run "$DA" project "$@"; [ "$rc" = 1 ] && [ "$(code)" = finish-request-waits ] && cmp -s "$P" "$T/answers" && ok "$what is refused" || no "$what: rc=$rc $(out)"; cp "$T/answers" "$P"; }
kept "project set of push_request to null" set app push_request null; saw "$W" && ! saw 'its mailbox' || no "the finish is not named: $(out)"; kept "  to another object" set app push_request "$(jq -c .push_request "$T/whole")"
for x in 'next push/other' "mailbox $T" 'role other' 'owner_first []'; do kept "  of push_request.${x% *}" set app "push_request.${x% *}" "${x#* }"; done
kept "  and project init --force with another one" init app --answers "$T/whole" --force
mv "$M" "$M.away"; kept "  of the mailbox, when it is gone," set app push_request.mailbox "$M.away"; saw "$W" && saw "its mailbox $M cannot be read" && ok "    and the way out is named" || no "mailbox gone: $(out)"
mkdir "$M"; finish fa --origin-lacks; TOK=$(token); [ -n "$TOK" ] && ok "    an empty directory there lets a person end the finish" || no "empty mailbox: rc=$rc $(out)"; rmdir "$M"; mv "$M.away" "$M"
answers 'del(.push_request)'; run "$DA" project set app push_request "$(jq -c .push_request "$T/answers")"; [ "$rc" = 0 ] && ok "one that is gone can be put back" || no "put back: rc=$rc $(out)"
stale
other claim fa; [ "$rc" = 1 ] && saw 'gets no other lead now' && saw 'qargi feature finish fa' && ok "claim is refused after the lease has lapsed" || no "claim: rc=$rc $(out)"
other takeover fa --approved "take it"; [ "$rc" = 1 ] && saw 'gets no other lead now' && ok "  and takeover with the person's words" || no "takeover: rc=$rc $(out)"
cp "$S/features/app-fa.json" "$T/led"; jq '.lead = null | .status = "released"' "$T/led" > "$S/features/app-fa.json"
other take fa; [ "$rc" = 1 ] && saw 'gets no other lead now' && [ "$(jq .lead "$S/features/app-fa.json")" = null ] && ok "  and take once it was released" || no "take: rc=$rc $(out)"
cp "$T/led" "$S/features/app-fa.json"
f=$I/app-feature-fa.json; cp "$f" "$T/rec"; jq '.schema = 9' "$T/rec" > "$f"; start; saw 'feature/fa has a record that this version cannot use' && ok "a record that this version cannot use is named at the start" || no "start, schema 9: $(out)"
run "$DA" lead state export --out "$T/bundle"; [ "$rc" = 1 ] && [ "$(code)" = finish-request-waits ] && ok "  and holds the export back" || no "export, schema 9: rc=$rc $(out)"; cp "$T/rec" "$f"

outside; run env QARGI_LEAD=lead-two "$DA" feature finish fa
[ "$rc" = 0 ] && landed fa "$ME" && [ "$(jq -r .status "$S/features/app-fa.json")" = finished ] && ok "another session completes it, and the feature is finished in the marshal's records" || no "other session: rc=$rc $(jq -c . "$S/features/app-fa.json") $(out)"
start; saw 'waits for origin|run of develop' && no "start, landed: $(out)" || ok "after that the start says nothing of it"

# --- a join: the request names its members, and they are held as it is
feature ga 'echo ga > ga.txt'; feature gb 'echo gb > gb.txt'; run "$DA" feature start jn; for m in ga gb; do run "$DA" feature merge jn "feature/$m"; [ "$rc" = 0 ] || no "(setup) join $m: $(out)"; done
suite jn; review jn; asked jn; ga=$(tip feature/ga) gb=$(tip feature/gb); half jn
[ "$(req 'members | sort | join(" ")')" = "$(printf '%s\n' "$ga" "$gb" | sort | paste -sd' ')" ] && ok "the request of a join names its members" || no "members: $(newest)"
jq '.renewed_at = "2026-01-01T00:00:00Z"' "$S/features/app-ga.json" > "$T/f" && cp "$T/f" "$S/features/app-ga.json"
other takeover ga --approved "take it"; [ "$rc" = 1 ] && saw 'gets no other lead now: the finish of feature/jn waits' && ok "  a member gets no other lead either" || no "takeover of a member: rc=$rc $(out)"
outside; finish jn; [ "$rc" = 0 ] && landed jn "$ME" && [ "$(tip feature/ga) $(tip feature/gb)" = "none none" ] && [ "$(jq -r .status "$S/features/app-ga.json" "$S/features/app-gb.json" | paste -sd' ')" = "finished finished" ] && ok "  they land with it" || no "join: rc=$rc $(tip feature/ga) $(tip feature/gb) $(out)"

answer run-failed develop "$ME"; before=$(find "$K" -type f -exec sha256sum {} + | sort)
start; saw "the run of develop failed at ${ME:0:12}" && ok "a failed run of develop is told at the start" || no "start, failed: $(out)"
[ "$(find "$K" -type f -exec sha256sum {} + | sort)" = "$before" ] && ok "  which writes nothing" || no "the start wrote into $K"
start; saw 'the run of develop failed' && ok "  at every start" || no "start, again: $(out)"
run "$DA" feature list; saw 'the run of develop failed' && ok "  and by feature list" || no "list, failed: $(out)"
mv "$M" "$M.away"; start; saw 'could not be read' && ok "a start that cannot read the answers says so" || no "start, no mailbox: $(out)"

[ "$fail" = 0 ] && echo "test_finish_request_waits: all passed"
exit "$fail"
