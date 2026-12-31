#!/usr/bin/env bash
# Sample for tests/test_hermetic.sh, not run.
. tests/hermetic.sh
curl http://127.0.0.1:8080/x
serve --port 9000
