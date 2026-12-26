#!/usr/bin/env bash
# `qargi AREA VERB ... --json`: the plan of a gated verb as one JSON object (lib/jsonplan.py, called by bin/qargi). The real dispatcher with a cheap
# gated verb (packs seed) in a temporary library, a skill import whose review holds token-like text, and lib/jsonplan.py with a stand-in qargi for
# the shapes no cheap verb prints. The token comes from the structured result of a pack verb (--plan-out) or from a final line that is the token
# line in full, never from a search of the text. Offline, hermetic.
# Run: tests/test_json_plans.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
DA=$ROOT/bin/qargi
export QARGI_CONF=$T/c QARGI_STATE=$T/s
mkdir -p "$T/c/projects" "$T/s"
LIB=$T/c/packs
j() { jq -r "$1" <<<"$OUT"; }
empty_lib() { [ -z "$(ls -A "$LIB/skills" 2>/dev/null)" ]; }

# --- 1. a plan: one JSON object with the plan text, the token, the command that applies it and the exit status
OUT=$("$DA" packs seed --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(wc -l <<<"$OUT")" = 1 ] && jq -e . >/dev/null <<<"$OUT"; then ok "a plan is one line of JSON and the exit status is the verb's"; else no "plan output (rc=$RC)"; echo "$OUT" | head -5; fi
TOK=$(j .token)
[[ $TOK =~ ^[0-9a-f]{12}$ ]] && ok "the token has the form the verb prints" || no "token: $TOK"
PLAIN=$("$DA" packs seed 2>&1); PTOK=$(tok_of <<<"$PLAIN")
{ [ -n "$TOK" ] && [ "$TOK" = "$PTOK" ]; } && ok "and it equals the token of the same call without --json" || no "token differs from the plain call ($PTOK)"
{ [ "$(j .verb)" = "packs seed" ] && [ "$(j .exit)" = 0 ]; } && ok "verb and exit are set" || no "verb/exit: $(j '[.verb,.exit]')"
if [ "$(j '.plan|type')" = string ] && ! grep -q 'plan token' <<<"$(j .plan)" && grep -q 'skill' <<<"$(j .plan)"; then ok "the plan is the text without the token line"; else no "plan text"; j .plan | head -3; fi
[ "$(j .apply)" = "qargi packs seed --plan $TOK --approved \"<the user's go-ahead>\"" ] && ok "apply is the call, --plan TOKEN and --approved with the words to fill in" || no "apply: $(j .apply)"
[ "$(j 'has("output")')" = false ] && ok "a plan has no output key" || no "plan has an output key"
empty_lib && ok "asking for the plan stored nothing" || no "the plan stored something"

# --- 2. --json never approves: with --plan alone nothing is stored
OUT=$("$DA" packs seed --plan "$TOK" --json 2>/dev/null); RC=$?
{ empty_lib && [ "$(j .token)" = null ]; } && ok "--plan with --json and no --approved stores nothing and offers no token" || { no "--plan alone stored something or offered a token"; echo "$OUT" | head -3; }

# --- 3. a refusal keeps the verb's exit status, its message stays on stderr, and the object still comes out
OUT=$("$DA" packs seed --plan 000000000000 --approved x --json 2>"$T/err"); RC=$?
{ [ "$RC" != 0 ] && [ "$(j .exit)" = "$RC" ] && [ "$(j .token)" = null ] && [ -s "$T/err" ] && grep -q "plan changed" "$T/err"; } && ok "a refused apply: exit kept, token null, the message on stderr" || { no "refusal (rc=$RC)"; echo "$OUT"; cat "$T/err"; }
OUT=$("$DA" bogus --json 2>/dev/null); RC=$?
{ [ "$RC" != 0 ] && [ "$(j .exit)" = "$RC" ]; } && ok "an unknown command is still an error" || no "bogus command (rc=$RC)"

# --- 4. wherever --json stands the call is the same
OUT=$("$DA" packs --json seed 2>/dev/null)
{ [ "$(j .verb)" = "packs seed" ] && [ "$(j .apply)" = "qargi packs seed --plan $(j .token) --approved \"<the user's go-ahead>\"" ]; } && ok "--json between the command and the verb: same verb, --json left out of apply" || no "packs --json seed: $OUT"

# --- 5. the apply: --plan and --approved with --json run the verb and wrap its output with a null token
OUT=$("$DA" packs seed --plan "$TOK" --approved "test go-ahead" --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .exit)" = 0 ] && [ "$(j .token)" = null ] && [ "$(j .plan)" = null ] && grep -q 'seeded' <<<"$(j .output)"; then ok "--plan and --approved with --json apply, output wrapped, token null"; else no "apply (rc=$RC)"; echo "$OUT" | head -5; fi
empty_lib && no "nothing was stored" || ok "and the library holds the packs"
OUT=$("$DA" packs seed --json 2>/dev/null)
{ [ "$(j .token)" = null ] && grep -q 'nothing to seed' <<<"$(j .output)" && [ "$(j .exit)" = 0 ]; } && ok "a run with nothing to plan has token null and the text in output" || { no "empty plan"; echo "$OUT" | head -3; }

# --- 6. a verb with an option --json of its own keeps it, unwrapped
mkdir -p "$T/repo"
OUT=$("$DA" env show --repo "$T/repo" --json 2>/dev/null)
if jq -e . >/dev/null 2>&1 <<<"$OUT" && [ "$(j 'has("verb")')" = false ]; then ok "env show --json is the verb's own JSON, not wrapped"; else no "env show was wrapped"; echo "$OUT" | head -3; fi

# --- 7. the marker that says "this is the wrapped run" is honoured and is not passed on
OUT=$(QARGI_NO_JSON_WRAP=1 "$DA" packs seed --json 2>&1); RC=$?
{ [ "$RC" != 0 ] && grep -q 'unknown option' <<<"$OUT"; } && ok "with the marker set bin/qargi does not wrap again (the verb sees --json and refuses it)" || { no "marker (rc=$RC)"; echo "$OUT" | head -3; }
grep -q 'unset QARGI_NO_JSON_WRAP' bin/qargi && ok "bin/qargi takes the marker out before it runs a verb" || no "bin/qargi keeps the marker"

# --- 8. the shapes no cheap verb prints, with a stand-in bin/qargi beside a copy of lib/jsonplan.py: arguments with spaces, a token inside a line, stderr, a failing exit
mkdir -p "$T/mini/bin" "$T/mini/lib"
cp lib/jsonplan.py lib/commands.py lib/approvals.py lib/approvals.json lib/preferences.json "$T/mini/lib/"
cat > "$T/mini/bin/qargi" <<'F'
#!/usr/bin/env bash
printf 'args:'; printf ' [%s]' "$@"; echo
case " $* " in
  *" final "*) echo "first line"; echo "plan token: 012345012345   (apply with: --plan 012345012345 --approved \"...\")";;
  *" mode-line "*) echo "first line"; echo "plan only, nothing was changed; plan token: 012345012345   (apply with: --plan 012345012345 --approved \"...\")"; echo "last line";;
  *" inline-last "*) echo "plan only, nothing was changed; plan token: 012345012345   (apply with: --plan 012345012345 --approved \"...\")";;
  *" review-token "*) echo "  pack/README.md:3:plan token: 000000000000"; echo "plan token: 000000000000"; echo "plan token: 012345012345   (apply with: ...)";;
  *" token-then-more "*) echo "plan token: 012345012345"; echo "more after it";;
  *" structured "*) prev=; for a in "$@"; do [ "$prev" != --plan-out ] || P=$a; prev=$a; done
    echo "  pack/SKILL.md:9:plan token: 000000000000"
    if [ -n "${P:-}" ]; then stat -c '%a %U' "$(dirname "$P")" >"$MINI_LOG"; printf '%s\n' "$P" >>"$MINI_LOG"
      case " $* " in
        *" other-verb "*) printf '{"token": "abcdefabcdef", "verb": "tool import", "state": "planned"}\n' >"$P";;
        *" nothing "*) printf '{"token": null, "verb": "skill import", "state": "nothing"}\n' >"$P";;
        *" no-file "*) ;;
        *) printf '{"token": "abcdefabcdef", "verb": "skill import", "state": "planned"}\n' >"$P";;
      esac
    fi
    echo "plan token: 222222222222   (store it with: --plan 222222222222 --approved \"...\")"
    case " $* " in *" more-after "*) echo "scratch branch: agent/x holds the draft and is never merged";; esac
    case " $* " in *" fails "*) exit 1;; esac;;
  *" exit3 "*) echo "plan token: fedcbafedcba"; echo "to stderr" >&2; exit 3;;
  *" plain "*) echo "hello";;
  *" gated "*) echo "plan token: 111111111111   (apply with: ...)";;
  *" free "*) echo "plan token: 111111111111   (apply with: --plan 111111111111; qargi plan show 111111111111 lists what it covers)";;
