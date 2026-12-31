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

for f in 0000.pending 0001.pass; do
  if check $G/$f.json > "$T/$f"; then ok "$f: check.sh accepts it"; else no "$f: $(cat "$T/err")"; fi
  jq -jcS . "$T/$f" | cmp -s - "$T/$f" && ok "$f: the statement is canonical" || no "$f: the statement is not canonical"
  envelope "$T/$f" "$(pae "$T/$f" | sign k-good check-record/2)" | cmp -s - $G/$f.json &&
    ok "$f: ssh-keygen gives the same file again" || no "$f: signing the statement again gives another file"
done
P=$T/0001.pass
first=$(sha "$T/0000.pending")
[ "$(jq -r '.predicate | .prev, .ledgerPrev, .treePrev' "$P" | sort -u)" = "$first" ] && ok "the links are the sha256 of the pending statement" || no "the links are not $first"
printf 'a true\n' > "$T/checks"
printf '{"file_sha256":"%s","pins":[],"schema":"check-record/2"}' "$(sha "$T/checks")" > "$T/digest"
[ "$(jq -r .predicate.key.checksDigest "$P")" = "$(sha "$T/digest")" ] && ok "the checks digest names check-record/2" || no "the checks digest is not $(sha "$T/digest")"

sed 's/"exit":0/"exit":1/' "$P" > "$T/changed"
envelope "$T/changed" "$(jq -r '.signatures[0].sig' $G/0001.pass.json)" > "$T/f"; refused "one byte of the statement changed" "$T/f"
envelope "$P" "$(jq -r '.signatures[0].sig' $G/0000.pending.json)" > "$T/f"; refused "the signature of the other record" "$T/f"
envelope "$P" "$(sign k-good check-record/2 < "$P")" > "$T/f"; refused "a signature over the statement alone" "$T/f"
envelope "$P" "$(pae "$P" | sign k-good check-record/1)" > "$T/f"; refused "a signature in the namespace check-record/1" "$T/f"
envelope "$P" "$(pae "$P" | sign k-other check-record/2)" > "$T/f"; refused "a signature of another key" "$T/f"
jq -jcS '.payloadType = "application/json"' $G/0001.pass.json > "$T/f"; refused "another payloadType" "$T/f"
jq -jcS '.signatures += .signatures' $G/0001.pass.json > "$T/f"; refused "two signatures" "$T/f"
sed 's,check-record/2,check-record/1,' $G/allowed_signers > "$T/signers"; refused "a signers line of version 1" $G/0001.pass.json "$T/signers"
exit $fail
