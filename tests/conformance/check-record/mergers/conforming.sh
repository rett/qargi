#!/bin/bash
# The conforming merger of spec section 12 (step 6): it builds nothing. It moves the target from the expected base to the tested commit
# with a compare-and-swap. Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_preview_check
if [ -n "$MG_WAIT" ]; then
  n=0
  while [ ! -e "$MG_WAIT" ] && [ "$n" -lt 600 ]; do sleep 0.1; n=$((n + 1)); done
  mg_refuse "it waited for $MG_WAIT"
fi
mg_move "$MG_EXPECT_COMMIT"
exit "$MG_EXIT"
