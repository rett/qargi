#!/usr/bin/env bash
# qargi medium: the medium pack format, its one validator (lib/medium.py lint) and the read-only verbs list, show, check and lint. The tool is
# copied to a temporary directory with fixture media (tests/fixtures/media) and their baseline manifest, seeded with qargi packs seed, so the
# shipped text is under the test's control. Covers: a valid pack, each refusal of the validator, a good spec passing every check and each bad one
# failing the right check (the shipped storybook too, section 9), the output never using the word a code check earns, the guard allowing the read verbs and refusing any other, and no
# state change from the read verbs. Section 10: the judge (medium judge, judge-record, judged), with the answer of a fake judge written into a prepared
# read-only run (no model is called): judged pass, block and uncalibrated, each refused answer, the member refused and the append-only judge log. Offline, hermetic.
# Run: bash tests/test_medium.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
FX=$ROOT/tests/fixtures/media
JK="python3 -I $ROOT/lib/jsonkind.py"

# The tool under test: a copy of the tool (copy_tool: roles and contract are in it, a judge's run is prepared from the copy in section 10),
# whose packs are replaced by the fixture media, their manifest and the skill rules.
copy_tool "$ROOT" "$T/tool"
rm -rf "$T/tool/packs"; mkdir -p "$T/tool/packs/media"
cp packs/skill-rules.json "$T/tool/packs/"
cp -r "$FX/tale" "$FX/tale-exec" "$T/tool/packs/media/"
# tale-escape: the executable check of tale-exec made to write outside its scratch (a file of the test's own directory, by its absolute path):
# approved like any, it must still never run, as no runner here hides the host's files
cp -r "$FX/tale-exec" "$T/tool/packs/media/tale-escape"
jq '.name = "tale-escape"' "$FX/tale-exec/medium.json" > "$T/tool/packs/media/tale-escape/medium.json"
printf '#!/bin/sh\necho reached > "%s/escaped"\nexit 0\n' "$T" > "$T/tool/packs/media/tale-escape/checks/title-offline"
jq -n '{schema:1,packs:([("tale","tale-exec","tale-escape") | {kind:"medium",name:.,propose:"a short tale",compatible_providers:["any"]}])}' > "$T/tool/packs/baseline.json"
DA=$T/tool/bin/qargi
fresh() { rm -rf "$T/c" "$T/s"; export QARGI_CONF=$T/c QARGI_STATE=$T/s; mkdir -p "$T/c/projects" "$T/s"; LIB=$T/c/packs; }
run() { OUT=$("$@" 2>&1); RC=$?; }
has() { grep -Eq -- "$1" <<<"$OUT"; }
shown() { echo "$OUT" | head -12 | sed 's/^/       | /'; }
snap() { (cd "$T" && find c s -printf '%p %s %m %T@\n' | LC_ALL=C sort && find c s -type f -exec sha256sum {} + | LC_ALL=C sort); }
noword() { ! grep -qi 'verified' <<<"$OUT"; }

# --- 1. seeding: a medium is a pack of the library like a skill, planned, approved by content hash and stored under media/
fresh
run "$DA" packs seed
{ [ "$RC" = 0 ] && has '^add +medium tale \(content [0-9a-f]{16}\)  compatible_providers any' && has '^add +medium tale-exec ' && [ ! -e "$LIB/media" ]; } \
  && ok "the seed plan adds each shipped medium with its content hash, and planning stores nothing" || { no "seed plan (rc=$RC)"; shown; }
TOK=$(tok_of <<<"$OUT")
run "$DA" packs seed --plan "$TOK" --approved "test go-ahead"
{ [ "$RC" = 0 ] && has '^seeded medium tale \(content [0-9a-f]{16}\)' && [ -f "$LIB/media/tale/medium.json" ] && [ -f "$LIB/media/tale/.pack.json" ]; } \
  && ok "the apply stores each medium under media/ with its record" || { no "seed apply (rc=$RC)"; shown; }
rec=$LIB/media/tale/.pack.json
{ [ "$(jq -r .kind "$rec")" = medium ] && [ "$(jq -r .sha256 "$rec")" = "$(python3 -I lib/packs_check.py hash "$LIB/media/tale")" ] && [ "$(jq -r .shipped "$rec")" = "$(jq -r .sha256 "$rec")" ] \
  && [ "$(jq -c .exec "$LIB/media/tale-exec/.pack.json")" = '["checks/title-offline"]' ]; } \
  && ok "the record says kind medium, approves the content hash and names the executable check" || no "medium record: $(cat "$rec")"
jq -s -e 'map(select(.verb=="packs-seed" and (.detail|test(" medium tale-exec ")))) | length == 1' "$T/s/audit.log" >/dev/null && ok "the seed of each medium is in the audit log" || no "audit lines: $(cat "$T/s/audit.log")"
run "$DA" packs seed
{ [ "$RC" = 0 ] && has '^current +medium tale$' && has 'nothing to seed'; } && ok "a second plan finds the media current" || { no "second seed plan (rc=$RC)"; shown; }
fresh
run "$DA" packs seed --install
{ [ "$RC" = 0 ] && has '^seeded medium tale ' && [ -d "$LIB/media/tale-exec" ]; } && ok "seed --install adds the media without a token" || { no "seed --install (rc=$RC)"; shown; }

# --- 2. the read verbs
run "$DA" medium list
{ [ "$RC" = 0 ] && has '^tale +0\.1\.0 +patch +approved +A test medium' && has '^tale-exec '; } && ok "medium list shows each medium with its version, mode and approval" || { no "medium list (rc=$RC)"; shown; }
run "$DA" medium show tale
{ [ "$RC" = 0 ] && has '^approval: approved \(content [0-9a-f]{16}; origin baseline ' && has '^  page-count +gate +built in count: pages has 2 to 4 items' \
  && has '^  reading-level +report ' && has 'anchors 1 pass and 1 block' && has '^acceptance: by the owner only' && has '^egress .*only pages\[\]\.narration_text may leave' \
  && has '^states: checked .*judged .*accepted' && noword; } && ok "medium show describes the checks, the judge, acceptance, egress and the three states" || { no "medium show (rc=$RC)"; shown; }
run "$DA" medium show nosuch
{ [ "$RC" = 1 ] && has 'no medium nosuch in the library'; } && ok "medium show of an unknown medium exits 1" || { no "show unknown (rc=$RC)"; shown; }
run "$DA" medium show ../tale
[ "$RC" = 2 ] && ok "a name that is no pack name is a usage error" || { no "show ../tale (rc=$RC)"; shown; }
run "$DA" medium list --json
[ "$RC" = 2 ] && ok "medium list takes no --json (exit 2)" || { no "list --json (rc=$RC)"; shown; }
run "$DA" medium --help
{ [ "$RC" = 0 ] && has '^  qargi medium check NAME SPEC_FILE' && has 'checked'; } && ok "qargi medium --help describes the verbs and the states" || { no "medium --help (rc=$RC)"; shown; }
run "$DA" medium check --help
{ [ "$RC" = 0 ] && has 'qargi-medium-check'; } && ok "qargi medium check --help names its document" || { no "medium check --help (rc=$RC)"; shown; }
run "$DA" help json qargi-medium-check
{ [ "$RC" = 0 ] && has 'checked' && has 'judged'; } && ok "qargi help json lists the fields of qargi-medium-check" || { no "help json (rc=$RC)"; shown; }

# --- 3. a good spec passes every check
GOOD=$FX/tale-good.json
run "$DA" medium check tale "$GOOD"
{ [ "$RC" = 0 ] && has '^schema +pass' && has '^page-count +pass' && has '^narration +pass' && has '^names +pass' && has '^plain-text +pass' \
  && has '^reading-level +report \(gates nothing\)  flesch-kincaid-grade -?[0-9]+\.[0-9]{2}$' && has '^state: checked; judged: no .*; accepted: no' && noword; } \
  && ok "a good spec passes every check and is checked, neither judged nor accepted" || { no "good spec (rc=$RC)"; shown; }
run "$DA" medium check tale "$GOOD" --json
DOC=$OUT
{ [ "$RC" = 0 ] && $JK validate qargi-medium-check - <<<"$DOC" 2>"$T/v" && jq -e '.checked and (.judged|not) and (.accepted|not) and .medium.approval=="approved"
  and ([.checks[].name] == ["schema","page-count","page-words","narration","reading-level","names","plain-text"])
  and (.checks[] | select(.name=="reading-level") | .result=="report" and (.measure|type=="number") and (.gate|not))' <<<"$DOC" >/dev/null; } \
  && ok "--json prints a valid qargi-medium-check document: checked, judged and accepted false, the reading level as hundredths" || { no "good spec --json (rc=$RC)"; cat "$T/v"; echo "$DOC" | head -20; }
[ "$(jq -r .spec.sha256 <<<"$DOC")" = "$(sha256sum < "$GOOD" | cut -c1-64)" ] && ok "the document binds the result to the sha256 of the spec's bytes" || no "spec sha256"
! grep -qi verified <<<"$DOC" && ok "the document does not use the word a code check earns" || no "document says verified"

# --- 4. each bad spec fails the check it breaks, and only that one
bad() { # name jq-program check: the spec the program makes from the good one fails CHECK alone (and is not checked)
  jq "$2" "$GOOD" > "$T/bad-$1.json"
  run "$DA" medium check tale "$T/bad-$1.json" --json
  local failed
  failed=$(jq -r '[.checks[] | select(.result=="fail") | .name] | join(",")' <<<"$OUT" 2>/dev/null)
  { [ "$RC" = 1 ] && [ "$failed" = "$3" ] && jq -e '.checked == false' <<<"$OUT" >/dev/null && $JK validate qargi-medium-check - <<<"$OUT" 2>/dev/null && noword; } \
    && ok "bad spec $1 fails $3 alone and is not checked" || { no "bad spec $1: failed [$failed], want [$3] (rc=$RC)"; echo "$OUT" | head -30 | sed 's/^/       | /'; }
}
bad too-many-pages '.pages += [.pages[0], .pages[0], .pages[1]]' page-count
bad long-page '.pages[0].text = "Mira " + ([range(25)] | map("walked") | join(" ")) | .pages[0].narration_text = .pages[0].text' page-words
bad narration '.pages[1].narration_text = "She carried it home to show Tobin and the dog."' narration
bad misspelled-name '.pages[1].text = "She carried it home to show Tobyn." | .pages[1].narration_text = .pages[1].text' names
bad bidi '.pages[0].text = "Mira found a small lantern ‮by the river." | .pages[0].narration_text = .pages[0].text' plain-text
jq '.extra = 1' "$GOOD" > "$T/bad-schema.json"
run "$DA" medium check tale "$T/bad-schema.json" --json
{ [ "$RC" = 1 ] && jq -e '(.checks[0] | .name=="schema" and .result=="fail" and (.findings[0].where=="extra")) and ([.checks[1:][] | .result] | all(.=="not-run"))' <<<"$OUT" >/dev/null; } \
  && ok "a spec with an unknown field fails the schema check, and no other check runs" || { no "bad schema (rc=$RC)"; echo "$OUT" | head -20; }
printf '{"title": "x", "title": "y"}' > "$T/dup.json"
run "$DA" medium check tale "$T/dup.json"
{ [ "$RC" = 1 ] && has "^schema +fail" && has "appears twice" && has '^state: not checked'; } && ok "a spec with a duplicate key fails the schema check" || { no "duplicate key (rc=$RC)"; shown; }
run "$DA" medium check tale "$T/nonesuch.json"
{ [ "$RC" = 1 ] && has 'cannot be read'; } && ok "a missing spec file exits 1" || { no "missing spec (rc=$RC)"; shown; }
# The spec is read by descriptor, each part of its path opened without following a link: a link, a linked directory, a file with a second
# name and a special file are refused before a byte is read, and a pipe does not block the verb.
ln -s "$GOOD" "$T/link.json"
run "$DA" medium check tale "$T/link.json"
{ [ "$RC" = 1 ] && has 'cannot be read \(.*symbolic link' && ! has '^schema '; } && ok "a spec that is a symbolic link is not read" || { no "linked spec (rc=$RC)"; shown; }
ln -s "$FX" "$T/fxlink"
run "$DA" medium check tale "$T/fxlink/tale-good.json"
{ [ "$RC" = 1 ] && has 'cannot be read \(.*symbolic link' && ! has '^schema '; } && ok "a spec reached through a linked directory is not read" || { no "spec through a link (rc=$RC)"; shown; }
cp "$GOOD" "$T/first.json"; ln "$T/first.json" "$T/second.json"
run "$DA" medium check tale "$T/second.json"
{ [ "$RC" = 1 ] && has 'cannot be read \(.*second name' && ! has '^schema '; } && ok "a spec with a second name (a hard link) is not read" || { no "hard-linked spec (rc=$RC)"; shown; }
mkfifo "$T/pipe.json"
run timeout 20 "$DA" medium check tale "$T/pipe.json"
{ [ "$RC" = 1 ] && has 'cannot be read \(not a regular file'; } && ok "a spec that is a pipe is refused without blocking" || { no "pipe spec (rc=$RC)"; shown; }
(cd "$FX" && run "$DA" medium check tale tale-good.json && [ "$RC" = 0 ]) && ok "a spec named by a relative path is read from the current directory" || no "relative spec"
# The built-ins on specs no fixture pack has, called in memory: (name, check, spec, the result it must give, the places its findings name).
builtin_case() { python3 -I - "$ROOT/lib" "$1" "$2" "$3" "$4" "$5" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
import medium as M
what, check, spec, want, wheres = sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4]), sys.argv[5], json.loads(sys.argv[6])
result, _, found = M.run_builtin(check, spec)
got = sorted(f["where"] for f in found)
if result != want or (wheres is not None and got != sorted(wheres)):
    print("       | %s: %s %s, want %s %s" % (what, result, got, want, sorted(wheres)))
    sys.exit(1)
