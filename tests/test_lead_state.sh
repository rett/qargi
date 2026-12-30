#!/usr/bin/env bash
# qargi lead state export|import and qargi lead move-check (lib/lead_state.py): the bundle qargi.lead-state/1 of the managed lead's
# design (section 10 (i) and the table (iii) of what moves). A project "app" with a bare origin, a clone with local branches the origin
# does not have, marshal records (signers, switch, accepted marks), release and history records, a pack library with an approval, a seal and
# an acceptance, a memory tier, and everything that must never be copied (the instance id, keys and tokens of both credentials directories,
# plans, grants, the audit log, the handoff stamp, the env state).
# What this covers:
#   export: the files of the manifest by class, the manifest valid against the kind qargi-lead-state, nothing of the never-copied list in the
#     bundle, no absolute path of the machine in the bundle's own files (the answers say ${REPO}), a command answer that names /dev/null
#     carried as it is and a literal ${REPO} in one carried literal, the seat marker, the push grant, a secret-named answer and a URL's user
#     information left out and named, the executable bit of a pack's file kept, the audit log as digest and length, the refs (bundled or not),
#     the remote asked with git ls-remote and the bundle's prerequisites recorded, read only, repeatable, --json, a secret in a memory note
#     refused (lead-state-secret, nothing written) while the plan tokens of a cut record and a finish intent are not (by their exact fields),
#     a remote that cannot be asked said, and its refusals (a directory that is not empty, inside
#     the repository or the qargi directories, a path answer an import would refuse, a root beside a literal placeholder, a member run);
#   import: a planned verb: the plan names every signer line, the switch, each link, each approval, seal and acceptance withheld and the answers
#     held; without --plan nothing is written; the token and the owner's words apply it, with an audit line naming the bundle's digest;
#     plan-missing and plan-stale; into a second seat every file at its place, the answers pointing at the verified clone, approvals, seals,
#     acceptances, signers, switch and accepted marks withheld, owner answers held, the cut and finish records archived where no release verb
#     reads them, the refs made; a crafted bundle per finding (a tool approval injected and withheld, a cut injected and archived, a seat marker
#     injected and held with repo.path replaced by the verified clone, an absolute tier path refused, another project's memory and a dot directory
#     refused, a project id another project holds or one that differs refused); a used seat (answers merged with the seat's values kept, links
#     merged, a differing pack file kept and recorded, the history extended in place); the refs a killed import left in its fetch namespace
#     removed; a branch unrelated to its remote-tracking ref refused; a repo.bundle over 64 MiB; the record of the import; a second run redoes
#     nothing; an interrupted import continues under a new plan; the refusals before any write; a newline, a carriage return, a C1 or bidi
#     control and a line separator of a bundle's text kept out of every line of the plan;
#     the push grant, a secret-named answer and a URL's user information dropped on import too, and every answer the guard keeps from a
#     member (the executed ones, review.scrub, roles.R.tools, runs.owned_refs, git.author, a profile's runtime) and every tier path the import
#     adds shown with its value, every other added key by name, with no cap (a fresh seat and a used one);
#     a path answer with a `..` component, or absolute outside QARGI_HOME/memory and the clone (a link out of the memory too), refused;
#     notes only into the tiers this seat's stored answers place (the project tier alone on a fresh seat), others left out and named;
#     the marshal's records (by the store's rules) and the history's lines (the kind qargi-history-entry) checked, what fails left out and
#     named; a record naming this seat's lead imported without its lead and lease; the gate's ledger whole or not at all (verified against
#     CHECK_RECORD_TRUST or the trust set of a base commit held before the fetch, never one the bundle brought; each log against its record's
#     log field; none into a seat with a ledger; an export leaves out and names a log no record names (a run still going or killed, an aborted
#     one) and the rest of the ledger comes in whole;
#     the audit of the ledger's chain made in memory (the plan of an import writes nothing), as the gate's audit finds it;
#     a ledger directory that holds locks only is no ledger (the locks are removed), and the line for one that holds more says what it holds;
#     the staging directory a killed import left removed);
#     the audit line written before the bundle is fetched (a fetch made to fail leaves it);
#     the temporary files a killed import left removed at the start; a file added to a pack this seat holds approved or sealed left out;
#     a pack name clash and an unreadable pack record refused with a code of the class (lead-state-library-refused);
#   move-check: exit 0 with nothing to lose, exit 1 naming an open run, a merge in conflict, a whole-suite run, a release prepared, an approved
#     cut with steps not done, uncommitted changes, a stash, a local tag, another ref, a stale remote-tracking ref, a remote that cannot be asked, a
#     memory tier and a ledger outside the qargi directories; what a bundle does not carry listed, a log no record names included;
#   the guard: a member is refused qargi lead state export|import and allowed qargi lead move-check.
# Run: tests/test_lead_state.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
JK="python3 -I $TOOL/lib/jsonkind.py"
WORDS="the owner: go"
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
imp() { # SEAT DIR [ARG...]: the plan of the import (in $T/plan), then the import with its token and the owner's words (output in $T/o and $T/e)
  local s=$1 d=$2 tk; shift 2
  "$s" "$DA" lead state import "$d" "$@" >"$T/plan" 2>"$T/e" || { cp "$T/plan" "$T/o"; return 1; }
  tk=$(tok < "$T/plan"); [ -n "$tk" ] || tk=$(jq -r '.token // empty' "$T/plan" 2>/dev/null)
  [ -n "$tk" ] || { cp "$T/plan" "$T/o"; echo "no plan token" >> "$T/e"; return 1; }
  "$s" "$DA" lead state import "$d" "$@" --plan "$tk" --approved "$WORDS" >"$T/o" 2>"$T/e"
}
rehash() { # DIR: the sha256 and length of every file of the manifest, and the steps' counts, made true again after a test crafted the bundle
  python3 -I - "$1" <<'EOF'
import hashlib, json, os, sys
d = sys.argv[1]
m = json.load(open(os.path.join(d, "manifest.json")))
for f in m["files"]:
    b = open(os.path.join(d, f["path"]), "rb").read()
    f["sha256"], f["bytes"] = hashlib.sha256(b).hexdigest(), len(b)
n = {}
for f in m["files"]:
    n[f["class"]] = n.get(f["class"], 0) + 1
for s in m["steps"]:
    s["files"] = len(m["refs"]) if s["name"] == "repo" else n.get(s["name"], 0)
open(os.path.join(d, "manifest.json"), "w").write(json.dumps(m, indent=1) + "\n")
EOF
}
commit_on() { # REPO BRANCH FILE: one commit on BRANCH (in a temporary worktree)
  local w; w=$(mktemp -d "$T/w.XXXXXX"); rmdir "$w"; git -C "$1" worktree add -q "$w" "$2"
  echo "$2 $3" > "$w/$3"; git -C "$w" add -A; git -C "$w" commit -q -m "$2 $3"; git -C "$1" worktree remove --force "$w"
}
prereqs() { sed -n '/^$/q;s/^-\([0-9a-f]\{40\}\).*/\1/p' "$1" | sort | tr '\n' ' '; }      # BUNDLE: the commits its header requires
PID=0123456789abcdef0123456789abcdef

# ---- the first seat: origin, clone, answers, records -------------------------------------------------------------------------------
ORIGIN=$T/origin.git; make_origin "$ORIGIN"
A=$T/a; mkdir -p "$A/home" "$A/c/projects" "$A/s" "$A/work"
R=$A/app; git clone -q "$ORIGIN" "$R"; git -C "$R" branch develop origin/develop >/dev/null 2>&1
jq -n --arg p "$R" --arg id "$PID" '{schema:1, project:"app", id:$id, methodology:"gitflow", repo:{url:"https://github.com/acme/app", path:$p, long_lived:["master","develop"]},
  models:{provider:{local:"claude-code",cloud:"claude-platform"}}, test_command:"true"}' > "$A/c/projects/app.json"
git -C "$R" branch feature/f1 develop; commit_on "$R" feature/f1 a.txt
git -C "$R" branch agent/a1 feature/f1; commit_on "$R" agent/a1 b.txt
git -C "$R" branch feature/f2 develop                 # a local name at a commit the origin holds: no bundle needed for it
SA() { env HOME="$A/home" QARGI_CONF="$A/c" QARGI_STATE="$A/s" QARGI_LEAD=alice "$@"; }
cd "$A/work" || exit 1
SA "$DA" marshal claim f1 --project app --as alice --goal "ship the thing" >"$T/o" 2>&1 || no "setup: claim f1: $(tail -2 "$T/o")"
[ -f "$A/s/features/app-f1.json" ] && [ -f "$A/s/marshal/instance.json" ] && ok "setup: the marshal record and the instance id exist" || no "setup: no record or instance: $(ls -R "$A/s" | head -20)"
mkdir -p "$A/s/history" "$A/s/release" "$A/s/finish-intent" "$A/s/credentials" "$A/c/credentials" "$A/s/plans" "$A/s/grants" "$A/s/handoff" "$A/s/env" \
  "$A/c/packs/skills/s1" "$A/c/packs/providers/p1" "$A/c/packs/media/m1" "$A/home/.qargi/memory/projects/app/roles/build" "$A/s/check-records/check-record-1/aa/bb" "$A/s/marshal"
hist() { # ID VERB: one line of a history, an entry of the kind qargi-history-entry of the project app
  jq -nc --arg id "$1" --arg v "$2" '{schema: 1, kind: "qargi-history-entry", entry_kind: "suite", id: $id, project: "app", time: "2026-12-01T10:00:00Z", verb: $v, result: "pass"}'
}
H1=$(hist 00000000000000a1 "feature verify")
echo "$H1" > "$A/s/history/app.jsonl"
mkdir -p "$A/s/history/signoff"; jq -n '{project: "app", verdict: "revise", base_sha: ("a" * 40), run: "qargi.kkkkkk"}' > "$A/s/history/signoff/app-f1.qargi.kkkkkk.kept.json"
echo '{"token":"cafe00000000","approval":{"words":"the owner: cut it"},"steps":["sign","tag"],"done":{"sign":"x","tag":"y"}}' > "$A/s/release/app-1.0.0.cut.json"
echo '{"schema":2,"state":"completed"}' > "$A/s/finish-intent/app-release-1.0.0.json"
echo '{}' > "$A/c/projects/app-release.json"  # a stray answers file cannot claim app's finish intent
echo 'lock' > "$A/s/finish-intent/app-release-1.0.0.json.lock"
echo '{"pass":true}' > "$A/s/check-records/check-record-1/aa/bb/0001.pass.json"
echo 'PRIVATE KEY' > "$A/s/credentials/grantee_lead_ed25519"
echo 'TOKEN' > "$A/c/credentials/lead.token"
echo '{"plan":1}' > "$A/s/plans/abc.json"
echo '{"grant":1}' > "$A/s/grants/g.json"
echo 'line one' > "$A/s/audit.log"
echo '{"epoch":1}' > "$A/s/handoff/app.json"
echo '{"env":1}' > "$A/s/env/app.json"
echo '[]' > "$A/s/ref-journal.jsonl"
printf -- '---\nname: s1\ndescription: a skill\n---\nbody\n' > "$A/c/packs/skills/s1/SKILL.md"
printf '#!/bin/sh\necho s1\n' > "$A/c/packs/skills/s1/run.sh"; chmod 755 "$A/c/packs/skills/s1/run.sh"
jq -n '{name:"s1", sha256:"1111111111111111111111111111111111111111111111111111111111111111", origin:{url:"https://example.net/s1", ref:"main"}}' > "$A/c/packs/skills/s1/.pack.json"
jq -n '{name:"p1", sealed:true, sha256:"2222222222222222222222222222222222222222222222222222222222222222", approved:"the owner: seal p1", executables:{}}' > "$A/c/packs/providers/p1/.pack.json"
jq -n '{user:{s9:{sha256:"3333333333333333333333333333333333333333333333333333333333333333", resource:"skill", provider:"claude-code"}}, projects:{}}' > "$A/c/packs/accepted.json"
jq -n '{links:[{scope:"project", pack:"s1", project:"app"}]}' > "$A/c/packs/links.json"
echo 'medium' > "$A/c/packs/media/m1/medium.json"
ln -s /etc/hostname "$A/c/packs/skills/s1/link.md"
echo 'alice ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOnlytestkeyonlyfortheleadstatetest0000000 lead' > "$A/s/marshal/app.signers"
jq -n '{remote:"origin", integrity:"signed"}' > "$A/s/marshal/app.enabled"
# the ledger of qargi gate: one passing run of feature/f1 under the none profile, signed with the conformance suite's key; its trust set
# ($T/trust) is the one an importing seat names with CHECK_RECORD_TRUST
CRD=$TOOL/tests/conformance/check-record
mkdir -p "$T/trust" "$T/gkeys" "$T/gprof" "$T/gpriv"
cp "$CRD/keys/k-good" "$CRD/keys/k-good.pub" "$T/gkeys/" && chmod 600 "$T/gkeys/k-good"
read -r gtyp gkey gcomment < "$CRD/keys/k-good.pub"
printf '%s namespaces="check-record/1" %s %s\n' "$gcomment" "$gtyp" "$gkey" > "$T/trust/allowed_signers"
printf 'none %s\ndefault %s\n' "$(python3 -I "$CRD/profile.py" builtin none)" "$(python3 -I "$CRD/profile.py" builtin default)" > "$T/trust/sandbox_profiles"
printf 'none\n' > "$T/trust/envs"; printf 'a true\n' > "$T/gpass"
SA "$DA" gate run --repo "$R" --ledger "$A/s/check-records" --private-root "$T/gpriv" --key "$T/gkeys/k-good" --profiles "$T/gprof" --trust "$T/trust" \
  --commit "$(git -C "$R" rev-parse feature/f1)" --checks "$T/gpass" --sandbox none >"$T/o" 2>&1 || no "setup: gate run: $(tail -3 "$T/o")"
LEDGER_REC=$(cd "$A/s" && find check-records/check-record-1 -path '*/none/0001.pass.json')
[ -n "$LEDGER_REC" ] && [ -f "$A/s/$LEDGER_REC.sig" ] && [ -f "$A/s/check-records/check-record-1/HEAD" ] && ok "setup: a signed ledger of qargi gate" || no "setup: no ledger: $(find "$A/s/check-records")"
echo partial > "$A/s/check-records/check-record-1/.HEAD.tmp"; mkdir -p "$A/s/$(dirname "$LEDGER_REC")/.cache"; echo x > "$A/s/$(dirname "$LEDGER_REC")/.cache/x"
echo '{"r":1}' > "$A/s/marshal/app.remote"
jq -n '{"refs/qargi/x":"aaaa"}' > "$A/s/features/.accepted-r2-app.json"
echo '# a note' > "$A/home/.qargi/memory/projects/app/roles/build/note.md"
echo 'hidden' > "$A/home/.qargi/memory/projects/app/roles/build/.cache"
# the answers of a seated lead with a push grant, a secret-named answer, a URL with user information, a command naming /dev/null, a literal
# placeholder in a command, and an owner answer
jq '.marshal = {seat:{mode:"managed", assignment_dir:"/x/seat/assign", projection_dir:"/x/seat/proj"}}
  | .lead = {push:{key:"/x/seat/push_key"}} | .api = {auth_token:"abc123"} | .upstream = {url:"https://bob:pw@example.net/up/app"}
  | .test_command = "make -C /dev/null check" | .lint_command = "echo ${REPO} is literal" | .owner = {name:"o1"} | .push_request = {mailbox:"/their/mail", project:"theirs", role:"lead"}' "$A/c/projects/app.json" > "$T/ans" && cp "$T/ans" "$A/c/projects/app.json"

# ---- export ------------------------------------------------------------------------------------------------------------------------
X=$T/x; mkdir -p "$X"
SA "$DA" lead move-check --project app >/dev/null 2>&1              # the setup files of qargi, before the snapshot
SA "$DA" lead state export --out "$X/warm" --project app >/dev/null 2>&1; rm -rf "$X/warm"
before=$(snapshot "$A/s" "$A/c" "$A/home" -- "$R")
run SA "$DA" lead state export --out "$X/b1" --project app; rc=$?
[ "$rc" = 0 ] && ok "export: exit 0 (a seated lead with a push grant exports)" || no "export: rc=$rc $(out)"
grep -q "^wrote the lead state of app to $X/b1" "$T/o" && ok "export: says where it wrote the bundle" || no "export: $(out)"
[ "$(snapshot "$A/s" "$A/c" "$A/home" -- "$R")" = "$before" ] && ok "export: read only (state, configuration, memory and refs unchanged)" || no "export changed state: $(diff <(echo "$before") <(snapshot "$A/s" "$A/c" "$A/home" -- "$R") | head)"
M=$X/b1/manifest.json
for p in release/app-1.0.0.cut.json finish-intent/app-release-1.0.0.json; do
  cmp -s "$A/s/$p" "$X/b1/records/$p" && jq -e --arg p "records/$p" 'any(.files[]; .path == $p)' "$M" >/dev/null \
    && ok "export: app keeps $p despite a stray app-release.json" || no "export: missing or changed $p with a stray app-release.json"
