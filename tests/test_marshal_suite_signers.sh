#!/usr/bin/env bash
# qargi marshal signers add|remove|list --suite: the keys whose whole-suite runs on another host the owner accepts, in
# $STATE/marshal/PROJECT.suite-signers with the ssh namespace qargi-suite-run/1, apart from the signers of the marshal's records
# ($STATE/marshal/PROJECT.signers, namespace qargi-marshal; tests/test_marshal_sign.sh). Hermetic: one machine with its own HOME, QARGI_CONF,
# QARGI_STATE and clone of a scratch origin; the keys are made by the test. Run: tests/test_marshal_suite_signers.sh
#
# What it fixes: nothing is written without the plan token and the owner's words, nor in a member run, nor through a symbolic link; a line of one
# namespace is refused for the other file; a token made for one file does not apply to the other; the audit line says which file.
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; SIGNPY=$PWD/lib/marshal_sign.py
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net QARGI_PROJECT=app
ORIGIN=$T/origin.git; WORDS="runs of the second host may count"
mkdir -p "$T/m"
make_origin "$ORIGIN"; make_machine a
M=$T/m/a; RECS=$M/s/marshal/app.signers; RUNS=$M/s/marshal/app.suite-signers
# the verbs run from the machine's own directory, never from the checkout (which may itself be a member's run directory)
XE() { (cd "${XD:-$M}" && env HOME="$M/home" QARGI_CONF="$M/c" QARGI_STATE="$M/s" "$DA" marshal signers "$@" >"$T/o" 2>"$T/e"); }
OWN() { local tk; XE "$@"; tk=$(tokof); [ -n "$tk" ] || return 97; XE "$@" --plan "$tk" --approved "$WORDS"; }
state() { cat "$RECS" "$RUNS" 2>&1 | sha256sum; }

ssh-keygen -q -t ed25519 -N '' -C k "-f$T/k" && K=$(cut -d' ' -f1,2 "$T/k.pub") || { no "setup: no key"; exit 1; }
REC="hostb namespaces=\"qargi-marshal\" $K"; RUN="hostb namespaces=\"qargi-suite-run/1\" $K"

# ---- the namespace: a line of the one is refused for the other file, before a plan is printed
XE add --suite --line "$REC"; rc=$?
[ $rc = 2 ] && [ -z "$(tokof)" ] && grep -qF 'not a signers line: PRINCIPAL namespaces="qargi-suite-run/1" ssh-ed25519 KEY' "$T/e" && [ ! -e "$RUNS" ] \
  && ok "add --suite: a line of the marshal's namespace is refused, with no token, and the refusal names the namespace" || no "marshal line for --suite (rc=$rc): $(out)"
XE add --line "$RUN"; rc=$?
[ $rc = 2 ] && [ -z "$(tokof)" ] && grep -qF 'namespaces="qargi-marshal"' "$T/e" && [ ! -e "$RECS" ] && ok "add: a line of the suite runs' namespace is refused for the marshal's records" || no "suite line without --suite (rc=$rc): $(out)"
XE add --suite; rc=$?
[ $rc = 2 ] && grep -qF 'PRINCIPAL namespaces="qargi-suite-run/1" ssh-ed25519 KEY' "$T/e" && ok "add --suite without --line says which line it takes" || no "no --line (rc=$rc): $(out)"

# ---- one approved line is one signer: a second line behind a character that some readers take for a line end is refused in both files, before a plan
ssh-keygen -q -t ed25519 -N '' -C k2 "-f$T/k2" && K2=$(cut -d' ' -f1,2 "$T/k2.pub") || no "setup: no second key"
bad=''
for c in $'\xe2\x80\xa8' $'\xe2\x80\xa9' $'\xc2\x85' "'"; do   # U+2028, U+2029, U+0085 as bytes: \\u depends on the locale
  XE add --suite --line "$RUN note${c}evil namespaces=\"qargi-suite-run/1\" $K2"; rc=$?; { [ $rc = 2 ] && [ -z "$(tokof)" ] && grep -q 'the comment after the key of hostb' "$T/e"; } || bad="$bad suite:$(printf %q "$c"):$rc"
  XE add --line "$REC note${c}evil namespaces=\"qargi-marshal\" $K2"; rc=$?; { [ $rc = 2 ] && [ -z "$(tokof)" ] && grep -q 'the comment after the key of hostb' "$T/e"; } || bad="$bad records:$(printf %q "$c"):$rc"
done
[ -z "$bad" ] && [ ! -e "$RUNS" ] && [ ! -e "$RECS" ] && ok "add: a comment that hides a second line, or holds a single quote, is refused for both files with no token" || no "hidden second line:$bad"