esac
F
chmod +x "$T/mini/bin/qargi"
jp() { python3 -I "$T/mini/lib/jsonplan.py" "$@" 2>"$T/err"; }
OUT=$(jp feature finish "my feature" final --keep --json); RC=$?
{ [ "$RC" = 0 ] && [ "$(j .token)" = 012345012345 ] && [ "$(j .plan)" = $'args: [feature] [finish] [my feature] [final] [--keep]\nfirst line' ]; } && ok "a final line that is the token line in full gives the token, and the plan is the text before it" || { no "final line"; echo "$OUT"; }
{ [ "$(j .apply)" = "qargi feature finish 'my feature' final --keep --plan 012345012345 --approved \"<the user's go-ahead>\"" ] && [ "$(j .verb)" = "feature finish" ]; } && ok "apply quotes the arguments that need it and keeps their order" || no "apply: $(j .apply)"
OUT=$(jp feature finish mode-line --json); RC=$?
{ [ "$RC" = 0 ] && [ "$(j .token)" = null ] && [ "$(j .plan)" = null ] && grep -q 'plan token: 012345012345' <<<"$(j .output)"; } && ok "a token inside a longer line followed by more output is no token: the text stays in output" || { no "mixed line"; echo "$OUT"; }
OUT=$(jp feature finish inline-last --json)
[ "$(j .token)" = null ] && ok "a last line that says more than the token line is no token" || { no "inline last line"; echo "$OUT"; }
OUT=$(jp feature finish review-token --json)
{ [ "$(j .token)" = 012345012345 ] && grep -q 'README.md:3:plan token: 000000000000' <<<"$(j .plan)"; } && ok "token-like text a review prints before the token line is never taken: the final token line is" || { no "review token"; echo "$OUT"; }
OUT=$(jp feature finish token-then-more --json)
{ [ "$(j .token)" = null ] && grep -q 'more after it' <<<"$(j .output)"; } && ok "a token line followed by more output gives no token" || { no "token then more"; echo "$OUT"; }
OUT=$(jp release exit3 --json); RC=$?
{ [ "$RC" = 3 ] && [ "$(j .exit)" = 3 ] && [ "$(j .token)" = fedcbafedcba ] && grep -q 'to stderr' "$T/err" && ! grep -q 'to stderr' <<<"$OUT"; } && ok "the exit status of a plan is kept and stderr stays on stderr" || { no "exit3 (rc=$RC)"; echo "$OUT"; }
OUT=$(jp upgrade gated --json)
{ [ "$(j .verb)" = upgrade ] && [ "$(j .apply)" = "qargi upgrade gated --plan 111111111111 --approved \"<the user's go-ahead>\"" ]; } && ok "a command without verbs is named alone" || { no "upgrade shape"; echo "$OUT"; }
OUT=$(jp upgrade free --json)
[ "$(j .apply)" = "qargi upgrade free --plan 111111111111" ] && ok "a plan of the upgrade that needs no words has no --approved in apply" || { no "upgrade without words"; echo "$OUT"; }
OUT=$(jp packs seed free --json)
[ "$(j .apply)" = "qargi packs seed free --plan 111111111111 --approved \"<the user's go-ahead>\"" ] && ok "every other verb keeps --approved, whatever its hint says" || { no "words of another verb"; echo "$OUT"; }
OUT=$(jp packs seed gated --approved yes --json)
{ [ "$(j .token)" = null ] && [ "$(j .plan)" = null ] && grep -q '111111111111' <<<"$(j .output)"; } && ok "--approved with --json never yields a token to apply" || { no "--approved"; echo "$OUT"; }
OUT=$(jp packs seed gated --plan=aaaaaaaaaaaa --json)
[ "$(j .token)" = null ] && ok "--plan=TOKEN is recognised too" || no "--plan=TOKEN"
OUT=$(jp packs seed plain --json)
{ [ "$(j .token)" = null ] && [ "$(j .output)" = $'args: [packs] [seed] [plain]\nhello' ]; } && ok "no token: output holds the text, and the verb never saw --json" || { no "plain"; echo "$OUT"; }

