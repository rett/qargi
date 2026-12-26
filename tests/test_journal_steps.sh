#!/usr/bin/env bash
# journal_steps (lib/local.sh) answers, for all changed refs of a verify at once, which verbs of the lead's ref journal explain each change. It decides
# whether a change is accepted, so this test holds the function it replaced, which read the whole journal for one change (`one`, below, word for word), and
# compares the two on generated journals: moves, creations, deletions, rewrites and chains of them out of order, lines of another repository, of origin and of
# a URL, lines older than the run, bad lines, names that are not UTF-8, reasons with control bytes. Any difference fails. Then: more changes than go into one jq,
# a jq that fails when it is given many (each change is then asked alone), a jq or a journal that cannot be read (3, and nothing is explained), and the number of
# jq starts for many changes.
# Run: bash tests/test_journal_steps.sh [SEED]
set -u
SRC=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=hermetic.sh
. "$SRC/tests/hermetic.sh"
T=$(mktemp -d); fail=0
ok() { echo "ok   $*"; }
no() { echo "FAIL $*"; fail=1; }

sed -n '/^JOURNAL_REPO_JQ=/p' "$SRC/lib/lib.sh" > "$T/fn"; grep -q . "$T/fn" || { no "lib/lib.sh has no JOURNAL_REPO_JQ"; exit 1; }
# shellcheck source=/dev/null
. "$T/fn"
for f in jq_exact journal_steps; do
  case $f in jq_exact) sed -n '/^jq_exact() {.*}$/p' "$SRC/lib/local.sh";; *) sed -n "/^declare -gA JSTEPS=()\$/p; /^$f() {/,/^}/p" "$SRC/lib/local.sh";; esac > "$T/fn"
  grep -q "^$f() {" "$T/fn" || { no "lib/local.sh has no function $f to test"; exit 1; }
  # shellcheck source=/dev/null
  . "$T/fn"
done