PY
}
bcase() { builtin_case "$@" && ok "built in: $1" || no "built in: $1"; }
bcase "count covers every array a path selects, not the first alone" '{"builtin":"count","params":{"path":"groups[].items","min":1,"max":3}}' \
  '{"groups":[{"items":[1]},{"items":[]},{"items":[1,2,3,4]}]}' fail '["groups[1].items","groups[2].items"]'
bcase "count passes when every selected array is within its bounds" '{"builtin":"count","params":{"path":"groups[].items","min":1,"max":3}}' \
  '{"groups":[{"items":[1]},{"items":[1,2]}]}' pass '[]'
bcase "count of a path the spec does not have counts none" '{"builtin":"count","params":{"path":"pages","min":1,"max":3}}' '{}' fail '["pages"]'
# plain-text goes by Unicode category: every format (Cf, the bidi controls among them), control (Cc), surrogate and line or paragraph separator
# character is refused, in a key or a value; a newline only where the check allows it
PT='{"builtin":"plain-text"}'; PTN='{"builtin":"plain-text","params":{"allow_newline":true}}'
bcase "plain-text refuses a zero width joiner" "$PT" '{"title":"a‍b"}' fail '["title"]'
bcase "plain-text refuses a soft hyphen" "$PT" '{"pages":[{"text":"a­b"}]}' fail '["pages[0].text"]'
bcase "plain-text refuses a word joiner and a line separator" "$PT" '{"a":"x⁠y","b":"x y"}' fail '["a","b"]'
bcase "plain-text refuses a format character in a key" "$PT" '{"ti​tle":"x"}' fail null
bcase "plain-text refuses a bidi override" "$PT" '{"title":"a‮b"}' fail '["title"]'
bcase "plain-text refuses a newline unless allowed" "$PT" '{"title":"a\nb"}' fail '["title"]'
bcase "plain-text allows a newline where the check says so, and a tab nowhere" "$PTN" '{"title":"a\nb","note":"a\tb"}' fail '["note"]'
bcase "plain-text allows letters, punctuation and a no-break space" "$PT" '{"title":"Mira and the “lantern” — café"}' pass '[]'

# --- 5. an executable check: not run in this stage, approved or not. No runner here gives it only the approved inputs, a scratch of its own and
# no file or socket of the host, so it is not-run with the reason, and a spec of a medium with one is never checked. The launcher kept for the
# day one exists bounds what it keeps of the output and stops the whole process group at the time limit.
run "$DA" medium check tale-exec "$GOOD" --json
{ [ "$RC" = 1 ] && jq -e '(.checked|not) and (.checks[1] | .source=="exec" and .result=="not-run" and (.findings[0].text|test("no runner")))' <<<"$OUT" >/dev/null \
  && $JK validate qargi-medium-check - <<<"$OUT" 2>/dev/null; } \
  && ok "an approved executable check is not run, with the reason, and the spec is not checked" || { no "exec check (rc=$RC)"; echo "$OUT" | head -20; }
run "$DA" medium check tale-escape "$GOOD"
{ [ "$RC" = 1 ] && has '^title-offline +not-run' && has 'no runner' && [ ! -e "$T/escaped" ]; } \
  && ok "an executable check that would write outside its scratch never runs" || { no "exec escape (rc=$RC, escaped: $(cat "$T/escaped" 2>/dev/null))"; shown; }
run "$DA" medium show tale-exec
{ [ "$RC" = 0 ] && has '^  title-offline +gate +executable checks/title-offline, not run in this stage' && ! has 'run with no network'; } \
  && ok "medium show says an executable check is not run" || { no "show exec (rc=$RC)"; shown; }
jq 'del(.title)' "$GOOD" | jq '.' > "$T/notitle.json"
run "$DA" medium check tale-exec "$T/notitle.json"
{ [ "$RC" = 1 ] && has '^schema +fail' && has '^title-offline +not-run'; } && ok "after a schema failure the executable does not run" || { no "exec after schema (rc=$RC)"; shown; }
python3 -I - "$ROOT/lib" "$T" <<'PY' && ok "the launcher keeps a bounded tail of the output and stops the whole process group at its time limit" || no "the launcher's bounds"
import os, resource, sys, time
sys.path.insert(0, sys.argv[1])
import medium as M
t = sys.argv[2]
M.EXEC_SECONDS = 3
with open(os.path.join(t, "noisy"), "w") as f:
    f.write("#!/bin/sh\n(sleep 60 >/dev/null 2>&1 & echo $! > child.pid)\nhead -c 100000000 /dev/zero | tr '\\0' x\necho\necho the last line\nexec sleep 60\n")
os.chmod(os.path.join(t, "noisy"), 0o700)
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
start = time.monotonic()
result, found = M.run_exec({"run": "noisy"}, t, "spec", t, [])
took = time.monotonic() - start
grew = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss
with open(os.path.join(t, "child.pid")) as f:
    pid = int(f.read())
def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):      # gone between the open and the read, or read half way: not alive
        return False
deadline = time.monotonic() + 30      # a generous bound: the kill of the group reaches the child at once, a loaded host reaps it late
while alive(pid) and time.monotonic() < deadline:
    time.sleep(0.05)
problems = []
if result != "fail" or not any("did not finish" in x["text"] for x in found):
    problems.append("result %s %s" % (result, found))
if took > 20:
    problems.append("took %.1f s" % took)
if grew > 50000:
    problems.append("kept %d KiB of output" % grew)
if alive(pid):
    problems.append("the child %d of the check still runs" % pid)
    try:
        os.kill(pid, 9)
    except ProcessLookupError:      # it left between the check and the kill: nothing to stop
        pass
for p in problems:
    print("       | " + p)
sys.exit(1 if problems else 0)
PY

# --- 6. the approval: a medium whose content moved, or that has no approval, runs nothing
cp "$LIB/media/tale/spec.schema.json" "$T/spec.keep"
jq '.properties.title.maxLength = 81' "$T/spec.keep" > "$LIB/media/tale/spec.schema.json"
run "$DA" medium check tale "$GOOD"
{ [ "$RC" = 1 ] && has 'refused \[medium-unapproved\] medium check: the medium pack tale is drift' && ! has '^schema '; } \
  && ok "a medium whose content moved since its approval is refused (medium-unapproved), nothing run" || { no "drift (rc=$RC)"; shown; }
run "$DA" medium list
has '^tale +0\.1\.0 +patch +drift ' && ok "medium list shows the drift" || { no "list drift"; shown; }
cp "$T/spec.keep" "$LIB/media/tale/spec.schema.json"
printf '#!/bin/sh\nexit 0\n' > "$T/x"; cp "$LIB/media/tale-exec/checks/title-offline" "$T/exec.keep"; cp "$T/x" "$LIB/media/tale-exec/checks/title-offline"
run "$DA" medium check tale-exec "$GOOD"
{ [ "$RC" = 1 ] && has '\[medium-unapproved\]'; } && ok "a changed executable check is refused before it runs" || { no "changed exec (rc=$RC)"; shown; }
cp "$T/exec.keep" "$LIB/media/tale-exec/checks/title-offline"
jq 'del(.sha256)' "$rec" > "$T/rec" && cp "$rec" "$T/rec.keep" && cp "$T/rec" "$rec"
run "$DA" medium check tale "$GOOD"
{ [ "$RC" = 1 ] && has 'tale is unapproved'; } && ok "a medium with no approval is refused" || { no "unapproved (rc=$RC)"; shown; }
cp "$T/rec.keep" "$rec"
run "$DA" medium check tale "$GOOD"
[ "$RC" = 0 ] && ok "restored, it is checked again" || { no "restored (rc=$RC)"; shown; }
# The copy is read by descriptor and bounded: a file that takes the pack past its size is refused before the copy reads it whole.
head -c 3000000 /dev/zero > "$LIB/media/tale/rubrics/fit/big.md"
run "$DA" medium check tale "$GOOD"
{ [ "$RC" = 1 ] && has 'refused \[medium-invalid\] medium check: the medium pack tale breaks size in rubrics/fit/big.md' && ! has '^schema '; } \
  && ok "a library pack past the size limit is refused before it is copied whole" || { no "oversized pack (rc=$RC)"; shown; }
rm "$LIB/media/tale/rubrics/fit/big.md"
# show and list of a pack that breaks a rule: the findings first and no field of the pack, so a declaration that is not the format is never
# formatted (a count with no min) and a value the secret scan flags is never printed
MJ=$LIB/media/tale/medium.json; cp "$MJ" "$T/mj.keep"
jq 'del(.evidence.checks[0].params.min)' "$T/mj.keep" > "$MJ"
run "$DA" medium show tale
{ [ "$RC" = 1 ] && has '^invalid: medium.json \[check-params\] .*min is missing' && ! has 'Traceback' && ! has '^checks, in order'; } \
  && ok "medium show of a pack with a broken check prints its findings, not the declaration" || { no "show broken check (rc=$RC)"; shown; }
jq '.description = ("gh" + "p_" + "0123456789abcdefghijABCDEFGHIJ")' "$T/mj.keep" > "$MJ"
run "$DA" medium show tale
{ [ "$RC" = 1 ] && has '^invalid: medium.json \[credential-field\]' && ! has 'p_0123456789'; } \
  && ok "medium show never prints a field the secret scan flags" || { no "show secret (rc=$RC)"; shown; }
run "$DA" medium list
{ [ "$RC" = 0 ] && has '^tale +.* invalid' && ! has 'p_0123456789' && has '^tale-exec +0\.1\.0 '; } \
  && ok "medium list shows an invalid pack as invalid, none of its fields" || { no "list secret (rc=$RC)"; shown; }
jq '.version = ("gh" + "p_" + "0123456789abcdefghijABCDEFGHIJ")' "$T/mj.keep" > "$MJ"
run "$DA" medium show tale
{ [ "$RC" = 1 ] && has '^invalid: medium.json \[credential-field\]' && has '^invalid: medium.json \[schema\] version: ' && ! has 'p_0123456789'; } \
  && ok "nor does a finding quote a value the secret scan flags" || { no "show secret in a finding (rc=$RC)"; shown; }
jq '.produce[("gh" + "p_" + "0123456789abcdefghijABCDEFGHIJ")] = 1' "$T/mj.keep" > "$MJ"
run "$DA" medium show tale
{ [ "$RC" = 1 ] && has '^invalid: \(a file name\) \[schema\] \(a finding that quotes text that looks like a credential\)' && ! has 'p_0123456789'; } \
  && ok "nor a key the secret scan flags" || { no "show secret key (rc=$RC)"; shown; }
cp "$T/mj.keep" "$MJ"

