#!/bin/bash
# A merger that refuses: it exits 1 and moves nothing. The gate must report `refused`, with the target as it was (fixtures M08, M14b and
# M24). Options: see common.sh.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_refuse "this merger lands nothing"
