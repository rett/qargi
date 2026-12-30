#!/usr/bin/env bash
# One group of the check-record/1 conformance suite (tests/conformance/check-record) against one implementation.
# Run: bash tests/test_check_record_conformance.sh PART
#      bash tests/test_check_record_conformance.sh IMPL GROUP
#   PART   what the suite runs as one step each (tests/suite.txt; tests/test_ci.py checks that it names each once): a group letter
#          (the group against this checkout's `bin/qargi gate`), or other (every group against the command in GATE_OTHER_IMPL, for
#          example 'sh /path/gate.sh'; with the variable unset or empty the test prints a skip and exits 0, so the step is harmless
#          where no other implementation is configured); all runs every group against this checkout
#   IMPL   qargi (this checkout's `bin/qargi gate`, under a scratch QARGI_HOME) or other (as above)
#   GROUP  group letters, comma-separated (C or C,D,K), or "all"; the two-word form is for a run by hand, the suite uses PART
# The result is that of tests/conformance/check-record/run.sh: exit 0 for "conformant" and "conformant without sandbox", 1 for "not
# conformant". The test also fails when bwrap's probe passes on this machine but a sandbox fixture was skipped (a skip for want of an
# overlay bind is accepted when the overlay probe fails: ERRATA.md). CR_JOBS sets the number of fixtures run at once (default 1).
# Standalone use of the suite, without this wrapper:
# tests/conformance/check-record/README.md.
set -u
PARTS="C D K R P W G L S T Z N O Y V M X Q other"
usage() { echo "usage: bash tests/test_check_record_conformance.sh [all|${PARTS// /|}]   or   ... qargi|other GROUP[,GROUP...]|all" >&2; exit 2; }
if [ $# -eq 1 ]; then
  PART=$1
  case $PART in C|D|K|R|P|W|G|L|S|T|Z|N|O|Y|V|M|X|Q) IMPL=qargi GROUP=$PART ;; esac   # tests/test_ci.py reads the parts off these lines
  [ "$PART" = other ] && { IMPL=other GROUP=all; }
  [ "$PART" = all ] && { IMPL=qargi GROUP=all; }
  [ -n "${IMPL:-}" ] || usage
elif [ $# -eq 2 ]; then
  IMPL=$1 GROUP=$2
else
  usage
fi
case $IMPL in qargi|other) ;; *) usage ;; esac
[ "$GROUP" = all ] || [[ $GROUP =~ ^[A-Za-z](,[A-Za-z])*$ ]] || usage
cd "$(dirname "$0")/.." || exit 1
repo=$PWD
SUITE=$repo/tests/conformance/check-record

if [ "$IMPL" = other ] && [ -z "${GATE_OTHER_IMPL:-}" ]; then
  [ -z "${GATE_SECOND_IMPL:-}" ] || { echo "FAIL: GATE_SECOND_IMPL is not read any more: name the implementation in GATE_OTHER_IMPL" >&2; exit 1; }
  echo "skip: GATE_OTHER_IMPL is not set; there is no other implementation to run the check-record/1 conformance suite against"
  exit 0
fi
# shellcheck source=hermetic.sh
. tests/hermetic.sh
if [ "$IMPL" = qargi ]; then
  case $repo in *[[:space:]]*) echo "the checkout path holds a space; GATE_IMPL is split on spaces" >&2; exit 2 ;; esac
  export QARGI_HOME=$HERMETIC/qhome
  mkdir -p "$QARGI_HOME"
  GATE_IMPL="$repo/bin/qargi gate"
  # Z29 sets this switch (qargi's test-only way to make its overlay probe fail) for its own calls; without it Z29 skips and the skip counts
  export GATE_NO_OVERLAY_ENV=QARGI_GATE_TEST_NO_OVERLAY=1
  export CR_PASS_ENV="QARGI_HOME QARGI_CONF QARGI_STATE GATE_NO_OVERLAY_ENV"
else
  GATE_IMPL=$GATE_OTHER_IMPL
fi
export GATE_IMPL
unset GATE_OTHER_IMPL

args=(-j "${CR_JOBS:-1}")
[ "$GROUP" = all ] || args+=(--group "$GROUP")
out=$HERMETIC/run.out
bash "$SUITE/run.sh" "${args[@]}" > "$out" 2>&1
rc=$?
cat "$out"

# bwrap passes its own probe but a sandbox fixture was skipped: the skip hides what the suite is for
# shellcheck source=conformance/check-record/lib.sh
. "$SUITE/lib.sh"
cr_probe
if command -v bwrap >/dev/null 2>&1 && [ "$CR_NS_OK" = 1 ]; then
  line=$(grep '^# sandbox skips (' "$out" || true)
  bad=
  if [ -n "$line" ]; then
    for id in ${line#*:}; do
      reason=$(grep "^skip $id: " "$out" | head -n 1)
      case $reason in
        *"bwrap cannot overlay"*) [ "$CR_OVL_OK" = 0 ] && continue ;;
      esac
      bad+=" $id"
    done
  fi
  if [ -n "$bad" ]; then
    echo "FAIL: bwrap's probe passes on this machine, but sandbox fixtures were skipped:$bad" >&2
    exit 1
  fi
fi
exit "$rc"
