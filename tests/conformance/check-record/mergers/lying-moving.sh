#!/bin/bash
# A merger that breaks the contract: it adds a file before committing, sees (and logs) that its tree differs from --expect-tree, and
# moves the target anyway, with parents (O, F). The branch then holds a tree that was not gated, and the gate must report `mismatch`
# (fixture M09). Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree lie
[ "$MG_TREE" = "$MG_EXPECT_TREE" ] || mg_log note "tree differs from the expected tree; landing it anyway"
mg_land "$MG_O" "$MG_F"
exit 0