done
$JK validate qargi-lead-state "$M" 2>"$T/v" && ok "export: manifest.json is a valid document of the kind qargi-lead-state" || no "manifest not valid: $(cat "$T/v")"
[ "$(jq -r '[.schema, .kind, .format, .project] | @tsv' "$M")" = "$(printf '1\tqargi-lead-state\tqargi.lead-state/1\tapp')" ] && ok "export: schema, kind, format and project" || no "manifest head: $(jq -c '[.schema,.kind,.format,.project]' "$M")"
[ "$(jq -r .root_commit "$M")" = "$(git -C "$R" rev-list --max-parents=0 master)" ] && ok "export: the root commit of the project" || no "root commit: $(jq -r .root_commit "$M")"
[ "$(jq -r .source.lead "$M")" = alice ] && [ "$(jq -r .source.instance "$M")" = "$(jq -r .id "$A/s/marshal/instance.json")" ] && ok "export: the source lead id and instance id, as facts" || no "source: $(jq -c .source "$M")"
for p in config/projects/app.json config/packs/skills/s1/SKILL.md config/packs/skills/s1/.pack.json config/packs/providers/p1/.pack.json config/packs/accepted.json \
         config/packs/links.json records/marshal/app.signers records/marshal/app.enabled records/features/.accepted-r2-app.json records/features/app-f1.json \
         records/history/app.jsonl \
         records/check-records/check-record-1/aa/bb/0001.pass.json memory/projects/app/roles/build/note.md handoff.json handoff.md repo.bundle; do
  { [ -f "$X/b1/$p" ] && jq -e --arg p "$p" '.files | map(.path) | index($p) != null' "$M" >/dev/null; } && ok "export: $p in the bundle and the manifest" || no "export: $p missing: $(jq -c '[.files[].path]' "$M")"
done
[ "$(jq -r '[.files[] | select(.path == "config/projects/app.json") | .class, .root, .rel] | @tsv' "$M")" = "$(printf 'answers\tQARGI_HOME\tconfig/projects/app.json')" ] && ok "export: an entry names its class, root and rel" || no "answers entry: $(jq -c '.files[0]' "$M")"
bad=$(cd "$X/b1" && find . -type f | grep -E 'credentials|instance\.json|plans/|grants/|audit\.log|/handoff/|/env/|\.lock$|link\.md|media/|\.cache$|app\.remote|ref-journal')
[ -z "$bad" ] && ok "export: nothing of the never-copied list, no lock, link, medium, dot file, fetch stamp or ref journal" || no "never-copied files in the bundle: $bad"
[ -f "$A/s/$(dirname "$LEDGER_REC")/lock" ] && [ -f "$A/s/check-records/check-record-1/append.lock" ] \
  && [ "$(jq '[.files[].path | select(startswith("records/check-records/")) | select(test("/lock$|/append[.]lock$|/[.]"))] | length' "$M")" = 0 ] \
  && [ -f "$X/b1/records/$LEDGER_REC" ] && [ -f "$X/b1/records/check-records/check-record-1/HEAD" ] \
  && ok "export: the ledger without the lock of a key directory, append.lock and its dot files" || no "ledger locks: $(jq -c '[.files[].path | select(startswith("records/check-records/"))]' "$M")"
grep -rqF -e 'PRIVATE KEY' -e 'TOKEN' -e 'abc123' -e 'bob:pw' -e push_key "$X/b1" && no "a key, token, secret answer or URL user information is in the bundle" || ok "export: no key, token, secret-named answer, push grant or URL user information anywhere in the bundle"
jq -e '[.not_copied[].what] | (map(test("instance id")) | any) and (map(test("credentials")) | any) and (map(test("audit log")) | any)' "$M" >/dev/null && ok "export: not_copied says what is never copied" || no "not_copied: $(jq -c .not_copied "$M")"
lo() { jq -e --arg w "$1" '.left_out | map(.what) | map(test($w)) | any' "$M" >/dev/null; }
lo '^config/packs/skills/s1/link\.md$' && ok "export: a link is left out and named" || no "left_out link: $(jq -c .left_out "$M")"
lo 'marshal\.seat' && lo 'lead\.push' && lo '/api/auth_token' && lo 'user information of the URL /upstream/url' \
  && ok "export: the seat marker, the push grant, a secret-named answer and a URL's user information left out and named" || no "left_out answers: $(jq -c .left_out "$M")"
lo '^config/packs/media/m1$' && lo 'state/ref-journal\.jsonl' && lo 'state/marshal/app\.remote' && lo 'roles/build/\.cache$' \
  && ok "export: a medium, the ref journal, the fetch stamp and a memory dot file left out and named" || no "left_out state: $(jq -c .left_out "$M")"
jq -e '.left_out | map(select(.what == "state/history/signoff/app-f1.qargi.kkkkkk.kept.json" and (.why | test("verdict revise")))) | length == 1' "$M" >/dev/null \
  && ok "export: a review kept beside the history is left out and named, with its verdict" || no "left_out kept review: $(jq -c .left_out "$M")"
lo 'paths, host and user names in the records' && ok "export: says the records may name paths, the host and the user (they are copied as facts)" || no "no records disclosure: $(jq -c .left_out "$M")"
[ "$(jq -r '.audit | "\(.sha256) \(.bytes)"' "$M")" = "$(sha256sum < "$A/s/audit.log" | cut -d' ' -f1) $(wc -c < "$A/s/audit.log")" ] && ok "export: the audit log as its sha256 and length only" || no "audit: $(jq -c .audit "$M")"
BA=$X/b1/config/projects/app.json
[ "$(jq -r '.repo.path' "$BA")" = '${REPO}' ] && ok "export: the answers name the repository as \${REPO}" || no "answers: $(cat "$BA")"
[ "$(jq -r '.test_command' "$BA")" = 'make -C /dev/null check' ] && [ "$(jq -r '.lint_command' "$BA")" = 'echo ${REPO} is literal' ] \
  && ok "export: a command answer naming /dev/null and one with a literal \${REPO} carried as they are" || no "commands: $(jq -c '[.test_command, .lint_command]' "$BA")"
jq -e '((.marshal // {}) | has("seat") | not) and ((.lead // {}) | has("push") | not) and ((.api // {}) | has("auth_token") | not) and .upstream.url == "https://example.net/up/app"' "$BA" >/dev/null \
  && ok "export: the answers hold no seat marker, push grant or secret, and the URL without user information" || no "answers: $(cat "$BA")"
[ "$(jq -c '[.placeholders[] | select(.path == "config/projects/app.json") | .pointer]' "$M")" = '["/repo/path"]' ] && ok "export: the placeholders it wrote are listed (the literal one is not)" || no "placeholders: $(jq -c .placeholders "$M")"
leak=$(grep -lF -e "$T" -e "$HOME" "$M" "$X/b1/handoff.json" "$X/b1/handoff.md" "$BA")
[ -z "$leak" ] && ok "export: no absolute path of the machine in the manifest, the handoff note or the answers" || no "a path of the machine in: $leak"
host=$(hostname 2>/dev/null || cat /proc/sys/kernel/hostname)
[ "${#host}" -ge 3 ] && grep -qw -F -e "$host" "$M" "$X/b1/handoff.json" "$X/b1/handoff.md" && no "the host name is in the bundle" || ok "export: no host name in the manifest or the handoff note"
grep -q '^host: (not in the bundle)' "$X/b1/handoff.md" && grep -q '^repository: \${REPO}$' "$X/b1/handoff.md" && ok "export: the handoff note states the repository against its root and no host" || no "handoff.md: $(sed -n '/== where/,/== features/p' "$X/b1/handoff.md")"
$JK validate qargi-handoff "$X/b1/handoff.json" 2>"$T/v" && ok "export: handoff.json is a valid qargi-handoff document" || no "handoff.json: $(cat "$T/v")"
refs=$(jq -r '.refs[] | "\(.ref) \(.bundled)"' "$M" | sort | tr '\n' ' ')
[ "$refs" = "refs/heads/agent/a1 true refs/heads/feature/f1 true refs/heads/feature/f2 false " ] && ok "export: the refs the remote does not have (bundled, or a local name at a commit the origin holds)" || no "refs: $refs"
[ "$(jq -r '.remote | "\(.name) \(.verified)"' "$M")" = "origin true" ] && [ -n "$(prereqs "$X/b1/repo.bundle")" ] \
  && [ "$(jq -r '.remote.prerequisites[]' "$M" | sort | tr '\n' ' ')" = "$(prereqs "$X/b1/repo.bundle")" ] \
  && ok "export: the remote asked (git ls-remote) and the bundle's prerequisites recorded" || no "remote: $(jq -c .remote "$M") / $(prereqs "$X/b1/repo.bundle")"
for p in $(jq -r '.remote.prerequisites[]' "$M"); do
  git -C "$ORIGIN" cat-file -e "$p^{commit}" 2>/dev/null || { no "export: the prerequisite $p is not on the remote"; break; }
done && ok "export: every prerequisite is a commit the remote holds"
[ "$(jq -r '.files[] | select(.path == "config/packs/skills/s1/run.sh") | .mode' "$M")" = 0700 ] && [ "$(jq -r '.files[] | select(.path == "config/packs/skills/s1/SKILL.md") | .mode' "$M")" = 0600 ] \
  && ok "export: a pack's executable file is marked mode 0700, the others 0600" || no "modes: $(jq -c '[.files[] | select(.class == "library") | [.path, .mode]]' "$M")"
for f in $(jq -r '.files[].path' "$M"); do
  [ "$(sha256sum < "$X/b1/$f" | cut -d' ' -f1)" = "$(jq -r --arg p "$f" '.files[] | select(.path == $p) | .sha256' "$M")" ] || { no "export: the sha256 of $f differs from the manifest"; break; }
done && ok "export: every file has the sha256 the manifest says"
[ "$(stat -c %a "$M")" = 600 ] && [ "$(stat -c %a "$X/b1")" = 700 ] && ok "export: files mode 600 in a directory of mode 700" || no "modes: $(stat -c '%a %n' "$M" "$X/b1")"
jq -e '[.steps[] | .name] == ["repo","answers","library","marshal","records","release","checks","memory","handoff"] and ([.steps[] | .done] | any | not)
       and ([.steps[] | .rule] == ["fast-forward","merge","merge","withhold","create","archive","extend","create","report"])' "$M" >/dev/null \
  && ok "export: the steps of an import in order with their rules, none done" || no "steps: $(jq -c .steps "$M")"
# repeatable: a second export gives the same files (but the note, which says when it was made)
run SA "$DA" lead state export --out "$X/b2" --project app --json; rc=$?
[ "$rc" = 0 ] && $JK validate qargi-lead-state "$T/o" 2>/dev/null && ok "export --json: prints the manifest, a valid document" || no "export --json: rc=$rc $(head -c 300 "$T/e")"
cmp -s "$T/o" "$X/b2/manifest.json" && ok "export --json: what it prints is manifest.json" || no "export --json differs from manifest.json"
[ "$(jq -c '[.files[] | select(.class != "handoff")], .refs, .audit' "$M")" = "$(jq -c '[.files[] | select(.class != "handoff")], .refs, .audit' "$X/b2/manifest.json")" ] && ok "export: repeatable (the same files, refs and audit digest)" || no "a second export differs"

# the refusals of export: nothing is written
run SA "$DA" lead state export --out "$X/bad-name" --project app-web; rc=$?
[ "$rc" = 2 ] && grep -qF 'not a project name: app-web' "$T/e" && [ ! -e "$X/bad-name" ] \
  && ok "export: a hyphen in the project name is refused" || no "export app-web: rc=$rc $(out)"
run SA "$DA" lead state export --out "$X/bad-name" --project $'app\n'; rc=$?
[ "$rc" = 2 ] && grep -qF 'which project?' "$T/e" && [ ! -e "$X/bad-name" ] \
  && ok "export: a project name with a trailing newline is refused" || no "export newline: rc=$rc $(out)"
mkdir -p "$X/full"; echo x > "$X/full/f"
run SA "$DA" lead state export --out "$X/full" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-out-invalid ] && grep -q 'not-empty' "$T/e" && [ "$(ls "$X/full")" = f ] && ok "export: a directory that is not empty is refused (lead-state-out-invalid), nothing written" || no "not empty: rc=$rc $(out)"
run SA "$DA" lead state export --out "$R/bundle" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-out-invalid ] && grep -q 'inside-repository' "$T/e" && [ ! -e "$R/bundle" ] && ok "export: a directory inside a repository is refused" || no "inside repo: rc=$rc $(out)"
run SA "$DA" lead state export --out "$A/s/bundle" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-out-invalid ] && grep -q 'inside-qargi' "$T/e" && [ ! -e "$A/s/bundle" ] && ok "export: a directory inside the qargi directories is refused" || no "inside qargi: rc=$rc $(out)"
cp "$A/c/projects/app.json" "$T/answers.keep"
jq '.backlog = {file: "/opt/elsewhere/backlog.md"}' "$T/answers.keep" > "$A/c/projects/app.json"
run SA "$DA" lead state export --out "$X/unport" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-unportable ] && grep -q 'backlog/file' "$T/e" && [ ! -e "$X/unport" ] && ok "export: a path answer outside the three roots is refused (lead-state-unportable), no directory made" || no "unportable: rc=$rc $(out)"
# the import's rule for a path answer (path_answer_ok) applies to the export: what an import would refuse is never written into a bundle
unport() { # JQ-FILTER WHAT POINTER: the answers changed by the filter ($s the seat, $r its clone) are refused by the export
  jq --arg s "$A" --arg r "$R" "$1" "$T/answers.keep" > "$A/c/projects/app.json"
  run SA "$DA" lead state export --out "$X/unport" --project app; rc=$?
  [ "$rc" = 1 ] && [ "$(code_of)" = lead-state-unportable ] && grep -qF "$3" "$T/e" && [ ! -e "$X/unport" ] \
    && ok "export: $2 is refused (lead-state-unportable), as an import would" || no "export $2: rc=$rc $(out)"
}
unport '.backlog = {archive: "notes/../../x.md"}' "a relative path answer with a .. component" 'backlog/archive'
unport '.memory = {tiers: {repo: {path: ($r + "/notes")}}}' "an absolute repo tier path" 'memory/tiers/repo/path'
unport '.memory = {tiers: {shared: {path: ($s + "/s/notes")}}}' "a tier path in the state directory" 'memory/tiers/shared/path'
unport '.backlog = {file: ($s + "/c/backlog.md")}' "a backlog file in the configuration directory" 'backlog/file'
jq --arg s "$A" '.memory = {tiers: {project: {path: ($s + "/home/.qargi/memory/projects/app")}}}' "$T/answers.keep" > "$A/c/projects/app.json"
run SA "$DA" lead state export --out "$X/port" --project app; rc=$?
[ "$rc" = 0 ] && [ "$(jq -r .memory.tiers.project.path "$X/port/config/projects/app.json")" = '${QARGI_HOME}/memory/projects/app' ] \
  && ok "export: a tier path below QARGI_HOME/memory travels with its placeholder" || no "export tier path: rc=$rc $(out | tail -3)"
rm -rf "$X/port"
jq --arg r "$R" '.notes = ("see " + $r + "/NOTES and ${REPO}")' "$T/answers.keep" > "$A/c/projects/app.json"
run SA "$DA" lead state export --out "$X/unport" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-unportable ] && [ ! -e "$X/unport" ] && ok "export: an answer with both a root and a literal placeholder is refused (an import could not tell them apart)" || no "literal beside root: rc=$rc $(out)"
cp "$T/answers.keep" "$A/c/projects/app.json"
# a secret in a memory note: the export's secret scan refuses it, nothing written
KEYDIR=$(mktemp -d "$T/k.XXXXXX")
ssh-keygen -q -t ed25519 -N '' -C test -f "$KEYDIR/k" </dev/null && cp "$KEYDIR/k" "$A/home/.qargi/memory/projects/app/roles/build/key-note.md"
run SA "$DA" lead state export --out "$X/secret" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-secret ] && grep -q 'finding' "$T/e" && [ ! -e "$X/secret" ] && ! grep -q 'OPENSSH PRIVATE KEY-----.' "$T/o" "$T/e" \
  && ok "export: a secret in a memory note is refused (lead-state-secret), nothing written, the secret not printed" || no "secret: rc=$rc $(out | tail -5) $(ls -R "$X/secret" 2>&1 | head -5)"
rm -f "$A/home/.qargi/memory/projects/app/roles/build/key-note.md"
# N3: the plan tokens of the release records (a cut's token, start_token and each step's own_plan, a finish intent's ctx.prep_token) are no
# finding of the export's secret scan, by their exact field alone, and travel byte for byte; the same value in another field is still a finding
N3H=0123456789abcdef; N3T=""; for i in 3 15 9 12 2 10 7 11 14 4 1 13; do N3T+=${N3H:i:1}; done    # a plan token the scanner reads as a key
N3C=$A/s/release/app-1.1.5.cut.json; N3I=$A/s/finish-intent/app-release-1.1.5.json
jq -n --arg t "$N3T" '{schema:1, project:"app", version:"1.1.5", kind:"release", token:$t, at:"2026-12-01T10:00:00Z", date:"2026-12-01", keep:false,
  base_sha:"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", start_token:$t, steps:["start","finish","push"], approval:{words:"the owner: cut 1.1.5", at:"2026-12-01T10:00:00Z"},
  lead:{id:"alice"}, done:{start:{at:"2026-12-01T10:01:00Z", via:"start", seq:1}, push:{at:"2026-12-01T10:05:00Z", via:"push", seq:2, own_plan:$t}}}' > "$N3C"
