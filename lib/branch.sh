#!/usr/bin/env bash
# shellcheck disable=SC2154  # af, REPO, PROJ, DETACHED, PARK come from gitflow.sh (project_load)
# branch.sh prune [--project P] [--remote] [--plan T] [--approved W] [--dry-run]: delete merged agent/* and feature/* branches, as a plan and a token
# branch.sh prune --agents [--project P] [--dry-run]: the merged agent/* branches at once, without a token; the lead's only (exit 2 in a member run)
# Merged means by --no-ff: a branch that only sits at the tip of another was never merged and is kept.
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
PROJ='' REMOTE='' PLAN_ARG='' APPROVED='' DRY_RUN='' AGENTS=''
USAGE="usage: qargi branch prune [--project P] [--remote] [--plan T] [--approved WORDS] [--dry-run] | qargi branch prune --agents [--project P] [--dry-run]"
while [ $# -gt 0 ]; do
  case $1 in
    --project) need_val "$1" $#; PROJ=$2; shift 2;; --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;; --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --remote) REMOTE=1; shift;; --dry-run) DRY_RUN=1; shift;; --agents) AGENTS=1; shift;;
    -*) usage_die "unknown option $1";;
    *) usage_die "$USAGE";;
  esac
done
export PLAN_ARG
[ "$verb" = prune ] || usage_die "$USAGE"
if [ -n "$AGENTS" ]; then
  [ -z "$REMOTE" ] || usage_die "--agents is local only: the branches on origin (--remote) take a plan and its token"
  [ -z "$PLAN_ARG$APPROVED" ] || usage_die "--agents takes no --plan or --approved: it deletes the merged agent/* branches here, at once; the feature branches and the branches on origin take a plan and its token"
  # no plan covers this deletion, so the lead must run it; a dry run deletes nothing
  if [ -z "$DRY_RUN" ]; then
    python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs as m; sys.exit(2 if m.in_member_run() else 0)' "$(dirname "$0")" && [ -z "${QARGI_NESTED:-}" ] \
      || { echo "qargi: branch prune --agents is not available in a member run or a nested call: it is the lead's" >&2; exit 2; }
  fi
fi
# shellcheck disable=SC2034  # QARGI_VERB is read by refuse and notice (lib/lib.sh): the verb of the contract line of a refusal
QARGI_VERB="branch $verb"
. "$(dirname "$0")/gitflow.sh"
PSF=/dev/null DRYTMP=''
[ -z "$DRY_RUN" ] || { dry_on; PSF=$(mktemp) || fail "could not make a temporary file"; }   # before anything reads the project: from here the helpers that write stop
prune_exit() {   # the one EXIT handler: a second trap would drop gitflow.sh's cleanup
  local rc=$?
  [ "$PSF" = /dev/null ] || rm -f "$PSF"; [ -z "$DRYTMP" ] || rm -rf "$DRYTMP"
  on_exit
  dry_finish "$rc"
}
trap prune_exit EXIT
# prune_dry_end TOKEN LABELS: ends the verb. A dry run stores no plan, so --plan is compared in a scratch state beside a copy of the stored one.
prune_dry_end() {
  if [ -z "$PLAN_ARG" ]; then echo "invalidated by: ${2// /, }"; exit 0; fi
  DRYTMP=$(mktemp -d) || fail "could not make a temporary directory"; mkdir "$DRYTMP/plans"
  [ ! -f "$DA_STATE/plans/$PLAN_ARG.json" ] || cp "$DA_STATE/plans/$PLAN_ARG.json" "$DRYTMP/plans/"
  QARGI_STATE=$DRYTMP python3 -I "$QARGI_TOOL/lib/refusal.py" basis scratch "$1" "$2" < "$PSF" 2>/dev/null || true
  DA_STATE=$DRYTMP need_plan "$1"
  dry_go
  [ "$DRYN" != 0 ] || echo "the plan $1 is the one shown: the apply of branch prune would go on"
  echo "not run in a dry run: the deletion of the branches, of the worktrees qargi made and, with --remote, of the branches on origin"
  exit 0
}
project_load "branch $verb"
branch_exists develop || die "no develop branch"
LL=$(jq -r '(.repo.long_lived // [])[]' "$af")

protected() {
  case $1 in master|develop) return 0;; esac
  printf '%s\n%s\n%s\n' "$LL" "$DETACHED" "$PARK" | grep -Fxq -- "$1"
}
# merged branches are the second parents of merge commits. A detached branch that takes only pull requests is merged on origin, so its
# remote-tracking branch counts too
if [ -n "$REMOTE" ]; then
  g remote get-url origin >/dev/null 2>&1 || die "the repository has no origin remote"
  command -v timeout >/dev/null 2>&1 || die "no timeout command to bound the check of origin"
  if [ -n "$DRY_RUN" ]; then echo "not fetched: origin is asked with ls-remote (the apply fetches it first); a branch of origin whose tip this repository does not have is kept below, and the apply may prune it"
  else g fetch -q origin 2>/dev/null || die "fetch failed"; fi
