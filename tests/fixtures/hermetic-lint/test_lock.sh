#!/usr/bin/env bash
# Sample for tests/test_hermetic.sh, not run.
. tests/hermetic.sh
flock /var/lock/x true
echo "$XDG_RUNTIME_DIR"
