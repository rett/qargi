# shellcheck shell=bash
# shellcheck disable=SC2034  # the variables are read by the files that source this one
# What the tests of `qargi feature review` share (tests/test_feature_review.sh, _fail.sh, _again.sh and _session.sh), sourced from
# the root of the checkout after tests/hermetic.sh: a copy of the tool with a stand-in runtime, scratch homes, the projects app (that runtime) and sess (a
# runtime of the lead's own session), and a reviewer that the case writes.
SRC=$PWD
T=$(mktemp -d)
# shellcheck source=fixtures.sh
. tests/fixtures.sh
# shellcheck source=fakeprov.sh
. tests/fakeprov.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s QARGI_RUN_TMP=$T/shm TMPDIR=$T/tmp
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net QARGI_LEAD=lead-one
unset QARGI_PROJECT QARGI_LEAD_RUNTIME QARGI_MEMBER_RUN XDG_CACHE_HOME
mkdir -p "$HOME" "$T/c/projects" "$T/s" "$T/tmp" "$T/shm" "$T/scr"
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
TOOL=$T/tool; mkdir -p "$TOOL"; copy_tool "$SRC" "$TOOL"
DA=$TOOL/bin/qargi
fake_process_bwrap "$T/bwrap" || exit 1
export QARGI_BWRAP=$T/bwrap

# --- the stand-in runtime: its command keeps the prompt and runs $T/reviewer, the reviewer of the case, with the clone and the file of the final message
fake_command_runtime "$SRC" "$TOOL" fakerv '.dispatch.argv[0] = "fakerv" | .dispatch.hidden_paths.prefixes = ["'"$T"'/hidden"]'
mkdir -p "$HOME/.fakerv-members"; python3 tests/dummy_signin.py > "$HOME/.fakerv-members/auth.json"
cat > "$TOOL/stubs/fakerv" <<S
#!/usr/bin/env bash
clone='' final=''
while [ \$# -gt 0 ]; do case \$1 in -C) clone=\$2; shift 2;; -o) final=\$2; shift 2;; *) shift;; esac; done
[ -n "\$final" ] || { echo "fakerv 0.0.1"; exit 0; }   # the question for its version
cat > "$T/prompt"
echo run >> "$T/starts"
. "$T/reviewer"
S
export PATH=$TOOL/stubs:$PATH
cd "$T" || exit 1   # outside any run directory: a verb run from below a member's run is a member run

commit_on() { # REPO BRANCH SCRIPT: one commit on BRANCH, made by SCRIPT in a temporary worktree
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$1" worktree add -q "$w" "$2"; ( cd "$w" && eval "$3" && git add -A && git commit -q -m "work" ); git -C "$1" worktree remove --force "$w"
}
project() { # NAME RUNTIME
  local r=$T/$1
  git init -q -b master "$r"; mkdir -p "$r/.github/workflows" "$r/tests"
  printf 'name: old\non: push\njobs:\n  a:\n    steps:\n      - run: bash tests/run.sh --all\n' > "$r/.github/workflows/old.yml"
  echo 'echo run' > "$r/tests/run.sh"; echo one > "$r/shared.txt"
  git -C "$r" add -A; git -C "$r" commit -q -m one; git -C "$r" branch develop; git -C "$r" checkout -q -b parked
  jq -n --arg n "$1" --arg p "$r" --arg rt "$2" '{schema: 1, project: $n, methodology: "gitflow", repo: {url: ("https://github.com/example/" + $n), path: $p, long_lived: ["master", "develop"]},
    models: {provider: {local: $rt}}, test_command: "bash tests/run.sh"}' > "$T/c/projects/$1.json"
}
project app fakerv; pin_stubs "$TOOL" "$T/c/projects/app.json" fakerv
project sess claude-code; "$DA" agent add reviewer --roles review --project sess >/dev/null 2>&1
R=$T/app HF=$T/s/history/app.jsonl
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
code() { sed -n 's/^qargi-refusal\/1 .*"code":"\([a-z-]*\)".*/\1/p' "$T/e"; }
review() { run "$DA" feature review "$@" --project app --scratch "$T/scr"; }
tip() { git -C "$R" rev-parse "refs/heads/feature/$1"; }
marks() { [ -f "$HF" ] && jq -c 'select(.signoff)' "$HF" | wc -l || echo 0; }
entries() { [ -f "$HF" ] && jq -c 'select(.entry_kind == "review")' "$HF" | wc -l || echo 0; }
open_runs() { jq -rs 'group_by(.run) | map(.[-1] | select(.cleaned == null)) | length' "$T/s/local-runs.jsonl"; }
note_of() { "$DA" feature status "$1" --project "${2:-app}" 2>&1 | grep '^sign-off:'; }
feature() { "$DA" feature start "$1" --project app >/dev/null 2>&1 || no "(setup) feature start $1"; commit_on "$R" "feature/$1" "$2"; }

# the reviewers
CIPART='# Check definitions

## accept `.github/workflows/new.yml`
> +      - run: bash tests/run.sh --quick
Every push now runs only the quick part of the tests, which the branch wants.

## accept `.github/workflows/old.yml`
> name: old
The old workflow goes away because the new file takes its place.
'
says() { # VERDICT [CI PART]: a reviewer that ends with this report
  { printf '# Findings\n\nnone\n\n%s\n# Checked\n\nread the diff\n\nverdict: %s\n' "${2:-}" "$1"; } > "$T/report"
  # the card of a run asks for the line of the secret scan in the report
  cat > "$T/reviewer" <<S
while IFS= read -r l; do printf '%s\n' "\$l"; [ "\$l" != 'read the diff' ] || grep '^SECRET_SCAN=' '$T/prompt'; done < '$T/report' > "\$final"
S
}
CHANGE='sed -e "s/name: old/name: new/" -e "s/--all/--quick/" .github/workflows/old.yml > .github/workflows/new.yml; git rm -q .github/workflows/old.yml; echo "echo x" > tests/test_x.sh; echo "echo faster" > tests/run.sh'
: > "$T/starts"
mkfifo "$T/gate"
go() { timeout 60 bash -c 'echo go > "$1"' go "$T/gate" || no "nobody waits at the gate"; }   # lets the reviewer of waits() go on; a reviewer that never came does not hold the test
waits() { # the reviewer of says(), after a line in $T/gate
  mv "$T/reviewer" "$T/reviewer.accept"; printf 'read -r _ < "%s"\n. "%s"\n' "$T/gate" "$T/reviewer.accept" > "$T/reviewer"
}
later() { # NAME [OPTION]: the review of NAME in the background (BG, $T/bg.out), up to where its reviewer waits for a line in $T/gate
  local n; n=$(wc -l < "$T/starts"); "$DA" feature review "$@" --project app --scratch "$T/scr" > "$T/bg.out" 2>&1 & BG=$!
  wait_until '[ "$(wc -l < "$T/starts")" -gt '"$n"' ] || ! kill -0 "$BG" 2>/dev/null' 120
}
