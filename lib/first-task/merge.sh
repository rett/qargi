#!/usr/bin/env bash
# The merger of `qargi try` for `qargi gate merge`: merge.sh REPO BASE COMMIT moves the checked-out branch of REPO from BASE to COMMIT, the merge that was
# tested, and brings the working tree along. It builds nothing. Exit 1 with nothing moved: the branch is not at BASE, or a file has a change.
# The gate takes the GIT_* variables away, so they are set here again.
set -eu
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
cd "$1"
branch=$(git symbolic-ref HEAD)
[ -z "$(git status --porcelain)" ] || { echo "merge.sh: the working tree has changes" >&2; exit 1; }
git read-tree -n -m -u "$2" "$3"
git -c core.hooksPath=/dev/null update-ref -m "gate merge" "$branch" "$3" "$2"
git read-tree -m -u "$2" "$3"
