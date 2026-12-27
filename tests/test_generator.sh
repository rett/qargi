#!/usr/bin/env bash
# qargi generator: the generator pack format (a media service described as data), its one validator (lib/generator.py lint) and the read-only verbs
# list, show and lint. The tool is copied to a temporary directory (copy_tool) with the generators it ships. Covers: both shipped packs lint ok and
# say what the reports found (units, estimated prices with their date, rights decision with conditions, terms with address and date), each refusal of the
# validator (an unknown field at every level, a value that looks like a secret, a source without its date, a cap or an acceptance a pack gives itself, a host that
# is no exact hostname, a unit the formula does not fit, a decision its terms do not support, a record without the plan tier, an extra or executable file),
# show printing the price table as an estimate, the guard allowing the read verbs and refusing every other generator verb, no change of state from
# the read verbs, and the seed plan, apply and library holding the kind. Schema 2 and the broker rules generator-rules/1: the two fixtures of the render broker's
# draft (tests/fixtures/media/generator-rules: the supported one passes, the unsupported one is refused with PACK_UNSUPPORTED), a negative case for each semantic
# check of the rules, a pack at schema 1 refused, a pack without rules passing with a note, and the shipped FLUX pack stating the fixture's rules.
# Offline, hermetic: no call is made and no credential is read.
# Run: bash tests/test_generator.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
cd "$T" || exit 1   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse

# The tool under test: a copy of the tool with the generators it ships, so the seed and the library are those of a real install.
copy_tool "$ROOT" "$T/tool"
DA=$T/tool/bin/qargi
SH=$ROOT/packs/generators
fresh() { rm -rf "$T/c" "$T/s"; export QARGI_CONF=$T/c QARGI_STATE=$T/s; mkdir -p "$T/c/projects" "$T/s"; LIB=$T/c/packs; }
run() { OUT=$("$@" 2>&1); RC=$?; }
has() { grep -Eq -- "$1" <<<"$OUT"; }
shown() { echo "$OUT" | head -12 | sed 's/^/       | /'; }
snap() { (cd "$T" && find c s -printf '%p %s %m %T@\n' | LC_ALL=C sort && find c s -type f -exec sha256sum {} + | LC_ALL=C sort); }
NAMES="flux-3-1 gpt-image-2-6-flare"

# --- 1. the shipped packs and the schema
for n in $NAMES; do
  run "$DA" generator lint "$SH/$n"
  { [ "$RC" = 0 ] && has '^generator lint: ok$'; } && ok "the shipped generator $n lints ok" || { no "lint of $n (rc=$RC)"; shown; }
done
python3 -I - "$ROOT/lib" "$SH" <<'PY' >"$T/o" 2>&1; rc=$?
import json, os, sys
sys.path.insert(0, sys.argv[1])
import medium as M
schema = json.load(open(os.path.join(sys.argv[1], "generator-schema.json")))
probs = M.schema_problems(schema, schema)
loose = []
def walk(n, at):
    if isinstance(n, dict):
        if n.get("type") == "object" and "properties" in n and n.get("additionalProperties") is not False:
            loose.append(at)
        for k, v in n.items():
            walk(v, at + "." + k)
    elif isinstance(n, list):
        for i, v in enumerate(n):
            walk(v, "%s[%d]" % (at, i))
walk(schema, "")
print("problems", probs, "open objects", loose)
sys.exit(0 if not probs and not loose else 1)
PY
[ "$rc" = 0 ] && ok "the schema of generator.json uses only the subset the validator reads and closes every object" || no "generator-schema.json: $(cat "$T/o")"
for n in $NAMES; do
  [ "$(ls -A "$SH/$n")" = generator.json ] && jq -e --arg n "$n" '.name == $n and .schema == 2' "$SH/$n/generator.json" >/dev/null \
    && ok "$n is a directory of generator.json alone, named as its directory" || no "layout of $n"
done

# --- 2. seeding: a generator is a pack of the library like a skill, planned, approved by content hash and stored under generators/
fresh
run "$DA" packs seed
{ [ "$RC" = 0 ] && has '^add +generator flux-3-1 \(content [0-9a-f]{16}\)  compatible_providers any' && has '^add +generator gpt-image-2-6-flare \(content [0-9a-f]{16}\)' \
  && [ ! -e "$LIB/generators" ]; } \
  && ok "the seed plan shows each shipped generator with kind generator and its content hash, and planning stores nothing" || { no "seed plan (rc=$RC)"; shown; }
TOK=$(tok_of <<<"$OUT")
run "$DA" packs seed --plan "$TOK" --approved "test go-ahead"
{ [ "$RC" = 0 ] && has '^seeded generator flux-3-1 \(content [0-9a-f]{16}\)' && [ -f "$LIB/generators/flux-3-1/generator.json" ] && [ -f "$LIB/generators/gpt-image-2-6-flare/.pack.json" ]; } \
  && ok "the apply stores each generator under generators/ with its record" || { no "seed apply (rc=$RC)"; shown; }
rec=$LIB/generators/flux-3-1/.pack.json
{ [ "$(jq -r .kind "$rec")" = generator ] && [ "$(jq -r .sha256 "$rec")" = "$(python3 -I "$ROOT/lib/packs_check.py" hash "$LIB/generators/flux-3-1")" ] && [ "$(jq -r .shipped "$rec")" = "$(jq -r .sha256 "$rec")" ] \
  && [ "$(jq -r .compatible_providers[0] "$rec")" = any ] && [ "$(jq -r '.exec // [] | length' "$rec")" = 0 ]; } \
  && ok "the record says kind generator, approves the content hash and names no executable" || no "generator record: $(cat "$rec")"
