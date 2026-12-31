#!/bin/bash
# It lands a commit with the tree of the merge and the parent O only, so the gate must report `mismatch`.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree
mg_land_own "$MG_O"
exit 0