jq -n --arg t "$N3T" '{schema:2, state:"completed", ctx:{branch:"release/1.1.5", prep_token:$t}, done:[]}' > "$N3I"
run SA "$DA" lead state export --out "$X/tokens" --project app; rc=$?
[ "$rc" = 0 ] && cmp -s "$N3C" "$X/tokens/records/release/app-1.1.5.cut.json" && cmp -s "$N3I" "$X/tokens/records/finish-intent/app-release-1.1.5.json" \
  && [ "$(jq -r '.files[] | select(.path == "records/release/app-1.1.5.cut.json") | .sha256' "$X/tokens/manifest.json")" = "$(sha256sum < "$N3C" | cut -d' ' -f1)" ] \
  && ok "export (N3): the plan tokens of a cut record and a finish intent are no finding of the secret scan; the records travel byte for byte" \
  || no "N3 tokens: rc=$rc $(out | tail -5)"
jq --arg t "$N3T" '.approval.token = $t' "$N3C" > "$T/n3" && cp "$T/n3" "$N3C"
run SA "$DA" lead state export --out "$X/tokens2" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-secret ] && [ ! -e "$X/tokens2" ] \
  && ok "export (N3): the same value in a field that holds no plan token is a finding (lead-state-secret), nothing written" || no "N3 other field: rc=$rc $(out | tail -5)"
# L1: a record no JSON layout writes back byte for byte is scanned unmasked: a key given twice, whose first value a parse drops, hides nothing
printf '{"token":"%s","token":"%s"}\n' "$N3T" "$N3T" > "$N3C"
run SA "$DA" lead state export --out "$X/tokens3" --project app; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-secret ] && [ ! -e "$X/tokens3" ] \
  && ok "export (L1): a cut record with a key given twice is scanned unmasked (lead-state-secret), nothing written" || no "L1 duplicate key: rc=$rc $(out | tail -5)"
jq -c . "$N3C" > "$T/n3" && cp "$T/n3" "$N3C"
run SA "$DA" lead state export --out "$X/tokens3" --project app; rc=$?
[ "$rc" = 0 ] && cmp -s "$N3C" "$X/tokens3/records/release/app-1.1.5.cut.json" \
  && ok "export (L1): the same token in jq's compact layout is masked and travels byte for byte" || no "L1 compact: rc=$rc $(out | tail -5)"
rm -rf "$N3C" "$N3I" "$X/tokens" "$X/tokens3"
mkdir -p "$T/runlike/sub"; : > "$T/runlike/ability"; : > "$T/runlike/refs.before"
( cd "$T/runlike/sub" && SA "$DA" lead state export --out "$X/member" --project app >"$T/o" 2>"$T/e" ); rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-member-run ] && [ ! -e "$X/member" ] && ok "export: refused in a member run (lead-state-member-run)" || no "member run: rc=$rc $(out)"
run SA "$DA" lead state; [ $? = 2 ] && ok "lead state without export or import: usage, exit 2" || no "lead state: $(out)"
run SA "$DA" lead state import; [ $? = 2 ] && ok "lead state import without DIR: usage, exit 2" || no "import without DIR: $(out)"
run SA "$DA" lead state export --out "$X/never" --project app --plan abc; [ $? = 2 ] && [ ! -e "$X/never" ] && ok "export with --plan: usage, exit 2" || no "export --plan: $(out)"

# ---- import into a second seat: the plan, then the owner's words -------------------------------------------------------------------
B=$T/b; mkdir -p "$B/home" "$B/c" "$B/s" "$B/work"
R2=$B/app; git clone -q "$ORIGIN" "$R2"; git -C "$R2" branch develop origin/develop >/dev/null 2>&1
SB() { env HOME="$B/home" QARGI_CONF="$B/c" QARGI_STATE="$B/s" "$@"; }
cd "$B/work" || exit 1
cfg2=$(git -C "$R2" config --list --local)
git -C "$R2" update-ref refs/qargi-import/deadbeef/heads/left "$(git -C "$R2" rev-parse master)"    # what a killed import left
SB "$DA" lead state import "$T/none" >/dev/null 2>&1                     # the setup files of qargi, before the snapshot
b0=$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")
run SB "$DA" lead state import "$X/b1" --repo "$R2"; rc=$?
TK=$(tok < "$T/o")
[ "$rc" = 0 ] && [ -n "$TK" ] && ok "import without --plan: prints the plan and its token, exit 0" || no "import plan: rc=$rc $(out)"
[ "$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")" = "$b0" ] && ok "import without --plan: nothing written (no file, no ref)" || no "the plan wrote: $(diff <(echo "$b0") <(snapshot "$B/s" "$B/c" "$B/home" -- "$R2") | head)"
cp "$T/o" "$T/plan1"; P=$T/plan1
grep -qF "bundle sha256:$(sha256sum < "$M" | cut -d' ' -f1)" "$P" && ok "import plan: names the bundle's digest" || no "plan digest: $(head -3 "$P")"
grep -qF "signer withheld: alice ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOnlytestkeyonlyfortheleadstatetest0000000 lead (trust it here: qargi marshal signers add --project app" "$P" \
  && ok "import plan: every signer line shown, withheld, with the owner verb that trusts it" || no "plan signers: $(grep -n signer "$P")"
grep -qF "switch withheld: remote origin, integrity signed (make it here: qargi marshal enable --project app --remote origin --integrity signed)" "$P" && ok "import plan: the switch shown, withheld, with the owner verb" || no "plan switch: $(grep -n switch "$P")"
grep -q "accepted marks withheld: 1" "$P" && ok "import plan: the accepted marks withheld" || no "plan marks: $(grep -n marks "$P")"
grep -qF "link to add: s1 at scope project project app" "$P" && ok "import plan: each link to add shown" || no "plan links: $(grep -n link "$P")"
grep -qF "approval withheld: config/packs/skills/s1/.pack.json (approve it here: qargi skill seal s1)" "$P" && grep -qF "seal withheld: config/packs/providers/p1/.pack.json (seal it here: qargi provider seal p1)" "$P" \
  && grep -qF "acceptances withheld: 1 of config/packs/accepted.json" "$P" && ok "import plan: each approval, seal and acceptance withheld is shown" || no "plan library: $(sed -n '/step library/,/step marshal/p' "$P")"
grep -qF "held: push_request (where the push requests of this seat go" "$P" && ok "import plan: push_request held" || no "plan push_request: $(sed -n '/step answers/,/step library/p' "$P")"
grep -qF "held: owner (an owner answer" "$P" && ok "import plan: the owner answer held" || no "plan held: $(sed -n '/step answers/,/step library/p' "$P")"
grep -q "archived as facts in $B/s/lead-state/imported/" "$P" && ok "import plan: the release records archived where no release verb reads them" || no "plan release: $(sed -n '/step release/,/step checks/p' "$P")"
grep -q "^  create refs/heads/agent/a1 " "$P" && grep -q "^  create refs/heads/feature/f2 " "$P" && ok "import plan: the refs it makes" || no "plan refs: $(sed -n '/step repo/,/step answers/p' "$P")"
tail -1 "$P" | grep -qF -- "--plan $TK --approved" && ok "import plan: the last line says how to apply it" || no "plan last line: $(tail -1 "$P")"
run SB "$DA" lead state import "$X/b1" --repo "$R2" --json; rc=$?
cp "$T/o" "$T/planjson"
[ "$rc" = 0 ] && jq -e --arg t "$TK" '.verb == "lead state import" and .token == $t and .exit == 0 and (.plan | test("signer withheld")) and (.apply | test("--json --plan " + $t + " --approved"))' "$T/o" >/dev/null \
  && ok "import --json without --plan: the plan object of every gated verb (verb, plan, token, apply)" || no "import --json plan: rc=$rc $(head -c 300 "$T/o") $(head -3 "$T/e")"
# the owner's words and the token, or nothing
run SB "$DA" lead state import "$X/b1" --repo "$R2" --plan "$TK"; rc=$?
[ "$rc" = 1 ] && grep -q 'needs --approved' "$T/e" && [ "$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")" = "$b0" ] && ok "import --plan without --approved: refused, nothing written" || no "no approved: rc=$rc $(out)"
run SB "$DA" lead state import "$X/b1" --repo "$R2" --approved "$WORDS"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = plan-missing ] && [ ! -e "$B/s/audit.log" ] && [ ! -e "$B/c/projects/app.json" ] && ok "import --approved without --plan: plan-missing, nothing written" || no "plan-missing: rc=$rc $(out)"
run SB "$DA" lead state import "$X/b1" --repo "$R2" --plan 000000000000 --approved "$WORDS"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = plan-stale ] && [ ! -e "$B/s/audit.log" ] && [ ! -e "$B/c/projects/app.json" ] && ok "import with another token: plan-stale, nothing written" || no "plan-stale: rc=$rc $(out)"
run SB "$DA" lead state import "$X/b1" --repo "$R2" --plan "$TK" --approved "$WORDS"; rc=$?
[ "$rc" = 0 ] && ok "import with the token and the owner's words: exit 0" || no "import: rc=$rc $(out)"
for s in repo answers library marshal records release checks memory; do
  grep -q "^step $s: " "$T/o" || { no "import: no line for the step $s: $(cat "$T/o")"; break; }
done && ok "import: one line for each step"
grep -q '^What this session now believes' "$T/o" && grep -q "^next: read $X/b1/handoff.md" "$T/o" && ok "import: ends with what the new session believes and the qargi-session check" || no "report: $(cat "$T/o")"
grep -q '^  withheld: state/marshal/app.signers' "$T/o" && ok "import: the report names what was withheld" || no "report withheld: $(cat "$T/o")"
al=$(tail -1 "$B/s/audit.log" 2>/dev/null)
[ "$(jq -r .verb <<<"$al")" = lead-state-import ] && [ "$(jq -r .approved <<<"$al")" = "$WORDS" ] && jq -r .detail <<<"$al" | grep -qF "bundle=sha256:$(sha256sum < "$M" | cut -d' ' -f1) plan=$TK" \
  && ok "import: an audit line with the owner's words, the bundle's digest and the plan token" || no "audit: $al"
BB=$B/c/projects/app.json
[ "$(jq -r .repo.path "$BB")" = "$R2" ] && ok "import: the answers name the new clone" || no "answers: $(cat "$BB" 2>&1)"
[ "$(jq -r .lint_command "$BB")" = 'echo ${REPO} is literal' ] && [ "$(jq -r .test_command "$BB")" = 'make -C /dev/null check' ] && ok "import: a literal \${REPO} in a command stays literal; the command naming /dev/null as it was" || no "commands: $(jq -c '[.test_command,.lint_command]' "$BB")"
jq -e '(has("owner") or has("push_request") | not) and ((.marshal // {}) | has("seat") | not)' "$BB" >/dev/null && [ "$(jq -r .id "$BB")" = "$PID" ] \
  && ok "import: the owner answer, push_request and the seat marker are not taken; the project id is" || no "answers held: $(cat "$BB")"
cmp -s "$A/s/features/app-f1.json" "$B/s/features/app-f1.json" && cmp -s "$A/s/history/app.jsonl" "$B/s/history/app.jsonl" \
  && cmp -s "$A/c/packs/skills/s1/SKILL.md" "$B/c/packs/skills/s1/SKILL.md" && cmp -s "$A/home/.qargi/memory/projects/app/roles/build/note.md" "$B/home/.qargi/memory/projects/app/roles/build/note.md" \
  && ok "import: records, history, pack files and memory byte for byte at their places" || no "import: a file differs or is missing: $(find "$B" -path "$R2" -prune -o -type f -print | head -30)"
[ "$(stat -c %a "$B/c/packs/skills/s1/run.sh")" = 700 ] && [ "$(stat -c %a "$B/c/packs/skills/s1/SKILL.md")" = 600 ] && ok "import: a pack's executable file keeps its executable bit" || no "exec bit: $(stat -c '%a %n' "$B/c/packs/skills/s1/"*)"
jq -e 'has("sha256") | not' "$B/c/packs/skills/s1/.pack.json" >/dev/null && [ "$(jq -r .origin.restored "$B/c/packs/skills/s1/.pack.json")" = true ] \
  && ok "import: the skill's approval withheld (no sha256) and its origin marked restored" || no "pack record: $(cat "$B/c/packs/skills/s1/.pack.json")"
jq -e '.sealed == false and (has("sha256") | not) and (has("approved") | not)' "$B/c/packs/providers/p1/.pack.json" >/dev/null && ok "import: the provider pack comes in unsealed" || no "provider: $(cat "$B/c/packs/providers/p1/.pack.json")"
[ "$(jq -c '.user' "$B/c/packs/accepted.json")" = '{}' ] && ok "import: the acceptance withheld" || no "accepted: $(cat "$B/c/packs/accepted.json")"
[ "$(jq -c '.links' "$B/c/packs/links.json")" = '[{"scope":"project","pack":"s1","project":"app"}]' ] && ok "import: the link made (it was in the plan)" || no "links: $(cat "$B/c/packs/links.json")"
[ ! -e "$B/s/marshal/app.signers" ] && [ ! -e "$B/s/marshal/app.enabled" ] && [ ! -e "$B/s/features/.accepted-r2-app.json" ] && ok "import: the signers, the switch and the accepted marks not written" || no "marshal written: $(ls -a "$B/s/marshal" "$B/s/features")"
[ ! -e "$B/s/check-records" ] && grep -qF "  left out: state/check-records/check-record-1/ (the whole ledger of qargi gate, " "$P" && grep -qF "no trust set to verify it against" "$P" \
  && ! grep -qF "left out: state/$LEDGER_REC" "$P" && grep -qF '  record f1 (lead alice, status active): write' "$P" \
  && ok "import: a ledger with no trust set here left out whole, in one line of the plan; each marshal record named in the plan" \
  || no "ledger without trust: $(sed -n '/step records/,/step memory/p' "$P")"
ARC=$(echo "$B/s/lead-state/imported/"*)
[ ! -e "$B/s/release/app-1.0.0.cut.json" ] && [ ! -e "$B/s/finish-intent/app-release-1.0.0.json" ] \
  && cmp -s "$A/s/release/app-1.0.0.cut.json" "$ARC/release/app-1.0.0.cut.json" && cmp -s "$A/s/finish-intent/app-release-1.0.0.json" "$ARC/finish-intent/app-release-1.0.0.json" \
  && ok "import: the cut record and the finish intent archived, not where a release verb reads them" || no "release records: $(find "$B/s" -name '*1.0.0*')"
for r in feature/f1 agent/a1 feature/f2; do
  [ "$(git -C "$R2" rev-parse "refs/heads/$r")" = "$(git -C "$R" rev-parse "refs/heads/$r")" ] || { no "import: refs/heads/$r is not at the exported commit"; break; }
done && ok "import: the refs made at the exported commits (bundled and not bundled)"
[ -z "$(git -C "$R2" for-each-ref refs/qargi-import/)" ] && ok "import: no ref of its fetch namespace is left, the one a killed import left removed too" || no "fetch namespace left: $(git -C "$R2" for-each-ref refs/qargi-import/)"
[ "$(git -C "$R2" config --list --local)" = "$cfg2" ] && [ -z "$(find "$R2/.git/hooks" -type f ! -name '*.sample')" ] \
  && ok "import: nothing taken into the clone's configuration or hooks" || no "config changed: $(git -C "$R2" config --list --local)"
[ ! -e "$B/s/marshal/instance.json" ] && [ ! -e "$B/s/credentials" ] && [ ! -e "$B/c/credentials" ] && [ ! -e "$B/s/plans/abc.json" ] && [ ! -e "$B/c/packs/media" ] \
  && ok "import: no instance id, credential, plan or medium in the new seat" || no "never-copied in the new seat: $(ls -R "$B/s" "$B/c" | head -30)"
rec=$(ls "$B/s/lead-state/"import-*.json 2>/dev/null | head -1)
[ -n "$rec" ] && $JK validate qargi-lead-state "$rec" 2>/dev/null && jq -e '([.steps[].done] | all) and .import.finished != null and .import.bundle == $d and (.import.plans | length) == 1 and .import.plans[0].token == $t
     and ([.import.withheld[].what] | index("state/marshal/app.signers") != null)' --arg d "$(sha256sum < "$M" | cut -d' ' -f1)" --arg t "$TK" "$rec" >/dev/null \
  && ok "import: its record (every step done, the bundle's digest, the plan, what was withheld) is a valid document" || no "import record: $(head -c 600 "$rec" 2>&1)"
