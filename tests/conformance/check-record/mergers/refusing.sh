#!/bin/bash
# It exits 1 and moves nothing.
# shellcheck source=common.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mg_parse "$@"
mg_resolve
mg_refuse "this merger lands nothing"
