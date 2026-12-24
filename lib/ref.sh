#!/usr/bin/env bash
# shellcheck disable=SC2154  # REPO and PROJ come from gitflow.sh (project_load)
# The lead's ref journal ($QARGI_STATE/ref-journal.jsonl), written by hand where no flow verb did the move.
#
#   ref.sh record --rewrite REF OLD NEW --why TEXT [--project P]
#       The lead rewrote an agent branch (reworded a message, split or squashed commits, dropped a trailer) without changing what
#       it holds: REF (agent/NAME or refs/heads/agent/NAME) moves from OLD to NEW only when the trees of OLD and NEW are identical
#       (git rev-parse OLD^{tree}) and REF is at OLD now (the move is a compare-and-swap: update-ref REF NEW OLD). The move is
#       journaled with the reason (verb ref:rewrite, why TEXT), so `qargi local verify` and `local clean` of a run prepared before
#       it accept it and name it as a rewrite, and `local clean`, `local list`, `lead compact-check` and `feature finish` follow a recorded run's applied tip to NEW (lib/merged.py).
#       Nothing else changes: no working tree (the trees are the same), no other ref, nothing on origin. A release/* or hotfix/* branch (a fix
#       reworded before the release goes out) is rewritten the same way while origin has no branch of that name (asked live: a branch that was
#       pushed, and an origin that cannot be asked, refuse); a long-lived branch (master, develop, repo.long_lived, repo.detached, the parking branch) or a feature branch never. The lead's verb: the guard refuses it to a member.
#
#   ref.sh record --deleted REF OLD --why TEXT [--project P]
#       The lead deleted a branch by hand (git branch -D, git push --delete) that no flow verb deleted. REF (a branch NAME, or origin/NAME for the branch NAME
#       of origin, whose live value is asked) is absent now and is not a long-lived branch (master, develop, repo.long_lived, repo.detached, the parking
#       branch), and OLD is the commit it was at. The deletion is journaled (verb ref:deleted, why TEXT) from OLD to absent, after the commits the lead
#       made on the branch with git since the journal last had it (journal_reach: the steps a flow verb that deletes a branch writes), so `qargi local verify`
#       and `local clean` of a run prepared before accept it and name it. Nothing is moved or deleted: the branch is gone already. A branch deleted this way
#       and made again is noted with `ref note`, whose line starts at absent. The lead's verb: the guard refuses it to a member.
#
#   ref.sh note REF[@SHA]... [--why TEXT] [--project P]
#       The lead made a branch by hand (git branch, git switch -c) or pushed one (git push: the branch is new on origin). Each REF (a branch NAME, or
#       origin/NAME for the branch NAME of origin, whose live value is asked) is journaled (verb ref:note) from absent to what it is now, or, when an
#       earlier note of it exists, from where that note left it (a second push of the same branch). Nothing is moved or created. The line leads from an
#       absent ref (or from the lead's own earlier note), so `local verify` and `local clean` of a run prepared before accept the creation of the ref and
#       name it a ref the lead noted; a ref that already existed when the run was prepared is not explained by it (the journal does not start where that
#       ref was), nor is a ref nobody noted. A second note of a ref is refused when the value of the earlier note is not an ancestor of the current one (the
#       ref was rewritten since, which the lead must inspect; ref record --rewrite records a rewrite of an agent branch that keeps its tree). The note prints
#       the author and the subject of the tip. REF@SHA (SHA of 7 to 40 hex digits) notes REF only while it is at SHA: it pins what the lead looked at or made.
#       The lead's verb: the guard refuses it to a member.
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
PROJ='' MODE='' WHY='' ARGS=()
USAGE="usage: qargi ref record --rewrite REF OLD NEW --why \"TEXT\" [--project P] | qargi ref record --deleted REF OLD --why \"TEXT\" [--project P] | qargi ref note REF[@SHA]... [--why \"TEXT\"] [--project P]"
setmode() { [ -z "$MODE" ] || [ "$MODE" = "$1" ] || usage_die "ref record takes --rewrite or --deleted, not both; $USAGE"; MODE=$1; }
while [ $# -gt 0 ]; do
  case $1 in
    --project) need_val "$1" $#; PROJ=$2; shift 2;;
    --rewrite) setmode rewrite; shift;;
    --deleted) setmode deleted; shift;;
    --why) need_val "$1" $#; WHY=$2; shift 2;;
    -*) usage_die "unknown option $1";;
    *) ARGS+=("$1"); shift;;
  esac