# the function before it read the journal once: 0 and the verbs that explain the change of the ref $2 on the side $1 from $3 to $4, 1 when no line does, 3 when
# the journal or jq could not be read. Do not change it.
# shellcheck disable=SC2153  # CREPO_KEY, CURLK, JSTART and DA_STATE are what compare sets
one() {
  local f=$DA_STATE/ref-journal.jsonl rp out
  local git_why='a commit made on the branch with git; the verb took the branch with it'
  [ -f "$f" ] && [ -n "${JSTART:-}" ] || return 1
  rp=${CREPO_KEY-}
  [ -n "$rp" ] || [ -n "${CURLK:-}" ] || return 1
  jq_exact "$rp" && jq_exact "${CURLK:-}" && jq_exact "$2" || return 1
  out=$(jq -nRre --arg r "$rp" --arg u "${CURLK:-}" --arg side "$1" --arg n "$2" --arg o "$3" --arg w "$4" --arg g "$git_why" --argjson s "$JSTART" '
    def mine: if $side == "remote" then .remote == "origin" and (($r != "" and .repo == $r) or ($u != "" and .url == $u))
              else (has("remote") | not) and $r != "" and .repo == $r end;
    [ inputs | fromjson? | select(type == "object" and .ref == $n and (.epoch // 0) >= $s and mine and (.old | type) == "string" and (.new | type) == "string") ] as $e
    | reduce range(0; ($e | length) + 1) as $i ({($o): -1};
        reduce range(0; $e | length) as $j (.; if has($e[$j].old) and (has($e[$j].new) | not) then .[$e[$j].new] = $j else . end))
    | select($w != $o and has($w)) | . as $p
    | [ $w | recurse(if . != $o then $e[$p[.]].old else empty end) | select(. != $o) | $e[$p[.]] ] | reverse
    | map({l: (if .verb == "ref:rewrite" then "a rewrite (qargi ref record --rewrite: " + ((.why // "") | tostring) + ")" else "qargi " + ((.verb // "?") | tostring | sub(":"; " ")) end),
           g: (if .why == $g and (((.verb // "") | tostring | startswith("ref:")) | not) then 1 else 0 end)})
    | reduce .[] as $v ([]; (map(.l) | index($v.l)) as $k | if $k == null then . + [$v] else .[$k].g += $v.g end)
    | map(.l + (if .g > 0 then " (\(.g) commit" + (if .g == 1 then "" else "s" end) + " made with git, taken by the verb)" else "" end))
    | join(", ")' "$f" 2>/dev/null) || { [ "$?" = 4 ] && return 1; return 3; }
  [ -n "$out" ] || return 1
  printf '%s\n' "$out" | LC_ALL=C tr -d '\000-\011\013-\037\177'
}

# the generated cases: CASE/state/ref-journal.jsonl, CASE/ask (SIDE NAME OLD NEW, each ended by a NUL) and CASE/env (start, repository, URL key, the same way)
cat > "$T/generate.py" <<'EOF'
import json, os, random, sys
out, seed, cases, asks = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
R = random.Random(seed)
ZERO = "0" * 40
GIT = "a commit made on the branch with git; the verb took the branch with it"
REPOS = ["/srv/r/.git", "/srv/other/.git", "/srv/enc\ufffdrepo/.git"]
URLS = ["example.net/r", "example.net/other"]
VERBS = ["feature:merge", "feature:finish", "review:apply", "ref:rewrite", "ref:note", "release:finish", "a:b:c", "", None, 7, "x\ty", "nl\n", "nul\0x", "\u00e9:\u4e00"]
WHYS = [GIT] * 6 + ["", None, 3, "plain reason", "tabs\tand \x1b[31mcolour", "two\nlines", "ends\n", "ends\n\x01", "nul\0in it", "del\x7f", "\u00e9\u4e00", {"k": 1}, ["l"]]
EPOCHS = [100, 101, 150, 200] * 4 + [99, 99.5, 0, None, "text", True]


def line(ref, shas):
    e = {"epoch": R.choice(EPOCHS), "verb": R.choice(VERBS), "repo": R.choice(REPOS[:1] * 12 + REPOS), "ref": ref, "old": R.choice(shas), "new": R.choice(shas)}
    if R.random() < .7:
        e["why"] = R.choice(WHYS)
    side = R.random()
    if side < .45:
        e["remote"] = R.choice(["origin"] * 6 + ["up", None])
        if R.random() < .4:
            e["url"] = R.choice(URLS)
            if R.random() < .7:
                del e["repo"]
    for k in ("epoch", "verb", "old", "new", "ref", "repo"):
        if R.random() < .02:
            e.pop(k, None)
        elif R.random() < .02:
            e[k] = R.choice([None, 5, [], {}, False])
    return json.dumps(e, ensure_ascii=R.random() < .5).encode("utf-8", "surrogatepass")


for c in range(cases):
    d = os.path.join(out, "%03d" % c)
    os.makedirs(os.path.join(d, "state"))
    names = ["refs/heads/%s%d" % (R.choice(["agent/x", "feature/", "\u00e9", "develop", "a$b;c", "q\"'"]), i) for i in range(asks // 2)] + ["refs/tags/0.%d" % i for i in range(3)] + ["refs/heads/bad\ufffd"]
    shas = [ZERO] + ["%040x" % R.getrandbits(160) for _ in range(R.choice([2, 3, 5]))]
    lines = [line(R.choice(names), shas) for _ in range((12 if asks > 250 else R.choice([0, 3, 12, 24, 24, 24])) * len(names))]
    plain = [e for e in map(json.loads, lines) if all(isinstance(e.get(k), str) for k in ("ref", "old", "new"))]
    for _ in range(len(lines) // 8):
        lines.insert(R.randrange(len(lines) + 1), R.choice([b"", b"{", b"not json", b"[]", b"3", b"null", b'"refs/heads/develop3"', lines[0][:-9], b'{"ref": "refs/heads/bad\xff", "epoch": 100}',
                                                           lines[0] + b"\r", lines[0] + lines[0], b"\xff\xfe" + lines[0], lines[0].replace(b"refs/heads/", b"refs/heads/\xff")]))
    with open(os.path.join(d, "state", "ref-journal.jsonl"), "wb") as f:
        f.write(b"\n".join(lines) + (b"\n" if R.random() < .8 else b""))
    ask, seen = [], set()
    while len(ask) < asks:   # from the old value of a line of the ref to the new one of another (there may be a way through the lines), or any two values
        side, name = R.choice(["local", "remote"]), R.choice(names).encode()
        if R.random() < .1:
            name = R.choice([b"refs/heads/bad\xff", b"refs/heads/\xffdevelop3", b"refs/heads/none"])
        if (side, name) in seen:
            continue
        seen.add((side, name))
        o, w = R.sample(shas, 2) if R.random() < .95 else [shas[0]] * 2
        mine = [e for e in plain if e["ref"].encode() == name and (e.get("remote") == "origin") == (side == "remote")]
        if mine and R.random() < .8:
            o, w = R.choice(mine)["old"], R.choice(mine)["new"]
        ask.append((side.encode(), name, o.encode(), w.encode()))
    with open(os.path.join(d, "ask"), "wb") as f:
        f.write(b"".join(x + b"\0" for q in ask for x in q))
    env = [R.choice([b"100"] * 12 + [b"", b"0", b"x y"]), R.choice([REPOS[0].encode()] * 12 + [REPOS[2].encode(), b"/srv/enc\xffrepo/.git", b""]), R.choice([b"", URLS[0].encode()] * 5 + [b"bad\xffkey"])]
    with open(os.path.join(d, "env"), "wb") as f:
        f.write(b"".join(x + b"\0" for x in env))
EOF

# ask_both DIR: the changes of DIR asked of both functions; counts in ASKED, EXPLAINED and DIFFER, a difference is printed. One change that could not be read (3)
# makes the whole answer 3 with nothing explained (counted in UNREAD)
ASKED=0 EXPLAINED=0 DIFFER=0 UNREAD=0 REWRITES=0 GITMADE=0 CHAINS=0
ask_both() {
  local -a ask env; local i k want got rc=0 one_rc was=0
  mapfile -d '' -t ask < "$1/ask"; mapfile -d '' -t env < "$1/env"
  # shellcheck disable=SC2034  # read by the two functions
  DA_STATE=$1/state JSTART=${env[0]} CREPO_KEY=${env[1]} CURLK=${env[2]}
  journal_steps "${ask[@]}" || rc=$?
  for ((i = 0; i < ${#ask[@]}; i += 4)); do
    k="${ask[i]} ${ask[i + 1]}"; ASKED=$((ASKED + 1))
    want=none; one_rc=0; got=$(one "${ask[@]:i:4}" 2>/dev/null) || one_rc=$?
    case $one_rc in 0) want="by $got"; EXPLAINED=$((EXPLAINED + 1));; 1) ;; *) was=3;; esac
    case $want in *"a rewrite ("*) REWRITES=$((REWRITES + 1));; esac
    case $want in *"made with git"*) GITMADE=$((GITMADE + 1));; esac
    case $want in *", "*) CHAINS=$((CHAINS + 1));; esac
    got=none; [ -z "${JSTEPS[$k]+x}" ] || got="by ${JSTEPS[$k]}"
    [ "$want" = "$got" ] || { DIFFER=$((DIFFER + 1)); [ "$DIFFER" -gt 5 ] || printf 'differs in %s: %q %q -> %q: was %q, is %q\n' "$1" "$k" "${ask[i + 2]}" "${ask[i + 3]}" "$want" "$got"; }
  done
  [ "$was" = 0 ] || UNREAD=$((UNREAD + 1))
  [ "$rc" = "$was" ] || { DIFFER=$((DIFFER + 1)); echo "differs in $1: the exit status was $was, is $rc"; }
}

SEED=${1:-20261222}
python3 -I "$T/generate.py" "$T/cases" "$SEED" 60 9 || no "the generator failed"
for d in "$T"/cases/*/; do ask_both "${d%/}"; done
[ "$DIFFER" = 0 ] && [ "$ASKED" = 540 ] && ok "one reading of the journal answers $ASKED changes in 60 generated journals as one reading for each did (seed $SEED)" || no "$DIFFER of $ASKED changes are answered another way (seed $SEED)"
{ [ "$EXPLAINED" -ge 60 ] && [ "$REWRITES" -ge 5 ] && [ "$GITMADE" -ge 10 ] && [ "$CHAINS" -ge 20 ] && [ "$EXPLAINED" -le 440 ]; } \
  && [ "$UNREAD" -ge 1 ] && ok "the generated journals explain $EXPLAINED of them ($REWRITES with a rewrite, $GITMADE with commits made with git, $CHAINS by more than one verb), and $UNREAD cases could not be read" \
  || no "the generated journals say too little: explained $EXPLAINED, rewrites $REWRITES, git $GITMADE, chains $CHAINS, unread $UNREAD"

# more changes than one jq takes (250)
python3 -I "$T/generate.py" "$T/many" "$SEED" 1 261 || no "the generator failed"
printf '100\0/srv/r/.git\0\0' > "$T/many/000/env"
ASKED=0 EXPLAINED=0 DIFFER=0; ask_both "$T/many/000"
[ "$DIFFER" = 0 ] && [ "$ASKED" = 261 ] && [ "$EXPLAINED" -ge 5 ] && ok "261 changes, more than go into one jq, are answered as before ($EXPLAINED explained)" || no "261 changes: $DIFFER differ, $EXPLAINED explained"

# the moves of one plain journal, for the cases below: 40 branches, each moved by a verb
R=/srv/r/.git; A=$(printf 'a%.0s' {1..40}) B=$(printf 'b%.0s' {1..40})
mkdir "$T/plain"; ask=()
for i in {1..40}; do ask+=(local "refs/heads/agent/n$i" "$A" "$B"); done
jq -nc --arg r "$R" --arg a "$A" --arg b "$B" 'range(1; 40) | {epoch: 100, verb: "feature:merge", repo: $r, ref: "refs/heads/agent/n\(.)", old: $a, new: $b}' > "$T/plain/ref-journal.jsonl"
# shellcheck disable=SC2034
DA_STATE=$T/plain JSTART=100 CREPO_KEY=$R CURLK=''
all_but_the_last() { [ "${#JSTEPS[@]}" = 39 ] && [ "${JSTEPS[local refs/heads/agent/n39]}" = "qargi feature merge" ] && [ -z "${JSTEPS[local refs/heads/agent/n40]+x}" ]; }

# a stand-in for jq that counts its starts and, with FEW set, fails when it is given more than one change
mkdir "$T/shim"; printf '#!/usr/bin/env bash\necho x >> "%s"\nif [ -n "${FEW:-}" ] && [ "$#" -gt 24 ]; then exit 5; fi\nexec %q "$@"\n' "$T/starts" "$(command -v jq)" > "$T/shim/jq"; chmod +x "$T/shim/jq"
starts() { wc -l < "$T/starts"; }
: > "$T/starts"; P0=$PATH; PATH=$T/shim:$P0; journal_steps "${ask[@]}"; PATH=$P0
all_but_the_last && [ "$(starts)" -le 3 ] && ok "40 changed refs cost $(starts) jq starts, and the one no line explains is explained by nothing" || no "40 changed refs: $(starts) jq starts, ${#JSTEPS[@]} explained"
: > "$T/starts"; export FEW=1; PATH=$T/shim:$P0; journal_steps "${ask[@]}"; PATH=$P0; unset FEW
all_but_the_last && [ "$(starts)" -ge 41 ] && ok "a jq that fails on many changes decides none of them: each is asked alone" || no "a failing jq: $(starts) starts, ${#JSTEPS[@]} explained"

# no answer is left from the call before, and what is not there explains nothing, without a word; what cannot be read is no answer: 3, and nothing is explained
quiet() { journal_steps "${ask[@]:0:$((4 * ${2:-2}))}" 2>"$T/err"; [ $? = "${1:-0}" ] && [ "${#JSTEPS[@]}" = 0 ] && [ ! -s "$T/err" ]; }
journal_steps; [ "${#JSTEPS[@]}" = 0 ] && ok "no change asked, no answer (the answers of the call before are gone)" || no "no change asked: ${#JSTEPS[@]} answers"
JSTART='' quiet && ok "a run with no start is explained by nothing" || no "no start: ${#JSTEPS[@]} $(cat "$T/err")"
DA_STATE=$T/none quiet && ok "without a journal nothing is explained" || no "no journal: ${#JSTEPS[@]} $(cat "$T/err")"
if [ "$(id -u)" != 0 ]; then
  chmod 000 "$T/plain/ref-journal.jsonl"
  quiet 3 && quiet 3 1 && ok "a journal that cannot be read is an error (3) that explains nothing, without a word" || no "an unreadable journal: ${#JSTEPS[@]} $(cat "$T/err")"
  chmod 600 "$T/plain/ref-journal.jsonl"
fi
# a read error in the middle of the journal: this file opens and is a regular file, and its first read fails (EIO)
if [ -f /proc/self/mem ]; then
  mkdir "$T/eio"; ln -s /proc/self/mem "$T/eio/ref-journal.jsonl"
  DA_STATE=$T/eio quiet 3 && ok "a read error of the journal is an error (3) that explains nothing" || no "a read error: ${#JSTEPS[@]} $(cat "$T/err")"
fi
# jq_when CONDITION: a stand-in for jq that fails when the condition of its arguments holds
jq_when() { printf '#!/usr/bin/env bash\nif %s; then exit 5; fi\nexec %q "$@"\n' "$1" "$(PATH=$P0 command -v jq)" > "$T/shim/jq"; }
broken() { local r=0; PATH=$T/shim:$P0; quiet 3 "$1" || r=1; PATH=$P0; return $r; }
jq_when true
broken 1 && broken 40 && ok "a jq that always fails is an error (3) that explains nothing" || no "a jq that always fails: ${#JSTEPS[@]} $(cat "$T/err")"
PATH=$T/shim:$P0; journal_steps; r=$?; PATH=$P0
[ "$r" = 0 ] && ok "with no change asked, a jq that fails is not asked" || no "no change asked of a failing jq: $r"
# the changes before the one that fails were answered: they are not given out
jq_when '[[ " $* " == *" refs/heads/agent/n30 "* ]]'
broken 40 && ok "one change of 40 that cannot be read makes the answer an error (3), also for those read before it" || no "one unread change: ${#JSTEPS[@]} $(cat "$T/err")"
jq_when '[[ " $* " == *" --args "* ]] && { %s "$@"; true; }'
sed -i "s|%s \"|$(command -v jq) \"|" "$T/shim/jq"
broken 2 && ok "a jq that answers and then fails is an error (3): its answers are not taken" || no "answers of a failing jq: ${#JSTEPS[@]} $(cat "$T/err")"
quiet 0 40; all_but_the_last && ok "and with jq and the journal back the same changes are explained" || no "after the failures: ${#JSTEPS[@]}"
exit $fail