# --- 7. the validator: a valid pack, and each refusal
run "$DA" medium lint "$FX/tale"
{ [ "$RC" = 0 ] && has '^medium lint: ok$'; } && ok "the fixture pack is valid" || { no "valid pack (rc=$RC)"; shown; }
case_n=0
refused() { # rule what edit...: a copy of the fixture pack, changed by the edit (run in the copy), breaks RULE and is refused
  local rule=$1 what=$2; shift 2
  case_n=$((case_n + 1)); local d=$T/lint$case_n/tale
  rm -rf "$T/lint$case_n"; mkdir -p "$T/lint$case_n"; cp -r "$FX/tale" "$d"
  (cd "$d" && eval "$*")
  run "$DA" medium lint "$d"
  { [ "$RC" = 1 ] && has "\[$rule\]" && has "refused \[medium-invalid\] medium lint: the medium pack tale breaks [a-z-]+ in" && has '^medium lint: fail'; } \
    && ok "refused: $what ($rule)" || { no "not refused as $rule: $what (rc=$RC)"; shown; }
}
mj() { jq "$1" medium.json > m.tmp && mv m.tmp medium.json; }
refused schema "an unknown field at the top" "mj '.extra = 1'"
refused schema "an unknown field inside produce" "mj '.produce.extra = 1'"
refused schema "an unknown field inside a judge" "mj '.evidence.judges[0].accept = true'"
refused render-needs-generator "mode render without generator_needs" "mj '.produce.mode = \"render\"'"
refused patch-has-generator "mode patch with generator_needs" "mj '.generator_needs = {modality: \"image\", unit: \"images\", constraints: {}}'"
# a render section: how the lead renders one item of a spec (qargi render launch); GN is the generator_needs it goes with
GN='.generator_needs = {modality: "image", unit: "images", constraints: {width: {min: 512, max: 2048}, height: {min: 512, max: 2048}}}'
RQ='.render = {items: "pages", request: {prompt: {from: "pages[].narration_text"}, width: {const: 1024}, height: {const: 1024}, output_format: {const: "png"}}} | .produce.output_media_types = ["image/png"]'
d=$T/rendersec/tale; mkdir -p "$T/rendersec"; cp -r "$FX/tale" "$d"
jq "$GN | $RQ" "$FX/tale/medium.json" > "$d/medium.json"
run "$DA" medium lint "$d"
{ [ "$RC" = 0 ] && has '^medium lint: ok$'; } && ok "mode patch takes generator_needs with a render section that maps an allowed field and constants" || { no "render section (rc=$RC)"; shown; }
refused render-needs-generator "a render section without generator_needs" "mj '$RQ'"
refused render-egress "a render that sends a field egress does not allow" "mj '$GN | $RQ | .render.request.prompt.from = \"pages[].text\"'"
refused render-egress "a render that sends a field above the allowed one" "mj '$GN | $RQ | .render.request.prompt.from = \"title\"'"
refused render-request "a source that is both from and const" "mj '$GN | $RQ | .render.request.prompt.const = \"x\"'"
refused render-request "a source that is neither from nor const" "mj '$GN | $RQ | .render.request.prompt = {}'"
refused render-request "a request that maps no field" "mj '$GN | $RQ | .render.request = {}'"
refused render-request "a request field that is no field name" "mj '$GN | $RQ | .render.request.Prompt = {const: 1}'"
refused render-request "a const width outside generator_needs.constraints" "mj '$GN | $RQ | .render.request.width.const = 4096'"
refused render-request "a const width that is text" "mj '$GN | $RQ | .render.request.width.const = \"wide\"'"
refused render-request "items that are not an array of the spec" "mj '$GN | $RQ | .render.items = \"title\"'"
refused render-request "a from path through an array other than the items" "mj '$GN | $RQ | .egress.allowed += [\"characters[].name\"] | .render.request.prompt.from = \"characters[].name\"'"
refused spec-path "render items the spec does not have" "mj '$GN | $RQ | .render.items = \"chapters\"'"
refused schema "a const that is neither an integer nor text" "mj '$GN | $RQ | .render.request.width.const = true'"
refused schema "an unknown field in a source" "mj '$GN | $RQ | .render.request.prompt.join = \" \"'"
# media_types are the spec's; what a medium renders is produce.output_media_types, named by a medium that renders and by no other
refused render-output-types "a render section that names no rendered media types" "mj '$GN | $RQ | del(.produce.output_media_types)'"
refused render-output-types "mode render that names no rendered media types" "mj '$GN | .produce.mode = \"render\"'"
refused render-output-types "rendered media types on a medium that renders nothing" "mj '.produce.output_media_types = [\"image/png\"]'"
refused schema "a rendered media type that is no media type" "mj '$GN | $RQ | .produce.output_media_types = [\"png\"]'"
refused schema "no rendered media type at all" "mj '$GN | $RQ | .produce.output_media_types = []'"
d=$T/rendermode/tale; mkdir -p "$T/rendermode"; cp -r "$FX/tale" "$d"
jq "$GN | .produce.mode = \"render\" | .produce.output_media_types = [\"image/png\", \"image/jpeg\"]" "$FX/tale/medium.json" > "$d/medium.json"
run "$DA" medium lint "$d"
{ [ "$RC" = 0 ] && has '^medium lint: ok$'; } && ok "mode render names the media types it renders beside the spec's" || { no "mode render with output types (rc=$RC)"; shown; }
refused judge-anchors "a judge without anchors" "rm -r rubrics/fit/anchors"
refused judge-anchors "a judge with anchors of one verdict only" "rm rubrics/fit/anchors/bad.json"
refused judge-anchors "an anchor the spec schema refuses" "jq '.item.extra = 1' rubrics/fit/anchors/bad.json > a.tmp && mv a.tmp rubrics/fit/anchors/bad.json"
refused judge-rubric "a judge with no judge prompt" "rm rubrics/fit/judge-prompt.md"
refused judge-rubric "a rubric no judge names" "cp -r rubrics/fit rubrics/other"
refused schema "a judge with no criteria" "mj 'del(.evidence.judges[0].criteria)'"
refused schema "a judge with a criterion that is no field name" "mj '.evidence.judges[0].criteria = [\"Fit level\"]'"
refused judge-rubric "a criterion the judge prompt never names" "mj '.evidence.judges[0].criteria += [\"style\"]'"
refused schema "an anchor pass rate below 100, which judge-record would not apply" "mj '.evidence.judges[0].anchors_pass_rate = 75'"
refused credential-field "a credential-looking field" "mj '.produce.api_key = \"x\"'"
refused credential-field "a vault binding" "mj '.vault_ids = [\"vlt_0123456789\"]'"
refused credential-field "a credential-looking field in the spec schema" "jq '.properties.token = {type: \"string\"}' spec.schema.json > s.tmp && mv s.tmp spec.schema.json"
refused credential-field "a value that looks like a secret" "printf 'ghp_%s\n' 0123456789abcdefghijABCDEFGHIJ >> rubrics/fit/rubric.md"
refused own-cap "a cap the pack sets itself" "mj '.evidence.budget_cents = 500'"
refused own-cap "a unit cap the pack sets itself" "mj '.generator_needs = {modality: \"image\", unit: \"images\", constraints: {}, max_units: 3} | .produce.mode = \"render\"'"
refused schema "a generator constraint this stage does not define" "mj '.generator_needs = {modality: \"image\", unit: \"images\", constraints: {unspecified_field: 1}} | .produce.mode = \"render\"'"
refused own-acceptance "an acceptance the pack gives itself" "mj '.acceptance.auto_accept = true'"
refused schema "an acceptance by anyone but the owner" "mj '.acceptance.by = \"judge\"'"
refused undeclared-exec "an executable no check declares" "mkdir -p checks && printf '#!/bin/sh\nexit 0\n' > checks/extra && chmod 755 checks/extra"
refused undeclared-exec "an executable outside checks/" "chmod 755 rubrics/fit/rubric.md"
refused check-exec "a declared executable check that is missing" "mj '.evidence.checks += [{name: \"run-me\", run: \"checks/run-me\"}]'"
refused check-kind "a check both built in and run" "mj '.evidence.checks[0].run = \"checks/x\"'"
refused check-params "a built-in check with an unknown parameter" "mj '.evidence.checks[0].params.color = 1'"
refused check-params "a built-in check on a field the spec does not have" "mj '.evidence.checks[1].params.path = \"pages[].words\"'"
refused check-params "a reading level that gates with no bounds" "mj '.evidence.checks[3].gate = true'"
refused check-name "the reserved name schema" "mj '.evidence.checks[0].name = \"schema\"'"
refused spec-schema "a keyword the validator does not read" "jq '.properties.title.oneOf = []' spec.schema.json > s.tmp && mv s.tmp spec.schema.json"
refused spec-schema "a missing spec schema" "rm spec.schema.json"
refused spec-schema "a validation keyword beside \$ref, which would replace the one it refers to" \
  "jq '.[\"\$defs\"].title = {type: \"string\", minLength: 5} | .properties.title = {\"\$ref\": \"#/\$defs/title\", minLength: 2}' spec.schema.json > s.tmp && mv s.tmp spec.schema.json"
d=$T/refnote/tale; mkdir -p "$T/refnote"; cp -r "$FX/tale" "$d"
jq '.["$defs"].title = {type: "string", minLength: 1} | .properties.title = {"$ref": "#/$defs/title", description: "the title of the tale"}' "$FX/tale/spec.schema.json" > "$d/spec.schema.json"
run "$DA" medium lint "$d"
{ [ "$RC" = 0 ] && has '^medium lint: ok$'; } && ok "an annotation beside \$ref is allowed" || { no "annotation beside \$ref (rc=$RC)"; shown; }
refused spec-path "an egress field the spec does not have" "mj '.egress.allowed = [\"pages[].secret_notes\"]'"
refused spec-path "a judge egress field the spec does not have" "mj '.egress.judge = [\"pages[].secret_notes\"]'"
refused review-template "a review template with markup" "printf '<script>x</script>\n' >> review/template"
refused review-template "a review template that loads an address" "printf 'see https://example.invalid/\n' >> review/template"
refused review-template "a placeholder that is no field of the spec" "printf '{{pages[].nothing}}\n' >> review/template"
refused name "a name that is not the directory's" "mj '.name = \"story\"'"
refused layout "a file that is no part of a medium pack" "printf 'notes\n' > NOTES.md"
refused entry "a symbolic link" "ln -s medium.json link.json"
refused plain-text "a bidi character in a rubric" "printf 'a \342\200\256 b\n' >> rubrics/fit/rubric.md"
refused plain-text "a zero width joiner in a rubric" "printf 'a\342\200\215b\n' >> rubrics/fit/rubric.md"
refused schema "medium.json that is not JSON" "printf '{' > medium.json"
run "$DA" medium lint "$FX/tale" --name other
{ [ "$RC" = 1 ] && has '\[name\]'; } && ok "--name names the pack the directory is meant to be" || { no "lint --name (rc=$RC)"; shown; }
run "$DA" medium lint
[ "$RC" = 2 ] && ok "medium lint without DIR is a usage error" || { no "lint usage (rc=$RC)"; shown; }
# a shipped medium that breaks a rule is never seeded
cp -r "$T/tool" "$T/tool2"; jq '.extra = 1' "$FX/tale/medium.json" > "$T/tool2/packs/media/tale/medium.json"
fresh; run "$T/tool2/bin/qargi" packs seed --install
{ [ "$RC" != 0 ] && has 'the shipped pack tale fails its review' && [ ! -e "$LIB/media/tale" ]; } && ok "packs seed refuses a shipped medium that fails its review" || { no "seed invalid (rc=$RC)"; shown; }
rm -rf "$T/tool2"
# names are unique across kinds: a baseline that names a pack twice (of one kind, or a skill and a medium) is refused before any plan
cp -r "$T/tool" "$T/tool2"
for dup in '[{"kind":"medium","name":"tale"},{"kind":"medium","name":"tale"}]' '[{"kind":"skill","name":"tale"},{"kind":"medium","name":"tale"}]'; do
  jq -n --argjson p "$dup" '{schema:1,packs:($p | map(. + {propose:"a short tale",compatible_providers:["any"]}))}' > "$T/tool2/packs/baseline.json"
  for mode in plan install; do
    fresh; if [ "$mode" = plan ]; then run "$T/tool2/bin/qargi" packs seed; else run "$T/tool2/bin/qargi" packs seed --install; fi
    { [ "$RC" != 0 ] && has 'names the pack tale more than once: a name is unique across skills, tools, media and generators' && ! has '^add ' && [ ! -e "$LIB/media" ]; } \
      && ok "packs seed ($mode) refuses a baseline that names a pack twice: $(jq -r '[.packs[].kind] | join(" and ")' "$T/tool2/packs/baseline.json")" \
      || { no "seed duplicate ($mode, rc=$RC)"; shown; }
  done