# ---- the plan, the token and the words
XE add --suite --line "$RUN"; rc=$?; tk=$(tokof)
[ $rc = 0 ] && [ -n "$tk" ] && [ ! -e "$RUNS" ] && grep -qF "would trust the signer hostb for the whole-suite runs of app" "$T/o" && grep -qF "($RUNS)" "$T/o" && grep -qF "qargi marshal signers add --suite --project app" "$T/o" \
  && ok "add --suite: the plan names the runs, the file and the command with --suite, and writes nothing" || no "plan (rc=$rc): $(out)"
XE add --suite --line "$RUN" --approved "$WORDS"; r1=$?
XE add --suite --line "$RUN" --plan "$tk"; r2=$?
XE add --suite --line "$RUN" --plan 000000000000 --approved "$WORDS"; r3=$?
[ $r1 != 0 ] && [ $r2 != 0 ] && [ $r3 != 0 ] && [ ! -e "$RUNS" ] && ok "add --suite: not applied without the token, without the words or with another token" || no "apply without token or words (rc $r1 $r2 $r3): $(cat "$RUNS" 2>&1)"

# ---- a member run
mkdir -p "$T/run/work"; echo build > "$T/run/ability"; : > "$T/run/refs.before"
XD=$T/run/work XE add --suite --line "$RUN" --plan "$tk" --approved "$WORDS"; r1=$?; e1=$(cat "$T/e")
XD=$T/run/work XE remove hostb --suite; r2=$?
[ $r1 = 2 ] && [ $r2 = 2 ] && grep -qi member <<<"$e1" && grep -qi member "$T/e" && [ ! -e "$RUNS" ] && ok "a member run: add and remove --suite exit 2, a valid token and words included, and write nothing" || no "member run (rc $r1 $r2): $e1 $(out)"

# ---- the apply
XE add --suite --line "$RUN" --plan "$tk" --approved "$WORDS"; rc=$?
[ $rc = 0 ] && [ "$(cat "$RUNS")" = "$RUN" ] && [ ! -e "$RECS" ] && grep -qxF "whole-suite runs of app: trusts hostb" "$T/o" && ok "add --suite: with the token and the words the line is in app.suite-signers, and the marshal's file is not made" || no "apply (rc=$rc): $(out)"
grep -F "marshal:signers" "$M"/s/audit* | grep -F "add app hostb --suite" | grep -qF "$WORDS" && ok "the audit line says add, the signer, --suite and the owner's words" || no "audit: $(cat "$M"/s/audit* 2>&1)"
XE list --suite; o1=$(cat "$T/o"); XE list; o2=$(cat "$T/o")
[ "$o1" = "hostb $K" ] && [ -z "$o2" ] && ok "list --suite prints the key, list (the marshal's records) does not" || no "list: [$o1] [$o2]"
printf 'the text of a run\n' > "$T/text"
python3 -I "$SIGNPY" sign --key "$T/k" --ns qargi-suite-run/1 < "$T/text" > "$T/sig" && python3 -I "$SIGNPY" verify --signers "$RUNS" --principal hostb --sig "$T/sig" --ns qargi-suite-run/1 < "$T/text"; r1=$?
python3 -I "$SIGNPY" verify --signers "$RUNS" --principal hostb --sig "$T/sig" < "$T/text" 2>/dev/null; r2=$?
[ $r1 = 0 ] && [ $r2 = 1 ] && ok "a text the key signed for a suite run verifies under the file, and not as a marshal record" || no "verify (rc $r1 $r2)"

# ---- one file's token does not apply to the other: the same principal is in both
OWN add --line "$REC"; [ "$(cat "$RECS")" = "$REC" ] || no "setup: hostb in the marshal's signers: $(out)"
before=$(state)
XE remove hostb; t1=$(tokof); XE remove hostb --suite; t2=$(tokof)
XE remove hostb --suite --plan "$t1" --approved "$WORDS"; r1=$?; e1=$(cat "$T/e")
XE remove hostb --plan "$t2" --approved "$WORDS"; r2=$?
[ -n "$t1" ] && [ -n "$t2" ] && [ "$t1" != "$t2" ] && [ $r1 != 0 ] && [ $r2 != 0 ] && grep -q 'plan-stale' <<<"$e1" && grep -q 'plan-stale' "$T/e" && [ "$(state)" = "$before" ] \
  && ok "a removal's token of one file is refused for the other (plan-stale), both ways, and both files stay" || no "crossed tokens ($t1 $t2, rc $r1 $r2): $e1 $(out)"
