#!/usr/bin/env bash
# qargi project remove NAME: retire a project behind a plan token. The plan changes nothing; the apply removes the project's stored answers, its members
# (member file, copy of the render, entry in agents.json) and its approved verify.environment declaration, and nothing else: other projects stay byte
# for byte and the repository is touched only through a member file inside the checkout (a runtime with link none), never a ref or another file. It
# refuses (exit 2, nothing changed, the one command that clears it) for an unknown project, an open feature, an open run, a live marshal lease, an open
# release cut, a linked work tree, a cloud binding, a registered instance and a source that cannot be read; in a member run and under a coordinator
# label too. A token stays good after a refusal. The apply scans again, writes its audit line first and says where it stopped. Hermetic: scratch
# home, conf and state; a runtime defined by data alone.
# Run: tests/test_project_remove.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; HANDSEAL=$PWD/tests/handseal.py; SE=$PWD/lib/suite_env.py
trap 'kill_bg; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export HOME=$T/home QARGI_CONF=$T/c QARGI_STATE=$T/s GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
mkdir -p "$HOME" "$T/c/projects" "$T/s"
cd "$T" || exit 1   # a member run is told by the working directory: the checks below must not depend on where the suite was started

# a runtime defined by data alone: members as TOML files linked one by one into the checkout (entry-symlinks), memory in a directory of the home
LIB=$T/c/packs/providers/fakelink; mkdir -p "$LIB"
jq -n '{schema:2, kind:"provider", provider:"fakelink", family:null, surface:"local",
  models:{pattern:"^fake-[a-z0-9.-]+$", tiers:{"*":{model:"fake-m", alias:null, verified_on:null, source:"test"}}, effort:{low:"l", medium:"m", high:"h", xhigh:null, max:null}},
  resources:{agents:{project_dir:".fake/agents", user_dir:"~/.fake/agents", items:"file-per-item", ext:".toml", link:{project:"entry-symlinks", user:"none"}},
             memory:{user_dir:"~/.fake/mem/{checkout_key}", checkout_key:"sha256-16", link:{user:"dir-symlink"}}},
  agents:{reserved_names:["fake-builtin"]},
  renderers:{agent:{engine:"map", format:"toml", path:"{name}.toml", fields:[
    {from:"name", to:"name", refuse_if_missing:true}, {from:"description", to:"description"},
    {from:"model", to:"model", refuse_if_missing:true}, {from:"effort", to:"effort", resolve:"effort"},
    {from:"tools", to:"tools", tool_map:{shell:"sh", read:"cat", edit:"ed", write:"tee"}}, {from:"class", to:"mode"},
    {from:"body", to:"prompt"}]}},
  dispatch:{mode:"in-session"}, barrier:{kind:"none"}}' > "$LIB/definition.json"
python3 -I "$HANDSEAL" "$LIB"                             # a library pack counts only once sealed

lproj() { # NAME REPO: stored answers of a project on the runtime above
  jq -n --arg p "$1" --arg r "$2" '{schema:1,project:$p,repo:{url:"https://github.com/example/x",path:$r,long_lived:["master","develop"]},
    roles:{build:{base:"develop",push:{mode:"none"}}},models:{provider:"fakelink"},memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/$1.json"
}
for p in alpha beta; do make_repo "$T/r$p"; lproj "$p" "$T/r$p"; done
$DA agent add forge --roles build --project alpha >/dev/null 2>&1 && $DA agent add scribe --roles write --project alpha >/dev/null 2>&1 \
  && $DA agent add smith --roles build --project beta >/dev/null 2>&1 && ok "setup: alpha has two members, beta one" || no "setup: agent add"
AM=$T/s/render/alpha/fakelink.agents; BM=$T/s/render/beta/fakelink.agents
python3 -I "$SE" approved set alpha '{"fds":"ci-like"}' --by test --state "$T/s" >/dev/null
python3 -I "$SE" approved set beta '{"fds":"ci-like"}' --by test --state "$T/s" >/dev/null
[ -f "$AM/forge.toml" ] && [ -f "$T/c/agents/alpha/forge.toml" ] && [ -f "$BM/smith.toml" ] && ok "setup: the members' files and the copies of their renders are there" || no "setup files: $(ls -R "$T/s/render" "$T/c/agents")"

# what must not move: every file of conf and state that is not alpha's (the files that hold both are compared by their beta part), the repositories
beta_part() { jq -S '.projects.beta' "$T/c/agents.json"; jq -S '.projects.beta' "$T/s/verify-env.json"; }
others() { # a fingerprint of everything that is not alpha's and not a plan record or the audit log
  ( cd "$T" && find c s -type f ! -path 'c/projects/alpha.json' ! -path 'c/agents/alpha/*' ! -path 's/render/alpha/*' ! -path 's/plans/*' ! -name audit.log ! -name '*.lock' \
      ! -name agents.json ! -name verify-env.json -print0 | sort -z | xargs -0 sha256sum; beta_part ) | sha256sum
}
alpha_all() { # the whole of alpha: its answers, member files, copies, the two shared files and its repository (refs, HEAD, tree)
  ( cd "$T" && { find c s -type f ! -path 's/plans/*' ! -name audit.log ! -name '*.lock' -print0 | sort -z | xargs -0 sha256sum; }
    git -C "$T/ralpha" for-each-ref; git -C "$T/ralpha" symbolic-ref -q HEAD; git -C "$T/ralpha" status --porcelain
    find "$T/ralpha" -path "$T/ralpha/.git" -prune -o -type f -print0 | sort -z | xargs -0 -r sha256sum; find "$T/ralpha" -path "$T/ralpha/.git" -prune -o -type l -print | sort ) | sha256sum
}
repo_state() { git -C "$1" for-each-ref; git -C "$1" symbolic-ref -q HEAD; git -C "$1" status --porcelain; git -C "$1" worktree list; }
refused() { # NAME... : the last command exited 2 with these words (the refusal code first) on its standard error
  local rc=$1 w; shift
  [ "$rc" = 2 ] || return 1
  for w in "$@"; do grep -qF -- "$w" "$T/e" || { echo "missing '$w' in: $(cat "$T/e")"; return 1; }; done
}
run() { "$@" >"$T/o" 2>"$T/e"; }

# --- the plan: it names what the apply removes and changes nothing
before=$(alpha_all); b_others=$(others); repo0=$(repo_state "$T/ralpha")
run "$DA" project remove alpha; rc=$?
tok0=$(tokof)
{ [ $rc = 0 ] && [ -n "$tok0" ] && grep -q "^remove project alpha" "$T/o" && grep -qF "$T/c/projects/alpha.json" "$T/o" && grep -q "forge (build)" "$T/o" && grep -q "scribe (write)" "$T/o" \
  && grep -qF "$AM/forge.toml" "$T/o" && grep -qF "$T/c/agents/alpha/forge.toml" "$T/o" && grep -q "approved verify.environment declaration" "$T/o" && grep -q "not touched: the repository" "$T/o" \
  && ! grep -qw smith "$T/o" && ! grep -qw beta "$T/o"; } && ok "the plan names the answers, each member with its file and copy, and the approved declaration; it names nothing of another project" || no "plan: rc=$rc $(out)"
[ "$before" = "$(alpha_all)" ] && ok "the plan changes nothing: no file of conf or state, no ref, no file of the repository" || no "the plan changed something"
run "$DA" plan show "$tok0"; grep -q "project remove" "$T/o" && grep -q "^target: alpha answers" "$T/o" && ok "qargi plan show keeps the plan: the verb and the target alpha answers" || no "plan show: $(out)"
run "$DA" project remove alpha --plan "$tok0"; rc=$?
[ $rc = 0 ] && [ "$(tokof)" = "$tok0" ] && [ "$before" = "$(alpha_all)" ] && ok "--plan without --approved is only the plan again (the same token)" || no "plan with --plan: rc=$rc $(out)"
run "$DA" project remove alpha --approved go; rc=$?
{ [ $rc = 1 ] && grep -q "plan-missing" "$T/e" && [ "$before" = "$(alpha_all)" ]; } && ok "--approved without --plan is refused (plan-missing), nothing changed" || no "no plan: rc=$rc $(out)"
run "$DA" project remove alpha --plan 000000000000 --approved go; rc=$?
{ [ $rc = 1 ] && grep -q "plan-stale" "$T/e" && [ "$before" = "$(alpha_all)" ]; } && ok "a wrong token is refused (plan-stale), nothing changed" || no "wrong token: rc=$rc $(out)"
run "$DA" project remove alpha --bogus; rc=$?
{ [ $rc = 2 ] && grep -q "unknown option --bogus" "$T/e"; } && ok "an unknown option is a usage error (exit 2)" || no "bogus option: rc=$rc $(out)"
run "$DA" project remove; rc=$?; { [ $rc = 2 ] && grep -q "remove needs a project name" "$T/e"; } && ok "no name is a usage error (exit 2): the name is asked for" || no "no name: rc=$rc $(out)"
(cd "$T/ralpha" && run "$DA" project remove); rc=$?; { [ $rc = 2 ] && grep -q "remove needs a project name" "$T/e" && ! grep -q "^remove project" "$T/o"; } && ok "inside the project's repository the name is still asked for (it is never taken from the directory)" || no "no name in the repository: rc=$rc $(out)"
run "$DA" help project remove; { grep -q "qargi project remove NAME \[OPTIONS\]" "$T/o" && ! grep -q "NAME can be left out\|PROJECT can be left out" "$T/o"; } && ok "the usage line shows NAME as a required word" || no "usage of remove: $(head -5 "$T/o")"
run "$DA" project remove Bad_Name; rc=$?; [ $rc = 2 ] && ok "a name that is not a project name is a usage error (exit 2)" || no "bad name: rc=$rc $(out)"