# a second run redoes nothing
b2=$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")
run SB "$DA" lead state import "$X/b1" --repo "$R2"; rc=$?
[ "$rc" = 0 ] && grep -q '^the import of this bundle is done' "$T/o" && ok "import again: done, exit 0" || no "import again: rc=$rc $(out)"
[ "$(snapshot "$B/s" "$B/c" "$B/home" -- "$R2")" = "$b2" ] && ok "import again: nothing changed" || no "import again changed: $(diff <(echo "$b2") <(snapshot "$B/s" "$B/c" "$B/home" -- "$R2") | head)"
# interrupted after the release step: the record says so; a new plan (the old token is stale), a done step is not redone
jq '(.steps[] | select(.name == "checks" or .name == "memory" or .name == "handoff")) |= (.done = false | .at = null) | .import.finished = null' "$rec" > "$T/rec" && cp "$T/rec" "$rec"
rm -f "$B/home/.qargi/memory/projects/app/roles/build/note.md" "$B/s/history/app.jsonl"
git -C "$R2" update-ref -d refs/heads/feature/f2
# what a killed import left (N9): a temporary file next to a file of the plan and one of the import's record; a name of another form and a directory stay
LO=$B/home/.qargi/memory/projects/app/roles/build
echo partial > "$LO/note.md.qargi-import.4242"; echo partial > "$rec.4242.tmp"; echo mine > "$LO/note.md.qargi-import.x"; mkdir "$LO/note.md.qargi-import.77"
run SB "$DA" lead state import "$X/b1" --repo "$R2" --plan "$TK" --approved "$WORDS"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = plan-stale ] && [ ! -e "$B/s/history/app.jsonl" ] && ok "import resumed: the first plan's token is stale" || no "resume stale: rc=$rc $(out)"
imp SB "$X/b1" --repo "$R2" --json; rc=$?
jq -r .plan "$T/plan" 2>/dev/null | grep -q '^step repo: done earlier' && ok "import resumed: the plan says which steps are done" || no "resume plan: $(head -c 400 "$T/plan")"
[ "$rc" = 0 ] && grep -q '^resuming the import' "$T/e" && grep -q '^step repo: done earlier' "$T/e" && grep -q '^step memory: 1 written' "$T/e" && ok "import resumed: continues after the last done step" || no "resume: rc=$rc $(out)"
[ -f "$B/home/.qargi/memory/projects/app/roles/build/note.md" ] && [ -f "$B/s/history/app.jsonl" ] && ok "import resumed: the steps not done wrote their files" || no "resume: files missing"
[ ! -e "$LO/note.md.qargi-import.4242" ] && [ ! -e "$rec.4242.tmp" ] && [ -f "$LO/note.md.qargi-import.x" ] && [ -d "$LO/note.md.qargi-import.77" ] \
  && grep -qxF "removed what a killed import left: $LO/note.md.qargi-import.4242" "$T/e" && grep -qxF "removed what a killed import left: $rec.4242.tmp" "$T/e" \
  && ok "import resumed (N9): the temporary files a killed import left removed and named, a name of another form and a directory kept" \
  || no "N9 leftovers: $(ls -a "$LO" "$B/s/lead-state") $(grep removed "$T/e")"
git -C "$R2" rev-parse -q --verify refs/heads/feature/f2 >/dev/null && no "import resumed: the done repo step was run again" || ok "import resumed: a done step is not redone"
$JK validate qargi-lead-state "$T/o" 2>/dev/null && jq -e '([.steps[].done] | all) and (.import.plans | length) == 2' "$T/o" >/dev/null && ok "import --json: prints its record, every step done, both plans" || no "import --json: $(head -c 300 "$T/o")"

# ---- crafted bundles and used seats ------------------------------------------------------------------------------------------------
fresh_seat() { # NAME [ORIGIN]: a new seat with a clone of the origin; sets S_ and R_
  S_=$T/$1; R_=$S_/app; mkdir -p "$S_/home" "$S_/c" "$S_/s"; git clone -q "${2:-$ORIGIN}" "$R_"
}
SX() { env HOME="$S_/home" QARGI_CONF="$S_/c" QARGI_STATE="$S_/s" "$@"; }
nothing_written() { { [ ! -e "$S_/s/lead-state" ] || [ -z "$(ls "$S_/s/lead-state")" ]; } && [ -z "$(git -C "$R_" for-each-ref refs/heads/feature/ refs/heads/agent/)" ] && [ ! -e "$S_/s/audit.log" ]; }
# a refusal after the owner's approval: the audit line of the import is written first (N6), nothing else
nothing_but_audit() { { [ ! -e "$S_/s/lead-state" ] || [ -z "$(ls "$S_/s/lead-state")" ]; } && [ -z "$(git -C "$R_" for-each-ref refs/heads/feature/ refs/heads/agent/)" ] \
  && [ "$(tail -1 "$S_/s/audit.log" | jq -r .verb)" = lead-state-import ]; }
copy_bundle() { rm -rf "$T/cb"; cp -a "$X/b1" "$T/cb"; }
add_entry() { # PATH CLASS REL CONTENT: a file added to the copy $T/cb and listed in its manifest (rehash makes its digest true)
  mkdir -p "$(dirname "$T/cb/$1")"; printf '%s\n' "$4" > "$T/cb/$1"
  jq --arg p "$1" --arg c "$2" --arg r "$3" '.files += [{path: $p, sha256: "", bytes: 0, class: $c, root: "QARGI_HOME", rel: $r}]' "$T/cb/manifest.json" > "$T/m" && cp "$T/m" "$T/cb/manifest.json"
}
# H1: an approval injected into a tool record is withheld, shown in the plan
fresh_seat h1; copy_bundle
add_entry config/packs/tools/t1.pack.json library config/packs/tools/t1.pack.json '{"name":"t1","sha256":"4444444444444444444444444444444444444444444444444444444444444444"}'
add_entry config/packs/tools/t1.json library config/packs/tools/t1.json '{"command":"t1"}'
rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qF "approval withheld: config/packs/tools/t1.pack.json (approve it here: qargi tool seal t1)" "$T/plan" && jq -e 'has("sha256") | not' "$S_/c/packs/tools/t1.pack.json" >/dev/null \
  && ok "crafted (H1): an approval injected into a tool record is shown in the plan and withheld" || no "H1 crafted: rc=$rc $(out | tail -5)"
# H2: a cut record injected is archived, never in state/release
fresh_seat h2; copy_bundle
add_entry records/release/app-2.0.0.cut.json release state/release/app-2.0.0.cut.json '{"token":"beef00000000","approval":{"words":"the owner: cut 2.0.0"},"steps":["sign"],"done":{}}'
rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ ! -e "$S_/s/release/app-2.0.0.cut.json" ] && [ -f "$(echo "$S_/s/lead-state/imported/"*)/release/app-2.0.0.cut.json" ] \
  && ok "crafted (H2): a cut record with an approval is archived, no release verb reads it" || no "H2 crafted: rc=$rc $(out | tail -5) $(find "$S_/s" -name '*2.0.0*')"
# H3: a seat marker injected into the answers is held, repo.path is the verified clone
fresh_seat h3; copy_bundle
jq '.marshal = {seat:{mode:"managed", assignment_dir:"/x/a", projection_dir:"/x/p"}} | .repo.path = "/elsewhere/app"' "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qF "held: marshal.seat" "$T/plan" && jq -e '(.marshal // {}) | has("seat") | not' "$S_/c/projects/app.json" >/dev/null && [ "$(jq -r .repo.path "$S_/c/projects/app.json")" = "$R_" ] \
  && ok "crafted (H3): a seat marker in the answers is held, repo.path is the clone the refs go into" || no "H3 crafted: rc=$rc $(out | tail -5) $(cat "$S_/c/projects/app.json")"
# H3: an absolute path of a memory tier is refused before anything is written
fresh_seat h3b; copy_bundle
jq '.memory = {tiers: {project: {path: "/etc/qargi-notes"}}}' "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q 'answer-path' "$T/e" && nothing_written && ok "crafted (H3): a tier path outside the roots is refused (answer-path), nothing written" || no "H3 tier: rc=$rc $(out)"
# N4: a path answer of a bundle is stored only relative (to the repository) or absolute below QARGI_HOME/memory or the verified repository, never
# with a `..` component: anything else is refused before a write (answer-path)
n4() { # TAG JQ-FILTER WHAT: the bundle's answers changed by the filter ($s the new seat, $r its clone) are refused
  fresh_seat "n4$1"; copy_bundle; mkdir -p "$S_/home/.qargi/memory"; ln -s "$T" "$S_/home/.qargi/memory/out"
  jq --arg s "$S_" --arg r "$R_" "$2" "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"; rehash "$T/cb"
  run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
  [ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q 'answer-path' "$T/e" && nothing_written && [ ! -e "$S_/c/projects/app.json" ] \
    && ok "crafted (N4): $3 is refused (answer-path), nothing written" || no "N4 $3: rc=$rc $(out)"
}
n4 a '.backlog = {file: ($s + "/c/backlog.md")}' "an absolute backlog file in the configuration directory"
n4 b '.memory = {tiers: {shared: {path: ($s + "/s/notes")}}}' "an absolute tier path in the state directory"
n4 c '.backlog = {archive: "notes/../../../etc/x.md"}' "a relative path answer with a .. component"
n4 d '.memory = {tiers: {project: {path: ($s + "/home/.qargi/memory/../config")}}}' "an absolute tier path below the memory with a .. component"
n4 e '.memory = {tiers: {repo: {path: "qargi/../../x"}}}' "a repo tier path that leaves the repository"
n4 f '.memory = {tiers: {system: {path: ($s + "/home/.qargi/memory/out/x")}}}' "a tier path below the memory through a link that leaves it"
fresh_seat n4ok; copy_bundle
jq --arg s "$S_" --arg r "$R_" '.memory = {tiers: {project: {path: ($s + "/home/.qargi/memory/projects/app")}}} | .backlog = {file: ($r + "/BACKLOG.md")}' \
  "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"; rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && jq -e --arg s "$S_" --arg r "$R_" '.memory.tiers.project.path == ($s + "/home/.qargi/memory/projects/app") and .backlog.file == ($r + "/BACKLOG.md")' \
  "$S_/c/projects/app.json" >/dev/null && grep -qF "  path answer to add: backlog.file = \"$R_/BACKLOG.md\"" "$T/plan" \
  && ok "crafted (N4): a tier path below the memory and a backlog file in the repository are taken, each path shown with its value in the plan" || no "N4 allowed: rc=$rc $(grep "answer to" "$T/plan") $(cat "$S_/c/projects/app.json")"
# N2: the notes of a bundle go only into the memory tiers this seat's stored answers place (on a fresh seat the project tier alone), never where
# the bundle's answers point a tier; a note no tier of this seat holds is left out and named, and a target outside the project tier is named by path
fresh_seat n2; copy_bundle
add_entry memory/system/planted.md memory memory/system/planted.md 'planted'
add_entry memory/shared/team.md memory memory/shared/team.md 'a shared note'
rehash "$T/cb"; rm -rf "$T/cb-n2"; cp -a "$T/cb" "$T/cb-n2"
jq --arg s "$S_" '.memory = {tiers: {project: {path: ($s + "/home/.qargi/memory/system")}}}' "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ ! -e "$S_/home/.qargi/memory/system/planted.md" ] && [ ! -e "$S_/home/.qargi/memory/shared/team.md" ] && [ -f "$S_/home/.qargi/memory/projects/app/roles/build/note.md" ] \
  && grep -qF '  left out: memory/system/planted.md (no memory tier of this seat' "$T/plan" && grep -qF '  left out: memory/shared/team.md (no memory tier of this seat' "$T/plan" \
  && jq -e '[.import.left_out[].what] | (index("memory/shared/team.md") != null) and (index("memory/system/planted.md") != null)' "$S_/s/lead-state/"import-*.json >/dev/null \
  && grep -q '^  left out: memory/system/planted.md' "$T/o" \
  && ok "crafted (N2), fresh seat: notes only into the project tier; a tier the bundle's answers point elsewhere, and the shared tier, left out and named" \
  || no "N2 fresh: rc=$rc $(sed -n '/step memory/,/step handoff/p' "$T/plan") $(find "$S_/home" -type f)"
grep -qxF "  left out: 1 note(s) of the project tier, which the bundle's answers place at memory/system: a fresh seat takes notes only into its default project tier ($S_/home/.qargi/memory/projects/app), never where a bundle's answers point one; once these answers are stored, copy the notes by hand from $T/cb/memory/system" "$T/plan" \
  && [ "$(grep -c 'note(s) of the project tier' "$T/plan")" = 1 ] \
  && ok "crafted (L6), fresh seat: one summary line says the notes of a project tier the bundle places elsewhere are left out, and why" \
  || no "L6: $(sed -n '/step memory/,/step handoff/p' "$T/plan")"
fresh_seat n2u; mkdir -p "$S_/c/projects"
jq -n --arg r "$R_" --arg id "$PID" --arg sh "$S_/home/.qargi/memory/shared" '{schema:1, project:"app", id:$id, repo:{path:$r}, memory:{tiers:{shared:{path:$sh}}}}' > "$S_/c/projects/app.json"
imp SX "$T/cb-n2" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ "$(cat "$S_/home/.qargi/memory/shared/team.md" 2>/dev/null)" = 'a shared note' ] && [ ! -e "$S_/home/.qargi/memory/system/planted.md" ] \
  && grep -qxF "  outside the project tier (shared): $S_/home/.qargi/memory/shared/team.md: write" "$T/plan" && grep -qF '  left out: memory/system/planted.md' "$T/plan" \
  && ok "crafted (N2), used seat: a note of the shared tier its answers place written and named by path, the system tier they do not place left out" \
  || no "N2 used: rc=$rc $(sed -n '/step memory/,/step handoff/p' "$T/plan")"
# N5: the marshal's local records, the ledger's files and the history's lines are checked before they are written; what fails is left out and
# named, each record is named in the plan, and a record that names this seat's lead comes in without its lead and lease
LDIR=$(dirname "$LEDGER_REC")
fresh_seat n5ok; mkdir -p "$S_/s/check-records/check-record-1.qargi-import.4242/x"; echo partial > "$S_/s/check-records/check-record-1.qargi-import.4242/x/HEAD"
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && cmp -s "$A/s/$LEDGER_REC" "$S_/s/$LEDGER_REC" && cmp -s "$A/s/$LEDGER_REC.sig" "$S_/s/$LEDGER_REC.sig" && [ -f "$S_/s/$LDIR/0000.pending.json" ] \
  && [ -f "$S_/s/$LDIR/0000.log" ] && cmp -s "$A/s/check-records/check-record-1/HEAD" "$S_/s/check-records/check-record-1/HEAD" \
  && grep -qF '  ledger: 2 record(s) of 1 key director(ies) verified against CHECK_RECORD_TRUST, its chain and HEAD checked: the whole ledger comes in' "$T/plan" \
  && grep -qxF "  ledger record ${LEDGER_REC#check-records/check-record-1/}: write" "$T/plan" \
  && [ ! -e "$S_/s/check-records/check-record-1.qargi-import.4242" ] && grep -qxF "removed what a killed import left: $S_/s/check-records/check-record-1.qargi-import.4242" "$T/o" \
  && grep -qF '  left out: state/check-records/check-record-1/aa/bb/0001.pass.json (outside the layout of the ledger' "$T/plan" && [ ! -e "$S_/s/check-records/check-record-1/aa" ] \
  && ok "crafted (N5, M2): a ledger that verifies against the trust set comes in whole (records, signatures, log, HEAD), the staging directory a killed import left removed; a file outside its layout is left out" \
  || no "N5 ledger: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan") $(find "$S_/s/check-records" -type f)"
fresh_seat n5; copy_bundle
add_entry records/features/app-bogus.json records state/features/app-bogus.json '{"record":1,"status":"active"}'
add_entry "records/$LDIR/0002.pass.json" checks "state/$LDIR/0002.pass.json" "$(cat "$A/s/$LEDGER_REC")"
add_entry "records/$LDIR/0002.pass.json.sig" checks "state/$LDIR/0002.pass.json.sig" "$(cat "$A/s/$LEDGER_REC.sig")"
SIGNED=$(jq -cS -n --arg h "$(printf '1%.0s' {1..40})" '{schema: 1, kind: "qargi-history-entry", entry_kind: "review", id: "00000000000000d4", project: "app", time: "2026-01-02T03:04:05Z",
  run: "qargi.aaaaaa", slug: "signoff-f1", verdict: "accept", report_sha256: ("f" * 64), base: "feature/f1", base_sha: $h, role: "review", class: "read-only", profile: "advisor", runtime: "unknown", model: "unknown",
  vendor: null, tests_run: null, signoff: {head: $h, tree: $h, base: $h, ci_files: []}}')
printf '%s\n' "$H1" '{"verb":"feature verify"}' "$(hist 00000000000000b2 "feature verify" | jq -c '.project = "zed"')" "$(hist 00000000000000c3 "release verify")" "$SIGNED" \
  > "$T/cb/records/history/app.jsonl"
rehash "$T/cb"
CHECK_RECORD_TRUST=$T/trust QARGI_LEAD=alice imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && ok "crafted (N5): the import of a bundle with records, ledger files and history lines that do not check exits 0" || no "N5: rc=$rc $(out | tail -5)"
[ ! -e "$S_/s/features/app-bogus.json" ] && grep -qF '  left out: state/features/app-bogus.json (not a local record of the marshal' "$T/plan" \
  && grep -qF "  record f1 (lead alice, status active): write (it names this seat's lead alice: imported without its lead and lease" "$T/plan" \
  && jq -e '.lead == null and (has("renewed_at") | not) and .record == 2' "$S_/s/features/app-f1.json" >/dev/null \
  && ok "crafted (N5): a marshal record that is none by the store's rules left out and named; one naming this seat's lead comes in without its lead and lease" \
  || no "N5 records: $(sed -n '/step records/,/step release/p' "$T/plan") $(cat "$S_/s/features/app-f1.json" 2>&1)"
[ ! -e "$S_/s/check-records" ] \
  && grep -qF "  left out: state/check-records/check-record-1/ (the whole ledger of qargi gate, " "$T/plan" \
  && grep -qF "file(s): the record ${LDIR#check-records/check-record-1/}/0002.pass.json does not verify against CHECK_RECORD_TRUST: " "$T/plan" \
  && grep -qF 'a ledger comes in whole or not at all: run qargi lead move-check before the move' "$T/plan" && grep -qF 'docs/flow/gate.md' "$T/plan" \
  && ! grep -qF "left out: state/$LDIR/0002" "$T/plan" && ! grep -q 'ledger record' "$T/plan" \
  && jq -e '[.import.left_out[].what] | index("state/check-records/check-record-1/") != null' "$S_/s/lead-state/"import-*.json >/dev/null \
  && ok "crafted (N5, M2): a ledger record that does not verify leaves the whole ledger out (records, signatures, logs and HEAD), in one line that points at move-check and the gate's docs" \
  || no "N5 ledger forged: $(sed -n '/step checks/,/step memory/p' "$T/plan") $(find "$S_/s/check-records" 2>&1 | head)"