fi
mapfile -t feats < <(g for-each-ref --format='%(refname)' 'refs/heads/feature/*')
longs=()
while IFS= read -r l; do [ -z "$l" ] || [ "$l" = develop ] || ! branch_exists "$l" || longs+=("$l"); done < <(printf '%s\n%s\n' "$LL" "$DETACHED" | sort -u)
rems=()
while IFS= read -r l; do [ -z "$l" ] || ! g rev-parse -q --verify "refs/remotes/origin/$l" >/dev/null 2>&1 || rems+=("origin/$l"); done <<<"$DETACHED"
TIPS=$(g rev-list --merges --parents develop ${longs[@]+"${longs[@]}"} ${rems[@]+"${rems[@]/#/refs/remotes/}"} "${feats[@]}" | awk 'NF > 2 {for (i = 3; i <= NF; i++) print $i}' | sort -u)
merged_into() {
  local sha=$1 t tt targets=develop f
  [ "${#longs[@]}" = 0 ] || targets="$targets ${longs[*]}"
  if [ "$2" = agent ]; then for f in "${feats[@]}"; do targets="$targets ${f#refs/heads/}"; done; fi
  printf '%s\n' "$TIPS" | grep -Fxq -- "$sha" || return 0
  for t in $targets; do
    tt=$(sha_of "$t")
    if [ "$sha" != "$tt" ] && g merge-base --is-ancestor "$sha" "$t" 2>/dev/null; then echo "$t"; return 0; fi
  done
  for t in ${rems[@]+"${rems[@]}"}; do
    tt=$(g rev-parse -q --verify "refs/remotes/$t" || true)
    if [ "$sha" != "$tt" ] && g merge-base --is-ancestor "$sha" "refs/remotes/$t" 2>/dev/null; then echo "$t"; return 0; fi
  done
}

