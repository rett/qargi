#!/usr/bin/env bash
# qargi lead state export|import and qargi lead migrate-check (lib/lead_state.py): the bundle qargi.lead-state/1 of the managed lead's
# design (section 10 (i) and the table (iii) of what migrates). A project "app" with a bare origin, a clone with local branches the origin
# does not have, marshal records, release and history records, a pack library, a memory tier, and everything that must never be copied
# (the instance id, keys and tokens of both credentials directories, plans, grants, the audit log, the handoff stamp, the env state).
# What this covers:
#   export: the files of the manifest by class, the manifest valid against the kind qargi-lead-state, nothing of the never-copied list in
#     the bundle, no absolute path of the machine in the bundle's own files (the answers say ${REPO}), the audit log as digest and length,
#     the refs (bundled or not), read only (state, configuration and refs unchanged), repeatable, --json, and its refusals (a directory
#     that is not empty, inside the repository or the qargi directories, an answer outside the three roots, a member run);
#   import: into a second seat (another qargi home and a clone of the origin) every file at its place, the answers pointing at the new
#     clone, the refs made; the record of the import; a second run redoes nothing; an interrupted import continues and does not redo a
#     done step; the refusals before any write (a different file there, a ref that moved elsewhere, a file changed, unlisted or a link,
#     a manifest that is not of the kind or names a place outside its class, a repository of another project, a repo.bundle whose heads
#     differ from the manifest), each with its code and nothing written;
#   migrate-check: exit 0 with nothing to lose, exit 1 naming an open run, a merge in conflict, a whole-suite run and a release prepared.
# Run: tests/test_lead_state.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
JK="python3 -I $TOOL/lib/jsonkind.py"
run() { "$@" >"$T/o" 2>"$T/e"; }
code_of() { sed -n 's/^qargi-refusal\/1 //p' "$T/e" | jq -r .code 2>/dev/null; }      # the code of the refusal on stderr
snapshot() { # DIR...: every file (path and sha256) below the directories, and the refs of the repositories given after --
  local d
  for d in "$@"; do
    case $d in --) shift; break;; esac
    [ -d "$d" ] && find "$d" -type f -exec sha256sum {} + 2>/dev/null | sort -k2; shift
  done
  for d in "$@"; do git -C "$d" for-each-ref; git -C "$d" worktree list; done
}

# ---- the first seat: origin, clone, answers, records -------------------------------------------------------------------------------
ORIGIN=$T/origin.git; make_origin "$ORIGIN"
A=$T/a; mkdir -p "$A/home" "$A/c/projects" "$A/s" "$A/work"
R=$A/app; git clone -q "$ORIGIN" "$R"; git -C "$R" branch develop origin/develop >/dev/null 2>&1
jq -n --arg p "$R" '{schema:1, project:"app", methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]}, models:{provider:{local:"claude-code",cloud:"claude-platform"}}, test_command:"true"}' > "$A/c/projects/app.json"
commit_on() { # REPO BRANCH FILE: one commit on BRANCH (in a temporary worktree)
  local w; w=$(mktemp -d "$T/w.XXXXXX"); rmdir "$w"; git -C "$1" worktree add -q "$w" "$2"
  echo "$2 $3" > "$w/$3"; git -C "$w" add -A; git -C "$w" commit -q -m "$2 $3"; git -C "$1" worktree remove --force "$w"
}
git -C "$R" branch feature/f1 develop; commit_on "$R" feature/f1 a.txt
git -C "$R" branch agent/a1 feature/f1; commit_on "$R" agent/a1 b.txt
git -C "$R" branch feature/f2 develop                 # a local name at a commit the origin holds: no bundle needed for it
SA() { env HOME="$A/home" QARGI_CONF="$A/c" QARGI_STATE="$A/s" QARGI_LEAD=alice "$@"; }
cd "$A/work" || exit 1
SA "$DA" marshal claim f1 --project app --as alice --goal "ship the thing" >"$T/o" 2>&1 || no "setup: claim f1: $(tail -2 "$T/o")"
[ -f "$A/s/features/app-f1.json" ] && [ -f "$A/s/marshal/instance.json" ] && ok "setup: the marshal record and the instance id exist" || no "setup: no record or instance: $(ls -R "$A/s" | head -20)"
mkdir -p "$A/s/history" "$A/s/release" "$A/s/finish-intent" "$A/s/credentials" "$A/c/credentials" "$A/s/plans" "$A/s/grants" "$A/s/handoff" "$A/s/env" \
  "$A/c/packs/skills/s1" "$A/home/.qargi/memory/projects/app/roles/build" "$A/s/check-records/check-record-1/aa/bb"