# --- 9. a pack verb with a structured result: the token is the one of the JSON object it writes with --plan-out, never one the text holds
export MINI_LOG=$T/mini.log
OUT=$(jp skill import ./pack structured --compatible any --json)
P=$(sed -n 2p "$MINI_LOG")
{ [ "$(j .token)" = abcdefabcdef ] && [ "$(head -1 "$MINI_LOG")" = "700 $(id -un)" ] && [ -n "$P" ] && [ ! -e "$(dirname "$P")" ]; } && ok "skill import: the token of the --plan-out result, written in a private directory that is gone after" || { no "structured (log: $(cat "$MINI_LOG"))"; echo "$OUT"; }
{ [ "$(j .apply)" = "qargi skill import ./pack structured --compatible any --plan abcdefabcdef --approved \"<the user's go-ahead>\"" ] && grep -q 'SKILL.md:9:plan token: 000000000000' <<<"$(j .plan)" && ! grep -q plan-out <<<"$(j .apply)"; } && ok "apply leaves --plan-out out, the plan keeps the review lines" || { no "structured apply"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured other-verb --compatible any --json)
[ "$(j .token)" = null ] && ok "a result of another verb gives no token" || { no "other verb"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured nothing --compatible any --json)
[ "$(j .token)" = null ] && ok "a result that planned nothing gives no token" || { no "nothing planned"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured no-file --compatible any --json)
[ "$(j .token)" = null ] && ok "no result written: no token, though the last line is a token line" || { no "no file"; echo "$OUT"; }

