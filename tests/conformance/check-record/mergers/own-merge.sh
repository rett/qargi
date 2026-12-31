#!/bin/bash
# A merger that builds a merge commit of its own, with the parents (O, F) and the tree of the merge (with --other-tree: another one), and
# lands that. The commit is not the tested one, so the gate must report `mismatch` (fixture M09). Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree
mg_land_own "$MG_O" "$MG_F"
exit 0