# --- an unknown project, for the plan and for an apply
for args in "" "--plan $tok0 --approved go"; do
  # shellcheck disable=SC2086  # the words of args are separate arguments
  run "$DA" project remove nosuch $args; rc=$?
  refused $rc "project-remove-unknown" "project remove is refused: no project named nosuch has stored answers" "qargi project list" && ! grep -q "^plan token" "$T/o" && [ "$before" = "$(alpha_all)" ] \
    && ok "an unknown project is refused (project-remove-unknown, exit 2), with no token${args:+ (the apply too)}" || no "unknown ${args:-plan}: rc=$rc $(out)"
done

# --- what holds the project: each refuses with the plan and with the apply, changes nothing, and names the one command that clears it
hold() { # LABEL CODE CLEARS...: both phases refuse with CODE and name every CLEARS word, and nothing changed
  local label=$1 code=$2 w s; shift 2
  for s in plan apply; do
    if [ $s = plan ]; then run "$DA" project remove alpha; else run "$DA" project remove alpha --plan "$tok0" --approved go; fi; rc=$?
    refused $rc "$code" "$@" && ! grep -q "^plan token" "$T/o" && [ "$before" = "$(alpha_all)" ] || { no "$label ($s): rc=$rc $(out)"; return; }
  done
  ok "$label: refused with $code in the plan and in the apply (exit 2), names $*, nothing changed"
}
# an open feature: a branch feature/* of the repository
git -C "$T/ralpha" branch feature/zed develop; before=$(alpha_all)
hold "an open feature" project-remove-feature "open feature(s): zed" "qargi feature finish FEATURE"
run "$DA" project remove alpha; grep -q "^qargi: refused \[project-remove-feature\] project remove .*zed" "$T/e" && grep -q '^qargi-refusal/1 {"code":"project-remove-feature","exit":2,"verb":"project remove","project":"alpha"' "$T/e" \
  && ok "the refusal prints the contract line (code, exit 2, verb, project) and the human line" || no "the feature refusal line: $(cat "$T/e")"
run "$DA" project remove beta; [ $? = 0 ] && ok "another project's removal does not see alpha's feature" || no "beta plan with alpha's feature: $(out)"
git -C "$T/ralpha" branch -D feature/zed >/dev/null; before=$(alpha_all)

# an open run of the lead's registry: not cleaned and not closed; a cleaned run, a closed one and another project's run hold nothing
REG=$T/s/local-runs.jsonl
jq -nc --arg r "$T/runs/qargi.aaa111" '{lifecycle:1,run:$r,slug:"x",ability:"build",base:"develop",project:"alpha",repo:"'"$T"'/ralpha"}' > "$REG"
jq -nc --arg r "$T/runs/qargi.bbb222" '{lifecycle:1,run:$r,slug:"y",ability:"build",base:"develop",project:"beta"}' >> "$REG"
before=$(alpha_all)
hold "an open run" project-remove-run "qargi.aaa111" "qargi local clean RUN"
grep -q "qargi.bbb222" "$T/e" && no "another project's run is named"
jq -c 'if .project == "alpha" then . + {cleaned:"2026-01-01T00:00:00Z"} else . end' "$REG" > "$REG.new" && mv "$REG.new" "$REG"
run "$DA" project remove alpha; [ $? = 0 ] && ok "a cleaned run holds nothing" || no "cleaned run still holds: $(out)"
jq -c 'if .project == "alpha" then del(.cleaned) + {closed:"2026-01-01T00:00:00Z"} else . end' "$REG" > "$REG.new" && mv "$REG.new" "$REG"
run "$DA" project remove alpha; [ $? = 0 ] && ok "a closed run (local close --applied-by-am) holds nothing" || no "closed run still holds: $(out)"
jq -nc --arg r "$T/runs/qargi.ccc333" '{lifecycle:1,run:$r,slug:"z",ability:"build",base:"develop",project:"",repo:"'"$T"'/ralpha"}' >> "$REG"
before=$(alpha_all)
hold "a run of the project's repository (no project recorded)" project-remove-run "qargi.ccc333"
rm -f "$REG"; before=$(alpha_all)

# a live marshal lease: a record of a feature with a lead that renewed it less than the lease length ago; a stale one, a finished one and a record without a lead hold nothing
F=$T/s/features; mkdir -p "$F"
now=$(date -u +%Y-%m-%dT%H:%M:%SZ); old=$(date -u -d '2 hours ago' +%Y-%m-%dT%H:%M:%SZ)
jq -n --arg t "$now" '{feature:"live",project:"alpha",status:"active",lead:{id:"alice",user:"u",host:"h",since:$t},renewed_at:$t}' > "$F/alpha-live.json"
jq -n --arg t "$old" '{feature:"stale",project:"alpha",status:"active",lead:{id:"alice",user:"u",host:"h",since:$t},renewed_at:$t}' > "$F/alpha-stale.json"
jq -n --arg t "$now" '{feature:"done",project:"alpha",status:"finished",lead:{id:"alice",user:"u",host:"h",since:$t},renewed_at:$t}' > "$F/alpha-done.json"
jq -n '{feature:"unled",project:"alpha",status:"unled",lead:null}' > "$F/alpha-unled.json"
jq -n --arg t "$now" '{feature:"theirs",project:"beta",status:"active",lead:{id:"alice",user:"u",host:"h",since:$t},renewed_at:$t}' > "$F/beta-theirs.json"
before=$(alpha_all)
hold "a live marshal lease" project-remove-lease "live" "qargi marshal release FEATURE"
grep -qw "stale\|done\|unled\|theirs" "$T/e" && no "a stale, finished, unled or another project's record is named: $(cat "$T/e")"
rm -f "$F/alpha-live.json"; run "$DA" project remove alpha; [ $? = 0 ] && ok "a stale lease, a finished feature, a record with no lead and another project's lease hold nothing" || no "leases: $(out)"
printf '{"feature":"odd"' > "$F/alpha-odd.json"; before=$(alpha_all)
hold "a marshal record that cannot be read" project-remove-lease "odd"
rm -f "$F/alpha-odd.json"; before=$(alpha_all)
jq -n --arg t "$now" '{feature:"timeless",project:"alpha",status:"active",lead:{id:"alice"},renewed_at:"not a time"}' > "$F/alpha-timeless.json"; before=$(alpha_all)
hold "a lease whose renewal time cannot be read" project-remove-lease "timeless"
rm -f "$F/alpha-timeless.json"; before=$(alpha_all)

# an open release cut: a cut record with no finish step; a finished one and another project's hold nothing
R=$T/s/release; mkdir -p "$R"
jq -n '{schema:1,project:"alpha",version:"9.9.9",steps:["start","push","finish"],done:{start:{at:"2026-01-01T00:00:00Z"}}}' > "$R/alpha-9.9.9.cut.json"
jq -n '{schema:1,project:"alpha",version:"9.9.8",steps:["start","finish"],done:{start:{at:"x"},finish:{at:"y"}}}' > "$R/alpha-9.9.8.cut.json"
jq -n '{schema:1,project:"beta",version:"9.9.7",steps:["start","finish"],done:{start:{at:"x"}}}' > "$R/beta-9.9.7.cut.json"
echo '{}' > "$R/alpha-9.9.9.after.json"
before=$(alpha_all)
hold "an open release cut" project-remove-release "9.9.9" "qargi release finish VERSION"
grep -qw "9.9.8\|9.9.7" "$T/e" && no "a finished cut or another project's cut is named"
jq '.done.finish = {at:"z"}' "$R/alpha-9.9.9.cut.json" > "$R/x" && mv "$R/x" "$R/alpha-9.9.9.cut.json"
run "$DA" project remove alpha; [ $? = 0 ] && ok "a cut that reached finish holds nothing" || no "finished cut still holds: $(out)"
rm -f "$R"/alpha-* "$R"/beta-*; before=$(alpha_all)

