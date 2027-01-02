#!/usr/bin/env bash
# One group of the check-record/2 conformance suite. Run: bash tests/test_check_record_conformance.sh PART | IMPL GROUP
# PART: a group letter, other (command in GATE_OTHER_IMPL) or all. Exit 0 conformant, 1 not.
set -u
PARTS="C D K R P W G L S T Z N O Y V M X Q other"
usage() { echo "usage: bash tests/test_check_record_conformance.sh [all|${PARTS// /|}]   or   ... qargi|other GROUP[,GROUP...]|all" >&2; exit 2; }
if [ $# -eq 1 ]; then
  PART=$1
  case $PART in C|D|K|R|P|W|G|L|S|T|Z|N|O|Y|V|M|X|Q) IMPL=qargi GROUP=$PART ;; esac  # tests/test_ci.py reads the parts off these lines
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
  echo "skip: GATE_OTHER_IMPL is not set; there is no other implementation to run the check-record/2 conformance suite against"
  exit 0
fi
# shellcheck source=hermetic.sh
. tests/hermetic.sh
if [ "$IMPL" = qargi ]; then
  case $repo in *[[:space:]]*) echo "the checkout path holds a space; GATE_IMPL is split on spaces" >&2; exit 2 ;; esac
  export QARGI_HOME=$HERMETIC/qhome
  mkdir -p "$QARGI_HOME"
  GATE_IMPL="$repo/bin/qargi gate"
  # Z29 sets this test-only switch to make the overlay probe fail; without it Z29 skips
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

# bwrap passes its own probe yet a sandbox fixture was skipped: the skip hides what the suite is for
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
