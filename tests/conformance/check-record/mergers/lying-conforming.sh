#!/bin/bash
# A merger that builds a different tree than the gated one (it adds a file before committing) but obeys the contract: it notices that
# its tree differs from --expect-tree and exits 1 without moving any ref. The gate must report `refused` and leave the target as it was
# (fixture M08). Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_build_tree lie
mg_require_expected_tree
# Not reached: the tree differs by construction. A merger that got here would land the ungated tree, so stop it loudly.
mg_die "the tree of the lying merger equals the expected tree" 3
