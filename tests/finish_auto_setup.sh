# shellcheck shell=bash
# shellcheck disable=SC2034  # the variables are read by the files that source this one
# What the tests of a finish without the owner's words share (tests/test_finish_auto.sh, _begun.sh, _join.sh), sourced from the root of the checkout after
# tests/hermetic.sh: a scratch home whose ~/.qargi is the live place, the project app with an origin, and the sign-off of a head written into its history.
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; ROOT=$PWD
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net QARGI_PROJECT=app QARGI_LEAD=lead-one
unset QARGI_CONF QARGI_STATE QARGI_HOME
C=$HOME/.qargi/config S=$HOME/.qargi/state
mkdir -p "$C/projects" "$C/preferences/projects" "$S" "$T/bin"
# PUSH_MODE=lie: the atomic push of finish reaches origin and git exits 1, so the finish is cut off after its push. race: origin's develop moves to $RACE
# before it. stop: develop here cannot be moved, so a finish that pushes nothing is cut off. held: git removes no worktree. cut: the verb is killed as it
# removes one. torn: the same once git has deleted some files of it.
# The path of git stands in the file, as some callers hand on no other variable.
REALGIT=$(command -v git)
{ printf '#!/usr/bin/env bash\nREALGIT=%q ORIGIN=%q\n' "$REALGIT" "$T/origin.git"; cat <<'W'
case "${PUSH_MODE:-}: $* " in
  lie:*" push --porcelain --no-progress --atomic "*) "$REALGIT" "$@"; exit 1;;
  race:*" push --porcelain --no-progress --atomic "*) "$REALGIT" -C "$ORIGIN" update-ref refs/heads/develop "$RACE";;
  stop:*" update-ref "*refs/heads/develop*) exit 1;;
  held:*" worktree remove "*) echo "fatal: held by the test" >&2; exit 1;;
  cut:*" worktree remove "*/worktrees/app/*|torn:*" worktree remove "*/worktrees/app/*) p=$PPID   # the verb, or a subshell of it
    [ "$PUSH_MODE" = cut ] || rm -f "${!#}/VERSION" "${!#}/run.log"
    while read -r _ _ _ up _ < "/proc/$p/stat" && grep -qz 'lib/feature\.sh$' "/proc/$up/cmdline"; do p=$up; done; kill -9 "$p"; exit 1;;
esac
exec "$REALGIT" "$@"
W
} > "$T/bin/git"
chmod +x "$T/bin/git"; export PATH=$T/bin:$PATH
R=$T/app O=$T/origin.git HF=$S/history/app.jsonl P=$C/projects/app.json
git init -q -b master "$R"; git init -q --bare "$O"
mkdir -p "$R/ci"; echo 0.1.0 > "$R/VERSION"; printf '# Changelog\n\n## [Unreleased]\n' > "$R/CHANGELOG.md"; printf 'steps\n' > "$R/ci/x"
git -C "$R" add -A && git -C "$R" commit -q -m one && git -C "$R" branch develop && git -C "$R" remote add origin "$O" && git -C "$R" push -q origin master develop
git -C "$R" checkout -q -b parked
jq -n --arg p "$R" --arg o "$O" '{schema: 1, project: "app", methodology: "gitflow", repo: {url: $o, path: $p, long_lived: ["master", "develop"]}, test_command: "true",
  branches: {develop_deploys: false}}' > "$P"
cd "$T" || exit 1   # outside any run directory: a verb run from below a member's run is a member run
run() { "$@" >"$T/o" 2>"$T/e"; rc=$?; }
saw() { out | grep -qE -- "$1"; }
code() { sed -n 's/^qargi-refusal\/1 .*"code":"\([a-z-]*\)".*/\1/p' "$T/e" | sort -u; }
tip() { git -C "$R" rev-parse -q --verify "refs/heads/$1" 2>/dev/null || echo none; }
otip() { git -C "$O" rev-parse -q --verify "refs/heads/$1" 2>/dev/null || echo none; }
commit_on() { # BRANCH SCRIPT: one commit on BRANCH, made by SCRIPT in a temporary worktree
  local w; w=$(mktemp -d "$T/w.XXXXXX"); git -C "$R" worktree add -q "$w" "$1"; ( cd "$w" && eval "$2" && git add -A && git commit -q -m "work" ); git -C "$R" worktree remove --force "$w"
}
IDS=0
review() { # NAME [VERDICT]: the entry of a review of the head of NAME; an accept has the mark of a sign-off
  local h b; h=$(tip "feature/$1"); b=$(git -C "$R" merge-base develop "$h"); IDS=$((IDS + 1)); mkdir -p "$S/history"
  jq -nc --arg id "$(printf '%016x' "$IDS")" --arg n "$1" --arg v "${2:-accept}" --arg h "$h" --arg t "$(git -C "$R" rev-parse "$h^{tree}")" --arg b "$b" --arg at "$(printf '2026-01-01T00:00:%02dZ' "$IDS")" \
    '{schema: 1, kind: "qargi-history-entry", entry_kind: "review", id: $id, project: "app", time: $at, run: "qargi.x", slug: ("s" + $id), verdict: $v, base: ("feature/" + $n), base_sha: $h}
     + (if $v == "accept" then {signoff: {head: $h, tree: $t, base: $b, ci_files: []}} else {} end)' >> "$HF"
}
feature() { "$DA" feature start "$1" >/dev/null 2>&1 || no "(setup) feature start $1"; commit_on "feature/$1" "$2"; }
verify() { "$DA" feature verify "$1" >"$T/v" 2>&1 || no "(setup) feature verify $1: $(tail -5 "$T/v")"; }
token() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p' "$T/o"; }
finish() { run "$DA" feature finish "$@"; }
plan() { finish "$@"; TOK=$(token); }
begun() { grep -c '"verb":"feature:finish-begin"' "$S/audit.log" 2>/dev/null || true; }
state() { printf '%s %s %s %s %s' "$(tip develop)" "$(otip develop)" "$(tip "feature/$1")" "$(begun)" "$(find "$S/finish-intent" -name '*.json' 2>/dev/null | wc -l)"; }
# refused NAME CODE CONDITIONS WHAT [ENV...]: the finish of NAME with the token TOK and no words is refused with CODE, naming CONDITIONS (empty: none), and moves nothing;
# with the owner's words the same finish would go on (asked as a dry run); where the sign-off is missing or not known, only as a finish without a review
refused() {
  local n=$1 want=$2 cond=$3 what=$4 s0 o='' t=$TOK; shift 4; s0=$(state "$n")
  run env "$@" "$DA" feature finish "$n" --plan "$TOK"
  if [ "$rc" = 1 ] && [ "$(code)" = "$want" ] && [ "$(state "$n")" = "$s0" ] && { [ -z "$cond" ] || grep -q "conditions=$cond\"" "$T/e"; }; then ok "$what: $want${cond:+ ($cond)}, and nothing moved"
  else no "$what: rc=$rc code=$(code) $(out)"; fi
  cp "$T/e" "$T/why"
  if [ "$want" = finish-needs-review ] || [ "$cond" = unchecked ]; then
    run env "$@" "$DA" feature finish "$n" --plan "$TOK" --approved "yes, finish it"
    [ "$rc" = 1 ] && [ "$(code)" = finish-needs-review ] && [ "$(state "$n")" = "$s0" ] && ok "  the owner's words do not stand for the review" || no "  words for a review: rc=$rc code=$(code) $(out)"
    o=--without-review; run env "$@" "$DA" feature finish "$n" $o; t=$(token)
  fi
  # shellcheck disable=SC2086  # an option or none
  run env "$@" "$DA" feature finish "$n" $o --dry-run --plan "$t" --approved "yes, finish it"
  [ "$rc" = 0 ] && saw 'the apply of finish would go on' && ok "  and with the owner's words it would go on as before" || no "  with words: rc=$rc $(out)"
}
answers() { jq "$1" "$P" > "$P.new" && mv "$P.new" "$P"; }
rules() { # SCOPE KEY JSON: one rule as qargi prefs stores it (person, or a project)
  local f=$C/preferences/person.json; [ "$1" = person ] || f=$C/preferences/projects/$1.json
  jq -n --arg k "$2" --argjson v "$3" '{schema: 1, values: {($k): {value: $v, since: "2026-01-01T00:00:00Z"}}}' > "$f"; chmod 600 "$f"
}
norules() { rm -f "$C/preferences/person.json" "$C/preferences/projects/"*.json; }
