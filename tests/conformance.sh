#!/usr/bin/env bash
# Runs lib/conformance/run.sh on the adapter of a shipped runtime.
# Usage: tests/conformance.sh NAME [--stub DIR] [--tool DIR]
# hermetic: allow-file source (a wrapper that execs the suite of lib/conformance/run.sh, which makes its own environment: tests/test_conformance_selftest.sh)
CONFORMANCE_PROG=tests/conformance.sh exec bash "$(dirname "${BASH_SOURCE[0]}")/../lib/conformance/run.sh" "$@"