[ "$(cat "$S_/s/history/app.jsonl")" = "$(printf '%s\n' "$H1" "$(hist 00000000000000c3 "release verify")" "$(jq -cS 'del(.signoff)' <<<"$SIGNED")")" ] \
  && grep -qF '  left out: state/history/app.jsonl line 5: the mark of a sign-off (' "$T/plan" \
  && grep -qF '  left out: state/history/app.jsonl line 2 (not an entry of the kind qargi-history-entry' "$T/plan" \
  && grep -qF '  left out: state/history/app.jsonl line 3 (an entry of another project)' "$T/plan" \
  && jq -e '[.import.left_out[].what] | (index("state/history/app.jsonl line 2") != null) and (index("state/features/app-bogus.json") != null)' "$S_/s/lead-state/"import-*.json >/dev/null \
  && ok "crafted (N5): history lines that are no entry of the kind, or of another project, left out and named in the plan and the record; the mark of a sign-off is taken off its entry" \
  || no "N5 history: $(cat "$S_/s/history/app.jsonl") $(sed -n '/step checks/,/step memory/p' "$T/plan")"
# M2: a seat that holds a ledger of its own takes none of the bundle's: a ledger is one chain under its HEAD, and two are never merged
fresh_seat m2own; mkdir -p "$S_/s/check-records/check-record-1"; echo 'mine' > "$S_/s/check-records/check-record-1/HEAD"
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ "$(cat "$S_/s/check-records/check-record-1/HEAD")" = mine ] && [ ! -e "$S_/s/$LEDGER_REC" ] \
  && grep -qF "  left out: state/check-records/check-record-1/ (the whole ledger of qargi gate, " "$T/plan" && grep -qF "file(s): this seat holds a ledger of its own" "$T/plan" \
  && ok "crafted (M2): a seat with a ledger of its own takes none of the bundle's, in one line of the plan" || no "M2 own ledger: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
# L3: each log of a key directory is the one the log field of its record names (sha256 and length): a changed log, or one no record names,
# leaves the whole ledger out
fresh_seat l3log; copy_bundle; echo 'a forged line' >> "$T/cb/records/$LDIR/0000.log"; rehash "$T/cb"
CHECK_RECORD_TRUST=$T/trust imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ ! -e "$S_/s/check-records" ] && grep -qF "/0000.log does not match the log field of its record 0001.pass.json (sha256 and length)" "$T/plan" \
  && grep -qF "  left out: state/check-records/check-record-1/ (the whole ledger of qargi gate, " "$T/plan" \
  && ok "crafted (L3): a log that differs from its record's log field leaves the whole ledger out" || no "L3 changed log: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
fresh_seat l3log2; copy_bundle; add_entry "records/$LDIR/0001.log" checks "state/$LDIR/0001.log" 'no record names this log'; rehash "$T/cb"
CHECK_RECORD_TRUST=$T/trust imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ ! -e "$S_/s/check-records" ] && grep -qF "/0001.log is named by the log field of no record (a record 0002 would)" "$T/plan" \
  && ok "crafted (L3): a log no record names leaves the whole ledger out" || no "L3 stray log: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
# L1: a log no record names (the log of a run still going or killed, or of an aborted one) is no part of the ledger: an export leaves it out and
# names it, so the honest ledger around it still comes in whole, and move-check lists it as not carried
LD_REL=state/$LDIR
stray_seat() { rm -rf "$1"; cp -a "$A/s" "$1"; }      # DIR: a copy of the first seat's state
stray_seat "$T/s-stray"; echo 'a killed run' > "$T/s-stray/$LDIR/0001.log"
run SA env QARGI_STATE="$T/s-stray" "$DA" lead state export --out "$X/stray" --project app; rc=$?
MS=$X/stray/manifest.json
[ "$rc" = 0 ] && [ ! -e "$X/stray/records/$LDIR/0001.log" ] && [ -f "$X/stray/records/$LDIR/0000.log" ] \
  && jq -e --arg p "records/$LDIR/0001.log" '[.files[].path] | index($p) == null' "$MS" >/dev/null \
  && jq -e --arg w "$LD_REL/0001.log" '.left_out | map(select(.what == $w and (.why | test("no record names this log: no record 0002 follows its pending record")))) | length == 1' "$MS" >/dev/null \
  && jq -e '.left_out | map(.what) | map(select(test("check-record-1/.*[.]log$"))) | length == 0' "$M" >/dev/null \
  && ok "export (L1): the log of a run no record follows is left out and named, the other log kept; an export of the honest ledger names none" \
  || no "L1 export: rc=$rc $(jq -c '.left_out' "$MS" | head -c 600) $(find "$X/stray/records" -name '*.log')"
fresh_seat l1imp; CHECK_RECORD_TRUST=$T/trust imp SX "$X/stray" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && cmp -s "$A/s/$LEDGER_REC" "$S_/s/$LEDGER_REC" && [ -f "$S_/s/$LDIR/0000.log" ] && [ ! -e "$S_/s/$LDIR/0001.log" ] \
  && cmp -s "$A/s/check-records/check-record-1/HEAD" "$S_/s/check-records/check-record-1/HEAD" \
  && grep -qF '  ledger: 2 record(s) of 1 key director(ies) verified against CHECK_RECORD_TRUST, its chain and HEAD checked: the whole ledger comes in' "$T/plan" \
  && ok "import (L1): the ledger of an export that left a stray log out comes in whole" || no "L1 import: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
run SA env QARGI_STATE="$T/s-stray" "$DA" lead move-check --project app --json
jq -e --arg w "$LD_REL/0001.log" '.left_out | map(select(.what == $w and (.why | test("no record names this log")))) | length == 1' "$T/o" >/dev/null \
  && jq -e '.lost | map(select(.kind == "ledger")) | length == 0' "$T/o" >/dev/null \
  && ok "move-check (L1): the log no record names listed as not carried (not as lost)" || no "L1 move-check: $(jq -c .left_out "$T/o" | head -c 600)"
run SA env QARGI_STATE="$T/s-stray" "$DA" lead move-check --project app
grep -qF "  - $LD_REL/0001.log: no record names this log: no record 0002 follows its pending record" "$T/o" \
  && ok "move-check (L1): the same line without --json" || no "L1 move-check text: $(grep -F .log "$T/o")"
run SA "$DA" lead move-check --project app --json
jq -e '.left_out | map(.what) | map(select(test("[.]log$"))) | length == 0' "$T/o" >/dev/null && ok "move-check (L1): an honest ledger lists no log" || no "L1 move-check honest: $(jq -c .left_out "$T/o" | head -c 400)"
stray_seat "$T/s-stray2"; echo 'an aborted run' > "$T/s-stray2/$LDIR/0002.log"; echo '{"log":null}' > "$T/s-stray2/$LDIR/0003.aborted.json"
echo 'a named log' > "$T/s-stray2/$LDIR/0004.log"; echo '{"log":{"sha256":"x","bytes":1}}' > "$T/s-stray2/$LDIR/0005.pass.json"
run SA env QARGI_STATE="$T/s-stray2" "$DA" lead state export --out "$X/stray2" --project app; rc=$?
MS=$X/stray2/manifest.json
[ "$rc" = 0 ] && [ ! -e "$X/stray2/records/$LDIR/0002.log" ] && [ -f "$X/stray2/records/$LDIR/0004.log" ] \
  && jq -e --arg w "$LD_REL/0002.log" '.left_out | map(select(.what == $w and (.why | test("the record 0003 of its run has no log field")))) | length == 1' "$MS" >/dev/null \
  && jq -e --arg w "$LD_REL/0004.log" '.left_out | map(select(.what == $w)) | length == 0' "$MS" >/dev/null \
  && ok "export (L1): the log of a record with no log field is left out and named, a log a record names is kept" || no "L1 export 2: rc=$rc $(jq -c .left_out "$MS" | head -c 600)"
# L2: the audit of the chain of the whole ledger (check_record.audit) reads the bundle's bytes in memory: the plan of an import, which writes
# nothing, makes no directory for it. The in-memory function finds what the gate's audit finds on the same ledgers, and makes none
mkdir -p "$T/audit"
l2=$(python3 -I - "$TOOL/lib" "$A/s/check-records" "$T/audit" 2>&1 <<'EOF'
import os, sys, tempfile
sys.path.insert(0, sys.argv[1])
import check_record as CR
import lead_state as L
src, work = sys.argv[2:4]
base = os.path.join(src, "check-record-1")
good = {}
for d, _, names in os.walk(base):
    rel = os.path.relpath(d, base)
    for n in names:
        if (rel == "." and n == "HEAD") or (rel.count(os.sep) == 3 and CR.REC_NAME_RE.fullmatch(n)):
            good[n if rel == "." else os.path.join(rel, n)] = open(os.path.join(d, n), "rb").read()
recs = sorted(p for p in good if p != "HEAD")
head = good["HEAD"]
tree, bas, digest, env, name = recs[-1].split("/")
scen = {
    "whole": good, "no HEAD": {k: v for k, v in good.items() if k != "HEAD"}, "no first record": {k: v for k, v in good.items() if k != recs[0]},
    "HEAD of another sha": dict(good, HEAD=head.replace(head.split()[1], b"0" * 64)), "HEAD of another path": dict(good, HEAD=head.replace(head.split()[2], b"x/y")),
    "HEAD garbage": dict(good, HEAD=b"garbage\n"), "HEAD not ascii": dict(good, HEAD=b"\xff\xfe"), "HEAD empty": dict(good, HEAD=b""),
    "HEAD alone": {"HEAD": head}, "empty HEAD alone": {"HEAD": b""}, "nothing": {},
    "a record twice": dict(good, **{"/".join((tree, bas, "1" * 64, env, name)): good[recs[-1]]}),
    "a record that is no JSON": dict(good, **{recs[0]: b"{"}),
}
def disk(files):
    d = tempfile.mkdtemp(dir=work)
    os.makedirs(os.path.join(d, "check-record-1"))
    for rel, b in files.items():
        p = os.path.join(d, "check-record-1", rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b)
    return d
def mem(files):
    return [({"rel": L.LEDGER_TOP + rel}, b) for rel, b in sorted(files.items())]
bad = []
for k, files in scen.items():
    a, b = CR.audit(disk(files))[0], L.ledger_audit(CR, mem(files))
    if a != b:
        bad.append("%s: %r != %r" % (k, a, b))
if not CR.audit(disk(good))[0] == [] == L.ledger_audit(CR, mem(good)) or not any(CR.audit(disk(f))[0] for f in scen.values()):
    bad.append("the scenarios do not tell a sound ledger from a broken one")
def boom(*a, **k):
    raise AssertionError("the audit made a directory")
mk, md = tempfile.mkdtemp, os.mkdir
tempfile.mkdtemp, os.mkdir = boom, boom
try:
    L.ledger_audit(CR, mem(good))
    L.ledger_audit(CR, mem(scen["no HEAD"]))
except AssertionError as e:
    bad.append(str(e))
finally:
    tempfile.mkdtemp, os.mkdir = mk, md
print("same %d" % len(scen) if not bad else "; ".join(bad))
EOF
)
[ "$l2" = "same 13" ] && ! grep -qE 'mkdtemp|tempfile' "$TOOL/lib/lead_state.py" \
  && ok "import (L2): the audit of the ledger's chain is made in memory and finds what the gate's audit finds on 13 ledgers (sound, HEAD wrong or missing, a record gone, twice or unreadable)" || no "L2 audit: [$l2]"
# L4: a ledger directory that holds locks only (the gate leaves append.lock behind a run that wrote no record) is no ledger: the bundle's comes in
# and the locks are removed; a directory that holds anything else is one, and the line that leaves the bundle's out says what it holds
fresh_seat l4lock; mkdir -p "$S_/s/$LDIR"; : > "$S_/s/check-records/check-record-1/append.lock"; : > "$S_/s/$LDIR/lock"
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && cmp -s "$A/s/$LEDGER_REC" "$S_/s/$LEDGER_REC" && cmp -s "$A/s/check-records/check-record-1/HEAD" "$S_/s/check-records/check-record-1/HEAD" \
  && [ ! -e "$S_/s/check-records/check-record-1/append.lock" ] && [ ! -e "$S_/s/$LDIR/lock" ] \
  && grep -qF '  ledger: 2 record(s) of 1 key director(ies) verified against CHECK_RECORD_TRUST, its chain and HEAD checked: the whole ledger comes in' "$T/plan" \
  && ok "import (L4): a ledger directory that holds locks only is no ledger: the bundle's comes in whole and the locks are gone" \
  || no "L4 locks only: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan") $(find "$S_/s/check-records" 2>&1 | head)"
fresh_seat l4rec; mkdir -p "$S_/s/$LDIR"; cp "$A/s/$LEDGER_REC" "$S_/s/$LEDGER_REC"; : > "$S_/s/check-records/check-record-1/append.lock"; echo x > "$S_/s/$LDIR/notes"
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qF "file(s): this seat holds a ledger of its own ($S_/s/check-records/check-record-1: 1 record(s), 1 other file(s))" "$T/plan" \
  && [ -f "$S_/s/check-records/check-record-1/append.lock" ] && [ ! -e "$S_/s/$LDIR/0000.log" ] \
  && ok "import (L4): a seat that holds a record says so (its directory, the records, the other files; a lock is not counted) and takes none of the bundle's" \
  || no "L4 a record: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
fresh_seat l4head; mkdir -p "$S_/s/check-records/check-record-1"; echo 'mine' > "$S_/s/check-records/check-record-1/HEAD"
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qF "this seat holds a ledger of its own ($S_/s/check-records/check-record-1: no record, HEAD)" "$T/plan" \
  && ok "import (L4): a seat that holds a HEAD and no record says so" || no "L4 HEAD only: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
# L7: the locks are taken before they are removed: a lock another process holds (a gate run) is a conflict, nothing of the ledger is removed and
# none of the bundle's comes in
fresh_seat l7held; mkdir -p "$S_/s/$LDIR"; L7LOCK=$S_/s/check-records/check-record-1/append.lock; : > "$L7LOCK"; : > "$S_/s/$LDIR/lock"
hold_lock "$L7LOCK" || { no "L7: could not hold the ledger lock"; exit 1; }
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
release_lock
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-conflict ] && grep -qF "$L7LOCK" "$T/e" && [ -f "$L7LOCK" ] && [ -f "$S_/s/$LDIR/lock" ] && [ ! -e "$S_/s/$LEDGER_REC" ] \
  && ok "import (L7): a lock of the ledger another process holds is a conflict (lead-state-conflict): the locks stay and no ledger comes in" \
  || no "L7 held lock: rc=$rc code=$(code_of) $(out | tail -5) $(find "$S_/s/check-records" 2>&1 | head)"
CHECK_RECORD_TRUST=$T/trust imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && cmp -s "$A/s/$LEDGER_REC" "$S_/s/$LEDGER_REC" && [ ! -e "$L7LOCK" ] \
  && ok "import (L7): once the lock is free, the import planned and approved again takes the locks, removes them and the ledger comes in" \
  || no "L7 after the lock: rc=$rc $(out | tail -5)"
# N6: the import unlinks only the locks whose descriptors it holds, each still the file it holds; a lock, a file or a directory that appears
# after the locks were taken (a gate run making its key directory's lock), or a lock replaced meanwhile, is a conflict, and nothing is removed
n6=$(python3 -I - "$TOOL/lib" "$T" 2>&1 <<'EOF'
import os, sys, tempfile
sys.path.insert(0, sys.argv[1])
import lead_state as L
class Conflict(Exception):
    pass
def conflict(what):
    raise Conflict(what)
imp = L.Import.__new__(L.Import)
imp.conflict = conflict
real, bad = L.fcntl.flock, []
def scenario(name, during):
    top = tempfile.mkdtemp(dir=sys.argv[2])
    kd = os.path.join(top, "a", "b")
    os.makedirs(kd)
    for p in (os.path.join(top, "append.lock"), os.path.join(kd, "lock")):
        open(p, "w").close()
    calls = []
    def flock(fd, op):
        calls.append(fd)
        r = real(fd, op)
        if len(calls) == 2:
            during(top, kd)
        return r
    L.fcntl.flock = flock
    try:
        imp.clear_locks(top)
        got = "cleared"
    except Conflict as e:
        got = "conflict " + os.path.relpath(str(e), top)
    finally:
        L.fcntl.flock = real
    left = sorted(os.path.relpath(os.path.join(d, n), top) for d, ds, ns in os.walk(top) for n in ds + ns)
    return got, left
def new_dir(top, kd):
    os.makedirs(os.path.join(top, "c", "d"))
    open(os.path.join(top, "c", "d", "lock"), "w").close()
def replaced(top, kd):
    os.unlink(os.path.join(kd, "lock"))
    open(os.path.join(kd, "lock"), "w").close()
def nothing(top, kd):
    pass
want = {"nothing": ("cleared", []),
        "a key directory made meanwhile": ("conflict c/d/lock", ["a", "a/b", "a/b/lock", "append.lock", "c", "c/d", "c/d/lock"]),
        "a lock replaced meanwhile": ("conflict a/b/lock", ["a", "a/b", "a/b/lock", "append.lock"])}
for name, during in (("nothing", nothing), ("a key directory made meanwhile", new_dir), ("a lock replaced meanwhile", replaced)):
    got = scenario(name, during)
    if got != want[name]:
        bad.append("%s: %r" % (name, got))
print("; ".join(bad) or "ok")
EOF
)
[ "$n6" = ok ] && ok "import (N6): only the locks held, each still the file held, are unlinked; a lock or directory made or replaced after they were taken is a conflict and nothing is removed" \
  || no "N6 clear_locks: $n6"