jq -s -e 'map(select(.verb=="packs-seed" and (.detail|test(" generator gpt-image-2-6-flare ")))) | length == 1' "$T/s/audit.log" >/dev/null && ok "the seed of each generator is in the audit log" || no "audit lines: $(cat "$T/s/audit.log")"
run "$DA" packs seed
{ [ "$RC" = 0 ] && has '^current +generator flux-3-1$' && has 'nothing to seed'; } && ok "a second plan finds the generators current" || { no "second seed plan (rc=$RC)"; shown; }
fresh
run "$DA" packs seed --install
{ [ "$RC" = 0 ] && has '^seeded generator flux-3-1 ' && [ -d "$LIB/generators/gpt-image-2-6-flare" ]; } && ok "seed --install adds the generators without a token" || { no "seed --install (rc=$RC)"; shown; }
{ [ "$(ls "$LIB/generators" | wc -l)" = "$(jq '[.packs[] | select(.kind=="generator")] | length' "$ROOT/packs/baseline.json")" ] \
  && [ "$(jq -r '.packs[] | select(.kind=="generator") | .name' "$ROOT/packs/baseline.json" | sort)" = "$(ls "$SH" | sort)" ] \
  && [ -z "$(for f in "$LIB"/generators/*/.pack.json; do jq -e '.compatible_providers == ["any"]' "$f" >/dev/null || echo bad; done)" ]; } \
  && ok "the baseline lists exactly the generators of packs/generators, and the library holds each of them" || no "baseline and library differ"
# a name is unique across the kinds of pack
jq '.packs += [{"kind":"skill","name":"flux-3-1","propose":"a name in use","compatible_providers":["any"]}]' "$ROOT/packs/baseline.json" > "$T/tool/packs/baseline.json"
fresh; run "$DA" packs seed
{ [ "$RC" = 1 ] && has 'names the pack flux-3-1 more than once'; } && ok "a skill and a generator of one name are refused before anything is planned" || { no "duplicate name (rc=$RC)"; shown; }
cp "$ROOT/packs/baseline.json" "$T/tool/packs/baseline.json"

# --- 3. the read verbs
fresh; "$DA" packs seed --install >/dev/null 2>&1
run "$DA" generator list
{ [ "$RC" = 0 ] && has '^flux-3-1 +1\.0\.0 +image +image +conditional +approved +FLUX 3\.1 Quality' && has '^gpt-image-2-6-flare +1\.0\.0 +image +token +go +approved '; } \
  && ok "generator list shows each generator with its version, modality, unit, rights decision and approval" || { no "generator list (rc=$RC)"; shown; }
run "$DA" generator show flux-3-1
{ [ "$RC" = 0 ] && has '^approval: approved \(content [0-9a-f]{16}; origin baseline ' && has 'hosts api\.bfl\.ai' && has '^credential: bfl ' \
  && has '^price table: estimate as of 2026-12-08, USD, source https://bfl\.ai/pricing \(accessed 2026-12-08\)' && has 'it is never a cap and never what a call cost' \
  && has '^  per_image +0\.030' && has 'promotion until 2026-12-17, not in the estimate' && has 'not verified \(no real call yet\)' \
  && has '^units: enforced image .*per_image with images_per_request 1' && has '^usage report .*money not reported, so cents stay an estimate' \
  && has 'concurrency 24' && has 'references 10' && has 'C2PA\) expected, watermark invisible-pixel' \
  && has 'training licence: on what you send licensed, on what comes back licensed' && has '^rights decision: conditional \(decided 2026-12-08\)' \
  && has '^  condition: .*under 18' && has 'accessed 2026-12-08' && has '^recorded for each item: .*plan_tier'; } \
  && ok "generator show prints the price table as an estimate with its date and source, the units, the terms and the rights decision with its conditions" || { no "show flux-3-1 (rc=$RC)"; echo "$OUT" | sed 's/^/       | /' | head -50; }
run "$DA" generator show gpt-image-2-6-flare
{ [ "$RC" = 0 ] && has '^price table: estimate as of 2026-12-08, USD' && has '^  per_million_image_output_tokens +30' && has '^  per_million_text_input_tokens +5' && has '^  per_million_image_input_tokens +8' \
  && has 'usage\.input_tokens_details\.image_tokens' && has 'watermark synthid' && has 'training licence: on what you send opt-in' && has '^rights decision: go ' \
  && has 'disclosed in the book' && has 'per_million_tokens with input_tokens counted-before-call, max_output_tokens 8192'; } \
  && ok "generator show of the token-priced generator prints its token prices, usage fields and decision go" || { no "show gpt-image-2-6-flare (rc=$RC)"; echo "$OUT" | sed 's/^/       | /' | head -50; }
run "$DA" generator show nosuch
{ [ "$RC" = 1 ] && has 'no generator nosuch in the library'; } && ok "generator show of an unknown generator exits 1" || { no "show unknown (rc=$RC)"; shown; }
run "$DA" generator show ../flux
[ "$RC" = 2 ] && ok "a name that is no pack name is a usage error" || { no "show ../flux (rc=$RC)"; shown; }
run "$DA" generator list --json
[ "$RC" = 2 ] && ok "generator list takes no --json (exit 2)" || { no "list --json (rc=$RC)"; shown; }
run "$DA" generator render flux-3-1
[ "$RC" = 2 ] && ok "a verb that does not exist is a usage error (there is no render here)" || { no "render (rc=$RC)"; shown; }
run "$DA" generator --help
{ [ "$RC" = 0 ] && has '^  qargi generator lint DIR' && has 'estimate'; } && ok "qargi generator --help describes the verbs" || { no "generator --help (rc=$RC)"; shown; }
run "$DA" generator show --help
{ [ "$RC" = 0 ] && has 'qargi generator show NAME' && has 'estimate'; } && ok "qargi generator show --help says the price table is an estimate" || { no "generator show --help (rc=$RC)"; shown; }

