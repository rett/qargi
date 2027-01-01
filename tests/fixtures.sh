# shellcheck shell=bash
# Sourced by a shell test, from the repository root (`. tests/fixtures.sh`) after hermetic.sh. Sourcing only defines functions: it sets no
# option and no variable, changes no directory and runs nothing, so the line may stand wherever the test used to define ok and no. A helper
# reads T (its temporary directory), fail=0 and DA (the qargi under test) when it runs, not when the file is sourced.
# The helpers the tests re-implemented one by one: the report lines, a scratch repository, a bare origin, the machines (a clone of the
# origin with its own home, conf and state), the git and ssh-keygen shims, and a poll that replaces a fixed sleep. A test that needs the
# helper under another name or another body keeps its own; nothing here reads anything but the arguments and the variables named below.
#
# Variables a helper reads: T (a writable directory the test owns), fail (set to 1 by no), DA (the qargi to run), ORIGIN (the bare origin
# make_origin made). Every helper takes its directories as arguments or from T, so a test may run a second world with T set to another directory.

# --- the report: `ok TEXT` prints an ok line, `no TEXT` a FAIL line and fails the test
ok() { echo "ok   $1"; }
# shellcheck disable=SC2034  # the test reads fail
no() { echo "FAIL $1"; fail=1; }
# owner_tools CASES: may the cases that need the owner's signature tools run? Else a skip line with the reason (owner_sig_harness.py unusable()).
# ROOT: the repository, for a test that has left it.
owner_tools() {
  local why rc=0
  why=$(python3 "${ROOT:-$PWD}/tests/owner_sig_harness.py" 2>&1) || rc=$?
  case $rc:$why in
    0:"skip: "*) echo "$why: $1"; return 1;;
    1:) ;;
    *) no "owner_tools: $why";;
  esac
}
# out: what the last XE printed, output then error (the test keeps them in $T/o and $T/e)
out() { cat "$T/o" "$T/e"; }
# tokof [TEXT]: the plan token of a plan printed by an owner verb, from TEXT or else from the last output ($T/o)
tokof() { if [ $# -gt 0 ]; then sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' <<<"$1"; else sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' "$T/o"; fi; }
# tok: the plan token of the plan printed on its standard input (`$DA verb | tok`). tok_of and tokp are the names older tests use for the
# same filter. A test that wants another body for tokof (a pipe filter, say) defines it after sourcing this file.
tok() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
tok_of() { tok; }
tokp() { tok; }

# --- polling instead of sleeping
# wait_until CMD [SECONDS]: runs CMD (a command line, evaluated; use a function for a loop, `return` and `exit` end the helper or the test)
# every 50 ms until it succeeds; returns 1 when SECONDS (whole seconds, default 10) pass first.
wait_until() {
  local cmd=$1 limit=${2:-10} end
  end=$(( ${EPOCHREALTIME/./} / 1000 + ${limit%.*} * 1000 ))
  until eval "$cmd"; do
    [ $(( ${EPOCHREALTIME/./} / 1000 )) -lt "$end" ] || return 1
    sleep 0.05
  done
}

# --- the task check
# task_pass REPO BRANCH...: records a pass of the task check for the tree at the tip of each BRANCH, in $QARGI_STATE, with no run and no sandbox: for a test
# that merges task branches made by hand and is about something else. A commit with other content needs another call.
task_pass() {
  PYTHONPATH=${DA%/bin/qargi}/lib python3 -B - "$@" <<'EOF' || no "task_pass $*"
import os, sys
import task_check as T
box, repo = T.Box(""), T.GA.Repo(sys.argv[1])
for branch in sys.argv[2:]:
    commit = repo.commit(branch)
    tree = repo.subject(commit)[1]
    if T.stored(tree, "true", box):
        continue
    base = T.record_base(tree, "true", box.sha)
    os.makedirs(os.path.dirname(base), mode=0o700, exist_ok=True)
    T.store({"schema": T.SCHEMA, "result": "pass", "exit": 0, "tree": tree, "commit": commit, "branch": branch, "run": "", "done": "true", "done_sha256": T.sha("true"),
             "done_from": "registry", "profile": {"id": box.name, "sha256": box.sha}, "log": {"path": base + ".log", "sha256": ""}})
EOF
}

# --- repositories
# make_repo DIR: a repository with one commit on master (VERSION 0.1.0) and a develop branch at it.
# keep_hotfix_section DIR VER: the resolution of CHANGELOG.md that docs/flow/git-flow.md gives for the merge of a hotfix into an open release branch, in the worktree DIR
# where that merge is in progress: the release branch's file (HEAD) with the section of the hotfix's version VER as the master merge commit (MERGE_HEAD) has it, byte for
# byte, put above the sections the release branch has below its own (before its third heading of the level of the released ones). It writes the file; the test commits it.
keep_hotfix_section() {
  python3 -I -c '
import re, subprocess, sys
d, v = sys.argv[1], sys.argv[2]
show = lambda rev: subprocess.run(["git", "-C", d, "show", rev + ":CHANGELOG.md"], check=True, capture_output=True, text=True).stdout
theirs, ours = show("MERGE_HEAD"), show("HEAD")
m = re.search(r"^## \[" + re.escape(v) + r"\].*?(?=^## |\Z)", theirs, re.M | re.S)
hs = [x.start() for x in re.finditer(r"^## ", ours, re.M)]
at = hs[2] if len(hs) > 2 else len(ours)
open(d + "/CHANGELOG.md", "w").write(ours[:at] + m.group(0) + ours[at:])
' "$1" "$2"
}
make_repo() {
  git init -q -b master "$1" && echo 0.1.0 > "$1/VERSION" \
    && git -C "$1" add -A && git -C "$1" commit -q -m one && git -C "$1" branch develop
}
# make_origin DIR: a bare repository holding master and develop (the seed repository is made beside it and removed again).
make_origin() {
  git init -q --bare "$1" && make_repo "$1.seed" \
    && git -C "$1.seed" remote add origin "$1" && git -C "$1.seed" push -q origin master develop
  rm -rf "$1.seed"
}
# make_machine NAME: $T/m/NAME with home/, c/ (QARGI_CONF, with a valid project "app" pointing at the machine's clone), s/ (QARGI_STATE) and
# app/ (a clone of $ORIGIN with a local develop). The first call builds the clone and the project record in $T/.fx; every later one copies
# them with `cp -a` and points the record at its own clone, so each machine is as independent as one cloned from scratch.
make_machine() {
  local d=$T/m/$1 fx=$T/.fx
  mkdir -p "$d/home" "$d/c/projects" "$d/s"
  if [ ! -d "$fx/app" ]; then
    mkdir -p "$fx/home" "$fx/c" "$fx/s"
    git clone -q "$ORIGIN" "$fx/app" && git -C "$fx/app" branch develop origin/develop >/dev/null 2>&1
    env HOME="$fx/home" QARGI_CONF="$fx/c" QARGI_STATE="$fx/s" "$DA" project template app \
      | jq '.repo.url = "https://github.com/acme/app" | .methodology = "gitflow" | .test_command = "true"' > "$fx/app.json"
  fi
  cp -a "$fx/app" "$d/app"
  jq --arg p "$d/app" '.repo.path = $p' "$fx/app.json" > "$d/c/projects/app.json"
}
# clone_machine SRC NAME: $T/m/NAME as a copy (`cp -a`) of the machine SRC as it is now (enabled, keyed, with its records), with the
# machine's own paths written in place of SRC's in its text files. For a setup that every machine of a group repeats the same way.
clone_machine() {
  cp -a "$T/m/$1" "$T/m/$2" \
    && { grep -rIlF --exclude-dir=objects -e "$T/m/$1" "$T/m/$2" || true; } | while IFS= read -r f; do sed -i "s|$T/m/$1|$T/m/$2|g" "$f"; done
}

# world_save NAME DIR... keeps a copy of the absolute DIRs; world_restore NAME puts them back at the same paths, so a case never sees what another left.
# Both end the test when a copy fails.
world_save() {
  local w=$T/.world/$1 d n=0; shift
  rm -rf "$w" && mkdir -p "$w" || { echo "world_save: cannot make $w" >&2; exit 1; }
  for d in "$@"; do
    case $d in /?*) ;; *) echo "world_save: not an absolute directory: $d" >&2; exit 1;; esac
    n=$((n + 1)); cp -a "$d" "$w/$n" && printf '%s\0' "$d" >> "$w/dirs" || { echo "world_save: could not copy $d" >&2; exit 1; }
  done
}
world_restore() {
  local w=$T/.world/$1 d n=0
  [ -s "$w/dirs" ] || { echo "world_restore: no saved world $1" >&2; exit 1; }
  while IFS= read -r -d '' d; do
    n=$((n + 1)); rm -rf "$d" && cp -a "$w/$n" "$d" || { echo "world_restore: could not put back $d" >&2; exit 1; }
  done < "$w/dirs"
}