done
case $verb in record|note) ;; *) usage_die "$USAGE";; esac
# ref_side NAME -> SIDE (local, or remote for origin/NAME) and BR (the branch name) of a REF the lead wrote
ref_side() {
  side=local br=$1
  case $1 in
    refs/remotes/origin/?*) side=remote br=${1#refs/remotes/origin/};;
    origin/?*) side=remote br=${1#origin/};;
    refs/heads/?*) br=${1#refs/heads/};;
  esac
}
# branch_name_ok NAME: NAME can be a local branch (git check-ref-format --branch refuses HEAD and -x, which a refs/heads/ check alone lets through)
branch_name_ok() { git check-ref-format "refs/heads/$1" 2>/dev/null && git check-ref-format --branch "$1" >/dev/null 2>&1; }
# is_long_lived NAME: NAME is master, develop, repo.long_lived, repo.detached or the parking branch: a branch no ref record moves or deletes
is_long_lived() {
  case $1 in master|develop) return 0;; esac
  printf '%s\n%s\n%s\n' "$(jq -r '(.repo.long_lived // [])[]' "$af")" "$DETACHED" "$PARK" | grep -Fxq -- "$1"
}
if [ "$verb" = note ]; then
  [ "${#ARGS[@]}" -ge 1 ] || usage_die "ref note takes one or more REF (a branch NAME, or origin/NAME for a branch of origin); $USAGE"
  [ -z "$MODE" ] || usage_die "ref note takes no --rewrite and no --deleted; $USAGE"
  . "$(dirname "$0")/gitflow.sh"
  project_load
  jf=$DA_STATE/ref-journal.jsonl
  rp=$(git_common "$REPO") || fail "cannot resolve the common git directory of $REPO"
  rs=$(journal_old_keys "$REPO") || rs='[]'   # an earlier note in a line of the older form of this repository is read as well
  journal_warn_bad "$jf"   # a line that is not JSON is skipped by the read below; this says so once
  uk=''; if g remote get-url origin >/dev/null 2>&1; then uk=$(url_key "$(g remote get-url origin)"); fi
  bad=0
  for a in "${ARGS[@]}"; do
    pin=''; if [[ $a =~ ^(.+)@([0-9a-fA-F]{7,40})$ ]]; then a=${BASH_REMATCH[1]}; pin=${BASH_REMATCH[2]}; pin=${pin,,}; fi
    ref_side "$a"
    if ! branch_name_ok "$br"; then echo "qargi: '$a' is not a branch name; nothing was noted for it" >&2; bad=1; continue; fi
    if [ "$side" = local ]; then
      cur=$(sha_of "$br"); [ -n "$cur" ] || { echo "qargi: no branch $br in $REPO; nothing was noted for it" >&2; bad=1; continue; }
    else
      [ -n "$uk" ] || { echo "qargi: $REPO has no origin; nothing was noted for $a" >&2; bad=1; continue; }
      remote_tip "$br"
      case $RSTATE in
        found) cur=$RTIP;;
        absent) echo "qargi: origin has no branch $br (asked live); nothing was noted for it" >&2; bad=1; continue;;
        *) echo "qargi: origin could not be asked about $br (${RWHY:-no answer}); nothing was noted for it" >&2; bad=1; continue;;
      esac
    fi
    if [ -n "$pin" ] && [[ $cur != "$pin"* ]]; then
      echo "qargi: $a is at ${cur:0:12}, not at $pin: it moved since you looked; nothing was noted for it" >&2; bad=1; continue
    fi
    # from absent, or from where the lead's last note of this ref left it; a deletion since that note (a verb's, or ref record --deleted) puts the start back at absent
    old=''
    if [ -f "$jf" ]; then
      old=$(jq -nRr --arg r "$rp" --argjson rs "$rs" --arg ref "refs/heads/$br" --arg side "$side" --arg u "$uk" \
        "$JOURNAL_REPO_JQ"'[ inputs | fromjson? | select(type == "object" and repo_here($r; $rs) and .ref == $ref and (.new | type) == "string" and (.verb == "ref:note" or (.new | test("^0+$")))
             and (if $side == "remote" then .remote == "origin" and .url == $u else (has("remote") | not) end)) ] | last | select(. != null and (.new | test("^0+$") | not)) | .new' "$jf" 2>/dev/null) || old=''
    fi
    [ "$old" != "$cur" ] || { echo "$a is at ${cur:0:12} as your last note left it: nothing to note"; continue; }
    if [ -n "$old" ]; then   # a second note continues the line only along a fast-forward: a rewrite between the notes is not the lead's to accept unseen
      g merge-base --is-ancestor "$old" "$cur" 2>/dev/null; arc=$?
      if [ "$arc" = 1 ]; then
        echo "qargi: $a is not a fast-forward of your last note (${old:0:12} is not an ancestor of ${cur:0:12}): it was rewritten since. Nothing was noted for it; inspect it first (git log $old..$cur, git diff $old $cur)." >&2
        echo "qargi: a rewrite of an agent branch that keeps its tree is recorded with: qargi ref record --rewrite REF $old $cur --why \"TEXT\"" >&2
        bad=1; continue
      elif [ "$arc" != 0 ]; then
        echo "qargi: $a: cannot tell whether your last note (${old:0:12}) is an ancestor of ${cur:0:12} (a commit is not in $REPO; fetch it); nothing was noted for it" >&2; bad=1; continue
      fi
    fi
    if [ "$side" = local ]; then journal_line "$REPO" "refs/heads/$br" "$old" "$cur" ref:note '' "$WHY"
    else journal_push "refs/heads/$br" "$old" "$cur" ref:note; fi
    audit_log "ref:note" "$PROJ $a ${cur:0:12}"
    tip=$(g log -1 --format='%an: %s' "$cur" 2>/dev/null | LC_ALL=C tr -d '\000-\037\177') || tip=''
    [ -z "$tip" ] || tip=" (tip by $tip)"
    if [ -n "$old" ]; then echo "noted $a: ${old:0:12} to ${cur:0:12} (after your earlier note)$tip"; else echo "noted $a: created at ${cur:0:12}$tip"; fi
  done
  [ "$bad" = 0 ] || exit 1
  exit 0