# --- 4. the validator: a valid pack, and each refusal
case_n=0
refused() { # rule what edit...: a copy of the flux pack, changed by the edit (run in the copy), breaks RULE and is refused
  local rule=$1 what=$2; shift 2
  case_n=$((case_n + 1)); local d=$T/lint$case_n/flux-3-1
  rm -rf "$T/lint$case_n"; mkdir -p "$T/lint$case_n"; cp -r "$SH/flux-3-1" "$d"
  (cd "$d" && eval "$*")
  run "$DA" generator lint "$d"
  { [ "$RC" = 1 ] && has "\[$rule\]" && has "refused \[generator-invalid\] generator lint: the generator pack flux-3-1 breaks [a-z-]+ in" && has '^generator lint: fail'; } \
    && ok "refused: $what ($rule)" || { no "not refused as $rule: $what (rc=$RC)"; shown; }
}
gj() { jq "$1" generator.json > g.tmp && mv g.tmp generator.json; }
# an unknown field, at every level
refused schema "an unknown field at the top" "gj '.extra = 1'"
refused schema "an unknown field inside service" "gj '.service.extra = 1'"
refused schema "an unknown field inside a model" "gj '.models[0].extra = 1'"
refused schema "an unknown field inside the worst case" "gj '.units.worst_case.extra = 1'"
refused schema "an unknown field inside a list price" "gj '.price_table.list_prices[0].extra = 1'"
refused schema "an unknown field inside a usage field" "gj '.usage_report.fields[0].extra = 1'"
refused schema "an unknown field inside the rate" "gj '.limits.rate.extra = 1'"
refused schema "an unknown field inside a term" "gj '.terms.commercial_use.extra = 1'"
refused schema "an unknown field inside a source" "gj '.terms.opt_out.sources[0].extra = 1'"
refused schema "an unknown field inside the egress" "gj '.egress.extra = 1'"
refused schema "a field missing" "gj 'del(.provenance)'"
# a value that looks like a secret, and a key that names a credential
KEY=sk-ant-; KEY+=api03-abcdefghijklmnopqrstuvwxyz   # in two parts: tests/test_tree_clean.py refuses the start of a key in a file
refused credential-field "a credential reference that holds a secret" "gj '.credential.credential_ref = \"$KEY\"'"
refused credential-field "a credential reference that holds the key of a service" "gj '.credential.credential_ref = \"sk-proj-abcdefghijklmnopqrstuvwxyz1234\"'"
refused credential-field "a service key in a model id, which the schema check would quote" "gj '.modality = \"sk-proj-abcdefghijklmnopqrstuvwxyz1234\"'"
refused credential-field "a secret in a description" "gj '.description = \"AKIA0123456789ABCDEF\"'"
refused credential-field "a bearer token in a note" "gj '.service.notes = [\"Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123\"]'"
refused credential-field "an api_key field" "gj '.credential.api_key = \"x\"'"
refused credential-field "a token field of the secret kind" "gj '.service.access_token = \"x\"'"
refused credential-field "a password field" "gj '.service.password = \"x\"'"
refused credential-field "a credential_ref outside credential" "gj '.service.credential_ref = \"bfl\"'"
refused schema "a credential reference that is no name" "gj '.credential.credential_ref = \"BFL key with spaces\"'"
# a generator never sets a cap or accepts an output
refused own-cap "a cap field" "gj '.limits.cap = 100'"
refused own-cap "a max_units field" "gj '.units.max_units = 100'"
refused own-cap "a budget field" "gj '.budget = 5'"
refused own-cap "a spend field in the price table" "gj '.price_table.spending = \"5\"'"
refused own-cap "a cents field" "gj '.price_table.max_cents = 100'"
refused own-acceptance "an auto_accept field" "gj '.auto_accept = true'"
refused own-acceptance "an acceptance field" "gj '.rights_decision.acceptance = \"owner\"'"
refused own-acceptance "an approved field" "gj '.approved = true'"
# a source without its date, or with a place that carries a key
refused schema "a model source without its date" "gj 'del(.models[0].source.accessed)'"
refused schema "the price table source without its date" "gj 'del(.price_table.source.accessed)'"
refused schema "a term source without its date" "gj 'del(.terms.training_licence.sources[0].accessed)'"
refused schema "a term source whose date is null" "gj '.terms.commercial_use.sources[0].accessed = null'"
refused schema "a source date that is no date" "gj '.provenance.sources[0].accessed = \"last week\"'"
refused schema "a term without a source" "gj '.terms.children_content.sources = []'"
refused schema "a price table without its date" "gj 'del(.price_table.as_of)'"
refused schema "a source address with a query" "gj '.price_table.source.url = \"https://bfl.ai/pricing?key=abc\"'"
refused schema "a source address that is not https" "gj '.price_table.source.url = \"http://bfl.ai/pricing\"'"
refused schema "a price table that is not an estimate" "gj '.price_table.estimate_only = false'"
# hosts are exact hostnames
refused schema "a host with a scheme" "gj '.service.hosts = [\"https://api.bfl.ai\"]'"
refused schema "a host with a wildcard" "gj '.service.hosts = [\"*.bfl.ai\"]'"
refused schema "a host with a port" "gj '.service.hosts = [\"api.bfl.ai:443\"]'"
refused schema "a host that is an address" "gj '.service.hosts = [\"127.0.0.1\"]'"
refused schema "a host with a path" "gj '.service.hosts = [\"api.bfl.ai/v1\"]'"
refused schema "no host" "gj '.service.hosts = []'"
# the units, the worst case and the price table agree
refused units "an enforced unit the modality does not have" "gj '.modality = \"audio\"'"
refused units "an enforced unit its formula does not compute" "gj '.units.enforced = \"token\"'"
refused units "a formula without the field that bounds it" "gj 'del(.units.worst_case.images_per_request)'"
refused units "a formula with the field of another" "gj '.units.worst_case.max_output_tokens = 10'"
refused price-table "a formula whose price is missing" "gj '.price_table.list_prices[0].name = \"per_character\"'"
refused price-table "a price named twice" "gj '.price_table.list_prices += [.price_table.list_prices[0]]'"
refused price-table "a promotion that ended before the table was read" "gj '.price_table.promotions[0].ends = \"2026-01-01\"'"
refused schema "a price that is not a decimal text" "gj '.price_table.list_prices[0].amount = 0.03'"
# the rights decision agrees with the terms, and each item records what a sale needs
refused rights-decision "a conditional decision without conditions" "gj '.rights_decision.conditions = []'"
refused rights-decision "a decision of go on terms that forbid commercial use" "gj '.rights_decision.decision = \"go\" | .terms.commercial_use.allowed = \"no\"'"
refused rights-decision "terms that forbid commercial use under a decision other than no-go" "gj '.terms.commercial_use.allowed = \"no\"'"
refused schema "a decision that is no decision" "gj '.rights_decision.decision = \"maybe\"'"
refused record "an item that does not record the plan tier" "gj '.record_per_item -= [\"plan_tier\"]'"
refused record "an item that does not record when the terms were read" "gj '.record_per_item -= [\"terms_accessed\"]'"
# the pack
refused name "a name that is not the pack's" "gj '.name = \"other\"'"
refused layout "a file beside generator.json" "printf 'x' > README.md"
refused undeclared-exec "an executable generator.json" "chmod 755 generator.json"
refused layout "a directory of checks" "mkdir checks && printf 'x' > checks/run"
refused plain-text "a bidi control in a text (escaped in the file)" "gj '.description = \"a\\u202eb\"'"
refused plain-text "a zero width character in a note" "gj '.service.notes = [\"a\\u200bb\"]'"
refused schema "a file that is not JSON" "printf 'not json' > generator.json"

