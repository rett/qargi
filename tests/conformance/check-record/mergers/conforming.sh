#!/bin/bash
# The conforming merger of spec section 12 (step 6): builds `merge --no-ff` of the two refs with parents exactly (O, F), compares its
# tree with --expect-tree and refuses before anything moves when they differ, then moves the target with a compare-and-swap against O.
# Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_preview_check
mg_build_tree
mg_require_expected_tree
mg_land "$MG_O" "$MG_F"
exit 0