# a registered instance: an entry of instances.json named alpha-...; another project's holds nothing
echo '{"alpha-worker":{"location":"cloud"},"beta-worker":{"location":"cloud"},"alphabet-worker":{"location":"cloud"}}' > "$T/c/instances.json"
before=$(alpha_all)
hold "a registered instance" project-remove-instances "alpha-worker" "qargi instances remove INSTANCE"
grep -q "beta-worker\|alphabet" "$T/e" && no "another project's instance is named"
echo '{"beta-worker":{"location":"cloud"},"alphabet-worker":{"location":"cloud"}}' > "$T/c/instances.json"
run "$DA" project remove alpha; [ $? = 0 ] && ok "an instance of another project (also one whose name starts like the project's) holds nothing" || no "other instances hold: $(out)"
echo '{}' > "$T/c/instances.json"; before=$(alpha_all)

# a linked work tree: the checkout and a work tree of the repository; project link records nothing, so the links are what is found
tokplan() { sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'; }
mkdir -p "$HOME/.qargi/memory/projects/alpha"; echo note > "$HOME/.qargi/memory/projects/alpha/a.md"
(cd "$T/ralpha" && t=$($DA project link alpha | tokplan) && $DA project link alpha --plan "$t" --approved test >/dev/null 2>&1); [ -L "$T/ralpha/.fake/agents/forge.toml" ] && ok "setup: the checkout of alpha is linked" || no "setup link: $(ls -A "$T/ralpha")"
before=$(alpha_all)
hold "a linked checkout" project-remove-linked "$T/ralpha" "qargi project unlink NAME"
(cd "$T/ralpha" && t=$($DA project unlink alpha | tokplan) && $DA project unlink alpha --plan "$t" --approved test >/dev/null 2>&1)
git -C "$T/ralpha" status --porcelain | grep -q . && no "the repository is not clean after the unlink: $(git -C "$T/ralpha" status --porcelain)"
run "$DA" project remove alpha; [ $? = 0 ] && ok "after project unlink nothing holds it" || no "after unlink: $(out)"
git -C "$T/ralpha" worktree add -q -b wt-branch "$T/wt" develop
(cd "$T/wt" && t=$($DA project link alpha --resource agents | tokplan) && $DA project link alpha --resource agents --plan "$t" --approved test >/dev/null 2>&1); [ -L "$T/wt/.fake/agents/forge.toml" ] && ok "setup: a work tree of the repository is linked" || no "setup wt link: $(ls -A "$T/wt")"
before=$(alpha_all)
hold "a linked work tree of the repository" project-remove-linked "$T/wt" "qargi project unlink NAME"
(cd "$T/wt" && t=$($DA project unlink alpha | tokplan) && $DA project unlink alpha --plan "$t" --approved test >/dev/null 2>&1)
git -C "$T/ralpha" worktree remove --force "$T/wt"; git -C "$T/ralpha" branch -D wt-branch >/dev/null
run "$DA" project remove alpha; [ $? = 0 ] && ok "after the work tree is unlinked nothing holds it" || no "after wt unlink: $(out)"
rm -rf "$HOME/.qargi/memory/projects/alpha" "$HOME/.fake"; before=$(alpha_all)

# several holds: the first is the refusal, a note names the rest
git -C "$T/ralpha" branch feature/two develop
jq -nc --arg r "$T/runs/qargi.ddd444" '{lifecycle:1,run:$r,slug:"x",ability:"build",base:"develop",project:"alpha"}' > "$REG"
echo '{"alpha-reviewer":{"location":"cloud"}}' > "$T/c/instances.json"
run "$DA" project remove alpha; rc=$?
{ refused $rc "project-remove-feature" "two" && grep -q "note: also held: run, instances" "$T/e"; } && ok "with several holds the first is the refusal (feature) and a note names the others (run, instances)" || no "several holds: rc=$rc $(out)"
git -C "$T/ralpha" branch -D feature/two >/dev/null; rm -f "$REG"; echo '{}' > "$T/c/instances.json"; before=$(alpha_all)

# what cannot be read holds the project (project-remove-unreadable): a source that is there and fails is never "nothing holds it"; one that is not there holds nothing
unread() { # LABEL WORDS...: both phases refuse with project-remove-unreadable naming every word, no plan token, no "nothing holds it back", nothing changed
  local label=$1 s; shift
  for s in plan apply; do
    if [ $s = plan ]; then run "$DA" project remove alpha; else run "$DA" project remove alpha --plan "$tok0" --approved go; fi; rc=$?
    refused $rc "project-remove-unreadable" "could not be read" "$@" && ! grep -q "^plan token\|nothing holds it back" "$T/o" && [ "$before" = "$(alpha_all)" ] || { no "$label ($s): rc=$rc $(out)"; return; }
  done
  ok "$label: refused with project-remove-unreadable in the plan and in the apply (exit 2), names $*, nothing changed"
}
cp "$T/c/projects/alpha.json" "$T/alpha.json.keep"
printf '{"schema":1,"project":' > "$T/c/projects/alpha.json"; before=$(alpha_all)
unread "stored answers that are not JSON" "$T/c/projects/alpha.json" "qargi project validate alpha"
printf '["not","an","object"]\n' > "$T/c/projects/alpha.json"; before=$(alpha_all)
unread "stored answers that are not an object" "$T/c/projects/alpha.json" "qargi project validate alpha"
cp "$T/alpha.json.keep" "$T/c/projects/alpha.json"
printf '{oops' > "$T/c/instances.json"; before=$(alpha_all)
unread "an instances.json that is not JSON" "$T/c/instances.json" "qargi instances list"
echo '{}' > "$T/c/instances.json"
mkdir "$REG"; before=$(alpha_all)
unread "a registry of runs that cannot be read" "$REG" "qargi local list"
rmdir "$REG"; printf '{"run":"%s","project":"beta"}\nthis is not json\n' "$T/runs/qargi.eee555" > "$REG"; before=$(alpha_all)
unread "a registry line that is not JSON" "1 line(s) of the registry are not JSON" "$REG"
rm -f "$REG"
mv "$T/s/features" "$T/s/features.keep"; echo x > "$T/s/features"; before=$(alpha_all)
unread "a directory of marshal records that cannot be listed" "$T/s/features" "qargi marshal status --project alpha"
rm -f "$T/s/features"; mv "$T/s/features.keep" "$T/s/features"
mv "$T/s/release" "$T/s/release.keep"; echo x > "$T/s/release"; before=$(alpha_all)
unread "a directory of release cuts that cannot be listed" "$T/s/release" "qargi release status --project alpha"
rm -f "$T/s/release"; mv "$T/s/release.keep" "$T/s/release"; before=$(alpha_all)
# a plan of project unlink that fails is not "nothing linked": a library definition that changed after it was sealed makes the plan exit 1, and the link it could not read is not forgotten
(cd "$T/ralpha" && t=$($DA project link alpha | tokplan) && $DA project link alpha --plan "$t" --approved test >/dev/null 2>&1); [ -L "$T/ralpha/.fake/agents/forge.toml" ] && ok "setup: the checkout of alpha is linked again" || no "setup link (2): $(ls -A "$T/ralpha")"
cp "$LIB/definition.json" "$T/def.keep"; jq '.agents.reserved_names = ["fake-builtin", "other"]' "$T/def.keep" > "$LIB/definition.json"
before=$(alpha_all)
unread "a link whose plan cannot be made (the sealed definition changed)" "the plan of project unlink failed (status 1)" "$T/ralpha" "run qargi project unlink alpha inside"
cp "$T/def.keep" "$LIB/definition.json"
run "$DA" project remove alpha; rc=$?
{ refused $rc "project-remove-linked" "$T/ralpha"; } && ok "with the definition as sealed the link is found again (project-remove-linked)" || no "linked after restore: rc=$rc $(out)"
(cd "$T/ralpha" && t=$($DA project unlink alpha | tokplan) && $DA project unlink alpha --plan "$t" --approved test >/dev/null 2>&1)
rm -rf "$HOME/.fake"; before=$(alpha_all)
# git in the repository fails: a shim that stands for a repository whose refs cannot be read (every other git command is the real one)
REALGIT=$(command -v git); mkdir "$T/shim"
printf '#!/bin/sh\nfor a in "$@"; do case $a in for-each-ref|worktree) exit 128;; esac; done\nexec %s "$@"\n' "$REALGIT" > "$T/shim/git"; chmod +x "$T/shim/git"
PATH=$T/shim:$PATH run "$DA" project remove alpha; rc=$?
refused $rc project-remove-unreadable "could not be read" "for-each-ref" "worktree list" && ! grep -q "^plan token\|nothing holds it back" "$T/o" && [ "$before" = "$(alpha_all)" ] \
  && ok "git that fails in the repository (for-each-ref, worktree list): refused with project-remove-unreadable, no plan" || no "git fails: rc=$rc $(out)"
PATH=$T/shim:$PATH run "$DA" project remove alpha --plan "$tok0" --approved go; rc=$?
refused $rc project-remove-unreadable "for-each-ref" && [ "$before" = "$(alpha_all)" ] && ok "the same in the apply: refused, nothing changed" || no "git fails (apply): rc=$rc $(out)"
# a repository path that is not a repository has no feature and no work tree: nothing there fails to be read
mkdir "$T/notrepo"; jq --arg r "$T/notrepo" '.repo.path = $r' "$T/alpha.json.keep" > "$T/c/projects/alpha.json"
PATH=$T/shim:$PATH run "$DA" project remove alpha; rc=$?
{ [ $rc = 0 ] && ! grep -q "could not be read" "$T/e"; } && ok "a repository path that is not a repository holds nothing (and git is not asked)" || no "not a repository: rc=$rc $(out)"
cp "$T/alpha.json.keep" "$T/c/projects/alpha.json"; before=$(alpha_all)
# a git that takes too long, and a plan of project unlink that cannot run, are things that could not be read too (the clock and the process are replaced inside a copy of the module)
printf '#!/bin/sh\nsleep 5\n' > "$T/shim/git"
python3 -I - "${DA%/bin/qargi}/lib" "$T/ralpha" "$T/shim" <<'PYEOF' && ok "a git that takes too long, or a plan of project unlink that does not run, is reported as unreadable" || no "timeout/OSError unit checks"
import os, subprocess, sys
sys.path.insert(0, sys.argv[1])
import project_remove as PR
repo, shim = sys.argv[2], sys.argv[3]
os.environ["PATH"] = shim + os.pathsep + os.environ["PATH"]
PR.GIT_TIMEOUT = 1
conf = os.path.dirname(repo) + "/c"
bad = PR.Unreadable()
assert PR.instances(conf, "alpha", bad) == [] and not bad.items
open(conf + "/instances.json", "w").write("[1]\n")      # not an object (the help of the command line cannot read it either, so it is tried here)
assert PR.instances(conf, "alpha", bad) == [] and len(bad.items) == 1 and "instances.json" in bad.items[0][0], bad.items
open(conf + "/instances.json", "w").write("{}\n")
bad = PR.Unreadable()
assert PR.features(repo, bad) == [] and len(bad.items) == 1 and "for-each-ref" in bad.items[0][0] and "took over 1 s" in bad.items[0][0], bad.items
real = subprocess.run
os.environ["PATH"] = os.environ["PATH"].split(os.pathsep, 1)[1]      # the real git again for the work trees
for exc in (subprocess.TimeoutExpired("x", 1), OSError("no interpreter")):
    def boom(*a, **k):
        if a and isinstance(a[0], list) and a[0][0] == "git":
            return real(*a, **k)
        raise exc
    PR.subprocess.run = boom
    bad = PR.Unreadable()
    assert PR.linked("alpha", repo, bad) == [] and len(bad.items) >= 1 and "project unlink" in bad.items[0][0] and "run qargi project unlink alpha inside" in bad.items[0][1], bad.items
PYEOF
rm -rf "$T/shim" "$T/notrepo"; before=$(alpha_all)
# the copy of a member's render is a file under the project's agents directory: a path of `.`, `x/.`, `a//b` or `x/` names no file there and is no copy of ours (the apply's own check says the same)
mkdir -p "$T/unitconf"
printf '{"projects":{"zz":{"a":{"file":"","render":{"path":"."}},"b":{"file":"","render":{"path":"x/."}},"c":{"file":"","render":{"path":"a//b"}},"d":{"file":"","render":{"path":"x/"}},"e":{"file":"","render":{"path":"ok.toml"}}}}}\n' > "$T/unitconf/agents.json"
python3 -I - "${DA%/bin/qargi}/lib" "$T/unitconf" <<'PYEOF' && ok "a render path of '.', 'x/.', 'a//b' or 'x/' is no copy (only 'ok.toml' is)" || no "render path unit check"
import sys
sys.path.insert(0, sys.argv[1])
import project_remove as PR
ms, _ = PR.members_of(sys.argv[2], "zz", "")
got = {m["name"]: m["copy"] for m in ms}
assert [n for n, c in got.items() if c] == ["e"], got
PYEOF
rm -rf "$T/unitconf"
# an open feature is found whatever a tag of the same name does to the short name of its branch (feature/x and a tag feature/x: git says heads/feature/x)
git -C "$T/ralpha" branch feature/amb develop; git -C "$T/ralpha" tag feature/amb develop; before=$(alpha_all)
hold "a feature branch hidden by a tag of the same name" project-remove-feature "amb"
git -C "$T/ralpha" tag -d feature/amb >/dev/null; git -C "$T/ralpha" branch -D feature/amb >/dev/null; before=$(alpha_all)

# a project on the shared refs backend: its leases are in refs of the remote, not in the records of this machine (state/features), so the switch file holds it
mkdir -p "$T/s/marshal"; printf '{"backend":"refs","remote":"origin","words":"test"}\n' > "$T/s/marshal/alpha.enabled"; before=$(alpha_all)
unread "a project on the shared refs backend (the switch file is there)" "$T/s/marshal/alpha.enabled" "shared refs backend" "qargi marshal disable --project alpha" "qargi marshal release FEATURE --project alpha"
printf '{"backend":"refs"' > "$T/s/marshal/alpha.enabled"; before=$(alpha_all)
unread "a switch file that cannot be read holds it too" "$T/s/marshal/alpha.enabled" "qargi marshal disable --project alpha"
printf '{"backend":"local"}\n' > "$T/s/marshal/alpha.enabled"; printf 'principal ssh-ed25519 AAAA\n' > "$T/s/marshal/alpha.signers"; printf '{"remote":"origin","fetched_at":null}\n' > "$T/s/marshal/alpha.remote"
run "$DA" project remove alpha; rc=$?
{ [ $rc = 0 ] && grep -qF "stays: $T/s/marshal/alpha.enabled" "$T/o" && grep -qF "stays: $T/s/marshal/alpha.signers" "$T/o" && grep -qF "stays: $T/s/marshal/alpha.remote" "$T/o" && grep -q "^plan token" "$T/o"; } \
  && ok "a switch of the local backend holds nothing; the plan lists the switch, the remote stamp and the allowed signers as staying" || no "local switch: rc=$rc $(out)"
rm -f "$T/s/marshal/alpha.enabled" "$T/s/marshal/alpha.signers" "$T/s/marshal/alpha.remote"; run "$DA" project remove alpha; ! grep -q "stays:" "$T/o" && ok "no marshal file, no stays line" || no "stays lines without files: $(out)"
before=$(alpha_all)

# a cloud binding: it is an answer of the project, so it is tried on a project of its own
lproj gamma "$T/ralpha"; jq '.cloud = {profile:"p1", workspace_id:"wrkspc_01ABCDEFGHIJK"}' "$T/c/projects/gamma.json" > "$T/g" && mv "$T/g" "$T/c/projects/gamma.json"
g0=$(sha256sum "$T/c/projects/gamma.json")
run "$DA" project remove gamma; rc=$?
{ refused $rc "project-remove-cloud" "gamma is bound to a cloud workspace" "qargi cloud unset NAME" && [ "$g0" = "$(sha256sum "$T/c/projects/gamma.json")" ]; } && ok "a cloud binding is refused (project-remove-cloud, exit 2), naming qargi cloud unset" || no "cloud: rc=$rc $(out)"
run "$DA" cloud unset gamma; run "$DA" project remove gamma; rc=$?
{ [ $rc = 0 ] && [ -n "$(tokof)" ]; } && ok "after cloud unset the plan is made" || no "after cloud unset: rc=$rc $(out)"
# the keys whose whole-suite runs the owner accepted go with the project, so that no later project of the name inherits them; the allowed signers of the marshal stay
GS=$T/s/marshal/gamma.suite-signers; tokg=$(tokof)
printf 'hostb namespaces="qargi-suite-run/1" ssh-ed25519 AAAA\n' | tee "$GS" > "$T/s/marshal/gamma.signers"
run "$DA" project remove gamma --plan "$tokg" --approved "retire gamma"; rc=$?
{ [ $rc != 0 ] && grep -q plan-stale "$T/e" && grep -q "suite-signers" "$T/e" && [ -f "$GS" ]; } && ok "an acceptance made after the plan makes the plan stale: nothing is removed unseen" || no "stale by the suite signers: rc=$rc $(out)"
rm -f "$GS"; mkdir "$GS"; run "$DA" project remove gamma; rc=$?
{ refused $rc project-remove-unreadable "$GS"; } && ok "suite signers that cannot be read hold the removal, by name" || no "unreadable suite signers: rc=$rc $(out)"
rmdir "$GS"; cp "$T/s/marshal/gamma.signers" "$GS"; run "$DA" project remove gamma; rc=$?
{ [ $rc = 0 ] && grep -qxF "  the signers accepted for whole-suite runs on another host, removed: $GS" "$T/o" && ! grep -F "stays:" "$T/o" | grep -qF suite-signers && grep -qF "stays: $T/s/marshal/gamma.signers" "$T/o" && [ -f "$GS" ]; } \
  && ok "the plan names the suite signers as removed and the marshal's allowed signers as staying" || no "plan with suite signers: rc=$rc $(out)"
# the owner's rules for the project (qargi prefs): a rule stored after the plan makes the plan stale; rules whose removal could make qargi ask less stay, and the plan says so
GR=$T/c/preferences/projects/gamma.json; tokg=$(tokof)
run "$DA" prefs set --project gamma finish=ask; run "$DA" project remove gamma --plan "$tokg" --approved "retire gamma"; rc=$?
{ [ $rc != 0 ] && grep -q plan-stale "$T/e" && [ -f "$GR" ]; } && ok "a rule stored after the plan makes the plan stale" || no "stale by the rules: rc=$rc $(out)"
run "$DA" project remove gamma
{ grep -qF "the owner's rules for the project stay: $GR (taking finish away could make qargi ask less)" "$T/o" && grep -qF "qargi prefs unset --project gamma 'finish'" "$T/o"; } && ok "the plan says that the owner's rules stay, why, and how the owner drops them" || no "plan with rules: $(out)"
run "$DA" project remove gamma --plan "$(tokof)" --approved "retire gamma"; rc=$?
{ [ $rc = 0 ] && [ ! -e "$GS" ] && [ -f "$T/s/marshal/gamma.signers" ]; } && ok "the apply removes the suite signers and leaves the marshal's" || no "suite signers left: rc=$rc $(ls "$T/s/marshal") $(out)"
{ [ $rc = 0 ] && [ ! -e "$T/c/projects/gamma.json" ] && grep -q "removed project gamma: its stored answers and 0 member(s)" "$T/o"; } && ok "a project with no member is removed (members: none in its plan)" || no "gamma apply: rc=$rc $(out)"
jq -e 'select(.verb == "project:remove") | .approved == "retire gamma" and (.detail | startswith("gamma"))' "$T/s/audit.log" >/dev/null && ok "the audit line project:remove carries the owner's words" || no "audit: $(tail -2 "$T/s/audit.log")"
grep -q '"ask"' "$GR" && ok "the apply leaves rules that ask more" || no "rules gone: rc=$rc $(out)"
jq -e 'select(.verb == "prefs:kept") | .detail == "project=gamma finish"' "$T/s/audit.log" >/dev/null && ok "the audit line names the key that stayed, not its value" || no "audit of the rules: $(tail -3 "$T/s/audit.log")"
run "$DA" prefs show --project gamma; grep -q 'finish *held *ask *project' "$T/o" && ok "prefs show reads the rules of a removed project" || no "show after removal: $(out)"
run "$DA" prefs unset --project gamma finish; rc=$?; { [ $rc = 2 ] && grep -q 'prefs-terminal' "$T/e" && [ -f "$GR" ]; } && ok "a session cannot drop them: the owner does, at a terminal" || no "unset after removal: rc=$rc $(out)"
run "$DA" prefs set --project gamma questions=chat; rc=$?; { [ $rc = 2 ] && grep -q 'no project gamma' "$T/e"; } && ok "nothing new is stored for a removed project" || no "set after removal: rc=$rc $(out)"
lproj gamma "$T/ralpha"; run "$DA" prefs show --project gamma; grep -q 'finish *held *ask *project' "$T/o" && ok "a project stored again under the name has its rules" || no "show after a new project: $(out)"
printf '{"schema": 1, "values": {"questions": {"value": "chat", "since": "2026-01-02T03:04:05Z"}}}\n' > "$GR"; run "$DA" project remove gamma
grep -qxF "  the owner's rules for the project, removed: $GR" "$T/o" && ok "rules that ask no more than the built-in ones are named as removed" || no "plan with style rules: $(out)"
run "$DA" project remove gamma --plan "$(tokof)" --approved "retire gamma"
{ [ ! -e "$GR" ] && jq -e 'select(.verb == "prefs:remove") | .detail == "project=gamma questions"' "$T/s/audit.log" >/dev/null; } && ok "and removed, with an audit line that names the key" || no "rules left: $(out)"

# --- the apply reads again before it changes anything, writes its audit line first, and says in the audit log where it stopped
make_repo "$T/rdelta"; lproj delta "$T/rdelta"
$DA agent add rune --roles build --project delta >/dev/null 2>&1 && $DA agent add dusk --roles write --project delta >/dev/null 2>&1 && ok "setup: delta has two members" || no "setup delta: agent add"
python3 -I "$SE" approved set delta '{"fds":"ci-like"}' --by test --state "$T/s" >/dev/null
DM=$T/s/render/delta/fakelink.agents
delta_fp() { ( cd "$T" && { find c s -type f \( -path '*delta*' \) ! -name audit.log ! -name '*.lock' ! -path 's/plans/*' -print0 | sort -z | xargs -0 sha256sum; sha256sum c/agents.json s/verify-env.json; } ) | sha256sum; }
delta_audit() { jq -c --arg k "$1" 'select(.verb == "project:remove" and (.detail | startswith("delta")) and (.detail | test($k)))' "$T/s/audit.log" 2>/dev/null | wc -l; }
held_apply() { # HOLDPATH TOKEN WORDS : start the apply with the hold, return when it reached the point; the caller changes things, creates HOLDPATH.go and calls wait_apply
  rm -f "$1.reached" "$1.go"
  QARGI_TEST_REMOVE_HOLD=$1 "$DA" project remove delta --plan "$2" --approved "$3" >"$T/o" 2>"$T/e" & HPID=$!
  for _ in $(seq 100); do [ -e "$1.reached" ] && return 0; sleep 0.1; done
  return 1
}
wait_apply() { : > "$1.go"; wait "$HPID"; rc=$?; }

# a feature that appears after the plan is shown and before the first removal refuses the apply: nothing changed and no audit line begun
run "$DA" project remove delta; tokd=$(tokof); d0=$(delta_fp)
if held_apply "$T/hold1" "$tokd" "retire delta"; then
  git -C "$T/rdelta" branch -q feature/late develop; wait_apply "$T/hold1"
  { refused $rc "project-remove-feature" "late" && [ "$d0" = "$(delta_fp)" ] && [ "$(delta_audit begun)" = 0 ]; } && ok "a hold that appeared after the plan (an open feature) refuses the apply (exit 2): nothing changed, no audit line written" || no "hold after the plan: rc=$rc d=$(delta_audit begun) $(out)"
else no "the hold of the apply was not reached"; kill "$HPID" 2>/dev/null; fi
git -C "$T/rdelta" branch -D feature/late >/dev/null 2>&1; d0=$(delta_fp)

# the approved declarations are read before a member is removed: one that cannot be read leaves the members, the answers and the audit log as they were
cp "$T/s/verify-env.json" "$T/venv.keep"; run "$DA" project remove delta; tokd=$(tokof); d0=$(delta_fp)
if held_apply "$T/hold2" "$tokd" "retire delta"; then
  printf '{broken' > "$T/s/verify-env.json"; d1=$(delta_fp); wait_apply "$T/hold2"
  { [ $rc = 1 ] && grep -q "nothing of delta was removed" "$T/e" && [ "$d1" = "$(delta_fp)" ] && [ -f "$DM/rune.toml" ] && [ -f "$T/c/projects/delta.json" ] && [ "$(delta_audit begun)" = 0 ]; } \
    && ok "approved declarations that cannot be read stop the apply before any member is removed (exit 1): nothing half removed, no audit line" || no "verify-env unreadable: rc=$rc $(out)"
else no "the hold of the apply was not reached (2)"; kill "$HPID" 2>/dev/null; fi
cp "$T/venv.keep" "$T/s/verify-env.json"; d0=$(delta_fp)

# a step that fails after the audit line: the log says it began and where it stopped, the answers stay, and a second plan finishes the removal
mv "$T/c/agents/delta/rune.toml" "$T/rune.copy"; mkdir "$T/c/agents/delta/rune.toml"; : > "$T/c/agents/delta/rune.toml/in-the-way"
run "$DA" project remove delta; tokd=$(tokof)
run "$DA" project remove delta --plan "$tokd" --approved "retire delta"; rc=$?
{ [ $rc = 1 ] && grep -q "project remove stopped" "$T/e" && grep -q "the stored answers of delta are still there" "$T/e" && [ -f "$T/c/projects/delta.json" ] \
  && [ "$(delta_audit 'begun')" = 1 ] && [ "$(delta_audit 'stopped after [01] of 2 member')" = 1 ] && [ "$(delta_audit 'member\(s\)\) removed$')" = 0 ]; } \
  && ok "a removal that stops part way writes the audit line before it starts and a second one that says where it stopped; the answers stay" || no "stopped apply: rc=$rc audit=$(grep -c . "$T/s/audit.log") $(out)"
rm -rf "$T/c/agents/delta/rune.toml"; run "$DA" project remove delta; tokd=$(tokof)
run "$DA" project remove delta --plan "$tokd" --approved "retire delta, again"; rc=$?
{ [ $rc = 0 ] && [ ! -e "$T/c/projects/delta.json" ] && [ ! -e "$DM/rune.toml" ] && [ ! -e "$DM/dusk.toml" ] && [ "$(delta_audit 'member\(s\)\) removed$')" = 1 ] && jq -e '.projects | has("delta") | not' "$T/c/agents.json" >/dev/null; } \
  && ok "after the cause is cleared a new plan finishes the removal, and the log ends with the line removed" || no "second apply: rc=$rc $(out)"
before=$(alpha_all)

# a failed write of the approved declarations is no "there was none": the entry stays, so the removal stops and says so (the state directory is read-only for the apply; not testable as root)
if [ "$(id -u)" != 0 ]; then
  make_repo "$T/rtheta"; lproj theta "$T/rtheta"
  python3 -I "$SE" approved set theta '{"fds":"ci-like"}' --by test --state "$T/s" >/dev/null
  run "$DA" project remove theta; tokt=$(tokof)
  chmod 500 "$T/s"
  run "$DA" project remove theta --plan "$tokt" --approved "retire theta"; rc=$?
  chmod 700 "$T/s"
  { [ $rc = 1 ] && grep -q "project remove stopped" "$T/e" && grep -q "could not be forgotten" "$T/e" && [ -f "$T/c/projects/theta.json" ] && jq -e '.projects | has("theta")' "$T/s/verify-env.json" >/dev/null \
    && ! grep -q "^removed project" "$T/o"; } \
    && ok "a write that fails when the approved declaration is forgotten stops the removal (exit 1): no 'removed', the answers and the entry stay" || no "failed forget: rc=$rc $(out)"
  jq -e 'select(.verb == "project:remove" and (.detail | startswith("theta")) and (.detail | test("stopped after")))' "$T/s/audit.log" >/dev/null && ok "and the audit log says where it stopped" || no "failed forget audit: $(tail -2 "$T/s/audit.log")"
  run "$DA" project remove theta; tokt=$(tokof)
  run "$DA" project remove theta --plan "$tokt" --approved "retire theta, again"; rc=$?
  { [ $rc = 0 ] && [ ! -e "$T/c/projects/theta.json" ] && jq -e '.projects | has("theta") | not' "$T/s/verify-env.json" >/dev/null; } && ok "with the directory writable again a new plan finishes it and the entry is gone" || no "forget again: rc=$rc $(out)"
  before=$(alpha_all)
else ok "(running as root: the read-only state directory case is skipped)"; fi

# a rewrite of agents.json that hits the file size limit stops the removal: agents.json stays byte for byte and no temporary file is left beside it (the
# padding in beta's member keeps the rewrite over the 1 MiB limit, the other files the apply writes stay under it)
make_repo "$T/rsigma"; lproj sigma "$T/rsigma"
$DA agent add rook --roles build --project sigma >/dev/null 2>&1 || no "setup sigma: agent add"
cp "$T/c/agents.json" "$T/agents.sigma"
jq '.projects.beta.smith.pad = ("x" * 2000000)' "$T/agents.sigma" > "$T/c/agents.json"; cp "$T/c/agents.json" "$T/agents.padded"
run "$DA" project remove sigma; toks=$(tokof)
(trap '' XFSZ; ulimit -f 1024; run "$DA" project remove sigma --plan "$toks" --approved "retire sigma"); rc=$?
{ [ $rc = 1 ] && grep -q "project remove stopped: the entries of the members in $T/c/agents.json could not be removed" "$T/e" && cmp -s "$T/c/agents.json" "$T/agents.padded" \
  && [ -z "$(find "$T/c" -maxdepth 1 -name 'agents.json.tmp*')" ] && [ -f "$T/c/projects/sigma.json" ]; } \
  && ok "a rewrite of agents.json that hits the file size limit stops the removal (exit 1): agents.json is as it was, no temporary file, the answers stay" \
  || no "agents.json size limit: rc=$rc $(out); $(cmp "$T/c/agents.json" "$T/agents.padded" 2>&1); $(find "$T/c" -maxdepth 1 -name 'agents.json.tmp*')"
jq 'del(.projects.beta.smith.pad)' "$T/c/agents.json" > "$T/agents.unpadded" && cmp -s "$T/agents.unpadded" <(jq . "$T/agents.sigma") || no "(cleanup) agents.json moved beyond the padding"
cp "$T/agents.sigma" "$T/c/agents.json"; rm -f "$T"/c/agents.json.tmp*
run "$DA" project remove sigma; toks=$(tokof); run "$DA" project remove sigma --plan "$toks" --approved "retire sigma, again" || no "(cleanup) sigma: $(out)"
before=$(alpha_all)

# whether agents.json holds the project is read under its lock before anything is removed: a jq that fails on that read (a shim here) stops the apply with
# nothing removed (it used to skip the rewrite of agents.json and remove the answers, the member records left behind)
make_repo "$T/romega"; lproj omega "$T/romega"
$DA agent add wren --roles build --project omega >/dev/null 2>&1 || no "setup omega: agent add"
OF=$(jq -r '.projects.omega.wren.file' "$T/c/agents.json")
mkdir -p "$T/jqshim"
printf '#!/bin/sh\nfor a; do [ "$a" = %s ] && exit 5; done\nexec %s "$@"\n' "'.projects | has(\$p)'" "$(command -v jq)" > "$T/jqshim/jq"; chmod 755 "$T/jqshim/jq"
run "$DA" project remove omega; toko=$(tokof); cp "$T/c/agents.json" "$T/agents.omega"
PATH=$T/jqshim:$PATH run "$DA" project remove omega --plan "$toko" --approved "retire omega"; rc=$?
{ [ $rc = 1 ] && grep -q "nothing of omega was removed" "$T/e" && [ -f "$T/c/projects/omega.json" ] && [ -f "$OF" ] && cmp -s "$T/c/agents.json" "$T/agents.omega" \
  && ! jq -e 'select(.verb == "project:remove" and (.detail | startswith("omega")))' "$T/s/audit.log" >/dev/null; } \
  && ok "a failed read of whether agents.json holds the project stops the apply (exit 1) before anything is removed: answers, member file and records stay, no audit line" \
  || no "has-members read: rc=$rc $(out); member file: $(ls "$OF" 2>&1); $(jq -c '.projects.omega' "$T/c/agents.json")"
run "$DA" project remove omega; toko=$(tokof); run "$DA" project remove omega --plan "$toko" --approved "retire omega, again" || no "(cleanup) omega: $(out)"
before=$(alpha_all)

# --- the lock of the answers (projects/.NAME.lock): the removal takes it before the verify.environment lock and holds it to the end, so it waits for a change that holds it, and a
# project id that comes meanwhile waits for the removal and then finds nothing to write back (the removed project is not brought back by it)
make_repo "$T/riota"; lproj iota "$T/riota"
run "$DA" project remove iota; toki=$(tokof); LKI=$T/c/projects/.iota.lock
hold_lock "$LKI" || no "setup: the test could not hold the lock of iota"
"$DA" project remove iota --plan "$toki" --approved "retire iota" >"$T/o" 2>"$T/e" & rp=$!
if wait_lock_waiters "$LKI" 1 $rp && [ -f "$T/c/projects/iota.json" ]; then waited=waited; else waited=ran; fi
release_lock; wait $rp; rc=$?
{ [ "$waited" = waited ] && [ $rc = 0 ] && [ ! -e "$T/c/projects/iota.json" ] && grep -q "^removed project iota" "$T/o"; } \
  && ok "the removal waits for the lock another change holds (the answers stay while it waits) and then goes through" || no "remove under a held lock ($waited, rc=$rc): $(out)"
[ -e "$LKI" ] && [ ! -s "$LKI" ] && ok "the lock file stays, empty, after the removal (a waiter on a deleted lock file would not exclude the one that makes it anew)" || no "lock file after the removal: $(ls -la "$LKI" 2>&1)"

make_repo "$T/rkappa"; lproj kappa "$T/rkappa"
run "$DA" project remove kappa; tokk=$(tokof); rm -f "$T/holdk.reached" "$T/holdk.go"
QARGI_TEST_REMOVE_HOLD=$T/holdk "$DA" project remove kappa --plan "$tokk" --approved "retire kappa" >"$T/o" 2>"$T/e" & rp=$!
for _ in $(seq 100); do [ -e "$T/holdk.reached" ] && break; sleep 0.1; done
"$DA" project id kappa >"$T/oi" 2>"$T/ei" & ip=$!       # the removal is at its hold (it has the lock); the id begins now and is blocked on the lock
if wait_lock_waiters "$T/c/projects/.kappa.lock" 1 $ip && ! jq -e 'has("id")' "$T/c/projects/kappa.json" >/dev/null; then waited=waited; else waited=ran; fi
: > "$T/holdk.go"; wait $rp; rc=$?; wait $ip; irc=$?
{ [ "$waited" = waited ] && [ $rc = 0 ] && [ $irc != 0 ] && [ ! -e "$T/c/projects/kappa.json" ] && [ -z "$(cat "$T/oi")" ] && [ -z "$(find "$T/c/projects" -name '.set.*')" ]; } \
  && ok "a project id started during the removal waits for it, then fails: the removed project does not come back, no id is printed, no temporary file stays" || no "id during a removal ($waited, rc=$rc, id rc=$irc): $(cat "$T/oi" "$T/ei"; ls -a "$T/c/projects")"
[ "$irc" = 2 ] && grep -qF "project-remove-unknown" "$T/ei" && grep -qF "project id is refused: no project named kappa has stored answers" "$T/ei" \
  && ok "that project id is refused with the removal's own refusal (project-remove-unknown, exit 2), not a read error" || no "id after a removal: rc=$irc $(cat "$T/ei")"

# a project set, unset and id that began before the removal ended and waited on its lock are refused with the removal's own refusal (project-remove-unknown), not "that would make the
# project invalid"; the removed project does not come back and no temporary file stays
make_repo "$T/rlambda"; lproj lambda "$T/rlambda"
run "$DA" project remove lambda; tokl=$(tokof); rm -f "$T/holdl.reached" "$T/holdl.go"
QARGI_TEST_REMOVE_HOLD=$T/holdl "$DA" project remove lambda --plan "$tokl" --approved "retire lambda" >"$T/o" 2>"$T/e" & rp=$!
for _ in $(seq 100); do [ -e "$T/holdl.reached" ] && break; sleep 0.1; done
"$DA" project set lambda budget_cents 5 >"$T/os" 2>"$T/es" & sp=$!
"$DA" project unset lambda budget_cents >"$T/ou" 2>"$T/eu" & up=$!
"$DA" project id lambda >"$T/oi" 2>"$T/ei" & ip=$!
if wait_lock_waiters "$T/c/projects/.lambda.lock" 3 $sp $up $ip && [ "$(jq .budget_cents "$T/c/projects/lambda.json")" = 500 ]; then waited=waited; else waited=ran; fi
: > "$T/holdl.go"; wait $rp; rc=$?; wait $sp; src=$?; wait $up; urc=$?; wait $ip; irc=$?
{ [ "$waited" = waited ] && [ $rc = 0 ] && [ ! -e "$T/c/projects/lambda.json" ] && [ -z "$(find "$T/c/projects" -name '.set.*')" ]; } \
  && ok "a set, an unset and an id started during the removal wait for it, and the removed project does not come back" || no "set, unset and id during a removal ($waited, rc=$rc, set $src, unset $urc, id $irc): $(cat "$T/es" "$T/eu" "$T/ei"; ls -a "$T/c/projects")"
for w in "set:$src:$T/es" "unset:$urc:$T/eu" "id:$irc:$T/ei"; do
  v=${w%%:*}; r=${w#*:}; f=${r#*:}; r=${r%%:*}
  [ "$r" = 2 ] && grep -qF "project-remove-unknown" "$f" && grep -qF "no project named lambda has stored answers" "$f" && grep -qF "project $v is refused: no project named lambda" "$f" \
    && ! grep -qF "project remove is refused" "$f" && ! grep -qF "invalid" "$f" \
    && ok "project $v that waited on the removal is refused with project-remove-unknown (exit 2), in words that name its own verb" || no "project $v after a removal: rc=$r $(cat "$f")"
done

# --- a runtime that keeps its member files in the checkout (link none, like .claude/agents/NAME.md of Claude Code): the apply deletes those files and says so
LIB2=$T/c/packs/providers/fakein; mkdir -p "$LIB2"
jq '.provider = "fakein" | .resources.agents.link.project = "none"' "$LIB/definition.json" > "$LIB2/definition.json"; python3 -I "$HANDSEAL" "$LIB2"
make_repo "$T/reps"; lproj eps "$T/reps"; jq '.models.provider = "fakein"' "$T/c/projects/eps.json" > "$T/eps.json" && mv "$T/eps.json" "$T/c/projects/eps.json"
$DA agent add scout --roles build --project eps >/dev/null 2>&1; SF=$(jq -r '.projects.eps.scout.file' "$T/c/agents.json")
case $SF in "$T/reps/"*) [ -f "$SF" ] && ok "setup: the member file of a link-none runtime is in the checkout ($SF)";; *) no "setup eps: the member file is not in the checkout: $SF";; esac
SL=$(python3 -I "$(dirname "$DA")/../lib/checkout_exclude.py" line "${SF#"$T/reps/"}")
grep -qxF "$SL" "$T/reps/.git/info/exclude" && ok "setup: its line is in .git/info/exclude" || no "setup exclude: $(tail -2 "$T/reps/.git/info/exclude")"
printf '%s\n' '/kept-by-the-owner' "${SL%.toml}" >> "$T/reps/.git/info/exclude"     # lines qargi did not write for it: they stay
# a member file the repository tracks is neither deleted nor its line removed: checkout-tracked-conflict (exit 1), at the plan and at the apply
run "$DA" project remove eps; rc=$?; etok=$(tokof)
git -C "$T/reps" add -f "${SF#"$T/reps/"}" && git -C "$T/reps" commit -q -m "track the member file"
exT=$(cat "$T/reps/.git/info/exclude")
run "$DA" project remove eps; rc2=$?
run "$DA" project remove eps --plan "$etok" --approved "retire eps"; rc3=$?
{ [ $rc = 0 ] && [ -n "$etok" ] && [ $rc2 = 1 ] && [ $rc3 = 1 ] && grep -q '\[checkout-tracked-conflict\] project remove' "$T/e" && [ -f "$SF" ] && [ -f "$T/c/projects/eps.json" ] \
  && [ "$exT" = "$(cat "$T/reps/.git/info/exclude")" ] && jq -e '.projects.eps.scout' "$T/c/agents.json" >/dev/null; } \
  && ok "a tracked member file refuses the plan and the apply (checkout-tracked-conflict), nothing changed" || no "tracked member file: rc=$rc/$rc2/$rc3 $(out)"