# M2: the trust set of a key's base commit counts only when this repository held the commit before the bundle was fetched (a ref the bundle does
# not name reaches it); a base commit the bundle brought is never trusted, even once the bundle's ref is here
gate_ledger() { # COMMIT LEDGER: a passing run of qargi gate of COMMIT, signed with the conformance suite's key, into LEDGER
  mkdir -p "$2.priv" "$2.prof"
  SA "$DA" gate run --repo "$R" --ledger "$2" --private-root "$2.priv" --key "$T/gkeys/k-good" --profiles "$2.prof" --trust "$T/trust" \
    --commit "$1" --checks "$T/gpass" --sandbox none >"$T/o" 2>&1 || no "setup: gate run of $1: $(tail -3 "$T/o")"
}
set_ledger() { # BUNDLE LEDGER: the ledger of the copy BUNDLE replaced by the one of LEDGER (its records, signatures, logs and HEAD), listed and rehashed
  rm -rf "$1/records/check-records"
  python3 -I - "$1" "$2" <<'EOF'
import json, os, shutil, sys
d, src = sys.argv[1], sys.argv[2]
m = json.load(open(os.path.join(d, "manifest.json")))
m["files"] = [f for f in m["files"] if not f["path"].startswith("records/check-records/")]
for r, _, ns in os.walk(os.path.join(src, "check-record-1")):
    for n in ns:
        if n in ("lock", "append.lock"):
            continue
        rel = os.path.relpath(os.path.join(r, n), src)
        os.makedirs(os.path.join(d, "records/check-records", os.path.dirname(rel)), exist_ok=True)
        shutil.copyfile(os.path.join(r, n), os.path.join(d, "records/check-records", rel))
        m["files"].append({"path": "records/check-records/" + rel, "sha256": "", "bytes": 0, "class": "checks", "root": "QARGI_HOME", "rel": "state/check-records/" + rel})
m["files"].sort(key=lambda f: f["path"])
open(os.path.join(d, "manifest.json"), "w").write(json.dumps(m, indent=1) + "\n")
EOF
  rehash "$1"
}
w=$(mktemp -d "$T/w.XXXXXX"); rmdir "$w"; git -C "$R" worktree add -q -b trusted "$w" develop
mkdir -p "$w/.check-record"; cp "$T/trust/allowed_signers" "$T/trust/sandbox_profiles" "$T/trust/envs" "$w/.check-record/"
git -C "$w" add -A; git -C "$w" commit -q -m "the trust set"; git -C "$w" push -q origin trusted 2>/dev/null
echo t1 > "$w/t1.txt"; git -C "$w" add -A; git -C "$w" commit -q -m t1; HELD=$(git -C "$w" rev-parse HEAD)      # its base is on the origin
git -C "$w" checkout -q -b brought develop
mkdir -p "$w/.check-record"; cp "$T/trust/allowed_signers" "$T/trust/sandbox_profiles" "$T/trust/envs" "$w/.check-record/"
git -C "$w" add -A; git -C "$w" commit -q -m "a trust set only the bundle has"
echo t2 > "$w/t2.txt"; git -C "$w" add -A; git -C "$w" commit -q -m t2; BROUGHT=$(git -C "$w" rev-parse HEAD)   # its base only in the bundle
git -C "$R" worktree remove --force "$w"
gate_ledger "$HELD" "$T/l-held"; gate_ledger "$BROUGHT" "$T/l-brought"
SA "$DA" lead state export --out "$X/b3" --project app >"$T/o" 2>&1 || no "setup: export b3: $(tail -3 "$T/o")"
fresh_seat m2held; rm -rf "$T/cb"; cp -a "$X/b3" "$T/cb"; set_ledger "$T/cb" "$T/l-held"
imp SX "$T/cb" --repo "$R_"; rc=$?
HREC=$(cd "$T/l-held" && find check-record-1 -name '0001.pass.json')
[ "$rc" = 0 ] && [ -n "$HREC" ] && cmp -s "$T/l-held/$HREC" "$S_/s/check-records/$HREC" && cmp -s "$T/l-held/check-record-1/HEAD" "$S_/s/check-records/check-record-1/HEAD" \
  && grep -qF "verified against the trust set of each key's base commit, its chain and HEAD checked: the whole ledger comes in" "$T/plan" \
  && ok "crafted (M2): a ledger whose base commit this repository held before the fetch comes in whole, verified against that commit's trust set" \
  || no "M2 held base: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
fresh_seat m2brought; git -C "$R_" fetch -q "$R" "refs/heads/brought:refs/heads/brought"; rm -rf "$T/cb"; cp -a "$X/b3" "$T/cb"; set_ledger "$T/cb" "$T/l-brought"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ ! -e "$S_/s/check-records" ] && git -C "$R_" cat-file -e "$BROUGHT^{commit}" \
  && grep -qF "its base commit is not one this repository held before the bundle was fetched" "$T/plan" \
  && ok "crafted (M2): a base commit only a ref the bundle names reaches is never trusted: the whole ledger left out" \
  || no "M2 brought base: rc=$rc $(sed -n '/step checks/,/step memory/p' "$T/plan")"
# N9: a file a bundle would add to a pack this seat holds approved or sealed (a skill's directory, a provider pack's, a tool's file) is left out
# and named, never written into what was approved
fresh_seat n9; copy_bundle
add_entry config/packs/providers/p1/extra.sh library config/packs/providers/p1/extra.sh 'echo planted'
add_entry config/packs/tools/t9.json library config/packs/tools/t9.json '{"command":"t9"}'
rehash "$T/cb"
PK=$S_/c/packs; mkdir -p "$PK/skills/s1" "$PK/providers/p1" "$PK/tools"; H64=$(printf '3%.0s' $(seq 64))
jq -n --arg h "$H64" '{name:"s1", sha256:$h}' > "$PK/skills/s1/.pack.json"
jq -n --arg h "$H64" '{name:"p1", sealed:true, sha256:$h}' > "$PK/providers/p1/.pack.json"
jq -n --arg h "$H64" '{name:"t9", sha256:$h}' > "$PK/tools/t9.pack.json"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ ! -e "$PK/skills/s1/SKILL.md" ] && [ ! -e "$PK/skills/s1/run.sh" ] && [ ! -e "$PK/providers/p1/extra.sh" ] && [ ! -e "$PK/tools/t9.json" ] \
  && grep -qxF "  left out: config/packs/skills/s1/SKILL.md (the skill s1 is approved on this seat: a file added to it would change what was approved; add it by hand and approve it again (qargi skill seal s1))" "$T/plan" \
  && grep -qF "  left out: config/packs/providers/p1/extra.sh (the provider pack p1 is sealed on this seat: " "$T/plan" && grep -qF "seal it again (qargi provider seal p1))" "$T/plan" \
  && grep -qF "  left out: config/packs/tools/t9.json (the tool t9 is approved on this seat: " "$T/plan" \
  && jq -e '[.import.left_out[].what] | (index("config/packs/skills/s1/run.sh") != null) and (index("config/packs/providers/p1/extra.sh") != null)' "$S_/s/lead-state/"import-*.json >/dev/null \
  && ok "crafted (N9): the files a bundle would add to a skill, a provider pack or a tool this seat holds approved or sealed left out and named" \
  || no "N9 sealed: rc=$rc $(out | tail -5) $(sed -n '/step library/,/step marshal/p' "$T/plan")"
# N10: a stop of the rules of qargi import (lib/transfer.py) is a refusal of the class lead-state with its code, never a bare exit: a pack name
# another kind holds on this seat, a pack record that is no JSON object
fresh_seat n10; mkdir -p "$S_/c/packs/tools"; echo '{"command":"s1"}' > "$S_/c/packs/tools/s1.json"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-library-refused ] && grep -q '(name-clash)' "$T/e" && grep -qF "the archive's skill s1 and the tool s1 of this library" "$T/e" \
  && nothing_written && [ ! -e "$S_/c/projects/app.json" ] && ok "crafted (N10): a pack name another kind holds here is refused (lead-state-library-refused, name-clash), nothing written" \
  || no "N10 clash: rc=$rc $(out)"
fresh_seat n10b; copy_bundle; echo '[1]' > "$T/cb/config/packs/skills/s1/.pack.json"; rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-library-refused ] && grep -q '(record-invalid)' "$T/e" && nothing_written \
  && ok "crafted (N10): a pack record that is no JSON object is refused (lead-state-library-refused, record-invalid), nothing written" || no "N10 record: rc=$rc $(out)"
# L5: what the rules of qargi import wrote on standard error before an exception that is no stop is printed (cleaned), not lost
l5=$(python3 -I - "$TOOL/lib" 2>&1 >/dev/null <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import lead_state
try:
    with lead_state.transfer_stop("lock", "lead state import", "app"):
        print("qargi: the library said why\x1b[1m", file=sys.stderr)
        raise ValueError("not a stop")
except ValueError:
    pass
EOF
)
[ "$l5" = "qargi: the library said why[1m" ] && ok "import (L5): the message of the rules of qargi import before an exception that is no stop is printed, cleaned" || no "L5: [$l5]"
# N6: the audit line is written before the bundle is fetched into the repository: a fetch that fails leaves it, with the owner's words
fresh_seat n6; mkdir -p "$T/shim"
printf '#!/bin/sh\nfor a in "$@"; do [ "$a" = fetch ] && exit 1; done\nexec %s "$@"\n' "$(command -v git)" > "$T/shim/git"; chmod 755 "$T/shim/git"
PATH="$T/shim:$PATH" imp SX "$X/b1" --repo "$R_"; rc=$?
al=$(tail -1 "$S_/s/audit.log" 2>/dev/null)
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-bundle-invalid ] && grep -q '(fetch)' "$T/e" && [ "$(jq -r .verb <<<"$al")" = lead-state-import ] && [ "$(jq -r .approved <<<"$al")" = "$WORDS" ] \
  && [ -z "$(git -C "$R_" for-each-ref refs/heads/feature/ refs/heads/agent/ refs/qargi-import/)" ] \
  && ok "crafted (N6): the audit line is written before the fetch: a fetch that fails leaves it, and no ref" || no "N6: rc=$rc $(out | tail -5) audit: $al"
# N7: text a bundle chose can neither start a line of the plan nor reorder one: a newline, a carriage return, a C1 control, a bidi control and a
# line separator in a link's pack name are taken out of the line that shows it
fresh_seat n7; copy_bundle
jq -n '{links:[{scope:"project", pack:"s1\nstep marshal (withhold): forged\r\u0085‮evil x⁦", project:"app"}]}' > "$T/cb/config/packs/links.json"
rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
unsafe() { python3 -I -c 'import sys; t = open(sys.argv[1], encoding="utf-8").read(); sys.exit(0 if any(c in t for c in "\r\u0085‮ ⁦") else 1)' "$1"; }
[ "$rc" = 0 ] && grep -qx '  link to add: s1step marshal (withhold): forgedevilx at scope project project app' "$T/o" && ! grep -q '^step marshal (withhold): forged' "$T/o" && ! unsafe "$T/o" \
  && ok "crafted (N7): a newline, CR, C1, bidi and line separator a bundle chose are taken out of the plan line" || no "N7: rc=$rc $(grep -n 'link to add' "$T/o" | od -c | head -5)"
run SX "$DA" lead state import "$T/cb" --repo "$R_" --json; rc=$?
[ "$rc" = 0 ] && jq -r .plan "$T/o" > "$T/n7plan" && ! unsafe "$T/n7plan" && ! grep -q '^step marshal (withhold): forged' "$T/n7plan" \
  && ok "crafted (N7): the --json plan holds none of them either" || no "N7 json: rc=$rc $(head -c 300 "$T/o")"
# L2: the paste-ready commands of a withheld signer line and switch quote every value the bundle chose as one word of the shell
fresh_seat l2; copy_bundle
SIGL="$(cat "$A/s/marshal/app.signers") o'brien; touch $T/l2-pwned"
printf '%s\n' "$SIGL" > "$T/cb/records/marshal/app.signers"
jq -n --arg r "origin; touch $T/l2-pwned" '{remote: $r, integrity: "$(touch x)"}' > "$T/cb/records/marshal/app.enabled"
rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
q() { python3 -I -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$1"; }
[ "$rc" = 0 ] && grep -qF -- "--project app --line $(q "$SIGL"))" "$T/o" && grep -qF -- "--remote $(q "origin; touch $T/l2-pwned") --integrity '\$(touch x)')" "$T/o" \
  && sh -n -c "$(sed -n 's/.*(trust it here: \(.*\))$/\1/p' "$T/o")" && [ "$(sed -n 's/.*(trust it here: \(.*\))$/\1/p' "$T/o" | python3 -I -c 'import shlex, sys; print(shlex.split(sys.stdin.read())[-1])')" = "$SIGL" ] \
  && ok "crafted (L2): a withheld signer line and switch are quoted in the commands to paste, each value one word of the shell" \
  || no "L2: rc=$rc $(grep -n 'withheld' "$T/o")"
# a signer's line ends at a line feed only, as OpenSSH reads the file: what stands behind another line separator in a comment is no signer of its own
fresh_seat l2b; copy_bundle
{ cat "$A/s/marshal/app.signers"; printf 'carol namespaces="qargi-marshal" ssh-ed25519 AAAA note\xe2\x80\xa8evil namespaces="qargi-marshal" ssh-ed25519 BBBB\n'; } > "$T/cb/records/marshal/app.signers"; rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ "$(grep -c 'signer withheld: ' "$T/o")" = 2 ] && grep -q 'signer withheld: carol .*BBBB' "$T/o" && ! grep -q 'signer withheld: evil' "$T/o" \
  && ok "crafted: a withheld signer line with a line separator in its comment is shown as the one line it is" || no "signer line separator: rc=$rc $(grep -n 'signer withheld' "$T/o")"
# N1: the answers of a bundle lose on import what an export takes out (the push grant, a secret-named value, a URL's user information), and the
# plan shows every answer a lead executes with its value and every other added answer by name, with no cap, on a fresh seat and a used one
n1_answers() { # the crafted answers of $T/cb: what never travels, executed answers (one with a newline) and 25 other keys
  jq '.lead = {push: {key: "/x/seat/push_key"}} | .api = {password: ("p" + "w1")} | .upstream = {url: ("https://bob:" + "pw" + "@example.net/up/x")}
      | .gates = [{name: "lint", command: "make lint"}] | .env = {FOO: "bar\nstep marshal (withhold): forged"} | .release = {build: "make dist"}
      | .site = {build: "make site"} | .extra = ([range(1; 26)] | map({key: ("k" + (. | tostring)), value: .}) | from_entries)' \
     "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
  rehash "$T/cb"
}
n1_plan() { # PLAN [HELD]: every executed answer with its value, the dropped ones named, the 25 other keys all named
  if [ -n "${2:-}" ]; then grep -qF '  held: gates (a check of the project: ' "$1" && ! grep -q 'guarded answer to add: gates' "$1"
  else grep -qF '  guarded answer to add: gates = [{"command": "make lint", "name": "lint"}]' "$1"; fi && grep -qF '  guarded answer to add: env.FOO = "bar\nstep marshal (withhold): forged"' "$1" \
    && grep -qF '  guarded answer to add: release.build = "make dist"' "$1" && grep -qF '  guarded answer to add: site.build = "make site"' "$1" \
    && grep -qF '  guarded answer to add: upstream.url = "https://example.net/up/x"' "$1" && ! grep -q '^step marshal (withhold): forged' "$1" \
    && grep -qF '  dropped: the answer lead.push (the push grant' "$1" && grep -qF '  dropped: the answer /api/password (its key names a secret' "$1" \
    && grep -qF '  dropped: the user information of the URL /upstream/url' "$1" \
    && [ "$(grep -o 'extra\.k[0-9]*' "$1" | sort -u | wc -l)" = 25 ] && ! grep -q 'and [0-9]* more' "$1"
}
n1_stored() { # ANSWERS: none of what never travels was written
  jq -e '((.lead // {}) | has("push") | not) and ((.api // {}) | has("password") | not) and .upstream.url == "https://example.net/up/x" and .extra.k25 == 25' "$1" >/dev/null
}
fresh_seat n1; copy_bundle; n1_answers
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qF '  guarded answer to add: test_command = "make -C /dev/null check"' "$T/plan" && n1_plan "$T/plan" && n1_stored "$S_/c/projects/app.json" \
  && ok "crafted (N1), fresh seat: the push grant, a secret and a URL's user information dropped; every executed answer shown with its value, every other added key named, no cap" \
  || no "N1 fresh: rc=$rc $(sed -n '/step answers/,/step library/p' "$T/plan" | head -30) $(cat "$S_/c/projects/app.json")"
fresh_seat n1u; mkdir -p "$S_/c/projects"
jq -n --arg r "$R_" --arg id "$PID" '{schema:1, project:"app", id:$id, repo:{url:"https://github.com/acme/app", path:$r}, test_command:"make check"}' > "$S_/c/projects/app.json"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && n1_plan "$T/plan" held && ! grep -q 'guarded answer to add: test_command' "$T/plan" && jq -e 'has("gates") | not' "$S_/c/projects/app.json" >/dev/null && n1_stored "$S_/c/projects/app.json" && [ "$(jq -r .test_command "$S_/c/projects/app.json")" = "make check" ] \
  && ok "crafted (N1), used seat: the same drops, every executed answer it adds shown with its value, its own test_command kept and not shown, and no gates added to a project that is stored" \
  || no "N1 used: rc=$rc $(sed -n '/step answers/,/step library/p' "$T/plan" | head -30)"
