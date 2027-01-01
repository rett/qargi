#!/bin/bash
# It lands a merge commit of its own with the right parents and, without --other-tree, the right tree. That is not the tested commit, so the gate must report `mismatch`.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree
mg_land_own "$MG_O" "$MG_F"
exit 0