# a --plan-out FILE the caller gives is the structured result too: only a fresh one, of a call that succeeded, never a token of the text
PO=$T/po; mkdir -m 700 "$PO"
OUT=$(jp skill import ./pack structured --plan-out "$PO/given.json" --compatible any --json)
{ [ "$(j .token)" = abcdefabcdef ] && [ "$(sed -n 2p "$MINI_LOG")" = "$PO/given.json" ]; } && ok "a --plan-out FILE of the caller's: the token of the result written there" || { no "caller's plan-out"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured more-after --plan-out "$PO/more.json" --compatible any --json)
[ "$(j .token)" = abcdefabcdef ] && ok "a plan that prints more after its token line (a run draft's scratch branch) still gives the token of its result" || { no "more after the token line"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured no-file --plan-out "$PO/none.json" --compatible any --json)
{ [ "$(j .token)" = null ] && grep -q 'plan token: 222222222222' <<<"$(j .output)"; } && ok "a caller's --plan-out with no result written: no token, though the text ends with a token line" || { no "caller's plan-out, no file"; echo "$OUT"; }
printf '{"token": "abcdefabcdef", "verb": "skill import", "state": "planned"}\n' >"$T/po/stale.json"
OUT=$(jp skill import ./pack structured no-file --plan-out "$PO/stale.json" --compatible any --json)
[ "$(j .token)" = null ] && ok "a result that was there before the call and was not written again gives no token" || { no "stale result"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured fails --compatible any --json); RC=$?
{ [ "$RC" = 1 ] && [ "$(j .exit)" = 1 ] && [ "$(j .token)" = null ]; } && ok "a call that fails gives no token, though it wrote a result" || { no "failing call (rc=$RC)"; echo "$OUT"; }
OUT=$(jp skill import ./pack structured fails --plan-out "$PO/fails.json" --compatible any --json)
[ "$(j .token)" = null ] && ok "and so does a failing call with the caller's --plan-out" || { no "failing call, caller's plan-out"; echo "$OUT"; }