# --- shims first on PATH
# git_shim BINDIR LOG REALGIT [CTL]: BINDIR/git logs every push, fetch, pull, ls-remote and clone as `SUB<TAB>prompt=<GIT_TERMINAL_PROMPT>
# <TAB>cwd<TAB>args after SUB` in LOG and runs REALGIT. With CTL (a directory) it also obeys, per machine (the key is $HOME with / as _):
# CTL/slow/KEY lists the verbs that hang (30 s) and CTL/hooks/KEY is a script run once right after that machine's next fetch.
git_shim() {
  mkdir -p "$1"
  {
    printf '#!/usr/bin/env bash\nLOG=%q REALGIT=%q CTL=%q\n' "$2" "$3" "${4:-}"
    cat <<'SHIM'
key=$(printf '%s' "$HOME" | tr / _)
sub=''; i=0; skip=0
for a in "$@"; do
  i=$((i + 1))
  if [ $skip = 1 ]; then skip=0; continue; fi
  case $a in -C|-c) skip=1;; -*) ;; *) sub=$a; break;; esac
done
case $sub in
  push|fetch|pull|ls-remote|clone)
    printf '%s\t%s\t%s\t%s\n' "$sub" "prompt=${GIT_TERMINAL_PROMPT-unset}" "$PWD" "${*:$((i + 1))}" >> "$LOG"
    if [ -n "$CTL" ] && [ -f "$CTL/slow/$key" ] && grep -qw "$sub" "$CTL/slow/$key"; then exec sleep 30; fi;;
