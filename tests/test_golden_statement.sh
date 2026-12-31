#!/usr/bin/env bash
# The golden files of check-record/2 (tests/conformance/check-record/golden/check-record-2): their bytes, their links and signatures, and check.sh,
# which has to refuse a changed one. No code of qargi and no verifier takes part.
set -u
cd "$(dirname "$0")/.." || exit 1
. tests/hermetic.sh
. tests/fixtures.sh
G=tests/conformance/check-record/golden/check-record-2; K=tests/conformance/check-record/keys
T=$(mktemp -d "$HERMETIC/gs.XXXXXX"); fail=0
TYPE=application/vnd.in-toto+json
sha() { sha256sum "$1" | cut -d' ' -f1; }
check() { sh $G/check.sh "$1" "${2:-$G/allowed_signers}" 2>"$T/err"; }
refused() { # NAME FILE [SIGNERS]
  if check "$2" "${3:-}" > "$T/out"; then no "$1: accepted"; elif [ -s "$T/out" ]; then no "$1: refused, but the statement was printed"; else ok "$1: refused"; fi
}
sign() { # KEY NAMESPACE < BYTES: the armored signature, in base64
  cp "$K/$1" "$T/key"; chmod 600 "$T/key"
  env -u SSH_AUTH_SOCK ssh-keygen -q -Y sign -n "$2" -f "$T/key" 2>/dev/null | base64 -w0
}
pae() { printf 'DSSEv1 %d %s %d ' ${#TYPE} $TYPE "$(wc -c < "$1")"; cat "$1"; }
envelope() { printf '{"payload":"%s","payloadType":"%s","signatures":[{"keyid":"","sig":"%s"}]}' "$(base64 -w0 "$1")" $TYPE "$2"; }

type=$(cat $G/predicate-type)
records='pass/0000.pending pass/0001.pass fail/0000.pending fail/0001.aborted fail/0002.pending fail/0003.fail'
[ "$(cd $G && printf '%s\n' */*.json | wc -l)" = "$(wc -w <<<"$records")" ] && ok "every golden record is checked here" || no "the golden records are not $records"
mkdir "$T/pass" "$T/fail"
printf 'a true\n' > "$T/pass/checks"
printf '# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n' > "$T/fail/checks"
printf '#!/bin/sh\nexec make test\n' > "$T/fail/pin"
printf '{"file_sha256":"%s","pins":[],"schema":"check-record/2"}' "$(sha "$T/pass/checks")" > "$T/pass/digest"
printf '{"file_sha256":"%s","pins":[{"name":"run-tests.sh","sha256":"%s"}],"schema":"check-record/2"}' "$(sha "$T/fail/checks")" "$(sha "$T/fail/pin")" > "$T/fail/digest"
last=null n=0
for f in $records; do
  if check $G/$f.json > "$T/$f"; then ok "$f: check.sh accepts it"; else no "$f: $(cat "$T/err")"; fi
  jq -jcS . "$T/$f" | cmp -s - "$T/$f" && ok "$f: the statement is canonical" || no "$f: the statement is not canonical"
  envelope "$T/$f" "$(pae "$T/$f" | sign k-good check-record/2)" | cmp -s - $G/$f.json &&
    ok "$f: ssh-keygen gives the same file again" || no "$f: signing the statement again gives another file"
  name=${f#*/}; seq=$((10#${name%.*}))
  prev=$last; [ $seq != 0 ] || prev=null     # the two keys are of two trees, so their first records link to nothing but the ledger
  want="$type ${name#*.} $seq $prev $prev $n $last $(sha "$T/${f%/*}/digest")"
  got=$(jq -r '"\(.predicateType) \(.predicate | "\(.result) \(.seq) \(.prev) \(.treePrev) \(.ledgerSeq) \(.ledgerPrev) \(.key.checksDigest)")"' "$T/$f")
  [ "$got" = "$want" ] && ok "$f: type, result, links and checks digest" || no "$f: $got, not $want"
  last=$(sha "$T/$f"); n=$((n + 1))
done
P=$T/pass/0001.pass

sed 's/"exit":0/"exit":1/' "$P" > "$T/changed"
envelope "$T/changed" "$(jq -r '.signatures[0].sig' $G/pass/0001.pass.json)" > "$T/f"; refused "one byte of the statement changed" "$T/f"
envelope "$P" "$(jq -r '.signatures[0].sig' $G/pass/0000.pending.json)" > "$T/f"; refused "the signature of the other record" "$T/f"
envelope "$P" "$(sign k-good check-record/2 < "$P")" > "$T/f"; refused "a signature over the statement alone" "$T/f"
envelope "$P" "$(pae "$P" | sign k-good check-record/1)" > "$T/f"; refused "a signature in the namespace check-record/1" "$T/f"
envelope "$P" "$(pae "$P" | sign k-other check-record/2)" > "$T/f"; refused "a signature of another key" "$T/f"
jq -jcS '.payloadType = "application/json"' $G/pass/0001.pass.json > "$T/f"; refused "another payloadType" "$T/f"
jq -jcS '.signatures += .signatures' $G/pass/0001.pass.json > "$T/f"; refused "two signatures" "$T/f"
sed 's,check-record/2,check-record/1,' $G/allowed_signers > "$T/signers"; refused "a signers line of version 1" $G/pass/0001.pass.json "$T/signers"
exit $fail