# the one reference by name is allowed where the schema puts it, and a price or a token count is no secret and no cap: the shipped packs hold both
jq -e '.credential.credential_ref and (.units.worst_case.max_output_tokens // 1) and (.price_table.list_prices | length > 0)' "$SH/gpt-image-2-6-flare/generator.json" >/dev/null \
  && ok "the shipped token-priced pack holds a credential reference, prices and max_output_tokens, and none is refused" || no "shipped pack fields"
# a refused finding never quotes the secret
d=$T/lintsecret/flux-3-1; rm -rf "$T/lintsecret"; mkdir -p "$T/lintsecret"; cp -r "$SH/flux-3-1" "$d"
(cd "$d" && gj ".credential.credential_ref = \"$KEY\"")
run "$DA" generator lint "$d"
{ [ "$RC" = 1 ] && ! has 'abcdefghijklmnopqrstuvwxyz'; } && ok "a finding about a secret never quotes it"
(cd "$d" && gj '.modality = "sk-proj-abcdefghijklmnopqrstuvwxyz1234"')
run "$DA" generator lint "$d"
{ [ "$RC" = 1 ] && ! has 'abcdefghijklmnopqrstuvwxyz'; } && ok "nor does a finding of the schema check quote the key of a service" || { no "a service key was quoted (rc=$RC)"; shown; } || { no "a secret was quoted (rc=$RC)"; shown; }
run "$DA" generator lint "$T/nosuch/flux-3-1"
[ "$RC" = 1 ] && ok "lint of a directory that is not there is refused" || { no "lint of a missing directory (rc=$RC)"; shown; }
run "$DA" generator lint "$SH/flux-3-1" --name other
{ [ "$RC" = 1 ] && has '\[name\]'; } && ok "lint --name checks the name of the pack" || { no "lint --name (rc=$RC)"; shown; }
run "$DA" generator lint
[ "$RC" = 2 ] && ok "lint without a directory is a usage error" || { no "lint without DIR (rc=$RC)"; shown; }

# --- 5. a pack that breaks a rule shows no field, in list and show; one that moved from its approval is drift
fresh; "$DA" packs seed --install >/dev/null 2>&1
jq ".credential.credential_ref = \"$KEY\"" "$LIB/generators/flux-3-1/generator.json" > "$T/g.tmp" && cp "$T/g.tmp" "$LIB/generators/flux-3-1/generator.json"
run "$DA" generator list
{ [ "$RC" = 0 ] && has '^flux-3-1 +\? +\? +\? +\? +drift +invalid: [0-9]+ findings? \(qargi generator show flux-3-1\)' && ! has 'abcdefghijklmnopqrstuvwxyz'; } && ok "list shows an invalid pack by its approval and its findings, and no field" || { no "list of an invalid pack (rc=$RC)"; shown; }
run "$DA" generator show flux-3-1
{ [ "$RC" = 1 ] && has '^approval: drift ' && has '^invalid: generator\.json \[credential-field\]' && ! has 'abcdefghijklmnopqrstuvwxyz' && ! has '^price table'; } \
  && ok "show of an invalid pack prints the findings, no field and exit 1" || { no "show of an invalid pack (rc=$RC)"; shown; }
fresh; "$DA" packs seed --install >/dev/null 2>&1
jq '.version = "1.0.1"' "$LIB/generators/flux-3-1/generator.json" > "$T/g.tmp" && cp "$T/g.tmp" "$LIB/generators/flux-3-1/generator.json"
run "$DA" generator list
{ [ "$RC" = 0 ] && has '^flux-3-1 +1\.0\.1 .* drift ' && has '^gpt-image-2-6-flare .* approved '; } && ok "list shows a generator whose content moved from its approval as drift" || { no "drift (rc=$RC)"; shown; }
run "$DA" packs seed
{ [ "$RC" = 0 ] && has '^kept +generator flux-3-1: edited in your library'; } && ok "a seed plan keeps a generator the user edited" || { no "seed of an edited generator (rc=$RC)"; shown; }

# --- 6. the read verbs change nothing, also in a member's run; the guard allows them and refuses every other generator verb
fresh; "$DA" packs seed --install >/dev/null 2>&1
before=$(snap)
for who in lead member; do
  env=(); [ "$who" = member ] && env=(QARGI_MEMBER_RUN=1)
  env "${env[@]}" "$DA" generator list >/dev/null 2>&1; r1=$?
  env "${env[@]}" "$DA" generator show flux-3-1 >/dev/null 2>&1; r2=$?
  env "${env[@]}" "$DA" generator lint "$SH/gpt-image-2-6-flare" >/dev/null 2>&1; r3=$?
  [ "$r1$r2$r3" = 000 ] && ok "the read verbs work in a $who's run" || no "read verbs in a $who's run: $r1 $r2 $r3"