echo '{"verb":"feature verify","result":"pass"}' > "$A/s/history/app.jsonl"
echo '{"token":"cafe00000000"}' > "$A/s/release/app-1.0.0.cut.json"
echo '{"schema":2,"state":"completed"}' > "$A/s/finish-intent/app-release-1.0.0.json"
echo 'lock' > "$A/s/finish-intent/app-release-1.0.0.json.lock"
echo '{"pass":true}' > "$A/s/check-records/check-record-1/aa/bb/0001.pass.json"
echo 'PRIVATE KEY' > "$A/s/credentials/grantee_lead_ed25519"
echo 'TOKEN' > "$A/c/credentials/lead.token"
echo '{"plan":1}' > "$A/s/plans/abc.json"
echo '{"grant":1}' > "$A/s/grants/g.json"
echo 'line one' > "$A/s/audit.log"
echo '{"epoch":1}' > "$A/s/handoff/app.json"
echo '{"env":1}' > "$A/s/env/app.json"
printf -- '---\nname: s1\ndescription: a skill\n---\nbody\n' > "$A/c/packs/skills/s1/SKILL.md"
ln -s /etc/hostname "$A/c/packs/skills/s1/link.md"
echo '# a note' > "$A/home/.qargi/memory/projects/app/roles/build/note.md"

# ---- export ------------------------------------------------------------------------------------------------------------------------
X=$T/x; mkdir -p "$X"
SA "$DA" lead migrate-check --project app >/dev/null 2>&1              # the setup files of qargi, before the snapshot
SA "$DA" lead state export --out "$X/warm" --project app >/dev/null 2>&1; rm -rf "$X/warm"
before=$(snapshot "$A/s" "$A/c" "$A/home" -- "$R")
run SA "$DA" lead state export --out "$X/b1" --project app; rc=$?
[ "$rc" = 0 ] && ok "export: exit 0" || no "export: rc=$rc $(out)"
grep -q "^wrote the lead state of app to $X/b1" "$T/o" && ok "export: says where it wrote the bundle" || no "export: $(out)"
[ "$(snapshot "$A/s" "$A/c" "$A/home" -- "$R")" = "$before" ] && ok "export: read only (state, configuration, memory and refs unchanged)" || no "export changed state: $(diff <(echo "$before") <(snapshot "$A/s" "$A/c" "$A/home" -- "$R") | head)"
M=$X/b1/manifest.json
$JK validate qargi-lead-state "$M" 2>"$T/v" && ok "export: manifest.json is a valid document of the kind qargi-lead-state" || no "manifest not valid: $(cat "$T/v")"
[ "$(jq -r '[.schema, .kind, .format, .project] | @tsv' "$M")" = "$(printf '1\tqargi-lead-state\tqargi.lead-state/1\tapp')" ] && ok "export: schema, kind, format and project" || no "manifest head: $(jq -c '[.schema,.kind,.format,.project]' "$M")"
[ "$(jq -r .root_commit "$M")" = "$(git -C "$R" rev-list --max-parents=0 master)" ] && ok "export: the root commit of the project" || no "root commit: $(jq -r .root_commit "$M")"
[ "$(jq -r .source.lead "$M")" = alice ] && [ "$(jq -r .source.instance "$M")" = "$(jq -r .id "$A/s/marshal/instance.json")" ] && ok "export: the source lead id and instance id, as facts" || no "source: $(jq -c .source "$M")"
for p in config/projects/app.json config/packs/skills/s1/SKILL.md records/features/app-f1.json records/history/app.jsonl records/release/app-1.0.0.cut.json \
         records/finish-intent/app-release-1.0.0.json records/check-records/check-record-1/aa/bb/0001.pass.json memory/projects/app/roles/build/note.md handoff.json handoff.md repo.bundle; do
  { [ -f "$X/b1/$p" ] && jq -e --arg p "$p" '.files | map(.path) | index($p) != null' "$M" >/dev/null; } && ok "export: $p in the bundle and the manifest" || no "export: $p missing: $(jq -c '[.files[].path]' "$M")"