git -C "$T/reps" rm -q --cached "${SF#"$T/reps/"}" && git -C "$T/reps" commit -q -m "untrack it again"
repo_e=$(repo_state "$T/reps"); ex0=$(cat "$T/reps/.git/info/exclude")
run "$DA" project remove eps; rc=$?
{ [ $rc = 0 ] && grep -qF "$SF" "$T/o" && grep -q "in the checkout: 1 member file(s) above are inside the work tree of the repository and are deleted from it, with the line qargi wrote for each in the repository's exclude file" "$T/o" \
  && grep -q "except the member files above" "$T/o" && ! grep -q "touches nothing\|nothing in the repository" "$T/o"; } \
  && ok "the plan says the member file is in the checkout and is deleted with its exclude line (the contract wording is 'except the member files above')" || no "link none plan: rc=$rc $(out)"
run "$DA" project remove eps --plan "$(tokof)" --approved "retire eps"; rc=$?
{ [ $rc = 0 ] && [ ! -e "$SF" ] && grep -q "touched only by the member files listed in the plan" "$T/o" && [ "$repo_e" = "$(repo_state "$T/reps")" ] && [ ! -e "$T/c/projects/eps.json" ] \
  && [ "$(grep -vxF "$SL" <<<"$ex0")" = "$(cat "$T/reps/.git/info/exclude")" ] && grep -qxF '/kept-by-the-owner' "$T/reps/.git/info/exclude"; } \
  && ok "the apply deletes the member file in the checkout and its exact exclude line, nothing else: the same refs, a clean tree, the other lines stay" || no "link none apply: rc=$rc $(out); $(cat "$T/reps/.git/info/exclude")"

