#!/usr/bin/env bash
# The finish in two halves (lib/finish_request.sh), killed at each step: the next call goes on from the record, no ref moves twice and no second merge is requested.
# A copy of the tool kills itself at the step. Offline, scratch homes only. Run: tests/test_finish_request_death.sh
# shellcheck disable=SC2154  # rc and fail are set by the files sourced below
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
# shellcheck source=finish_request_setup.sh
. tests/finish_request_setup.sh

ready fa 'echo a > a.txt'; fa=$(tip feature/fa) d0=$(tip develop)
plan fa; tok=$TOK
keep() { mkdir "$T/$1"; cp -a "$HOME" "$R" "$O" "$M" "$T/$1/"; }
back() { rm -rf "$HOME" "$R" "$O" "$M"; cp -a "$T/$1/." "$T/"; }
keep ready
mkdir "$T/cut" && cp -a "$ROOT/bin" "$ROOT/lib" "$ROOT/VERSION" "$T/cut/"
# dies FILE a|b TEXT ARGS...: killed after or before the first line of FILE that holds TEXT
dies() {
  local f=$1 at=$2 text=$3 l; shift 3
  l=$(grep -nF -- "$text" "$ROOT/lib/$f" | head -n 1 | cut -d: -f1)
  [ -n "$l" ] || { no "(setup) $f has no line with: $text"; return; }
  awk -v l="$l" -v at="$at" 'NR == l && at == "b" { print "kill -9 $$" } { print } NR == l && at == "a" { print "kill -9 $$" }' "$ROOT/lib/$f" > "$T/cut/lib/$f"
  run "$T/cut/bin/qargi" feature finish fa "$@"
  cp "$ROOT/lib/$f" "$T/cut/lib/$f"
  [ "$rc" = 137 ] || no "(setup) it was not killed at: $text: rc=$rc $(out)"
}
lines() { grep -c "\"verb\":\"$1\"" "$S/ref-journal.jsonl" || true; }
asks() { cat "$K"/*.json 2>/dev/null | jq -r 'select(.kind == "push-develop") | .new' | sort -u | wc -l; }
first() {
  finish fa --plan "$tok"; ME=$(tip "$NX")
  if [ "$rc" = 0 ] && [ "$ME" != none ] && [ "$(req new) $(rec_of fa .phase) $(tip develop)" = "$ME sent $d0" ] && [ "$(lines feature:finish-next) $(asks) $(begun)" = "1 1 1" ]; then ok "killed $1: the next call goes on with the same merge"
  else no "killed $1: rc=$rc next=$ME lines=$(lines feature:finish-next) asks=$(asks) begun=$(begun) $(rec_of fa .phase) $(out)"; fi
}
second() {
  finish fa
  if [ "$rc" = 0 ] && landed fa "$ME" && [ "$(lines feature:finish-next-gone)" = 1 ] && [ "$(grep -c '"verb":"feature:finish"' "$S/audit.log")" = 1 ] \
    && [ "$(grep '"verb":"feature:finish"' "$S/ref-journal.jsonl" | grep -c "\"ref\":\"refs/heads/develop\".*\"new\":\"$ME\"")" = "${2:-1}" ]; then ok "killed $1: the next call completes it"
  else no "killed $1: rc=$rc gone=$(lines feature:finish-next-gone) audit=$(grep -c '"verb":"feature:finish"' "$S/audit.log") $(tip develop) $(tip "$NX") $(out)"; fi
}

# --- the first half
f=finish_request.sh
dies feature.sh b '      fr_write "$h" "$d0"' --plan "$tok"; [ "$(tip "$NX") $(rec_of fa .phase)" = "none none" ] || no "(setup) before the record: $(rec_of fa .)"
finish fa --plan "$tok"; [ "$rc" = 0 ] && [ "$(rec_of fa .phase) $(asks)" = "sent 1" ] && ok "killed before the record: the finish begins again" || no "killed before the record: rc=$rc $(out)"; back ready
dies $f b '  at=$(sha_of "$FR_NEXT")' --plan "$tok"; [ "$(tip "$NX") $(rec_of fa .phase)" = "none made" ] || no "(setup) made: $(rec_of fa .phase)"; first "after the record"; back ready
dies $f b '  fr_line "$1" "$2" "$3"' --plan "$tok"; [ "$(lines feature:finish-next)" = 0 ] && [ "$(tip "$NX")" != none ] || no "(setup) the branch without its line"; first "between the branch and its line in the journal"; back ready
dies $f b '  [ "$(intent_get "$FR_KEY" .phase)" != made ]' --plan "$tok"; first "after the line, before the phase"; back ready
dies $f b '  for m in $(jq -r' --plan "$tok"; [ "$(rec_of fa .phase) $(asks)" = "placed 0" ] || no "(setup) placed: $(rec_of fa .phase)"; first "before the request"; back ready
dies $f b "  printf '%s\\n' \"\$out\"" --plan "$tok"; [ "$(rec_of fa .phase) $(asks)" = "placed 1" ] || no "(setup) requested: $(rec_of fa .phase) $(asks)"
finish fa; ME=$(tip "$NX"); [ "$rc" = 3 ] && [ "$(rec_of fa '.phase + " " + .nonce') $(asks)" = "sent $(req nonce) 1" ] && ok "killed after the request, before it is noted: the next call finds it" || no "killed after the request: rc=$rc $(rec_of fa .phase) $(out)"

# --- the landing
outside; keep asked
dies $f b '    need_free develop'; [ "$(tip develop)" = "$d0" ] || no "(setup) develop moved"
[ "$(jq -s 'map(select(.answers | length > 0)) | length' "$K"/*.state.json)" = 2 ] || no "(setup) the answer is not kept"; rm -f "$M"/*; second "before develop moves, with the mailbox emptied since"; back asked
dies feature.sh b '    journal_ref "$REPO" refs/heads/develop "$d0" "$MERGED" feature:finish'; [ "$(tip develop)" = "$ME" ] || no "(setup) develop did not move"; second "between develop and its line in the journal"; back asked
dies feature.sh b '    [ -z "$FR_LAND" ] || intent_update "$key"'; second "before the phase landed"; back asked
dies feature.sh b "  if [ -n \"\$JMEMB\" ] && ! intent_marked"; [ "$(tip feature/fa) $(rec_of fa .phase)" = "none landed" ] || no "(setup) landed: $(rec_of fa .phase)"; second "after the branch was deleted"; back asked
dies $f b '  local at; at=$(sha_of "$FR_NEXT")'; second "before the branch of the merges is removed"; back asked
sed 's/^  fr_line "\$1" "\$2" "\$3"$/  [ -n "$2" ] || kill -9 $$; &/' "$ROOT/lib/$f" > "$T/cut/lib/$f"; run "$T/cut/bin/qargi" feature finish fa; [ "$rc" = 137 ] && [ "$(tip "$NX") $(lines feature:finish-next-gone)" = "none 0" ] || no "(setup) the branch is gone without its line: rc=$rc"
second "between the end of that branch and its line"; back asked
cp "$ROOT/lib/$f" "$T/cut/lib/$f"
dies feature.sh b '  lead_advice'; second "before the record goes"; back asked

# --- the drop
rm -f "$M"/*; git -C "$O" update-ref refs/heads/develop "$d0"; back ready; finish fa --plan "$tok"; ME=$(tip "$NX"); outside shape; keep refused
gone() { finish fa; [ "$rc" = 1 ] && [ "$(tip develop) $(tip feature/fa) $(tip "$NX") $(rec_of fa .phase) $(lines feature:finish-next-gone)" = "$d0 $fa none none 1" ] && ok "killed $1: the next call drops the merge" || no "killed $1: rc=$rc $(tip "$NX") $(rec_of fa .phase) $(lines feature:finish-next-gone) $(out)"; }
dies $f b '  fr_leave'; gone "after the drop was noted"; back refused
dies $f b '  merge_forget "$k"'; gone "after the branch of the merges was removed"; back refused

# --- given up
finish fa --plan "$tok"; back ready; finish fa --plan "$tok"; ME=$(tip "$NX"); outside owner-first; keep open
over() {
  finish fa --give-up; local de; de=$(tip "$NX")
  [ "$rc" = 3 ] && [ "$de" != "$ME" ] && [ "$(rec_of fa .decoy)" = "$de" ] && [ "$(asks) $(lines feature:finish-next-closing)" = "1 1" ] || no "killed $1: rc=$rc $(rec_of fa .decoy) $(asks) $(out)"
  outside tip-moved; finish fa; [ "$rc" = 1 ] && [ "$(tip develop) $(tip "$NX") $(rec_of fa .phase)" = "$d0 none none" ] && ok "killed $1: the same call goes on, and the merge is dropped" || no "killed $1, closed: rc=$rc $(out)"
}
dies $f b '  if [ -z "$at" ] || {' --give-up; [ "$(tip "$NX")" = "$ME" ] || no "(setup) the branch moved"; over "before anything about it was noted"; back open
dies $f a "    intent_update \"\$FR_KEY\" '.decoy = \$d'" --give-up; [ "$(tip "$NX")" = "$ME" ] && [ -n "$(rec_of fa .decoy)" ] || no "(setup) no other commit was noted"; over "after the other commit was noted"; back open
dies $f b '  local out rc=0 m' --give-up; [ "$(tip "$NX")" = "$(rec_of fa .decoy)" ] || no "(setup) the branch did not move"; over "after it took the place of the merge"

[ "$fail" = 0 ] && echo "test_finish_request_death: all passed"
exit "$fail"
