#!/usr/bin/env bash
# shellcheck disable=SC2154  # af and REPO come from gitflow.sh (project_load)
# changelog.sh renumber [--project P] [--check]: number the unreleased items again in the current work tree, left uncommitted (lib/changelog_numbers.py).
# --check writes nothing and exits 1 when a number is duplicated.
. "$(dirname "$0")/lib.sh"

USAGE="usage: qargi changelog renumber [--project P] [--check]"
verb=${1:-}; shift || true
PROJ='' CHECK=''
while [ $# -gt 0 ]; do
  case $1 in
    --project) need_val "$1" $#; PROJ=$2; shift 2;; --check) CHECK=--check; shift;;
    -*) usage_die "unknown option $1";;
    *) usage_die "$USAGE";;
  esac
done
[ "$verb" = renumber ] || usage_die "$USAGE"
. "$(dirname "$0")/gitflow.sh"
project_load "changelog $verb"
top=$(git rev-parse --show-toplevel 2>/dev/null) || die "run this in a work tree of $PROJ (the feature's worktree): $PWD is in no git work tree"
[ "$(readlink -f "$(git -C "$top" rev-parse --path-format=absolute --git-common-dir)")" = "$(readlink -f "$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)")" ] \
  || die "$top is not a work tree of $PROJ ($REPO): run this in one of its work trees"
rc=0
python3 -I "$(dirname "$0")/changelog_numbers.py" renumber "$top/CHANGELOG.md" "$af" $CHECK || rc=$?
[ "$rc" = 0 ] || exit 1