done
[ "$(snap)" = "$before" ] && ok "the read verbs change nothing in the configuration or the state" || { no "the read verbs changed the state"; diff <(echo "$before") <(snap) | head; }
E=$T/empty; QARGI_CONF=$E/c QARGI_STATE=$E/s "$DA" generator list >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && grep -q 'no generator packs in the library' "$T/o" && [ ! -e "$E" ]; } && ok "generator list on no library makes nothing" || no "empty list (rc=$rc): $(cat "$T/o")"
QARGI_ACTOR=lead-1:coord:alpha:1 "$DA" generator list >/dev/null 2>&1 && ok "a coordinator may run generator list" || no "coordinator generator list"
QARGI_ACTOR=lead-1:coord:alpha:1 "$DA" generator show flux-3-1 >/dev/null 2>&1 && ok "and generator show" || no "coordinator generator show"
guard() { jq -nc --arg c "$1" '{tool_name:"Bash", tool_input:{command:$c}, cwd:"/"}' | "$DA" __guard >/dev/null 2>&1; }
g=1; for c in "qargi generator list" "qargi generator show flux-3-1" "qargi generator lint .qargi-drafts/generators/flux-3-1" "qargi generator lint ./g --name flux-3-1" \
              "python3 -I lib/generator.py show flux-3-1" "python3 -I $T/tool/lib/generator.py lint ./g"; do
  guard "$c" || { g=0; no "the guard refused: $c"; }; done
[ "$g" = 1 ] && ok "the guard allows the read verbs of qargi generator"
g=1; for c in "qargi generator import ./flux" "qargi generator seal flux-3-1" "qargi generator link flux-3-1 --scope user" "qargi generator unlink flux-3-1 --scope user" "qargi generator remove flux-3-1" \
              "qargi generator update flux-3-1" "qargi generator render flux-3-1 book.json" "qargi generator call flux-3-1" "qargi packs seed" "qargi packs seed --install" \
              "v=seal; qargi generator \$v flux-3-1" "echo seal | xargs qargi generator" "echo list | xargs qargi generator" \
              "python3 -I $T/tool/lib/generator.py seal flux-3-1" "python3 -I $T/tool/lib/generator.py render flux-3-1"; do
  guard "$c" && { g=0; no "the guard allowed: $c"; }; done
[ "$g" = 1 ] && ok "the guard refuses every other generator verb, a built one, and packs seed, by name or through lib/generator.py"
guard "printf x > $LIB/generators/flux-3-1/generator.json" && no "the guard allowed a write into a library generator" || ok "the guard refuses a write into a generator of the library"

# --- 7. the broker rules generator-rules/1 (schema 2): the fixtures of the render broker's draft, each semantic check, and the packs that carry them
FX=$ROOT/tests/fixtures/media/generator-rules
python3 -I - "$ROOT/lib" "$FX" "$SH" <<'PY' >"$T/rules.out" 2>&1; rc=$?
import copy, json, os, sys
sys.path.insert(0, sys.argv[1])
import generator as G
fx, sh = sys.argv[2], sys.argv[3]
sup = json.load(open(os.path.join(fx, "supported.json")))
uns = json.load(open(os.path.join(fx, "unsupported.json")))
big = 2 ** 53


def say(ok, label, why=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else ": " + why))


def texts(g):
    return [f["text"] for f in G.rules_findings(g)]


say(texts(sup) == [], "the supported fixture of the broker passes the rules", "; ".join(texts(sup)))
t = texts(uns)
say(len(t) == 1 and t[0].startswith("PACK_UNSUPPORTED: units.derivation.kind"), "the unsupported fixture (an unknown derivation kind) is refused with PACK_UNSUPPORTED", "; ".join(t))
say(all(f["rule"] == "rules" for f in G.rules_findings(uns)), "its finding is of the rule rules")


def f(g, name):
    return g["request"]["fields"][name]


def chain(*steps):
    def run(g):
        for s in steps:
            s(g)
    return run


def put(path, value):                              # set a dotted path ("request.fields.width.params.maximum")
    def run(g):
        *head, last = path.split(".")
        for k in head:
            g = g[k]
        g[last] = value
    return run


def drop(path):
    def run(g):
        *head, last = path.split(".")
        for k in head:
            g = g[k]
        del g[last]
    return run


