#!/usr/bin/env bash
# qargi generator: the generator pack format (a media service described as data), its one validator (lib/generator.py lint) and the read-only verbs
# list, show and lint. The tool is copied to a temporary directory (copy_tool) with the generators it ships. Covers: both shipped packs lint ok and
# say what the reports found (units, estimated prices with their date, rights decision with conditions, terms with address and date), each refusal of the
# validator (an unknown field at every level, a value that looks like a secret, a source without its date, a cap or an acceptance a pack gives itself, a host that
# is no exact hostname, a unit the formula does not fit, a decision its terms do not support, a record without the plan tier, an extra or executable file),
# show printing the price table as an estimate, the guard allowing the read verbs and refusing every other generator verb, no change of state from
# the read verbs, and the seed plan, apply and library holding the kind. Offline, hermetic: no call is made and no credential is read.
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
  [ "$(ls -A "$SH/$n")" = generator.json ] && jq -e --arg n "$n" '.name == $n and .schema == 1' "$SH/$n/generator.json" >/dev/null \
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
{ [ "$(jq -r .kind "$rec")" = generator ] && [ "$(jq -r .sha256 "$rec")" = "$(python3 -I lib/packs_check.py hash "$LIB/generators/flux-3-1")" ] && [ "$(jq -r .shipped "$rec")" = "$(jq -r .sha256 "$rec")" ] \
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
refused credential-field "a credential reference that holds a secret" "gj '.credential.credential_ref = \"sk-ant-api03-abcdefghijklmnopqrstuvwxyz\"'"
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
(cd "$d" && gj '.credential.credential_ref = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz"')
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
jq '.credential.credential_ref = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz"' "$LIB/generators/flux-3-1/generator.json" > "$T/g.tmp" && cp "$T/g.tmp" "$LIB/generators/flux-3-1/generator.json"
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

[ "$fail" = 0 ] && echo "all ok" || { echo "FAILED"; exit 1; }
