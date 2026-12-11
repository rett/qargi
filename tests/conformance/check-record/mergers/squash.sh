#!/bin/bash
# A merger that builds the gated tree and compares it with --expect-tree (so the tree check passes), but lands a squash: the new
# commit has the parent O only, not (O, F). The tree is the gated one, the parents are not, so the gate must report `mismatch`
# (fixture M10). Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree
mg_require_expected_tree
mg_land "$MG_O"
exit 0
