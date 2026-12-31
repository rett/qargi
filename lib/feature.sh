#!/usr/bin/env bash
# Feature branches, by the git-flow rules: cut from develop, merged back into develop with --no-ff when the feature is done.
# A feature is as broad as you like (a theme, not a task): the lead merges the verified series of each related task into it,
# and the whole test suite runs once, when the feature is complete. Nothing reaches develop before that.
#
#   feature.sh start NAME [--purpose TEXT] [--worktree] [--assume-unreachable-ok] [--project P]
#                                                  feature/NAME from develop (a local branch); the purpose says what is related. --worktree also
#                                                  makes its worktree at <worktrees.root>/feature/NAME and prints the path
#   feature.sh list [--project P]                  the open features: purpose, distance from develop, and the files two features both change
#   feature.sh park [--project P]                  refresh the parking branch (answers repo.parking_branch, default scratch) in the main checkout:
#                                                  checkout -B it onto develop; refused for tracked changes or commits develop lacks
#   feature.sh sync NAME [--project P]             merge develop into the feature (do it before its checkpoint, after another feature landed). With the answer
#                                                  release.changelog.numbered it warns of duplicate changelog item numbers (finish refuses them)
#   feature.sh merge NAME BRANCH [--project P]     merge a verified task branch into feature/NAME with --no-ff. NAME may instead be a detached
#                                                  long-lived branch (answers repo.detached): BRANCH must be an agent/* branch and the merge,
#                                                  local only, takes --plan T --approved W. A detached branch never meets develop, master,
#                                                  release, hotfix or feature branches: every merge between them is refused.
#                                                  BRANCH may be another feature (feature/A): NAME is then a join of two at most, which one run, one finish
#                                                  and one approval cover (join_*: no other lead holds a member, the marshal check, as for the feature itself;
#                                                  join-too-many, join-member-moved).
#                                                  start, merge and sync push the feature branch when the answer branches.push_features says so (push_feature),
#                                                  after the secret scan of what the push sends passes (push-secret-scan: from origin's tip of the branch, else of
#                                                  develop, to the head; a refusal comes after the verb's own work, and nothing is pushed).
#   feature.sh status NAME [--project P]
#   feature.sh review NAME [--again] [--scratch DIR] [--project P]
#                                                  the independent sign-off of the feature's head (lib/feature_review.sh): the brief, a report-only run on the advisor profile, the
#                                                  check of its report, the history entry with the mark `signoff` and the close of the run, in one command
#   feature.sh verify NAME [--project P] [--checkpoint] [--waive-environment PARTS --plan T --approved W] [--queue-wait SECONDS]
#                                                  the whole suite on the feature's head (the checkpoint before finishing). First it makes the checks of finish that need
#                                                  no suite (finishable_gate): one that fails refuses the run as verify-not-finishable with nothing made, queued or spent,
#                                                  or with --checkpoint is printed as a note and the run goes on. Before its suite starts it waits its
#                                                  turn in the queue of the whole-suite runs (lib/suite_queue.sh: one slot for each user, first in, first out; the wait
#                                                  is not in the seconds of the suite and is recorded in the history as queue_wait_s); --queue-wait bounds it, and at the
#                                                  bound the run is refused as suite-queue-busy with nothing run or recorded. With the answer
#                                                  verify.environment the suite starts through lib/suite_env.py; a part of it that cannot be
#                                                  applied refuses the run and prints a token (also when the run is refused after a passing
#                                                  attempt), and PARTS (signals, fds, tty, cpu) waives the refused parts for this run only
#                                                  (recorded, audited, shown again by status). Only a refusal yields a token, which is good for
#                                                  one run at that head; nothing refused, nothing to waive; not in a member run
#   feature.sh verify NAME --on DEST [--again] [--checkpoint] [--project P] [--queue-wait SECONDS]
#                                                  the same run on another host, asked over ssh (lib/suite_on.sh), after the same checks: the exact head goes there as a git bundle, nothing is
#                                                  pushed, and a pass comes back signed by a key the owner accepted. It counts for feature finish and never for a release
#   feature.sh finish NAME [--project P] [--keep] [--plan T --approved W] [--dry-run]
#                                                  merge into develop with --no-ff and delete the branch; push develop if an
#                                                  origin exists and the answer branches.push_develop is not false (the plan's first line says which).
#                                                  The plan names the push addresses of origin and its token covers them; origin is read again right
#                                                  before the push of develop and the deletion of origin's branch, and a push that would go elsewhere
#                                                  is not made.
#                                                  Needs a passing run at the feature's head. A feature behind develop is refused; when
#                                                  both sides changed the same files, the message lists them and says to sync first. Refused, with
#                                                  the runs listed, while a run of the feature is open (not cleaned, discarded, closed or merged).
#                                                  Before the intent record, the push or any ref, the secret scan of the commits it puts on develop must pass
#                                                  (finish-secret-scan: from the tip origin has, asked live, else from the commits origin has on any ref when it has
#                                                  no develop, else the whole history; or develop before the merge when nothing is pushed,
#                                                  to the merge; gitleaks missing or a scan error refuses too). A dry run does not scan.
#                                                  --dry-run (the verb's behaviour; the flag is declared in the help by a later change): the plan and its token, and with --plan
#                                                  the refusals the apply would meet, changing nothing (QARGI_DRY=1: no lease renewed, no lock, no audit line, no file in the state
#                                                  directory, no ref). Origin is asked with ls-remote and never fetched ("not fetched"). Each refusal is printed as the apply prints it,
#                                                  with dry=1 first in the detail of the contract line where the refusal has a code; the last line is `dry-run: N would refuse; nothing
#                                                  was changed`, the status 0, or 1 when any would.
# The marshal (lib/marshal.sh) records who leads each feature: start makes you the lead, merge, sync, verify and finish ask it first
# (another live lead: refused, nothing changes; an anonymous identity only warns). With the shared refs backend a remote that cannot be
# asked is a refusal too (exit 3, nothing changes) unless the verb is given --assume-unreachable-ok, which goes on and writes the audit
# line marshal:unreachable-ok; a marshal that is missing or fails in some other way still only warns. verify and finish keep
# your lease alive while they run, finish marks the record finished, and list and status show the lead.
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
# shellcheck disable=SC2034  # QARGI_VERB is read by refuse and notice (lib/lib.sh): the verb of the contract line of a refusal
QARGI_VERB="feature $verb"
NAME_ARG='' EXTRA='' PROJ='' PLAN_ARG='' APPROVED='' KEEP='' RESOLVED='' PURPOSE='' WORKTREE='' ASSUME_UNREACHABLE='' WAIVE_ENV='' WAIVE_SET='' DRY_RUN='' QUEUE_WAIT='' EXPECT_TREE='' ON_DEST='' AGAIN='' CHECKPOINT='' SCRATCH='' NOREVIEW='' FIXES='' GIVEUP='' ENDED=''
# shellcheck disable=SC2034  # WAIVE_ENV and WAIVE_SET are read by suite_env_prepare (gitflow.sh)
while [ $# -gt 0 ]; do
  case $1 in
    --waive-environment) need_val "$1" $#; WAIVE_ENV=$2; WAIVE_SET=1; shift 2;;
    --expect-tree) need_val "$1" $#; EXPECT_TREE=$2; [[ $EXPECT_TREE =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] || usage_die "--expect-tree takes the id of a tree in full: 40 or 64 lower-case hex digits (git rev-parse COMMIT^{tree})"; shift 2;;
    --queue-wait) need_val "$1" $#; QUEUE_WAIT=$2; case $QUEUE_WAIT in ''|*[!0-9]*) usage_die "--queue-wait takes a whole number of seconds (0 refuses at once when the slot is not free)";; esac; shift 2;;
    --on) need_val "$1" $#; ON_DEST=$2; [[ $ON_DEST =~ ^[A-Za-z0-9_][][A-Za-z0-9_.@:%/-]{0,199}$ ]] || usage_die "--on takes a destination of ssh: a host of its configuration, USER@HOST or ssh://USER@HOST:PORT"; shift 2;;
    --again) AGAIN=1; shift;;
    --scratch) need_val "$1" $#; SCRATCH=$2; shift 2;;
    --checkpoint) CHECKPOINT=1; shift;;
    --fixes-develop) FIXES=1; shift;;
    --give-up) GIVEUP=1; shift;;
    --origin-has|--origin-lacks) [ -z "$ENDED" ] || usage_die "--origin-has and --origin-lacks exclude each other"; ENDED=${1#--origin-}; shift;;
    --project) need_val "$1" $#; PROJ=$2; shift 2;; --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;; --approved) need_val "$1" $#; APPROVED=$2; shift 2;; --keep) KEEP=1; shift;; --without-review) NOREVIEW=1; shift;; --resolved) RESOLVED=1; shift;; --purpose) need_val "$1" $#; PURPOSE=$2; shift 2;; --worktree) WORKTREE=1; shift;; --assume-unreachable-ok) ASSUME_UNREACHABLE=1; shift;; --dry-run) DRY_RUN=1; shift;;
    -*) usage_die "unknown option $1";;
    *) if [ -z "$NAME_ARG" ]; then NAME_ARG=$1; else EXTRA=$1; fi; shift;;
  esac
done
export PLAN_ARG   # need_plan reads it
if [ "$verb" = list ] || [ "$verb" = park ]; then NAME_ARG=-; fi
if [ "$verb" = review-merge ]; then   # qargi review merge BRANCH: the merge of a plain project, which has no feature
  # shellcheck disable=SC2034  # lib.sh uses the full verb in the refusal contract
  QARGI_VERB="review merge"
  [ -n "$NAME_ARG" ] && [ -z "$EXTRA$EXPECT_TREE$RESOLVED$KEEP" ] || usage_die "usage: qargi review merge agent/SLUG [--project P] [--plan TOKEN --approved \"the owner's words\"]"
  EXTRA=$NAME_ARG NAME_ARG=-
fi
[ -n "$NAME_ARG" ] || usage_die "usage: qargi feature start|list|park|sync|merge|status|review|verify|finish NAME [BRANCH] [--project P]"
[ "$NAME_ARG" = - ] || printf '%s' "$NAME_ARG" | grep -Eq '^[a-z0-9]+(-[a-z0-9]+)*$' && [ "${#NAME_ARG}" -le 40 ] || die "'$NAME_ARG' is not a feature name: kebab-case, lower-case letters, digits and single '-' (at most 40)"
case $NAME_ARG in master|develop) die "'$NAME_ARG' is a long-lived branch";; esac
case $verb in status|verify) actor_check feature "feature $verb" "$NAME_ARG" || exit $?;; esac   # a coordinator label: the feature this verb acts on is its own, checked where the name is resolved
export RESOLVED
[ -z "$WORKTREE" ] || [ "$verb" = start ] || die "--worktree belongs to feature start"
[ -z "$WAIVE_SET" ] || [ "$verb" = verify ] || usage_die "--waive-environment belongs to feature verify"
[ -z "$QUEUE_WAIT" ] || [ "$verb" = verify ] || usage_die "--queue-wait belongs to feature verify"
[ -z "$ON_DEST" ] || [ "$verb" = verify ] || usage_die "--on belongs to feature verify"
[ -z "$CHECKPOINT" ] || [ "$verb" = verify ] || usage_die "--checkpoint belongs to feature verify"
[ -z "$AGAIN" ] || [ -n "$ON_DEST" ] || [ "$verb" = review ] || usage_die "--again belongs to feature verify --on DEST and to feature review: a verify on this host always runs the suite"
[ -z "$SCRATCH" ] || [ "$verb" = review ] || usage_die "--scratch belongs to feature review"
[ -z "$ON_DEST" ] || [ -z "$WAIVE_SET" ] || usage_die "--waive-environment does not go with --on: a part of verify.environment is waived for a run on this host only"
[ -z "$DRY_RUN" ] || [ "$verb" = finish ] || usage_die "--dry-run belongs to feature finish"
[ -z "$NOREVIEW" ] || [ "$verb" = finish ] || usage_die "--without-review belongs to feature finish"
[ -z "$FIXES$GIVEUP$ENDED" ] || [ "$verb" = finish ] || usage_die "--fixes-develop, --give-up, --origin-has and --origin-lacks belong to feature finish"
[ -z "$GIVEUP" ] || [ -z "$ENDED$PLAN_ARG$APPROVED$FIXES" ] || usage_die "--give-up goes alone"
[ -z "$EXPECT_TREE" ] || [ "$verb" = merge ] || [ "$verb" = finish ] || usage_die "--expect-tree belongs to feature merge and feature finish"
case $verb in start|sync|merge|review|verify|finish) ;; *) [ -z "$ASSUME_UNREACHABLE" ] || die "--assume-unreachable-ok belongs to the verbs that ask the marshal first: feature start, sync, merge, review, verify and finish";; esac
. "$(dirname "$0")/gitflow.sh"
. "$(dirname "$0")/feature_review.sh"
. "$(dirname "$0")/finish_request.sh"
[ -z "$ON_DEST" ] || { . "$(dirname "$0")/suite_on.sh"; on_not_member; }
# shellcheck disable=SC2034  # MERGE_EXPECT_TREE is read by merge_step (gitflow.sh)
MERGE_EXPECT_TREE=$EXPECT_TREE   # it refuses a merge whose tree is not this one before it returns, so no ref moves
PLAIN=()   # for the pushes of a finish without the owner's words: a server can act on a push option, and git push --no-push-option leaves those of the configuration in force
TC_NOTES=''
RESUMING=''   # set by feature_finish_resume: the finish being completed was cut off after its push
PDEST=''   # the push addresses of origin that the plan of finish covered (OD_DEST; empty: no origin; -: the record of an interrupted finish does not name them)
PFP=''     # and their fingerprint (OD_FP), which the check before the deletion of origin's branch compares
PSF=/dev/null DRYTMP=''   # PSF: the text of the plan, kept for a dry run (tee in the plan of finish), so --plan can be compared with it; DRYTMP: a scratch directory of the dry run
[ -z "$DRY_RUN" ] || { dry_on; PSF=$(mktemp) || fail "could not make a temporary file"; }   # QARGI_DRY=1 before anything reads the project: from here the helpers that write stop, and g passes only what reads
feat_exit() {   # the one EXIT handler: what gitflow.sh cleans up, the temporary files of a dry run, and in a dry run the last line
  local rc=$?
  [ "$PSF" = /dev/null ] || rm -f "$PSF"; [ -z "$DRYTMP" ] || rm -rf "$DRYTMP"; [ -z "${MERGE_MSG_FILE:-}" ] || rm -f "$MERGE_MSG_FILE"; [ -z "${BODY_FILE:-}" ] || rm -f "$BODY_FILE"
  [ -z "$ON_DEST" ] || on_clean
  signoff_clean
  on_exit
  dry_finish "$rc"
}
trap feat_exit EXIT
# shellcheck disable=SC2154  # PROJ and TESTCMD come from project_load
if [ "$verb" = review-merge ]; then project_load; else project_load "feature $verb"; fi
# the declared gates (the answer gates; lib/gates.py) replace test_command in the verbs that read or make the whole-suite record: the feature tier
case $verb in status|review|verify|finish) gates_load feature;; esac
# verify.environment (lib/suite_env.py): the declaration, and the id that `verified` selects the suite record by; status only reports a finding
case $verb in status) suite_env_load report;; verify|finish) suite_env_load refuse;; esac
# NAME is a feature, or (feature merge only) a detached long-lived branch of the answers (repo.detached): the target of a merge, no feature
DET=''
if [ "$NAME_ARG" != - ]; then
  if is_detached "$NAME_ARG"; then
    [ "$verb" = merge ] || die "$NAME_ARG is a detached long-lived branch (repo.detached): it has no feature flow. Cut tasks from it (--base $NAME_ARG) and merge them with qargi feature merge $NAME_ARG BRANCH"
    DET=1
  else
    printf '%s' "$NAME_ARG" | grep -Eq '^[a-z0-9]+(-[a-z0-9]+)*$' && [ "${#NAME_ARG}" -le 40 ] || die "'$NAME_ARG' is not a feature name: kebab-case, lower-case letters, digits and single '-' (at most 40)"
    case $NAME_ARG in master|develop) die "'$NAME_ARG' is a long-lived branch";; esac
  fi