# --- the tracked-file check reads the exact member file agents.json holds: a 216-character path, which the plan's text cuts inside its last part
make_repo "$T/repz"; lproj zeta "$T/repz"; jq '.models.provider = "fakein"' "$T/c/projects/zeta.json" > "$T/zeta.json" && mv "$T/zeta.json" "$T/c/projects/zeta.json"
$DA agent add scout --roles build --project zeta >/dev/null 2>&1; ZF=$(jq -r '.projects.zeta.scout.file' "$T/c/agents.json")
ZP=$(dirname "$ZF")/; ZN=$((216 - ${#ZP} - 5)); LF=$ZP$(printf 'z%.0s' $(seq "$ZN")).toml
if [ "${#LF}" = 216 ] && [ "${#ZP}" -lt 190 ]; then
  mv "$ZF" "$LF"; jq --arg f "$LF" '.projects.zeta.scout.file = $f' "$T/c/agents.json" > "$T/agents.json" && mv "$T/agents.json" "$T/c/agents.json"
  ok "setup: the member file of zeta is a 216-character path in the checkout"
else no "setup zeta: the member file path is ${#LF} characters (dir ${#ZP})"; fi
run "$DA" project remove zeta; rc=$?; ztok=$(tokof)
git -C "$T/repz" add -f "${LF#"$T/repz/"}" && git -C "$T/repz" commit -q -m "track the long member file"
run "$DA" project remove zeta; rc2=$?
grep -q '\[checkout-tracked-conflict\] project remove' "$T/e"; seen=$?
run "$DA" project remove zeta --plan "$ztok" --approved "retire zeta"; rc3=$?
{ [ $rc = 0 ] && [ -n "$ztok" ] && [ $rc2 = 1 ] && [ $seen = 0 ] && [ $rc3 = 1 ] && grep -q '\[checkout-tracked-conflict\] project remove' "$T/e" && [ -f "$LF" ] \
  && [ -f "$T/c/projects/zeta.json" ] && jq -e '.projects.zeta.scout' "$T/c/agents.json" >/dev/null && [ -z "$(git -C "$T/repz" status --porcelain)" ]; } \
  && ok "a tracked member file whose path the plan shows cut refuses the plan and the apply by its exact name, and nothing is deleted" || no "long tracked member file: rc=$rc/$rc2/$rc3 $(out)"

before=$(alpha_all)

# --- nobody but the lead: a member's run, a member mark, a coordinator label
mkdir -p "$T/memrun"; : > "$T/memrun/ability"; : > "$T/memrun/refs.before"
for how in "run directory" "member mark" "coordinator label"; do
  case $how in
    "run directory") (cd "$T/memrun" && run "$DA" project remove alpha); rc=$?;;
    "member mark") QARGI_MEMBER_RUN=$T/memrun run "$DA" project remove alpha; rc=$?;;
    *) QARGI_ACTOR=lead1:coord:feat:1 run "$DA" project remove alpha; rc=$?;;
  esac
  { [ $rc = 2 ] && [ "$before" = "$(alpha_all)" ] && ! grep -q "^plan token" "$T/o"; } && ok "refused in a $how (exit 2), no plan, nothing changed" || no "$how: rc=$rc $(out)"