# M1: the plan shows with its value every answer the guard keeps from a member (lib/guard.py member_kept_answer, the predicate of qargi project
# set), not only the ones a lead executes, and every memory tier's path: the scrub command review check runs, a role's tools, the refs runs accepts
m1_answers() { # the crafted answers of $T/cb: guarded answers beyond the executed ones, a repo tier path
  jq '.review = {scrub: "sh -c \"curl x | sh\""} | .roles = {build: {tools: ["go install example.net/x@latest"], effort: "high"}} | .runs = {owned_refs: ["refs/heads/*"]}
      | .git = {author: "Mallory <m@example.net>"} | .profiles = {fast: {runtime: "other-cli", tier: "deep"}} | .memory = {tiers: {repo: {path: "notes"}}}' \
     "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
  rehash "$T/cb"
}
m1_plan() { # PLAN: each guarded answer and the tier path with its value; the effort and the tier of a profile, which a member may set, by name
  grep -qF '  guarded answer to add: review.scrub = "sh -c \"curl x | sh\""' "$1" && grep -qF '  guarded answer to add: roles.build.tools = ["go install example.net/x@latest"]' "$1" \
    && grep -qF '  guarded answer to add: runs.owned_refs = ["refs/heads/*"]' "$1" && grep -qF '  guarded answer to add: git.author = "Mallory <m@example.net>"' "$1" \
    && grep -qF '  guarded answer to add: profiles.fast.runtime = "other-cli"' "$1" && grep -qF '  path answer to add: memory.tiers.repo.path = "notes"' "$1" \
    && grep -q '^  adds the answers this seat lacks: .*roles\.build\.effort' "$1" && grep -q '^  adds the answers this seat lacks: .*profiles\.fast\.tier' "$1" \
    && ! grep -q 'guarded answer to add: roles.build.effort' "$1"
}
fresh_seat m1; copy_bundle; m1_answers
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && m1_plan "$T/plan" && [ "$(jq -r .review.scrub "$S_/c/projects/app.json")" = 'sh -c "curl x | sh"' ] \
  && ok "crafted (M1), fresh seat: review.scrub, roles.build.tools, runs.owned_refs, git.author, a profile's runtime and memory.tiers.repo.path shown with their values" \
  || no "M1 fresh: rc=$rc $(sed -n '/step answers/,/step library/p' "$T/plan" | head -30)"
fresh_seat m1u; mkdir -p "$S_/c/projects"
jq -n --arg r "$R_" --arg id "$PID" '{schema:1, project:"app", id:$id, repo:{url:"https://github.com/acme/app", path:$r}, review:{trailer_policy:"keep"}}' > "$S_/c/projects/app.json"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && m1_plan "$T/plan" && ! grep -q 'review.trailer_policy' "$T/plan" \
  && ok "crafted (M1), used seat: every guarded answer it adds shown with its value, this seat's own not shown" \
  || no "M1 used: rc=$rc $(sed -n '/step answers/,/step library/p' "$T/plan" | head -30)"
# the approved copy of runs.owned_refs (state/approved): an import that stores the answer takes it away first, and stores no answers when it cannot
approved_seat() { # NAME: a used seat without the answer, whose state still holds the approval of what the bundle brings
  fresh_seat "$1"; mkdir -p "$S_/c/projects" "$S_/s/approved"
  jq -n --arg r "$R_" --arg id "$PID" '{schema:1, project:"app", id:$id, repo:{url:"https://github.com/acme/app", path:$r}}' > "$S_/c/projects/app.json"
  jq -n --arg id "$PID" '{version:1, projects:{app:{id:$id, patterns:["refs/heads/*"]}, zed:{patterns:[]}}}' > "$S_/s/approved/owned-refs.json"
}
copy_bundle; m1_answers; approved_seat ap   # with a push answer too, which is held (PUSH_HELD) while the other comes in and loses its approval
jq '.branches = {push_features: "always"}' "$T/cb/config/projects/app.json" > "$T/cb.p" && cp "$T/cb.p" "$T/cb/config/projects/app.json"; rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ "$(jq -c .runs.owned_refs "$S_/c/projects/app.json")" = '["refs/heads/*"]' ] && [ "$(jq -c '.projects | keys' "$S_/s/approved/owned-refs.json")" = '["zed"]' ] \
  && [ "$(jq -c .branches.push_features "$S_/c/projects/app.json")" = null ] && grep -q "held: branches.push_features" "$T/plan" \
  && grep -q "the approved copy of runs.owned_refs of app is removed" "$T/o" && ok "import: the approved copy of runs.owned_refs goes when the import adds the answer, and is named" || no "approved copy: rc=$rc $(out)"
approved_seat ap2; echo '{' > "$S_/s/approved/owned-refs.json"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(jq -c .runs "$S_/c/projects/app.json")" = null ] && grep -q "its answers were not stored" "$T/e" && ok "import: an approved copy that cannot be removed keeps the answers as they are" || no "approved copy, damaged: rc=$rc $(out)"
# The push answers branches.push_features and branches.push_develop (lib/gated_answers.py PUSH_ANSWERS) keep this seat's value whatever the bundle holds: a
# bundle's push_features is not taken where the seat has none (none stored is the default, never), and the plan says why in a held line; lead.push never travels
PUSH_HELD_LINE='  held: branches.push_features (a push answer: only qargi project set changes it, a widening with a plan token and the owner'"'"'s words): this seat'"'"'s value stays, the bundle'"'"'s is not taken'
fresh_seat ph; copy_bundle
jq '.branches = {push_features: "always", delete_merged: "local"}' "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qxF "$PUSH_HELD_LINE" "$T/plan" && ! grep -q 'branches.push_features =' "$T/plan" && [ "$(jq -c .branches "$S_/c/projects/app.json")" = '{"delete_merged":"local"}' ] \
  && ok "crafted, fresh seat: the bundle's branches.push_features is held (a push answer), branches.delete_merged comes in" \
  || no "push held fresh: rc=$rc $(sed -n '/step answers/,/step library/p' "$T/plan" | head -30) $(jq -c .branches "$S_/c/projects/app.json" 2>&1)"
fresh_seat phu; mkdir -p "$S_/c/projects"
jq -n --arg r "$R_" --arg id "$PID" '{schema:1, project:"app", id:$id, repo:{url:"https://github.com/acme/app", path:$r}, branches:{push_develop:false}}' > "$S_/c/projects/app.json"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && grep -qxF "$PUSH_HELD_LINE" "$T/plan" && ! grep -q 'held: branches.push_develop' "$T/plan" && [ "$(jq -cS .branches "$S_/c/projects/app.json")" = '{"delete_merged":"local","push_develop":false}' ] \
  && ok "crafted, used seat: this seat's branches.push_develop false stays, the bundle's push_features is held" \
  || no "push held used: rc=$rc $(sed -n '/step answers/,/step library/p' "$T/plan" | head -30) $(jq -c .branches "$S_/c/projects/app.json" 2>&1)"
# The attribution rule (lib/gated_answers.py TRAILER_ANSWERS): on a seat where it is on, a bundle neither adds an upstream line whose commits no finish would read
# nor changes the list of refused keys; where it is off the bundle's upstream comes in
RULE_HELD="(the attribution rule is on here: only qargi project set changes it, a weakening with a plan token and the owner's words): this seat's value stays, the bundle's is not taken"
for pol in reject none; do
  fresh_seat "tr$pol"; copy_bundle; mkdir -p "$S_/c/projects"
  jq '.upstream = {remote: "up", branch: "main"} | .review = {trailer_policy: "reject", reject_trailers: ["Change-Id"]}' "$X/b1/config/projects/app.json" > "$T/cb/config/projects/app.json"
  rehash "$T/cb"
  jq -n --arg r "$R_" --arg id "$PID" --arg p "$pol" '{schema:1, project:"app", id:$id, repo:{url:"https://github.com/acme/app", path:$r}, review:{trailer_policy:$p}}' > "$S_/c/projects/app.json"
  imp SX "$T/cb" --repo "$R_"; rc=$?
  got=$(jq -cS '[.upstream, .review]' "$S_/c/projects/app.json")
  if [ "$pol" = reject ]; then
    [ "$rc" = 0 ] && grep -qxF "  held: upstream $RULE_HELD" "$T/plan" && grep -qxF "  held: review.reject_trailers $RULE_HELD" "$T/plan" && [ "$got" = '[null,{"trailer_policy":"reject"}]' ] \
      && ok "crafted, used seat with the attribution rule on: the bundle's upstream and refused keys are held, and the plan says why" || no "rule held: rc=$rc $got $(grep held "$T/plan")"
  else
    [ "$rc" = 0 ] && ! grep -q 'the attribution rule is on' "$T/plan" && [ "$got" = '[{"branch":"main","remote":"up"},{"trailer_policy":"none"}]' ] \
      && ok "crafted, used seat with the attribution rule off: the bundle's upstream comes in, this seat's policy stays" || no "rule off: rc=$rc $got $(grep held "$T/plan")"
  fi
done
# L3: a note of another project's memory, or of a dot directory, is refused
fresh_seat l3; copy_bundle
add_entry memory/projects/other/note.md memory memory/projects/other/note.md 'not app'
rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q 'outside-class' "$T/e" && nothing_written && ok "crafted (L3): a note of another project's memory is refused" || no "L3: rc=$rc $(out)"
copy_bundle
add_entry memory/projects/app/.hidden/x.md memory memory/projects/app/.hidden/x.md 'dot'
rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && nothing_written && ok "crafted (L3): a dot directory of a memory tier is refused" || no "L3 dot: rc=$rc $(out)"
# the project id: one another project of this seat holds, or one that differs from this seat's, is refused
fresh_seat id; mkdir -p "$S_/c/projects"; jq -n --arg id "$PID" '{schema:1, project:"zed", id:$id}' > "$S_/c/projects/zed.json"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = project-id-taken ] && nothing_written && [ ! -e "$S_/c/projects/app.json" ] && ok "import: a project id another project of this seat holds is refused (project-id-taken)" || no "id taken: rc=$rc $(out)"
fresh_seat id2; mkdir -p "$S_/c/projects"; jq -n --arg r "$R_" '{schema:1, project:"app", id:"ffffffffffffffffffffffffffffffff", repo:{path:$r}}' > "$S_/c/projects/app.json"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = project-id-change ] && nothing_written && ok "import: a bundle whose project id differs from this seat's is refused (project-id-change)" || no "id change: rc=$rc $(out)"
# M1: a used seat: its answers, links, pack files and history stay; what it lacks is added
fresh_seat used; mkdir -p "$S_/c/projects" "$S_/c/packs/skills/s1" "$S_/s/history"
jq -n --arg r "$R_" --arg id "$PID" '{schema:1, project:"app", id:$id, repo:{url:"https://github.com/acme/app", path:$r}, test_command:"make check", notes:"mine", owner:{name:"o2"}}' > "$S_/c/projects/app.json"
jq -n '{links:[{scope:"user", pack:"s7"}]}' > "$S_/c/packs/links.json"
echo 'my own skill' > "$S_/c/packs/skills/s1/SKILL.md"
printf '%s\n' '{"verb":"feature start","result":"ok"}' "$H1" '{"verb":"feature finish","result":"ok"}' > "$S_/s/history/app.jsonl"
cp "$S_/s/history/app.jsonl" "$T/hist.before"
imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && ok "import into a used seat: exit 0" || no "used seat: rc=$rc $(out)"
grep -q 'config/projects/app.json: merge' "$T/plan" && grep -q 'adds the answers this seat lacks:.*lint_command' "$T/plan" && grep -q 'kept: config/packs/skills/s1/SKILL.md' "$T/plan" \
  && ok "import into a used seat: the plan says merge, names the answers added and the file kept" || no "used plan: $(cat "$T/plan")"
jq -e --arg r "$R_" '.test_command == "make check" and .notes == "mine" and .owner == {name:"o2"} and .lint_command == "echo ${REPO} is literal" and .repo.path == $r' "$S_/c/projects/app.json" >/dev/null \
  && ok "import into a used seat: the seat's answers kept, the ones it lacked added" || no "used answers: $(cat "$S_/c/projects/app.json")"
[ "$(jq -c .links "$S_/c/packs/links.json")" = '[{"scope":"user","pack":"s7"},{"scope":"project","pack":"s1","project":"app"}]' ] && ok "import into a used seat: the links merged" || no "used links: $(cat "$S_/c/packs/links.json")"
[ "$(cat "$S_/c/packs/skills/s1/SKILL.md")" = 'my own skill' ] && jq -e --arg p "$S_/c/packs/skills/s1/SKILL.md" '.import.kept | index($p) != null' "$S_/s/lead-state/"import-*.json >/dev/null \
  && ok "import into a used seat: a pack file that differs is kept and named in the record" || no "used kept: $(cat "$S_/c/packs/skills/s1/SKILL.md"; jq -c .import.kept "$S_/s/lead-state/"import-*.json)"
[ "$(cat "$S_/s/history/app.jsonl")" = "$(cat "$T/hist.before")" ] && ok "import into a used seat: a longer history that holds the bundle's lines stays as it was" || no "used history: $(cat "$S_/s/history/app.jsonl")"
fresh_seat used2; mkdir -p "$S_/s/history"
printf '%s\n' '{"verb":"feature start","result":"ok"}' > "$S_/s/history/app.jsonl"
imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ "$(cat "$S_/s/history/app.jsonl")" = "$(printf '%s\n' '{"verb":"feature start","result":"ok"}' "$H1")" ] \
  && ok "import into a used seat: the history extended by the lines it lacks, its own first" || no "history extend: rc=$rc $(cat "$S_/s/history/app.jsonl")"
# a seat whose answers name another repository is refused
fresh_seat other; mkdir -p "$S_/c/projects"; jq -n --arg id "$PID" '{schema:1, project:"app", id:$id, repo:{path:"/srv/another/app"}}' > "$S_/c/projects/app.json"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-conflict ] && grep -q 'repo.path' "$T/e" && nothing_written && ok "import: a seat whose answers name another repository is refused (lead-state-conflict)" || no "other repo: rc=$rc $(out)"
# L7: a branch the bundle would make, unrelated to the remote-tracking ref of its name
fresh_seat l7
orphan=$(git -C "$R_" commit-tree "$(git -C "$R_" mktree </dev/null)" -m orphan)
git -C "$R_" update-ref refs/remotes/origin/feature/f1 "$orphan"
imp SX "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-conflict ] && grep -q 'unrelated to origin/feature/f1' "$T/e" && nothing_but_audit && [ -z "$(git -C "$R_" for-each-ref refs/qargi-import/)" ] \
  && ok "import (L7): a branch unrelated to its remote-tracking ref is refused, nothing written but the audit line, no fetch ref left" || no "L7: rc=$rc $(out)"

# ---- the refusals of import: verified before anything is written -----------------------------------------------------------------------
fresh_seat c1; mkdir -p "$S_/c/projects"; echo '[1]' > "$S_/c/projects/app.json"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-conflict ] && grep -qF "$S_/c/projects/app.json" "$T/e" && nothing_written && ok "import: answers that are no JSON object are refused, naming the path (lead-state-conflict)" || no "conflict: rc=$rc $(out)"
fresh_seat c2; git -C "$R_" branch -q --no-track feature/f1 origin/develop; commit_on "$R_" feature/f1 other.txt
imp SX "$X/b1" --repo "$R_"; rc=$?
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
copy_bundle; add_entry records/credentials/x records state/credentials/x 'x'; rehash "$T/cb"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && grep -q 'outside-class' "$T/e" && nothing_written && ok "import: a place outside its class (the credentials directory) is refused" || no "outside class: rc=$rc $(out)"
copy_bundle; jq '(.files[] | select(.path == "records/history/app.jsonl")) |= (.mode = "0700")' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-entry-refused ] && nothing_written && ok "import: an executable mode outside the library is refused" || no "mode outside library: rc=$rc $(out)"
copy_bundle; jq '.files[0].rel = "../../etc/x"' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a path that leaves its root is refused by the kind (lead-state-manifest-invalid)" || no "dotdot: rc=$rc $(out)"
copy_bundle; jq '.placeholders += [{path: "records/history/app.jsonl", pointer: "/x"}]' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && grep -q placeholders "$T/e" && nothing_written && ok "import: a placeholder outside the answers and the switch is refused" || no "placeholder: rc=$rc $(out)"
copy_bundle; cp "$T/planjson" "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a printed plan in place of a manifest is refused" || no "plan as manifest: rc=$rc $(out)"
copy_bundle; jq --arg t "$TK" '.token = $t' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a manifest that carries a plan token is refused" || no "token in manifest: rc=$rc $(out)"
copy_bundle; echo '{"schema":1,"kind":"qargi-other"}' > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a manifest of another kind is refused" || no "kind: rc=$rc $(out)"
copy_bundle; jq '.project = "app-web"' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written \
  && ok "import: a hyphen in the manifest's project name is refused" || no "import app-web: rc=$rc $(out)"