fi
BR=feature/$NAME_ARG
# merge_detached: feature merge DETACHED BRANCH -> an agent/* task branch merged into the detached branch with --no-ff, local only.
# A long-lived branch, so it takes a plan token (the token is enough: need_go_plan); no marshal record (it is no feature).
merge_detached() {
  local d=$NAME_ARG h t tok
  h=$(sha_of "$d"); [ -n "$h" ] || die "no detached branch $d (repo.detached names it, but the repository has no such branch)"
  case $EXTRA in agent/*) ;; *) die "only an agent/* task branch is merged into the detached branch $d (not $EXTRA)";; esac
  t=$(sha_of "$EXTRA"); [ -n "$t" ] || die "no local branch $EXTRA (apply the verified series to a branch first: /qargi-verify)"
  g merge-base --is-ancestor "$t" "$h" && die "$EXTRA is already in $d"
  draft_gate "$t" "$h" "feature merge" "$EXTRA"
  run_verified_gate "$EXTRA" "feature merge"
  task_check_gate "feature merge" "$h" "$t" "$EXTRA"
  detached_mix "$EXTRA" "$d"
  tok=$( { printf '%s\n%s\n%s\n%s\n%s\n' "$PROJ" "$d" "$h" "$EXTRA" "$t"; [ -z "$EXPECT_TREE" ] || printf '%s\n' "$EXPECT_TREE"; [ -z "$TC_NOTES" ] || task_check_digest; } \
         | plan_token --basis "project:name detached:ref head:sha task:ref task-head:sha${EXPECT_TREE:+ expect-tree:sha}${TC_NOTES:+ task-checks:sha}" --verb "feature merge" --target "$PROJ:$d")
  echo "merge $EXTRA into the detached branch $d with --no-ff (local only: nothing is pushed)"
  [ -z "$EXPECT_TREE" ] || echo "expect tree: $EXPECT_TREE (a merge of another tree is refused and nothing moves)"
  task_check_notes
  show_incoming "$d" "$EXTRA"
  if [ -z "$PLAN_ARG$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi feature merge $d $EXTRA${EXPECT_TREE:+ --expect-tree $EXPECT_TREE} --plan $tok)"; return 0; fi
  need_go_plan "$tok" "feature merge"
  need_free "$d"
  # the commits the gates and the plan saw (h, t) are the ones merged, and the merge as built is held to the draft rule before the ref moves
  merge_step "$h" "$t" "detached-${d//\//_}-merge-${EXTRA//\//_}" "Merge branch '$EXTRA' into $d" "refs/heads/$EXTRA"
  merge_draft_gate "$h" "$MERGED" "feature merge" "$EXTRA" "detached-${d//\//_}-merge-${EXTRA//\//_}"
  g update-ref "refs/heads/$d" "$MERGED" "$h" || die "could not move $d (it changed meanwhile)"
  journal_ref "$REPO" "refs/heads/$d" "$h" "$MERGED" feature:merge
  merge_forget "detached-${d//\//_}-merge-${EXTRA//\//_}"
  audit_log "feature:merge" "$PROJ $d $EXTRA $h..$MERGED"
  echo "merged $EXTRA into the detached branch $d ($(g rev-parse --short "$d"))"
}
# merge_plain: review merge BRANCH -> the merge of merge_detached into the one long-lived branch of a plain project. No suite runs after it, so what is merged is the tree that was
# checked: the branch still stands where the task was cut, or the task holds what came since. Everything of the project lands there: it takes the owner's words.
merge_plain() {
  local d h t w tok
  lead_apply "review merge"
  d=$(plain_branch) || fail "the long-lived branch of $PROJ could not be read"
  [ -n "$d" ] || fail "review merge is the merge of a project without features, and $PROJ follows $METH: qargi feature merge NAME $EXTRA"
  case $EXTRA in agent/*) ;; *) usage_die "review merge takes a task branch agent/SLUG, not $EXTRA";; esac
  h=$(sha_of "$d"); [ -n "$h" ] || fail "no branch $d in $REPO"
  t=$(sha_of "$EXTRA"); [ -n "$t" ] || fail "no local branch $EXTRA: apply the run first (qargi review apply RUN)"
  ! g merge-base --is-ancestor "$t" "$h" || fail "$EXTRA is already in $d"
  GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$h" "$t" || refuse review-merge-behind branch="$EXTRA" into="$d"
  draft_gate "$t" "$h" "review merge" "$EXTRA"
  run_verified_gate "$EXTRA" "review merge"
  task_check_gate "review merge" "$h" "$t" "$EXTRA"
  tok=$({ printf '%s\n%s\n%s\n%s\n%s\n' "$PROJ" "$d" "$h" "$EXTRA" "$t"; [ -z "$TC_NOTES" ] || task_check_digest; } \
        | plan_token --basis "project:name branch:ref head:sha task:ref task-head:sha${TC_NOTES:+ task-checks:sha}" --verb "review merge" --target "$PROJ:$d")
  echo "merge $EXTRA into $d with --no-ff (local only: nothing is pushed)"
  task_check_notes
  show_incoming "$d" "$EXTRA"
  if [ -z "$PLAN_ARG$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi review merge $EXTRA --plan $tok --approved \"...\")"; return 0; fi
  need_plan "$tok"
  [ -n "$APPROVED" ] || fail "a merge into $d takes the owner's words: --approved \"...\"; nothing was changed"
  w=$(held "$d")
  if [ -n "$w" ] && [ -z "$(wt_of "$d")" ]; then fail "$d is checked out in $w, and qargi moves a branch without touching your files: git -C $w checkout --detach, run this again, then git -C $w checkout $d"; fi
  need_free_wt "$d"
  merge_step "$h" "$t" "plain-${d//\//_}-merge-${EXTRA//\//_}" "Merge branch '$EXTRA' into $d" "refs/heads/$EXTRA"
  merge_draft_gate "$h" "$MERGED" "review merge" "$EXTRA" "plain-${d//\//_}-merge-${EXTRA//\//_}"
  g update-ref "refs/heads/$d" "$MERGED" "$h" || fail "could not move $d (it changed meanwhile)"
  wt_follow "$d" "$MERGED"
  journal_ref "$REPO" "refs/heads/$d" "$h" "$MERGED" review:merge
  merge_forget "plain-${d//\//_}-merge-${EXTRA//\//_}"
  audit_log "review:merge" "$PROJ $d $EXTRA $h..$MERGED"
  echo "merged $EXTRA into $d ($(g rev-parse --short "$d")); next: qargi local clean RUN"
}

# run_verified_gate BRANCH VERB -> refuses (feature-merge-unverified, exit 1: the count and the names of the runs, and a `more:` line with the command that verifies each) when a run
# of BRANCH (an agent/SLUG branch: the registry's line with that slug, of this repository, not cleaned, its directory still there) has no passing verify (neither the
# registry's mark nor RUN/verified): its refs were never checked. Nothing is changed; a branch with no such run passes.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
run_verified_gate() {
  local slug=${1#agent/} rp d line n=0 lines='' rname
  local -a names=()
  reg_load; rp=$(readlink -f -- "$REPO" 2>/dev/null) || rp=$REPO
  for d in ${LRUNS_ORDER[@]+"${LRUNS_ORDER[@]}"}; do
    line=${LRUNS[$d]}
    [ "$(jq -r --arg s "$slug" --arg p "$rp" 'select(.slug == $s and ((.repo // "") == "" or .repo == $p) and ((.cleaned // "") == "")) | "x"' <<<"$line" 2>/dev/null)" = x ] || continue
    [ -d "$d" ] || continue
    [ -z "$(jq -r '.verified // ""' <<<"$line" 2>/dev/null)" ] && [ ! -f "$d/verified" ] || continue
    n=$((n + 1)); lines+="  $d: qargi local verify $d"$'\n'
    rname=${d%/}; rname=$(printf '%s' "${rname##*/}" | tr -d '[:cntrl:]' | tr ',' '_' | cut -c1-200); names+=("${rname:-run}")
  done
  [ "$n" -gt 0 ] || return 0
  REFUSE_MORE="the refs of the repository were never checked for ${n} run(s) of $1; verify each, then merge:"$'\n'"${lines%$'\n'}"
  refuse feature-merge-unverified verb="$2" branch="$1" count="$n" runs="$(IFS=,; echo "${names[*]}")"
}
# task_check_rows TARGET HEAD BRANCH -> TC_CODE and TC_LINES, a line for each run whose work the merge of HEAD (BRANCH) into TARGET brings in without a passing
# task check (docs/flow/task-check.md), TC_RUNS their names, TC_N how many. TC_CODE is task-check-failed when one of them failed. TC_NOTES: the checks the lead named
task_check_rows() {
  local out rc=0 kind run br why sb
  sb=$(task_check_box) || fail "could not read task_check.sandbox of $PROJ"
  TC_CODE='' TC_LINES='' TC_RUNS='' TC_N=0 TC_NOTES=''
  out=$(python3 -I "$QARGI_TOOL/lib/task_check.py" gate --repo "$REPO" --target "$1" --head "$2" --branch "$3" --project "$PROJ" --sandbox "$sb" </dev/null 2>&1) || rc=$?
  case $rc:$out in 0:) return 0;; [01]:*) ;; *) fail "the task checks could not be read (${out#qargi: }); nothing was changed";; esac
  while IFS=$'\t' read -r kind run br why; do
    case $kind in
      note|replaced) TC_NOTES+="  $run ($br): $why"$'\n'; continue;;
      failed) TC_CODE=task-check-failed; TC_LINES+=$'\n'"  $run ($br): failed, $why";;
      missing) TC_CODE=${TC_CODE:-task-check-missing}; TC_LINES+=$'\n'"  $run ($br): $why";;
      *) fail "the task checks could not be read ($out); nothing was changed";;
    esac
    TC_N=$((TC_N + 1)); TC_RUNS+=${TC_RUNS:+,}$(printf '%s' "${run##*/}" | tr ',' '_' | cut -c1-200)
  done <<<"$out"
}
# task_check_gate VERB TARGET HEAD BRANCH -> refuses when task_check_rows has a line. No option passes it
# shellcheck disable=SC2034  # REFUSE_MORE and DRY_INDEP are read by refuse (lib/gitflow.sh)
task_check_gate() {
  task_check_rows "$2" "$3" "$4"
  [ -n "$TC_CODE" ] || return 0
  REFUSE_MORE="runs without a passing task check:$TC_LINES"
  DRY_INDEP=1
  if [ "$TC_CODE" = task-check-failed ]; then refuse task-check-failed verb="$1" branch="$4" count="$TC_N" runs="$TC_RUNS"
  else refuse task-check-missing verb="$1" branch="$4" count="$TC_N" runs="$TC_RUNS"; fi
  DRY_INDEP=''
}
# task_check_notes -> the checks that the lead named or replaced, for the plan; and their digest, for its token
task_check_notes() { [ -z "$TC_NOTES" ] || printf 'task checks of the lead:\n%s' "$TC_NOTES"; }
task_check_digest() { printf '%s' "$TC_NOTES" | sha256sum | cut -c1-40; }
# open_run_gate NAME [WHAT] -> refuses with the count, names and advice for each open run of feature/NAME; WHAT (default "feature NAME") is what the more lines call it.
# lead_usage.py open-runs lists the same runs as compact-check. A failed inspection or a nested run keeps a run open
# and rules out general cleanup advice. A failure of the reader itself stops the gate before rendering.
# In a dry run this refusal is independent, so the checks that follow go on.
# shellcheck disable=SC2034  # REFUSE_MORE and DRY_INDEP are read by refuse (lib/gitflow.sh)
open_run_gate() {
  local out rc=0 d sl ro st cmd extra n=0 lines='' rname preserve='' what=${2:-feature $1} after=${3:-finish it}
  local -a names=()
  # The strict command validates and enumerates one snapshot. This gate does not
  # coordinate new preparation through the eventual merge.
  out=$(pymod lead_usage open-runs --state "$DA_STATE" --conf "$DA_CONF" --project "$PROJ" --feature "$1" </dev/null 2>&1) || rc=$?
  if [ "$rc" = 0 ] && [ -z "$out" ]; then return 0; fi
  [ "$rc" = 1 ] && [ -n "$out" ] || die "could not list the open runs of feature/$1 (lead_usage.py exited $rc): $out; finish refused. Nothing was changed."
  while IFS=$'\t' read -r d sl ro st cmd extra; do
    [ -n "$d" ] || continue
    [ -n "$sl" ] && [ -n "$ro" ] && [ -n "$st" ] && [ -n "$cmd" ] && [ -z "$extra" ] \
      || die "could not list the open runs of feature/$1 (invalid reader output); finish refused. Nothing was changed."
    n=$((n + 1)); lines+="  $d ($ro $sl): $st"$'\n'
    if [ "$st" = "inspection failed" ] || [ "$st" = "nested run hold" ]; then
      preserve=1
      lines+="    $cmd"$'\n'
    else
      lines+="    close it: $cmd"$'\n'
    fi
    # the name of a run is its directory's: a value the lead chose, so it is shown, and only a digest of the list reaches the contract line (no comma: it separates the names)
    rname=${d%/}; rname=$(printf '%s' "${rname##*/}" | tr -d '[:cntrl:]' | tr ',' '_' | cut -c1-200); names+=("${rname:-run}")
  done <<<"$out"
  [ "$n" -gt 0 ] || die "could not list the open runs of feature/$1 (empty reader output); finish refused. Nothing was changed."
  if [ -n "$preserve" ]; then
    REFUSE_MORE="$what has $n open run(s):"$'\n'"${lines}Nothing was changed."
  else
    REFUSE_MORE="$what has $n open run(s); $after when they are taken in or dropped:"$'\n'"${lines}A read-only run (a report, no patches) closes with qargi local clean RUN; a run of work with qargi local clean RUN after its work is applied and merged (--discard drops it on purpose), or qargi local close RUN --applied-by-am when you applied its patches by hand (git am). Nothing was changed."
  fi
  DRY_INDEP=1
  refuse feature-runs-open verb="feature finish" count="$n" runs="$(IFS=,; echo "${names[*]}")"
  DRY_INDEP=''
}
# finishable_gate HEAD -> the checks of `feature finish` that need no suite, made by `feature verify` before anything is made, sent or queued: a pass of a head that
# finish would refuse today cannot be used. Each check reads what finish reads, in finish's order: the open runs of the feature (feature-runs-open), the graft file
# (finish-graft-file), for a join the checks of its members (join_ready_lines), a draft the feature adds against develop (draft-not-mergeable; a diff that cannot be
# listed fails the check, as it stops finish), duplicate changelog item numbers (changelog-numbers), under
# review.trailer_policy reject a refused attribution line in a commit no long-lived branch holds (finish-trailer-rejected), develop inside the head, read with replace objects off
# (develop-not-contained), origin's develop inside develop, asked live with ls-remote (finish-develop-behind-origin; an origin that cannot be asked is a note, as
# finish asks it again), the history of a detached branch (detached-history) and a replace ref of the head (finish-head-replaced, which finish reads once the merge is
# built). What needs the run (its record, its tree, the merge as built, the secret scan of the merge) and what a lead clears without a commit at finish time (a branch
# checked out somewhere) is left to finish. An intent record of a finish of the feature is asked as finish asks it (finish_probe, which reads and changes nothing): a
# finish that was cut off and waits to be completed (origin, or the refs here, hold what it made) is completed by the next finish, which makes only the graft file and
# the replace ref of these checks, so only those are made; a record of a finish that stopped before anything reached origin or moved here is stale (finish removes it
# and makes all of its checks), and so is one the probe cannot judge (finish stops at it): all the checks are made. Every check that fails is named, with what clears
# it. They refuse the verify as verify-not-finishable (exit 1: nothing run, queued or recorded, no slot, no lock, no waiver spent), or with --checkpoint print the same
# lines as a note and the run goes on. finish makes all of its checks again, unchanged.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
finishable_gate() {
  local h=$1 out='' rc=0 d sl ro st cmd extra n bad gf base msg ov behind lines='' note='' cut='' ip
  local -a codes=()
  # a finish of the feature that was cut off is completed by the next finish (feature_finish_resume), which makes only its own checks: of these, the graft file and the replace ref.
  # The record is asked as finish asks it, in a subshell (finish_probe moves nothing): old is a stale record, which finish removes before it makes all of its checks
  if intent_has "feature-$NAME_ARG"; then
    rc=0; ip=$( (finish_probe >/dev/null; printf '\n%s' "$IP") 2>&1) || rc=$?   # the answer is the last line: what the probe says on stderr stands before it
    if [ "$rc" != 0 ]; then
      echo "qargi: note: a finish of $NAME_ARG left a record that could not be judged ($(printf '%s' "${ip#qargi: }" | head -1 | cut -c1-200)): feature finish stops at it; all of these checks are made" >&2
    elif [ "${ip##*$'\n'}" = old ]; then
      echo "qargi: note: an earlier finish of $NAME_ARG $(stale_says): feature finish removes its record and makes all of its checks, and so are all of these" >&2
    else
      cut=1; echo "qargi: note: a finish of $NAME_ARG was cut off, and feature finish completes it: of these checks it makes only the graft file and the replace ref of the head" >&2
    fi
    rc=0
  fi
  # the open runs: the reader finish's open_run_gate reads, one snapshot
  [ -n "$cut" ] || out=$(pymod lead_usage open-runs --state "$DA_STATE" --conf "$DA_CONF" --project "$PROJ" --feature "$NAME_ARG" </dev/null 2>&1) || rc=$?
  if [ "$rc" != 0 ] || [ -n "$out" ]; then
    n=0 bad=''
    [ "$rc" = 1 ] && [ -n "$out" ] || bad="lead_usage.py exited $rc: $(printf '%s' "$out" | head -1 | cut -c1-200)"
    while [ -z "$bad" ] && IFS=$'\t' read -r d sl ro st cmd extra; do
      [ -n "$d" ] || continue
      if [ -n "$sl" ] && [ -n "$ro" ] && [ -n "$st" ] && [ -n "$cmd" ] && [ -z "$extra" ]; then n=$((n + 1)); lines+=$'\n'"    $d ($ro $sl): $st; $cmd"; else bad="invalid reader output"; fi
    done <<<"$out"
    [ -n "$bad" ] || [ "$n" -gt 0 ] || bad="empty reader output"
    codes+=(feature-runs-open)
    if [ -n "$bad" ]; then lines=$'\n'"  feature-runs-open: the open runs of the feature could not be listed ($bad), and finish refuses until they can be; clear it: repair the registry of local runs that qargi local list reads"
    else lines=$'\n'"  feature-runs-open: $n run(s) of the feature are open; clear it: take in or drop each run as its line says:$lines"; fi
  fi
  gf=$(g rev-parse --git-path info/grafts 2>/dev/null) && [ -n "$gf" ] || fail "where the graft file of $REPO is could not be read (git rev-parse --git-path info/grafts): nothing was run or recorded"
  case $gf in /*) ;; *) gf=$REPO/$gf;; esac
  if [ -s "$gf" ]; then codes+=(finish-graft-file); lines+=$'\n'"  finish-graft-file: the repository has the graft file $gf; clear it: find who made it and why, then remove it or convert it with git replace --convert-graft-file"; fi
  [ -n "$cut" ] || join_ready_lines "$h"   # a join: the checks finish makes of its members (join_finish_gate) that need no marshal, after the graft file as there
  if [ -z "$cut" ] && [ ! -s "$gf" ] && branch_exists develop; then
    task_check_rows develop "$h" "$BR"
    [ -z "$TC_CODE" ] || { codes+=("$TC_CODE"); lines+=$'\n'"  $TC_CODE: $TC_N run(s) whose work the feature holds have no passing task check; clear it: as each line says, or a commit that mends it:${TC_LINES//$'\n'/$'\n'  }"; }
  fi
  if [ -z "$cut" ]; then
    # the drafts: draft_gate's reading, where finish stops at a fork point or a diff it cannot read, a check that fails here
    if branch_exists develop; then
      rc=0; base=$(g merge-base develop "$h" 2>/dev/null) || rc=$?
      if [ "$rc" = 1 ] && [ -z "$base" ]; then base=$(empty_tree); rc=0; fi
      if [ "$rc" != 0 ] || [ -z "$base" ]; then
        codes+=(draft-not-mergeable); lines+=$'\n'"  draft-not-mergeable: where $BR parted from develop could not be read (git merge-base exited $rc), so it is not known whether it carries a draft (.qargi-drafts/), and finish refuses until it can be; clear it: repair the repository (git fsck)"
      elif ! draft_paths "$base" "$h"; then
        codes+=(draft-not-mergeable); lines+=$'\n'"  draft-not-mergeable: what $BR changes since it parted from develop could not be listed (git diff), so it is not known whether it carries a draft (.qargi-drafts/), and finish refuses until it can be; clear it: repair the repository (git fsck)"
      elif [ "$DRAFT_N" != 0 ]; then
        codes+=(draft-not-mergeable); lines+=$'\n'"  draft-not-mergeable: $BR adds or changes $DRAFT_N path(s) under .qargi-drafts/ since it parted from develop ($DRAFT_FILES); clear it: a commit that removes them (a draft enters the library through qargi skill|tool import --from-run)"
      fi
      rc=0
    fi
    # the duplicate numbers as the checker lists them ("N: lines A, B"), without its own advice, which is the one for a checkout after a run
    if ! msg=$(changelog_check "$h"); then
      msg=$(printf '%s\n' "$msg" | sed -n 's/^ *\([0-9][0-9]*: lines .*\)$/\1/p' | head -3 | paste -sd';' - | sed 's/;/; /g')
      codes+=(changelog-numbers); lines+=$'\n'"  changelog-numbers: the changelog has duplicate item numbers${msg:+ ($msg)}; clear it: qargi changelog renumber in the feature, and commit"
    fi
    # the attribution lines, by the read finish makes of the same range (trailer_scan); with the rule off nothing is read but the answers
    trailer_load
    if [ -n "$TRAILER_ON" ]; then
      rc=0; trailer_scan "$h" || rc=$?
      case $rc in
        0) ;;
        1) codes+=(finish-trailer-rejected); lines+=$'\n'"  finish-trailer-rejected: $TRAILER_N commit(s) of $BR that no long-lived branch holds carry an attribution line the project refuses ($TRAILER_HITS); clear it: clean the feature's runs first, then reword (git commit --amend for the tip; git rebase -i --rebase-merges develop with reword for an older commit, merge -c for a merge; a merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word), then verify the new head$(trailer_join_clear)";;
        *) codes+=(finish-trailer-rejected); lines+=$'\n'"  finish-trailer-rejected: the attribution lines of the commits of $BR that no long-lived branch holds could not be checked ($TRAILER_WHY), and finish refuses until they can be; clear it: $TRAILER_FIX";;
      esac
      rc=0
    fi
    if ! branch_exists develop; then
      codes+=(develop-not-contained); lines+=$'\n'"  develop-not-contained: the repository has no develop branch to finish into"
    elif ! GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$(sha_of develop)" "$h"; then
      behind=$(g rev-list --count "$h..develop" 2>/dev/null) || behind='?'
      ov=$(comm -12 <(g diff --ignore-submodules=none --name-only --no-renames "develop...$h" | sort) <(g diff --ignore-submodules=none --name-only --no-renames "$h...develop" | sort) | head -5 | tr '\n' ' ')
      codes+=(develop-not-contained); lines+=$'\n'"  develop-not-contained: develop has $behind commit(s) that $BR lacks${ov:+ (both changed: ${ov% })}; clear it: qargi feature sync $NAME_ARG"
    fi
    if branch_exists develop && g remote get-url origin >/dev/null 2>&1; then
      remote_tip develop
      case $RSTATE in
        found)
          if ! g cat-file -e "$RTIP^{commit}" 2>/dev/null || ! GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$RTIP" "$(sha_of develop)"; then
            codes+=(finish-develop-behind-origin); lines+=$'\n'"  finish-develop-behind-origin: develop here does not hold origin/develop (${RTIP:0:12}); clear it: git fetch origin, bring develop to what origin/develop holds, then qargi feature sync $NAME_ARG"
          fi;;
        unchecked) note="origin could not be asked where develop is ($RWHY): feature finish asks it again";;
      esac
    fi
    if ! msg=$( (detached_mix "$BR" develop) 2>&1 ); then
      codes+=(detached-history); lines+=$'\n'"  detached-history: ${msg#qargi: }; no command clears it on this head: the feature is rebuilt without that history"
    fi
  fi
  if g rev-parse -q --verify "${GIT_REPLACE_REF_BASE:-refs/replace/}$h" >/dev/null 2>&1; then
    codes+=(finish-head-replaced); lines+=$'\n'"  finish-head-replaced: the head ${h:0:12} has a replace ref; clear it: find who made it and why, then git replace -d $h"
  fi
  [ -z "$note" ] || echo "qargi: note: $note" >&2
  finishable_end "$h" "$lines" ${codes[@]+"${codes[@]}"}
}
# trailer_join_clear -> for a join (JN, set by join_scan), where a line in a member's commit is cleared: the join only holds the commit. Nothing for a plain feature.
trailer_join_clear() { [ "${#JN[@]}" = 0 ] || printf '%s' ". $BR is a join: reword a member's commit in the member's own feature, then rebuild the join from its members"; }
# finish_trailer_gates MERGED KEY -> under review.trailer_policy reject, the merge into develop as built, before any ref moves: its own message (hooks and templates run on it;
# trailer_merge_gate), then every commit it brings onto develop (trailer_gate over the merge). The range of the feature was read before the plan; the merge can bring more: one the lead
# made by hand and gave with --resolved is held to its first two parents only, and a commit behind another parent would reach develop unread. KEY is merge_step's: a kept
# merge (its .done file) is named, since the next --resolved would use it again.
finish_trailer_gates() {
  local m=$1 kept=$DA_STATE/conflicts/$PROJ-$2.done
  if [ -f "$kept" ]; then kept=". The merge is kept in $kept and would be used again: rm $kept, then run the finish again without --resolved"; else kept=''; fi
  trailer_merge_gate "feature finish" "$BR" "$m" "qargi did not write that line: a commit-msg or prepare-commit-msg hook, a commit template or the runtime's attribution text added it. Remove it there (git config core.hooksPath, .git/hooks, commit.template), then run qargi feature finish $NAME_ARG again$kept"
  trailer_gate "feature finish" "$BR" "$m" "They came in with the merge into develop as built (${m:0:12}): the commits of $BR at the head the plan covers have no such line. The merge has to be made anew, from develop and $BR alone$kept"
}
# join_ready_lines HEAD -> for a join, the checks of join_finish_gate that need no marshal, as lines of finishable_gate (it reads and adds to its codes and lines):
# more than two features (join-too-many), an open run of a member (feature-runs-open, the code of the join's own), a member's head outside the join (join-member-moved)
join_ready_lines() {
  local m e out rc d sl ro st cmd extra n mlines bad
  join_scan "$1"
  [ "${#JN[@]}" -gt 0 ] || return 0
  if [ "$JTOTAL" -gt 2 ]; then
    codes+=(join-too-many); lines+=$'\n'"  join-too-many: $BR joins $JTOTAL features$([ -z "$JNEST" ] || echo " ($JNEST)")$(join_own_words), two at most; clear it: finish the others on runs of their own, and rebuild the join with two"
  fi
  e=$(join_other_what)
  if [ -n "$e" ]; then
    codes+=(join-other-feature); lines+=$'\n'"  join-other-feature: $BR holds ${e#*$'\t'}; clear it: rebuild the join from its members, each merged straight into it with qargi feature merge $NAME_ARG feature/NAME"
  fi
  for m in "${JN[@]}"; do
    rc=0; out=$(pymod lead_usage open-runs --state "$DA_STATE" --conf "$DA_CONF" --project "$PROJ" --feature "$m" </dev/null 2>&1) || rc=$?
    [ "$rc" != 0 ] || [ -n "$out" ] || continue
    n=0 bad='' mlines=''
    [ "$rc" = 1 ] && [ -n "$out" ] || bad="lead_usage.py exited $rc: $(printf '%s' "$out" | head -1 | cut -c1-200)"
    while [ -z "$bad" ] && IFS=$'\t' read -r d sl ro st cmd extra; do
      [ -n "$d" ] || continue
      if [ -n "$sl" ] && [ -n "$ro" ] && [ -n "$st" ] && [ -n "$cmd" ] && [ -z "$extra" ]; then n=$((n + 1)); mlines+=$'\n'"    $d ($ro $sl): $st; $cmd"; else bad="invalid reader output"; fi
    done <<<"$out"
    [ -n "$bad" ] || [ "$n" -gt 0 ] || bad="empty reader output"
    printf ' %s ' "${codes[@]}" | grep -qF ' feature-runs-open ' || codes+=(feature-runs-open)
    if [ -n "$bad" ]; then lines+=$'\n'"  feature-runs-open: the open runs of the member feature/$m could not be listed ($bad), and finish refuses until they can be; clear it: repair the registry of local runs that qargi local list reads"
    else lines+=$'\n'"  feature-runs-open: $n run(s) of the member feature/$m are open; clear it: take in or drop each run as its line says:$mlines"; fi
  done
  for e in ${JMOVED[@]+"${JMOVED[@]}"}; do
    printf ' %s ' "${codes[@]}" | grep -qF ' join-member-moved ' || codes+=(join-member-moved)
    lines+=$'\n'"  join-member-moved: feature/${e%% *} is at $(cut -c1-12 <<<"${e#* }"), which the join does not hold (it moved after it was merged); clear it: qargi feature merge $NAME_ARG feature/${e%% *}"
  done
}
# finishable_end HEAD LINES CODE... -> nothing without a code; else the refusal verify-not-finishable with LINES under more, or with --checkpoint the same as a note
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
finishable_end() {
  local h=$1 lines=$2 checks
  shift 2
  [ $# -gt 0 ] || return 0
  checks=$(IFS=,; echo "$*")
  lines="feature finish would refuse $BR at ${h:0:12} today:$lines"
  if [ -n "$CHECKPOINT" ]; then
    notice verify-not-finishable verb="feature verify" branch="$BR" checks="$checks"
    printf '  more: %s\n  more: --checkpoint: the run goes on as a deliberate checkpoint; its pass is an ordinary pass, and finish makes these checks again\n' "$lines" >&2
    return 0
  fi
  REFUSE_MORE="$lines"$'\n'"nothing was run, queued or recorded, and no waiver was spent; --checkpoint runs it anyway as a deliberate checkpoint"
  refuse verify-not-finishable verb="feature verify" branch="$BR" checks="$checks"
}
# review_note HEAD -> one line: the newest review entry of the history whose base is this feature (qargi review check of a report-only run based on feature/NAME
# writes one), with its verdict, the commit it was based on, the slug of the run and how many commits the head is past it; or that there is none; or, when the history
# cannot be read, that it could not (never "no review entry"). The entries are chosen by their base before the limit (history.py --base, then --limit 1), so the newest
# is found however many entries came after it. A note, never a refusal: a review entry is evidence and no sign-off (any report-only run based on the feature leaves one),
# and the history never fails a verb. The lines on the sign-off of the head come first (signoff_note, lib/feature_review.sh); an entry that is one is named so here.
review_note() {
  signoff_note "$1"
  local e v sha slug far doc rc=0 why
  local -a q=(python3 -I "$(dirname "$HISTW")/history.py" --project "$PROJ" --kind review --base "$BR" --limit 1 --json)
  doc=$("${q[@]}" </dev/null 2>/dev/null) || rc=$?
  if [ "$rc" = 0 ]; then e=$(jq -ce '.entries | if type == "array" then (.[0] // {}) else error("no entries") end' <<<"$doc" 2>/dev/null) || rc=$?; fi
  if [ "$rc" != 0 ]; then
    why=$("${q[@]}" </dev/null 2>&1 >/dev/null | grep -v '^qargi: warning: ' | head -1 | tr -d '[:cntrl:]' | cut -c1-200); why=${why#qargi: }
    echo "review: the history could not be read (${why:-its document is not a list of entries}), so whether a review entry is based on $BR is not known"; return 0
  fi
  if [ "$e" = '{}' ]; then echo "review: no review entry based on $BR in the history"; return 0; fi
  v=$(jq -r '.verdict' <<<"$e"); sha=$(jq -r '.base_sha // ""' <<<"$e"); slug=$(jq -r '.slug // "unknown"' <<<"$e" | tr -d '[:cntrl:]' | cut -c1-80)
  local note=' (a note: no sign-off, refuses nothing)'   # any report-only run based on the feature leaves such an entry
  [ "$(jq -r '.signoff | type' <<<"$e")" != object ] || note=' (the sign-off of that commit)'
  if [ -z "$sha" ]; then echo "review: $v by $slug (the entry names no commit)$note"
  elif [ "$sha" = "$1" ]; then echo "review: $v at ${sha:0:12} by $slug, this head$note"
  elif g merge-base --is-ancestor "$sha" "$1" 2>/dev/null; then far=$(g rev-list --count "$sha..$1"); echo "review: $v at ${sha:0:12} by $slug, $far commit(s) behind$note"
  else echo "review: $v at ${sha:0:12} by $slug, a commit that is not in the history of $BR at ${1:0:12}$note"
  fi
}
# develop_inside_lines -> for each open feature whose whole-suite record is a pass at its head (verified, the current command and verify.environment), whether develop is
# still inside that head: a note, the moment develop moved on (a finish, a fetch) the pass can no longer be finished on. Nothing when no feature holds such a pass.
develop_inside_lines() {
  local b hd v d first=1
  d=$(sha_of develop); [ -n "$d" ] || return 0
  for b in $(g for-each-ref --format='%(refname:short)' 'refs/heads/feature/*'); do
    hd=$(sha_of "$b"); v=$(verified "$b")
    [ "$v" = "$hd pass" ] || continue
    [ -z "$first" ] || { echo "develop (${d:0:12}) against the features that hold a pass at their head:"; first=''; }
    if GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$d" "$hd"; then echo "  $b: develop is inside its verified head"
    else echo "  $b: develop has moved on by $(g rev-list --count "$hd..$d") commit(s) since its verified head: qargi feature sync ${b#feature/} and a new run are due"; fi
  done
}
# A join: a feature that two reviewed features were merged into (qargi feature merge JOIN feature/A, feature/B), so that one whole-suite run, one finish and one
# approval cover both; never more than two. The members are read from the history of the join, not from a record: each merge on its first-parent line since it
# parted from develop whose subject is the one feature merge writes, "Merge branch 'feature/NAME' into feature/JOIN", names a member, and its second parent is the
# member's head as it was merged (the newest merge of a name counts). A plain feature that merged only task branches has no member, and nothing below changes for it.
# join_members REF INTO -> one line "NAME HEAD" for each member of REF (a feature head, INTO its branch name), oldest merge first
join_members() {
  local ps subj n p2 p3 seen=' ' out=''
  while IFS=$'\t' read -r ps subj; do
    case $subj in "Merge branch 'feature/"*"' into $2") ;; *) continue;; esac
    n=${subj#"Merge branch 'feature/"}; n=${n%"' into $2"}
    [[ $n =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] && [ "${#n}" -le 40 ] && [ "feature/$n" != "$2" ] || continue
    read -r _ p2 p3 <<<"$ps"; [ -n "$p2" ] && [ -z "$p3" ] || continue
    case $seen in *" $n "*) continue;; esac
    seen+="$n "; out="$n $p2"$'\n'"$out"
  done < <(GIT_NO_REPLACE_OBJECTS=1 g log --first-parent --merges --format='%P%x09%s' "develop..$1" 2>/dev/null)
  printf '%s' "$out"
}
# join_merge_subject INTO MEMBER -> the merge of a member into the join (MERGED, from merge_step) as join_members reads it: a merge whose subject is not the one
# feature merge writes (a conflict resolved and committed by hand with a subject of its own, or one a hook edited) is made again with that subject, the same tree,
# parents, author and committer, its own message kept below the subject, so finish sees the member (its marshal, its runs, its head, the landing). A merge that
# git cannot read or write, or that join_members does not then name as the member, is a failure (fail: the rewrite gives every merge the subject and the parents
# join_members reads, so no lead meets it in normal use), nothing moved. Nothing for a merge that has the subject.
join_merge_subject() {
  local want="Merge branch '$EXTRA' into $BR" id
  if [ "$(GIT_NO_REPLACE_OBJECTS=1 g log -1 --format=%s "$MERGED")" != "$want" ]; then
    id=$(GIT_NO_REPLACE_OBJECTS=1 g log -1 --date=raw --format='%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd' "$MERGED" | tr '\0' '\n') || fail "could not read the merge of $EXTRA: nothing was moved"
    local -a a; mapfile -t a <<<"$id"
    MERGED=$({ printf '%s\n\n' "$want"; GIT_NO_REPLACE_OBJECTS=1 g log -1 --format=%B "$MERGED"; } | GIT_AUTHOR_NAME=${a[0]} GIT_AUTHOR_EMAIL=${a[1]} GIT_AUTHOR_DATE=${a[2]} \
      GIT_COMMITTER_NAME=${a[3]} GIT_COMMITTER_EMAIL=${a[4]} GIT_COMMITTER_DATE=${a[5]} GIT_NO_REPLACE_OBJECTS=1 g commit-tree "$MERGED^{tree}" -p "$1" -p "$2" -F -) \
      || fail "could not give the merge of $EXTRA the subject $want: nothing was moved"
    echo "note: the merge of $EXTRA has the subject \"$want\" (its tree and parents are the ones resolved, its own message is kept below), so the join names the member" >&2
  fi
  join_members "$MERGED" "$BR" | grep -qxF "$jm $2" || fail "the merge of $EXTRA into $BR does not name it as a member of the join (its subject must be $want): nothing was moved"
}
# join_own HEAD -> the first commit of the join's own work, the work $BR at HEAD held before its first member merge (all of it when no member is merged yet): a
# commit on its first-parent line since develop, oldest first, that is no merge, or a merge with a parent after its first that develop does not hold (a task merge, or a merge of several branches at once, whatever its subject; a sync with
# develop is no work of its own). Empty when there is none. Such a join counts as one feature itself, so it may take one member only; a task merge or a commit
# after the first member merge is free: it is the fix of a failed run of the join.
join_own() {
  local c ps subj p2 p3 n p
  while IFS=$'\t' read -r c ps subj; do
    read -r _ p2 p3 <<<"$ps"
    case $subj in "Merge branch 'feature/"*"' into $BR")
      n=${subj#"Merge branch 'feature/"}; n=${n%"' into $BR"}
      if [ -n "$p2" ] && [ -z "$p3" ] && [[ $n =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] && [ "${#n}" -le 40 ] && [ "feature/$n" != "$BR" ]; then return 0; fi;;
    esac
    [ -n "$p2" ] || { echo "$c"; return 0; }
    for p in $p2 $p3; do GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$p" develop 2>/dev/null || { echo "$c"; return 0; }; done
  done < <(GIT_NO_REPLACE_OBJECTS=1 g log --first-parent --reverse --format='%H%x09%P%x09%s' "develop..$1" 2>/dev/null)
}
# join_scan HEAD -> the members of $BR at HEAD: JN (names), JH (the heads as merged), JC (the heads now, empty for a branch that is gone), JTOTAL (the features
# the join holds: its members and theirs, and the join itself when it has work of its own before its first member merge), JOWN (join_own of HEAD, for a join only),
# JNEST (the members that are joins themselves, "feature/A (of feature/X ...)"), JMOVED (the members whose head now is not inside HEAD, "NAME HEAD" each), JSTRAY
# (join_strays of HEAD, for a join only)
JN=() JH=() JC=() JTOTAL=0 JOWN='' JNEST='' JMOVED=() JSTRAY=()
join_scan() {
  local n mh cur sub i
  JN=() JH=() JC=() JTOTAL=0 JOWN='' JNEST='' JMOVED=() JSTRAY=()
  while read -r n mh; do
    [ -n "$n" ] || continue
    cur=$(sha_of "feature/$n")
    JN+=("$n"); JH+=("$mh"); JC+=("$cur"); JTOTAL=$((JTOTAL + 1))
    sub=$(join_members "$mh" "feature/$n" | awk '{print "feature/" $1}' | tr '\n' ' ')
    if [ -n "$sub" ]; then JNEST+="${JNEST:+, }feature/$n (of ${sub% })"; JTOTAL=$((JTOTAL + $(wc -w <<<"$sub"))); fi
  done < <(join_members "$1" "$BR")
  if [ "${#JN[@]}" -gt 0 ]; then JOWN=$(join_own "$1"); [ -z "$JOWN" ] || JTOTAL=$((JTOTAL + 1)); fi
  for i in "${!JN[@]}"; do
    [ -z "${JC[i]}" ] || GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "${JC[i]}" "$1" 2>/dev/null || JMOVED+=("${JN[i]} ${JC[i]}")
  done
  [ "${#JN[@]}" = 0 ] || join_strays "$1"
}
# join_strays HEAD... -> JSTRAY: each open feature but $BR and the members (JN) whose head is inside one of HEAD... and not inside develop ("feature/NAME"): the work
# of a feature that reached the join other than as a member (through a task branch based on it, through a member, through a member that is a join itself, or by a
# merge with another subject), which no check of finish sees and no landing takes
join_strays() {
  local b c x d
  JSTRAY=()
  d=$(sha_of develop)
  while read -r b; do
    [ -n "$b" ] && [ "$b" != "$BR" ] || continue
    case " ${JN[*]} " in *" ${b#feature/} "*) continue;; esac
    c=$(sha_of "$b"); [ -n "$c" ] || continue
    [ -z "$d" ] || ! GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$c" "$d" 2>/dev/null || continue
    for x in "$@"; do if GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$c" "$x" 2>/dev/null; then JSTRAY+=("$b"); break; fi; done
  done < <(g for-each-ref --format='%(refname:short)' 'refs/heads/feature/*')
}
# join_other_what -> empty when the join holds the work of its members only; else "FEATURE<TAB>why", the first member that is a join itself (JNEST) or else the
# first other feature whose work it holds (JSTRAY)
join_other_what() {
  if [ -n "$JNEST" ]; then printf '%s\t%s' "${JNEST%% (*}" "a member that is a join itself ($JNEST): finish would check and land only the member, not the features inside it"
  elif [ "${#JSTRAY[@]}" -gt 0 ]; then printf '%s\t%s' "${JSTRAY[0]}" "the work of $(printf '%s, ' "${JSTRAY[@]}" | sed 's/, $//'), which reached it other than as a member (through a task branch based on it, through a member, or by a merge with another subject): finish would neither check nor land it"
  fi
}
# join_line I HEAD -> how member I of the scan of HEAD stands, for status and the plan
join_line() {
  local n=${JN[$1]} mh=${JH[$1]} cur=${JC[$1]} h=$2
  if [ -z "$cur" ]; then echo "feature/$n, merged at ${mh:0:7}: no branch now"
  elif GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$cur" "$h" 2>/dev/null; then echo "feature/$n at ${cur:0:7}, inside the join"
  else echo "feature/$n at ${cur:0:7}, merged at ${mh:0:7}: it moved since, and the join does not hold its head"; fi
}
# join_own_words -> ", and it holds work of its own ...", the clause that says the join counts itself (JOWN), or nothing
join_own_words() { [ -z "$JOWN" ] || echo ", and it holds work of its own before its first member merge (from ${JOWN:0:12}), which counts as one feature"; }
# join_too_many VERB -> refuses (join-too-many, exit 1) when the scan found more than two features in the join
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
join_too_many() {
  [ "$JTOTAL" -gt 2 ] || return 0
  REFUSE_MORE="$BR joins $(printf 'feature/%s ' "${JN[@]}" | sed 's/ $//')${JNEST:+, and these are joins themselves: $JNEST}$(join_own_words); nothing was changed"
  refuse join-too-many verb="$1" branch="$BR" count="$JTOTAL"
}
# join_other VERB -> refuses (join-other-feature, exit 1) when the join holds the work of a feature that is not a member, or a member is a join itself
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
join_other() {
  local w
  w=$(join_other_what); [ -n "$w" ] || return 0
  REFUSE_MORE="$BR holds ${w#*$'\t'}; nothing was changed"
  refuse join-other-feature verb="$1" branch="$BR" feature="${w%%$'\t'*}"
}
# join_finish_gate HEAD -> for a join (join_scan of HEAD), before the plan of finish and after the graft gate (no ancestry is read through a graft): no other lead
# holds a member (the marshal check, as for the join itself: a member nobody leads passes, and its lease is released when it lands; in a dry run the question that
# writes nothing), the join holds two features at most (join-too-many), no run of a member is open (feature-runs-open, as for the join's own
# runs), and the head of each member is inside the join (join-member-moved): the run of the join did not see a member's later commits. Nothing for a plain feature.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
join_finish_gate() {
  local n cur
  join_scan "$1"
  [ "${#JN[@]}" -gt 0 ] || return 0
  for n in "${JN[@]}"; do
    if [ -z "$DRY_RUN" ]; then marshal_gate "$n"; elif [ -n "$(sha_of "feature/$n")" ]; then marshal_dry "$n"; fi
  done
  join_too_many "feature finish"
  join_other "feature finish"
  for n in "${JN[@]}"; do open_run_gate "$n" "feature $n, a member of the join $NAME_ARG," "finish the join"; done
  [ "${#JMOVED[@]}" = 0 ] && return 0
  n=${JMOVED[0]%% *} cur=${JMOVED[0]#* }
  REFUSE_MORE="feature/$n is at ${cur:0:12}, which $BR at ${1:0:12} does not hold: it moved after it was merged into the join, and the run of the join did not see it. Merge it again (qargi feature merge $NAME_ARG feature/$n), sync, verify, then finish; nothing was changed"
  refuse join-member-moved verb="feature finish" branch="$BR" member="feature/$n" head="${cur:0:12}"
}
# join_plan -> for the members of the scan, the lines the token of finish covers (JPLAN: "feature/NAME HEAD ORIGIN-TIP" each, - for none, with the labels
# JLABELS), the members of the intent record (JMEMB, a JSON list of {name, head, rdel}), and the tip of each member's branch on origin that the finish deletes
# with it (branches.delete_merged local+remote, asked live; JRDEL is set when there is one). All empty for a plain feature.
JPLAN='' JLABELS='' JMEMB='' JRDEL='' JRD=() JRNOTE=()
join_plan() {
  local i n cur rd
  JPLAN='' JLABELS='' JMEMB='' JRDEL='' JRD=() JRNOTE=()
  [ "${#JN[@]}" -gt 0 ] || return 0
  JMEMB='[]'
  for i in "${!JN[@]}"; do
    n=${JN[i]} cur=${JC[i]} rd='' JRNOTE[i]=''
    if [ -n "$cur" ] && [ -z "$KEEP$FR" ] && [ "$DELETE_MERGED" = local+remote ] && g remote get-url origin >/dev/null 2>&1; then
      remote_tip "feature/$n"
      case $RSTATE in
        found) if g merge-base --is-ancestor "$RTIP" "$cur" 2>/dev/null; then rd=$RTIP JRDEL=1; else JRNOTE[i]="origin/feature/$n (${RTIP:0:7}) has commits the member lacks: it is not deleted there"; fi;;
        unchecked) JRNOTE[i]="origin could not be asked ($RWHY): origin/feature/$n is not deleted";;
      esac
    fi
    JRD[i]=$rd
    JPLAN+="feature/$n ${cur:--} ${rd:--}"$'\n'; JLABELS+=" member:ref"
    JMEMB=$(jq -c --arg n "$n" --arg h "$cur" --arg r "$rd" '. + [{name:$n, head:$h, rdel:$r}]' <<<"$JMEMB")
  done
}
# join_plan_lines -> the members in the plan of finish, each with what the finish does to it
join_plan_lines() {
  local i n cur
  echo "join of ${#JN[@]} feature(s): one finish covers each member at the head named here"
  for i in "${!JN[@]}"; do
    n=${JN[i]} cur=${JC[i]}
    if [ -z "$cur" ]; then echo "  member: feature/$n, merged at ${JH[i]:0:7}: no branch now (nothing is deleted, its lease is left as it is)"; continue; fi
    echo "  member: feature/$n at ${cur:0:7}, inside the join: it lands with the join when develop holds its head ($([ -n "$KEEP" ] && echo "its branch is kept" || echo "feature/$n is deleted")${JRD[i]:+, origin/feature/$n (${JRD[i]:0:7}) is deleted}, its lease released); a member that moves before then$([ -n "$KEEP" ] || echo ", or that is checked out outside the worktree root then,") is kept and named"
    [ -z "${JRNOTE[i]}" ] || echo "    note: ${JRNOTE[i]}"
    [ -n "$KEEP" ] || journal_reach_plan local "refs/heads/feature/$n" "$cur" "    "
    [ -z "${JRD[i]}" ] || journal_reach_plan remote "refs/heads/feature/$n" "${JRD[i]}" "    "
  done
}
# finish_worktrees BRANCH... -> WTS, {BRANCH: {path, files, why}} (files as wt_count prints them, empty with its reason in why when the worktree cannot go), and WTLINES for the
# token. A worktree with uncommitted changes is left out: its branch is not deleted either.
WTS='{}' WTLINES=''
finish_worktrees() {
  local b w wf why
  WTS='{}' WTLINES=''
  for b in "$@"; do
    w=$(wt_of "$b")
    [ -n "$w" ] && ! wt_dirty "$w" >/dev/null || continue
    why=''; wf=$(wt_count "$w") || { why=$wf; wf=''; }
    WTS=$(jq -c --arg b "$b" --arg w "$w" --arg f "$wf" --arg y "$why" '.[$b] = {path: $w, files: $f, why: $y}' <<<"$WTS")
    WTLINES+="worktree $b $w ${wf:-kept}"$'\n'
  done
}
# finish_worktree_fate WORKTREE FILES -> what finish does with the worktree now: 0 with its files in FW when it goes, 1 with the reason in FW when it stays. FILES: what the plan of the
# finish counted; empty for a worktree that is not in it, or that it kept: only one without such files goes then
finish_worktree_fate() {
  ! FW=$(wt_dirty "$1") || return 1
  FW=$(wt_count "$1") || return 1
  if [ -n "$2" ]; then [ "$FW" = "$2" ] || { FW='its ignored or untracked files changed since the plan'; return 1; }
  elif [ "${FW%% *}" != 0 ]; then FW="the plan of this finish did not cover the ${FW%% *} ignored or untracked file(s) in it"; return 1; fi
}
finish_worktree_lines() {
  local b w wf why step
  while IFS=$'\t' read -r b w wf why; do
    # on the completion of a finish that was cut off, what stands in the record may be done, or may have changed
    [ -n "$b" ] && [ -e "$w" ] && [ -n "$(sha_of "$b")" ] || continue
    if [ -n "$RESUMING" ]; then
      step=members; [ "$b" != "$BR" ] || step=branch
      if intent_marked "$key" "$step"; then wf=- why='the finish kept both'
      elif [ "$(wt_of "$b")" != "$w" ]; then wf=- why='it holds another branch now, or none'
      elif finish_worktree_fate "$w" "${wf#-}"; then wf=$FW; else wf=- why=$FW; fi
    fi
    if [ "$wf" = - ]; then echo "worktree of $b: $w stays, and so does the branch here: $why"
    else wf=$(wt_kept_line "$wf"); echo "worktree of $b: $w is removed${wf:+ ($wf)}"; fi
  done < <(jq -r 'to_entries[] | [.key, .value.path, (if .value.files == "" then "-" else .value.files end), .value.why] | @tsv' <<<"$WTS")
}
# finish_worktree_go BRANCH -> 0 when no worktree holds BRANCH any more, so it can be deleted; 1 when both stay, the reason and the next step on standard error
finish_worktree_go() {
  local w wf why='' next="then qargi branch prune --project $PROJ, which archives the files git does not keep and removes both"
  w=$(wt_of "$1")
  if [ -z "$w" ]; then
    w=$(jq -r --arg b "$1" '.[$b].path // empty' <<<"$WTS")
    [ -n "$w" ] && [ -e "$w" ] || return 0
    why='it is still there, but holds another branch now, or none' next="and remove it yourself if nothing needs it, then qargi branch prune --project $PROJ, which deletes the branch"
  fi
  wf=$(jq -r --arg b "$1" --arg w "$w" '.[$b] // {} | if .path == $w then .files else "" end' <<<"$WTS")
  if [ -z "$why" ] && ! finish_worktree_fate "$w" "$wf"; then why=$FW; fi
  if [ -z "$why" ] && why=$(wt_archive "$1" "$w" "$FW" feature:finish-worktree); then
    ! wt_drop "$1" "$w" || return 0
    why=$WT_WHY
  fi
  echo "qargi: warning: kept $1 and its worktree $w: $why. The merge into develop is done and needs neither. Next: look at $w, $next" >&2
  return 1
}
# join_land -> in the tail of finish (fresh or completed), once develop holds the merge: each member of the record (JMEMB) whose head now is the one the plan
# named and is inside develop lands (its branch is deleted as finish deletes its own, unless --keep, its tip on origin too when the plan named it, and its lease is released); a member
# that moved after the plan (to a head develop holds or not), or whose branch is not deleted because it is checked out outside the worktree root or in a worktree with
# uncommitted changes, is kept and named, its lease with it
join_land() {
  local n mh rd cur w dv del
  dv=$(sha_of develop)
  while read -r n mh rd <&3; do
    [ -n "$n" ] || continue
    [ "$rd" != - ] || rd=''
    cur=$(sha_of "feature/$n")
    if [ -z "$cur" ]; then echo "member feature/$n: no branch now, nothing deleted"; continue; fi
    if ! GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$cur" "$dv"; then
      echo "note: member feature/$n is at ${cur:0:7}, which develop does not hold (it moved after it was merged into the join): it is kept, and so is its lease; finish it on a run of its own" >&2
      continue
    fi
    if [ "$cur" != "$mh" ]; then   # the one approval covered the member at the head of the plan: one moved to another head, even one develop holds, is not deleted on it
      echo "note: member feature/$n is at ${cur:0:7}, not at $([ "$mh" = - ] && echo "the head the plan named (it named none)" || echo "${mh:0:7}, the head the plan named"): it is kept, and so is its lease" >&2
      continue
    fi
    del=''
    if [ -z "$KEEP" ]; then
      w=$(held "feature/$n")
      # a branch that is not deleted stays open: it keeps its lease, as a member that moved does (only --keep keeps the branch and releases the lease)
      if [ -n "$w" ] && ! wt_in_root "$w"; then echo "note: member feature/$n is checked out in $w: it is not deleted, and so its lease is kept" >&2; continue
      elif [ -n "$w" ] && wt_dirty "$w" >/dev/null; then echo "note: member feature/$n is checked out in $w, which has uncommitted changes: it is not deleted, and so its lease is kept" >&2; continue
      elif ! finish_worktree_go "feature/$n"; then echo "note: member feature/$n is not deleted, and so its lease is kept" >&2; continue
      else
        g update-ref -d "refs/heads/feature/$n" "$cur"
        journal_reach local "refs/heads/feature/$n" "$cur" feature:finish; journal_ref "$REPO" "refs/heads/feature/$n" "$cur" "" feature:finish; del=1
      fi
    fi
    marshal_finish "$PROJ" "$n" || echo "qargi: warning: the marshal record of $n was not marked finished (see above); it landed with the join" >&2
    echo "landed member feature/$n (develop holds its head ${cur:0:7})${del:+; deleted feature/$n}; its lease is released"
    [ -n "$del" ] && [ -n "$rd" ] && g remote get-url origin >/dev/null 2>&1 || continue
    if [ "$PDEST" = - ]; then echo "note: the record of this finish does not name the push addresses of origin its plan covered: origin/feature/$n is not deleted" >&2
    elif ! origin_dest_held "$PDEST" "$PFP" "the deletion of feature/$n"; then echo "note: origin/feature/$n is not deleted: a push to origin does not go where the plan of the finish showed" >&2
    else
      push_journal_url ${OD_RAW[@]+"${OD_RAW[@]}"}
      if g ${PLAIN[@]+"${PLAIN[@]}"} push -q --no-follow-tags --force-with-lease="refs/heads/feature/$n:$rd" origin ":refs/heads/feature/$n" 2>/dev/null; then
        journal_reach remote "refs/heads/feature/$n" "$rd" feature:finish
        if [ -n "$PJ_URL" ]; then journal_line "$REPO" "refs/heads/feature/$n" "$rd" "" feature:finish "$PJ_URL" ''; else echo "qargi: warning: the deletion of origin/feature/$n is not journaled ($PJ_WHY)" >&2; fi
        echo "deleted origin/feature/$n"
      else echo "note: could not delete origin/feature/$n (it moved, or origin refused)" >&2; fi
    fi
  done 3< <(jq -r '.[] | [.name, (if .head == "" then "-" else .head end), (if .rdel == "" then "-" else .rdel end)] | join(" ")' <<<"$JMEMB")   # fd 3: no step of the loop reads its lines
}
# sync_numbers REF: with the answer release.changelog.numbered, a warning when the changelog at REF has duplicate item numbers (the sync is done either way;
# feature finish refuses until they are renumbered)
sync_numbers() {
  local r
  r=$(changelog_check "$1") || { echo "qargi: warning: $BR has duplicate changelog item numbers (release.changelog.numbered); feature finish refuses until they are renumbered:" >&2; printf '%s\n' "$r" | sed 's/^/  /' >&2; }
}

# push_outcome OUT REF OLD NEW -> PS_STATE, PS_OLD, PS_NEW and PS_WHY: what the push whose --porcelain output is OUT reported for REF, read whatever the push's exit
# status. The report has one section for each push address of origin ("To ADDRESS" first); a push to several is several: each section is that address's own outcome,
# and no journal line, which names one repository, can stand for them all (whether every one took the push is git's exit status). Of one address: updated (OLD..NEW,
# OLD...NEW for a forced update, a ref it created or deleted), with the old value from the summary (none for a created ref; the caller's OLD for a deletion, whose
# summary names none) and the new one from FROM when the caller pushed an object named in full, else NEW, the object the caller held the named source ref at while
# git pushed it (an abbreviation is OLD or NEW in full when it is their prefix, else the object of this repository it names); unchanged (=: origin had it, nothing
# moved); rejected (!); unknown when the report has no line for REF or a value cannot be told in full. The same as in lib/release.sh, which this script does not source.
push_outcome() {
  local line flag spec sum from to a b n
  PS_STATE=unknown PS_OLD='' PS_NEW='' PS_WHY="the push reported nothing for $2"
  n=$(grep -c '^To ' <<<"$1")
  if [ "$n" -gt 1 ]; then PS_STATE=several PS_WHY="the push went to $n push addresses of origin, and a journal line names one repository"; return 0; fi
  while IFS= read -r line; do
    case $line in *$'\t'*$'\t'*) ;; *) continue;; esac
    flag=${line%%$'\t'*} spec=${line#*$'\t'}; sum=${spec#*$'\t'} spec=${spec%%$'\t'*}
    to=${spec##*:} from=${spec%:*}
    [ "$to" = "$2" ] || continue
    case $flag in
      ' '|'+') sum=${sum%% *}; a=${sum%%..*} b=${sum##*..}
               PS_OLD=$(push_full "$a" "$3") PS_NEW=$(push_full "$b" "$4")
               if [[ $from =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]] && [[ $from == "$b"* ]]; then PS_NEW=$from; fi;;
      '*') if [[ $from =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]]; then PS_NEW=$from; else PS_NEW=$4; fi;;
      '-') PS_OLD=$3
           if [ -n "$PS_OLD" ]; then PS_STATE=updated PS_WHY=''; else PS_WHY="the push deleted $2 and named no old value"; fi
           return 0;;
      '=') PS_STATE=unchanged PS_OLD=$4 PS_NEW=$4 PS_WHY="origin had $2 at that value already"; return 0;;
      '!') PS_STATE=rejected PS_WHY="origin rejected $2 ($sum)"; return 0;;
      *) PS_WHY="the push reported $2 as '$flag $sum'"; return 0;;
    esac
    if [ -z "$PS_NEW" ] || { [ "$flag" != '*' ] && [ -z "$PS_OLD" ]; }; then PS_WHY="the push reported $2 as '$sum', which does not name its objects in full here"; return 0; fi
    PS_STATE=updated PS_WHY=''; return 0
  done <<<"$1"
  return 0
}
# push_full ABBREV FULL -> FULL when ABBREV is its prefix, else the object of this repository that ABBREV names, else nothing
push_full() {
  [ -n "$1" ] || return 0
  if [ -n "$2" ] && [[ $2 == "$1"* ]]; then printf '%s\n' "$2"; return 0; fi
  g rev-parse -q --verify "$1^{object}" 2>/dev/null || true
}
# push_journal_url ADDRESS... -> PJ_URL: the key (url_key) of origin's fetch address, which the journal line of a push names, read right before the push with the push
# addresses it goes to (ADDRESS..., read for the check before it), never after it. Empty, with PJ_WHY, when such a line would not stand for the repository the push went
# to: origin has several push addresses, its push address is not its fetch address (compared as git gives them, byte for byte: the key drops .git, a trailing / and
# credentials, so /x/docs and /x/docs.git, two repositories, have one key), or the fetch address carries a query string (which the line does not keep).
push_journal_url() {
  local f
  PJ_URL='' PJ_WHY=''
  f=$(g remote get-url origin 2>/dev/null) || f=''
  if [ $# != 1 ] || [ -z "$f" ]; then PJ_WHY="origin has $# push addresses, and a journal line names one repository"
  elif [[ $f == *\?* ]]; then PJ_WHY="origin's fetch address carries a query string, which a journal line does not keep"
  elif [ "$1" != "$f" ]; then PJ_WHY="origin's push address is not its fetch address, which a journal line names, so the line would not stand for the repository the push went to"
  else PJ_URL=$(url_key "$f"); fi
}
# push_receipt OUT REF OLD NEW -> the receipt of REF, as JSON {state, old, new, url, why}: push_outcome, with url PJ_URL for a move; a move no journal line can stand
# for (PJ_URL empty) is unjournaled, with PJ_WHY. A finish keeps its receipts in its intent record before it journals anything.
push_receipt() {
  local st w
  push_outcome "$@"; st=$PS_STATE w=$PS_WHY
  if [ "$st" = updated ] && [ -z "$PJ_URL" ]; then st=unjournaled w=$PJ_WHY; fi
  jq -nc --arg s "$st" --arg o "$PS_OLD" --arg n "$PS_NEW" --arg u "$PJ_URL" --arg w "$w" '{state:$s, old:$o, new:$n, url:(if $s == "updated" then $u else "" end), why:$w}'
}
# receipts_journal KEY VERB -> a journal line for each ref of the finish's intent record whose receipt is a move its push reported (updated): from the reported values,
# naming the repository the receipt names. The others are said and get none: unknown (the finish was cut off before it kept the report of its push, so no move was
# observed: a resume journals only what a receipt holds), unjournaled or several (no line can stand for the repository the push went to), rejected; unchanged needs none.
receipts_journal() {
  local f ref st o n u w
  f=$(intent_file "$1")
  while IFS=$'\x1f' read -r ref st o n u w; do
    case $st in
      updated) journal_line "$REPO" "$ref" "$o" "$n" "$2" "$u" '';;
      unchanged) ;;
      unknown) echo "qargi: warning: the push of $ref is not journaled: this finish kept no report of it (it was cut off before it read the report of its push), and a journal line is written only for a move a push reported; a run prepared before it will not verify" >&2;;
      *) echo "qargi: warning: the push of $ref is not journaled ($w): a run prepared before it will not verify" >&2;;
    esac
  done < <(jq -r '.refs[] | [.ref, (.receipt.state // "unknown"), (.receipt.old // ""), (.receipt.new // ""), (.receipt.url // ""), (.receipt.why // "")] | join("\u001f")' "$f")
}
# finish_dests_have KEY ADDRESS... -> 0 when every push address of origin (ADDRESS..., which the caller compared with the ones the interrupted finish's plan covered)
# holds each ref of the finish's record at the value the finish pushed, each address asked live on its own (git ls-remote, at most QARGI_REMOTE_TIMEOUT seconds).
# The question of the resume (intent_probe) went to origin's fetch address, whose answer does not show that the push reached every push address. An address that is
# origin's fetch address exactly is asked through origin by its name, so the settings of remote origin (remote.origin.*: a proxy, an upload-pack program) apply to
# the question as they do to the push; any other address is asked by itself, without them, and FD_NOTE names those addresses for the plan (empty when there are none).
# 1, with FD_WHY, when such an address cannot be asked as it is (url.*.insteadOf rewrites it for a question), an address does not answer, or one lacks a ref.
FD_NOTE=''
finish_dests_have() {
  local f d to out rc ref new got fa q how
  f=$(intent_file "$1"); shift; FD_WHY='' FD_NOTE=''
  fa=$(g remote get-url origin 2>/dev/null) || fa=''
  for d in "$@"; do
    if [ -n "$fa" ] && [ "$d" = "$fa" ]; then q=origin how=''
    else
      to=$(g ls-remote --get-url "$d" 2>/dev/null) || to=''
      [ "$to" = "$d" ] || { FD_WHY="the push address $(od_spell "$d") cannot be asked as it is (url.*.insteadOf rewrites it for a question)"; return 1; }
      q=$d how=' (asked by its address: the settings of remote origin do not apply to it)'
      FD_NOTE+="${FD_NOTE:+ }$(od_spell "$d" | jq -Rr @sh)"
    fi
    rc=0
    # shellcheck disable=SC2046  # the refs of the record are words
    out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote "$q" $(jq -r '.refs[].ref' "$f") 2>&1 </dev/null) || rc=$?
    [ "$rc" = 0 ] || { FD_WHY="the push address $(od_spell "$d") could not be asked$how"; return 1; }
    while IFS='|' read -r ref new; do
      got=$(awk -v r="$ref" '$2 == r {print $1; exit}' <<<"$out")
      [ "$got" = "$new" ] || { FD_WHY="the push address $(od_spell "$d") has $ref at ${got:-nothing}, not at ${new:0:12}$how"; return 1; }
    done < <(jq -r '.refs[] | "\(.ref)|\(.new)"' "$f")
  done
}
# origin_dest -> OD_DEST: the addresses a push to origin goes to (git remote get-url --push --all origin: remote.origin.pushurl, url.X.pushInsteadOf and a second
# remote.origin.url count), each spelled by od_spell (its credentials left out, an ssh account kept), sorted, the one address once, as a JSON array; empty
# without an origin. OD_SHOW is the same for the eye. They are spelled as release site, release push and release finish spell them (lib/release.sh: site_dest,
# dest_spell). OD_DEST is what the plan shows; what binds and is compared is OD_FP, the fingerprint of the push addresses exactly as git gives them (sha256: and
# the digest of the sorted addresses, the one address once, credentials included, of which it shows nothing), as SD_FP of release is; OD_LINE is the two, the line
# of the plan token. The token of finish covers OD_LINE and the record of the finish keeps OD_DEST and OD_FP (ctx.dest, ctx.dest_fp); origin is read again right before the push of develop and the deletion of
# origin's feature branch, which go to origin by its name, and a push that would go elsewhere is not made. It dies (exit 1) when a push address is not valid UTF-8,
# which OD_DEST could not hold exactly.
origin_dest() { origin_dest_read || fail "$OD_ERR"; }
# origin_dest_read -> what origin_dest sets, returning 1 with OD_ERR (the reason) when a push address is not valid UTF-8, for the check right before the push, which
# refuses through its caller
origin_dest_read() {
  local u
  OD_DEST='' OD_SHOW='' OD_ERR='' OD_RAW=() OD_FP='' OD_LINE=''
  g remote get-url origin >/dev/null 2>&1 || return 0
  mapfile -t OD_RAW < <(g remote get-url --push --all origin 2>/dev/null)
  for u in ${OD_RAW[@]+"${OD_RAW[@]}"}; do
    if [ "$(printf '%s' "$u" | jq -Rrj .)" != "$u" ]; then
      OD_ERR="a push address of origin is not valid UTF-8, so it cannot be bound to the approval of the push (the plan and its token would read it as they read an address that differs from it only in those bytes): nothing was changed. Give origin push addresses that are valid UTF-8 (git -C $REPO remote get-url --push --all origin lists them)"
      return 1
    fi
  done
  OD_DEST=$(for u in ${OD_RAW[@]+"${OD_RAW[@]}"}; do od_spell "$u"; done | LC_ALL=C sort -u | jq -R . | jq -sc .)
  OD_SHOW=$(jq -r 'map(@sh) | join(" ")' <<<"$OD_DEST")
  OD_FP=sha256:$(for u in ${OD_RAW[@]+"${OD_RAW[@]}"}; do printf '%s\n' "$u"; done | LC_ALL=C sort -u | sha256sum | cut -c1-64)
  OD_LINE="$OD_DEST $OD_FP"
}
# od_spell URL -> the push address as the approval shows and stores it for the eye (OD_FP binds it), the spelling of dest_spell in lib/release.sh (which this script does not source): the
# credentials left out (the password of an ssh account, the user part of any other URL with a scheme, a query string as ?REDACTED, a fragment), the ssh account kept
od_spell() {
  local u=$1 s r h p q='' user host
  case $u in
    *://*)
      s=${u%%://*} r=${u#*://}; h=${r%%/*}; p=${r#"$h"}
      case $h in *\?*) h=${h%%\?*} q='?REDACTED';; esac
      case $p in *\?*) p=${p%%\?*} q='?REDACTED';; esac
      p=${p%%#*}
      if [[ $h == *@* ]]; then
        user=${h%@*} host=${h##*@}
        case ${s,,} in ssh|git+ssh|ssh+git) h=${user%%:*}@$host;; *) h=$host;; esac
      fi
      printf '%s://%s%s%s\n' "$s" "$h" "$p" "$q";;
    *) printf '%s\n' "$u";;
  esac
}
# origin_dest_held BOUND FP WHAT -> 0 when a push to origin goes where the plan showed (BOUND: OD_DEST as the plan or the record of the finish kept it, for the messages;
# FP: its OD_FP, which is compared; both empty: no origin); else it says so, naming WHAT, and returns 1, and the caller pushes nothing
origin_dest_held() {
  origin_dest_read || { echo "qargi: $OD_ERR" >&2; return 1; }
  [ "$OD_FP" != "$2" ] || return 0
  if [ -z "$2" ]; then echo "qargi: the plan covered no push of $3 (the repository had no origin remote), and origin exists now: nothing was pushed" >&2
  elif [ -z "$OD_DEST" ]; then echo "qargi: the plan covered the push of $3 to origin at $(jq -r 'map(@sh) | join(" ")' <<<"$1" 2>/dev/null || printf '%s' "$1"), and the repository has no origin remote now: nothing was pushed" >&2
  else echo "qargi: the plan covered the push of $3 to origin at $(jq -r 'map(@sh) | join(" ")' <<<"$1" 2>/dev/null || printf '%s' "$1"), and a push to origin goes to $OD_SHOW$(od_alike "$1" "$OD_DEST") now: nothing was pushed" >&2; fi
  return 1
}
# od_alike BOUND NOW -> the note of dest_alike in lib/release.sh: when BOUND and NOW read alike, an address differs in a part the plan does not show
od_alike() { [ "$1" != "$2" ] || printf ' (which reads as the approved addresses: an address differs from them in a part that is not shown, a credential, a query string or what follows a #)'; }
# stored_body COMMIT -> the stored message of the commit (from the first empty line, byte for byte) in BODY_FILE, read with git's replace objects off; a read that fails ends the verb
BODY_FILE=''
stored_body() {
  [ -n "$BODY_FILE" ] || BODY_FILE=$(mktemp "$DA_STATE/proof-body.XXXXXX") || fail "could not make a file for the stored message in $DA_STATE: nothing was changed"
  GIT_NO_REPLACE_OBJECTS=1 g cat-file commit "$1" > "$BODY_FILE" || fail "the stored message of $1 could not be read: nothing was changed"
  sed -i '1,/^$/d' "$BODY_FILE" || fail "the stored message of $1 could not be read: nothing was changed"
}
# finish_tree_gate MERGED HEAD -> refuses (exit 1) unless the merge into develop has the tree the whole suite passed on: a pass counts only for the tree it ran on.
# The repository must have no graft file (graft_gate, finish-graft-file). Each tree is read with git's replace objects off (the tree a commit stores). The tree of MERGED must be the tree of HEAD, the feature head the finish merges
# (finish-tree-unverified, against=head), and HEAD must have no replace ref (finish-head-replaced): a replacement that keeps the root tree can still change the parents
# git sees, and so what a merge with replace objects on takes. The whole-suite record of the branch is read once, as one snapshot (FINISH_RECORD), and it must be a
# pass at HEAD of the project's current test command (or gates) and verify.environment (finish-suite-unproven): a failed run, a run at another head, no record. The tree
# the snapshot holds must be a tree id, the tree of MERGED (record-tree); a pass that holds no tree (a record of an older qargi, or of a run whose tree was not
# established) shows no tree the suite ran on and is refused (finish-suite-unproven, verify again). The same snapshot is the one the finish carries to develop (feature_finish_tail), so a run written
# after the gate is never carried. --expect-tree, when given, is checked again (expect_tree_gate). Called after the merge is built and before the intent record, the push
# and any ref, and on every completion of a finish that was cut off (whatever steps its record marks), before any step that is left; nothing is moved.
FINISH_RECORD=''
finish_tree_gate() {
  local m=$1 hd=$2 mt ht f rtree
  FINISH_RECORD=''
  graft_gate
  mt=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse -q --verify "$m^{tree}" 2>/dev/null) || fail "the tree of the merge ${m:0:12} could not be read: develop was not moved"
  ht=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse -q --verify "$hd^{tree}" 2>/dev/null) || fail "the tree of the head ${hd:0:12} of $BR could not be read: develop was not moved"
  [ "$mt" = "$ht" ] || finish_tree_refuse "$mt" "$ht" head "the tree of the feature head ${hd:0:12} that was merged"
  # rev-parse, not show-ref: it is on the dry allow-list (dry_git_ok), and the dry run of a cut-off finish given --plan reaches this gate (feat_dry_end, feat_resume_checks)
  if g rev-parse -q --verify "${GIT_REPLACE_REF_BASE:-refs/replace/}$hd" >/dev/null 2>&1; then
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
    REFUSE_MORE="the verified feature head ${hd:0:12} has a replace ref (${GIT_REPLACE_REF_BASE:-refs/replace/}$hd); $(finish_tree_done)"
    refuse finish-head-replaced verb="feature finish" branch="$BR" head="${hd:0:12}"
  fi
  f=$(rec "$BR")
  # one read of the record: exactly one object, a pass at HEAD of the current command and verify.environment, its tree a non-empty string (a pass counts only for the tree it ran on)
  FINISH_RECORD=$(jq -cse --arg h "$hd" --arg c "$TESTCMD" --arg e "${SUITE_ENV_ID:-}" '
    if length == 1 and (.[0] | type) == "object" then .[0] else empty end
    | select(.result == "pass" and .sha == $h and .command == $c and (.environment.id // "") == $e
             and (.tree | type) == "string" and (.tree | length) > 0)' "$f" 2>/dev/null) || FINISH_RECORD=''
  if [ -z "$FINISH_RECORD" ]; then
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
    REFUSE_MORE="the whole-suite record of $BR ($f) is $(finish_record_what "$f" "$hd"); $(finish_tree_done)"
    refuse finish-suite-unproven verb="feature finish" branch="$BR" head="${hd:0:12}"
  fi
  finish_remote_gate "$FINISH_RECORD" "$hd"
  rtree=$(jq -r '.tree' <<<"$FINISH_RECORD")
  [ "$mt" = "$rtree" ] || finish_tree_refuse "$mt" "$rtree" record-tree "the tree the whole-suite record of $BR holds, the one the suite ran on"
  [ -z "$EXPECT_TREE" ] || expect_tree_gate "$m" "$EXPECT_TREE" "feature finish" "$BR" "${k:-feature-$NAME_ARG-into-develop}"
}
# finish_remote_gate RECORD HEAD -> refuses (finish-remote-unproven, exit 1) a pass of a run on another host that no longer says what was signed there, or whose signer the owner
# no longer accepts (remote_record_ok): before the plan, and in finish_tree_gate on the very record the finish goes by, the completion of a cut-off finish included
finish_remote_gate() {
  remote_record_ok "$1" && return 0
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="the run was on another host ($RR_HOST): $RR_WHY; $(finish_tree_done)"
  refuse finish-remote-unproven verb="feature finish" branch="$BR" head="${2:0:12}"
}
# graft_gate -> refuses (finish-graft-file, exit 1) when the repository has a graft file that is not empty (git rev-parse --git-path info/grafts, which follows
# GIT_GRAFT_FILE and the common directory of a worktree). A graft changes the parents git reads for a commit even with replace objects off, so the ancestry
# check of finish (read from the stored commits) could find develop in a feature head that does not hold it, and the merge would drop what develop gained
# while its tree is still the head's. Called on a fresh finish before its first ancestry check (and so before the plan, in a dry run too) and by finish_tree_gate,
# on the finish and on every completion of one that was cut off; nothing is moved. A path that cannot be read fails, and nothing is moved either.
graft_gate() {
  local gf
  gf=$(g rev-parse --git-path info/grafts 2>/dev/null) && [ -n "$gf" ] || fail "where the graft file of $REPO is could not be read (git rev-parse --git-path info/grafts): nothing was moved"
  case $gf in /*) ;; *) gf=$REPO/$gf;; esac
  [ -s "$gf" ] || return 0
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="the graft file is $gf; $(finish_tree_done)"
  refuse finish-graft-file verb="feature finish" branch="$BR"
}
# finish_record_what FILE HEAD -> why the record is no pass that stands for HEAD, for the refusal of finish_tree_gate
finish_record_what() {
  [ -f "$1" ] || { printf 'missing'; return 0; }
  jq -rs --arg h "$2" --arg c "$TESTCMD" --arg e "${SUITE_ENV_ID:-}" --arg n "$NAME_ARG" '
    if length != 1 or (.[0] | type) != "object" then "not one record"
    else .[0] | if .sha != $h then "of another head (\(.sha // "none" | tostring | .[0:12]))"
      elif .result != "pass" then "a run that did not pass (\(.result // "none" | tostring))"
      elif .command != $c then "a run of another test command or gates"
      elif (.environment.id // "") != $e then "a run under another verify.environment"
      elif .tree == null then "a pass that holds no tree (a record of an older qargi, or of a run whose tree was not established), so it shows no tree the suite ran on: verify again (qargi feature verify \($n))"
      else "a record whose tree is not a tree id" end end' "$1" 2>/dev/null || printf 'not readable JSON'
}
# finish_tree_done -> what a refusal of finish_tree_gate left: on a fresh finish nothing moved; on the completion of a finish that was cut off, what it had done already
finish_tree_done() {
  if [ -z "$RESUMING" ]; then printf 'develop here was not moved and its whole-suite record was not written'
  elif intent_marked "feature-$NAME_ARG" refs; then printf 'this finish was cut off after it moved develop here to the merge: %s and origin/%s were not deleted, and its record stays' "$BR" "$BR"
  else printf 'develop here was not moved and its whole-suite record was not written%s' "$([ -z "$pushd" ] || echo '. This finish was cut off after its push: origin holds the merge already, so compare origin/develop with the tree the suite passed on before anything else')"
  fi
}
# finish_tree_refuse GOT WANT AGAINST WHAT -> the refusal of finish_tree_gate, saying what the finish left (finish_tree_done)
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
finish_tree_refuse() {
  REFUSE_MORE="the merge into develop has the tree $1, not $2, $4; $(finish_tree_done)"
  refuse finish-tree-unverified verb="feature finish" branch="$BR" tree="${1:0:12}" expected="${2:0:12}" against="$3"
}
# feature_finish_tail -> everything `finish` does once the merge is made and (with a push) pushed: the journal line, develop, the suite record, the deletion of
# the branch, the audit line, the marshal, the notices. It reads d0 rd0 MERGED h k pushd pushwhy rdel KEEP (set by the finish, or loaded from the intent
# record by feature_finish_resume) and marks each step in the record (gitflow.sh, intent_*), so a run that was cut off does only what is left. The record goes last.
feature_finish_tail() {
  local key=feature-$NAME_ARG carried remote worded why
  # the gate ran in this run, on the finish and on every completion, before any step that is left: the snapshot it passed is the record carried to develop
  [ -n "$FINISH_RECORD" ] || fail "defect: feature finish reached its remaining steps without the tree gate (finish_tree_gate): nothing more was done"
  remote=$(jq -r 'if has("remote") then "yes" else "" end' <<<"$FINISH_RECORD") || fail "the whole-suite record of $BR could not be read: nothing more was done"
  if ! intent_marked "$key" journal; then
    [ -z "$pushd" ] || receipts_journal "$key" feature:finish   # only the move the receipt of the push holds: on a resume too
    intent_mark "$key" journal
  fi
  if ! intent_marked "$key" refs; then
    move_ref refs/heads/develop "$MERGED" "$d0" || die "origin has the merge but develop moved locally meanwhile: git fetch origin, then check develop against origin"
    journal_ref "$REPO" refs/heads/develop "$d0" "$MERGED" feature:finish
    merge_forget "$k"
    # develop contains the feature, so the merge has the tree the whole suite passed on: the snapshot the gate passed (a pass at the head, never a record read again) stands for develop's new head
    # a run on another host stays the record of the feature alone: a release goes by runs of this host, and the skip reference is the list of this host
    if [ -z "$remote" ]; then
      carried=$(jq -c --arg s "$MERGED" '.sha = $s' <<<"$FINISH_RECORD")
      record_put develop <<<"$carried" \
        || echo "qargi: warning: the whole-suite record of develop could not be written ($(rec develop)): the run does not carry over; qargi release verify runs the suite again" >&2
      skips_reference_keep "$(intent_get "$key" '.ctx.facts.skips? // ""')" <<<"$carried"
    fi
    intent_mark "$key" refs
    [ -z "$FR_LAND" ] || intent_update "$key" '.phase = "landed"'
  fi
  if [ -z "$KEEP" ] && ! intent_marked "$key" branch; then
    # commits the lead made on the branch with git moved it without a journal line, so the journal is first brought up to the merged head (journal_reach):
    # a run prepared before such a commit then finds the deletion too
    if [ "$(sha_of "$BR")" = "$h" ]; then
      if finish_worktree_go "$BR"; then g update-ref -d "refs/heads/$BR" "$h"; journal_reach local "refs/heads/$BR" "$h" feature:finish; journal_ref "$REPO" "refs/heads/$BR" "$h" "" feature:finish; fi
    elif branch_exists "$BR"; then echo "note: $BR is at $(sha_of "$BR") now, not at the merged ${h:0:7}: it is not deleted" >&2; fi
    intent_mark "$key" branch
  fi
  if [ -n "$JMEMB" ] && ! intent_marked "$key" members; then join_land; intent_mark "$key" members; fi   # a join: each member whose head develop holds lands
  if ! intent_marked "$key" audit; then
    # what the finish was begun with: the gate of a completion without words has read the conditions again
    { read -r AC_RUN; read -r AC_ENTRY; read -r AC_UNMET; read -r worded; read -r WR; } < <(jq -r '.ctx.facts // {} | .run // "", .review // "", .unmet // "", (.words == true), (if .without_review == true then "true" else "" end)' "$(intent_file "$key")")
    if [ -n "$APPROVED" ]; then why=$(auto_said "$WR")
    elif [ "$worded" = true ]; then why="begun $(auto_said "$WR")"
    else why="by qargi's rule"; fi
    audit_log "feature:finish" "$PROJ $NAME_ARG $(auto_facts "$MERGED" "$d0"), $why"
    intent_mark "$key" audit
  fi
  hold_end
  marshal_finish "$PROJ" "$NAME_ARG" || echo "qargi: warning: the marshal record of $NAME_ARG was not marked finished (see above); the merge is done" >&2
  echo "merged $BR into develop ($(g rev-parse --short develop))$([ -n "$KEEP" ] || branch_exists "$BR" || echo "; deleted $BR")$([ -n "$remote" ] || echo "; the whole-suite run carries over to develop")"
  [ -z "$remote" ] || echo "develop keeps no whole-suite record from this finish (the run was on another host): before qargi release start, run qargi release verify VERSION here"
  parking_follow
  if g remote get-url origin >/dev/null 2>&1; then
    if [ -n "$rdel" ]; then
      if [ "$PDEST" = - ]; then echo "note: the record of this finish does not name the push addresses of origin its plan covered: origin/$BR is not deleted (delete it by hand once you have checked origin)" >&2
      elif ! origin_dest_held "$PDEST" "$PFP" "the deletion of $BR"; then echo "note: origin/$BR is not deleted: a push to origin does not go where the plan of the finish showed" >&2
      else
        push_journal_url ${OD_RAW[@]+"${OD_RAW[@]}"}   # the repository the line names, read with the push addresses right before the deletion
        if g ${PLAIN[@]+"${PLAIN[@]}"} push -q --no-follow-tags --force-with-lease="refs/heads/$BR:$rdel" origin ":refs/heads/$BR" 2>/dev/null; then
          journal_reach remote "refs/heads/$BR" "$rdel" feature:finish
          if [ -n "$PJ_URL" ]; then journal_line "$REPO" "refs/heads/$BR" "$rdel" "" feature:finish "$PJ_URL" ''; else echo "qargi: warning: the deletion of origin/$BR is not journaled ($PJ_WHY)" >&2; fi
          echo "deleted origin/$BR"
        else echo "note: could not delete origin/$BR (it moved, or origin refused)" >&2; fi
      fi
    fi
  fi
  if [ -n "$FR_LAND" ]; then echo "origin holds develop at ${MERGED:0:12}; it was pushed outside"; fr_leave
  elif [ -n "$pushd" ]; then echo "pushed develop"; else echo "develop was not pushed ($pushwhy)"; fi
  lead_advice
  intent_clear "$key"
}
# feat_dry_end TOKEN LABELS [CHECK...] -> the end of the plan of a dry run (--dry-run), once the plan and its token line are printed; it ends the verb. Without --plan it says what would
# invalidate the plan (its labels, the words plan_token --basis keeps). With --plan it does what the apply does first: need_plan, so plan-stale names the labels that moved (the plan of
# --plan was stored when it was shown; this one is not stored in a dry run, so it is put in a scratch state beside a copy of that one), then the CHECK command (the apply's checks that
# only read). The refusals are printed as the apply prints them, with dry=1 in the detail of the contract line.
feat_dry_end() {
  local tok=$1 labels=$2
  shift 2
  if [ -z "$PLAN_ARG" ]; then echo "invalidated by: ${labels// /, }"; exit 0; fi
  DRYTMP=$(mktemp -d) || fail "could not make a temporary directory"; mkdir "$DRYTMP/plans"
  [ ! -f "$DA_STATE/plans/$PLAN_ARG.json" ] || cp "$DA_STATE/plans/$PLAN_ARG.json" "$DRYTMP/plans/"
  QARGI_STATE=$DRYTMP python3 -I "$QARGI_TOOL/lib/refusal.py" basis scratch "$tok" "$labels" < "$PSF" 2>/dev/null || true
  DA_STATE=$DRYTMP need_plan "$tok"
  [ $# = 0 ] || "$@"
  dry_go
  [ "$DRYN" != 0 ] || echo "the plan $tok is the one shown: the apply of finish would go on"
  echo "not run in a dry run: the finish itself (the merge into develop, where a conflict is found when it is made, the push of develop and the deletion of the branches)"
  exit 0
}
# auto_conditions HEAD DEVELOP -> the conditions of a finish without the owner's words (lib/finish_auto.py): AC, one ID<TAB>ok|no<TAB>TEXT each, AC_WORDS, the ids that
# take words, AC_REVIEW, set when the sign-off is missing, AC_SIGNED, when it is known to be there, AC_UNMET, words and review or none, AC_RUN and
# AC_ENTRY, the run and the sign-off that count. An answer not whole is one condition that fails.
# What the finish sends to origin is asked here, live: pushd, rdel and the members' rdel are the caller's, AUTO_LANDED is the merge when origin has it
# already.
slabel=''   # skips_digest of the lines that a yes would make the list of develop
AUTO_LANDED='' WR=''   # WR: true when the finish goes without a review on the owner's words for that
AC=() AC_WORDS='' AC_REVIEW='' AC_SIGNED='' AC_RUN='' AC_ENTRY='' AC_UNMET=''
auto_conditions() {
  local out row dests='' re=$'^run\t[^\n]*\nentry\t[^\n]*(\n[a-z]+\t(ok|no)\t[^\n]*)+\nend$'
  local -a sent=()
  if [ -n "$pushd" ]; then
    push_tip develop
    case $RSTATE in found) sent+=(--push "$RTIP");; absent) sent+=(--push absent);; *) sent+=(--push "no answer: ${RWHY:-there is no origin}");; esac
    [ -z "$AUTO_LANDED" ] || sent+=(--landed "$AUTO_LANDED")
  fi
  [ -z "$FR" ] || sent+=(--request "$FR_KNOWN")
  if [ -n "$rdel" ] || jq -e 'any(.[]?; .rdel != "")' <<<"${JMEMB:-[]}" >/dev/null; then sent+=(--delete); fi
  [ "${#sent[@]}" = 0 ] || dests=$(g remote get-url --push --all origin 2>/dev/null) || dests=''
  out=$(signoff_args "$1" && python3 -I "$(dirname "$SIGNOFF")/finish_auto.py" "${SOA[@]}" --develop "$2" --record "$(rec "$BR")" --skips "$(skips_reference "$TESTCMD" "${SUITE_ENV_ID:-}")" ${sent[@]+"${sent[@]}"} <<<"$dests") || out=''
  AC=() AC_WORDS='' AC_REVIEW='' AC_SIGNED='' AC_RUN='' AC_ENTRY=''
  if [[ $out =~ $re ]] && [ "$(sed -n '3,$p' <<<"$out" | cut -f1 | tr '\n' ' ')" = "review suite skips tasks paths rule seat checks deploy origin data tool end " ]; then
    mapfile -t AC <<<"$out"; AC_RUN=${AC[0]#*$'\t'} AC_ENTRY=${AC[1]#*$'\t'}; AC=("${AC[@]:2:12}")
  else AC=($'unchecked\tno\tthe conditions could not be checked'); fi
  for row in "${AC[@]}"; do
    case $row in review$'\tok\t'*) AC_SIGNED=1;; *$'\tok\t'*) ;; review$'\t'*) AC_REVIEW=1 AC_ENTRY=none;; *) AC_WORDS+=${AC_WORDS:+,}${row%%$'\t'*};; esac
  done
  AC_UNMET=${AC_REVIEW:+review}; AC_UNMET+=${AC_WORDS:+${AC_UNMET:+,}$AC_WORDS}; AC_UNMET=${AC_UNMET:-none}
}
# A finish without a review (--without-review) is asked for on its own: NRKEY is what the plan said of the missing sign-off, under the token, so that words given while there was
# no review are none for a head that a later review sent back
NRKEY=''
noreview_key() { printf '%s' "${AC[0]}" | sha256sum | cut -c1-40; }
# noreview_plan HEAD DEVELOP -> NRKEY; the option is dropped when the head has a sign-off
noreview_plan() {
  [ -n "$NOREVIEW" ] || return 0
  auto_conditions "$1" "$2"
  if [ -z "$AC_SIGNED" ]; then NRKEY=$(noreview_key)
  else NOREVIEW=''; echo "note: --without-review does nothing here: the head has a sign-off" >&2; fi
}
# auto_rows [ID,...] -> the lines of AC as a plan or a refusal prints them; with ids those of the conditions that fail alone
auto_rows() { printf '%s\n' "${AC[@]}" | awk -F'\t' -v only="${1:+1}" '!only || $2 == "no" { printf "  %s: %s%s\n", $1, ($2 == "ok" ? "" : $1 == "review" ? "missing: " : "needs words: "), $3 }'; }
# auto_plan HEAD DEVELOP -> the lines of the plan on the conditions, and AUTO, set when the apply needs no words (or none but a review)
AUTO=''
auto_plan() {
  auto_conditions "$1" "$2"
  echo "without the owner's words, when all of these hold (read again at the apply; the gates above are for every finish):"
  auto_rows
  AUTO=''
  [ -z "$AC_SIGNED" ] || NOREVIEW=''
  if [ -n "$NOREVIEW" ]; then echo "asks the owner for a finish without a review: nobody has signed off ${1:0:7} of $BR (${AC[0]##*$'\t'})${AC_WORDS:+; and for: $AC_WORDS}"
  elif [ -n "$RESUMING" ] && [ "$AC_UNMET" != none ]; then echo "needs the owner's words: $AC_UNMET (origin holds the merge already: words complete the finish as it began, and without them each of these has to hold)"
  elif [ -n "$AC_WORDS" ]; then echo "needs the owner's words: $AC_WORDS$([ -z "$AC_REVIEW" ] || echo "; and first a review, which is not asked for but got: qargi feature review $NAME_ARG")"
  elif [ -n "$AC_REVIEW" ]; then AUTO=1; echo "needs no words of the owner but a review first, which is not asked for but got: qargi feature review $NAME_ARG"
  else AUTO=1; echo "needs no words of the owner: every condition holds now"; fi
  [ -n "$AUTO" ] || echo "what a yes covers: ${NOREVIEW:+a finish without a review: }the merge of $BR at ${1:0:7}, on which the whole suite passed, into develop${pushd:+, the push of develop to origin}${FR:+, the request to push it and, once origin holds it, develop here}$([ -n "$KEEP" ] || echo ", the deletion of the branch${rdel:+, on origin too}")$([ -z "$JMEMB" ] || echo ", and the same for each member named above")$([ -z "$slabel" ] || echo ", and that the lines this run did not run become the list of develop")"
  # a cut-off finish is completed as it began (auto_resume_gate)
  [ -n "$AC_SIGNED$NOREVIEW$RESUMING" ] || echo "the owner's words do not stand for the missing review; only when the owner says exactly that, a finish without a review: qargi feature finish $NAME_ARG --without-review shows its plan"
}
# auto_gate HEAD DEVELOP -> for an apply without the owner's words: refused when a condition does not hold now (finish-needs-review: the lead gets it;
# finish-needs-words: each reason). With words only the sign-off is asked for, or what stands in for it (NRKEY). It is called once the token fits, and again right before the first change
# that others see
auto_gate() {
  if [ -n "$APPROVED" ]; then
    auto_conditions "$1" "$2"
    if [ -n "$AC_SIGNED" ] || [ "$(noreview_key)" = "$NRKEY" ]; then return 0; fi
    noreview_refuse "$1"
  fi
  auto_conditions "$1" "$2"
  if [ -z "$AC_REVIEW$AC_WORDS" ]; then return 0; fi
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="$(auto_rows failing | sed '1s/^  //')"$'\n'"  $(finish_tree_done)"
  if [ -n "$NOREVIEW" ]; then refuse finish-needs-words branch="$BR" conditions="$AC_UNMET"; fi
  if [ -n "$AC_REVIEW" ]; then refuse finish-needs-review branch="$BR" head="${1:0:12}"; else refuse finish-needs-words branch="$BR" conditions="$AC_WORDS"; fi
}
noreview_refuse() {
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="$(auto_rows failing | sed -n '1s/^  //p')"$'\n'"  the owner's words were given for the finish, $([ -z "$NRKEY" ] && echo "not for one without a review" || echo "and what the reviews say of this head changed since the plan")"$'\n'"  $(finish_tree_done)"
  refuse finish-needs-review branch="$BR" head="${1:0:12}"
}
# auto_said WITHOUT-REVIEW -> how an audit line names the words of the owner
auto_said() { printf "with the owner's words%s, unmet %s" "${1:+ for a finish without a review}" "${AC_UNMET:-unknown}"; }
# auto_facts MERGE OLD -> what the audit line of a finish holds beside the name: the head, the merged tree, develop before, the whole-suite run and the sign-off
auto_facts() { printf 'merge %s head %s tree %s develop-before %s suite-run %s review %s' "$1" "$h" "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$1^{tree}")" "$2" "${AC_RUN:-unknown}" "${AC_ENTRY:-unknown}"; }
# finish_probe -> intent_probe for the record of a cut-off finish of the feature. A completion makes few of the checks of a finish, so it is only for a merge that develop
# holds, on origin or, when nothing was to be pushed, here. Before that the record is old: what is left is a finish like any other, with every check, condition and word of one
finish_probe() {
  local lo new
  intent_probe "feature-$NAME_ARG"
  [ "$IP" = local ] || return 0
  { read -r lo; read -r new; } < <(intent_get "feature-$NAME_ARG" '.refs[0] | .local_old, .new')
  [ "$lo" = "$new" ] || [ "$(sha_of develop)" != "$lo" ] || IP=old
}
# stale_says -> how far the finish of an old record (finish_probe) came: develop here can hold its merge although origin does not, when somebody moved it by hand
stale_says() {
  local lo new
  { read -r lo; read -r new; } < <(intent_get "feature-$NAME_ARG" '.refs[0] | .local_old, .new')
  if [ "$lo" != "$new" ] && g merge-base --is-ancestor "$new" refs/heads/develop 2>/dev/null; then echo "stopped before anything reached origin, though develop here holds its merge"
  else echo "stopped before anything reached origin or moved here"; fi
}
# auto_begun -> true when the audit log says that this very finish was begun without words. That develop holds the merge it names is asked before (finish_probe)
auto_begun() {
  local line log=$DA_STATE/audit.log
  # a line that a crash cut off is passed over, and only a whole line that names this finish in full counts; a log that is a link or no file is not one of qargi's
  [ -f "$log" ] && [ ! -L "$log" ] || return 1
  line=$(grep -aF '"feature:finish-begin"' "$log" 2>/dev/null | jq -cR --arg p "$PROJ $NAME_ARG merge $MERGED head $h tree $(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$MERGED^{tree}" 2>/dev/null) develop-before $d0 suite-run " '
    fromjson? | select(type == "object" and .verb == "feature:finish-begin" and .approved == "" and (.detail | type) == "string" and (.detail | startswith($p))
      and (.detail[($p | length):] | test("^[0-9a-z]+ review [0-9a-z]+( [0-9a-z]+)*, by qargi\u0027s rule$")))' | tail -n 1) || return 1
  [ -n "$line" ]
}
# auto_resume_gate -> for the completion of a cut-off finish without the owner's words: it was begun without them (auto_begun), or nothing moved here yet and every condition holds
# now. Else it is refused: the owner's words were for the finish that was cut off, and nobody can tell from its record what they were
auto_resume_gate() {
  if [ -n "$APPROVED" ]; then
    # the merge is held, so words complete the finish as it began; one begun without a review was asked for as that, and is asked for so again
    if [ "$WR" != true ] || [ -n "$NOREVIEW" ]; then return 0; fi
    auto_conditions "$h" "$d0"
    [ -n "$AC_SIGNED" ] || noreview_refuse "$h"
    return 0
  fi
  if auto_begun; then return 0; fi
  if [ "$(sha_of develop)" = "$d0" ] && [ "$(sha_of "$BR")" = "$h" ]; then [ -z "$pushd" ] || AUTO_LANDED=$MERGED; auto_gate "$h" "$d0"; return 0; fi
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="begun: the audit log does not say that this finish was begun without words, and develop or $BR moved since"
  refuse finish-needs-words branch="$BR" conditions=begun
}
# feat_finish_checks -> what the apply of finish checks after the token and before it merges: without words the conditions of auto_gate; develop and the branch are not checked out anywhere
# (a clean worktree of qargi's may hold the branch)
feat_finish_checks() { auto_gate "$h" "$d0"; need_free develop; need_free_wt "$BR"; }
# feat_resume_checks -> the same for the completion of a finish that was cut off (feature_finish_resume): the merge commit of the record is here, develop and the branch are free
feat_resume_checks() {
  g cat-file -e "$MERGED^{commit}" 2>/dev/null || die "the merge commit of the interrupted finish is not in $REPO: nothing was changed"
  auto_resume_gate
  finish_tree_gate "$MERGED" "$h"   # whatever steps the record marks: before develop moves, its record is written or a branch is deleted, the merge has the tree the suite passed on
  # a removal of the worktree that was cut off may have deleted files in it: the tail keeps such a worktree and its branch
  need_free develop; [ -n "$KEEP" ] || [ -n "$(wt_of "$BR")" ] || need_free "$BR"
}
# marshal_dry NAME -> the marshal's answer without a write: no lease is renewed (no --renew) and nothing is fetched (--no-fetch: a shared marshal is read from the cache this machine holds).
# A refusal (status 1, the message already printed) ends the verb, as marshal_gate's does; any other failure is a warning.
marshal_dry() {
  local rc=0
  marshal_py "$PROJ" check "$1" --no-fetch >/dev/null || rc=$?
  [ "$rc" = 0 ] && return 0
  [ "$rc" != 1 ] || exit 1
  echo "qargi: warning: the marshal could not be asked (status $rc); going on" >&2
}
# feat_resume_dests KEY -> before a finish that was cut off after its push is completed: origin's push addresses are the ones its plan covered (ctx.dest of the
# record, compared through ctx.dest_fp: a record with ctx.dest and no ctx.dest_fp names none that binds, and is refused), and each holds what the finish pushed
# (finish_dests_have). A record without ctx.dest (written before the push addresses were bound to the approval of a finish) names no addresses: RD_FRESH is then
# set, and the plan of the completion shows the push addresses origin has now, each asked here, and its token covers them (feature_finish_resume); origin's
# feature branch is not deleted. Otherwise it fails with nothing changed.
RD_FRESH=''
feat_resume_dests() {
  local f bound bfp
  f=$(intent_file "$1"); RD_FRESH=''
  bound=$(jq -r 'if (.ctx.dest | type) == "string" then .ctx.dest else "-" end' "$f"); bfp=$(jq -r 'if (.ctx.dest_fp | type) == "string" then .ctx.dest_fp else "-" end' "$f")
  origin_dest_read || fail "$OD_ERR"
  if [ "$bound" = - ]; then RD_FRESH=1
  else [ "$bfp" = "$OD_FP" ] || fail "the interrupted finish of $NAME_ARG pushed to origin at $bound (its record), and a push to origin goes to ${OD_SHOW:-nothing}$(od_alike "$bound" "$OD_DEST") now: whether every address it pushed to took its push cannot be asked. Nothing was changed; set origin's push addresses back, or look at each address and then $(intent_remove_advice "$1")"
  fi
  finish_dests_have "$1" ${OD_RAW[@]+"${OD_RAW[@]}"} \
    || fail "the interrupted finish of $NAME_ARG is not complete at every push address of origin: $FD_WHY. Nothing was changed: push what is missing there (or look at each address), then run qargi feature finish $NAME_ARG again"
}
# feature_finish_resume -> a finish of the feature that was cut off after its push (intent_probe said so): shows what is left, and with --plan and --approved
# does it (feature_finish_tail). The values are the record's, not the command line's; the plan token covers the record, and for a record that names no push
# addresses (RD_FRESH) the push addresses origin has now too (OD_LINE).
feature_finish_resume() {
  local key=feature-$NAME_ARG f tok n
  f=$(intent_file "$key")
  d0=$(jq -r '.refs[0].local_old' "$f"); rd0=$(jq -r '.refs[0].origin_old' "$f"); MERGED=$(jq -r '.refs[0].new' "$f")
  h=$(jq -r '.ctx.head' "$f"); KEEP=$(jq -r '.ctx.keep' "$f"); pushd=$(jq -r '.ctx.pushd' "$f"); pushwhy=$(jq -r '.ctx.pushwhy' "$f"); rdel=$(jq -r '.ctx.rdel' "$f"); k=$(jq -r '.ctx.k' "$f")
  # the push addresses the plan of the finish covered and their fingerprint, for the deletion still to come (a record without the fingerprint names none that binds)
  PDEST=$(jq -r 'if (.ctx.dest | type) == "string" and (.ctx.dest_fp | type) == "string" then .ctx.dest else "-" end' "$f"); PFP=$(jq -r '.ctx.dest_fp // ""' "$f")
  RESUMING=1
  # a join: the members of the record, each asked of the marshal as at the finish
  JMEMB=$(jq -c '.ctx.members // empty' "$f")
  WTS=$(jq -c '.ctx.worktrees // {}' "$f")
  WR=$(jq -r '.ctx.facts.without_review? // ""' "$f")
  for n in $(jq -r '.[]?.name' <<<"${JMEMB:-[]}"); do if [ -z "$DRY_RUN" ]; then marshal_gate "$n"; elif [ -n "$(sha_of "feature/$n")" ]; then marshal_dry "$n"; fi; done
  tok=$( { jq -S -c 'del(.done)' "$f"; [ -z "$RD_FRESH" ] || printf '%s\n' "$OD_LINE"; [ -z "$EXPECT_TREE" ] || printf '%s\n' "$EXPECT_TREE"; } | tee "$PSF" \
         | plan_token --basis "record:name${RD_FRESH:+ push-dest:name}${EXPECT_TREE:+ expect-tree:sha}" --verb "feature finish" --target "$PROJ:$NAME_ARG")
  echo "finish feature $NAME_ARG of $PROJ was cut off$([ -n "$pushd" ] && echo ": origin holds the merge into develop (asked just now)" || echo " (develop was not to be pushed)"); finishing it:"
  echo "  merge into: develop; $([ -n "$pushd" ] && echo "push: yes, to origin/develop (origin holds the merge already)" || echo "push: no, develop stays local ($pushwhy)")"
  echo "  develop ${d0:0:7} -> ${MERGED:0:7}${KEEP:+; $BR is kept}$([ -n "$KEEP" ] || echo "; $BR is deleted")${rdel:+; origin/$BR is deleted (${rdel:0:7})}"
  echo "  steps already done: $(jq -r '.done | if length == 0 then "none" else join(", ") end' "$f")"
  [ -z "$JMEMB" ] || jq -r --arg keep "$KEEP" '.[] | if .head == "" then "  member: feature/\(.name): no branch at the finish, nothing is deleted"
    else "  member: feature/\(.name) at \(.head[0:7]): it lands when develop holds its head now (\(if $keep != "" then "its branch is kept" else "its branch is deleted" end)\(if .rdel != "" then ", origin/feature/\(.name) too" else "" end), its lease released); one that moved\(if $keep != "" then "" else ", or that is checked out outside the worktree root," end) is kept and named" end' <<<"$JMEMB"
  [ -z "$EXPECT_TREE" ] || echo "  expect tree: $EXPECT_TREE (develop does not move to a merge of another tree)"
  [ -z "$RD_FRESH" ] || echo "  push addresses: $OD_SHOW (the record of the interrupted finish does not name the push addresses its plan covered: these are origin's now, each asked just now and holding what the finish pushed; the plan token covers them${rdel:+, and origin/$BR is not deleted})"
  [ -z "$FD_NOTE" ] || echo "  asked by their address, without the settings of remote origin (remote.origin.*: a proxy, an upload-pack program), which do not apply to them: $FD_NOTE"
  [ -n "$KEEP" ] || finish_worktree_lines
  # as in the plan of the finish: the commits made with git that the deletions still to come take into the journal
  [ -n "$KEEP" ] || intent_marked "$key" branch || [ "$(sha_of "$BR")" != "$h" ] || journal_reach_plan local "refs/heads/$BR" "$h"
  [ -z "$rdel" ] || journal_reach_plan remote "refs/heads/$BR" "$rdel"
  if [ -z "$APPROVED" ] && { [ -z "$PLAN_ARG" ] || [ -n "$DRY_RUN" ]; }; then
    if [ "$WR" = true ]; then auto_conditions "$h" "$d0"; [ -n "$AC_SIGNED" ] || NOREVIEW=1; fi
    if auto_begun; then AUTO=1; echo "needs no words of the owner: this finish was begun without them, and develop holds its merge"
    elif [ "$(sha_of develop)" = "$d0" ] && [ "$(sha_of "$BR")" = "$h" ]; then [ -z "$pushd" ] || AUTO_LANDED=$MERGED; auto_plan "$h" "$d0"
    else echo "needs the owner's words${NOREVIEW:+ for a finish without a review, as it began}: the audit log does not say that this finish was begun without them"; fi
    dry_go
    echo "plan token: $tok   (apply with: qargi feature finish $NAME_ARG${EXPECT_TREE:+ --expect-tree $EXPECT_TREE}${NOREVIEW:+ --without-review} --plan $tok$([ -n "$AUTO" ] || echo ' --approved "..."'))"
    [ -n "$DRY_RUN" ] || exit 0
  fi
  [ -z "$DRY_RUN" ] || feat_dry_end "$tok" "record${RD_FRESH:+ push-dest}${EXPECT_TREE:+ expect-tree}" feat_resume_checks
  need_plan "$tok"
  feat_resume_checks
  hold_begin "$NAME_ARG"
  feature_finish_tail
}

# stale_why BRANCH RAN -> why the whole-suite result at RAN no longer stands for BRANCH: the commits on its first-parent line since RAN
# (a merge of develop is a sync, a merge of another branch is a task merge), oldest first, at most five
stale_why() {
  local sha subj n=0 total what
  if ! g merge-base --is-ancestor "$2" "$1" 2>/dev/null; then echo "  why: the run's commit is not in the history of $1 (the branch was reset or rebuilt since)"; return 0; fi
  total=$(g rev-list --first-parent --count "$2..$1")
  echo "  why: $1 moved after that run by $total commit(s):"
  while read -r sha subj; do
    case $subj in
      "Merge branch 'develop' into "*) what="develop was synced in";;
      "Merge branch '"*) what="a branch was merged in";;
      *) what="a commit";;
    esac
    echo "    $sha $subj ($what)"; n=$((n + 1))
  done < <(g log --first-parent --reverse --format='%h %s' "$2..$1" | head -5)
  [ "$total" -le "$n" ] || echo "    ... and $((total - n)) more"
}

case $verb in
  review-merge) merge_plain;;
  park)
    # the main checkout rests on the parking branch (answers repo.parking_branch, default scratch), so qargi can move develop under it
    branch_exists develop || die "no develop branch to park on"
    [ -z "$(git -C "$REPO" status --porcelain --untracked-files=no)" ] || die "the main checkout $REPO has uncommitted changes: commit or discard them, then qargi feature park"
    w=$(held "$PARK"); [ -z "$w" ] || [ "$(readlink -f "$w")" = "$(readlink -f "$REPO")" ] || die "$PARK is checked out in $w, not in the main checkout: leave it there first"
    old=$(sha_of "$PARK"); dev=$(sha_of develop)   # the commit of develop that is checked is the one the parking branch is set to
    if [ -n "$old" ] && [ "$(g rev-list --count "$dev..$PARK")" != 0 ]; then
      echo "qargi: $PARK has commit(s) that develop lacks (not refreshed):" >&2
      g log --format='  %h %s' "$dev..$PARK" | head -20 >&2
      die "re-implement them with an agent task based on develop (qargi local prepare --base develop), or keep them on a branch of their own (git branch NAME $PARK), then run qargi feature park again"
    fi
    # the parking branch takes no draft (.qargi-drafts/): a develop whose tree adds or changes one against the parking branch (every path of develop when there is
    # no parking branch yet) is refused before the ref moves
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
    REFUSE_MORE="$PARK was not moved and nothing was checked out"
    draft_diff_gate "feature park" develop "develop against ${old:-the empty tree}" "${old:-$(empty_tree)}" "$dev"
    REFUSE_MORE=''
    git -C "$REPO" checkout -q --no-overwrite-ignore -B "$PARK" "$dev" || die "could not check out $PARK in $REPO"
    journal_ref "$REPO" "refs/heads/$PARK" "$old" "$(sha_of "$PARK")" feature:park
    echo "$REPO is on $PARK at develop ($(g rev-parse --short "$dev"))$([ -n "$old" ] || echo "; created $PARK")";;
  start)
    branch_exists "$BR" && die "$BR exists already"
    branch_exists develop || die "no develop branch to start from"
    # a branch of this name that only exists on origin is somebody's work: ask the live remote, not the tracking refs
    remote_tip "$BR"
    case $RSTATE in
      found) die "origin already has $BR (at ${RTIP:0:7}) and there is no local $BR: pick it up with git fetch origin && git branch $BR origin/$BR, or choose another name";;
      unchecked)
        echo "qargi: remote not checked ($RWHY)" >&2
        g rev-parse -q --verify "refs/remotes/origin/$BR" >/dev/null && die "origin/$BR was seen at the last fetch and origin cannot be asked now: fetch it or choose another name";;
    esac
    if [ -n "$WORKTREE" ]; then wtp=$WT_ROOT/$BR; [ ! -e "$wtp" ] || die "$wtp exists already: nothing was created"; fi
    # the marshal keeps the record (purpose, started) and makes this identity the lead. It is asked first: a shared marshal that cannot be reached
    # refuses the start (exit 3) before anything is made, unless --assume-unreachable-ok; so does one that refuses with a code the owner must act on (an old
    # switch, a moved or invalid instance, a missing remote, an old key: exit 1); any other failure leaves the feature without a record
    mrc=0; mcode=$(mktemp "$DA_STATE/.marshal-refusal.XXXXXX" 2>/dev/null) || mcode=''
    QARGI_MARSHAL_REFUSAL_OUT=$mcode marshal_flow marshal_start "$PROJ" "$NAME_ARG" "$PURPOSE" || mrc=$?
    if [ "$mrc" = 1 ] && [ -n "$mcode" ] && grep -Eq '^marshal-(switch-old|instance-moved|instance-invalid|remote-absent|key-old)$' "$mcode"; then
      rm -f "$mcode"; echo "qargi: feature start $NAME_ARG is refused: the marshal refused it (see above); nothing was created" >&2; exit 1
    fi
    [ -z "$mcode" ] || rm -f "$mcode"
    if [ "$mrc" = 3 ] && [ -z "$ASSUME_UNREACHABLE" ]; then marshal_unreachable_refuse "$NAME_ARG"; fi
    g branch "$BR" develop
    journal_ref "$REPO" "refs/heads/$BR" "" "$(sha_of "$BR")" feature:start
    [ "$mrc" = 0 ] || echo "qargi: warning: the marshal record of $NAME_ARG was not written (see above); $BR exists" >&2
    echo "created $BR from develop ($(g rev-parse --short "$BR")); merge each verified task into it: qargi feature merge $NAME_ARG BRANCH"
    echo "tasks branch from here: dispatch them with --base $BR"
    if [ -n "$WORKTREE" ]; then
      mkdir -p "$(dirname "$wtp")" && g worktree add -q "$wtp" "$BR" || die "$BR was created, but its worktree at $wtp could not be"
      echo "worktree: $wtp"
    fi
    push_feature "$BR" "feature start";;
  merge)
    [ -z "$DET" ] || { [ -n "$EXTRA" ] || usage_die "usage: qargi feature merge $NAME_ARG BRANCH"; merge_detached; exit 0; }
    marshal_gate "$NAME_ARG"
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi feature start $NAME_ARG)"
    [ -n "$EXTRA" ] || usage_die "usage: qargi feature merge $NAME_ARG BRANCH"
    t=$(g rev-parse -q --verify "refs/heads/$EXTRA" || true); [ -n "$t" ] || die "no local branch $EXTRA (apply the verified series to a branch first: /qargi-verify)"
    g merge-base --is-ancestor "$t" "$h" && die "$EXTRA is already in $BR"
    jm=''
    case $EXTRA in
      feature/*)
        # a feature merged into this one makes it a join, which one run, one finish and one approval cover: no other lead may hold the member (the marshal check, as for the
        # join itself; a member nobody leads passes), and a join holds two features at most
        jm=${EXTRA#feature/}
        marshal_gate "$jm"
        join_scan "$h"
        # the first member: the join's work of its own so far (join_own) counts as one feature, as join_scan counts it once a member is in
        if [ "${#JN[@]}" = 0 ]; then JOWN=$(join_own "$h"); [ -z "$JOWN" ] || JTOTAL=$((JTOTAL + 1)); fi
        printf ' %s ' "${JN[@]}" | grep -qF " $jm " || { JN+=("$jm"); JTOTAL=$((JTOTAL + 1)); }
        jsub=$(join_members "$t" "$EXTRA" | awk '{print "feature/" $1}' | tr '\n' ' ')
        if [ -n "$jsub" ]; then JNEST+="${JNEST:+, }$EXTRA (of ${jsub% })"; JTOTAL=$((JTOTAL + $(wc -w <<<"$jsub"))); fi
        join_too_many "feature merge"
        join_strays "$h" "$t"; join_other "feature merge";;
      *)
        # a task branch merged into a join brings in no other feature's work (one based on another feature would, past the count of its members)
        join_scan "$h"
        if [ "${#JN[@]}" -gt 0 ]; then join_strays "$h" "$t"; join_other "feature merge"; fi;;
    esac
    draft_gate "$t" "$h" "feature merge" "$EXTRA"
    detached_mix "$EXTRA" "$BR"
    run_verified_gate "$EXTRA" "feature merge"
    task_check_gate "feature merge" "$h" "$t" "$EXTRA"
    task_check_notes
    need_free_wt "$BR"
    # the commits the gates saw (h, t) are the ones merged, and the merge as built is held to the draft rule before the ref moves
    merge_step "$h" "$t" "feature-$NAME_ARG-merge-${EXTRA//\//_}" "Merge branch '$EXTRA' into $BR" "refs/heads/$EXTRA"
    [ -z "$jm" ] || join_merge_subject "$h" "$t"   # a join: the merge as built names the member, a resolution committed by hand with another subject included
    merge_draft_gate "$h" "$MERGED" "feature merge" "$EXTRA" "feature-$NAME_ARG-merge-${EXTRA//\//_}"
    g update-ref "refs/heads/$BR" "$MERGED" "$h" || die "could not move $BR (it changed meanwhile)"
    wt_follow "$BR" "$MERGED"
    journal_ref "$REPO" "refs/heads/$BR" "$h" "$MERGED" feature:merge
    merge_forget "feature-$NAME_ARG-merge-${EXTRA//\//_}"
    echo "merged $EXTRA into $BR ($(g rev-parse --short "$BR")); the earlier full-suite result no longer applies to the new head"
    [ -z "$jm" ] || echo "$BR is a join of $(printf 'feature/%s, ' "${JN[@]}" | sed 's/, $//'): one whole-suite run and one finish cover them; feature finish $NAME_ARG lands $EXTRA when develop holds its head (its branch deleted, its lease released)"
    push_feature "$BR" "feature merge"
    lead_advice --feature "$NAME_ARG";;
  sync)
    marshal_gate "$NAME_ARG"
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi feature start $NAME_ARG)"
    g merge-base --is-ancestor develop "$BR" && { echo "$BR already contains develop"; sync_numbers "$h"; exit 0; }
    detached_mix develop "$BR"
    need_free_wt "$BR"
    merge_step "$h" refs/heads/develop "feature-$NAME_ARG-sync" "Merge branch 'develop' into $BR"
    # the merge as built (a conflict resolution included) carries no draft into the feature, before the ref moves
    merge_draft_gate "$h" "$MERGED" "feature sync" develop "feature-$NAME_ARG-sync"
    g update-ref "refs/heads/$BR" "$MERGED" "$h" || die "could not move $BR (it changed meanwhile)"
    wt_follow "$BR" "$MERGED"
    journal_ref "$REPO" "refs/heads/$BR" "$h" "$MERGED" feature:sync
    merge_forget "feature-$NAME_ARG-sync"
    echo "merged develop into $BR ($(g rev-parse --short "$BR")); the earlier full-suite result no longer applies to the new head"
    sync_numbers "$MERGED"
    push_feature "$BR" "feature sync";;
  list)
    branches=$(g for-each-ref --format='%(refname:short)' 'refs/heads/feature/*')
    [ -n "$branches" ] || { echo "no open features (qargi feature start NAME)"; fr_notes; wt_outside_report; exit 0; }
    # the lead of each feature, from the marshal's brief lines "NAME  lead=ID  ..."; unavailable -> no suffix
    leads=$("$(dirname "$0")/marshal.sh" status --all --brief --project "$PROJ" 2>/dev/null) || leads=''
    jpairs=' '   # "JOIN:MEMBER" pairs: a join and its member change the same files by design, which is no overlap
    for b in $branches; do
      n=${b#feature/}; pj=$DA_STATE/features/$PROJ-$n.json
      ld=$(printf '%s\n' "$leads" | awk -v n="$n" '$1 == n && $2 ~ /^lead=/ {print substr($2, 6); exit}')
      jl=$(join_members "$b" "$b" | awk '{print "feature/" $1}' | paste -sd, - | sed 's/,/, /g')   # the members of a join, read from its history
      for jx in ${jl//,/ }; do jpairs+="$b:$jx "; done
      echo "$b: $(g rev-list --count "develop..$b") ahead, $(g rev-list --count "$b..develop") behind develop; $(python3 -I "$QARGI_TOOL/lib/feature_purpose.py" "$pj" 2>/dev/null || echo "no purpose recorded")${ld:+ [lead $ld]}${jl:+ [join of $jl]}"
      g diff --ignore-submodules=none --name-only "develop...$b" > "$DA_STATE/.files.$$.$n" 2>/dev/null || true
    done
    any=''
    for a in $branches; do for b in $branches; do
      [ "$a" \< "$b" ] || continue
      case $jpairs in *" $a:$b "*|*" $b:$a "*) continue;; esac
      ov=$(comm -12 <(sort "$DA_STATE/.files.$$.${a#feature/}") <(sort "$DA_STATE/.files.$$.${b#feature/}") | head -10)
      if [ -n "$ov" ]; then any=1; echo "overlap $a / $b: $(echo "$ov" | tr '\n' ' ')(expect a conflict whichever lands second; keep related work in one feature)"; fi
    done; done
    rm -f "$DA_STATE"/.files.$$.*
    [ -n "$any" ] || echo "no file is changed by more than one open feature"
    fr_notes
    wt_outside_report;;
  status)
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi feature start $NAME_ARG)"
    marshal_touch "$PROJ" "$NAME_ARG"   # the lead's own command keeps its lease (a read of the feature, never a refusal)
    echo "feature $NAME_ARG of $PROJ on $BR at $(g rev-parse --short "$BR"), $(g rev-list --count "develop..$BR") commit(s) ahead of develop, $(g rev-list --count "$BR..develop") behind"
    g log --format='  %h %s' "develop..$BR" | head -20
    join_scan "$h"
    if [ "${#JN[@]}" -gt 0 ]; then
      echo "join of ${#JN[@]} feature(s): one whole-suite run and one finish cover them; finish lands a member when develop holds its head"
      for i in "${!JN[@]}"; do echo "  member: $(join_line "$i" "$h")"; done
      [ "$JTOTAL" -le 2 ] || echo "  finish refuses it: the join holds $JTOTAL features$(join_own_words), two at most (join-too-many)"
      e=$(join_other_what); [ -z "$e" ] || echo "  finish refuses it: it holds ${e#*$'\t'} (join-other-feature)"
      [ "${#JMOVED[@]}" = 0 ] || echo "  finish refuses it while a member's head is outside the join (join-member-moved): merge that member again"
    fi
    v=$(verified "$BR"); ran=${v%% *}
    if [ -z "$v" ]; then echo "full suite: not run on this branch"; echo "  next: qargi feature verify $NAME_ARG"
    elif [ "$ran" = "$h" ]; then echo "full suite: ${v##* } at this head$(remote_note "$BR")"; gates_line "$BR"; skips_line "$BR"
    else echo "full suite: ${v##* } at an older head ($(g rev-parse --short "$ran" 2>/dev/null || echo "$ran"))"; stale_why "$BR" "$ran"; echo "  next: qargi feature verify $NAME_ARG"; fi
    suite_history_line "$h"
    review_note "$h"; develop_inside_lines; fr_notes   # notes, never a refusal
    suite_env_status "$BR" "qargi feature verify $NAME_ARG"
    remote_report "$BR"; remote_report develop
    wt_outside_report
    if mout=$("$(dirname "$0")/marshal.sh" status "$NAME_ARG" --project "$PROJ" 2>/dev/null); then printf '%s\n' "$mout"; fi;;
  review) feature_review;;
  verify)
    marshal_gate "$NAME_ARG"
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi feature start $NAME_ARG)"
    if [ -n "$GATES" ]; then gates_need feature; else [ -n "$TESTCMD" ] || die "no test_command in the answers for $PROJ: qargi project set $PROJ test_command '...'"; fi
    finishable_gate "$h"   # the checks of feature finish that need no suite, before anything is made, sent or queued (verify-not-finishable; a note with --checkpoint)
    review_note "$h"
    if [ -n "$ON_DEST" ]; then verify_on; exit; fi   # the run is on another host (lib/suite_on.sh)
    suite_env_prepare "qargi feature verify $NAME_ARG" "$BR" "$h"   # the launcher's attempt and the waiver, before anything is made (verify.environment)
    busy_begin verify "$NAME_ARG"   # from here to the end of the verb, the wait for the slot included: a second verify of this name sees it (busy_same_refuse)
    worktree "$h"
    hold_begin "$NAME_ARG"   # the lease is kept while the run waits its turn, too
    other_runs_warning
    squeue_acquire "feature verify" "$NAME_ARG" "$h" "$QUEUE_WAIT" --command="$TESTCMD" --env-id="${SUITE_ENV_ID:-}"   # the slot of the queue, until the suite has ended and its log is read; at the --queue-wait bound the run is refused here, and nothing is spent
    suite_env_claim_now   # the waiver is used here, after the worktree and the slot and before the log (a refusal above spends nothing)
    echo "running the whole suite on $BR at $(g rev-parse --short "$BR"): $TESTCMD"
    squeue_expect_line
    [ -z "$SUITE_ENV" ] || echo "verify.environment: on (id $SUITE_ENV_ID): the suite starts through the launcher$([ -z "$ENV_WAIVE" ] || echo ", waiving $ENV_WAIVE")"
    gates_note
    t0=$SECONDS   # after the wait: the seconds of the record are the suite's
    history_prepare "feature verify" "$NAME_ARG" "$BR" "$h"
    if run_suite_logged "feature-$NAME_ARG"; then res=pass; else res=fail; fi
    suite_env_settle
    history_end "$res"
    record_suite "$BR" "$h" "$res" "$((SECONDS - t0))"
    echo "full suite: $res at $(g rev-parse --short "$BR")$(suite_env_note "$BR")"
    [ "$res" = pass ] || suite_failure_report
    squeue_release   # last: the log, the gate list and the reports of the launcher are named by the feature, and the next run of this name rewrites them as soon as it has the slot
    busy_end; hold_end
    [ "$res" = pass ];;
  finish)
    lead_apply "feature finish"
    [ -n "$APPROVED" ] || PLAIN=(-c push.pushOption=)
    export QARGI_FINISHING=$NAME_ARG
    if [ -z "$DRY_RUN" ]; then marshal_gate "$NAME_ARG"
    else
      # a dry run renews no lease and takes no lock; the marshal is asked only for a branch that exists (a record of a branch that is gone is abandoned by the question)
      [ -z "$(sha_of "$BR")" ] || marshal_dry "$NAME_ARG"
    fi
    # a finish that was cut off after its push left a record (gitflow.sh, intent_*): complete it, or drop it when the push never happened
    [ -n "$DRY_RUN" ] || intent_lock "feature-$NAME_ARG"
    fr_load
    if intent_has "feature-$NAME_ARG" && fr_open; then fr_resume; exit 0; fi
    [ -z "$GIVEUP$ENDED" ] || fail "no finish of $NAME_ARG waits for origin; nothing was changed"
    [ -z "$FIXES" ] || [ -n "$FR" ] || usage_die "--fixes-develop belongs to a project with the answer push_request"
    if intent_has "feature-$NAME_ARG"; then
      finish_probe
      if [ "$IP" = old ]; then
        # the record is removed with the apply (after the plan token is checked), never by a plan alone
        STALE_REC=1
        if [ -z "$APPROVED$PLAN_ARG" ]; then echo "note: an earlier finish of $NAME_ARG $(stale_says); its record is removed when this plan is applied" >&2; fi
      else
        [ "$IP" != new ] || feat_resume_dests "feature-$NAME_ARG"   # finish_probe asked the fetch address: every push address must hold what the finish pushed
        feature_finish_resume; exit 0
      fi
    fi
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi feature start $NAME_ARG)"
    open_run_gate "$NAME_ARG"
    graft_gate   # before the first ancestry check, the join's included: a graft file changes the parents git reads, replace objects off or on
    join_finish_gate "$h"   # a join: no other lead holds a member, it holds two features at most, each member's runs are closed and its head is inside the join
    # behind develop, with files both sides changed since they parted: a sync is due, and the files are named. A feature behind develop
    # with no such file is not refused here: the check on develop below says the same without the list.
    if branch_exists develop && ! g merge-base --is-ancestor develop "$BR"; then
      ov=$(comm -12 <(g diff --ignore-submodules=none --name-only --no-renames "develop...$BR" | sort) <(g diff --ignore-submodules=none --name-only --no-renames "$BR...develop" | sort))
      [ -z "$ov" ] || die "$BR is behind develop, and both changed these files since they parted:"$'\n'"$(printf '%s\n' "$ov" | head -20 | sed 's/^/  /')"$'\n'"run qargi feature sync $NAME_ARG first (resolve any conflict), verify again, then finish. Nothing was changed."
    fi
    ! branch_exists develop || task_check_gate "feature finish" develop "$h" "$BR"
    # a draft that reached the feature some other way (a merge from before this rule, a commit made on the branch) is not carried into develop either
    if branch_exists develop; then draft_gate "$h" develop "feature finish" "$BR"; fi
    cdups=$(changelog_check "$BR") || die "$BR has duplicate changelog item numbers (release.changelog.numbered):"$'\n'"$(printf '%s\n' "$cdups" | sed 's/^/  /')"$'\n'"Nothing was changed."
    # under review.trailer_policy reject no commit that a long-lived branch does not hold yet carries a refused attribution line (finish-trailer-rejected)
    trailer_gate "feature finish" "$BR" "$h" "Reword them on $BR, which no long-lived branch holds: clean the feature's runs first (qargi local clean RUN), then git commit --amend for the tip, or git rebase -i --rebase-merges develop with reword (merge -c for a merge commit). A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word. Then qargi feature verify $NAME_ARG (a pass counts only at the head it ran on) and finish$(trailer_join_clear)"
    [ "$(verified "$BR")" = "$h pass" ] || die "the whole suite has no passing run at the head of $BR (qargi feature verify $NAME_ARG); the branch must not move after it"
    finish_remote_gate "$(cat "$(rec "$BR")")" "$h"
    d0=$(sha_of develop); [ -n "$d0" ] || die "no develop branch"
    # the verified head (h), with git's replace objects off: a replacement of the head that names other parents cannot make develop look contained
    GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$d0" "$h" || die "develop has moved on since $BR was cut: qargi feature sync $NAME_ARG, verify again, then finish (the run must have seen what develop now holds)"
    # origin's develop is asked live (ls-remote), never fetched: nothing here (refs/remotes/origin/*, a configured fetch destination, FETCH_HEAD) changes before the token
    # and the tree gates. A tip this repository does not have cannot be in develop's history, so it is refused (reconcile first), and so is one that develop does not
    # contain: finish-develop-behind-origin, the same in a dry run, which asks origin the same way. otip is the tip the push starts from.
    otip=''
    if [ -n "$FR" ]; then fr_plan "$h" "$d0"
    elif g remote get-url origin >/dev/null 2>&1; then
      [ -z "$DRY_RUN" ] || echo "not fetched: origin is asked with ls-remote (the apply asks it the same way)"
      remote_tip develop
      case $RSTATE in
        found)
          g cat-file -e "$RTIP^{commit}" 2>/dev/null || refuse finish-develop-behind-origin verb="feature finish" tip="${RTIP:0:12}" cause=tip-not-here
          otip=$RTIP;;
        unchecked) fail "origin could not be asked where develop is ($RWHY): nothing was fetched or changed";;
      esac
      [ -z "$otip" ] || GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$otip" "$d0" || refuse finish-develop-behind-origin verb="feature finish" tip="${otip:0:12}" cause=tip-not-in-develop
    fi
    detached_mix "$BR" develop
    [ -z "$(wt_of "$BR")" ] || need_free_wt "$BR"   # a dirty worktree of the branch is found before the plan, not after the merge
    # branches.delete_merged local+remote: the feature branch is deleted on origin too, when origin has it (asked live) and everything on
    # it is in the feature. The plan says so and its token covers the remote tip, so a branch that moved there is a new plan.
    rdel='' rnote=''
    if [ -z "$KEEP$FR" ] && [ "$DELETE_MERGED" = local+remote ] && g remote get-url origin >/dev/null 2>&1; then
      remote_tip "$BR"
      case $RSTATE in
        found) if g merge-base --is-ancestor "$RTIP" "$h" 2>/dev/null; then rdel=$RTIP; else rnote="origin/$BR (${RTIP:0:7}) has commits the feature lacks: it is not deleted there"; fi;;
        unchecked) rnote="origin could not be asked ($RWHY): origin/$BR is not deleted";;
      esac
    fi
    # whether develop is pushed: origin exists and the answer branches.push_develop is not false (default true)
    pushd='' pushwhy=''
    if [ -n "$FR" ]; then pushwhy="the program outside pushes it"
    elif ! g remote get-url origin >/dev/null 2>&1; then pushwhy="the repository has no origin"
    elif [ "$PUSH_DEVELOP" = false ]; then pushwhy="branches.push_develop is false"
    else pushd=1; fi
    # the proof line (gitflow.sh proof_line): what the verify record says of the head, written into the merge message; the token binds the claim as it will be emitted (the first 40 hex of its sha256, of the empty text when there is none)
    proof_line "$BR" "$h"
    # a feature already in develop (the head is develop's own, or below it) merges nothing: no merge commit is made, so no line is planned and the token binds the empty claim
    if [ -n "$PROOF_LINE" ] && g merge-base --is-ancestor "$h" "$d0" 2>/dev/null; then PROOF_LINE=''; PROOF_WHY='nothing to merge'; fi
    psha=$(printf '%s' "$PROOF_LINE" | sha256sum | cut -c1-40)
    # the push addresses of origin, only for a finish that pushes develop or deletes the branch on origin: the token covers them, and they are read again right before
    # the push and the deletion. A finish that changes nothing on origin does not read them: its plan and token are what they were before they were bound
    # a join: each member's name, its head and its tip on origin that the finish deletes (JPLAN, one line each, under the token), and the record's members (JMEMB)
    join_plan
    if [ -z "$KEEP" ]; then
      wtb=("$BR"); for i in ${JN[@]+"${!JN[@]}"}; do [ -z "${JC[i]}" ] || wtb+=("feature/${JN[i]}"); done
      finish_worktrees "${wtb[@]}"
    fi
    pdest='' pfp='' plabel=''
    if [ -n "$pushd" ] || [ -n "$rdel" ] || [ -n "$JRDEL" ]; then origin_dest; pdest=$OD_DEST pfp=$OD_FP plabel=push-dest; fi
    # what a yes would make the list of develop is under the token (skips_reference_keep)
    ! jq -e 'has("skips") and (has("remote") | not)' "$(rec "$BR")" >/dev/null 2>&1 || [ "$(skips_local < "$(rec "$BR")" | jq -r .ok)" = true ] || slabel=$(skips_digest < "$(rec "$BR")")
    noreview_plan "$h" "$d0"
    # with the attribution rule on, the rule and its keys are one more line of the token (TRAILER_LINE): a rule switched off or changed after the plan is a stale plan
    tok=$( { printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n' "$PROJ" "$BR" "$h" "$d0" "$KEEP" "$DELETE_MERGED" "$rdel" "$pushd" "$psha"; [ -z "$TRAILER_ON" ] || printf '%s\n' "$TRAILER_LINE"; [ -z "$JPLAN" ] || printf '%s' "$JPLAN"; printf '%s' "$WTLINES"; [ -z "$plabel" ] || printf '%s\n' "$OD_LINE"; [ -z "$EXPECT_TREE" ] || printf '%s\n' "$EXPECT_TREE"; [ -z "$slabel" ] || printf '%s\n' "$slabel"; [ -z "$NRKEY" ] || printf '%s\n' "$NRKEY"; [ -z "$FR" ] || printf '%s\n' "$FR_NEXT $FR_STALE $FR_MENDS"; [ -z "$TC_NOTES" ] || task_check_digest; } | tee "$PSF" \
           | plan_token --basis "project:name branch:ref head:sha develop:sha keep:label delete-merged:label origin-branch:sha push:label proof:sha${TRAILER_ON:+ trailer-policy:name}${JLABELS}$(jq -r '[.[] | " worktree:name"] | add // ""' <<<"$WTS")${plabel:+ push-dest:name}${EXPECT_TREE:+ expect-tree:sha}${slabel:+ skips:sha}${NRKEY:+ without-review:sha}${FR:+ request:name}${TC_NOTES:+ task-checks:sha}" --verb "feature finish" --target "$PROJ:$NAME_ARG")
    if [ -n "$FR" ]; then fr_plan_lines; elif [ -n "$pushd" ]; then echo "push: yes, to origin/develop"; else echo "push: no, develop stays local ($pushwhy)"; fi
    echo "merge into: develop"
    task_check_notes
    trailer_plan_line "$BR" "$h"   # with the rule on, that no commit has a refused line; nothing with it off
    echo "finish feature $NAME_ARG of $PROJ: merge $BR into develop with --no-ff${KEEP:+, keep the branch}$([ -n "$KEEP" ] || echo ", delete the branch")${rdel:+, delete origin/$BR (${rdel:0:7})}${pushd:+, push develop}"
    [ -z "$plabel" ] || echo "push addresses: $OD_SHOW (the plan token covers these; a push to origin is refused if it goes elsewhere when it is made)"
    [ -z "$rnote" ] || echo "  note: $rnote"
    if [ -n "$PROOF_LINE" ]; then echo "proof line: $PROOF_LINE"; else echo "proof line: none ($PROOF_WHY)"; fi
    [ -z "$JPLAN" ] || join_plan_lines
    finish_worktree_lines
    [ -z "$EXPECT_TREE" ] || echo "expect tree: $EXPECT_TREE (a merge into develop of another tree is refused and nothing moves)"
    # the commits the lead made with git on the branch, which the deletion takes into the journal (journal_reach): how many, and from where to where
    [ -n "$KEEP" ] || journal_reach_plan local "refs/heads/$BR" "$h"
    [ -z "$rdel" ] || journal_reach_plan remote "refs/heads/$BR" "$rdel"
    [ -n "$FR" ] || { remote_report develop; remote_report "$BR"; }
    suite_env_waived_line "$BR"
    remote_lines "$BR"
    skips_line "$BR"; suite_history_line "$h"   # shown, never a refusal: the newest whole pass of the head is what counts
    review_note "$h"   # a note too: the newest review entry based on the feature, and how far the head is past it
    show_incoming develop "$BR"; backlog_note develop "$BR"
    if [ -z "$APPROVED" ] && { [ -z "$PLAN_ARG" ] || [ -n "$DRY_RUN" ]; }; then
      auto_plan "$h" "$d0"
      [ -z "$FR" ] || [ -n "$DRY_RUN" ] || fr_shown "$tok"
      dry_go
      echo "plan token: $tok   (apply with: qargi feature finish $NAME_ARG${KEEP:+ --keep}${EXPECT_TREE:+ --expect-tree $EXPECT_TREE}${NOREVIEW:+ --without-review}${FIXES:+ --fixes-develop} --plan $tok$([ -n "$AUTO" ] || echo ' --approved "..."'))"
      [ -n "$DRY_RUN" ] || exit 0
    fi
    [ -z "$DRY_RUN" ] || feat_dry_end "$tok" "project branch head develop keep delete-merged origin-branch push proof${TRAILER_ON:+ trailer-policy}${JPLAN:+ member}${WTLINES:+ worktree}${plabel:+ push-dest}${EXPECT_TREE:+ expect-tree}${slabel:+ skips}${NRKEY:+ without-review}${FR:+ request}${TC_NOTES:+ task-checks}" feat_finish_checks
    need_plan "$tok"
    feat_finish_checks
    hold_begin "$NAME_ARG"
    k="feature-$NAME_ARG-into-develop"
    # with a proof line the merge message is five fixed lines in a file of qargi's own, so that no setting (merge.log, a cleanup mode) and no -m quoting changes a byte of it
    if [ -n "$PROOF_LINE" ]; then
      MERGE_MSG_FILE=$(mktemp "$DA_STATE/proof-msg.XXXXXX") || fail "could not make a file for the merge message in $DA_STATE: nothing was changed"   # mode 600; removed by feat_exit from here on
      printf "Merge branch '%s' into develop\n\n%s\n\n%s\n" "$BR" "$PROOF_LINE" "$PROOF_CLAIM" > "$MERGE_MSG_FILE" || fail "could not write the merge message $MERGE_MSG_FILE: nothing was changed"
    fi
    # the head the plan covered (h) is the one merged, and the merge as built is held to the draft rule before anything is recorded, pushed or moved
    merge_step "$d0" "$h" "$k" "Merge branch '$BR' into develop" "refs/heads/$BR"
    merge_draft_gate "$d0" "$MERGED" "feature finish" "$BR" "$k"
    # the stored message, from the first empty line of the commit, against what the plan approved. A hook or a setting can change it.
    #  - with a claim planned: a body equal to the planned one stays; a body that differs but whose claim line (the third) is still the planned one (a line appended, say) stays with a note,
    #    and CI's reader decides it as for any push (an appended line fails its shape check); a body whose claim line differs may have a field edited with the shape kept, so it is made again;
    #  - with no claim planned (a legacy record, say): a body that holds a proof line (a line that starts with the marker) was made by a hook, and is made again; any other message
    #    (the subject, a merge.log shortlog) stays as git made it;
    #  - when MERGED is d0 nothing was merged (the feature is develop's own head): the existing tip is not this finish's to inspect, and it stays.
    # Made again is the merge commit with the same tree and parents and the subject alone, and its stored message is checked, byte for byte, before the intent record, the push or any ref.
    # The message is read with replace objects off, and a read that fails stops the finish here.
    remake='' why=''
    if [ "$MERGED" = "$d0" ]; then
      [ -z "$MERGE_MSG_FILE" ] || { rm -f "$MERGE_MSG_FILE"; MERGE_MSG_FILE=''; }
    else
      stored_body "$MERGED"
      if [ -n "$MERGE_MSG_FILE" ]; then
        # the line names the tree of the head, read with replace objects off; a merge of another tree (git merged the replacement of the head, say) keeps no claim
        if [ "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$MERGED^{tree}")" != "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$h^{tree}")" ]; then
          remake=1 why="the merge does not have the tree of the head that the proof line names (a replacement of the head, say)"
        elif ! cmp -s "$BODY_FILE" "$MERGE_MSG_FILE"; then
          if [ -z "$FR" ] && [ "$(sed -n 3p "$BODY_FILE")" = "$PROOF_LINE" ]; then
            echo "note: the merge message differs from the planned one (a hook or a setting changed it); CI decides as for any push" >&2
          else remake=1; fi
        fi
        rm -f "$MERGE_MSG_FILE"; MERGE_MSG_FILE=''
      elif grep -q '^\[qargi-proof\] ' "$BODY_FILE"; then
        remake=1
      elif [ -n "$FR" ] && ! cmp -s "$BODY_FILE" <(printf "Merge branch '%s' into develop\n" "$BR"); then
        remake=1 why="a hook or a setting changed the merge message, which will be public"
      fi
      if [ -n "$remake" ]; then
        echo "note: ${why:-the claim in the merge message is not the one the plan approved (a hook or a setting changed it)}: the merge is made with the subject alone, no proof line; CI decides as for any push" >&2
        MERGED=$(GIT_NO_REPLACE_OBJECTS=1 g commit-tree "$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$MERGED^{tree}")" -p "$MERGED^1" -p "$MERGED^2" -m "Merge branch '$BR' into develop") \
          || fail "the merge could not be made again without the proof line: nothing was changed"
        stored_body "$MERGED"
        cmp -s "$BODY_FILE" <(printf "Merge branch '%s' into develop\n" "$BR") || fail "the merge without the proof line does not have the subject alone: nothing was changed"
      fi
    fi
    [ "$MERGED" = "$d0" ] || finish_trailer_gates "$MERGED" "$k"   # the merge as it goes to develop, made again or not; nothing was merged when it is develop's own head
    # the merge has the tree the whole suite passed on (and the --expect-tree one), before the intent record, the push or any ref
    finish_tree_gate "$MERGED" "$h"
    # the secret scan of exactly the commits this finish puts on develop (gitflow.sh, secret_scan_gate): with a push from the tip origin has, asked live right now
    # (where the push goes: at each push address when origin pushes elsewhere than it fetches, so develop is named); when origin has no develop, from
    # the commits origin has on any ref (the push creates develop with the rest), else the whole history; with no push from develop here before the merge; a scan that does not pass refuses (finish-secret-scan) before the intent record, the push or any ref
    sbase=$d0
    if [ -n "$pushd" ]; then remote_tip develop; sbase=$(secret_scan_base "$RSTATE" "$RTIP" "$d0" develop "$MERGED"); fi
    secret_scan_gate "feature finish" "nothing was pushed, develop here was not moved and $BR was not deleted" "develop=$sbase..$MERGED"
    # the record of an earlier finish that stopped before anything reached origin is removed only now, once the token and the tree gates passed (intent_write replaces it next)
    if [ -n "${STALE_REC:-}" ]; then stale=$(stale_says); intent_drop "feature-$NAME_ARG"; echo "note: an earlier finish of $NAME_ARG $stale; its record is removed and this one starts again" >&2; fi
    # the intent record comes before the push: a death after the push is finished by the next run (feature_finish_resume)
    # origin is read again right before the push, which names it: a push that would go to other addresses than the plan covered (or an origin added or removed since)
    # is not made, and nothing has moved (the merge commit is not on develop yet)
    PDEST=$pdest PFP=$pfp
    if [ -n "$plabel" ] && ! origin_dest_held "$pdest" "$pfp" "${pushd:+develop}${pushd:+${rdel:+ and }}${rdel:+the deletion of $BR}"; then   # what the token covered (push-dest) moved after the gate: the refusal of a plan that no longer holds
      # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
      REFUSE_MORE="nothing was pushed and develop here was not moved: run qargi feature finish $NAME_ARG again for a plan of the push to origin as it is now"
      refuse plan-stale moved=push-dest
    fi
    # the conditions once more, for what arrived while the merge was made and scanned, and the line that says this finish began, before anything moves
    auto_gate "$h" "$d0"
    [ -z "$NRKEY" ] || [ -n "$AC_SIGNED" ] || WR=true
    if [ -z "$APPROVED" ]; then why="by qargi's rule"; else why=$(auto_said "$WR"); fi
    [ -z "$WR" ] || echo "note: $BR goes without a review, on the owner's words for that ($(auto_rows failing | sed -n '1s/^ *//p'))" >&2
    audit_log "feature:finish-begin" "$PROJ $NAME_ARG $(auto_facts "$MERGED" "$d0"), $why"
    rd0=''; [ -z "$pushd" ] || rd0=$otip   # what origin has (asked live above, never fetched): the journal line of the push starts there
    if [ -n "$FR" ]; then
      [ "$MERGED" != "$d0" ] || fail "develop holds $BR already, so there is no merge to request; nothing was changed"
      fr_write "$h" "$d0" "$(jq -nc --arg keep "$KEEP" --arg k "$k" --argjson members "${JMEMB:-[]}" --argjson wts "$WTS" --arg run "$AC_RUN" --arg review "$AC_ENTRY" --arg unmet "$AC_UNMET" --argjson words "$([ -n "$APPROVED" ] && echo true || echo false)" \
        --argjson noreview "${WR:-false}" --arg skips "${APPROVED:+$slabel}" --arg asked "${APPROVED:+$(fr_covered "$tok")}" '{keep:$keep, k:$k, members:$members, worktrees:$wts, facts:{run:$run, review:$review, unmet:$unmet, words:$words, without_review:$noreview, skips:$skips, asked:$asked}}')"
      fr_place; fr_send; hold_end; fr_waits; exit 0
    fi
    intent_write "feature-$NAME_ARG" "$(jq -nc --arg name "$NAME_ARG" --arg project "$PROJ" --argjson pushed "$([ -n "$pushd" ] && echo true || echo false)" \
      --arg d0 "$d0" --arg rd0 "$rd0" --arg m "$MERGED" --arg h "$h" --arg keep "$KEEP" --arg pushd "$pushd" --arg pushwhy "$pushwhy" --arg rdel "$rdel" --arg k "$k" --arg dest "$pdest" --arg dfp "$pfp" --argjson members "${JMEMB:-[]}" --argjson wts "$WTS" --arg run "$AC_RUN" --arg review "$AC_ENTRY" --arg unmet "$AC_UNMET" --argjson words "$([ -n "$APPROVED" ] && echo true || echo false)" --argjson noreview "${WR:-false}" --arg skips "${APPROVED:+$slabel}" \
      '{schema:1, verb:"feature:finish", project:$project, name:$name, pushed:$pushed, refs:[{ref:"refs/heads/develop", local_old:$d0, origin_old:$rd0, new:$m, receipt:{state:"unknown"}}],
        ctx:({head:$h, keep:$keep, pushd:$pushd, pushwhy:$pushwhy, rdel:$rdel, k:$k, dest:$dest, dest_fp:$dfp, facts:{run:$run, review:$review, unmet:$unmet, words:$words, without_review:$noreview, skips:$skips}} + (if $members == [] then {} else {members:$members} end) + (if $wts == {} then {} else {worktrees:$wts} end)), done:[]}')"
    if [ -n "$pushd" ]; then
      # a push that exits non-zero may still have reached origin (the answer was lost): the record stays, and the next run asks origin
      push_journal_url ${OD_RAW[@]+"${OD_RAW[@]}"}   # the repository the journal line names, read with the push addresses right before the push
      # nothing but develop goes there (push.followTags would send tags), and without the owner's words only onto the develop that was asked right above, so that a push of
      # somebody else in between is neither overwritten nor taken along; no submodule is pushed either, and no push option of the git configuration goes along (PLAIN)
      lease=(); [ -n "$APPROVED" ] || lease=(--recurse-submodules=no --force-with-lease="refs/heads/develop:$d0")
      prc=0; pout=$(g ${PLAIN[@]+"${PLAIN[@]}"} push --porcelain --no-progress --atomic --no-follow-tags ${lease[@]+"${lease[@]}"} origin "$MERGED:refs/heads/develop") || prc=$?
      # the receipt of the push goes into the record before anything is journaled, whatever its exit status (push_receipt)
      intent_update "feature-$NAME_ARG" '.refs[0].receipt = $a' --argjson a "$(push_receipt "$pout" refs/heads/develop "$rd0" "$MERGED")"
      if [ "$prc" != 0 ]; then
        [ -z "$pout" ] || printf '%s\n' "$pout" >&2
        die "the push reported a failure, and origin may hold the merge anyway (develop here was not moved): run qargi feature finish $NAME_ARG again; it asks origin, then completes the finish or starts it over"
      fi
    fi
    feature_finish_tail;;
  *) usage_die "usage: qargi feature start|list|park|sync|merge|status|review|verify|finish NAME [BRANCH] [--project P]";;
esac