done
[ "$(jq -r '[.files[] | select(.path == "config/projects/app.json") | .class, .root, .rel] | @tsv' "$M")" = "$(printf 'answers\tQARGI_HOME\tconfig/projects/app.json')" ] && ok "export: an entry names its class, root and rel" || no "answers entry: $(jq -c '.files[0]' "$M")"
bad=$(cd "$X/b1" && find . -type f | grep -E 'credentials|instance\.json|plans/|grants/|audit\.log|/handoff/|/env/|\.lock$|link\.md')
[ -z "$bad" ] && ok "export: nothing of the never-copied list (instance id, keys, tokens, plans, grants, audit log, handoff stamp, env state), no lock and no link" || no "never-copied files in the bundle: $bad"
grep -rqF -e 'PRIVATE KEY' -e 'TOKEN' "$X/b1" && no "a key or token is in the bundle" || ok "export: no key or token content anywhere in the bundle"
jq -e '[.not_copied[].what] | (map(test("instance id")) | any) and (map(test("credentials")) | any) and (map(test("audit log")) | any)' "$M" >/dev/null && ok "export: not_copied says what is never copied" || no "not_copied: $(jq -c .not_copied "$M")"
jq -e '.left_out | map(.what) | index("config/packs/skills/s1/link.md") != null' "$M" >/dev/null && ok "export: a link is left out and named" || no "left_out: $(jq -c .left_out "$M")"
[ "$(jq -r '.audit | "\(.sha256) \(.bytes)"' "$M")" = "$(sha256sum < "$A/s/audit.log" | cut -d' ' -f1) $(wc -c < "$A/s/audit.log")" ] && ok "export: the audit log as its sha256 and length only" || no "audit: $(jq -c .audit "$M")"
[ "$(jq -r '.repo.path' "$X/b1/config/projects/app.json")" = '${REPO}' ] && ok "export: the answers name the repository as \${REPO}" || no "answers: $(cat "$X/b1/config/projects/app.json")"
leak=$(grep -lF -e "$T" -e "$HOME" "$M" "$X/b1/handoff.json" "$X/b1/handoff.md" "$X/b1/config/projects/app.json")
[ -z "$leak" ] && ok "export: no absolute path of the machine in the manifest, the handoff note or the answers" || no "a path of the machine in: $leak: $(grep -hF "$T" $leak | head -3)"
host=$(hostname 2>/dev/null || cat /proc/sys/kernel/hostname)
[ "${#host}" -ge 3 ] && grep -qw -F -e "$host" "$M" "$X/b1/handoff.json" "$X/b1/handoff.md" && no "the host name is in the bundle" || ok "export: no host name in the manifest or the handoff note"
grep -q '^host: (not in the bundle)' "$X/b1/handoff.md" && grep -q '^repository: \${REPO}$' "$X/b1/handoff.md" && ok "export: the handoff note states the repository against its root and no host" || no "handoff.md: $(sed -n '/== where/,/== features/p' "$X/b1/handoff.md")"
$JK validate qargi-handoff "$X/b1/handoff.json" 2>"$T/v" && ok "export: handoff.json is a valid qargi-handoff document" || no "handoff.json: $(cat "$T/v")"
refs=$(jq -r '.refs[] | "\(.ref) \(.bundled)"' "$M" | sort | tr '\n' ' ')
[ "$refs" = "refs/heads/agent/a1 true refs/heads/feature/f1 true refs/heads/feature/f2 false " ] && ok "export: the refs the remote does not have (bundled, or a local name at a commit the origin holds)" || no "refs: $refs"
for f in $(jq -r '.files[].path' "$M"); do
  [ "$(sha256sum < "$X/b1/$f" | cut -d' ' -f1)" = "$(jq -r --arg p "$f" '.files[] | select(.path == $p) | .sha256' "$M")" ] || { no "export: the sha256 of $f differs from the manifest"; break; }