# (label, mutation, what the finding says)
CASES = [
    # the version, the kinds, the types and the parameters
    ("an unknown rules version", put("rules", "generator-rules/2"), "rules \"generator-rules/2\" is not a version"),
    ("an unknown request kind", put("request.kind", "form-data/1"), "request.kind"),
    ("an unknown usage kind", put("usage.kind", "totals/1"), "usage.kind"),
    ("an unknown operation kind", put("operation.kind", "sync/1"), "operation.kind"),
    ("an unknown zero-charge kind", put("zero_charge.kind", "header/1"), "zero_charge.kind"),
    ("an unknown field type", put("request.fields.seed.type", "boolean"), "is not a field type"),
    ("an unknown parameter of a string field", put("request.fields.prompt.params.pattern", "x"), "params.pattern is not a parameter"),
    ("an unknown parameter of an integer field", put("request.fields.seed.params.step", 2), "params.step is not a parameter"),
    ("an unknown parameter of an enum field", put("request.fields.output_format.params.default", "png"), "params.default is not a parameter"),
    ("an unknown parameter of a references field", put("request.fields.reference_images.params.formats", []), "params.formats is not a parameter"),
    ("a string field without min_length", drop("request.fields.prompt.params.min_length"), "params.min_length is missing"),
    ("a string field without max_length", drop("request.fields.prompt.params.max_length"), "params.max_length is missing"),
    ("an integer field without minimum", drop("request.fields.seed.params.minimum"), "params.minimum is missing"),
    ("an integer field without maximum", drop("request.fields.seed.params.maximum"), "params.maximum is missing"),
    ("an enum field without values", drop("request.fields.output_format.params.values"), "params.values is missing"),
    ("a references field without max_items", drop("request.fields.reference_images.params.max_items"), "params.max_items is missing"),
    ("a references field without max_item_bytes", drop("request.fields.reference_images.params.max_item_bytes"), "params.max_item_bytes is missing"),
    ("a references field without media_types", drop("request.fields.reference_images.params.media_types"), "params.media_types is missing"),
    ("a string field whose min_length is above its max_length", put("request.fields.prompt.params.min_length", 3000), "min_length 3000 is above max_length"),
    ("a string field whose max_length is no whole number", put("request.fields.prompt.params.max_length", 1.5), "params.max_length is 1.5"),
    ("an integer field whose minimum is above its maximum", put("request.fields.seed.params.minimum", 5000000000), "minimum 5000000000 is above maximum"),
    ("an integer field whose multiple_of is 0", put("request.fields.width.params.multiple_of", 0), "params.multiple_of is 0"),
    ("an integer field whose maximum is beyond the wire", put("request.fields.seed.params.maximum", big), "params.maximum is %d" % big),
    ("an enum field with no value", put("request.fields.output_format.params.values", []), "not a non-empty list of unique strings"),
    ("an enum field with a value twice", put("request.fields.output_format.params.values", ["png", "png"]), "not a non-empty list of unique strings"),
    ("an enum field with a value that is no string", put("request.fields.output_format.params.values", ["png", 1]), "not a non-empty list of unique strings"),
    ("a references field whose max_items is negative", put("request.fields.reference_images.params.max_items", -1), "params.max_items is -1"),
    ("a references field whose max_item_bytes is 0", put("request.fields.reference_images.params.max_item_bytes", 0), "params.max_item_bytes is 0"),
    ("a references field whose magic is 17 bytes", put("request.fields.reference_images.params.media_types", {"image/png": "00" * 17}), "1 to 16 bytes of lowercase hex magic"),
    ("a references field whose magic is empty", put("request.fields.reference_images.params.media_types", {"image/png": ""}), "1 to 16 bytes of lowercase hex magic"),
    ("a references field whose magic is not hex", put("request.fields.reference_images.params.media_types", {"image/png": "zz"}), "1 to 16 bytes of lowercase hex magic"),
    ("a field with a name the rules do not read", chain(lambda g: g["request"]["fields"].update({"Bad-Name": copy.deepcopy(f(g, "seed"))})), "a field name is lowercase"),
    ("no request field at all", chain(put("request.fields", {}), put("request.reference_fields", [])), "lists no field"),
    # the fields the rules refer to must fit
    ("a count field that is no integer field", put("units.derivation.count_field", "prompt"), "count_field prompt is not a required integer field"),
    ("a width field that is not in the request", put("units.derivation.width_field", "nowhere"), "width_field nowhere is not a required integer field"),
    ("a height field that is optional", put("request.fields.height.required", False), "height_field height is not a required integer field"),
    ("a count field whose minimum is 0", put("request.fields.num_images.params.minimum", 0), "count_field num_images is not a required integer field with a minimum of at least 1"),
    ("a width field whose minimum is 0", put("request.fields.width.params.minimum", 0), "width_field width is not a required integer field with a minimum of at least 1"),
    ("a count maximum above units.max_per_request", put("units.max_per_request", 3), "maximum 4 of num_images is above units.max_per_request (3)"),
    ("a format field that is no enum", put("request.format_field", "prompt"), "format_field prompt is not a required enum field"),
    ("a format field that is optional", put("request.fields.output_format.required", False), "format_field output_format is not a required enum field"),
    ("a format field with a value outside limits.output_formats", put("limits.output_formats", ["png"]), "allows jpeg, which is not in limits.output_formats"),
    ("a reference field that is no references field", put("request.reference_fields", ["reference_images", "prompt"]), "lists prompt, which is not a references field"),
    ("a reference field that is not in the request", put("request.reference_fields", ["reference_images", "nowhere"]), "lists nowhere, which is not a references field"),
    ("a references field that is in no list", put("request.reference_fields", []), "appears 0 times"),
    ("a references field that is listed twice", put("request.reference_fields", ["reference_images", "reference_images"]), "appears 2 times"),
    # usage
    ("a usage role twice", put("usage.fields", [{"role": "cost", "path": "a", "unit": "credits", "authoritative_phase": "ready"}, {"role": "cost", "path": "b", "unit": "credits", "authoritative_phase": "ready"}]), "names the role cost twice"),
    ("a usage path twice", put("usage.fields", [{"role": "cost", "path": "a", "unit": "credits", "authoritative_phase": "ready"}, {"role": "output-megapixels", "path": "a", "unit": "megapixels", "authoritative_phase": "ready"}]), "names the path a twice"),
    ("a usage role the rules do not read", put("usage.fields", [{"role": "tokens", "path": "a", "unit": "credits", "authoritative_phase": "ready"}]), "usage role tokens is not one"),
    ("a usage role in the wrong unit", put("usage.fields", [{"role": "cost", "path": "a", "unit": "megapixels", "authoritative_phase": "ready"}]), "usage role cost is reported in credits"),
    ("a usage field authoritative in another phase", put("usage.fields", [{"role": "cost", "path": "a", "unit": "credits", "authoritative_phase": "submit"}]), "authoritative in phase submit"),
    # the operation and the transport
    ("an unknown job id encoding", put("operation.job_id_encoding", "raw/1"), "operation.job_id_encoding"),
    ("a failed job that bills as nothing", put("operation.failed_billing", "free"), "operation.failed_billing"),
    ("a ready value among the pending values", put("operation.pending", ["Pending", "Ready"]), "also among the pending values"),
    ("a submit that is a GET", put("transport.submit.method", "GET"), "transport.submit.method is GET"),
    ("a poll that follows redirects", put("transport.poll.redirects", "follow"), "transport.poll.redirects is follow"),
    ("a submit the client retries", put("transport.submit.client_retries", 1), "transport.submit.client_retries is 1"),
    ("a fetch that is authenticated", put("transport.fetch.auth_header", "x-key"), "transport.fetch.auth_header"),
    ("a submit that is not authenticated", put("transport.submit.auth_header", None), "transport.submit.auth_header"),
    ("a fetch with a path", put("transport.fetch.path", "/x"), "transport.fetch.path is not read"),
    ("a submit without a path", drop("transport.submit.path"), "transport.submit.path is missing"),
    ("a poll without the query name of the job id", drop("transport.poll.query_name"), "transport.poll.query_name is missing"),
    ("a submit with a query name", put("transport.submit.query_name", "id"), "transport.submit.query_name is read for a poll only"),
    ("a credential of another kind", put("credential.kind", "oauth"), "credential.kind"),
    # the domains and the figures
    ("an integer domain that is empty", chain(put("request.fields.width.params.minimum", 257), put("request.fields.width.params.maximum", 257)), "no value lies in 257 to 257 in multiples of 16"),
    ("an integer domain whose minimum is above its maximum", put("request.fields.width.params.minimum", 4096), "minimum 4096 is above maximum 2048"),
    ("a pixel product of one image beyond 2^53-1", chain(put("request.fields.width.params.maximum", 2 ** 27), put("request.fields.height.params.maximum", 2 ** 27)), "the largest pixel product of one image"),
    ("a pixel product of a request beyond 2^53-1", chain(put("request.fields.width.params.maximum", 2 ** 26), put("request.fields.height.params.maximum", 2 ** 26)), "the largest pixel product of a request"),
    ("a derivable figure beyond 2^53-1", chain(put("request.fields.width.params.maximum", 2 ** 35), put("request.fields.height.params.maximum", 2 ** 35), put("units.derivation.tier_pixels", 1)), "the largest derivable figure"),
    # a missing field of the rules
    ("a pack with rules and no transport", drop("transport"), "transport is missing"),
    ("a pack with rules and no download hosts", drop("service.download_hosts"), "service.download_hosts is missing"),
    ("a pack with rules and no media types", drop("limits.media_types"), "limits.media_types is missing"),
    ("a pack with rules and no max_mp_tier", drop("limits.max_mp_tier"), "limits.max_mp_tier is missing"),
    ("a pack with rules and no max_output_bytes", drop("limits.max_output_bytes"), "limits.max_output_bytes is missing"),
    ("a pack with rules and no units.derivation", drop("units.derivation"), "units.derivation is missing"),
    ("a pack with rules and no units.max_per_request", drop("units.max_per_request"), "units.max_per_request is missing"),
]
for label, mutate, says in CASES:
    g = copy.deepcopy(sup)
    mutate(g)
    t = texts(g)
    say(any(x.startswith("PACK_UNSUPPORTED: ") and says in x for x in t), "refused as PACK_UNSUPPORTED: " + label, "wanted %r in %r" % (says, t))