esac
if [ -z "$CTL" ]; then exec "$REALGIT" "$@"; fi
"$REALGIT" "$@"; rc=$?
if [ "$sub" = fetch ] && [ -f "$CTL/hooks/$key" ]; then
  mv "$CTL/hooks/$key" "$CTL/hooks/$key.run"; bash "$CTL/hooks/$key.run" >/dev/null 2>&1
fi
exit $rc
SHIM
  } > "$1/git"
  chmod +x "$1/git"
}
# sshk_shim BINDIR LOG REALSSHK SLOWFILE: BINDIR/ssh-keygen logs its argument list in LOG and runs REALSSHK. A verification (verify or
# find-principals) whose arguments contain a line of the file SLOWFILE hangs for 60 s (the file empty or missing: none does). The arguments
# carry the verifying process's scratch directory, so a test names the machine by giving it a TMPDIR of its own and listing that directory.
sshk_shim() {
  mkdir -p "$1"
  {
    printf '#!/usr/bin/env bash\nLOG=%q REALSSHK=%q SLOWFILE=%q\n' "$2" "$3" "$4"
    cat <<'SHIM'
printf '%s\n' "$*" >> "$LOG"
case "$*" in
  *verify*|*find-principals*)
    if [ -s "$SLOWFILE" ]; then
      while IFS= read -r pat; do case "$*" in *"$pat"*) exec sleep 60;; esac; done < "$SLOWFILE"
    fi;;
esac
exec "$REALSSHK" "$@"
SHIM
  } > "$1/ssh-keygen"
  chmod +x "$1/ssh-keygen"
}