done && ok "export: every file has the sha256 the manifest says"
[ "$(stat -c %a "$M")" = 600 ] && [ "$(stat -c %a "$X/b1")" = 700 ] && ok "export: files mode 600 in a directory of mode 700" || no "modes: $(stat -c '%a %n' "$M" "$X/b1")"
jq -e '[.steps[] | .name] == ["repo","answers","library","marshal","records","release","checks","memory","handoff"] and ([.steps[] | .done] | any | not)' "$M" >/dev/null && ok "export: the steps of an import in order, none done" || no "steps: $(jq -c .steps "$M")"
# repeatable: a second export gives the same files (but the note, which says when it was made)
run SA "$DA" lead state export --out "$X/b2" --project app --json; rc=$?
[ "$rc" = 0 ] && $JK validate qargi-lead-state "$T/o" 2>/dev/null && ok "export --json: prints the manifest, a valid document" || no "export --json: rc=$rc $(head -c 300 "$T/e")"
cmp -s "$T/o" "$X/b2/manifest.json" && ok "export --json: what it prints is manifest.json" || no "export --json differs from manifest.json"
[ "$(jq -c '[.files[] | select(.class != "handoff")], .refs, .audit' "$M")" = "$(jq -c '[.files[] | select(.class != "handoff")], .refs, .audit' "$X/b2/manifest.json")" ] && ok "export: repeatable (the same files, refs and audit digest)" || no "a second export differs"

# the refusals of export: nothing is written
mkdir -p "$X/full"; echo x > "$X/full/f"
run SA "$DA" lead state export --out "$X/full" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-out-invalid ] && grep -q 'not-empty' "$T/e" && [ "$(ls "$X/full")" = f ] && ok "export: a directory that is not empty is refused (lead-state-out-invalid), nothing written" || no "not empty: rc=$rc $(out)"
run SA "$DA" lead state export --out "$R/bundle" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-out-invalid ] && grep -q 'inside-repository' "$T/e" && [ ! -e "$R/bundle" ] && ok "export: a directory inside a repository is refused" || no "inside repo: rc=$rc $(out)"
run SA "$DA" lead state export --out "$A/s/bundle" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-out-invalid ] && grep -q 'inside-qargi' "$T/e" && [ ! -e "$A/s/bundle" ] && ok "export: a directory inside the qargi directories is refused" || no "inside qargi: rc=$rc $(out)"
cp "$A/c/projects/app.json" "$T/answers.keep"
jq '.notes_dir = "/opt/elsewhere/notes"' "$T/answers.keep" > "$A/c/projects/app.json"
run SA "$DA" lead state export --out "$X/unport" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-unportable ] && grep -q 'notes_dir' "$T/e" && [ ! -e "$X/unport" ] && ok "export: an answer naming a path outside the three roots is refused (lead-state-unportable), no directory made" || no "unportable: rc=$rc $(out)"
cp "$T/answers.keep" "$A/c/projects/app.json"
mkdir -p "$T/runlike/sub"; : > "$T/runlike/ability"; : > "$T/runlike/refs.before"
( cd "$T/runlike/sub" && SA "$DA" lead state export --out "$X/member" --project app >"$T/o" 2>"$T/e" ); rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-member-run ] && [ ! -e "$X/member" ] && ok "export: refused in a member run (lead-state-member-run)" || no "member run: rc=$rc $(out)"
run SA "$DA" lead state; [ $? = 2 ] && ok "lead state without export or import: usage, exit 2" || no "lead state: $(out)"
run SA "$DA" lead state import; [ $? = 2 ] && ok "lead state import without DIR: usage, exit 2" || no "import without DIR: $(out)"

# ---- import into a second seat ------------------------------------------------------------------------------------------------------
B=$T/b; mkdir -p "$B/home" "$B/c" "$B/s" "$B/work"
R2=$B/app; git clone -q "$ORIGIN" "$R2"; git -C "$R2" branch develop origin/develop >/dev/null 2>&1
SB() { env HOME="$B/home" QARGI_CONF="$B/c" QARGI_STATE="$B/s" "$@"; }
cd "$B/work" || exit 1
cfg2=$(git -C "$R2" config --list --local)
run SB "$DA" lead state import "$X/b1" --repo "$R2"; rc=$?
[ "$rc" = 0 ] && ok "import: exit 0" || no "import: rc=$rc $(out)"
for s in repo answers library marshal records release checks memory; do
  grep -q "^step $s: " "$T/o" || { no "import: no line for the step $s: $(cat "$T/o")"; break; }