fi
case $MODE in rewrite|deleted) ;; *) usage_die "ref record needs --rewrite or --deleted (the two kinds of change it records); $USAGE";; esac
if [ "$MODE" = deleted ]; then
  [ "${#ARGS[@]}" = 2 ] || usage_die "ref record --deleted takes REF and OLD; $USAGE"
  [ -n "$WHY" ] || usage_die "ref record --deleted needs --why \"TEXT\": the reason is journaled and verify names it"
  . "$(dirname "$0")/gitflow.sh"
  project_load
  a=${ARGS[0]}; ref_side "$a"
  branch_name_ok "$br" || fail "'$a' is not a branch name"
  case $br in master|develop) fail "$br is a long-lived branch: it is never deleted, so there is no deletion to record";; esac
  ! is_long_lived "$br" || fail "$br is a long-lived branch (repo.long_lived, repo.detached or the parking branch): it is never deleted, so there is no deletion to record"
  old=$(g rev-parse -q --verify "${ARGS[1]}^{commit}" 2>/dev/null) || fail "OLD (${ARGS[1]}) is not a commit of $REPO (fetch it?)"
  uk=''
  if [ "$side" = local ]; then
    cur=$(sha_of "$br"); [ -z "$cur" ] || fail "$br is at ${cur:0:12} in $REPO: it is not deleted; nothing was journaled"
  else
    g remote get-url origin >/dev/null 2>&1 || fail "$REPO has no origin; nothing was journaled for $a"
    uk=$(url_key "$(g remote get-url origin)")
    remote_tip "$br"
    case $RSTATE in
      absent) ;;
      found) fail "origin still has $br at ${RTIP:0:12} (asked live): it is not deleted there; nothing was journaled";;
      *) fail "origin could not be asked about $br (${RWHY:-no answer}); nothing was journaled";;
    esac
  fi
  journal_reach "$side" "refs/heads/$br" "$old" ref:deleted   # the commits made with git since the journal last had the branch, as a verb that deletes it writes them
  journal_line "$REPO" "refs/heads/$br" "$old" "" ref:deleted "$uk" "$WHY"
  audit_log "ref:deleted" "$PROJ $a ${old:0:12}"
  echo "journaled the deletion of $a at ${old:0:12}: $WHY"
  exit 0
