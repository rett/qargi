#!/bin/sh
# GIT_ASKPASS helper of git_auth_env (lib/lib.sh): prints the token in QARGI_ASKPASS_FILE, so it is never in an argument.
exec cat -- "$QARGI_ASKPASS_FILE"