# a pack without rules carries none of the rule fields: they are no failure of the rules, and no PACK_UNSUPPORTED
g = copy.deepcopy(sup)
del g["rules"]
t = texts(g)
say(len(t) == len(G.BROKER_FIELDS) and all("belongs to the broker rules" in x and "PACK_UNSUPPORTED" not in x for x in t), "rule fields without rules are refused, as no unsupported rule", str(t))
# the shipped FLUX pack states the rules of the fixture: the same kinds, fields, types, parameters, usage, operation, zero-charge rule and transport; only the figures of
# the bounds are narrowed to the pack's one image of about 1 megapixel, and the hosts are not the fixture's stand-ins
pk = json.load(open(os.path.join(sh, "flux-3-1", "generator.json")))
same = True
for path in ("rules", "usage", "operation", "zero_charge", "transport", "units.derivation", "credential.kind", "limits.media_types", "limits.max_output_bytes",
             "request.kind", "request.format_field", "request.reference_fields"):
    a, b = sup, pk
    for k in path.split("."):
        a, b = a[k], b[k]
    if a != b:
        same = False
        say(False, "the shipped flux-3-1 states %s as the fixture does" % path, "%r != %r" % (a, b))
say(same, "the shipped flux-3-1 states the rules of the fixture (kinds, usage, operation, zero-charge rule, transport, derivation, media types)")
fa, fb = sup["request"]["fields"], pk["request"]["fields"]
shape = set(fa) == set(fb) and all(fa[n]["type"] == fb[n]["type"] and fa[n]["required"] == fb[n]["required"] and set(fa[n]["params"]) == set(fb[n]["params"]) for n in fa)
say(shape, "and its request fields have the fixture's names, types, required flags and parameters")
same_params = all(fa[n]["params"] == fb[n]["params"] for n in ("prompt", "seed", "output_format", "reference_images")) and all(
    fa[n]["params"]["minimum"] == fb[n]["params"]["minimum"] and fa[n]["params"].get("multiple_of") == fb[n]["params"].get("multiple_of") for n in ("width", "height", "num_images"))
say(same_params, "with the fixture's parameters, but for the maxima of the image count and the size, narrowed to one image of about 1 megapixel")
say(pk["units"]["max_per_request"] == 1 and pk["limits"]["max_mp_tier"] == 1 and fb["num_images"]["params"]["maximum"] == 1
    and fb["width"]["params"]["maximum"] * fb["height"]["params"]["maximum"] == pk["units"]["derivation"]["tier_pixels"], "the narrowed bounds are one image of one tier, as the price table says")
say(pk["service"]["download_hosts"] == [] and pk["service"]["hosts"] == ["api.bfl.ai"], "the shipped pack lists no host it did not verify (the fixture's .invalid stand-ins are not copied)")
PY
{ [ "$rc" = 0 ] && ! grep -q '^FAIL' "$T/rules.out"; } || rc=1
while IFS= read -r line; do case $line in PASS\ *) ok "${line#PASS }";; FAIL\ *) no "${line#FAIL }";; *) no "rules check: $line";; esac; done <"$T/rules.out"
[ "$rc" = 0 ] || no "the broker rules check ended with an error (rc=$rc)"
[ "$(grep -c '^PASS refused as PACK_UNSUPPORTED' "$T/rules.out")" -ge 70 ] && ok "every semantic check of the rules has its negative case" || no "fewer than 70 negative cases ran"