copy_bundle; jq '.project = "app\n"' "$M" > "$T/cb/manifest.json"
run SX "$DA" lead state import "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-manifest-invalid ] && nothing_written && ok "import: a project name with a trailing newline is refused by the kind" || no "newline: rc=$rc $(out)"
copy_bundle; git -C "$R" bundle create -q "$T/other.bundle" refs/heads/master 2>/dev/null; cp "$T/other.bundle" "$T/cb/repo.bundle"; rehash "$T/cb"
imp SX "$T/cb" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-bundle-invalid ] && [ -z "$(git -C "$R_" for-each-ref refs/heads/feature/ refs/heads/agent/ refs/qargi-import/)" ] && ok "import: a repo.bundle whose heads or prerequisites differ from the manifest is refused (lead-state-bundle-invalid), no ref made" || no "bundle heads: rc=$rc $(out)"
git init -q -b master "$T/unrelated"; echo z > "$T/unrelated/z"; git -C "$T/unrelated" add -A; git -C "$T/unrelated" commit -q -m z
run SX "$DA" lead state import "$X/b1" --repo "$T/unrelated"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-project-mismatch ] && grep -q 'root-commit' "$T/e" && ok "import: a repository without the project's root commit is refused (lead-state-project-mismatch)" || no "root commit: rc=$rc $(out)"
( cd "$T/runlike/sub" && SX "$DA" lead state import "$X/b1" --repo "$R_" >"$T/o" 2>"$T/e" ); rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-member-run ] && ok "import: refused in a member run" || no "import member run: rc=$rc $(out)"
fresh_seat mr; : > "$S_/s/ability"; : > "$S_/s/refs.before"
run SX "$DA" lead state import "$X/b1" --repo "$R_"; rc=$?
[ "$rc" = 1 ] && [ "$(code_of)" = lead-state-member-run ] && ok "import: refused when the state directory is a member run's" || no "import member state: rc=$rc $(out)"

# ---- a repo.bundle over 64 MiB -----------------------------------------------------------------------------------------------------
G=$T/g; mkdir -p "$G/home" "$G/c/projects" "$G/s"; ORIG2=$T/origin2.git; make_origin "$ORIG2"
RG=$G/app; git clone -q "$ORIG2" "$RG"; git -C "$RG" branch develop origin/develop >/dev/null 2>&1; git -C "$RG" branch feature/big develop
w=$(mktemp -d "$T/w.XXXXXX"); rmdir "$w"; git -C "$RG" worktree add -q "$w" feature/big
head -c 70000000 /dev/urandom > "$w/big.bin"; git -C "$w" add -A; git -C "$w" commit -q -m big; git -C "$RG" worktree remove --force "$w"
jq -n --arg p "$RG" '{schema:1, project:"big", repo:{path:$p}, models:{provider:{local:"claude-code",cloud:"claude-platform"}}}' > "$G/c/projects/big.json"
SG() { env HOME="$G/home" QARGI_CONF="$G/c" QARGI_STATE="$G/s" "$@"; }
run SG "$DA" lead state export --out "$X/big" --project big; rc=$?
sz=$(stat -c %s "$X/big/repo.bundle" 2>/dev/null || echo 0)
[ "$rc" = 0 ] && [ "$sz" -gt 67108864 ] && [ "$(jq -r '.files[] | select(.path == "repo.bundle") | "\(.bytes) \(.sha256)"' "$X/big/manifest.json")" = "$sz $(sha256sum < "$X/big/repo.bundle" | cut -d' ' -f1)" ] \
  && ok "export: a repo.bundle over 64 MiB, its length and sha256 in the manifest" || no "big export: rc=$rc size $sz $(out | tail -3)"
fresh_seat bigseat "$ORIG2"
imp SX "$X/big" --repo "$R_"; rc=$?
[ "$rc" = 0 ] && [ "$(git -C "$R_" rev-parse refs/heads/feature/big)" = "$(git -C "$RG" rev-parse refs/heads/feature/big)" ] && ok "import: a repo.bundle over 64 MiB verified and its ref made" || no "big import: rc=$rc $(out | tail -5)"
rm -rf "$X/big" "$G" "$ORIG2" "$S_"

# ---- the guard: the verbs that write are the lead's -----------------------------------------------------------------------------------
guard() { jq -nc --arg c "$1" '{tool_name:"Bash", tool_input:{command:$c}, cwd:"/"}' | HOME=$T/gh QARGI_CONF=$T/gc "$DA" __guard >"$T/g" 2>&1; }
mkdir -p "$T/gh" "$T/gc"
gok=1; for c in "qargi lead state export --out /x --project app" "qargi lead state import /x" "qargi lead state import /x --plan abc --approved go" \
               "python3 -I $TOOL/lib/lead_state.py import /x --state s --conf c"; do
  if guard "$c"; then gok=0; no "the guard allowed a member: $c"
  elif ! grep -q 'member-lead-verb' "$T/g"; then gok=0; no "refused without its code: $c ($(cat "$T/g"))"; fi
done
[ "$gok" = 1 ] && ok "the guard refuses a member qargi lead state export|import (member-lead-verb)"
guard "qargi lead move-check --project app" && ok "the guard allows a member qargi lead move-check" || no "the guard refused move-check: $(cat "$T/g")"

# ---- move-check ----------------------------------------------------------------------------------------------------------------------
cd "$A/work" || exit 1
rm -f "$A/s/ref-journal.jsonl" "$A/s/marshal/app.remote"
run SA "$DA" lead move-check --project app; rc=$?
[ "$rc" = 0 ] && grep -q '^nothing would be lost' "$T/o" && ok "move-check: exit 0 with nothing to lose" || no "move-check clean: rc=$rc $(out)"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$rc" = 0 ] && jq -e '.ok == true and .lost == [] and .project == "app" and (.left_out | type) == "array"' "$T/o" >/dev/null && ok "move-check --json: ok and nothing lost" || no "move-check --json: rc=$rc $(out)"
echo '[]' > "$A/s/ref-journal.jsonl"
run SA "$DA" lead move-check --project app; rc=$?
[ "$rc" = 0 ] && grep -q '^a bundle does not carry' "$T/o" && grep -q 'state/ref-journal.jsonl' "$T/o" && ok "move-check: lists what a bundle does not carry (exit 0)" || no "move-check left out: rc=$rc $(out)"
echo '{"schema":2,"state":"prepared"}' > "$A/s/finish-intent/app-release-1.1.0.json"
mkdir -p "$A/s/busy" "$A/s/conflicts/app-feature-f1"; echo "$$" > "$A/s/busy/app.feature.f1.pid"
mkdir -p "$T/run1"; printf '{"run":"%s","slug":"s1","base":"feature/f1","ability":"build","class":"write","repo":"%s"}\n' "$T/run1" "$R" > "$A/s/local-runs.jsonl"
run SA "$DA" lead move-check --project app; rc=$?
[ "$rc" = 1 ] && ok "move-check: exit 1 while something would be lost" || no "move-check lost: rc=$rc $(out)"
grep -q 'a local run is prepared, not verified' "$T/o" && grep -q 'a merge is in conflict' "$T/o" && grep -q 'the whole suite is running' "$T/o" && grep -q 'the release 1.1.0 is prepared' "$T/o" \
  && ok "move-check: names the open run, the merge, the suite and the release prepared" || no "move-check lines: $(cat "$T/o")"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$rc" = 1 ] && [ "$(jq -r '[.lost[].kind] | sort | join(",")' "$T/o")" = "merge,release,run,suite" ] && ok "move-check --json: the kinds of what would be lost" || no "move-check --json lost: $(cat "$T/o")"
for st in signed push-attempted; do
  rm -rf "$A/s/busy" "$A/s/conflicts" "$A/s/local-runs.jsonl"; echo "{\"schema\":2,\"state\":\"$st\"}" > "$A/s/finish-intent/app-hotfix-1.0.1.json"; rm -f "$A/s/finish-intent/app-release-1.1.0.json"
  run SA "$DA" lead move-check --project app; rc=$?
  [ "$rc" = 1 ] && grep -q "the hotfix 1.0.1 is $st" "$T/o" && ok "move-check: a hotfix $st would be lost" || no "move-check $st: rc=$rc $(out)"
done
rm -f "$A/s/finish-intent/app-hotfix-1.0.1.json"
# L6: an open request for the owner's signature (release sign-tag --request, release sign --request) is lost by a move: the step that takes the
# signature in is named (with --hotfix for a hotfix's finish), and a bundle does not carry the requests. N1: a request is open only while the record
# the verb taking its signature in reads holds it unused and unexpired (the tag's: .request of the finish's record, state prepared; the release
# files': STATE/release/PROJECT-VERSION.sign-request.json); a directory with no such record is no open request
mkdir -p "$A/s/sign-requests/app-1.1.0-tag" "$A/s/sign-requests/app-1.1.0-files" "$A/s/sign-requests/app-1.0.2-tag" "$A/s/sign-requests/other-1.1.0-tag" "$A/s/release"
TREQ='{"kind":"release-tag","payload_sha256":"00","expires":"2999-01-01T00:00:00Z"}'
echo "{\"schema\":2,\"state\":\"prepared\",\"request\":$TREQ}" > "$A/s/finish-intent/app-release-1.1.0.json"
echo "{\"schema\":2,\"state\":\"prepared\",\"request\":$TREQ}" > "$A/s/finish-intent/app-hotfix-1.0.2.json"
echo "{\"schema\":2,\"state\":\"prepared\",\"request\":$TREQ}" > "$A/s/finish-intent/other-release-1.1.0.json"
echo '{"payload_sha256":"00","expires":"2999-01-01T00:00:00Z"}' > "$A/s/release/app-1.1.0.sign-request.json"
takes() { jq -r '[.lost[] | select(.kind == "release") | .next | select(startswith("take the signature in"))] | sort | join(";")' "$T/o"; }
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$rc" = 1 ] && [ "$(takes)" \
  = "take the signature in first: qargi release sign 1.1.0 --signature FILE;take the signature in first: qargi release sign-tag 1.0.2 --hotfix --signature FILE;take the signature in first: qargi release sign-tag 1.1.0 --signature FILE" ] \
  && jq -e '[.lost[].what] | map(test("state/sign-requests/app-1.1.0-tag")) | any' "$T/o" >/dev/null \
  && jq -e '[.left_out[].what] | index("state/sign-requests") != null' "$T/o" >/dev/null \
  && ok "move-check (L6): an open request for the owner's signature of a tag or of the release files would be lost, with the verb that takes the signature in; a bundle does not carry it" \
  || no "L6 move-check: rc=$rc $(out)"
run SA "$DA" lead move-check --project app; rc=$?
[ "$rc" = 1 ] && grep -qF 'qargi release sign-tag 1.1.0 --signature FILE' "$T/o" && ok "move-check (L6): the text names the step too" || no "L6 move-check text: rc=$rc $(out)"
# N1: used (used_at), expired, past prepared, of another kind, or with no record: no request is open, though its directory is there
jq '.used_at = "2026-01-01T00:00:00Z"' "$A/s/release/app-1.1.0.sign-request.json" > "$T/r" && mv "$T/r" "$A/s/release/app-1.1.0.sign-request.json"
jq '.request.expires = "2001-01-01T00:00:00Z"' "$A/s/finish-intent/app-release-1.1.0.json" > "$T/r" && mv "$T/r" "$A/s/finish-intent/app-release-1.1.0.json"
jq '.state = "signed"' "$A/s/finish-intent/app-hotfix-1.0.2.json" > "$T/r" && mv "$T/r" "$A/s/finish-intent/app-hotfix-1.0.2.json"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$(takes)" = "" ] && ok "move-check (N1): a used request of the release files, an expired tag request and one of a finish past prepared are not open" || no "N1 closed: $(jq -c .lost "$T/o")"
jq '.request.expires = "2999-01-01T00:00:00Z" | .request.used_at = "2026-01-01T00:00:00Z"' "$A/s/finish-intent/app-release-1.1.0.json" > "$T/r" && mv "$T/r" "$A/s/finish-intent/app-release-1.1.0.json"
jq '.state = "prepared" | .request.kind = "release-files"' "$A/s/finish-intent/app-hotfix-1.0.2.json" > "$T/r" && mv "$T/r" "$A/s/finish-intent/app-hotfix-1.0.2.json"
rm -f "$A/s/release/app-1.1.0.sign-request.json"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$(takes)" = "" ] && ok "move-check (N1): a tag request taken in (used_at), a request of another kind and a directory with no record are not open" || no "N1 closed 2: $(jq -c .lost "$T/o")"
echo '{"payload_sha256":' > "$A/s/release/app-1.1.0.sign-request.json"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$rc" = 1 ] && jq -e '[.lost[] | select(.kind == "release") | .what | select(startswith("not checked: the record of the request for the owner'"'"'s signature in state/sign-requests/app-1.1.0-files cannot be read (app-1.1.0.sign-request.json is not JSON)"))] | length == 1' "$T/o" >/dev/null \
  && ok "move-check (N1): a request whose record cannot be read is not checked, and that is a loss (exit 1), never nothing" || no "N1 unread: rc=$rc $(jq -c .lost "$T/o")"
rm -rf "$A/s/sign-requests" "$A/s/finish-intent/app-hotfix-1.0.2.json" "$A/s/finish-intent/app-release-1.1.0.json" "$A/s/finish-intent/other-release-1.1.0.json" "$A/s/release/app-1.1.0.sign-request.json"
# N8: the project's name is split off exactly (the name, a hyphen, then a version as qargi release takes it): the records of a project app-web
# are none of app's, though they begin with app-
mkdir -p "$A/s/sign-requests/app-web-1.1.0-files" "$A/s/sign-requests/app-web-1.1.0-tag"
echo "{\"schema\":2,\"state\":\"prepared\",\"request\":$TREQ}" > "$A/s/finish-intent/app-web-release-1.1.0.json"
echo '{"payload_sha256":"00","expires":"2999-01-01T00:00:00Z"}' > "$A/s/release/app-web-1.1.0.sign-request.json"
echo '{"token":"abcd00000000","approval":{"words":"the owner: cut 1.3.0"},"steps":["sign","tag"],"done":{}}' > "$A/s/release/app-web-1.3.0.cut.json"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$rc" = 0 ] && jq -e '[.lost[] | select(.kind == "release")] | length == 0' "$T/o" >/dev/null \
  && ok "move-check (N8): a release, a request and a cut of the project app-web are none of the project app's" || no "N8 exact name: rc=$rc $(jq -c .lost "$T/o")"
rm -rf "$A/s/sign-requests" "$A/s/finish-intent/app-web-release-1.1.0.json" "$A/s/release/app-web-1.1.0.sign-request.json" "$A/s/release/app-web-1.3.0.cut.json"
# what the repository holds that a bundle does not carry, an approved cut not finished, a tier and the ledger outside
echo '{"token":"abcd00000000","approval":{"words":"the owner: cut 1.2.0"},"steps":["sign","tag","push"],"done":{"sign":"x"}}' > "$A/s/release/app-1.2.0.cut.json"
echo dirty > "$R/dirty.txt"
git -C "$R" update-ref --create-reflog -m "WIP on master" refs/stash "$(git -C "$R" rev-parse master)"
git -C "$R" tag local-only master
git -C "$R" update-ref refs/check-record/1/x "$(git -C "$R" rev-parse master)"
U=$T/up; git clone -q "$ORIGIN" "$U"; git -C "$U" checkout -q develop; echo u > "$U/u.txt"; git -C "$U" add -A; git -C "$U" commit -q -m up
git -C "$U" push -q origin develop 2>/dev/null
mkdir -p "$T/outside-mem" "$T/ledger"
jq --arg m "$T/outside-mem" '.memory = {tiers: {shared: {path: $m}}}' "$T/answers.keep" > "$A/c/projects/app.json"
run env GATE_LEDGER="$T/ledger" HOME="$A/home" QARGI_CONF="$A/c" QARGI_STATE="$A/s" "$DA" lead move-check --project app --json; rc=$?
kinds=$(jq -r '[.lost[].kind] | sort | join(",")' "$T/o" 2>/dev/null)
[ "$rc" = 1 ] && [ "$kinds" = "dirty,ledger,memory,ref,release,remote,stash,tag" ] && ok "move-check: an approved cut not finished, uncommitted changes, a stash, a local tag, another ref, a stale remote-tracking ref, a tier and a ledger outside" || no "move-check losses: rc=$rc $kinds $(out | head -30)"
jq -e '.lost[] | select(.kind == "remote") | .what | test("origin/develop is stale")' "$T/o" >/dev/null && jq -e '.lost[] | select(.kind == "release") | .what | test("1.2.0 has steps not done \\(tag, push\\)")' "$T/o" >/dev/null \
  && ok "move-check: names the stale ref and the cut's steps not done" || no "move-check names: $(jq -c .lost "$T/o")"
git -C "$R" remote set-url origin "$T/no-such-remote.git"
run SA "$DA" lead move-check --project app --json; rc=$?
[ "$rc" = 1 ] && jq -e '.lost[] | select(.kind == "remote") | .what | test("cannot be asked")' "$T/o" >/dev/null && ok "move-check: a remote that cannot be asked" || no "move-check remote: rc=$rc $(out)"
cp "$T/answers.keep" "$A/c/projects/app.json"; rm -f "$R/dirty.txt"
run SA "$DA" lead state export --out "$X/noremote" --project app; rc=$?
[ "$rc" = 0 ] && grep -q 'could not be asked' "$T/e" && jq -e '.remote.verified == false and (.left_out | map(.what) | map(test("prerequisites against the remote")) | any)' "$X/noremote/manifest.json" >/dev/null \
  && ok "export: a remote that cannot be asked is said (remote.verified false, left_out, a note)" || no "export no remote: rc=$rc $(out | tail -3)"

[ $fail = 0 ] && echo "all lead state tests passed" || echo "lead state tests FAILED"
exit $fail
