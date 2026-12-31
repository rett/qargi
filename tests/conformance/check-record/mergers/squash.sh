#!/bin/bash
# A merger that lands a squash: a commit with the tree of the merge and the parent O only, not (O, F). It is not the tested commit, so the
# gate must report `mismatch` (fixture M10). Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree
mg_land_own "$MG_O"
exit 0