fi
[ "${#ARGS[@]}" = 3 ] || usage_die "ref record --rewrite takes REF, OLD and NEW; $USAGE"
[ -n "$WHY" ] || usage_die "ref record --rewrite needs --why \"TEXT\": the reason is journaled and verify names it"
. "$(dirname "$0")/gitflow.sh"
project_load
ref_side "${ARGS[0]}"; ref=$br
[ "$side" = local ] || ref=${ARGS[0]}   # a branch of origin is nothing to rewrite here
NOREWRITE="only an agent/* branch (or a release/* or hotfix/* branch origin does not have) is rewritten this way (not $ref): a long-lived or feature branch is never rewritten"
[ "$side" = local ] || die "$NOREWRITE"
case $ref in agent/?*|release/?*|hotfix/?*) ;; *) die "$NOREWRITE";; esac
branch_name_ok "$ref" || fail "'$ref' is not a branch name"
! is_long_lived "$ref" || fail "$ref is a long-lived branch (master, develop, repo.long_lived, repo.detached or the parking branch): it is never rewritten; nothing was moved"
case $ref in release/?*|hotfix/?*)   # nobody else has the branch while origin has none: asked live, and an origin that cannot be asked is not an answer
  remote_tip "$ref"
  case $RSTATE in
    none|absent) ;;
    found) fail "$ref is on origin (at ${RTIP:0:12}, asked live): a branch that was pushed is never rewritten; nothing was moved";;
    *) fail "origin could not be asked whether it has $ref (${RWHY:-no answer}): a release or hotfix branch is rewritten only while origin has none; nothing was moved";;
  esac;;
esac
old=$(g rev-parse -q --verify "${ARGS[1]}^{commit}" 2>/dev/null) || die "OLD (${ARGS[1]}) is not a commit of $REPO"
new=$(g rev-parse -q --verify "${ARGS[2]}^{commit}" 2>/dev/null) || die "NEW (${ARGS[2]}) is not a commit of $REPO"
[ "$old" != "$new" ] || die "OLD and NEW are the same commit: there is nothing to record"
cur=$(sha_of "$ref"); [ -n "$cur" ] || die "no branch $ref in $REPO"
[ "$cur" = "$old" ] || die "$ref is at ${cur:0:12}, not at OLD (${old:0:12}): nothing was moved"
[ "$(g rev-parse "$old^{tree}")" = "$(g rev-parse "$new^{tree}")" ] \
  || die "the trees of OLD (${old:0:12}) and NEW (${new:0:12}) differ: a rewrite recorded here changes no content (git diff $old $new); nothing was moved"
g update-ref -m "qargi ref record --rewrite: $WHY" "refs/heads/$ref" "$new" "$old" || die "could not move $ref (it changed meanwhile): nothing was moved"
journal_line "$REPO" "refs/heads/$ref" "$old" "$new" ref:rewrite '' "$WHY"
audit_log "ref:rewrite" "$PROJ $ref ${old:0:12} ${new:0:12}"
echo "moved $ref from ${old:0:12} to ${new:0:12} (the same tree) and journaled it as a rewrite: $WHY"
