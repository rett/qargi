# shellcheck shell=bash
# Sourced by the conformance harness (lib/conformance/run.sh), right after `set -u`. A copy of tests/hermetic.sh, so that the
# harness, which ships with the tool, needs nothing from tests/. Makes the run independent of the caller: no ANTHROPIC_* or
# QARGI_* variable gets through, HOME and qargi's config and state are fresh temporary directories, and the first `ant` and
# `claude` on PATH are stubs that fail (and so is `codex`), so a check that did not bring its own fake cannot reach the real
# tools. Those stubs are scripts, which the ladder of a local run (lib/runtime_exec.py) passes over, so a client of the host further
# down PATH (a plain launcher of the real one) would be what a run starts: right after them, in HERMETIC/native-stop, a copy of the
# host's `false` of each name, a native program the ladder takes, exits 1 and starts nothing. The temporary directory is removed
# when the run exits.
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