done && ok "import: one line for each step"
grep -q '^What this session now believes' "$T/o" && grep -q "^next: read $X/b1/handoff.md" "$T/o" && ok "import: ends with what the new session believes and the qargi-session check" || no "report: $(cat "$T/o")"
[ "$(jq -r .repo.path "$B/c/projects/app.json")" = "$R2" ] && ok "import: the answers name the new clone" || no "answers: $(cat "$B/c/projects/app.json" 2>&1)"
cmp -s "$A/s/features/app-f1.json" "$B/s/features/app-f1.json" && cmp -s "$A/s/history/app.jsonl" "$B/s/history/app.jsonl" && cmp -s "$A/s/release/app-1.0.0.cut.json" "$B/s/release/app-1.0.0.cut.json" \
  && cmp -s "$A/c/packs/skills/s1/SKILL.md" "$B/c/packs/skills/s1/SKILL.md" && cmp -s "$A/home/.qargi/memory/projects/app/roles/build/note.md" "$B/home/.qargi/memory/projects/app/roles/build/note.md" \
  && ok "import: records, history, cut record, pack library and memory byte for byte at their places" || no "import: a file differs or is missing: $(find "$B" -path "$R2" -prune -o -type f -print | head -30)"
for r in feature/f1 agent/a1 feature/f2; do
  [ "$(git -C "$R2" rev-parse "refs/heads/$r")" = "$(git -C "$R" rev-parse "refs/heads/$r")" ] || { no "import: refs/heads/$r is not at the exported commit"; break; }
done && ok "import: the refs made at the exported commits (bundled and not bundled)"
[ -z "$(git -C "$R2" for-each-ref refs/qargi-import/)" ] && ok "import: no ref of its fetch namespace is left" || no "fetch namespace left: $(git -C "$R2" for-each-ref refs/qargi-import/)"
[ "$(git -C "$R2" config --list --local)" = "$cfg2" ] && [ -z "$(find "$R2/.git/hooks" -type f ! -name '*.sample')" ] \
  && ok "import: nothing taken into the clone's configuration or hooks" || no "config changed: $(git -C "$R2" config --list --local)"
[ ! -e "$B/s/marshal/instance.json" ] && [ ! -e "$B/s/credentials" ] && [ ! -e "$B/c/credentials" ] && [ ! -e "$B/s/audit.log" ] && [ ! -e "$B/s/plans/abc.json" ] && ok "import: no instance id, credential, audit log or plan in the new seat" || no "never-copied in the new seat: $(ls -R "$B/s" "$B/c" | head -30)"
rec=$(ls "$B/s/lead-state/"import-*.json 2>/dev/null | head -1)
[ -n "$rec" ] && $JK validate qargi-lead-state "$rec" 2>/dev/null && jq -e '([.steps[].done] | all) and .import.finished != null and .import.bundle == $d' --arg d "$(sha256sum < "$M" | cut -d' ' -f1)" "$rec" >/dev/null \
  && ok "import: its record (the manifest with every step done, the bundle's digest) is a valid document" || no "import record: $(cat "$rec" 2>&1 | head -c 400)"
# a second run redoes nothing
b2=$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")
run SB "$DA" lead state import "$X/b1" --repo "$R2"; rc=$?
[ "$rc" = 0 ] && [ "$(grep -c 'done earlier' "$T/o")" = 9 ] && ok "import again: every step done earlier, exit 0" || no "import again: rc=$rc $(out)"
[ "$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")" = "$b2" ] && ok "import again: nothing changed" || no "import again changed: $(diff <(echo "$b2") <(snapshot "$B/s" "$B/c" "$B/home" -- "$R2") | head)"
# interrupted after the release step: the record says so; a done step is not redone (a ref removed since stays removed), the rest is done
jq '(.steps[] | select(.name == "checks" or .name == "memory" or .name == "handoff")) |= (.done = false | .at = null) | .import.finished = null' "$rec" > "$T/rec" && cp "$T/rec" "$rec"
rm -f "$B/home/.qargi/memory/projects/app/roles/build/note.md" "$B/s/history/app.jsonl"
git -C "$R2" update-ref -d refs/heads/feature/f2
run SB "$DA" lead state import "$X/b1" --repo "$R2" --json; rc=$?
[ "$rc" = 0 ] && grep -q '^resuming the import' "$T/e" && grep -q '^step repo: done earlier' "$T/e" && grep -q '^step memory: 1 written' "$T/e" && ok "import resumed: continues after the last done step" || no "resume: rc=$rc $(out)"
[ -f "$B/home/.qargi/memory/projects/app/roles/build/note.md" ] && [ -f "$B/s/history/app.jsonl" ] && ok "import resumed: the steps not done wrote their files" || no "resume: files missing"
git -C "$R2" rev-parse -q --verify refs/heads/feature/f2 >/dev/null && no "import resumed: the done repo step was run again" || ok "import resumed: a done step is not redone"
$JK validate qargi-lead-state "$T/o" 2>/dev/null && jq -e '[.steps[].done] | all' "$T/o" >/dev/null && ok "import --json: prints its record, every step done" || no "import --json: $(head -c 300 "$T/o")"