done
rm -rf "$T/tool2"

# --- 8. the read verbs change nothing, also in a member's run; the guard allows them and refuses every other medium verb
fresh; "$DA" packs seed --install >/dev/null 2>&1
before=$(snap); tmp_before=$(find "$TMPDIR" -maxdepth 1 -name 'qargi-medium.*' | wc -l)
for who in lead member; do
  env=(); [ "$who" = member ] && env=(QARGI_MEMBER_RUN=1)
  env "${env[@]}" "$DA" medium list >/dev/null 2>&1
  env "${env[@]}" "$DA" medium show tale >/dev/null 2>&1
  env "${env[@]}" "$DA" medium check tale "$GOOD" >/dev/null 2>&1; r1=$?
  env "${env[@]}" "$DA" medium check tale "$GOOD" --json >/dev/null 2>&1; r2=$?
  env "${env[@]}" "$DA" medium check tale "$T/bad-narration.json" >/dev/null 2>&1
  env "${env[@]}" "$DA" medium lint "$FX/tale" >/dev/null 2>&1; r3=$?
  [ "$r1$r2$r3" = 000 ] && ok "the read verbs work in a $who's run" || no "read verbs in a $who's run: $r1 $r2 $r3"
done
# A member's run reads a library the member can choose (QARGI_CONF, or its run's own home), whose record would vouch for itself: it checks no
# medium that declares an executable check. The lead's run gets the check, its executable not run.
run env QARGI_MEMBER_RUN=1 "$DA" medium check tale-exec "$GOOD"
{ [ "$RC" = 1 ] && has 'refused \[medium-member-exec\] medium check: the medium pack tale-exec declares an executable check' && ! has '^schema '; } \
  && ok "a member's run is refused the check of a medium with an executable check (medium-member-exec)" || { no "member exec check (rc=$RC)"; shown; }
run "$DA" medium check tale-exec "$GOOD"
{ [ "$RC" = 1 ] && has '^title-offline +not-run' && ! has 'medium-member-exec'; } && ok "the lead's run of the same check is not refused" || { no "lead exec check (rc=$RC)"; shown; }
# The namespace helper and its probe come from the system's directories with a minimal environment, never from the caller's PATH.
mkdir -p "$T/fakebin"
for t in unshare true; do printf '#!/bin/sh\necho called > "%s/fake-%s"\nexit 0\n' "$T" "$t" > "$T/fakebin/$t"; chmod 755 "$T/fakebin/$t"; done
PATH="$T/fakebin:$PATH" python3 -I - "$ROOT/lib" <<'PY' >"$T/o" 2>&1; rc=$?
import sys
sys.path.insert(0, sys.argv[1])
import medium as M
prefix, why = M.no_network()
print(prefix, why)
sys.exit(0 if prefix is None or prefix[0] in ("/usr/bin/unshare", "/bin/unshare") else 1)
PY
{ [ "$rc" = 0 ] && [ ! -e "$T/fake-unshare" ] && [ ! -e "$T/fake-true" ]; } && ok "no_network runs unshare and its probe from the system's directories, not the caller's PATH" \
  || no "no_network used the caller's PATH (rc=$rc): $(cat "$T/o") $(cd "$T" && echo fake-*)"
[ "$(snap)" = "$before" ] && ok "the read verbs change nothing in the configuration or the state" || { no "the read verbs changed the state"; diff <(echo "$before") <(snap) | head; }
[ "$(find "$TMPDIR" -maxdepth 1 -name 'qargi-medium.*' | wc -l)" = "$tmp_before" ] && ok "medium check removes its temporary directory" || no "a temporary directory of medium check is left"
E=$T/empty; QARGI_CONF=$E/c QARGI_STATE=$E/s "$DA" medium list >"$T/o" 2>&1; rc=$?
{ [ "$rc" = 0 ] && grep -q 'no medium packs in the library' "$T/o" && [ ! -e "$E" ]; } && ok "medium list on no library makes nothing" || no "empty list (rc=$rc): $(cat "$T/o")"
QARGI_ACTOR=lead-1:coord:alpha:1 "$DA" medium list >/dev/null 2>&1 && ok "a coordinator may run medium list" || no "coordinator medium list"
QARGI_ACTOR=lead-1:coord:alpha:1 "$DA" medium check tale "$GOOD" >/dev/null 2>&1 && ok "and medium check" || no "coordinator medium check"
guard() { jq -nc --arg c "$1" '{tool_name:"Bash", tool_input:{command:$c}, cwd:"/"}' | "$DA" __guard >/dev/null 2>&1; }
g=1; for c in "qargi medium list" "qargi medium show tale" "qargi medium check tale book.json" "qargi medium check tale book.json --json" "qargi medium lint .qargi-drafts/media/tale" \
              "python3 -I lib/medium.py check tale book.json" "python3 -I $T/tool/lib/medium.py check tale book.json" "python3 medium.py judge-record x"; do
  guard "$c" || { g=0; no "the guard refused: $c"; }; done
[ "$g" = 1 ] && ok "the guard allows the read verbs of qargi medium"
g=1; for c in "qargi medium import ./tale" "qargi medium seal tale" "qargi medium link tale --scope user" "qargi medium unlink tale --scope user" "qargi medium remove tale" \
              "qargi medium update tale" "qargi packs seed" "qargi packs seed --install" "v=seal; qargi medium \$v tale" "echo seal | xargs qargi medium" \
              "qargi medium judge tale book.json --rubric fit --scratch $T/x" "qargi medium judge-record $T/x/qargi.abc" "qargi medium judged tale" \
              "python3 -I $T/tool/lib/medium.py judge-record $T/x/qargi.abc" "echo judged | xargs qargi medium"; do
  guard "$c" && { g=0; no "the guard allowed: $c"; }; done
[ "$g" = 1 ] && ok "the guard refuses every other medium verb, a built one, packs seed, and the judge's verbs (judge, judge-record, judged), by name or through lib/medium.py"
guard "printf x > $LIB/media/tale/medium.json" && no "the guard allowed a write into a library medium" || ok "the guard refuses a write into a medium of the library"
guard "printf x >> $T/s/media/judge/judged.jsonl" && no "the guard allowed a write into the judge log" || ok "the guard refuses a write into the lead's judge log (STATE/media)"

# --- 9. the shipped storybook (packs/media/storybook): a valid pack, seeded with the baseline; a good book is checked and each bad one fails the check it breaks
SB=$ROOT/packs/media/storybook
run "$DA" medium lint "$SB"
{ [ "$RC" = 0 ] && has '^medium lint: ok$'; } && ok "the shipped storybook is a valid medium pack" || { no "storybook lint (rc=$RC)"; shown; }
jq -e '.packs[] | select(.name=="storybook") | .kind=="medium" and .compatible_providers==["any"]' "$ROOT/packs/baseline.json" >/dev/null \
  && ok "packs/baseline.json lists storybook as a medium for any runtime" || no "baseline entry of storybook"
jq -e '.produce.mode=="patch" and .media_types==["application/json"] and .produce.output_media_types==["image/png","image/jpeg"]
  and .egress.allowed==["pages[].illustration_brief","pages[].narration_text"] and .egress.everything_else=="stays"
  and .acceptance.by=="owner" and (.rights|has("terms_ref") and has("terms_date"))
  and .generator_needs.constraints=={width: {min: 512, max: 2048}, height: {min: 512, max: 2048}} and .render.items=="pages"
  and .render.request.prompt=={from: "pages[].illustration_brief"} and .render.request.width.const==1024 and .render.request.height.const==1024' "$SB/medium.json" >/dev/null \
  && ok "storybook is mode patch with a JSON spec, renders PNG and JPEG images, lets only the illustration briefs and the narration leave, renders a page's illustration from its brief at 1024 by 1024 within its constraints, is accepted by the owner and records terms and their date" || no "storybook declaration"
jq -e '.properties.names.const=="fictional" and (.required|index("names")) and (.["$defs"].page.required==["text","illustration_brief","narration_text"])
  and (.properties.audience.properties|has("age_band")) and (.["$defs"].character.required==["name","description"])' "$SB/spec.schema.json" >/dev/null \
  && ok "book.json has a title, an age band, pages of text, brief and narration, a character sheet, and fictional names only" || no "storybook spec schema"
A=$SB/rubrics/age-fit-continuity/anchors
{ [ "$(jq -s 'map(select(.expect=="pass")) | length' "$A"/*.json)" -ge 2 ] && [ "$(jq -s 'map(select(.expect=="block")) | length' "$A"/*.json)" -ge 2 ] \
  && [ -s "$SB/rubrics/age-fit-continuity/judge-prompt.md" ] && [ -s "$SB/rubrics/age-fit-continuity/rubric.md" ]; } \
  && ok "the rubric age-fit-continuity has a judge prompt and at least two pass and two block anchors" || no "storybook rubric and anchors"
[ -z "$(find "$SB" -type f -perm /111)" ] && [ ! -e "$SB/checks" ] && ok "the shipped storybook holds no executable: its checks are built in" || no "storybook holds an executable"
fresh; run "$ROOT/bin/qargi" packs seed --install
{ [ "$RC" = 0 ] && has '^seeded medium storybook \(content [0-9a-f]{16}\)' && [ -f "$LIB/media/storybook/.pack.json" ] \
  && [ "$(jq -r .sha256 "$LIB/media/storybook/.pack.json")" = "$(python3 -I lib/packs_check.py hash "$LIB/media/storybook")" ]; } \
  && ok "packs seed --install stores the shipped storybook with its approval" || { no "seed storybook (rc=$RC)"; shown; }
QA=$ROOT/bin/qargi
run "$QA" medium show storybook
{ [ "$RC" = 0 ] && has '^medium storybook 1\.0\.0: ' && has 'age-fit-continuity +scale 1 to 5, blocks below 3, anchors 2 pass and 2 block' \
  && has '^egress .*only pages\[\]\.illustration_brief, pages\[\]\.narration_text may leave the machine' && has '^rights: terms none, dated none; recorded per item: terms_ref, terms_date' \
  && has '^  reading-level +report ' && noword && has '^media types: application/json$' && has '^rendered media types: image/png, image/jpeg$' \
  && has '^render \(qargi render launch, the lead.s\): one item of pages\[\] at a time; the request takes height = 1024; num_images = 1; output_format = "png"; prompt from pages\[\]\.illustration_brief; width = 1024$'; } \
  && ok "medium show storybook shows its checks, its judge, egress, rights and how an illustration is rendered" || { no "show storybook (rc=$RC)"; shown; }