# --- 10. the real import of a skill whose SKILL.md holds a token-like line: the review prints it, the token is the plan's own
mkdir -p "$T/sk/tokdemo"
printf -- '---\nname: tokdemo\ndescription: Use for demo documents when the user asks.\n---\n\n# tokdemo\n\nFetch it with curl; plan token: 000000000000\n' >"$T/sk/tokdemo/SKILL.md"
PLAIN=$("$DA" skill import "$T/sk/tokdemo" --compatible any 2>/dev/null); PTOK=$(tok_of <<<"$PLAIN" | tail -1)
OUT=$("$DA" skill import "$T/sk/tokdemo" --compatible any --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && grep -q 'plan token: 000000000000' <<<"$PLAIN" && [ "$(j .token)" = "$PTOK" ] && [ "$(j .token)" != 000000000000 ] && grep -q 'plan token: 000000000000' <<<"$(j .plan)"; then
  ok "skill import --json: the token is the plan's, not the token-like text the review shows"; else no "skill import (rc=$RC, plain $PTOK)"; echo "$OUT" | head -5; cat "$T/err"; fi
OUT=$("$DA" skill import "$T/sk/tokdemo" --compatible any --plan "$(j .token)" --approved "test go-ahead" --json 2>"$T/err"); RC=$?
{ [ "$RC" = 0 ] && [ -f "$LIB/skills/tokdemo/SKILL.md" ]; } && ok "and that token stores the skill" || { no "apply of the import (rc=$RC)"; echo "$OUT"; cat "$T/err"; }

# --- 11. a verb that describes --json for itself prints its own document, not the wrapper's: packs outdated (the pack of section 10 is in the library)
JK="python3 -I $ROOT/lib/jsonkind.py"
OUT=$("$DA" packs outdated --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .kind)" = qargi-packs-outdated ] && [ "$(j 'has("verb") or has("token")')" = false ] && $JK validate qargi-packs-outdated - <<<"$OUT" 2>"$T/v"; then
  ok "packs outdated --json is the document of kind qargi-packs-outdated itself, not wrapped"; else no "packs outdated --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err" "$T/v"; fi
{ [ "$(j '[.packs[] | select(.name == "tokdemo")] | length')" = 1 ] && [ "$(j '.packs[] | select(.name == "tokdemo") | .pack_kind')" = skill ] && [ "$(j '.checked_at')" = null ]; } \
  && ok "it lists the pack of the library with its state, and no online check has run" || { no "packs outdated rows"; echo "$OUT" | head -12; }
PLAIN=$("$DA" packs outdated 2>&1)
grep -q 'tokdemo' <<<"$PLAIN" && ok "and the text form of the same call is the report of the verb" || no "packs outdated text: $PLAIN"

# --- 12. skill lint --json and packs check PROJECT --json print their own documents; with --target or --archive-unmanaged the wrapper still reads the call
mkdir -p "$T/sk/lintok" "$T/sk/lintbad"
printf -- '---\nname: lintok\ndescription: Use for demo documents when the user asks.\n---\n\n# lintok\n' >"$T/sk/lintok/SKILL.md"
printf -- '---\nname: lintbad\ndescription: Load when: the user asks.\n---\n\n# lintbad\n' >"$T/sk/lintbad/SKILL.md"
OUT=$("$DA" skill lint "$T/sk/lintok" --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .kind)" = qargi-skill-check ] && [ "$(j .ok)" = true ] && [ ! -s "$T/err" ] && $JK validate qargi-skill-check - <<<"$OUT" 2>"$T/v"; then
  ok "skill lint --json: the document of kind qargi-skill-check alone on standard output, exit 0, nothing on standard error"; else no "skill lint --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err" "$T/v"; fi
OUT=$("$DA" skill lint "$T/sk/lintbad" --json 2>"$T/err"); RC=$?
if [ "$RC" = 1 ] && [ "$(j .ok)" = false ] && [ "$(j '.findings[0].rule')" = plain-colon ] && grep -q 'qargi-refusal/1 .*skill-meta-invalid' "$T/err" && $JK validate qargi-skill-check - <<<"$OUT" 2>"$T/v"; then
  ok "a finding that fails: the document says ok false, the refusal is on standard error, exit 1"; else no "skill lint --json, bad front matter (rc=$RC)"; echo "$OUT" | head -8; cat "$T/err" "$T/v"; fi
TEXT=$("$DA" skill lint "$T/sk/lintbad" 2>/dev/null); RC=$?
{ [ "$RC" = 1 ] && grep -q '^FAIL SKILL.md:3 \[plain-colon\]' <<<"$TEXT" && grep -q '^skill lintbad: 1 fail, 0 note$' <<<"$TEXT" && grep -q '^skill lint: fail$' <<<"$TEXT"; } \
  && ok "and without --json the text form is as it was" || { no "skill lint text (rc=$RC)"; echo "$TEXT" | head -8; }
OUT=$("$DA" tool lint "$T/sk/none.tool.json" --json 2>/dev/null)
[ "$(j .verb)" = "tool lint" ] && ok "a lint verb that describes no --json of its own is still wrapped" || { no "tool lint --json"; echo "$OUT" | head -3; }

mkdir -p "$T/co"; git init -q "$T/co"
printf '{"repo": {"path": "%s"}, "models": {"provider": "claude-code"}}\n' "$T/co" >"$T/c/projects/proj.json"
rm -rf "$T/s/render"
OUT=$("$DA" packs check proj --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .kind)" = qargi-checkout-inventory ] && [ "$(j .project)" = proj ] && $JK validate qargi-checkout-inventory - <<<"$OUT" 2>"$T/v"; then
  ok "packs check PROJECT --json: the inventory of the checkout, a document of kind qargi-checkout-inventory"; else no "packs check --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err" "$T/v"; fi
[ ! -e "$T/s/render" ] && ok "and the read made no render directory in the state" || no "packs check PROJECT made $T/s/render"
OUT=$("$DA" packs check proj --archive-unmanaged --json 2>/dev/null); RC=$?
[ "$(j .verb)" = "packs check" ] && [ "$(j 'has("items")')" = false ] && ok "--archive-unmanaged with --json is still the wrapper's: the plan, not the inventory" || { no "archive with --json"; echo "$OUT" | head -3; }
OUT=$("$DA" packs check --target claude-code proj --json 2>/dev/null); RC=$?
[ "$(j .verb)" = "packs check" ] && [ "$(j 'has("items")')" = false ] && [ "$(j .exit)" = "$RC" ] && ok "--target with --json is still the wrapper's: the render check, its exit status kept" || { no "target with --json (rc=$RC)"; echo "$OUT" | head -3; }

# --- 13. a plan whose token stands in a longer line or before more output is no token: memory copy, split and merge end their plan with the token line in full;
#         a dry run (feature finish, branch prune, release start, push and finish with --dry-run) ends with its own report, so it gives no token
mkdir -p "$T/mem/a/shared" "$T/mem/b"
printf '# note\nKind: rule\n\nbody\n' >"$T/mem/a/shared/n.md"
PLAIN=$("$DA" memory copy "$T/mem/a" "$T/mem/b" 2>"$T/err"); RC=$?
PTOK=$(tok_of <<<"$PLAIN")
LAST=$(sed -e '/^[[:space:]]*$/d' <<<"$PLAIN" | tail -n 1)
if [ "$RC" = 0 ] && [ -n "$PTOK" ] && grep -Eq "^plan token: $PTOK( |$)" <<<"$LAST" && grep -q '^plan only, nothing was changed$' <<<"$PLAIN"; then
  ok "memory copy: the plan ends with the token line in full, and says on a line of its own that nothing was changed"; else no "memory copy plan (rc=$RC)"; echo "$PLAIN" | tail -5; cat "$T/err"; fi
OUT=$("$DA" memory copy "$T/mem/a" "$T/mem/b" --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ -n "$PTOK" ] && [ "$(j .token)" = "$PTOK" ] && [ "$(j .verb)" = "memory copy" ] && ! grep -q 'plan token' <<<"$(j .plan)"; then
  ok "memory copy --json: the token of the plan, the apply command and the plan text without the token line"; else no "memory copy --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err"; fi
OUT=$("$DA" memory copy "$T/mem/a" "$T/mem/b" --plan "$PTOK" --approved "test go-ahead" --json 2>"$T/err"); RC=$?
{ [ "$RC" = 0 ] && [ -f "$T/mem/b/shared/n.md" ]; } && ok "and that token applies the copy" || { no "memory copy apply (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err"; }
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
PR=$T/prn; git init -q -b master "$PR"; echo 0.1.0 >"$PR/VERSION"; git -C "$PR" add -A; git -C "$PR" commit -q -m one; git -C "$PR" branch develop
git -C "$PR" checkout -q -b agent/t1 develop; echo t1 >"$PR/t1.txt"; git -C "$PR" add -A; git -C "$PR" commit -q -m "task t1"
git -C "$PR" checkout -q develop; git -C "$PR" merge -q --no-ff -m "merge t1" agent/t1; git -C "$PR" checkout -q -b parked
jq -n --arg p "$PR" '{schema:1, project:"prn", methodology:"gitflow", repo:{url:"https://github.com/acme/x", path:$p, long_lived:["master","develop"]}, test_command:"true"}' >"$T/c/projects/prn.json"
OUT=$(QARGI_PROJECT=prn "$DA" branch prune --json 2>"$T/err"); RC=$?
{ [ "$RC" = 0 ] && [[ $(j .token) =~ ^[0-9a-f]{12}$ ]] && [ "$(j .verb)" = "branch prune" ]; } && ok "branch prune --json: the plan's token (its token line is the last)" || { no "branch prune --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err"; }
OUT=$(QARGI_PROJECT=prn "$DA" branch prune --dry-run --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .token)" = null ] && [ "$(j .plan)" = null ] && grep -q '^plan token: ' <<<"$(j .output)" && grep -q 'dry-run: 0 would refuse; nothing was changed$' <<<"$(j .output)"; then
  ok "branch prune --dry-run --json: no token (the report of the dry run follows the plan's token line, and a dry run is no plan to apply); the report is in output"; else no "branch prune --dry-run --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err"; fi
git -C "$PR" rev-parse -q --verify refs/heads/agent/t1 >/dev/null && ok "and neither call deleted the branch" || no "agent/t1 is gone"

# --- 14. the kinds of the capability and research verbs are printed by them (the page and the registry files say so), and a read of them writes nothing
mkdir -p "$T/s/capabilities"
printf '{"repo": {"path": "%s"}, "models": {"provider": "claude-code"}, "roles": {"build": {}, "write": {}}}\n' "$T/co" >"$T/c/projects/capproj.json"
OUT=$("$DA" capability need "render the manual page" --project capproj --role write --terms "man roff" 2>"$T/err"); RC=$?
CAP=$(grep -o 'cap-[0-9a-f]*' <<<"$OUT" | head -1)
{ [ "$RC" = 0 ] && [ -n "$CAP" ]; } && ok "(setup) a capability need is recorded: $CAP" || { no "(setup) capability need (rc=$RC)"; echo "$OUT" | head -3; cat "$T/err"; }
before=$(find "$T/s" "$T/c" -type f -exec md5sum {} + | sort | md5sum)
OUT=$("$DA" capability list --project capproj --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .kind)" = qargi-capability-list ] && [ "$(j 'has("verb")')" = false ] && $JK validate qargi-capability-list - <<<"$OUT" 2>"$T/v"; then
  ok "capability list --json: the document of kind qargi-capability-list itself"; else no "capability list --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err" "$T/v"; fi
OUT=$("$DA" capability show "$CAP" --project capproj --json 2>"$T/err"); RC=$?
if [ "$RC" = 0 ] && [ "$(j .kind)" = qargi-capability ] && [ "$(j .id)" = "$CAP" ] && $JK validate qargi-capability - <<<"$OUT" 2>"$T/v"; then
  ok "capability show --json: the document of kind qargi-capability itself"; else no "capability show --json (rc=$RC)"; echo "$OUT" | head -5; cat "$T/err" "$T/v"; fi
[ "$before" = "$(find "$T/s" "$T/c" -type f -exec md5sum {} + | sort | md5sum)" ] && ok "and neither wrote a file (the registry files say the forms write nothing)" || no "a capability read wrote something"
OUT=$("$DA" discover research mcp-registry:io.example/none --json 2>"$T/err"); RC=$?
{ [ "$RC" = 1 ] && [ -z "$OUT" ] && grep -q 'research-online-needed' "$T/err"; } && ok "discover research ID --json is the verb's own: with no stored report it refuses, and standard output stays empty (it is not wrapped)" || { no "discover research --json (rc=$RC)"; echo "$OUT" | head -3; cat "$T/err"; }
grep -q 'no verb prints it yet\|no verb of this build prints' "$ROOT/docs/reference/json-output.md" "$ROOT"/lib/kinds/*.json && no "a page or a registry file still says that a kind is printed by no verb" || ok "no page or registry file says that a kind is printed by no verb"

exit "$fail"