# ---- the refusals of import: verified before anything is written -----------------------------------------------------------------------
fresh_seat() { # NAME: a new seat with a clone of the origin; sets S_ and R_
  S_=$T/$1; R_=$S_/app; mkdir -p "$S_/home" "$S_/c" "$S_/s"; git clone -q "$ORIGIN" "$R_"
}
SX() { env HOME="$S_/home" QARGI_CONF="$S_/c" QARGI_STATE="$S_/s" "$@"; }
nothing_written() { { [ ! -e "$S_/s/lead-state" ] || [ -z "$(ls "$S_/s/lead-state")" ]; } && [ -z "$(git -C "$R_" for-each-ref refs/heads/feature/ refs/heads/agent/)" ]; }
copy_bundle() { rm -rf "$T/cb"; cp -a "$X/b1" "$T/cb"; }
fresh_seat c1; mkdir -p "$S_/c/projects"; echo '{"schema":1,"project":"app"}' > "$S_/c/projects/app.json"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-conflict ] && grep -qF "$S_/c/projects/app.json" "$T/e" && nothing_written && ok "import: a different file there is refused, naming its path (lead-state-conflict); no ref and no record made" || no "conflict: rc=$rc $(out)"
fresh_seat c2; git -C "$R_" branch feature/f1 origin/develop; commit_on "$R_" feature/f1 other.txt
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-conflict ] && grep -q 'refs/heads/feature/f1' "$T/e" && [ ! -e "$S_/c/projects/app.json" ] && ok "import: a ref that moved elsewhere is refused (lead-state-conflict), nothing written" || no "ref conflict: rc=$rc $(out)"
fresh_seat c3; copy_bundle; echo tampered >> "$T/cb/records/features/app-f1.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-digest-mismatch ] && nothing_written && [ ! -e "$S_/c/projects/app.json" ] && ok "import: a changed file is refused (lead-state-digest-mismatch), nothing written" || no "digest: rc=$rc $(out)"
copy_bundle; echo extra > "$T/cb/records/extra.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q 'unlisted' "$T/e" && nothing_written && ok "import: a file the manifest does not list is refused" || no "unlisted: rc=$rc $(out)"
copy_bundle; rm "$T/cb/records/history/app.jsonl"; ln -s "$A/s/history/app.jsonl" "$T/cb/records/history/app.jsonl"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q '(link)' "$T/e" && nothing_written && ok "import: a link in the bundle is refused" || no "link: rc=$rc $(out)"
copy_bundle; mkdir -p "$T/cb/records/credentials"; cp "$T/cb/records/history/app.jsonl" "$T/cb/records/credentials/x"
jq '.files += [{path: "records/credentials/x", sha256: .files[0].sha256, bytes: 0, class: "records", root: "QARGI_HOME", rel: "state/credentials/x"}]' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q 'outside-class' "$T/e" && nothing_written && ok "import: a place outside its class (the credentials directory) is refused" || no "outside class: rc=$rc $(out)"
copy_bundle; jq '.files[0].rel = "../../etc/x"' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a path that leaves its root is refused by the kind (lead-state-manifest-invalid)" || no "dotdot: rc=$rc $(out)"
copy_bundle; echo '{"schema":1,"kind":"qargi-other"}' > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a manifest of another kind is refused" || no "kind: rc=$rc $(out)"
copy_bundle; git -C "$R" bundle create -q "$T/other.bundle" refs/heads/master 2>/dev/null; cp "$T/other.bundle" "$T/cb/repo.bundle"
jq --arg s "$(sha256sum < "$T/other.bundle" | cut -d' ' -f1)" --argjson n "$(wc -c < "$T/other.bundle")" '(.files[] | select(.path == "repo.bundle")) |= (.sha256 = $s | .bytes = $n)' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-bundle-invalid ] && [ -z "$(git -C "$R_" for-each-ref refs/heads/feature/ refs/heads/agent/ refs/qargi-import/)" ] && ok "import: a repo.bundle whose heads differ from the manifest is refused (lead-state-bundle-invalid), no ref made" || no "bundle heads: rc=$rc $(out)"
git init -q -b master "$T/unrelated"; echo z > "$T/unrelated/z"; git -C "$T/unrelated" add -A; git -C "$T/unrelated" commit -q -m z
run SX "$DA" lead state import "$X/b1" --repo "$T/unrelated"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-project-mismatch ] && grep -q 'root-commit' "$T/e" && ok "import: a repository without the project's root commit is refused (lead-state-project-mismatch)" || no "root commit: rc=$rc $(out)"
( cd "$T/runlike/sub" && SX "$DA" lead state import "$X/b1" --repo "$R_" >"$T/o" 2>"$T/e" ); rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-member-run ] && ok "import: refused in a member run" || no "import member run: rc=$rc $(out)"