XE remove hostb --suite --plan "$t2" --approved "$WORDS"; rc=$?
[ $rc = 0 ] && [ ! -s "$RUNS" ] && [ "$(cat "$RECS")" = "$REC" ] && grep -qF "remove app hostb --suite" "$M"/s/audit* && ok "remove --suite drops the line of app.suite-signers only, and is audited" || no "remove --suite (rc=$rc): $(out)"

# ---- a removal says only what is so: a signer that is not listed gets no plan, no audit line and no "no longer trusts"
audits=$(cat "$M"/s/audit* | grep -c 'remove app hostb')
XE remove hostb --suite; r1=$?; o1=$(out); t=$(tokof)
XE remove hostb --suite --plan "$t2" --approved "$WORDS"; r2=$?
[ $r1 = 1 ] && [ $r2 = 1 ] && [ -z "$t" ] && grep -qF "hostb is not listed in $RUNS" <<<"$o1" && grep -qF "hostb is not listed in $RUNS" "$T/e" && ! grep -q 'no longer trusts' "$T/o" "$T/e" && [ "$(cat "$M"/s/audit* | grep -c 'remove app hostb')" = "$audits" ] \
  && ok "remove of a signer that is not listed is refused: no token, no audit line, and it does not say that the signer is no longer trusted" || no "remove unlisted (rc $r1 $r2): $o1 $(out)"
# a line that OpenSSH trusts and the list cannot read (here a tab before the comment, and a line without a namespace) is named with its number
printf '%s\n# a note\n%s\tby hand\nhostc %s\nother namespaces="check-record/1" %s\n' "$RUN" "hostd namespaces=\"qargi-suite-run/1\" $K2" "$K2" "$K2" > "$RUNS"
python3 -I "$SIGNPY" sign --key "$T/k2" --ns qargi-suite-run/1 < "$T/text" > "$T/sig2"; python3 -I "$SIGNPY" verify --signers "$RUNS" --principal hostd --sig "$T/sig2" --ns qargi-suite-run/1 < "$T/text" 2>"$T/why" || grep -q 'is not by hostd' "$T/why" || no "setup: the line by hand is not trusted: $(cat "$T/why")"
named() { grep -qF "line 3 of $RUNS cannot be read as a signer of qargi-suite-run/1 and may still be trusted" "$T/e" && grep -qF "line 4 of $RUNS cannot be read" "$T/e" && [ "$(grep -c 'cannot be read as a signer' "$T/e")" = 2 ]; }
XE list --suite; rc=$?
[ $rc = 0 ] && [ "$(cat "$T/o")" = "hostb $K" ] && named && ok "list names the lines it cannot read, with their numbers, and no comment and no line of another namespace" || no "list, lines by hand (rc=$rc): $(out)"
XE remove hostd --suite; rc=$?
[ $rc = 1 ] && [ -z "$(tokof)" ] && named && ok "remove of a signer whose line cannot be read is refused and names the line" || no "remove hostd (rc=$rc): $(out)"
OWN remove hostb --suite; rc=$?
[ $rc = 0 ] && named && ! grep -q 'no longer trusts' "$T/o" && grep -qF 'whole-suite runs of app: the line of hostb is removed; whether the key is still trusted depends on the lines named above' "$T/o" && ! grep -q '^hostb ' "$RUNS" && [ "$(wc -l < "$RUNS")" = 4 ] \
  && ok "remove beside such lines drops the signer's line and does not claim more than that" || no "remove beside lines by hand (rc=$rc): $(out)"

# ---- a symbolic link is not written through; the option belongs to signers only
printf '%s\n' "$RUN" > "$T/real"; rm -f "$RUNS"; ln -s "$T/real" "$RUNS"
XE remove hostb --suite; rc=$?
[ $rc != 0 ] && [ -z "$(tokof)" ] && grep -q 'is a symlink' "$T/e" && [ "$(cat "$T/real")" = "$RUN" ] && ok "a symbolic link in place of the file is refused" || no "symlink (rc=$rc): $(out)"
(cd "$M" && env HOME="$M/home" QARGI_CONF="$M/c" QARGI_STATE="$M/s" "$DA" marshal status --suite >"$T/o" 2>"$T/e"); rc=$?
[ $rc = 2 ] && grep -q 'unknown option --suite for marshal status' "$T/e" && ok "--suite is refused on the other verbs" || no "status --suite (rc=$rc): $(out)"

echo
[ $fail = 0 ] && echo "marshal suite signers: all ok" || echo "marshal suite signers: FAILURES"
exit $fail
