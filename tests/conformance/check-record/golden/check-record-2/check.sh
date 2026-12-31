#!/bin/sh
# Checks the signature of a check-record/2 file with jq, base64 and ssh-keygen, and prints the signed statement:
#   sh check.sh RECORD.json ALLOWED_SIGNERS
# It judges the signature only. The form of the file, the fields and the chain are for a verifier.
set -eu
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
jq -ej 'select(.payloadType == "application/vnd.in-toto+json" and (.signatures | length) == 1) | .payload | @base64d' "$1" > "$t/body"
jq -ej '.signatures[0].sig | @base64d' "$1" > "$t/sig"
{ printf 'DSSEv1 28 application/vnd.in-toto+json %d ' "$(wc -c < "$t/body")"; cat "$t/body"; } |
  ssh-keygen -Y verify -n check-record/2 -f "$2" -I "$(jq -er .predicate.runner.signer "$t/body")" -s "$t/sig" >&2
cat "$t/body"