# ---- migrate-check ----------------------------------------------------------------------------------------------------------------------
cd "$A/work" || exit 1
run SA "$DA" lead migrate-check --project app; rc=$?
[ "$rc" = 0 ] && grep -q '^nothing would be lost' "$T/o" && ok "migrate-check: exit 0 with nothing to lose" || no "migrate-check clean: rc=$rc $(out)"
run SA "$DA" lead migrate-check --project app --json; rc=$?
[ "$rc" = 0 ] && jq -e '.ok == true and .lost == [] and .project == "app"' "$T/o" >/dev/null && ok "migrate-check --json: ok and nothing lost" || no "migrate-check --json: rc=$rc $(out)"
echo '{"schema":2,"state":"prepared"}' > "$A/s/finish-intent/app-release-1.1.0.json"
mkdir -p "$A/s/busy" "$A/s/conflicts/app-feature-f1"; echo "$$" > "$A/s/busy/app.feature.f1.pid"
mkdir -p "$T/run1"; printf '{"run":"%s","slug":"s1","base":"feature/f1","ability":"build","class":"write","repo":"%s"}\n' "$T/run1" "$R" > "$A/s/local-runs.jsonl"
run SA "$DA" lead migrate-check --project app; rc=$?
[ "$rc" = 1 ] && ok "migrate-check: exit 1 while something would be lost" || no "migrate-check lost: rc=$rc $(out)"
grep -q 'a local run is prepared, not verified' "$T/o" && grep -q 'a merge is in conflict' "$T/o" && grep -q 'the whole suite is running' "$T/o" && grep -q 'the release 1.1.0 is prepared' "$T/o" \
  && ok "migrate-check: names the open run, the merge, the suite and the release prepared" || no "migrate-check lines: $(cat "$T/o")"
run SA "$DA" lead migrate-check --project app --json; rc=$?
[ "$rc" = 1 ] && [ "$(jq -r '[.lost[].kind] | sort | join(",")' "$T/o")" = "merge,release,run,suite" ] && ok "migrate-check --json: the kinds of what would be lost" || no "migrate-check --json lost: $(cat "$T/o")"
for st in signed push-attempted; do
  rm -rf "$A/s/busy" "$A/s/conflicts" "$A/s/local-runs.jsonl"; echo "{\"schema\":2,\"state\":\"$st\"}" > "$A/s/finish-intent/app-hotfix-1.0.1.json"; rm -f "$A/s/finish-intent/app-release-1.1.0.json"
  run SA "$DA" lead migrate-check --project app; rc=$?
  [ "$rc" = 1 ] && grep -q "the hotfix 1.0.1 is $st" "$T/o" && ok "migrate-check: a hotfix $st would be lost" || no "migrate-check $st: rc=$rc $(out)"
done

[ $fail = 0 ] && echo "all lead state tests passed" || echo "lead state tests FAILED"
exit $fail
