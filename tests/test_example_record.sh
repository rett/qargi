#!/usr/bin/env bash
# The example of the check-record/2 record (examples/check-record) and its readers. Run: bash tests/test_example_record.sh
set -u
cd "$(dirname "$0")/.." || exit 1
. tests/hermetic.sh
. tests/fixtures.sh
ROOT=$PWD; EX=$ROOT/examples/check-record; V=$ROOT/tests/conformance/check-record/verify-record.py; R=$ROOT/tests/conformance/check-record/record.py
T=$(mktemp -d "$HERMETIC/ex.XXXXXX"); fail=0

mkdir "$T/path"
for tool in sh git ssh-keygen env sed ls cat mkdir dirname; do ln -s "$(command -v "$tool")" "$T/path/$tool"; done
ln -s "$(python3 -c 'import sys; print(sys.executable)')" "$T/path/python3"
bare() { env -i PATH="$T/path" HOME="$HOME" "$@"; }
bare sh -c 'command -v qargi' >/dev/null && no "qargi is on the reduced PATH" || ok "make-repo.sh and the verifier run with no qargi on PATH"

ids=$(cd "$EX" && bare sh make-repo.sh "$T/repo") || no "make-repo.sh failed"
mkdir -p "$T/person/.config/git" "$T/other"
printf '[user]\n\tname = Someone\n[core]\n\tautocrlf = true\n\tfileMode = false\n[commit]\n\tgpgsign = true\n[i18n]\n\tcommitEncoding = latin1\n' > "$T/person/.gitconfig"
echo '*.py' > "$T/person/.config/git/ignore"; echo '* text eol=crlf' > "$T/person/.config/git/attributes"
again=$(cd "$T" && umask 077 && env -i PATH="$T/path" HOME="$T/person" TZ=Pacific/Auckland GIT_AUTHOR_NAME=Someone GIT_DIR="$T/nowhere" \
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=true sh "$EX/make-repo.sh" other) || no "the second make-repo.sh failed"
{ [ "$(wc -l <<<"$ids")" = 3 ] && [ "$ids" = "$again" ]; } && ok "another umask, zone, git configuration and directory give the same ids" || no "ids differ: $ids / $again"
echo kept > "$T/file"; mkdir "$T/full"; echo kept > "$T/full/.hidden"
for d in "$T/full" "$T/file" "$T/repo"; do
  out=$(cd "$EX" && bare sh make-repo.sh "$d" 2>&1); rc=$?
  { [ "$rc" = 1 ] && [[ $out == *"nothing is written"* ]]; } && ok "make-repo.sh refuses ${d##*/}, which is in use" || no "${d##*/} (rc=$rc): $out"
done
{ [ "$(ls -A "$T/full")" = .hidden ] && [ "$(cat "$T/file")" = kept ]; } && ok "and leaves it as it was" || no "a refused directory was changed"

