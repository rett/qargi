# shellcheck shell=bash
# Sourced by lib/conformance/run.sh right after `set -u`: clears the vendor's and QARGI_* variables, gives fresh HOME, config and state, and puts failing stubs of the
# vendor tools first on PATH. A copy of tests/hermetic.sh, since the shipped harness has no tests/. The ladder of a local run (lib/runtime_exec.py) passes over
# scripts, so HERMETIC/native-stop holds copies of the host's `false`: without them a real client further down PATH would be started.
for _v in $(compgen -e); do case $_v in ANTHROPIC_*|QARGI_*) unset "$_v";; esac; done
unset _v
HERMETIC=$(mktemp -d)
mkdir -p "$HERMETIC/home" "$HERMETIC/bin" "$HERMETIC/native-stop"
_false=$(readlink -f "$(type -P false)")
for _t in ant claude codex; do
  printf '#!/bin/sh\necho "hermetic test: the real %s is not available; put a fake first on PATH" >&2\nexit 127\n' "$_t" > "$HERMETIC/bin/$_t"
  chmod 755 "$HERMETIC/bin/$_t"
  cp "$_false" "$HERMETIC/native-stop/$_t" && chmod 755 "$HERMETIC/native-stop/$_t" \
    || { echo "conformance: cannot put a native stop for $_t on PATH" >&2; rm -rf "$HERMETIC"; exit 2; }
done
unset _t _false
export HOME=$HERMETIC/home QARGI_CONF=$HERMETIC/conf QARGI_STATE=$HERMETIC/state PATH=$HERMETIC/bin:$HERMETIC/native-stop:$PATH
export XDG_CONFIG_HOME=$HERMETIC/home/.config XDG_STATE_HOME=$HERMETIC/home/.local/state
trap 'rm -rf "$HERMETIC"' EXIT
