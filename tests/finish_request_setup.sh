# shellcheck shell=bash
# shellcheck disable=SC2034,SC2154  # shares its variables with tests/push_request_setup.sh and the tests that source this one
# Shared by the two-half finish tests: a seat answering push_request, and the program outside.
# Sourced from the root of the checkout after tests/hermetic.sh.
# shellcheck source=push_request_setup.sh
. tests/push_request_setup.sh
answers ".push_request = {mailbox: \"$M\", project: \"example\", role: \"lead\"}"
I=$S/finish-intent NX=push/develop-next
req() { newest | jq -r ".$1"; }
rec_of() { jq -r "$2" "$I/app-feature-$1.json" 2>/dev/null || echo none; }
# outside [WORD [JSON]]: without a word the outside program checks what it can, pushes and says pushed
outside() {
  local b n o; b=$(req branch) n=$(req new) o=$(req old); NONCE=$(req nonce)
  if [ -n "${1:-}" ]; then answer "$1" "$b" "$n" "${2:-{\}}"; unset NONCE; return; fi
  local at=$b; [ "$b" != develop ] || at=$NX
  if [ "$(tip "$at")" != "$n" ]; then answer tip-moved "$b" "$n"
  elif [ "$(otip "$b")" = "$n" ]; then answer pushed "$b" "$n" "{\"origin\":\"$n\"}"
  elif [ "$(otip "$b")" != "$o" ]; then answer origin-moved "$b" "$n" "{\"origin\":\"$(otip "$b")\"}"
  else git -C "$O" fetch -q "$R" "$n" && git -C "$O" update-ref "refs/heads/$b" "$n" "${o/none/}" && answer pushed "$b" "$n" "{\"origin\":\"$n\"}"; fi
  unset NONCE
}
# ready NAME SCRIPT: a feature reviewed, suite-passed, pushed outside and passed there; only the first verify is real
ready() { feature "$1" "$2"; suite "$1"; review "$1"; asked "$1"; }
suite() {
  local h; h=$(tip "feature/$1")
  if [ ! -e "$T/pass.json" ]; then verify "$1"; cp "$S/releases/app-feature_$1.json" "$T/pass.json"; grep '"entry_kind":"suite"' "$HF" | tail -n 1 > "$T/pass.line"; return; fi
  jq --arg h "$h" --arg t "$(git -C "$R" rev-parse "$h^{tree}")" '.sha = $h | .tree = $t' "$T/pass.json" > "$S/releases/app-feature_$1.json"; chmod 600 "$S/releases/app-feature_$1.json"
  jq -c --arg h "$h" --arg t "$(git -C "$R" rev-parse "$h^{tree}")" '.head = $h | .tree = $t' "$T/pass.line" >> "$HF"
}
asked() { pr feature "$1"; [ "$rc" = 0 ] || no "(setup) request of $1: rc=$rc $(out)"; outside; outside run-passed; }
# NAME [ARGS]: the first half, on a plan without words
half() { local n=$1; shift; plan "$n" "$@"; finish "$n" "$@" --plan "$TOK"; [ "$rc" = 0 ] || no "(setup) the first half of $n: rc=$rc $(out)"; ME=$(tip "$NX"); }
# NAME MERGE: develop here is at the merge and nothing of the finish is left
landed() { [ "$(tip develop)" = "$2" ] && [ "$(tip "$NX")" = none ] && [ ! -e "$I/app-feature-$1.json" ] && [ "$(tip "feature/$1")" = none ]; }
keep() { mkdir "$T/$1"; cp -a "$HOME" "$R" "$O" "$M" "$T/$1/"; }
back() { rm -rf "$HOME" "$R" "$O" "$M"; cp -a "$T/$1/." "$T/"; }
sent() { cat "$K"/*.state.json | jq -s 'map(.sent | length) | add'; }
# asks CODE WHAT [ARGS]: the finish of fa is refused with CODE and sends nothing
WAY='give-up gives it up'
asks() {
  local want=$1 what=$2 was; shift 2; was=$(sent); finish fa "$@"
  [ "$rc" = 1 ] && [ "$(code)" = "$want" ] && [ "$(sent) $(tip "$NX") $(tip develop)" = "$was $ME $d0" ] && saw "$WAY" && ok "$what: $want, and nothing is sent" || no "$what: rc=$rc code=$(code) sent=$(sent), was $was $(out)"
}
goes() { local was; was=$(sent); finish fa "${@:2}"; [ "$rc" = 0 ] && [ "$(sent)" = $((was + 1)) ] && [ "$(req new)" = "$ME" ] && ok "$1" || no "$1: rc=$rc sent=$(sent), was $was $(out)"; }
