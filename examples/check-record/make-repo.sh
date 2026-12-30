#!/bin/sh
# sh make-repo.sh DIR: the repository that the records under records/ speak of, made with git alone. Branch main holds calc.py, its
# test and the trust set beside this script; `good` adds sub(); `broken` adds sub() and breaks add(). The object ids are the same on
# every run and machine. The key that signed the records was thrown away, so a changed byte of any file, name or date here needs
# all records made again (tests/make_example_records.sh).
set -eu
[ $# -eq 1 ] && [ -n "$1" ] || { echo "usage: sh make-repo.sh DIR" >&2; exit 2; }
dir=$1
case $dir in -*) dir=./$dir ;; esac
if [ -e "$dir" ] || [ -L "$dir" ]; then
  { [ -d "$dir" ] && entries=$(ls -A "$dir") && [ -z "$entries" ]; } ||
    { echo "make-repo.sh: $1 exists and is not an empty directory; nothing is written" >&2; exit 1; }
fi
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)

for name in $(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$name"; done
# HOME and XDG_CONFIG_HOME too: git reads a person's ignore and attributes files from there whatever GIT_CONFIG_GLOBAL says
export HOME=/dev/null XDG_CONFIG_HOME=/dev/null GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_ATTR_NOSYSTEM=1
export GIT_AUTHOR_NAME=Example GIT_AUTHOR_EMAIL=example@example.invalid GIT_AUTHOR_DATE='946684800 +0000'
export GIT_COMMITTER_NAME=Example GIT_COMMITTER_EMAIL=example@example.invalid GIT_COMMITTER_DATE='946684800 +0000'
export TZ=UTC LC_ALL=C
umask 022

git init -q --template= --object-format=sha1 "$dir"
cd "$dir"
git symbolic-ref HEAD refs/heads/main
commit() { git add -A && git commit -q -m "$1"; }

mkdir .check-record
for name in allowed_signers sandbox_profiles envs; do cat "$here/$name" > ".check-record/$name"; done
printf 'def add(a, b):\n    return a + b\n' > calc.py
printf 'from calc import add\n\nassert add(2, 3) == 5\n' > test_calc.py
commit 'Add add()'

git checkout -q -b broken
printf 'def add(a, b):\n    return a - b\n\n\ndef sub(a, b):\n    return a - b\n' > calc.py
commit 'Add sub()'

git checkout -q -b good main
printf 'def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n' > calc.py
commit 'Add sub()'

git checkout -q main
git for-each-ref --format='%(refname:short) %(objectname)' refs/heads