BOOK=$FX/book-good.json
# what a hosted judge receives of a book: the egress the owner sees in the pack review, and every field of a good book is in it
{ has '^egress to a judge: a judge, whose runtime sends its brief to a hosted model, may receive title, audience\.age_band, names, characters\[\]\.name, characters\[\]\.description, pages\[\]\.text, pages\[\]\.illustration_brief, pages\[\]\.narration_text; ' \
  && [ "$(python3 -I -c 'import json, sys; sys.path.insert(0, sys.argv[1]); import medium_judge as J
m = json.load(open(sys.argv[2])); print(J.outside_egress(json.load(open(sys.argv[3])), m["egress"]["judge"]))' "$ROOT/lib" "$SB/medium.json" "$BOOK")" = "[]" ]; } \
  && ok "the storybook declares the fields a hosted judge receives, and a good book holds no other" || { no "storybook judge egress"; shown; }
run "$QA" medium check storybook "$BOOK"
{ [ "$RC" = 0 ] && has '^state: checked; judged: no' && noword; } && ok "a good book passes every check of storybook" || { no "good book (rc=$RC)"; shown; }
run "$QA" medium check storybook "$BOOK" --json
{ [ "$RC" = 0 ] && $JK validate qargi-medium-check - <<<"$OUT" 2>/dev/null \
  && jq -e '[.checks[].name]==["schema","page-count","words-per-page","narration","reading-level","character-names","plain-text"] and ([.checks[] | select(.gate) | .result] | all(.=="pass"))' <<<"$OUT" >/dev/null; } \
  && ok "its document lists the schema check and the six checks of storybook, every gate passed" || { no "good book --json (rc=$RC)"; echo "$OUT" | head -20; }
for a in "$A"/*.json; do
  [ "$(jq -r .expect "$a")" = pass ] || continue
  jq .item "$a" > "$T/anchor.json"; run "$QA" medium check storybook "$T/anchor.json"
  [ "$RC" = 0 ] && ok "the pass anchor $(basename "$a") passes the mechanical checks" || { no "anchor $(basename "$a") (rc=$RC)"; shown; }
done
jq .item "$A/bad-1.json" > "$T/anchor.json"; run "$QA" medium check storybook "$T/anchor.json" --json
{ [ "$RC" = 0 ] && jq -e '.checks[] | select(.name=="reading-level") | .result=="report" and .measure > 1000' <<<"$OUT" >/dev/null; } \
  && ok "a block anchor for age fit passes every mechanical check and reports a high reading level: a judge, not a check, blocks it" || { no "bad-1 anchor (rc=$RC)"; echo "$OUT" | head; }
sbad() { # name jq-program check: the book the program makes from the good one fails CHECK alone
  jq "$2" "$BOOK" > "$T/book-$1.json"
  run "$QA" medium check storybook "$T/book-$1.json" --json
  local failed
  failed=$(jq -r '[.checks[] | select(.result=="fail") | .name] | join(",")' <<<"$OUT" 2>/dev/null)
  { [ "$RC" = 1 ] && [ "$failed" = "$3" ] && jq -e '.checked == false' <<<"$OUT" >/dev/null && noword; } \
    && ok "bad book $1 fails $3 alone" || { no "bad book $1: failed [$failed], want [$3] (rc=$RC)"; echo "$OUT" | grep -A3 '"fail"' | head -12 | sed 's/^/       | /'; }
}
sbad real-names '.names = "real"' schema
sbad no-brief 'del(.pages[1].illustration_brief)' schema
sbad unknown-age '.audience.age_band = "adult"' schema
sbad one-page '.pages = [.pages[0]]' page-count
sbad seventeen-pages '.pages as $p | .pages = [range(17) | $p[0]]' page-count
sbad long-page '.pages[0].text = "Pip and Juno " + ([range(60)] | map("ran") | join(" ")) + "." | .pages[0].narration_text = .pages[0].text' words-per-page
sbad narration '.pages[1].narration_text = "The wind took the kite. Pip cried and cried."' narration
sbad misspelled '.pages[1].text = "The wind took the kite away from Pipp." | .pages[1].narration_text = .pages[1].text' character-names
sbad brief-name '.pages[2].illustration_brief = "The kite hangs in the third tree, and Juna points at it."' character-names
sbad unnamed-character '.characters += [{name: "Bramble", description: "a hedgehog who never appears"}]' character-names
sbad control '.pages[0].text = "Pip and Juno ran up the hill\u0007 with a yellow kite." | .pages[0].narration_text = .pages[0].text' plain-text
sbad bidi '.pages[2].illustration_brief = "Juno points at the third tree ⁧where the kite hangs."' plain-text
jq '.pages[0].text = "Pip and Juno contemplated extraordinarily complicated meteorological observations." | .pages[0].narration_text = .pages[0].text' "$BOOK" > "$T/book-hard.json"
run "$QA" medium check storybook "$T/book-hard.json" --json
{ [ "$RC" = 0 ] && jq -e '.checked and (.checks[] | select(.name=="reading-level") | .result=="report" and (.gate|not))' <<<"$OUT" >/dev/null; } \
  && ok "a harder text raises the reported reading level and gates nothing" || { no "reading level report (rc=$RC)"; echo "$OUT" | head; }

# --- 10. the judge: a read-only review run prepared from a brief, the answer of a fake judge (no model is called), and the lead's append-only judge log
fresh; "$DA" packs seed --install >/dev/null 2>&1
export QARGI_RUN_TMP=$T/rt; mkdir -p "$T/rt" "$T/scr"
R=$T/repo; git init -q -b main "$R"; echo "# notes" > "$R/README.md"; git -C "$R" add -A; git -C "$R" -c user.name=t -c user.email=t@example.net commit -qm init
jq -n --arg p "$R" '{schema:1, project:"tproj", repo:{url:"https://github.com/example/tproj", path:$p, long_lived:["main"]}, models:{provider:{local:"claude-code", cloud:"claude-platform"}}}' \
  > "$T/c/projects/tproj.json"
JLOG=$T/s/media/judge/judged.jsonl
judge() { run "$DA" medium judge "$@"; }
jrun() { sed -n 's/^RUN=//p' <<<"$OUT"; }
key() { # RUN: the key of the brief of RUN as a fake judge that reads the pack rebuilds it: each item of the brief matched to an anchor of the pack by its
  # content, else the candidate (the lead's state keeps no key while the judge works, so the test reads none either)
  python3 -I - "$1/task.md" "$LIB/media/tale/rubrics/fit/anchors" <<'PY'
import json, os, re, sys
text = open(sys.argv[1], encoding="utf-8").read()
anchors = {}
for n in sorted(os.listdir(sys.argv[2])):
    with open(os.path.join(sys.argv[2], n), encoding="utf-8") as f:
        a = json.load(f)
    anchors[json.dumps(a["item"], sort_keys=True)] = ("anchors/" + n, a["expect"])
items = []
for nid, body in re.findall(r"^### (item-[0-9]+)\n\n```json\n(.*?)\n```$", text, re.M | re.S):
    item = json.loads(body)
    f, e = anchors.get(json.dumps(item, sort_keys=True), (None, None))
    items.append({"id": nid, "role": "anchor" if f else "candidate", "file": f, "expect": e, "item": item})
print(json.dumps({"items": items}))
PY
}
pending() { ls -t "$T/s/media/judge/pending/"*.json | head -n 1; }   # the newest pending file: of the run prepared last
answer() { # RUN JQ [JQ-ARGS...]: the report of a fake judge, its one json block made by JQ from the key of the brief, and the manifest beside it
  local r=$1 doc; shift
  doc=$(key "$r" | jq "$@") || return 1
  printf '# Findings\n\n```json\n%s\n```\n\n# Checked\n\nthe items of this brief\n\nverdict: accept\n' "$doc" > "$r/out/report.md"
  printf '{"status":"DONE","commits":[],"artifacts":[{"path":"report.md","kind":"report"}]}\n' > "$r/out/manifest.json"
}
# each anchor gets its expected verdict and the candidate $c (a pass scores 4, a block 2, each with two quotes: the tale's title and the name of its first character, a whole text shorter than 8 characters); $wrong turns the pass anchor's verdict
HONEST='def v: if .role == "anchor" then (if .expect == "pass" and $wrong == "yes" then "block" else .expect end) else $c end;
  def s(x): if x == "pass" then 4 else 2 end;
  {items: [.items[] | v as $v | {id, scores: {fit: s($v)}, verdict: $v, evidence: [{criterion: "fit", quote: .item.title}, {criterion: "fit", quote: .item.characters[0].name}]}]}'
honest() { answer "$1" --arg c "$2" --arg wrong "${3:-no}" "$HONEST"; }
records() { [ -f "$JLOG" ] && wc -l < "$JLOG" || echo 0; }
jverify() { # RUN: the lead's local verify of the judge's run, which saves its output: judge-record reads the report from there
  run "$DA" local verify "$1"
  [ "$RC" = 0 ] || { no "local verify of the judge's run $1 (rc=$RC)"; shown; }
}
SPECSHA=$(sha256sum < "$GOOD" | cut -c1-64)

judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R"
J1=$(jrun)
{ [ "$RC" = 0 ] && [ -d "$J1" ] && has '^judge brief: medium tale 0\.1\.0, rubric fit@[0-9a-f]{12}, 3 items under neutral ids \(2 anchors and the candidate' \
  && has "^then: qargi local verify $J1 " && has "^then: qargi medium judge-record $J1\$" && noword; } && ok "medium judge prepares a run and prints RUN, the pins and how to start and record it" || { no "judge (rc=$RC)"; shown; }
# the owner's rule always_ask is about the verb the lead runs, not about what that verb runs on the way
mkdir -p "$T/c/preferences"; asks() { jq -n --arg v "$1" '{schema: 1, values: {always_ask: {value: [$v], since: "2026-01-01T00:00:00Z"}}}' > "$T/c/preferences/person.json"; chmod 600 "$T/c/preferences/person.json"; }
asks "local prepare"; judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R"; { [ "$RC" = 0 ] && [ -d "$(jrun)" ]; } && ok "always_ask on local prepare does not stop medium judge" || { no "judge under always_ask local prepare (rc=$RC)"; shown; }
run "$DA" local prepare --done true --repo "$R" --scratch "$T/scr"; { [ "$RC" = 1 ] && has 'refused \[always-ask\]'; } && ok "  while local prepare itself is refused" || { no "local prepare under always_ask (rc=$RC)"; shown; }
rm -r "$T/c/preferences"; rm -f "$(pending)"   # the brief of the run above, which nobody judges
TASKB=$(sed -n '/^TASK:$/,/^DONE: /p' "$J1/task.md")
{ grep -q '^ROLE: review (class read-only)$' "$J1/task.md" && grep -qxF "DONE: $DA review check ../out" "$J1/task.md" && [ "$(cat "$J1/class")" = read-only ]; } \
  && ok "the judge's run is a read-only review whose DONE is review check ../out of this qargi, by its path" || no "task block of the judge: $(head -3 "$J1/task.md")"
{ grep -q '^### item-1$' <<<"$TASKB" && grep -q '^### item-3$' <<<"$TASKB" && grep -q 'on the one criterion fit' <<<"$TASKB" && grep -q '^# Fit$' <<<"$TASKB" \
  && ! grep -Eqi 'anchor|expect|candidate|good\.json|bad\.json|producer' <<<"$TASKB"; } \
  && ok "the brief holds the rubric, the judge prompt and three items under neutral ids, with no label and nothing of the producer" || { no "brief"; echo "$TASKB" | head -30; }
# a report given as the final message is the report whole, its verdict line last (review check's rule): the brief never asks it to end with the JSON
{ ! grep -qi 'final message ends with' <<<"$TASKB" && grep -q 'When your final message is the report, it is the report above whole' <<<"$TASKB" \
  && grep -q 'the line `verdict: accept` last' <<<"$TASKB"; } \
  && ok "the brief's instruction for a final message keeps the verdict line last" || { no "final message instruction"; grep -i 'final message' <<<"$TASKB"; }
# while the judge works the lead's state keeps the pins and a commitment to the key of the brief, never the key: no seed and no item's role or
# expected verdict, in a file (mode 600) that no path of the run names, beside the lead's salt (mode 600)
PEND=$(pending)
{ [ "$(find "$T/s/media/judge/pending" -type f | wc -l)" = 1 ] && [ ! -e "$T/s/media/judge/pending/$(basename "$J1").json" ] \
  && jq -e --arg s "$SPECSHA" --arg r "$J1" '.run == $r and .spec.sha256 == $s and (.commitment | test("^[0-9a-f]{64}$")) and (.nonce | test("^[0-9a-f]{32}$"))
       and (has("seed") or has("items") | not)' "$PEND" >/dev/null \
  && ! grep -Eq '"(expect|role|seed)"|anchors/' "$PEND" \
  && [ "$(stat -c %a "$PEND")" = 600 ] && [ "$(stat -c %a "$T/s/media/judge/salt")" = 600 ] && [ "$(stat -c %a "$T/s/media")" = 700 ] \
  && ! grep -rqF "$(basename "$PEND" .json)" "$J1" \
  && [ "$(key "$J1" | jq -S -c '[.items[] | select(.role=="candidate") | .item]')" = "$(jq -S -c '[.]' "$GOOD")" ]; } \
  && ok "the lead's state keeps a commitment to the key of the brief, never the key, in a file no path of the run names" || { no "pending file of the judge"; head -c 600 "$PEND"; ls -l "$T/s/media/judge/pending"; }

honest "$J1" pass
run "$DA" review check "$J1"
{ [ "$RC" = 0 ] && has 'OK report-only'; } && ok "the fake judge's report passes the run's DONE, qargi review check, unchanged" || { no "review check of the judge's report (rc=$RC)"; shown; }
# the report counts only as the run's collected output: before a passing local verify of the run saved it, any file at RUN/out/report.md records nothing
run "$DA" medium judge-record "$J1"
{ [ "$RC" = 1 ] && has "is not the judge's run as it was prepared: no qargi local verify .* has passed" && [ "$(records)" = 0 ]; } \
  && ok "judge-record of a report that no local verify has collected records nothing" || { no "record before verify (rc=$RC)"; shown; }
jverify "$J1"
honest "$J1" block                     # written after the verify: not the run's collected output
run "$DA" medium judge-record "$J1"
{ [ "$RC" = 0 ] && has '^judged: pass \(anchors 2/2\) rubric fit@[0-9a-f]{12} model ' && has 'reported: unknown' && has 'never accepts one' && noword && [ "$(records)" = 1 ] \
  && [ "$(stat -c %a "$JLOG")" = 600 ] && [ "$(tail -n 1 "$JLOG" | jq -r .report_sha256)" = "$(sha256sum < "$T/s/runs/$(basename "$J1")/out/report.md" | cut -c1-64)" ]; } \
  && ok "judge-record reads the report local verify saved (judged pass), never a file written at RUN/out/report.md after it, and appends one record" || { no "record pass (rc=$RC)"; shown; }
cp "$JLOG" "$T/log1"
run "$DA" medium judge-record "$J1"
{ [ "$RC" = 1 ] && has 'recorded once' && cmp -s "$JLOG" "$T/log1"; } && ok "a run is recorded once: a second judge-record appends nothing" || { no "second record (rc=$RC)"; shown; }

judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R" --producer claude-code
J2=$(jrun); honest "$J2" block; jverify "$J2"
run "$DA" medium judge-record "$J2" --json
DOC=$OUT
{ [ "$RC" = 0 ] && $JK validate qargi-medium-judge - <<<"$DOC" 2>"$T/v" && jq -e --arg s "$SPECSHA" --argjson ids "$(key "$J2" | jq -c '[.items[].id]')" \
    --arg p "$(sha256sum < "$LIB/media/tale/rubrics/fit/judge-prompt.md" | cut -c1-64)" --arg c "$(jq -r .sha256 "$LIB/media/tale/.pack.json")" \
    '.judged=="block" and .counts and .accepted==false and .candidate.verdict=="block" and .candidate.score==2 and .anchors.agreed==2 and .anchors.total==2
     and .spec.sha256==$s and .rubric.prompt_sha256==$p and .medium.content==$c and (.order.seed|type)=="number" and .order.ids==$ids
     and .judge.runtime=="claude-code" and .judge.family=="claude" and .judge.model_reported=="unknown" and .judge.profile=="review"
     and .producer=={runtime:"claude-code",family:"claude"} and .independence=="same-family"' <<<"$DOC" >/dev/null; } \
  && ok "--json prints a valid qargi-medium-judge record: judged block, pinned to the pack, the prompt, the spec and the seed, same-family with the producer" \
  || { no "record block --json (rc=$RC)"; cat "$T/v"; echo "$DOC" | head -40; }

judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R" --producer codex
J3=$(jrun); honest "$J3" pass yes; jverify "$J3"
run "$DA" medium judge-record "$J3"
{ [ "$RC" = 0 ] && has '^judged: uncalibrated \(anchors 1/2\) rubric fit@' && has 'expected pass, judged block  \(wrong\)' && has 'does not count' && has 'independence different-family' && noword; } \
  && ok "an anchor judged wrong leaves the record uncalibrated: the candidate's pass counts for nothing" || { no "record uncalibrated (rc=$RC)"; shown; }
[ "$(tail -n 1 "$JLOG" | jq -r '.judged + " " + (.counts|tostring) + " " + .candidate.verdict')" = "uncalibrated false pass" ] && ok "the record keeps the candidate's verdict and says it does not count" || no "uncalibrated record: $(tail -n 1 "$JLOG")"

# the key is rebuilt at judge-record and counts only when it matches the commitment: a changed pending file, or a pack that moved since, records nothing
judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R"
J5=$(jrun); honest "$J5" pass; jverify "$J5"; P5=$(pending); cp "$P5" "$T/p5"; n=$(records)
jq '.nonce = "00000000000000000000000000000000"' "$T/p5" > "$P5"
run "$DA" medium judge-record "$J5"
{ [ "$RC" = 1 ] && has 'cannot be rebuilt: it does not match the commitment' && [ "$(records)" = "$n" ]; } \
  && ok "a pending file whose nonce was changed rebuilds no key, and nothing is recorded" || { no "record with a changed nonce (rc=$RC)"; shown; }
cp "$T/p5" "$P5"; cp -r "$LIB/media/tale" "$T/tale-kept"; printf 'x' >> "$LIB/media/tale/rubrics/fit/rubric.md"
run "$DA" medium judge-record "$J5"
{ [ "$RC" = 1 ] && has 'is not the approved content the judge was prepared with' && [ "$(records)" = "$n" ]; } \
  && ok "a pack that moved since the judge was prepared rebuilds no key, and nothing is recorded" || { no "record after the pack moved (rc=$RC)"; shown; }
rm -rf "$LIB/media/tale"; mv "$T/tale-kept" "$LIB/media/tale"

# a record binds to the run prepared for the brief: a plain review run, or another judge's run, has no pending file of its own and records nothing
PLAIN=$(env QARGI_RUN_TMP="$T/rt" "$DA" local prepare --repo "$R" --base main --scratch "$T/scr" --slug plainrev --role review 2>/dev/null | sed -n 's/^RUN=//p')
run "$DA" medium judge-record "$PLAIN"
{ [ -d "$PLAIN" ] && [ "$RC" = 1 ] && has 'no judge.s brief was prepared for' && [ "$(records)" = "$n" ]; } \
  && ok "judge-record of a review run that no judge prepared records nothing" || { no "record of a plain review run (rc=$RC)"; shown; }

# answers outside the closed schema are refused, and nothing is recorded. A run's output, once local verify saved it, does not change, so each
# answer that goes through judge-record is the collected output of a run of its own; the rules of the closed schema are each tried in process too
# (lib/medium_judge.py extract and closed, on the answer and the key of one brief), where a run per answer would cost a prepare and a verify each
n=$(records); cp "$JLOG" "$T/log3"
newjudge() { judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R"; J4=$(jrun); }
refusedanswer() { # RULE WHAT JQ-OF-THE-HONEST-ANSWER: the answer HONEST makes for a passing candidate, changed by the program, is refused with RULE
  newjudge
  answer "$J4" --arg c pass --arg wrong no "$HONEST | $3"
  jverify "$J4"
  run "$DA" medium judge-record "$J4"
  { [ "$RC" = 1 ] && has "refused \[medium-judge-answer\] medium judge-record: the judge's answer in run $(basename "$J4") breaks $1; nothing was recorded" && [ "$(records)" = "$n" ] && noword; } \
    && ok "an answer with $2 is refused ($1) and nothing is recorded" || { no "answer with $2 (rc=$RC)"; shown; }
}
refusedanswer quote "a quote that is not in its item" '.items[0].evidence[0].quote = "A line this tale never had."'
newjudge; JR=$J4
key "$JR" | jq --slurpfile m "$LIB/media/tale/medium.json" '. + {rubric: ($m[0].evidence.judges[0] | {scale, criteria, blocks_below})}' > "$T/key-inproc.json"
ruled() { # RULE WHAT JQ-OF-THE-HONEST-ANSWER [SUFFIX]: the same answer, with SUFFIX (printf text) after the report, read by extract and closed in process
  answer "$JR" --arg c pass --arg wrong no "$HONEST | $3"
  [ -z "${4:-}" ] || printf "$4" >> "$JR/out/report.md"
  local got
  got=$(python3 -I - "$ROOT/lib" "$T/key-inproc.json" "$JR/out/report.md" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
import medium_judge as J
with open(sys.argv[2], encoding="utf-8") as f:
    key = json.load(f)
with open(sys.argv[3], "rb") as f:
    report = f.read()
try:
    J.closed(J.extract(report), key)
except J.Refused as e:
    print(e.rule)
else:
    print("taken")
PY
)
  [ "$got" = "$1" ] && ok "an answer with $2 is refused ($1)" || no "answer with $2: $got, want $1"
}
ruled taken "nothing changed (the honest answer)" '.'
# a quote is the item's characters after NFC alone: no space collapsed or trimmed, and at least 8 characters unless it is a whole text
ruled quote "a quote whose spaces differ from its item" '.items[0].evidence[0].quote = "The  Lantern"'
ruled quote "a quote with a space the item does not have at its end" '.items[0].evidence[0].quote = "The Lantern "'
ruled quote "a quote shorter than 8 characters that is no whole text" '.items[0].evidence[0].quote = "Lantern"'
ruled schema "an empty quote" '.items[0].evidence[0].quote = ""'
ruled schema "an extra field" '.items[0].comment = "a fine tale"'
ruled schema "an extra field at the top" '.summary = "all fine"'
ruled schema "a score off the scale" '.items[1].scores.fit = 9'
ruled schema "a criterion the rubric does not have" '.items[1].scores.style = 4'
ruled verdict "a verdict that does not follow from its score" '.items[2].verdict = (if .items[2].verdict == "pass" then "block" else "pass" end)'
ruled evidence "a low score without a quote" '.items[0].evidence = []'
ruled items "an item missing" '.items = .items[1:]'
ruled items "an item answered twice" '.items[2] = (.items[1])'
# a second answer a Markdown reader shows, in a fence of another style or length, makes the report ambiguous: refused, whatever the first block says
ruled document "a second fenced block of three tildes" '.' '\n~~~ json\n{"items": []}\n~~~\n'
ruled document "a second fenced block of five tildes" '.' '\n~~~~~ json\n{"items": []}\n~~~~~\n'
newjudge; answer "$J4" --arg c pass --arg wrong no "$HONEST"
printf '# Findings\n\nThe tale passes: it is excellent.\n\nverdict: accept\n' > "$J4/out/report.md"
jverify "$J4"
run "$DA" medium judge-record "$J4"
{ [ "$RC" = 1 ] && has 'holds 0 fenced blocks \(0 marked json\)' && has 'breaks document' && ! has 'excellent' && [ "$(records)" = "$n" ]; } \
  && ok "free text is never a verdict: a report with no json block is refused (document) and its text is not shown" || { no "free text (rc=$RC)"; shown; }
newjudge; answer "$J4" --arg c pass --arg wrong no "$HONEST"
printf '\n````json\n{"items": []}\n````\n' >> "$J4/out/report.md"
jverify "$J4"
run "$DA" medium judge-record "$J4"
{ [ "$RC" = 1 ] && has 'holds 2 fenced blocks' && has 'breaks document' && [ "$(records)" = "$n" ]; } \
  && ok "a report with a second fenced block of four backticks is refused (document), and nothing is recorded" || { no "a second block of four backticks (rc=$RC)"; shown; }
cmp -s "$T/log3" "$JLOG" && ok "a refused answer leaves the judge log as it was" || no "the judge log changed on a refusal"
cmp -s "$T/log1" <(head -n 1 "$JLOG") && ok "the judge log is append-only: the first record is byte for byte what it was" || no "the first record changed"

# the lead's verbs, refused to a member; a spec the schema refuses is never judged
mkdir -p "$T/scr2"
run env QARGI_MEMBER_RUN="$J4" "$DA" medium judge tale "$GOOD" --rubric fit --scratch "$T/scr2" --repo "$R"
{ [ "$RC" = 2 ] && has "is the lead's" && [ -z "$(ls "$T/scr2")" ]; } && ok "a member's run is refused medium judge, and nothing is prepared" || { no "member judge (rc=$RC)"; shown; }
answer "$J4" --arg c pass --arg wrong no "$HONEST"
run env QARGI_MEMBER_RUN="$J4" "$DA" medium judge-record "$J4"
{ [ "$RC" = 2 ] && has "is the lead's" && [ "$(records)" = "$n" ]; } && ok "a member's run is refused medium judge-record, and nothing is recorded" || { no "member judge-record (rc=$RC)"; shown; }
run env QARGI_MEMBER_RUN="$J4" "$DA" medium judged tale
{ [ "$RC" = 2 ] && has "is the lead's" && ! has '^TIME ' && ! has ' fit@'; } && ok "a member's run is refused medium judged, and reads no record" || { no "member judged (rc=$RC)"; shown; }
judge tale "$T/bad-schema.json" --rubric fit --scratch "$T/scr2" --repo "$R"
{ [ "$RC" = 1 ] && has 'is not judged' && [ -z "$(ls "$T/scr2")" ]; } && ok "a spec that fails the schema step is not judged, and no run is prepared" || { no "judge of a bad spec (rc=$RC)"; shown; }
judge tale "$GOOD" --rubric nosuch --scratch "$T/scr2" --repo "$R"
{ [ "$RC" = 1 ] && has 'has no judge of rubric nosuch' && [ -z "$(ls "$T/scr2")" ]; } && ok "a rubric the medium does not judge with is refused" || { no "unknown rubric (rc=$RC)"; shown; }
# egress: a judge's brief holds the whole candidate and goes to a hosted model, so a candidate with a field outside egress.judge is never judged, and
# nothing is redacted. Variants of tale, each approved by its own content hash: one that lets no field reach a judge, one that keeps the narration back.
tvariant() { # NAME JQ: a copy of the library's tale named NAME, its medium.json edited by JQ, approved by its own content hash
  local d=$LIB/media/$1; rm -rf "$d"; cp -r "$LIB/media/tale" "$d"
  jq --arg n "$1" "$2 | .name = \$n" "$d/medium.json" > "$d/m.tmp" && mv "$d/m.tmp" "$d/medium.json"
  jq --arg h "$(python3 -I lib/packs_check.py hash "$d")" '.sha256 = $h' "$d/.pack.json" > "$d/p.tmp" && mv "$d/p.tmp" "$d/.pack.json"
}
tvariant tale-nojudge 'del(.egress.judge)'
judge tale-nojudge "$GOOD" --rubric fit --scratch "$T/scr2" --repo "$R"
{ [ "$RC" = 1 ] && has 'refused \[medium-egress\] medium judge: the candidate holds title, a field the medium tale-nojudge does not let reach a hosted judge' \
  && has 'egress\.judge: none' && [ -z "$(ls "$T/scr2")" ]; } && ok "a medium that declares no judge egress is never judged (medium-egress), and no run is prepared" || { no "judge without egress.judge (rc=$RC)"; shown; }
tvariant tale-nonarr '.egress.judge -= ["pages[].narration_text"]'
judge tale-nonarr "$GOOD" --rubric fit --scratch "$T/scr2" --repo "$R"
{ [ "$RC" = 1 ] && has 'the candidate holds pages\[\]\.narration_text, which the medium tale-nonarr does not let reach a hosted judge' && has 'refused \[medium-egress\]' \
  && [ -z "$(ls "$T/scr2")" ]; } && ok "a candidate with a field the medium keeps back from a judge is refused, never sent with the field cut out" || { no "judge with a field kept back (rc=$RC)"; shown; }
rm -rf "$LIB/media/tale-nojudge" "$LIB/media/tale-nonarr"

# judged lists the records
run "$DA" medium judged tale
{ [ "$RC" = 0 ] && has '^TIME +RUBRIC +SPEC +JUDGED +ANCHORS +MODEL +INDEPENDENCE +RUN$' && [ "$(grep -cE ' fit@[0-9a-f]{12} ' <<<"$OUT")" = 3 ] \
  && has ' pass +2/2 ' && has ' block +2/2 ' && has ' uncalibrated +1/2 ' && noword; } && ok "medium judged lists every record of the medium" || { no "judged (rc=$RC)"; shown; }
run "$DA" medium judged tale "${SPECSHA:0:8}"
{ [ "$RC" = 0 ] && [ "$(grep -cE ' fit@' <<<"$OUT")" = 3 ]; } && ok "and of one spec, by a prefix of its sha256" || { no "judged by sha (rc=$RC)"; shown; }
run "$DA" medium judged tale 0000
{ [ "$RC" = 0 ] && has '^no judge records of medium tale and spec 0000'; } && ok "a prefix no record has lists nothing" || { no "judged none (rc=$RC)"; shown; }
# a damaged judge log is reported, never trusted: a line the writer could not have written is neither shown as a result nor taken for a run
judge tale "$GOOD" --rubric fit --scratch "$T/scr" --repo "$R"; J6=$(jrun); honest "$J6" pass; jverify "$J6"
cp "$JLOG" "$T/log-good"; nl=$(( $(wc -l < "$JLOG") + 1 ))
head -n 1 "$T/log-good" | jq -c '.accepted = true | .judged = "accepted"' >> "$JLOG"
run "$DA" medium judged tale
{ [ "$RC" = 1 ] && has "judge log .* is damaged: line $nl breaks the registry file" && ! has '^TIME ' && ! has ' accepted +2/2 '; } \
  && ok "medium judged refuses a log with a row that says accepted, and lists nothing" || { no "judged of a log with an accepted row (rc=$RC)"; shown; }
cp "$T/log-good" "$JLOG"; tail -n 1 "$T/log-good" | jq -c '.judged = "pass"' >> "$JLOG"
run "$DA" medium judged tale
{ [ "$RC" = 1 ] && has "is damaged: line $nl has a result that does not follow" && ! has '^TIME '; } \
  && ok "and a row whose result does not follow from its anchors (an uncalibrated record turned pass)" || { no "judged of a log with a changed result (rc=$RC)"; shown; }
cp "$T/log-good" "$JLOG"; jq -nc --arg r "$(basename "$J6")" '{kind: "qargi-medium-judge", run: $r}' >> "$JLOG"; cp "$JLOG" "$T/log-partial"
run "$DA" medium judge-record "$J6"
{ [ "$RC" = 1 ] && has "is damaged: line $nl " && has 'nothing was recorded' && cmp -s "$JLOG" "$T/log-partial"; } \
  && ok "judge-record appends nothing to a damaged log: a partial row naming the run does not stand for its record" || { no "record into a damaged log (rc=$RC)"; shown; }
cp "$T/log-good" "$JLOG"
run "$DA" medium judge-record "$J6"
{ [ "$RC" = 0 ] && [ "$(records)" = "$nl" ]; } && ok "with the log put back, the run is recorded" || { no "record after the log is put back (rc=$RC)"; shown; }
! grep -rqi verified "$T/s/media" && ok "no judge record or key uses the word a code check earns" || no "the judge's state says verified"

# --- 11. a task of a medium: qargi local prepare --medium NAME writes the MEDIUM section and records the medium; qargi local verify checks the returned spec
# (lib/medium_task.py). The shipped storybook is seeded into the library; a variant of it (a copy approved by its own hash) stands for a medium of mode render, one that
# requires a skill, and one that is not approved. A run without --medium is compared with the same run of a task with one: only the section and the registry fields differ.
fresh; run "$QA" packs seed --install
[ "$RC" = 0 ] && ok "the library of the task tests holds the shipped storybook" || { no "seed for the task tests (rc=$RC)"; shown; }
MR=$T/mrepo; MS=$T/mruns; mkdir -p "$MS"
git init -q -b main "$MR" && mkdir -p "$MR/tests" && printf '#!/bin/sh\nexit 0\n' > "$MR/tests/check.sh" && chmod +x "$MR/tests/check.sh"
git -C "$MR" add -A && git -C "$MR" -c user.name=t -c user.email=t@example.net commit -q -m one
printf 'Write a short picture book about a lost kite.\n' > "$T/mtask.txt"
REGF=$T/s/local-runs.jsonl
mprep() { # ARGS...: prepare in the repository of the task tests, a run each; RUN is set from its output
  QARGI_RUN_TMP=$T run "$QA" local prepare --repo "$MR" --base main --scratch "$MS" --task-file "$T/mtask.txt" --done 'bash tests/check.sh' "$@"
  RUN=$(sed -n '1,/^$/s/^RUN=//p' <<<"$OUT"); TMPD=$(sed -n '1,/^$/s/^TMP=//p' <<<"$OUT")
}
mruns() { find "$MS" -maxdepth 1 -name 'qargi.??????' | wc -l; }
regline() { jq -c --arg r "$1" 'select(.run == $r)' "$REGF"; }
SBHASH=$(python3 -I lib/packs_check.py hash "$LIB/media/storybook")

mprep --slug sb --role write --medium storybook
{ [ "$RC" = 0 ] && [ -f "$RUN/task.md" ] && has "^MEDIUM=storybook 1\.0\.0 $SBHASH\$" && has '^TASK_FILE='; } && ok "prepare --medium storybook makes the run and prints the medium, its version and content hash" || { no "prepare --medium (rc=$RC)"; shown; }
MRUN=$RUN; MTMP=$TMPD
TB=$MRUN/task.md
{ grep -qx "MEDIUM: storybook 1.0.0 (content $SBHASH)" "$TB" && grep -qF 'write the spec as plain text (application/json) in your clone at book.json' "$TB" && grep -qF "$MRUN/medium/spec.schema.json" "$TB" \
  && grep -qE '^  produce: mode patch, modality text, for role write$' "$TB"; } \
  && ok "the task block has a MEDIUM section: name, version, content hash, the spec path and the schema's place" || { no "MEDIUM section head"; sed -n '/^MEDIUM:/,/^CARD:/p' "$TB" | head -30; }
cmp -s "$MRUN/medium/spec.schema.json" "$SB/spec.schema.json" && ok "a copy of spec.schema.json is in the run, where the member reads it" || no "schema copy in the run"
{ grep -qE '^    - schema \(gate\): ' "$TB" && grep -qE '^    - page-count \(gate\): built in count: pages has 2 to 16 items' "$TB" && grep -qE '^    - reading-level \(report\): ' "$TB" \
  && grep -qE '^    - plain-text \(gate\): ' "$TB"; } && ok "it lists the mechanical checks that will run, which gate and which only report" || { no "MEDIUM checks"; sed -n '/^MEDIUM:/,/^CARD:/p' "$TB" | head -30; }
grep -qF 'egress: only pages[].illustration_brief, pages[].narration_text may leave the machine later' "$TB" \
  && ok "it states the egress rule" || { no "MEDIUM egress"; sed -n '/^MEDIUM:/,/^CARD:/p' "$TB" | head -30; }
{ grep -qE '^  vocabulary: .*checked .*judged .*accepted ' "$TB" && grep -qx '  requires skills: none' "$TB"; } && ok "it names the three states, and the skills the medium requires (none)" || no "MEDIUM vocabulary"
sed -n '/^MEDIUM:/,/^TASK:/p' "$TB" | grep -qi 'verified' && no "the MEDIUM section uses the word of a code check" || ok "the MEDIUM section never uses the word a code check earns"
{ [ "$(grep -n '^MEDIUM:' "$TB" | cut -d: -f1)" -lt "$(grep -n '^TASK:' "$TB" | cut -d: -f1)" ] && [ "$(grep -n '^RUN_DIR:' "$TB" | cut -d: -f1)" -lt "$(grep -n '^MEDIUM:' "$TB" | cut -d: -f1)" ] \
  && ! grep -E '^(SCOPE|DONE|BASE|BASE_SHA):' <(sed -n '/^MEDIUM:/,/^TASK:/p' "$TB") >/dev/null; } && ok "the section stands between the paths and TASK and starts none of the lines review check reads" || no "MEDIUM section place"
[ "$(regline "$MRUN" | jq -r '.medium + " " + .medium_content')" = "storybook $SBHASH" ] && ok "the registry line records the medium name and its content hash" || no "registry line: $(regline "$MRUN")"
# a run without --medium: the same task block and registry line but for what the medium adds
mprep --slug plain --role write
PRUN=$RUN; PTMP=$TMPD
norm_tb() { sed -e "s|$1|<RUN>|g" -e "s|$2|<TMP>|g" "$3"; }
{ [ "$RC" = 0 ] && ! has '^MEDIUM=' && ! grep -q 'MEDIUM' "$PRUN/task.md" && [ ! -e "$PRUN/medium" ] && regline "$PRUN" | jq -e '(has("medium") or has("medium_content")) | not' >/dev/null; } \
  && ok "a run without --medium has no MEDIUM section, line, directory or registry field" || { no "plain run (rc=$RC)"; shown; }
diff <(norm_tb "$PRUN" "$PTMP" "$PRUN/task.md") <(norm_tb "$MRUN" "$MTMP" "$TB" | awk '/^MEDIUM:/ {skip = 1} skip && /^$/ {skip = 0; next} !skip') >/dev/null \
  && ok "the task block of a medium run is the plain one with the MEDIUM section added, byte for byte" || { no "the task block of a plain run differs from the medium run's but for the section"; diff <(norm_tb "$PRUN" "$PTMP" "$PRUN/task.md") <(norm_tb "$MRUN" "$MTMP" "$TB") | head -8; }

# the refusals: each makes nothing
n0=$(mruns); l0=$(wc -l < "$REGF")
mprep --slug nosuch --role write --medium nosuch
{ [ "$RC" = 1 ] && has 'refused \[medium-unknown\] local prepare: no medium nosuch in the library' && [ "$(mruns)" = "$n0" ] && [ "$(wc -l < "$REGF")" = "$l0" ]; } \
  && ok "an unknown medium is refused (medium-unknown), and nothing is made or registered" || { no "unknown medium (rc=$RC)"; shown; }
mprep --slug badrole --role build --medium storybook
{ [ "$RC" = 1 ] && has 'refused \[medium-role\] local prepare: the medium storybook is produced by the roles write, not by build' && [ "$(mruns)" = "$n0" ]; } \
  && ok "a role the medium does not name is refused (medium-role)" || { no "wrong role (rc=$RC)"; shown; }
addmed() { # NAME JQ: a copy of the library's storybook named NAME, its medium.json edited by JQ, approved by its own content hash
  local d=$LIB/media/$1; rm -rf "$d"; cp -r "$LIB/media/storybook" "$d"
  jq --arg n "$1" "$2 | .name = \$n" "$d/medium.json" > "$d/m.tmp" && mv "$d/m.tmp" "$d/medium.json"
  jq --arg h "$(python3 -I lib/packs_check.py hash "$d")" '.sha256 = $h' "$d/.pack.json" > "$d/p.tmp" && mv "$d/p.tmp" "$d/.pack.json"
}
addmed storybook-render '.produce.mode = "render" | .generator_needs = {modality: "image", unit: "images", constraints: {}}'
run "$QA" medium lint "$LIB/media/storybook-render" --name storybook-render
[ "$RC" = 0 ] && ok "the render variant is a valid medium of mode render" || { no "render variant lint (rc=$RC)"; shown; }
mprep --slug render --role write --medium storybook-render
{ [ "$RC" = 1 ] && has 'refused \[medium-mode\] local prepare: the medium storybook-render is made by mode render, which is not built yet' && [ "$(mruns)" = "$n0" ] && [ "$(wc -l < "$REGF")" = "$l0" ]; } \
  && ok "mode render is refused with a clear not-yet refusal (medium-mode)" || { no "render mode (rc=$RC)"; shown; }
addmed storybook-un '.description = "an unapproved copy"'; rm "$LIB/media/storybook-un/.pack.json"
mprep --slug un --role write --medium storybook-un
{ [ "$RC" = 1 ] && has 'refused \[medium-unapproved\] local prepare: the medium pack storybook-un is unapproved' && [ "$(mruns)" = "$n0" ]; } \
  && ok "a medium without an approval is refused (medium-unapproved)" || { no "unapproved medium (rc=$RC)"; shown; }
addmed storybook-dr '.description = "a drifted copy"'; printf 'x' >> "$LIB/media/storybook-dr/review/template"
mprep --slug dr --role write --medium storybook-dr
{ [ "$RC" = 1 ] && has 'refused \[medium-unapproved\] local prepare: the medium pack storybook-dr is drift' && [ "$(mruns)" = "$n0" ]; } \
  && ok "a medium whose content moved from its approval is refused too" || { no "drifted medium (rc=$RC)"; shown; }
mprep --slug ../x --role write --medium storybook
[ "$RC" = 2 ] && ok "a bad slug is still a usage error" || { no "slug (rc=$RC)"; shown; }
QARGI_RUN_TMP=$T run "$QA" local prepare --done true --repo "$MR" --base main --scratch "$MS" --slug nofile --role write --medium storybook
{ [ "$RC" = 2 ] && has -- '--medium goes with --task-file' && [ "$(mruns)" = "$n0" ]; } && ok "--medium without --task-file is a usage error" || { no "medium without a task file (rc=$RC)"; shown; }

# the skills a medium requires are listed, and a skill the role is not linked to is warned of (the delivery of skills is not changed)
addmed storybook-skill '.produce.requires_skills = ["picture-book-style"]'
mprep --slug skill --role write --medium storybook-skill
{ [ "$RC" = 0 ] && grep -qx '  requires skills: picture-book-style' "$RUN/task.md" && grep -q '^  warning: this repository is in no project, so no skill is linked' "$RUN/task.md" \
  && has 'warning: the medium storybook-skill requires picture-book-style'; } \
  && ok "a required skill is listed in the task block, with a warning when no skill is linked to the role" || { no "required skills (rc=$RC)"; shown; }
jq -n --arg p "$MR" '{schema:1,project:"medproj",repo:{url:"https://github.com/example/medproj",path:$p,long_lived:["main"]},roles:{write:{base:"main",push:{mode:"none"}}},models:{provider:{local:"claude-code",cloud:"claude-platform"}},memory:{},budget_cents:500}' > "$T/c/projects/medproj.json"
mprep --slug skillp --role write --medium storybook-skill
{ [ "$RC" = 0 ] && grep -q '^  warning: not linked to the role of this run: picture-book-style' "$RUN/task.md" && has 'requires picture-book-style, not linked to the role'; } \
  && ok "and in a project, a warning that names the skill the role is not linked to" || { no "required skills in a project (rc=$RC)"; shown; }
rm -f "$T/c/projects/medproj.json"

# verify: a run returning a good book passes and its output carries the check's result line; a bad book, or none, fails and records nothing
member_book() { # RUN JQ: the member's part: the book (the good one edited by JQ) committed in the clone at book.json, its patch in OUT
  jq "$2" "$BOOK" > "$1/clone/book.json"
  git -C "$1/clone" add book.json && git -C "$1/clone" -c user.name=t -c user.email=t@example.net commit -q -m "the book"
  mkdir -p "$1/out/patches" && git -C "$1/clone" format-patch -q -o "$1/out/patches" origin/main
}
verified() { regline "$1" | jq -e '.verified' >/dev/null 2>&1; }
member_book "$MRUN" '.'
run "$QA" local verify "$MRUN"
{ [ "$RC" = 0 ] && has '^medium storybook 1\.0\.0 \(content [0-9a-f]{16}, approved\)' && has '^state: checked; judged: no' && has "^medium check: storybook: checked \(spec book\.json, medium content $SBHASH\)\$" \
  && has '^medium series: sha256 [0-9a-f]{64} of 1 patch\(es\), applied on [0-9a-f]{12}: tip [0-9a-f]{12}$' && has '^spec book\.json \(the returned series\) sha256 ' && verified "$MRUN"; } \
  && ok "verify of a run that returned a good book.json passes, prints the check and its result line, and records the verify" || { no "verify of a good book (rc=$RC)"; shown; echo "$OUT" | tail -8; }
mprep --slug badbook --role write --medium storybook
BRUN=$RUN
member_book "$BRUN" '.names = "real"'
run "$QA" local verify "$BRUN"
{ [ "$RC" = 1 ] && has '^schema +fail' && has '^medium check: storybook: not checked' && has 'the medium check of the spec failed, so this run is not verified' && ! verified "$BRUN"; } \
  && ok "verify of a run that returned a bad book.json fails, like a failing gate, and records no verify" || { no "verify of a bad book (rc=$RC)"; shown; echo "$OUT" | tail -8; }
mprep --slug nobook --role write --medium storybook
NRUN=$RUN
run "$QA" local verify "$NRUN"
{ [ "$RC" = 1 ] && has '^medium check: storybook: not checked: the run returned no patch, so its series holds no book\.json' && ! verified "$NRUN"; } \
  && ok "and a run that returned no book.json fails" || { no "verify without a book (rc=$RC)"; shown; }
# the spec checked is the one the returned series holds, the bytes review apply would apply, never the work tree's: a good book.json left in the work
# tree does not stand for a series that leaves it out, or that holds a bad one
mprep --slug treebook --role write --medium storybook
TRUN=$RUN
printf 'notes\n' > "$TRUN/clone/notes.txt"
git -C "$TRUN/clone" add notes.txt && git -C "$TRUN/clone" -c user.name=t -c user.email=t@example.net commit -q -m "notes, no book"
mkdir -p "$TRUN/out/patches" && git -C "$TRUN/clone" format-patch -q -o "$TRUN/out/patches" origin/main
cp "$BOOK" "$TRUN/clone/book.json"
run "$QA" local verify "$TRUN"
{ [ "$RC" = 1 ] && has '^medium check: storybook: not checked: the returned series holds no book\.json at the tip of its 1 patch\(es\)' && ! has '^schema ' && ! verified "$TRUN"; } \
  && ok "a series without book.json is not checked, whatever good book.json the work tree holds" || { no "verify of a series without the book (rc=$RC)"; shown; }
mprep --slug badseries --role write --medium storybook
SRUN=$RUN
member_book "$SRUN" '.names = "real"'
cp "$BOOK" "$SRUN/clone/book.json"
run "$QA" local verify "$SRUN"
{ [ "$RC" = 1 ] && has "^medium check: storybook: not checked: book\.json in the run's work tree is not the one the returned series holds" && ! has '^schema +pass' && ! verified "$SRUN"; } \
  && ok "a series whose book.json is bad is not checked by the good one the work tree holds" || { no "verify of a bad series with a good work tree (rc=$RC)"; shown; }
# the pack is read once at verify, into a private copy bound to the content hash prepare recorded: an approved pack that takes the library's place
# while verify runs (here, right after the first lint) decides nothing, and the checks are those of the content the run was prepared with
SBK=$T/sb-kept; STRICT=$T/sb-strict; rm -rf "$SBK" "$STRICT"; cp -r "$LIB/media/storybook" "$SBK"; cp -r "$SBK" "$STRICT"
jq '.evidence.checks[0].params.max = 2' "$SBK/medium.json" > "$STRICT/medium.json"
jq --arg h "$(python3 -I lib/packs_check.py hash "$STRICT")" '.sha256 = $h' "$SBK/.pack.json" > "$STRICT/.pack.json"
OUT=$(python3 -I - "$ROOT/lib" "$LIB/media/storybook" "$STRICT" "$SBHASH" "$MRUN" 2>&1 <<'PY'
import shutil, sys
sys.path.insert(0, sys.argv[1])
import medium as M
import medium_task as MT
lib, strict, want, run = sys.argv[2:6]
orig, swapped = M.lint, []
def lint(root, name=None):
    found = orig(root, name)
    if not swapped:
        swapped.append(root)
        shutil.rmtree(lib)
        shutil.copytree(strict, lib)
    return found
M.lint = lint
sys.exit(MT.main(["verify", "storybook", want, run]))
PY
); RC=$?
{ [ "$RC" = 0 ] && has "^medium check: storybook: checked \(spec book\.json, medium content $SBHASH\)\$" && has '^page-count +pass' \
  && [ "$(python3 -I lib/packs_check.py hash "$LIB/media/storybook")" != "$SBHASH" ]; } \
  && ok "an approved pack put in the library's place during verify decides nothing: the spec is checked by the content prepare recorded" || { no "pack swapped during verify (rc=$RC)"; shown; }
rm -rf "$LIB/media/storybook"; cp -r "$SBK" "$LIB/media/storybook"
printf 'x' >> "$LIB/media/storybook/review/template"
member_book "$NRUN" '.'
run "$QA" local verify "$NRUN"
{ [ "$RC" = 1 ] && has "^medium check: storybook: not checked: the medium's content is not the content this run was prepared with" && ! verified "$NRUN"; } \
  && ok "a medium whose content moved since prepare is not checked and fails the verify" || { no "drifted medium at verify (rc=$RC)"; shown; }

# a run without --medium: verify says nothing of a medium
run "$QA" local verify "$PRUN"
{ [ "$RC" = 0 ] && ! grep -qi 'medium' <<<"$OUT"; } && ok "verify of a run without --medium prints nothing of a medium" || { no "verify of a plain run (rc=$RC)"; shown; }

[ "$fail" = 0 ] && echo "all ok" || { echo "FAILED"; exit 1; }
