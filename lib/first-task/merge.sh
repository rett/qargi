#!/usr/bin/env bash
# The merger of `qargi try` for `qargi gate merge`: merge.sh REPO FROM BASE TREE merges FROM into the checked-out branch of REPO when it is still at BASE and
# the merge has exactly the tree that was checked. Exit 1: refused, nothing moved. The gate takes the GIT_* variables away, so they are set here again.
set -eu
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
cd "$1"
[ "$(git rev-parse HEAD)" = "$3" ] || { echo "merge.sh: the branch moved" >&2; exit 1; }
git -c core.hooksPath=/dev/null merge -q --no-ff --no-commit "$2" || { git merge --abort; exit 1; }
[ "$(git write-tree)" = "$4" ] || { git merge --abort; echo "merge.sh: the merge is not the tree that was checked" >&2; exit 1; }
git -c core.hooksPath=/dev/null -c commit.gpgsign=false commit -q -m "Merge branch '$2'"