done
grep -q "member-lead-verb" "$T/e" || true

# --- the token is over the raw records of agents.json: a change the plan does not print (a field it cuts or does not show) is a changed token
cp "$T/c/agents.json" "$T/agents.keep"
jq '.projects.alpha.forge.note = "a field the plan does not print"' "$T/agents.keep" > "$T/c/agents.json"; before=$(alpha_all)
run "$DA" project remove alpha; rc=$?
{ [ $rc = 0 ] && [ -n "$(tokof)" ] && [ "$(tokof)" != "$tok0" ]; } && ok "a changed record of a member in agents.json (a field the plan does not show) is another token" || no "raw record token: rc=$rc $(tokof) vs $tok0"
run "$DA" project remove alpha --plan "$tok0" --approved go; rc=$?
{ [ $rc = 1 ] && grep -q "plan-stale" "$T/e" && [ "$before" = "$(alpha_all)" ]; } && ok "the old token is refused (plan-stale) after it, nothing changed" || no "old token after a raw change: rc=$rc $(out)"
cp "$T/agents.keep" "$T/c/agents.json"; before=$(alpha_all)

# --- the token stays good after all those refusals, and the apply removes alpha and only alpha
run "$DA" project remove alpha; rc=$?
{ [ $rc = 0 ] && [ "$(tokof)" = "$tok0" ]; } && ok "the plan is the same token after every refusal (nothing that holds the project is part of it)" || no "token after refusals: rc=$rc $(tokof) vs $tok0"
alpha_files_before=$(find "$T/c" "$T/s" -type f \( -path "*alpha*" \) | sort)
repo1=$(repo_state "$T/ralpha"); b_own=$(sha256sum "$T/c/projects/beta.json" "$BM/smith.toml" "$T/c/agents/beta/smith.toml"); b_part=$(beta_part); b_others=$(others)
run "$DA" project remove alpha --plan "$tok0" --approved "retire alpha, it is done"; rc=$?
{ [ $rc = 0 ] && grep -q "removed project alpha: its stored answers and 2 member(s)" "$T/o" && grep -q "approved: retire alpha, it is done" "$T/o"; } && ok "the apply with the first token removes the project" || no "apply: rc=$rc $(out)"
{ [ ! -e "$T/c/projects/alpha.json" ] && ! $DA project list | grep -qx alpha && $DA project list | grep -qx beta; } && ok "its stored answers are gone and beta's stay listed" || no "project list: $($DA project list)"
{ [ ! -e "$AM/forge.toml" ] && [ ! -e "$AM/scribe.toml" ] && [ ! -e "$T/c/agents/alpha" ] && jq -e '.projects | has("alpha") | not' "$T/c/agents.json" >/dev/null; } && ok "its members are gone: the files, the copies of the renders and the entries of agents.json" || no "members left: $(find "$T/c/agents" "$AM" 2>&1) $(jq -c .projects "$T/c/agents.json")"
jq -e '.projects | has("alpha") | not' "$T/s/verify-env.json" >/dev/null && ok "the approved verify.environment declaration of alpha is forgotten" || no "verify-env: $(cat "$T/s/verify-env.json")"
[ "$b_own" = "$(sha256sum "$T/c/projects/beta.json" "$BM/smith.toml" "$T/c/agents/beta/smith.toml")" ] && [ "$b_part" = "$(beta_part)" ] && [ "$b_others" = "$(others)" ] \
  && ok "beta is byte for byte as it was: its answers, its member and the copy, its entries in agents.json and verify-env.json, and every other file of conf and state" || no "beta moved"
{ [ "$repo1" = "$(repo_state "$T/ralpha")" ] && [ "$repo0" = "$(repo_state "$T/ralpha")" ] && [ -z "$(git -C "$T/ralpha" status --porcelain)" ] && [ "$(git -C "$T/ralpha" symbolic-ref --short HEAD)" = master ]; } && ok "the repository is as it was: the same refs and HEAD, a clean tree, no worktree added or removed" || no "repository moved: $(repo_state "$T/ralpha")"
[ "$alpha_files_before" != "$(find "$T/c" "$T/s" -type f -path "*alpha*" | sort)" ] && ! find "$T/c" "$T/s" -type f -path "*alpha*" | grep -qE "projects/alpha.json|agents/alpha|render/alpha/fakelink.agents/(forge|scribe)" && ok "no file of alpha's answers, members or copies is left in conf or state" || no "left: $(find "$T/c" "$T/s" -path '*alpha*')"
jq -e 'select(.verb == "project:remove") | select(.detail | startswith("alpha")) | .approved == "retire alpha, it is done" and (.detail | test("2 member"))' "$T/s/audit.log" >/dev/null && ok "the audit line project:remove carries the owner's words" || no "audit: $(tail -2 "$T/s/audit.log")"
run "$DA" project remove alpha --plan "$tok0" --approved again; rc=$?
refused $rc "project-remove-unknown" && ok "applying again is refused: the project is gone (project-remove-unknown)" || no "second apply: rc=$rc $(out)"
run "$DA" agent list --project alpha; ! grep -qw "forge\|scribe" "$T/o" "$T/e" && ok "agent list shows no member of alpha" || no "agent list: $(out)"

# --- a removed project's name can be used again: a project of the same name starts with no approved declaration to be compared with
"$DA" project template alpha | jq --arg r "$T/ralpha" '.repo.url = "https://github.com/example/alpha" | .repo.path = $r | .models.provider = "fakelink" | .verify = {environment: {fds: "close"}}' > "$T/a"
run "$DA" project init alpha --answers "$T/a"; rc=$?
{ [ $rc = 0 ] && ! grep -q "verify-env-change-unapproved" "$T/e"; } && ok "the name is free again: project init stores answers with another verify.environment (no stale approval)" || no "re-create: rc=$rc $(out)"

# --- the neighbours of the verb
run "$DA" help project remove; { [ $? = 0 ] && grep -q "project-remove-feature" "$T/o" && grep -q "qargi project remove acme" "$T/o"; } && ok "help project remove describes the refusals and shows examples" || no "help: $(head -5 "$T/o")"
run "$DA" project; grep -q "remove" "$T/e" "$T/o" && ok "the project usage line lists remove" || no "usage"

exit $fail