one() { local f; f=$(cd "$EX" && find records -name "*.$1.json"); [ "$(wc -w <<<"$f")" = 1 ] && echo "$f"; }
P=$(one pass); F=$(one fail)
{ [ -n "$P" ] && [ -n "$F" ]; } || { no "records/ holds one pass and one fail record"; exit 1; }
# by the lines of docs/start/check-a-record.md, which need no program of this repository
sigok() {
  python3 -I -c '
import base64, json, sys
e = json.load(open(sys.argv[1], "rb"))
body = base64.b64decode(e["payload"])
open(sys.argv[2] + "/pae", "wb").write(b"DSSEv1 28 application/vnd.in-toto+json %d %s" % (len(body), body))
open(sys.argv[2] + "/sig", "wb").write(base64.b64decode(e["signatures"][0]["sig"]))' "$1" "$T" &&
    ssh-keygen -Y verify -f "$EX/allowed_signers" -I example-signer -n check-record/2 -s "$T/sig" < "$T/pae" >/dev/null 2>&1
}
n=0; while IFS= read -r r; do sigok "$r" && n=$((n + 1)) || no "ssh-keygen refuses $r"; done < <(find "$EX/records" -name '*.json')
[ "$n" = 4 ] && ok "ssh-keygen accepts the pass, the fail and their pending records" || no "$n of 4 signatures"
verify_here() { bare python3 -I "$V" "$@" 2>&1; }
verify() { (cd "$EX" && verify_here "$@"); }
for word in pass fail; do
  r=$P; [ $word = pass ] || r=$F
  out=$(verify key "${r%/*}" --repo "$T/repo" --trust . --checks checks.txt); rc=$?
  want=$(printf 'ok 0000.pending.json\nok 0001.%s.json\nverdict %s' $word $word)
  { [ "$rc" = 0 ] && [ "$out" = "$want" ]; } && ok "the verifier gives verdict $word" || no "$word (rc=$rc): $out"
  verify key "${r%/*}" --repo "$T/repo" --require-objects --checks checks.txt --expect $word >/dev/null &&
    ok "and finds the $word record's commit in the made repository, with the trust set committed there" || no "$word: $(verify key "${r%/*}" --repo "$T/repo" --require-objects)"
done
out=$(verify audit records); [ "$out" = "audit intact 4" ] && ok "records/ is an intact ledger" || no "audit: $out"

changed() {  # OLD NEW: one byte of the statement of the pass record changed
  rm -rf "$T/c"; cp -r "$EX/records" "$T/c"
  python3 -I -c '
import base64, json, sys
path, old, new = sys.argv[1], sys.argv[2].encode(), sys.argv[3].encode()
text = open(path, "rb").read()
data = base64.b64decode(json.loads(text)["payload"])
out = data.replace(old, new, 1)
assert len(out) == len(data) and sum(a != b for a, b in zip(data, out)) == 1, "not a change of one byte"
open(path, "wb").write(text.replace(base64.b64encode(data), base64.b64encode(out), 1))' "$T/c/${P#records/}" "$1" "$2"
}
commit=$(python3 -IB "$R" commit "$EX/$P")
other=0; [ "${commit:0:1}" != 0 ] || other=1
for c in '"exit":0|"exit":1' '"result":"pass"|"result":"pasz"' '"seconds":0|"seconds":9' 'example-host|example-hosu' "\"gitCommit\":\"$commit|\"gitCommit\":\"$other${commit:1}"; do
  changed "${c%|*}" "${c#*|}" || { no "cannot make the change $c"; continue; }
  r=$T/c/${P#records/}; out=$(verify key "${r%/*}" --repo "$T/repo" --trust . --checks checks.txt); rc=$?
  { [ "$rc" = 1 ] && grep -q '^verdict invalid$' <<<"$out" && ! sigok "$r"; } && ok "one byte changed (${c#*|}): verdict invalid" || no "$c (rc=$rc): $out"
done

out=$(python3 -I - "$EX" <<'PY'
import base64, json, pathlib, re, sys
ex = pathlib.Path(sys.argv[1])
def strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, (dict, list)):
        for x in (v.values() if isinstance(v, dict) else v):
            yield from strings(x)
for f in sorted(p for p in (ex / 'records').rglob('*') if p.is_file()):
    if f.name == 'HEAD':
        if not re.fullmatch(r'\d+ [0-9a-f]{64} [0-9a-f/]+/none/\d{4}\.pass\.json\n', f.read_text()):
            print(f.name, 'is not a relative path')
    elif f.suffix == '.json':
        s = json.loads(base64.b64decode(json.loads(f.read_bytes())['payload'], validate=True))
        r = s['predicate']
        if (r['runner']['host'], r['runner']['signer']) != ('example-host', 'example-signer'):
            print(f.name, 'names', r['runner']['host'], r['runner']['signer'])
        print(*(f'{f.name}: {s}' for s in strings([r, s['subject']]) if re.search(r'(^|[\s=:\'"])/|~/|@', s)), sep='\n', end='')
    else:
        print(f.name, 'is no record or HEAD')
if not re.fullmatch(r'example-signer namespaces="check-record/2" ssh-ed25519 [A-Za-z0-9+/]+\n', (ex / 'allowed_signers').read_text()):
    print('allowed_signers is not one line for example-signer')
PY
) && [ -z "$out" ] && ok "the records name no path, host or user; allowed_signers holds one public key" || no "records: $out"

files() { (cd "$1" && find . ! -type d | sed -E 's/[0-9a-f]{40,}/ID/g' | sort); }
sums() { (cd "$1" && find . -exec ls -ld --time-style=+%s {} + && find . -type f -exec sha256sum {} +) | sort; }
before=$(sums "$EX")
if out=$(bash tests/make_example_records.sh "$T/new/example" 2>&1); then
  N=$T/new/example
  [ "$(sums "$EX")" = "$before" ] && ok "the maker with OUT leaves the published example alone" || no "the published example changed"
  [ "$(files "$N")" = "$(files "$EX")" ] && ok "and writes as many files of the same kinds" || no "files differ: $(diff <(files "$EX") <(files "$N"))"
  ! cmp -s "$N/allowed_signers" "$EX/allowed_signers" && ok "under a key of its own" || no "the same key again"
  [ -z "$(grep -rl 'PRIVATE KEY' "$N")" ] && [ "$(ls -A "$T/new")" = example ] && ok "with no private key there or beside it" || no "left behind: $(grep -rl 'PRIVATE KEY' "$T/new"; ls -A "$T/new")"
  (cd "$N" && bare sh make-repo.sh "$T/repo2" >/dev/null) || no "make-repo.sh of the new example"
  for word in pass fail; do
    r=$(cd "$N" && find records -name "*.$word.json")
    got=$(cd "$N" && verify_here key "${r%/*}" --repo "$T/repo2" --require-objects --trust . --checks checks.txt)
    [ "$(tail -n 1 <<<"$got")" = "verdict $word" ] && ok "the verifier gives verdict $word for the new records" || no "new $word: $got"
  done
  got=$(cd "$N" && verify_here audit records); [ "$got" = "audit intact 4" ] && ok "whose ledger is intact" || no "audit: $got"
else
  no "the maker: $out"
fi

mkdir -p "$T/root/tests" "$T/root/bin" "$T/root/examples"
cp tests/make_example_records.sh "$T/root/tests/"; cp -r "$EX" "$T/root/examples/"
printf '#!/bin/sh\ncase " $* " in *" --commit ${STOP_AT:-none} "*) exit 2 ;; esac\nexec "%s" "$@"\n' "$ROOT/bin/qargi" > "$T/root/bin/qargi"
chmod +x "$T/root/bin/qargi"
C=$T/root/examples/check-record; before=$(sums "$C")
sed 's/^  env -i /  env -i STOP_AT=good /' tests/make_example_records.sh > "$T/root/tests/stopped.sh"
out=$(bash "$T/root/tests/stopped.sh" 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ "$(sums "$C")" = "$before" ] && [ "$(ls -A "$T/root/examples")" = check-record ]; } &&
  ok "a gate run that fails halfway leaves the example as it was" || no "stopped (rc=$rc): $out"
out=$(bash "$T/root/tests/make_example_records.sh" 2>&1); rc=$?
r=$(cd "$C" && find records -name '*.pass.json')
{ [ "$rc" = 0 ] && ! cmp -s "$C/allowed_signers" "$EX/allowed_signers" && [ "$(ls -A "$T/root/examples")" = check-record ] &&
  [ "$(cd "$C" && verify_here key "${r%/*}" --trust . | tail -n 1)" = "verdict pass" ]; } &&
  ok "a whole run replaces the signers line and the records together" || no "replace (rc=$rc): $out"

mkdir "$T/scan"; cp -r "$ROOT/examples" "$T/scan/"; : > "$T/none"
scan() { python3 -I lib/secret_scan.py --tree "$T/scan" --allow "$T/none" 2>&1; }
out=$(scan); [ "$out" = "secret-scan pass tree, 0 allowed" ] && ok "the secret scan passes examples/ with an empty allowlist" || no "scan: $out"
ssh-keygen -q -t ed25519 -N '' -f "$T/scan/examples/check-record/signer"
out=$(scan); rc=$?
{ [ "$rc" = 1 ] && [[ $out == *"1 not allowed: private-key examples/check-record/signer "* ]]; } && ok "and finds a private key put there" || no "key (rc=$rc): $out"
exit $fail