TAB=$(printf '\t')
pats=('refs/heads/agent/*'); [ -n "$AGENTS" ] || pats+=('refs/heads/feature/*')
what='agent/* or feature/*'; [ -z "$AGENTS" ] || what='agent/*'
MAINWT=$(wt_path "$(g worktree list --porcelain | sed -n '1s/^worktree //p')")
wt_made() { # a root may contain the repository, and the runtime makes worktrees inside it: those are not qargi's
  local p; p=$(wt_path "$1")
  [ "$p" != "$MAINWT" ] && [ "$p" != "$(wt_path "$REPO")" ] || return 1
  case $p in "$(wt_path "$REPO")"/*) return 1;; esac
  wt_in_root "$1"
}
LOCAL=() REM=() KEPT=()   # tab-separated. LOCAL: branch, sha, merged into, worktree or empty, what wt_count says; REM: branch, sha, merged into
while IFS= read -r ref; do
  b=${ref#refs/heads/}
  protected "$b" && continue
  sha=$(sha_of "$b"); kind=${b%%/*}
  into=$(merged_into "$sha" "$kind"); [ -n "$into" ] || continue
  w=$(held "$b")
  if [ -n "$w" ] && ! wt_made "$w"; then KEPT+=("$b: checked out in $w, which qargi did not make"); continue; fi
  if [ -n "$w" ] && wt_dirty "$w" >/dev/null; then KEPT+=("$b: its worktree $w has uncommitted changes"); continue; fi
  if [ -n "$AGENTS" ]; then
    # git status does not list ignored files, so a clean worktree may hold some: the gated prune archives them
    if [ -n "$w" ]; then KEPT+=("$b: held by worktree $w; the gated prune removes it"); continue; fi
    journal_reach_scan local "refs/heads/$b" "$sha"
    if [ -n "$REACH_NONE" ]; then KEPT+=("$b: its journal does not reach ${sha:0:7} ($REACH_NONE); the gated prune deletes it"); continue; fi
  fi
  wf=''
  if [ -n "$w" ] && ! wf=$(wt_count "$w"); then KEPT+=("$b and its worktree $w: $wf"); continue; fi
  LOCAL+=("$b$TAB$sha$TAB$into$TAB$w$TAB$wf")
done < <(g for-each-ref --format='%(refname)' "${pats[@]}")

if [ -n "$REMOTE" ]; then
  rl=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote --heads origin 'refs/heads/agent/*' 'refs/heads/feature/*' 2>/dev/null) || die "origin could not be asked (no answer within ${QARGI_REMOTE_TIMEOUT:-10}s, or it refused)"
  while read -r sha ref; do
    [ -n "$sha" ] || continue
    b=${ref#refs/heads/}
    protected "$b" && continue
    if ! g cat-file -e "$sha^{commit}" 2>/dev/null; then KEPT+=("origin/$b: its tip ${sha:0:7} is not fetched"); continue; fi
    into=$(merged_into "$sha" "${b%%/*}"); [ -n "$into" ] || continue
    REM+=("$b$TAB$sha$TAB$into")
  done <<<"$rl"
fi

if [ "${#LOCAL[@]}" = 0 ] && [ "${#REM[@]}" = 0 ]; then
  echo "no merged $what branches to prune${REMOTE:+ (local or on origin)}"
  for k in "${KEPT[@]}"; do echo "  kept $k"; done
  exit 0
fi

tok=$({ printf '%s\n' "$PROJ" "${REMOTE:-0}"; printf 'local %s\n' "${LOCAL[@]}"; printf 'remote %s\n' "${REM[@]}"; } | tee "$PSF" | plan_token --basis "project:name remote:count branches:ref" --verb "branch prune" --target "$PROJ:merged-branches${REMOTE:++origin}")
if [ -n "$AGENTS" ]; then echo "prune the merged agent branches of $PROJ: ${#LOCAL[@]} local (--agents: no plan token and no approval; each tip stays reachable from the merge that took it in)"
else echo "prune the merged branches of $PROJ: ${#LOCAL[@]} local, ${#REM[@]} on origin"; fi
for e in "${LOCAL[@]}"; do
  IFS=$TAB read -r b sha into w wf <<<"$e"
  wn=$(wt_kept_line "$wf")
  echo "  delete local $b (${sha:0:7}, merged into $into)${w:+; remove its worktree $w}${wn:+ ($wn)}"
  journal_reach_plan local "refs/heads/$b" "$sha" '    '
done
for e in "${REM[@]}"; do
  IFS=$TAB read -r b sha into <<<"$e"
  echo "  delete origin/$b (${sha:0:7}, merged into $into)"
  journal_reach_plan remote "refs/heads/$b" "$sha" '    '
done
for k in "${KEPT[@]}"; do echo "  kept $k"; done
if [ -n "$AGENTS" ]; then
  [ -z "$DRY_RUN" ] || { echo "the apply of --agents would delete these ${#LOCAL[@]} branches at once"; exit 0; }
  n=0
  for e in "${LOCAL[@]}"; do
    IFS=$TAB read -r b sha _ <<<"$e"   # no worktree: the plan kept every branch a worktree holds
    [ "$(sha_of "$b")" = "$sha" ] || { echo "qargi: warning: kept $b (it moved since the plan)" >&2; continue; }
    # journaled before it goes, so a run prepared earlier is explained
    journal_catchup local "refs/heads/$b" "$sha" branch:prune || { echo "qargi: warning: kept $b (its journal does not reach ${sha:0:7}: $REACH_NONE)" >&2; continue; }
    if g update-ref -d "refs/heads/$b" "$sha"; then journal_ref "$REPO" "refs/heads/$b" "$sha" "" branch:prune; n=$((n + 1)); echo "deleted $b"
    else echo "qargi: warning: could not delete $b (it moved meanwhile)" >&2; fi
  done
  audit_log "branch:prune" "$PROJ $n local 0 remote (--agents)"
  echo "pruned $n local branch(es)"
  exit 0
fi
if [ -z "$APPROVED" ] && { [ -n "$DRY_RUN" ] || [ -z "$PLAN_ARG" ]; }; then dry_go; echo "plan token: $tok   (apply with: qargi branch prune${REMOTE:+ --remote} --plan $tok)"; [ -n "$DRY_RUN" ] || exit 0; fi
[ -z "$DRY_RUN" ] || prune_dry_end "$tok" "project remote branches"
need_go_plan "$tok" "branch prune"
n=0 m=0 gone=''   # for the audit line: `git branch NAME TIP` brings a branch back
for e in "${LOCAL[@]}"; do
  IFS=$TAB read -r b sha _ w wf <<<"$e"
  if [ -n "$w" ]; then
    why=$(wt_archive "$b" "$w" "$wf" branch:prune-worktree) || { echo "qargi: warning: kept $b and its worktree $w: $why" >&2; continue; }
    wt_drop "$b" "$w" || { echo "qargi: warning: kept $b and its worktree $w: $WT_WHY" >&2; continue; }
  fi
  # before the deletion's line, so the journal has no gap between its last tip and the pruned one
  if g update-ref -d "refs/heads/$b" "$sha"; then journal_reach local "refs/heads/$b" "$sha" branch:prune; journal_ref "$REPO" "refs/heads/$b" "$sha" "" branch:prune; n=$((n + 1)); gone+=" $b=$sha"; echo "deleted $b"
  else echo "qargi: warning: could not delete $b (it moved meanwhile)" >&2; fi
done
for e in "${REM[@]}"; do
  IFS=$TAB read -r b sha _ <<<"$e"
  if g push -q --force-with-lease="refs/heads/$b:$sha" origin ":refs/heads/$b" 2>/dev/null; then journal_reach remote "refs/heads/$b" "$sha" branch:prune; journal_push "refs/heads/$b" "$sha" "" branch:prune; m=$((m + 1)); gone+=" origin/$b=$sha"; echo "deleted origin/$b"
  else echo "qargi: warning: could not delete origin/$b (it moved, or origin refused)" >&2; fi
done
audit_log "branch:prune" "$PROJ $n local $m remote$gone"
echo "pruned $n local and $m remote branch(es)"