# the lint of whole packs: schema 1 is retired, an unknown rule is PACK_UNSUPPORTED, and a pack without rules passes with a note
refused schema "a pack at schema 1" "gj '.schema = 1'"
has 'schema 1 is retired: move the pack to schema 2' && ok "a pack at schema 1 is told to move to schema 2" || { no "the schema 1 message"; shown; }
refused schema "an unknown schema number" "gj '.schema = 3'"
refused rules "a rules version this validator does not read" "gj '.rules = \"generator-rules/2\"'"
has 'PACK_UNSUPPORTED: rules "generator-rules/2" is not a version' && ok "a lint says PACK_UNSUPPORTED for an unknown rules version" || { no "PACK_UNSUPPORTED for the version"; shown; }
refused rules "an unknown derivation kind, whatever else the derivation says" "gj '.units.derivation = {\"kind\": \"per-second/1\", \"seconds_field\": \"duration\"}'"
has 'PACK_UNSUPPORTED: units.derivation.kind' && ok "a lint says PACK_UNSUPPORTED for an unknown kind" || { no "PACK_UNSUPPORTED for the kind"; shown; }
refused rules "an unknown parameter in the derivation" "gj '.units.derivation.rounding = \"up\"'"
has 'PACK_UNSUPPORTED: units.derivation.rounding: an unknown field' && ok "an unknown parameter of a rule object is PACK_UNSUPPORTED" || { no "PACK_UNSUPPORTED for the parameter"; shown; }
refused rules "an unknown parameter in the transport" "gj '.transport.poll.interval = 5'"
refused rules "an unknown parameter of a field" "gj '.request.fields.seed.params.step = 2'"
has 'PACK_UNSUPPORTED: request.fields.seed.params.step is not a parameter of a integer field' && ok "an unknown field parameter is PACK_UNSUPPORTED in a lint" || { no "PACK_UNSUPPORTED for a field parameter"; shown; }
refused rules "a ready value among the pending values" "gj '.operation.pending += [\"Ready\"]'"
refused rules "a references field left out of reference_fields" "gj '.request.reference_fields = []'"
refused rules "an empty integer domain" "gj '.request.fields.width.params |= (.minimum = 257 | .maximum = 257)'"
refused rules "a pixel product beyond 2^53-1" "gj '.request.fields.width.params.maximum = 4294967296 | .request.fields.height.params.maximum = 4294967296'"
refused rules "rule fields without rules" "gj 'del(.rules)'"
refused rules "a rule field missing" "gj 'del(.operation)'"
refused schema "a credential without its kind" "gj 'del(.credential.kind)'"
refused schema "a download host that is no exact hostname" "gj '.service.download_hosts = [\"*.example.invalid\"]'"
refused schema "a rule field of the wrong type" "gj '.units.max_per_request = \"one\"'"
refused schema "a media type that is no media type" "gj '.limits.media_types.png = \"png\"'"
refused schema "a transport step that is no known method" "gj '.transport.submit.method = \"TRACE\"'"
refused rules "an unknown field in a request field" "gj '.request.fields.seed.extra = 1'"
refused rules "an unknown field in a usage field" "gj '.usage.fields[0].extra = 1'"
refused rules "an unknown field in a zero-charge rule" "gj '.zero_charge.rules[0].extra = 1'"
refused rules "an unknown field in a transport step" "gj '.transport.fetch.extra = 1'"
# the header that carries the credential is a name the pack may hold, and no value
refused credential-field "a credential in the transport" "gj '.transport.submit.api_key = \"x\"'"
refused credential-field "a secret where the header name goes" "gj '.transport.submit.auth_header = \"sk-proj-abcdefghijklmnopqrstuvwxyz1234\"'"

run "$DA" generator lint "$SH/flux-3-1"
{ [ "$RC" = 0 ] && has '^note generator\.json: no download hosts: a result cannot be fetched through the broker' && has '^generator lint: ok$'; } \
  && ok "the shipped FLUX pack passes, with a note that no download host is listed" || { no "lint of flux-3-1 (rc=$RC)"; shown; }
run "$DA" generator lint "$SH/gpt-image-2-6-flare"
{ [ "$RC" = 0 ] && has '^note generator\.json: no broker rules: cannot be rendered through the broker$' && has '^generator lint: ok$'; } \
  && ok "the shipped pack the broker has no rules for passes, with the note that it cannot be rendered through the broker" || { no "lint of gpt-image-2-6-flare (rc=$RC)"; shown; }
case_n=$((case_n + 1)); d=$T/lint$case_n/flux-3-1; mkdir -p "$T/lint$case_n"; cp -r "$SH/flux-3-1" "$d"
(cd "$d" && gj '.service.download_hosts = ["download.example.invalid"]')
run "$DA" generator lint "$d"
{ [ "$RC" = 0 ] && ! has '^note ' && has '^generator lint: ok$'; } && ok "a pack with rules and a download host passes without a note" || { no "lint with a download host (rc=$RC)"; shown; }
case_n=$((case_n + 1)); d=$T/lint$case_n/gpt-image-2-6-flare; mkdir -p "$T/lint$case_n"; cp -r "$SH/gpt-image-2-6-flare" "$d"
(cd "$d" && gj '.zero_charge = {"kind": "status-and-field/1", "rules": []}')
run "$DA" generator lint "$d"
{ [ "$RC" = 1 ] && has '\[rules\].* zero_charge belongs to the broker rules' && has '^generator lint: fail'; } \
  && ok "a pack without rules that carries a rule field is refused" || { no "a rule field in a pack without rules (rc=$RC)"; shown; }

# show says what the pack states for the broker, or that it states none
fresh; "$DA" packs seed --install >/dev/null 2>&1
run "$DA" generator show flux-3-1
{ [ "$RC" = 0 ] && has '^broker rules: generator-rules/1 \(the pack carries no qualification state' && has 'request json-object/1: .*num_images integer' && has 'reference_images references \(optional\) up to 10' \
  && has 'units per-image-tier/1: for each image ceil\(width x height / 1048576\)' && has 'usage fields-at-phase/1: cost read at cost in phase ready' && has 'operation submit-poll-fetch/1: ready Ready' \
  && has 'transport: submit POST /v1/flux-3\.1-quality, poll GET /v1/get_result, fetch GET' && has 'result hosts none listed' && has 'note: no download hosts'; } \
  && ok "generator show prints the broker rules of the FLUX pack and the note on its download hosts" || { no "show flux-3-1 broker rules (rc=$RC)"; echo "$OUT" | sed 's/^/       | /' | head -30; }
run "$DA" generator show gpt-image-2-6-flare
{ [ "$RC" = 0 ] && has '^broker rules: none; no broker rules: cannot be rendered through the broker'; } \
  && ok "generator show says a pack without rules cannot be rendered through the broker" || { no "show gpt-image-2-6-flare broker rules (rc=$RC)"; shown; }

[ "$fail" = 0 ] && echo "all ok" || { echo "FAILED"; exit 1; }
