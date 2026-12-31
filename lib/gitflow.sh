#!/usr/bin/env bash
# shellcheck disable=SC2034  # METH and TESTCMD are read by the scripts that source this file
# Helpers shared by release.sh and feature.sh (sourced after lib.sh). The caller sets REPO, PROJ and RDIR, and
# calls `trap cleanup EXIT`. Merges are made in a detached temporary worktree, and a branch is moved by update-ref only
# after every merge succeeded, so a conflict leaves everything as it was and no working tree is touched.

# The marshal (lib/marshal.sh) says who leads a feature. Source it unless the caller (marshal.sh itself) already has; when the
# script is missing the stubs below make every call a warning, never a refusal.
if ! command -v marshal_check >/dev/null 2>&1; then
  if [ -f "$(dirname "${BASH_SOURCE[0]}")/marshal.sh" ]; then . "$(dirname "${BASH_SOURCE[0]}")/marshal.sh"
  else
    marshal_start() { return 127; }; marshal_check() { return 127; }; marshal_finish() { return 127; }
    marshal_hold_start() { :; }; marshal_hold_stop() { :; }; marshal_touch() { :; }; marshal_touch_run() { :; }
    marshal_override_audit() { [ -z "$1" ] || rm -f "$1"; }
  fi
fi

# The queue of the whole-suite runs (lib/suite_queue.sh): feature verify and release verify take a slot before their suite starts and give it back when it ends.
. "$(dirname "${BASH_SOURCE[0]}")/suite_queue.sh"

# g ARGS -> git -C REPO ARGS. In a dry run (QARGI_DRY=1, `--dry-run` of a verb) it passes only what is on the allow-list of dry_git_ok, which reads and never
# writes (GIT_OPTIONAL_LOCKS=0 keeps `status` from refreshing the index), and ends the verb with 70 on anything else, naming it (dry_deny): a dry path that reaches
# a writing git is a defect of the verb, found by tests/test_release_cut.sh. Outside a dry run it is plain git.
g() {
  if [ "${QARGI_DRY:-}" = 1 ]; then dry_go; dry_git_ok "$@" || dry_deny "git ${1:-}${2:+ $2}"; GIT_OPTIONAL_LOCKS=0 git -C "$REPO" "$@"; return; fi
  git -C "$REPO" "$@"
}
# ghq ARGS -> gh ARGS ($GH, else gh): the one way the verbs that have a dry run talk to GitHub. Outside a dry run it is plain gh; in one only the reading forms of
# dry_gh_ok pass and anything else (gh api too: a method cannot be told from the subcommand) ends the verb with 70.
ghq() {
  if [ "${QARGI_DRY:-}" = 1 ]; then dry_go; dry_gh_ok "$@" || dry_deny "gh ${1:-}${2:+ $2}"; fi
  "${GH:-gh}" "$@"
}
# dry_git_ok ARGS -> 0 when the git command (the arguments after `git -C REPO`) only reads. The subcommands that read, and these forms only: config --get and
# --get-all, remote get-url, branch --show-current and --list, tag --list, worktree list, symbolic-ref with one name and no value.
dry_git_ok() {
  local sub=${1:-} a n=0
  shift || true
  case $sub in
    rev-parse|rev-list|merge-base|log|show|diff|diff-tree|cat-file|ls-tree|for-each-ref|ls-remote|describe|name-rev|check-ref-format|status) return 0;;
    config) case ${1:-} in --get|--get-all) return 0;; esac; return 1;;
    remote) [ "${1:-}" = get-url ];;
    branch) case ${1:-} in --show-current|--list) return 0;; esac; return 1;;
    tag) [ "${1:-}" = --list ];;
    worktree) [ "${1:-}" = list ];;
    symbolic-ref) for a in "$@"; do case $a in -d|--delete|-m) return 1;; -*) ;; *) n=$((n + 1));; esac; done; [ "$n" = 1 ];;
    *) return 1;;
  esac
}
# dry_gh_ok ARGS -> 0 when the gh command only reads: auth status, repo view, pr view, pr list, pr checks, release view, release list (after a -R REPO or --repo REPO)
dry_gh_ok() {
  case ${1:-} in -R|--repo) [ $# -ge 2 ] || return 1; shift; shift;; --repo=*) shift;; esac
  case "${1:-} ${2:-}" in
    "auth status"|"repo view"|"pr view"|"pr list"|"pr checks"|"release view"|"release list") return 0;;
  esac
  return 1
}
# dry_deny WHAT -> a defect: the verb reached WHAT in a dry run, which ends with 70 (dry_void, lib/lib.sh)
dry_deny() {
  echo "qargi: defect: $1 was reached in a dry run (QARGI_DRY=1): a dry run changes nothing, so a git or gh command that is not on the allow-list (dry_git_ok, dry_gh_ok in lib/gitflow.sh) is refused; list it there only if it reads" >&2
  dry_void "$1"
}
# ---- the dry run of a verb (`--dry-run`: release start, release push and release fix --push). dry_on makes the verb one: QARGI_DRY=1 stops the helpers that write
# (dry_stop in lib/lib.sh and in the journal, intent, cut, move_ref and commit helpers here), g and ghq pass only what reads, and the verb's refusals are printed as
# they would be, with dry=1 first in the contract line's detail and counted; the last line of standard output says how many would refuse (dry_finish, from the exit
# trap), and the status is 0, or 1 when any would. A refusal ends the verb, as it would, except a check the call site declares independent (DRY_INDEP=1 at the call):
# that one is listed and the verb goes on, so several may be shown.
DRYN=0 DRY_INDEP='' DRY_ERR=2
dry_on() {
  export QARGI_DRY=1 GIT_OPTIONAL_LOCKS=0
  DRY_MARK=$(mktemp) || fail "could not make a temporary file, and a dry run does not start without one"
  exec {DRY_ERR}>&2 || DRY_ERR=2   # the exit trap may run inside a call whose standard error goes to /dev/null
  DRY_TRAP=1; trap 'exit 70' USR1; trap 'exit 130' INT; trap 'exit 143' TERM
  trap 'on_exit; [ "${PSF:-/dev/null}" = /dev/null ] || rm -f "$PSF"; dry_end' EXIT   # until the verb sets its own, which ends in dry_finish
}
# dry_end -> removes the mark of the dry run; a run that reached what it must not (dry_void) ends here with 70, whatever its status was
dry_end() {
  local said=''
  [ -n "$DRY_MARK" ] || return 0
  if [ ! -f "$DRY_MARK" ]; then said='a command whose name could not be kept'; elif [ -s "$DRY_MARK" ]; then said=$(head -n 1 "$DRY_MARK"); said=${said:-a command that gave no name}; fi
  rm -f -- "$DRY_MARK"; DRY_MARK=''
  [ -z "$said" ] || { echo "qargi: defect: the dry run is void, it reached $said: do not use what it printed" >&"$DRY_ERR"; exit 70; }
}
# refuse CODE key=value... -> lib/lib.sh's refuse, redefined for the verbs that source this file. REFUSE_MORE, when set before the call, is printed as one `  more: TEXT`
# line after the refusal's own lines: what is particular to this case (the commits, the route that fits); the contract line stays the first line. In a dry run (dry_on)
# the refusal is printed with dry=1 first in the detail of the contract line and counted, and it ends the verb unless DRY_INDEP is set. The lint of lib/refusal.py finds a
# raise by `refuse CODE` at the start of a command, so the code is written out at every call.
refuse() {
  local more=${REFUSE_MORE:-} text rc=0 first rest
  REFUSE_MORE=''
  text=$(_refusal refuse "$@" 2>&1) || rc=$?
  if [ "$rc" = 70 ]; then printf '%s\n' "$text" >&2; exit 70; fi
  if [ "${QARGI_DRY:-}" = 1 ]; then
    first=${text%%$'\n'*}; rest=${text#*$'\n'}
    if [[ $first == *'"detail":""'* ]]; then first=${first/'"detail":""'/'"detail":"dry=1"'}; else first=${first/'"detail":"'/'"detail":"dry=1 '}; fi
    text=$first$'\n'$rest
  fi
  printf '%s\n' "$text" >&2
  [ -z "$more" ] || printf '  more: %s\n' "$more" >&2
  if [ "${QARGI_DRY:-}" = 1 ] && [ -n "${DRY_INDEP:-}" ]; then DRYN=$((DRYN + 1)); return 0; fi
  exit "$rc"
}
# dry_finish STATUS -> in a dry run, the last line of standard output and the status of the verb (from the exit trap): a refusal that ended the verb (status 1) and the
# ones listed before it are what would refuse; a status other than 0 or 1 is a defect or a usage error and has no such line
dry_finish() {
  local n
  dry_end
  [ "${QARGI_DRY:-}" = 1 ] && [ "$1" -le 1 ] || return 0
  n=$((DRYN + $1))
  echo "dry-run: $n would refuse; nothing was changed"
  [ "$n" = 0 ] || exit 1
}
rec() { echo "$RDIR/$PROJ-${1//\//_}.json"; }   # branch -> the file that records its last full-suite run
sha_of() { g rev-parse -q --verify "refs/heads/$1" || true; }
# "SHA pass|fail" of the last whole-suite run of a branch, only if it ran the project's current test command. It also selects on verify.environment
# (SUITE_ENV_ID, empty when the setting is off): a set, changed or removed declaration, or a new launcher, makes earlier runs stale.
verified() { local f; f=$(rec "$1"); [ -f "$f" ] && jq -r --arg c "$TESTCMD" --arg e "${SUITE_ENV_ID:-}" 'select(.command == $c and (.environment.id // "") == $e) | .sha + " " + .result' "$f" 2>/dev/null; }

# remote_record_ok RECORD -> whether a record that counts by `verified` may be taken for what it says (RECORD is its JSON text): one of a run of this host may, and one of a run on
# another host (it has the member `remote`: qargi feature verify --on) while it still says, member for member, what the signed text in it says and the signature verifies under the
# suite signers of the project as they are now (qargi marshal signers add --suite). RR_HOST is the signer, empty for a run of this host; RR_WHY says why status 1
RR_HOST='' RR_WHY=''
remote_record_ok() {
  local o
  RR_HOST='' RR_WHY=''
  [ "$(jq -r 'has("remote")' <<<"$1" 2>/dev/null)" != false ] || return 0
  RR_HOST=$(jq -r '.remote.principal | strings | select(test("^[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}$"))' <<<"$1" 2>/dev/null); RR_HOST=${RR_HOST:-unnamed}
  o=$(python3 -I "$QARGI_TOOL/lib/suite_remote.py" record --file <(printf '%s' "$1") --signers "$DA_STATE/marshal/$PROJ.suite-signers" 2>/dev/null) || o='{}'
  [ "$(jq -r '.ok' <<<"$o" 2>/dev/null)" != true ] || return 0
  RR_WHY=$(jq -r '.why // "the record could not be checked"' <<<"$o" 2>/dev/null)
  return 1
}

# journal_ref REPO REF OLD NEW VERB -> appends one line to the lead's ref journal ($DA_STATE/ref-journal.jsonl) after a local
# branch or tag was created (OLD empty), moved or deleted (NEW empty) by one of qargi's own verbs. `qargi local verify` and
# `local clean` accept a change of a run's refs that this journal explains, and name the verb, so the changes the lead made while
# a run was out are not blamed on the executor. Append only, under flock; the guard (lib/guard.py) keeps an agent from writing it.
# A failure here is a warning, never a failure of the verb: the work is done, only a later `local verify` would then want the lead's
# changes explained. The call returns 0 then; a caller that must not claim a line it did not write passes the word strict (the 8th argument of journal_line, the 5th of journal_push) and gets the result of the append as
# the return status (release site does, for the push of the site branch). The one kind of line that no verb's own move stands behind is journal_reach's, below: the commits the lead made
# with git on a branch that a verb then deletes.
journal_ref() { journal_line "$1" "$2" "${3:-}" "${4:-}" "$5" ''; }
# journal_push REF OLD NEW VERB [STRICT] -> the same for a ref of origin that VERB just pushed (NEW empty: deleted there). The line also
# carries remote "origin" and the origin URL as url_key writes it, so the run of a repository URL finds it. OLD is what origin had
# (the remote-tracking ref after a fetch, or the live answer); when that was not so, the journal does not lead to origin's value
# and verify names the change: the safe side. It is called after the push that succeeded, by every verb that pushes (feature finish and push, release push, finish and
# site, branch prune), and by ref note after the lead's own push: a push that failed is not journaled, so no line explains a move that was not made, and journal_steps
# (lib/local.sh) reads the line from the start of a run on, like every other.
journal_push() {
  local u; u=$(g remote get-url origin 2>/dev/null) || u=''
  journal_line "$REPO" "$1" "${2:-}" "${3:-}" "$4" "$(url_key "$u")" '' "${5:-}"
}
# journal_line REPO REF OLD NEW VERB URL [WHY [STRICT]]: one line; with URL a ref of origin, with WHY the reason the lead gave (qargi ref record).
# With OLD "-" the steps are read from standard input, one "OLD NEW" a line, and one journal line is written for each, all of REF and with
# the same VERB, URL, WHY and time, appended together under one lock: the steps journal_reach writes (up to JOURNAL_REACH_MAX) cost one
# append, not one each, and no other writer's line comes between them. One line is the same with one step.
# What the append guarantees: under the lock every line is built first (a jq that fails part way writes none), and the journal then gets all of
# them, with the newline that ends the last one, by one write(2) of one buffer (python3's os.write, on a descriptor opened with O_APPEND). Not
# bash's printf: it hands its output to the file in blocks of 4 KB, one write each, so a batch of 500 lines was some 57 writes, and a reader or a
# crash between two of them saw part of the batch. A regular file takes the whole buffer in one write unless the disk is full or a signal
# interrupts it; the helper then writes the rest (a short write is the one case it loops), and a failure of a write is reported and not retried. So
# the batch is one write in every ordinary case, not an atomic one in every case: a crash or a full disk can still leave a cut-off last line, and
# the readers (journal_warn_bad, below, and lib/merged.py) skip such a line and say so. A journal that does not end in a newline (such a line) gets
# one first, in that same write, so the new lines never join the end of an old one into a line that is not JSON; the check is made under the lock.
# The batch is a mode of this function and not a function of its own on purpose, and the helper is a script in it and not a file beside this one:
# tests/test_release_cut.sh cuts journal_line out of this file with sed (from its name to the first line that is a lone closing brace) and runs it
# from another directory for the lock cases, with git_common and the lock helpers extracted from lib/lib.sh the same way.
journal_line() {
  dry_stop journal_line
  local repo ref=$2 verb=$5 zero=0000000000000000000000000000000000000000 f=${DA_STATE:-}/ref-journal.jsonl jrc=0
  if [ "${3:-}" != - ]; then journal_line "$1" "$2" - '' "$5" "$6" "${7:-}" "${8:-}" <<<"${3:-$zero} ${4:-$zero}"; return; fi
  repo=$(git_common "$1") && [ -n "${DA_STATE:-}" ] && case $ref in refs/heads/?*|refs/tags/?*) ;; *) false;; esac \
    && ( umask 077; lock_open9 "$f.lock"; flock 9 || exit 4; lock_ok 9 "$f.lock"
         lines=$(jq -Rc --arg at "$(now)" --argjson ep "$(date +%s)" --arg v "$verb" --arg p "${PROJ:-}" --arg r "$repo" \
           --arg ref "$ref" --arg by "$(id -un 2>/dev/null || echo unknown)@$(hostname 2>/dev/null || echo unknown)" \
           --arg u "$6" --arg w "${7:-}" \
           'select(length > 0) | (. / " ") as [$o, $n]
            | {at:$at, epoch:$ep, verb:$v, project:$p, repo:$r, ref:$ref, old:$o, new:$n, by:$by}
            + (if $u == "" then {} else {remote:"origin", url:$u} end) + (if $w == "" then {} else {why:$w} end)') || exit 1
         [ -n "$lines" ] || exit 0
         if [ -s "$f" ] && [ -n "$(tail -c 1 "$f")" ]; then lines=$'\n'$lines; fi
         printf '%s\n' "$lines" | python3 -I -c 'import os, sys
view = memoryview(sys.stdin.buffer.read())
try:
    fd = os.open(sys.argv[1], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    while view:
        n = os.write(fd, view)
        if n <= 0:
            raise OSError("write made no progress")
        view = view[n:]
    os.close(fd)
except OSError as e:
    sys.exit("qargi: " + str(e))' "$f" ) \
    || { jrc=$?; echo "qargi: warning: the ref journal could not be written for $ref ($verb)$([ "$jrc" != 4 ] || { command -v flock >/dev/null 2>&1 && echo ": flock on $f.lock failed" || echo ": the flock command (util-linux) is not installed"; }); a later 'qargi local verify' of a run prepared before this may not accept the change" >&2; }
  [ -z "${8:-}" ] || [ "$jrc" = 0 ]   # best effort for every caller; a caller that passes STRICT (not an environment variable: nothing a user exports changes it) gets the append's own result (release site says whether the push was journaled)
}
# journal_warn_bad FILE -> nothing, or one line on stderr (once in a process) when FILE, the ref journal, has a line that is not JSON: a write that was
# cut off, or an edit by hand. The readers of the journal skip such a line and read the others, so the one line is no reason to refuse every run; this says
# that a change it explained may be refused. lib/local.sh has the same function for its readers (it does not source this file); lib/merged.py says the same.
journal_warn_bad() {
  local n
  [ -z "${JOURNAL_BAD_WARNED:-}" ] && [ -f "${1:-}" ] || return 0
  n=$(jq -nR '[inputs | select(length > 0) | try (fromjson | empty) catch 1] | length' "$1" 2>/dev/null) || return 0
  [ "${n:-0}" -gt 0 ] || return 0
  JOURNAL_BAD_WARNED=1
  echo "qargi: warning: $n line$([ "$n" = 1 ] || echo s) of the ref journal $1 $([ "$n" = 1 ] && echo is || echo are) not JSON (a write that was cut off, or an edit by hand) and $([ "$n" = 1 ] && echo is || echo are) skipped: a change that line explained is not found, and qargi local verify may refuse a run for it" >&2
}
# journal_reach SIDE REF TIP VERB -> for a verb that deletes the branch REF (refs/heads/NAME; SIDE local: of the repository, remote: of origin)
# at TIP, called before it journals the deletion. The line of the deletion starts at TIP, and verify follows the journal from where a run's
# snapshot has the branch: a run prepared before the lead committed on the branch with git (in the worktree of `release fix` or of
# `feature start --worktree`: the fix of a release, the entries of a hotfix, a version file) or pushed it by hand has it at an earlier
# commit, and no verb moved the branch from there, so no line did. The verb takes the branch as it is at TIP on the lead's approval (it
# merged TIP, or found it merged), so it writes the steps the journal lacks: along the first-parent line of TIP, from the oldest commit
# the journal has the branch at (in its lines since the branch was last created or deleted) up to TIP, one line from a commit to the next
# wherever the journal has no line of that very step yet, each with VERB and a why that says git made the step. The journal then leads from
# every commit of that line the branch was at since then to TIP, and on to the deletion. A line that starts at the commit and goes elsewhere
# does not stand for the step: a verb journaled A -> B, the lead put the branch back at A with git and committed C there, and the branch is
# deleted at C. The step A -> C is written, so a run that had the branch at A finds the deletion; one that had it at B does not (B is not on
# the line any more, and nothing starts there).
# The walk is along first parents only: the commits the branch itself was at, one after the other. A commit that came in as the second parent of a
# merge is not on that line. When the lead pulled the branch by hand (a merge of origin's tip into the local one) and pushed the merge, origin's
# old tip is the merge's second parent: no step starts there, and a run that had origin's branch at it is refused. That fails closed, on purpose:
# a walk through second parents would take every commit ever merged into the branch for a place the branch was at.
# Nothing is written when the journal never had the branch (made by hand and not noted: qargi ref note) or when none of the commits it
# has the branch at is within JOURNAL_REACH_MAX commits of TIP on its first-parent line (the branch was rewritten by hand, the
# commit is behind a second parent, or TIP is further than that from what the journal has) or when the journal has a line that is not JSON
# (that line may be the creation or the deletion that bounds the branch's present life, so the steps could reach back into an earlier one; the
# other readers of the journal skip such a line, this one refuses to write from it): the deletion then explains only a run that
# had the branch at TIP, and one line on stderr says so, with the reason, because verify will refuse a run prepared while the branch was
# at another commit. A branch that is kept is brought up the same way, by journal_catchup, when the lead says so
# (`qargi release fix VER --record`) or when `release push` takes its head under a plan. Fail-soft, as journal_line is.
JOURNAL_REACH_MAX=500
journal_reach() {
  local side=$1 ref=$2 tip=$3 verb=$4 name=${2#refs/heads/}
  [ "$side" = local ] || name=origin/$name
  journal_catchup "$side" "$ref" "$tip" "$verb" || echo "note: the journal does not lead to ${tip:0:7}, where $name was deleted ($REACH_NONE): qargi local verify will refuse a run prepared earlier, while $name was at another commit" >&2
  return 0
}
# journal_catchup SIDE REF TIP VERB -> the body of journal_reach, for a branch that stays: writes the steps the journal lacks (journal_reach_scan), along the first-parent line of TIP,
# each with VERB and the why below, so a run prepared before the commits made with git still verifies. Returns 0 (REACH_STEPS holds what was written, empty when the journal led to
# TIP already) or 1 with nothing written and REACH_NONE saying why the journal cannot be brought to TIP (journal_reach's reasons).
journal_catchup() {
  local side=$1 ref=$2 tip=$3 verb=$4
  local why='a commit made on the branch with git; the verb took the branch with it'   # journal_steps (lib/local.sh) knows these steps by this text: keep the two the same
  journal_reach_scan "$side" "$ref" "$tip"
  [ -z "$REACH_NONE" ] || return 1
  [ "${#REACH_STEPS[@]}" = 0 ] || printf '%s\n' "${REACH_STEPS[@]}" | journal_line "$REPO" "$ref" - '' "$verb" "$REACH_URL" "$why"
  return 0
}
# journal_reach_plan SIDE REF TIP [INDENT] -> for the plan of a verb that will delete the branch REF at TIP: one line with the number of commits
# made with git that journal_reach will journal for it and their range (from the commit the first step starts at to the one the last step
# ends at); or, where journal_reach will note that the journal does not lead to TIP and write no step, one line that says so with the same reason, so a
# lead who prepared a run earlier reads before the approval that verify will refuse it; nothing when the journal leads to TIP already. Reads only. The
# plan token does not cover the line and need not: it covers TIP, and the steps follow from TIP and the journal.
journal_reach_plan() {
  local name=${2#refs/heads/} n last
  [ "$1" = local ] || name=origin/$name
  journal_reach_scan "$1" "$2" "$3"
  if [ -n "$REACH_NONE" ]; then
    echo "${4:-  }journal: no step will be journaled for $name: the journal does not lead to ${3:0:7} ($REACH_NONE): qargi local verify will refuse a run prepared earlier, while $name was at another commit"
    return 0
  fi
  n=${#REACH_STEPS[@]}; [ "$n" -gt 0 ] || return 0
  last=${REACH_STEPS[n - 1]##* }
  echo "${4:-  }journal: takes $n commit$([ "$n" = 1 ] || echo s) made with git on $name (${REACH_STEPS[0]:0:7}..${last:0:7}): journaled with the deletion, so a run prepared before $([ "$n" = 1 ] && echo it || echo them) still verifies"
}
# journal_reach_scan SIDE REF TIP -> what journal_reach has to write, read from the journal and the repository; nothing is changed. REACH_STEPS:
# the steps the journal lacks, "OLD NEW" each, oldest first (empty when the journal leads to TIP already). REACH_URL: for SIDE remote, origin's
# URL as url_key writes it. REACH_NONE: empty, or why no step can lead to TIP (the cases above, a journal with a line that is not JSON, and a TIP that is not in the repository).
# All three are empty when there is nothing to say: no state directory, a TIP that is no object name, SIDE remote without an origin.
journal_reach_scan() {
  local side=$1 ref=$2 tip=$3 f=${DA_STATE:-}/ref-journal.jsonl zero=0000000000000000000000000000000000000000 rp rs o n i=-1 j
  local -A step=() known=()
  local chain=()
  REACH_STEPS=() REACH_URL='' REACH_NONE=''
  [ -n "${DA_STATE:-}" ] && [[ $tip =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]] || return 0
  rp=$(git_common "$REPO") || { REACH_NONE="cannot resolve the common git directory"; return 0; }
  rs=$(journal_old_keys "$REPO") || rs='[]'   # the lines of the older form of this repository count as its own: steps they hold are not written again
  if [ "$side" = remote ]; then o=$(g remote get-url origin 2>/dev/null) || return 0; REACH_URL=$(url_key "$o"); [ -n "$REACH_URL" ] || return 0; fi
  # the lines of this branch on this side since it was last created (that line included) or deleted: OLD and NEW of each
  if [ -f "$f" ]; then
    journal_warn_bad "$f"
    # Fail closed: the other readers skip a line that is not JSON, because it explains no change and the run is refused for it. Here a skipped
    # line is not safe: it may be the line that created or deleted this branch, and without it the lines of an earlier life of the branch
    # (before that deletion) would be read as this one's, and the steps written from them would reach back to a commit the branch had then.
    # So with a line that cannot be read no step is written, and the note says why (an unreadable journal counts as a bad line).
    if [ "$(jq -nR '[inputs | select(length > 0) | try (fromjson | empty) catch 1] | length' "$f" 2>/dev/null)" != 0 ]; then
      REACH_NONE="the ref journal has a line that is not JSON, which may be the creation or the deletion of a branch of this name, so the lines that can be read are not enough to say where it was; remove or repair that line"
      return 0
    fi
    while read -r o n; do
      [ "$o" = "$zero" ] || known[$o]=1
      [ "$n" = "$zero" ] || known[$n]=1
      step["$o $n"]=1
    done < <(jq -nRr --arg r "$rp" --argjson rs "$rs" --arg u "$REACH_URL" --arg side "$side" --arg ref "$ref" --arg z "$zero" "$JOURNAL_REPO_JQ"'
      [ inputs | fromjson? | select(type == "object" and .ref == $ref and (.old | type) == "string" and (.new | type) == "string"
          and (if $side == "remote" then .remote == "origin" and (repo_here($r; $rs) or .url == $u) else (has("remote") | not) and repo_here($r; $rs) end)) ] as $e
      | ([ range(0; $e | length) | select($e[.].old == $z or $e[.].new == $z) | if $e[.].old == $z then . else . + 1 end ] | last // 0) as $s
      | $e[$s:][] | select((.old + .new) | test("^[0-9a-f]+$")) | .old + " " + .new' "$f" 2>/dev/null)
  fi
  if [ "${#known[@]}" = 0 ]; then
    if [ "$side" = local ]; then REACH_NONE="the journal has no line of it: it was made by hand and not noted with qargi ref note"
    else REACH_NONE="the journal has no line of it: it was pushed by hand, or by an agent, and not noted with qargi ref note"; fi
    return 0
  fi
  mapfile -t chain < <(g rev-list --first-parent --max-count="$((JOURNAL_REACH_MAX + 1))" "$tip" 2>/dev/null)
  for j in "${!chain[@]}"; do [ -z "${known[${chain[$j]}]:-}" ] || i=$j; done
  if [ "$i" -lt 0 ]; then
    if [ "${#chain[@]}" = 0 ]; then REACH_NONE="its tip is not a commit of this repository"
    elif [ "${#chain[@]}" -gt "$JOURNAL_REACH_MAX" ]; then REACH_NONE="no commit the journal has it at is within $JOURNAL_REACH_MAX commits of its tip on its first-parent line"
    else REACH_NONE="no commit the journal has it at is on its first-parent line: it was rewritten by hand, or a merge made by hand left that commit behind a second parent"; fi
    return 0
  fi
  for ((j = i; j >= 1; j--)); do
    [ -n "${step["${chain[$j]} ${chain[$((j - 1))]}"]:-}" ] || REACH_STEPS+=("${chain[$j]} ${chain[$((j - 1))]}")
  done
  return 0
}
# remote_was BRANCH -> what origin had for BRANCH as far as this repository knows: the remote-tracking ref (current after a fetch)
remote_was() { g rev-parse -q --verify "refs/remotes/origin/$1" 2>/dev/null || true; }
branch_exists() { [ -n "$(sha_of "$1")" ]; }
# task_check_box -> the sandbox profile of the project's task checks (empty: the built-in one), with the sha256 the owner approved: NAME@SHA256
task_check_box() { jq -r '(.task_check? // {}) | objects | (.sandbox // "") + (if .sandbox_sha256 then "@" + .sandbox_sha256 else "" end)' "$af"; }
TC_NOTES='' TC_REPLACED=''
# task_check_rows TARGET HEAD BRANCH [KIND] -> TC_CODE and TC_LINES, a line for each run whose work the merge of HEAD (BRANCH) into TARGET brings in without a passing
# task check (docs/flow/task-check.md), TC_RUNS their names, TC_N how many. TC_CODE is task-check-failed when one of them failed. TC_NOTES: the checks the lead named; TC_REPLACED: set when one is in the place of another
task_check_rows() {
  local out rc=0 kind run br why sb
  sb=$(task_check_box) || fail "could not read task_check.sandbox of $PROJ"
  TC_CODE='' TC_LINES='' TC_RUNS='' TC_N=0 TC_NOTES='' TC_REPLACED=''
  out=$(python3 -I "$QARGI_TOOL/lib/task_check.py" gate --repo "$REPO" --target "$1" --head "$2" --branch "$3" --project "$PROJ" --sandbox "$sb" --kind "${4:-}" </dev/null 2>&1) || rc=$?
  case $rc:$out in 0:) return 0;; [01]:*) ;; *) fail "the task checks could not be read (${out#qargi: }); nothing was changed";; esac
  while IFS=$'\t' read -r kind run br why; do
    case $kind in
      note|earlier|replaced) [ "$kind" != replaced ] || TC_REPLACED=1; TC_NOTES+="  $run ($br): $why"$'\n'; continue;;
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
  local kind=''
  case $1 in *" merge") kind=merge;; release*) kind=release;; esac
  task_check_rows "$2" "$3" "$4" "$kind"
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

# remote_tip BRANCH -> RSTATE and RTIP, RWHY: asks the live remote (git ls-remote, bounded by QARGI_REMOTE_TIMEOUT, 10s) what
# refs/heads/BRANCH is there, because the remote-tracking refs are as old as the last fetch. RSTATE is none (no origin),
# found (RTIP), absent, or unchecked (RWHY says why). It never fails and never prompts.
remote_tip() {
  local out rc
  RSTATE=none RTIP='' RWHY=''
  g remote get-url origin >/dev/null 2>&1 || return 0
  command -v timeout >/dev/null 2>&1 || { RSTATE=unchecked RWHY="no timeout command to bound the check"; return 0; }
  out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote origin "refs/heads/$1" 2>&1) && rc=0 || rc=$?
  if [ "$rc" = 124 ]; then RSTATE=unchecked RWHY="no answer from origin within ${QARGI_REMOTE_TIMEOUT:-10}s"; return 0; fi
  if [ "$rc" != 0 ]; then RSTATE=unchecked RWHY=$(printf '%s' "$out" | grep -v '^[[:space:]]*$' | head -1 | cut -c1-120); RWHY=${RWHY:-"git ls-remote failed"}; return 0; fi
  RTIP=$(printf '%s\n' "$out" | awk -v r="refs/heads/$1" '$2 == r {print $1; exit}')
  if [ -n "$RTIP" ]; then RSTATE=found; else RSTATE=absent; fi
}
# origin_push_differs -> 0 when a push to origin goes elsewhere than its fetch: the push addresses (git remote get-url --push --all origin, every
# address git push sends to: remote.origin.pushurl, url.X.pushInsteadOf, else every remote.origin.url) are not exactly the one fetch address (git
# remote get-url origin: the first remote.origin.url, the only one git fetch and git ls-remote ask). An origin with a second url and no pushurl
# (git remote set-url --add) pushes to both and is asked at the first only, so it differs. 1 when they are the same, or without an origin.
origin_push_differs() {
  local f p
  g remote get-url origin >/dev/null 2>&1 || return 1
  f=$(g remote get-url origin 2>/dev/null); p=$(g remote get-url --push --all origin 2>/dev/null | LC_ALL=C sort -u)
  [ "$f" != "$p" ]
}
# push_tip BRANCH -> RSTATE, RTIP and RWHY as remote_tip sets them, for the repositories a push to origin goes to. When origin pushes where it fetches
# (origin_push_differs fails), it is remote_tip. Otherwise each push address is asked live (git ls-remote, bounded like remote_tip) through a remote that
# only that command knows, defined in the environment of a subshell (GIT_CONFIG_COUNT, set with export), so the address and its credentials are in no
# process's argument list; the fetch address is asked only when it is a push address too (a second url), since the push goes nowhere else. RSTATE is found when every push address has
# refs/heads/BRANCH, and RTIP is then the tip they agree on, else their common ancestor (git merge-base --octopus) when this repository has every tip
# (else a tip it lacks, which the caller does not find here): nothing reachable from RTIP is sent to any of them. absent when one has no BRANCH, or
# their tips have no common ancestor; unchecked (RWHY) when one cannot be asked: no answer, an error, or url.X.insteadOf rewriting the address once
# more for a question, which the push does not do, so the repository asked would not be the one pushed to. RWHY never holds an address. Replace
# objects are off for what it reads here, as in the scan: a replace ref could make a tip seem present or move the common ancestor.
push_tip() {
  local u n name asked out rc tip
  local -a urls tips=()
  origin_push_differs || { remote_tip "$1"; return 0; }
  RSTATE=unchecked RTIP='' RWHY=''
  command -v timeout >/dev/null 2>&1 || { RWHY="no timeout command to bound the check"; return 0; }
  mapfile -t urls < <(g remote get-url --push --all origin 2>/dev/null | LC_ALL=C sort -u)
  [ "${#urls[@]}" -gt 0 ] || { RWHY="origin has no push address"; return 0; }
  n=${GIT_CONFIG_COUNT:-0}; [[ $n =~ ^[0-9]+$ ]] || n=0
  name=qargi-push-dest-$$
  for u in "${urls[@]}"; do
    asked=$(export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=$((n + 1)) "GIT_CONFIG_KEY_$n=remote.$name.url" "GIT_CONFIG_VALUE_$n=$u"
            git -C "$REPO" ls-remote --get-url "$name" 2>/dev/null </dev/null) || asked=''
    [ "$asked" = "$u" ] || { RWHY="a push address of origin is rewritten once more by url.*.insteadOf for a question, so the repository the push goes to cannot be asked"; return 0; }
    out=$(export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=$((n + 1)) "GIT_CONFIG_KEY_$n=remote.$name.url" "GIT_CONFIG_VALUE_$n=$u"
          timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote "$name" "refs/heads/$1" 2>/dev/null </dev/null) && rc=0 || rc=$?
    if [ "$rc" = 124 ]; then RWHY="no answer from a push address of origin within ${QARGI_REMOTE_TIMEOUT:-10}s"; return 0; fi
    if [ "$rc" != 0 ]; then RWHY="a push address of origin could not be asked (git ls-remote exited $rc)"; return 0; fi
    tip=$(printf '%s\n' "$out" | awk -v r="refs/heads/$1" '$2 == r {print $1; exit}')
    [ -n "$tip" ] || { RSTATE=absent; return 0; }
    tips+=("$tip")
  done
  RSTATE=found RTIP=${tips[0]}
  for tip in "${tips[@]}"; do
    [ "$tip" = "${tips[0]}" ] || { RTIP=''; break; }
  done
  [ -z "$RTIP" ] || return 0
  for tip in "${tips[@]}"; do
    GIT_NO_REPLACE_OBJECTS=1 g cat-file -e "$tip^{commit}" 2>/dev/null || { RTIP=$tip; return 0; }
  done
  RTIP=$(GIT_NO_REPLACE_OBJECTS=1 g merge-base --octopus "${tips[@]}" 2>/dev/null | head -n 1)
  [ -n "$RTIP" ] || RSTATE=absent
}
# remote_report BRANCH: one line saying where the branch is on the live origin next to the local tip (nothing without an origin)
remote_report() {
  local b=$1 l n m
  remote_tip "$b"; l=$(sha_of "$b")
  case $RSTATE in
    none) ;;
    unchecked) echo "  origin $b: remote not checked ($RWHY)";;
    absent) echo "  origin $b: not on origin${l:+ (local ${l:0:7})}";;
    found)
      if [ -z "$l" ]; then echo "  origin $b: remote ${RTIP:0:7}, no local branch"
      elif [ "$l" = "$RTIP" ]; then echo "  origin $b: remote ${RTIP:0:7}, local ${l:0:7} (same)"
      elif g cat-file -e "$RTIP^{commit}" 2>/dev/null; then
        n=$(g rev-list --count "$RTIP..$l"); m=$(g rev-list --count "$l..$RTIP")
        echo "  origin $b: remote ${RTIP:0:7}, local ${l:0:7} (local is $n ahead, $m behind)"
      else echo "  origin $b: remote ${RTIP:0:7}, local ${l:0:7} (differ; the remote tip is not fetched yet)"; fi;;
  esac
}
# changelog_check REF -> with the answer release.changelog.numbered true: 0 when CHANGELOG.md at REF has no duplicate item number under the
# unreleased heading, 1 when it has (the report is printed, see lib/changelog_numbers.py). 0 without the answer, without a CHANGELOG.md at REF
# or without the heading: nothing to check.
changelog_check() {
  local tmp out rc=0
  jq -e '(.release? // {}).changelog.numbered == true' "$af" >/dev/null 2>&1 || return 0
  g cat-file -e "$1:CHANGELOG.md" 2>/dev/null || return 0
  tmp=$(mktemp -d "$DA_STATE/.changelog.XXXXXX") || return 0
  g show "$1:CHANGELOG.md" > "$tmp/CHANGELOG.md" 2>/dev/null
  out=$(python3 -I "$(dirname "${BASH_SOURCE[0]}")/changelog_numbers.py" renumber "$tmp/CHANGELOG.md" "$af" --check 2>/dev/null) || rc=$?
  rm -rf "$tmp"
  [ "$rc" = 1 ] || return 0
  printf '%s\n' "$out"
  return 1
}

WT=''
cleanup() {
  [ -z "$WT" ] || { if [ "$WT" = "${BUMPWT:-}" ]; then bump_cleanup; else [ "${QARGI_DRY:-}" = 1 ] || g worktree remove --force "$WT" >/dev/null 2>&1 || true; rm_checkout "$WT" || true; WT=''; fi; }
}
# rm_checkout DIR -> DIR, a temporary checkout, is gone, also when a program that ran in it left directories nobody may write to (rm -rf stops at those); status 1, with a
# warning that names it, when it could not be removed
rm_checkout() {
  rm -rf -- "$1" 2>/dev/null && return 0
  find "$1" -type d ! -perm -700 -exec chmod u+rwx {} \; 2>/dev/null
  rm -rf -- "$1" 2>/dev/null && return 0
  echo "qargi: warning: the temporary checkout $1 could not be removed (what ran in it left something this user may not remove): remove it by hand" >&2
  return 1
}
# bump_worktree COMMIT -> WT: a detached temporary worktree there, made with git directly, not through g: the one declared exception of a dry run (QARGI_DRY=1),
# for the verb whose plan already builds its commit in a worktree (release start). It is the only such caller. BUMPWT names the worktree before git is asked to
# make it, so the verb's exit trap (bump_cleanup, from rel_exit, which also runs on INT and TERM) removes whatever a refusal or an interrupt leaves, and the list
# of .git/worktrees is what it was.
BUMPWT=''
bump_worktree() {
  WT=$(mktemp -d "$DA_STATE/release-wt.XXXXXX") || fail "could not make a temporary directory for the worktree of $1"
  BUMPWT=$WT
  git -C "$REPO" worktree add -q --detach "$WT" "$1" 2>/dev/null || { bump_cleanup; WT=''; fail "could not make a temporary worktree of $1"; }
}
# bump_cleanup -> removes the worktree of bump_worktree (git worktree remove --force, then git worktree prune) and its directory; safe to call twice
bump_cleanup() {
  [ -z "$BUMPWT" ] || { git -C "$REPO" worktree remove --force "$BUMPWT" >/dev/null 2>&1 || true; rm -rf "$BUMPWT"; git -C "$REPO" worktree prune >/dev/null 2>&1 || true; }
  [ "$WT" != "$BUMPWT" ] || WT=''
  BUMPWT=''
}
# busy_begin KIND NAME / busy_end: a whole-suite run is in progress. The pid file $DA_STATE/busy/PROJECT.KIND.NAME.pid is what
# `qargi lead compact-check` reads (a live pid: not now); busy_end and the EXIT trap remove it, and a file whose pid is gone is ignored.
BUSY=''
busy_begin() { mkdir -p "$DA_STATE/busy" 2>/dev/null; BUSY=$DA_STATE/busy/$PROJ.$1.${2//\//_}.pid; echo "$$" > "$BUSY" 2>/dev/null || BUSY=''; }
busy_end() { # the mark is removed when it is this run's own: a second run of the same name (verify.environment off) writes its pid over it while the first still runs
  [ -z "$BUSY" ] || { [ "$(cat "$BUSY" 2>/dev/null)" != "$$" ] || rm -f "$BUSY"; }
  BUSY=''
}
# busy_same_refuse KIND NAME: with verify.environment on, a second whole-suite run of the same KIND and NAME while the first is alive is refused, before anything is made
# or claimed: the two would share one directory for the reports of the launcher (run_suite_logged), and the second would delete the first's reports, so the first could
# end on a refusal code that is not its own. It reads the pid file busy_begin writes, which the verbs write right after the launcher's attempt (before the worktree, the
# warning of the other runs and the wait in the queue of the whole-suite runs, so a verify that waits for the slot is covered) and remove when they end: a second verify started
# during the launcher's attempt (a moment) is not refused, and this window is not closed. A mark whose pid is
# alive but is no verify (a pid reused after a verify died without its EXIT trap) refuses too, so the message names the file to remove. With the setting off nothing changes (the two runs share the log, as they always did, and other_runs_warning says so).
busy_same_refuse() {
  local f=$DA_STATE/busy/$PROJ.$1.${2//\//_}.pid pid
  [ -n "${SUITE_ENV:-}" ] && [ -f "$f" ] || return 0
  pid=$(cat "$f" 2>/dev/null) || return 0
  case $pid in ''|*[!0-9]*) return 0;; esac
  [ "$pid" != "$$" ] || return 0
  kill -0 "$pid" 2>/dev/null || return 0
  die "another $1 of $2 is running (pid $pid, busy mark $f): with verify.environment the two runs would share one directory for the reports of the launcher, and the second would delete the first's. Wait for it to end (if pid $pid is no qargi verify, the mark is stale: remove $f). Nothing was run"
}
# lead_advice [--feature NAME]: the one line of the stage verbs (feature finish, the last merge of a feature, release finish, marshal handoff):
# the lead's context in use and whether a compact is safe now (lib/lead_usage.py). Fail-soft: it never changes the status of the verb.
lead_advice() {
  pymod lead_usage advice --state "$DA_STATE" --conf "$DA_CONF" --project "${PROJ:-}" "$@" 2>/dev/null || true
}
on_exit() { squeue_release; history_end interrupted; marshal_hold_stop; busy_end; cleanup; intent_unlock; }
trap on_exit EXIT   # the lease renewer never outlives the verb, whatever way it ended
worktree() { # commit-ish [DIR] -> a detached temporary worktree there (WT): DIR when the caller has chosen the path (nothing may be there yet), else a new name
  if [ -n "${2:-}" ]; then WT=$2; mkdir -m 700 -- "$WT" || { WT=''; fail "could not make the directory $2 for a temporary worktree of $1"; }
  else WT=$(mktemp -d "$DA_STATE/release-wt.XXXXXX"); fi
  # This detached-worktree helper has these callers: feature verify, release verify, the release preflight and finish_check, the release site build, the join of master's history (release.sh) and merge_step (the merge of the finishing and syncing verbs).
  # Other worktrees (feature start, bump and asset worktrees, review) are made with plain git worktree add, and the git merge of merge_step itself runs with the repository's replace objects (feature finish compares the tree it made).
  # Without git's replace objects: a replacement of a blob or a tree below the root changes the bytes checked out while the commit's own tree id stays the same.
  GIT_NO_REPLACE_OBJECTS=1 g worktree add -q --detach "$WT" "$1" 2>/dev/null || { rm -rf "$WT"; WT=''; die "could not make a temporary worktree of $1"; }
}
held() { g worktree list --porcelain | awk -v b="refs/heads/$1" '/^worktree /{w=substr($0,10)} $1=="branch" && $2==b {print w}' | head -1; }
need_free() { # BRANCH... -> dies when one is checked out anywhere; for the project's main checkout it names the parking branch
  local b w hint
  for b in "$@"; do
    w=$(held "$b"); [ -z "$w" ] && continue
    if [ "$(readlink -f "$w")" = "$(readlink -f "$REPO")" ]; then
      if branch_exists "${PARK:-scratch}"; then hint="git -C $w switch ${PARK:-scratch}, then qargi feature park"; else hint="git -C $w switch -c ${PARK:-scratch} develop"; fi
      die "$b is checked out in $w, the project's main checkout: leave it on the parking branch (answers repo.parking_branch): $hint (qargi moves $b without touching a working tree)"
    fi
    die "$b is checked out in $w: check out another branch there first, for example git -C $w checkout --detach (qargi moves $b without touching a working tree)"
  done
}
# Worktrees. qargi makes them under the root (answers worktrees.root, default <state>/worktrees/<project>), one per branch at ROOT/<branch>
# (feature start --worktree), so every worktree of the project is found in one place.
wt_path() { readlink -f -m -- "$1"; }
wt_in_root() { case $(wt_path "$1") in "$(wt_path "$WT_ROOT")"/*) return 0;; esac; return 1; }   # PATH is under the root
# wt_of BRANCH -> the worktree holding BRANCH, only when it is under the root (a worktree qargi made); nothing otherwise
wt_of() { local w; w=$(held "$1"); [ -n "$w" ] && wt_in_root "$w" && echo "$w"; return 0; }
# need_free_wt BRANCH -> like need_free, but a clean worktree under the root may hold it (it is brought up to date by wt_follow); a dirty one dies
need_free_wt() {
  local w; w=$(wt_of "$1")
  if [ -n "$w" ]; then
    ! wt_dirty "$w" >/dev/null || die "$1 is checked out in $w, which has uncommitted changes: commit or discard them there first"
    return 0
  fi
  need_free "$1"
}
# wt_dirty WORKTREE -> 0 with the reason when it has uncommitted changes, which may be the files that a removal cut off half way deleted. Without a .git file git would answer
# for a repository above the directory: such a worktree is not dirty but stuck (wt_torn)
wt_dirty() { [ -e "$1/.git" ] && [ -n "$(git -C "$1" status --porcelain 2>/dev/null)" ] || return 1; echo "it has uncommitted changes, or a removal of it was cut off and had deleted files (git status in it lists them, git restore FILE brings one back)"; }
# wt_follow BRANCH NEW -> after BRANCH moved to NEW by update-ref: the clean worktree under the root that holds it is brought along
wt_follow() { local w; w=$(wt_of "$1"); [ -z "$w" ] || { ! wt_torn "$w" >/dev/null && git -C "$w" reset -q --hard "$2"; } || echo "qargi: warning: could not bring the worktree $w up to date with $1" >&2; }
# wt_torn WORKTREE -> 0 with the reason, and the way back that loses nothing, when git does not know the directory as a worktree although the repository lists it. One
# whose directory is gone is not: git removes it from the list, and nothing can be lost
wt_torn() {
  local r; r=$(printf %q "$REPO")
  if [ ! -e "$1" ]; then return 1
  elif [ ! -e "$1/.git" ]; then echo "its .git file is gone, as after a removal that was cut off, so git can say nothing of the files in it (git -C $r worktree repair writes it again and deletes nothing)"
  elif ! git -C "$1" rev-parse --absolute-git-dir >/dev/null 2>&1; then echo "its .git file does not lead to the repository (git -C $r worktree repair writes it again and deletes nothing)"
  else return 1; fi
}
# wt_stuck WORKTREE -> 0 with the reason, and what clears it, when git would not remove the worktree, or would take another worktree of the repository with it. Asked before a removal:
# one that fails half way has deleted files already
wt_stuck() {
  local l d in='' q; q=$(printf %q "$1")
  ! wt_torn "$1" || return 0
  while IFS= read -r l; do
    case $l in
      "worktree $1") in=1;;
      "worktree $1/"*) d=${l#worktree }; in=''; [ ! -e "$d" ] || { echo "another worktree of the repository lies in it: $d (git worktree move takes it out)"; return 0; };;
      "worktree "*) in='';;
      locked*) [ -z "$in" ] || { echo "it is locked (git worktree unlock $q unlocks it)"; return 0; };;
    esac
  done < <(g worktree list --porcelain)
  if d=$(git -C "$1" rev-parse --absolute-git-dir 2>/dev/null) && [ -d "$d/modules" ]; then d=1; else
    d=''; while IFS= read -r -d '' l; do [ ! -e "$1/$l/.git" ] || d=1; done < <(git -C "$1" ls-files -s -z 2>/dev/null | sed -zn 's/^160000 [^\t]*\t//p')
  fi
  [ -z "$d" ] || { echo "a submodule is checked out in it, and git removes such a worktree only by force (git worktree remove --force $q removes it, and nothing in it is archived)"; return 0; }
  # a directory that cannot be read is left to wt_files, whose reason says more
  d=$(find "$1" -type d -readable -executable ! -writable ! -empty -print -quit 2>/dev/null); [ -n "$d" ] || [ -w "$(dirname "$1")" ] || d=$(dirname "$1")
  [ -z "$d" ] || { echo "nothing can be deleted in $d (chmod u+w $(printf %q "$d") allows it)"; return 0; }
  return 1
}
# wt_drop BRANCH [WORKTREE] -> 0 when no worktree under the root holds BRANCH any more, so the branch may be deleted; 1 with the reason in WT_WHY when it is still there. It is clean
# (need_free_wt). It keeps its branch until it is gone: a detached one that stays would belong to nothing. WORKTREE: the caller has just asked wt_count, so nothing comes between the count and the removal
WT_WHY=''
wt_drop() {
  local w=${2:-} said
  [ -n "$w" ] || { w=$(wt_of "$1"); [ -n "$w" ] || return 0; ! WT_WHY=$(wt_stuck "$w") || return 1; }
  if said=$(g worktree remove "$w" 2>&1); then echo "removed the worktree $w"; rmdir -p "$(dirname "$w")" 2>/dev/null || true; return 0; fi
  WT_WHY="git did not remove it: ${said%%$'\n'*}"
  [ "$(wt_of "$1")" = "$w" ] || WT_WHY+="; what is left of it is no worktree any more, and is yours to delete"
  return 1
}
# wt_files WORKTREE -> the files the removal would drop unseen: untracked, ignored, assume-unchanged, skip-worktree. 1, with git's reason, when git says that it left something out: it
# skips a directory it cannot open, and still exits 0
wt_files() {
  local said
  { said=$({ LC_ALL=C git -C "$1" ls-files -z --others && LC_ALL=C git -C "$1" ls-files -z -v | sed -zn 's/^[a-zS] //p'; } 2>&1 >&3); } 3>&1 && [ -z "$said" ] && return 0
  echo "not archived: git cannot list its files: ${said%%$'\n'*}" >&2; return 1
}
# wt_said TEXT -> the reason why not, of what wt_files and lib/run_archive.py said together
wt_said() { local l; l=$(grep -m1 '^not archived: ' <<<"$1") || l="not archived: ${1%%$'\n'*}"; echo "$l"; }
# wt_count WORKTREE -> "FILES BYTES STAMP" of them; 1 with the reason when the worktree cannot go: wt_stuck, or files that cannot be archived
wt_count() { local out; [ -e "$1" ] || { echo "its directory is gone (git -C $(printf %q "$REPO") worktree prune takes it off the list)"; return 1; }; ! wt_stuck "$1" || return 1; out=$(set -o pipefail; { wt_files "$1" | python3 -I "$QARGI_TOOL/lib/run_archive.py" count "$1"; } 2>&1) || { out=$(wt_said "$out"); echo "its ignored or untracked files cannot be archived: ${out#not archived: }"; return 1; }; echo "$out"; }
# wt_archive BRANCH WORKTREE COUNTED AUDIT-VERB -> 0 when the worktree may go: the files wt_count counted for the plan are in an archive and are still the same. Else the reason, and 1
wt_archive() {
  local out n=${3%% *} name=worktree-${1//[!A-Za-z0-9._-]/-}
  if [ "$n" != 0 ]; then
    out=$(set -o pipefail; { wt_files "$2" | python3 -I "$QARGI_TOOL/lib/run_archive.py" files "$DA_STATE" "${name:0:120}" "$2"; } 2>&1) || { wt_said "$out"; return 1; }
    if [[ $out = "archive "* ]]; then
      out=${out%%$'\n'*}; out=${out#archive }; out=${out% *}; out=${out% *}
      ( audit_log "$4" "$PROJ $1: $n ignored or untracked file(s) of $2 archived to $out; removing it" ) || { echo "the audit log could not be written"; return 1; }
      echo "archived the $n ignored or untracked file(s) of $2: $out (tar -xzf $(printf %q "$out") -C AN-EMPTY-DIRECTORY unpacks them)" >&2
    fi
  fi
  out=$(wt_count "$2") || { echo "$out"; return 1; }
  [ "$out" = "$3" ] || { echo "its ignored or untracked files changed since the plan"; return 1; }
}
wt_kept_line() { local n b; read -r n b _ <<<"$1"; [ "${n:-0}" = 0 ] || echo "$n ignored or untracked file(s) in it, $b bytes, are archived first"; }
# wt_outside_report -> a line for each worktree of the project that is not under the root, with the git worktree move that fixes it. Not
# reported: the main checkout, any worktree inside it (the agent runtime makes its own there; qargi never does, validate forbids a root
# inside the repository) and qargi's temporary worktrees under the state directory.
wt_outside_report() {
  local w first=1 b
  while IFS=$'\t' read -r w b; do
    if [ -n "$first" ]; then first=''; continue; fi
    wt_in_root "$w" && continue
    case $(wt_path "$w") in "$(wt_path "$REPO")"/*) continue;; "$(wt_path "$DA_STATE")"/*) continue;; esac
    echo "worktree outside the root: $w (${b:-detached}): mkdir -p $(dirname "$WT_ROOT/${b:-$(basename "$w")}") && git worktree move $w $WT_ROOT/${b:-$(basename "$w")}"
  done < <(g worktree list --porcelain | awk '/^worktree /{if (w != "") print w "\t" b; w=substr($0,10); b=""} $1=="branch"{b=$2; sub("^refs/heads/","",b)} END{if (w != "") print w "\t" b}')
}
# push_feature BRANCH VERB -> pushes a feature branch the flow just created or moved, as the answers branches.push_features say: never (the
# default), when-shared (only when origin already has the branch: it is live-checked) or always. A plain push, never forced; a failure
# is a warning. Nothing but a feature branch is pushed here (develop and master keep their plans and tokens). The commit pushed is the one
# the secret scan passed (push_secret_scan, from origin's tip of the branch, else of develop): a scan that does not pass refuses
# (push-secret-scan, exit 1) after VERB's own work, and nothing is pushed.
push_feature() {
  case ${PUSH_FEATURES:-never} in never) return 0;; when-shared|always) ;; *) return 0;; esac
  local was tip
  g remote get-url origin >/dev/null 2>&1 || return 0
  if [ "$PUSH_FEATURES" = when-shared ]; then remote_tip "$1"; [ "$RSTATE" = found ] || return 0; was=$RTIP; else was=$(remote_was "$1"); fi
  tip=$(sha_of "$1")
  push_secret_scan "${2:-feature push}" "nothing was pushed: $1 here is at ${tip:0:12}, as ${2:-the verb} left it, and origin keeps what it had" "$1" "$tip" develop
  if g push -q --no-follow-tags origin "$tip:refs/heads/$1" 2>/dev/null; then journal_push "refs/heads/$1" "$was" "$tip" feature:push; echo "pushed $1 to origin (branches.push_features: $PUSH_FEATURES)"
  else echo "qargi: warning: could not push $1 to origin (branches.push_features: $PUSH_FEATURES); origin is unchanged" >&2; fi
}
# parking_follow -> one status line. After qargi moved develop: the main checkout on the parking branch, clean and with no commit
# of its own, is fast-forwarded to develop (git merge --ff-only in that checkout, to the commit of develop that was checked); otherwise
# the line says why it was left. A develop whose tree adds or changes a path under .qargi-drafts/ against the parking branch is not
# followed (draft_paths): a draft reaches no branch that is not an agent branch. The parking branch is never pushed and never merged anywhere.
parking_follow() {
  local cur old dev n why
  cur=$(git -C "$REPO" branch --show-current 2>/dev/null)
  if [ "$cur" != "$PARK" ]; then why="the main checkout is on ${cur:-a detached head}"
  elif [ -n "$(git -C "$REPO" status --porcelain --untracked-files=no 2>/dev/null)" ]; then why="the main checkout has uncommitted changes"
  else
    dev=$(sha_of develop); n=$(g rev-list --count "$dev..$PARK"); old=$(sha_of "$PARK")
    if [ "$n" != 0 ]; then why="$PARK has $n commit(s) that develop lacks"
    elif [ "$old" = "$dev" ]; then echo "parking branch $PARK: already at develop"; return 0
    elif ! draft_paths "$old" "$dev"; then why="it is not known whether develop carries a draft (.qargi-drafts/): what it changes could not be listed"
    elif [ "$DRAFT_N" != 0 ]; then why="develop adds $DRAFT_N path(s) under .qargi-drafts/ that $PARK lacks ($DRAFT_FILES), and a draft reaches no branch that is not an agent branch"
    elif git -C "$REPO" merge -q --ff-only --no-overwrite-ignore "$dev" >/dev/null 2>&1; then
      journal_ref "$REPO" "refs/heads/$PARK" "$old" "$(sha_of "$PARK")" park:follow
      echo "parking branch $PARK: fast-forwarded to develop ($(g rev-parse --short "$dev"))"; return 0
    else why="the fast-forward failed"; fi
  fi
  echo "parking branch $PARK: not advanced ($why)"
}
# Detached long-lived branches (answers repo.detached) never meet the git-flow branches: no merge in either direction.
is_detached() { [ -n "${DETACHED:-}" ] && printf '%s\n' "$DETACHED" | grep -Fxq -- "$1"; }
# history_of SRC INTO OTHER -> 0 when merging SRC into INTO would bring in commits of OTHER that INTO lacks (a best common ancestor
# of SRC and OTHER that INTO does not contain), so a branch cut from OTHER, or OTHER itself, is caught whatever it is called
history_of() { local mb; for mb in $(g merge-base --all "$1" "$3" 2>/dev/null); do g merge-base --is-ancestor "$mb" "$2" || return 0; done; return 1; }
# detached_mix SRC INTO -> dies when merging the branch SRC into the branch INTO would join a detached branch with develop, master,
# a release, hotfix or feature branch. Nothing has changed when it dies. Merging an agent branch cut from a detached branch into it is fine.
detached_mix() {
  local src=$1 into=$2 x
  [ -n "${DETACHED:-}" ] || return 0
  if is_detached "$into"; then
    is_detached "$src" || case $src in master|develop|release/*|hotfix/*|feature/*) die "$src is a git-flow branch and $into is a detached branch (repo.detached): they are never merged";; esac
    for x in $(g for-each-ref --format='%(refname:short)' refs/heads/master refs/heads/develop 'refs/heads/release/*' 'refs/heads/hotfix/*' 'refs/heads/feature/*'); do
      ! history_of "$src" "$into" "$x" || die "merging $src into $into would bring in history of $x; $into is a detached branch (repo.detached) and never meets develop, master, release, hotfix or feature branches. Task branches for it are cut from $into"
    done
  else
    ! is_detached "$src" || die "$src is a detached branch (repo.detached) and $into is not: they are never merged"
    for x in $DETACHED; do
      ! branch_exists "$x" || ! history_of "$src" "$into" "$x" || die "merging $src into $into would bring in history of $x, a detached branch (repo.detached) that never meets develop, master, release, hotfix or feature branches"
    done
  fi
}
# gates_load TIER... -> sets GATES, the declared gates (the answer `gates`, lib/gates.py) of those tiers as a JSON array in the order declared, and
# makes TESTCMD their identity ("gates: NAME=COMMAND; ..."), so the run record and `verified` compare the gates that ran, not a test command. With
# no gate declared (the answer absent or empty) GATES is empty and nothing else changes: test_command (release.test_command) stands. Declared gates
# replace both: test_command is not also run. A gate list that is not valid is a refusal.
gates_load() {
  local out rc=0
  GATES=''
  out=$(pymod gates select "$af" "$@" 2>&1) || rc=$?
  [ "$rc" = 0 ] || die "$out"
  [ -n "$out" ] || return 0
  GATES=$out
  TESTCMD=$(pymod gates identity "$af" "$@") || die "the gates of the answers cannot be read"   # the one place the identity is built (lib/gates.py)
}
# gates_need TIERS -> refuses when gates are declared and none has those tiers (a verify of nothing would pass)
gates_need() { [ "${GATES:-}" != "[]" ] || die "the answer gates declares no gate of tier $1: add one (qargi project set $PROJ gates '[...]'); there is nothing to run"; }
# gates_note -> with declared gates, one line for each of test_command and release.test_command that is not the command of a gate: it is not run
gates_note() {
  local c
  [ -n "${GATES:-}" ] || return 0
  while IFS= read -r c; do
    [ -n "$c" ] || continue
    jq -e --arg c "$c" 'any(.[]; .command == $c)' <<<"$GATES" >/dev/null || echo "note: the answer gates is declared, so \"$c\" (a test command of the answers) is not run; make it a gate to run it"
  done < <(jq -r '[.test_command, (.release? // {} | .test_command)] | .[] | select(. != null) | if type == "array" then map(@sh) | join(" ") else . end' "$af")
}
# run_gates -> runs the gates of GATES in order in the worktree WT, stops at the first failure (the rest are "not run") and writes one JSON line per
# gate ({name, tier, result, seconds}) to the file GATES_FILE (set by run_suite_logged: one per run, beside its log), which record_suite reads. The status is 1 when a gate failed.
# A gate with covered_by NAME, when NAME is a gate of this run (a release verify), is not run: it is listed as covered, and its result is "covered by NAME" when NAME
# passed, else "not run" (NAME failed or was not reached). A feature verify has no NAME among its gates, so it runs the gate.
run_gates() {
  local n i name tier cmd cov c rc=0 t0 res
  local -A result=() covby=()
  local -a names=() rows=()
  { mkdir -p "$DA_STATE/suite-logs" && : > "$GATES_FILE"; } 2>/dev/null || GATES_FILE=/dev/null
  n=$(jq 'length' <<<"$GATES")
  for ((i = 0; i < n; i++)); do
    name=$(jq -r ".[$i].name" <<<"$GATES"); tier=$(jq -r ".[$i].tier" <<<"$GATES"); cmd=$(jq -r ".[$i].command" <<<"$GATES")
    cov=$(jq -r --argjson i "$i" '.[$i].covered_by as $c | select($c != null and any(.[]; .name == $c)) | $c' <<<"$GATES")
    names[i]=$name
    if [ -n "$cov" ]; then
      echo "== gate $name ($tier): covered by $cov, which runs later in this verify; not run here"
      covby["$name"]=$cov
      rows[i]=$(jq -nc --arg n "$name" --arg t "$tier" '{name:$n, tier:$t}')
      continue
    fi
    if [ "$rc" != 0 ]; then
      echo "== gate $name ($tier): not run (an earlier gate failed)"
      result["$name"]='not run'
      rows[i]=$(jq -nc --arg n "$name" --arg t "$tier" '{name:$n, tier:$t, result:"not run"}')
      continue
    fi
    echo "== gate $name ($tier): $cmd"
    t0=$SECONDS
    if run_suite_cmd "$cmd" "$(printf 'gate-%03d' "$i")"; then res=pass; else res=fail; rc=1; fi
    echo "== gate $name: $res ($((SECONDS - t0))s)"
    result["$name"]=$res
    rows[i]=$(jq -nc --arg n "$name" --arg t "$tier" --arg r "$res" --argjson d "$((SECONDS - t0))" '{name:$n, tier:$t, result:$r, seconds:$d}')
  done
  # a covered gate takes the verdict of the gate that covers it; every gate is then recorded, in the order declared
  for ((i = 0; i < n; i++)); do
    name=${names[i]}; c=${covby["$name"]:-}
    if [ -n "$c" ]; then
      if [ "${result["$c"]:-}" = pass ]; then res="covered by $c"
      else res='not run'; echo "== gate $name: not run (covered by $c, which did not pass)"; fi
      rows[i]=$(jq -c --arg r "$res" '. + {result:$r}' <<<"${rows[i]}")
    fi
    printf '%s\n' "${rows[i]}" >> "$GATES_FILE"
  done
  return "$rc"
}
# verify.environment (lib/suite_env.py): with the project answer verify.environment set, every whole-suite command of a verify (the test command, or each
# gate) starts through the launcher; unset or null is off and nothing below changes a byte of what a verify does or records. The declaration is read from
# the answers and compared with the one qargi last accepted (STATE/verify-env.json, `suite_env.py approved`).
SE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/suite_env.py
# suite_env_load refuse|report -> SUITE_ENV (the declaration as compact JSON, empty when off), SUITE_ENV_ID (empty when off) and SUITE_ENV_FINDING. An invalid
# declaration, or answers that differ from the accepted declaration (a hand edit of the answers file, in either direction), is a refusal with refuse; with
# report (status) it is only SUITE_ENV_FINDING, which suite_env_status prints (an invalid declaration or an unreadable state file too: status goes on and treats the
# setting as off). Called wherever gates_load is, so `verified` knows the id.
suite_env_load() {
  local decl out rc=0 chk
  SUITE_ENV='' SUITE_ENV_ID='' SUITE_ENV_FINDING=''
  # a finding the verbs that refuse die on; status keeps it (the first one) and goes on as if the setting were off, so a damaged file never stops a status
  decl=$(jq -c 'if (.verify | type) == "object" and (.verify | has("environment")) then .verify.environment else null end' "$af" 2>/dev/null) \
    || { suite_env_finding "$1" "the answers of $PROJ cannot be read (verify.environment)"; return 0; }
  out=$(python3 -I "$SE" problems "$decl" 2>&1) || rc=$?
  if [ "$rc" != 0 ]; then
    suite_env_finding "$1" "verify-env-invalid: verify.environment of $PROJ is not valid:"$'\n'"$(printf '%s\n' "$out" | sed 's/^/  /')"$'\n'"fix it with qargi project set $PROJ verify.environment JSON"
    return 0
  fi
  rc=0; chk=$(python3 -I "$SE" approved check "$PROJ" "$decl" --state "$DA_STATE" 2>&1) || rc=$?
  case $rc in
    0) ;;
    1) suite_env_finding "$1" "verify-env-change-unapproved: verify.environment in the answers of $PROJ differs from the declaration qargi last accepted (answers $(jq -r '.answers[0:12]' <<<"$chk"), accepted $(jq -r '.state[0:12]' <<<"$chk")). Restore the answers, or change it with qargi project set $PROJ verify.environment JSON (a loosening needs a plan token and the owner's words)" "Nothing was run or changed.";;
    *) suite_env_finding "$1" "verify-env-change-unapproved: the accepted declarations of verify.environment cannot be read: $chk"; return 0;;
  esac
  [ "$decl" = null ] && return 0
  SUITE_ENV=$decl
  SUITE_ENV_ID=$(python3 -I "$SE" id "$decl") || { SUITE_ENV='' SUITE_ENV_ID=''; suite_env_finding "$1" "the id of verify.environment of $PROJ cannot be computed"; return 0; }
}
suite_env_finding() { # MODE MESSAGE [AFTER]: with refuse a refusal (AFTER ends the message); with report the finding is kept, the first one
  if [ "$1" = refuse ]; then die "$2${3:+. $3}"; fi
  [ -n "${SUITE_ENV_FINDING:-}" ] || SUITE_ENV_FINDING=$2
}
# suite_env_status BRANCH AGAIN -> the lines `feature status` and `release status` add when verify.environment is, or was, in play: the unapproved finding, why a
# recorded run no longer counts (its declaration or launcher is not the current one), and a waiver the run was made under. Nothing when it is off and the
# record has no environment.
suite_env_status() {  # AGAIN: the command line that verifies again
  local f rid
  [ -z "${SUITE_ENV_FINDING:-}" ] || echo "  $SUITE_ENV_FINDING"
  f=$(rec "$1"); [ -s "$f" ] || return 0   # an emptied record (record_drop) is no run
  rid=$(jq -r '.environment.id // ""' "$f" 2>/dev/null) || return 0
  if [ "$rid" != "${SUITE_ENV_ID:-}" ]; then
    if [ -n "${SUITE_ENV_FINDING:-}" ] && [ -z "${SUITE_ENV_ID:-}" ]; then   # an invalid declaration or an unreadable file is not "off": the answers give no declaration at all
      echo "  why: the last run used verify.environment ${rid:-off}, and the answers give no usable declaration now (the finding above): that run does not count until it is fixed"
    else
      echo "  why: the last run used verify.environment ${rid:-off}, the answers now give ${SUITE_ENV_ID:-off} (the declaration or the launcher changed): that run does not count; run $2"
    fi
  fi
  suite_env_waived_line "$1"
}
# suite_env_waived_line BRANCH -> "  verify.environment: cpu waived-failed (CODE)" when the last run of the branch was made under a waiver and a waived part failed
suite_env_waived_line() {
  local f l
  f=$(rec "$1"); [ -f "$f" ] || return 0
  l=$(jq -r '(.environment // {}) as $e | [($e.parts // {}) | to_entries[] | select(.value == "waived-failed") | .key] as $p | if ($p | length) == 0 then empty else "\($p | join(", ")) waived-failed (\(($e.codes // []) | join(", ")))" | gsub("[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]"; "?") end' "$f" 2>/dev/null) || return 0
  [ -z "$l" ] || echo "  verify.environment: $l: that run was made under a waiver"
}
# suite_env_note BRANCH -> " (verify.environment: cpu waived-failed)" for the end of a verdict line, when the last run of the branch had a waived part fail
suite_env_note() {
  local f l
  f=$(rec "$1"); [ -f "$f" ] || return 0
  l=$(jq -r '[((.environment // {}).parts // {}) | to_entries[] | select(.value == "waived-failed") | "\(.key) waived-failed"] | join(", ") | gsub("[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]"; "?")' "$f" 2>/dev/null) || return 0
  [ -z "$l" ] || printf ' (verify.environment: %s)' "$l"
}
# suite_env_prepare AGAIN BRANCH HEAD -> before the worktree of a verify: the attempt the launcher makes for the run (suite_env.py probe) and the waiver
# (--waive-environment PARTS --plan T --approved W, WAIVE_ENV; per run: only the count of the tokens used is kept, in the state). AGAIN is the command line to repeat. Sets ENV_WAIVE (the waived parts,
# comma-separated) and ENV_CPU_CODE (the code that sends the run to the no-scope route when cpu is waived and the attempt failed). Only a refusal of a part
# yields a token: the attempt's refusal prints one for exactly the refused parts, and so does a refusal during the run (suite_env_settle); a waiver names
# parts that are on, covers at least every part the attempt refused, and stands on the token of the refusal, which is good for one run at that head (the
# token holds the number of waivers made at the head: a run that used it moves that number, so the next refusal gets another token and this one is spent).
# A member run never waives (the words are the owner's). Nothing is run or recorded when it refuses.
suite_env_prepare() {
  local again=$1 br=$2 head=$3 out rc=0 p codes first g missing='' used=''
  local want_csv need_csv want_tok
  local -a want=() need=()
  ENV_WAIVE='' ENV_CPU_CODE='' SE_AGAIN=$again SE_BR=$br SE_HEAD=$head SE_KEY='' SE_GEN=0 SE_CLAIM_ARGS=()
  if [ -n "${WAIVE_SET:-}" ]; then
    [ -z "${APPROVED:-}" ] || suite_env_not_member
    [ -n "$SUITE_ENV" ] || die "verify-env-waive-unknown: --waive-environment names parts of verify.environment, which is off for $PROJ: there is nothing to waive"
    [ -n "$WAIVE_ENV" ] || die "verify-env-waive-unknown: --waive-environment names no part (the parts are signals, fds, tty, cpu)"
    IFS=, read -ra want <<<"$WAIVE_ENV"
    for p in "${want[@]}"; do
      case $p in
        signals|fds|tty) ;;
        cpu) if jq -e 'has("cpu_quota") and .cpu_quota == null' >/dev/null 2>&1 <<<"$SUITE_ENV"; then
               die "verify-env-waive-unknown: cpu is off in verify.environment of $PROJ (cpu_quota is null): there is nothing to waive"
             fi;;
        env) die "verify-env-waive-unknown: the part env cannot fail and cannot be waived (the parts that can be waived are signals, fds, tty, cpu)";;
        *) die "verify-env-waive-unknown: '$p' is not a part of verify.environment (the parts that can be waived are signals, fds, tty, cpu)";;
      esac
    done
    mapfile -t want < <(printf '%s\n' "${want[@]}" | sort -u)
  fi
  [ -n "$SUITE_ENV" ] || return 0
  case $again in   # the pid file the verb's busy_begin writes: a second verify of the same name is refused before the attempt, the waiver or the worktree
    "qargi feature verify "*) busy_same_refuse verify "$NAME_ARG";;
    "qargi release verify "*) busy_same_refuse release-verify "$VER";;
  esac
  SE_KEY=$(printf '%s\n' "$PROJ" "$br" "$head" "$SUITE_ENV_ID" | plan_token)
  suite_env_gen
  out=$(python3 -I "$SE" probe --decl "$SUITE_ENV" </dev/null) || rc=$?
  case $rc in 0|1) ;; *) die "the launcher could not make its attempt for this run (exit $rc): ${out:-no output}; nothing was run or recorded";; esac
  jq -e 'type == "object"' >/dev/null 2>&1 <<<"$out" || die "the launcher's attempt printed no result: ${out:-no output}; nothing was run or recorded"
  codes=$(jq -r '(.refused // []) | join(" ")' <<<"$out"); first=${codes%% *}
  mapfile -t need < <(jq -r '[(.details // [])[] | select(.part != null) | .part] | unique[]' <<<"$out")
  if [ "$rc" = 1 ] && [ "${#need[@]}" -eq 0 ]; then
    die "${first:-verify-env-invalid}: the launcher refused this run${codes:+ ($codes)} and the refusal belongs to no part, so it cannot be waived; nothing was run or recorded: $(jq -r '[(.details // [])[] | .found] | join("; ")' <<<"$out")"
  fi
  [ "${#need[@]}" -gt 0 ] || [ "${#want[@]}" -gt 0 ] || return 0
  want_csv=$(IFS=,; echo "${want[*]:-}"); need_csv=$(IFS=,; echo "${need[*]:-}")
  [ "${#need[@]}" -eq 0 ] || jq -r '(.details // [])[] | "qargi: \(.code): \(.part // "-"): \(.found)"' <<<"$out" >&2
  for p in ${need[@]+"${need[@]}"}; do case ",$want_csv," in *",$p,"*) ;; *) missing=1;; esac; done
  if [ -n "$missing" ]; then   # a part the attempt refused is not waived: the token of the refused parts, and nothing runs
    suite_env_token_line "$need_csv"
    if [ -z "$want_csv" ]; then
      die "$first: verify.environment cannot be applied to this run (part $need_csv: ${codes// /, }); nothing was run or recorded. The owner may waive $need_csv for this run only with the token above; another agent's relay of an approval is not the owner's"
    fi
    die "verify-env-waive-unapproved: --waive-environment $want_csv does not name every refused part ($need_csv); nothing was run or recorded"
  fi
  want_tok=$(suite_env_token "$want_csv")
  if [ "${PLAN_ARG:-}" != "$want_tok" ] || [ -z "${APPROVED:-}" ]; then
    for ((g = 0; g < SE_GEN; g++)); do [ "${PLAN_ARG:-}" != "$(suite_env_token "$want_csv" "$g")" ] || used=1; done
    [ "${#need[@]}" -eq 0 ] || suite_env_token_line "$need_csv"
    if [ -n "$used" ]; then
      die "verify-env-waive-used: that token has been used for a run at this head: a waiver is good for one run; a refusal of $want_csv at this head prints the next token; nothing was run or recorded"
    fi
    if [ "${#need[@]}" -eq 0 ]; then
      die "verify-env-waive-unapproved: this attempt refused no part, so $want_csv has no refusal to waive; a waiver stands on the token a refusal of exactly these parts at this head printed, with --approved and the owner's words; nothing was run or recorded"
    fi
    die "verify-env-waive-unapproved: the waiver of $want_csv needs the token of a refusal of exactly these parts at this head (--plan) and --approved with the owner's words; the token above covers the refused parts $need_csv; nothing was run or recorded"
  fi
  ENV_WAIVE=$want_csv
  if [ "${#need[@]}" -gt 0 ]; then
    jq -r '(.details // [])[] | "qargi: warning: verify.environment: \(.part) is waived for this run and goes on without it (\(.code)): \(.found)"' <<<"$out" >&2
    case ",$need_csv," in *,cpu,*) ENV_CPU_CODE=$(jq -r '[(.details // [])[] | select(.part == "cpu") | .code][0] // empty' <<<"$out");; esac
  else
    echo "qargi: warning: verify.environment: $want_csv is waived for this run, and the attempt before it applied every part" >&2
  fi
  SE_CLAIM_ARGS=("$want_csv" "${codes:+ codes: ${codes// /,}}")   # the token is spent by suite_env_claim_now, which each verb calls after its own checks
}
# suite_env_claim_now -> the verb's call, after its own pre-run checks (the worktree, the CI scan and --strict) and before it makes or touches anything else
# (the busy mark, the suite log, the reports): a run under a waiver claims its token here (suite_env_claim); a run without one has nothing to claim.
suite_env_claim_now() { [ -z "${ENV_WAIVE:-}" ] || suite_env_claim "${SE_CLAIM_ARGS[@]}"; }
# suite_env_gen -> SE_GEN, how many waivers were made so far at this branch, head and declaration (SE_KEY): the larger of the claim files
# $DA_STATE/verify-env-waivers/KEY.N (one for each run that started under a waiver, counted from 0 while they are there) and the number in KEY.count, which
# suite_env_claim keeps under a lock, so that a claim file that is deleted does not make its token good again. The number is part of every waiver token, which is
# how a token is good for one run. Nothing is made here; a count that is not a number is a refusal (verify-env-waiver-dir).
suite_env_gen() {
  local d=$DA_STATE/verify-env-waivers c=0 n=0
  while [ -e "$d/$SE_KEY.$n" ]; do n=$((n + 1)); done
  if [ -e "$d/$SE_KEY.count" ]; then
    c=$(cat "$d/$SE_KEY.count" 2>/dev/null) || c=x
    case $c in ''|*[!0-9]*) die "verify-env-waiver-dir: $d/$SE_KEY.count does not hold a number: the number of waivers made at this head cannot be read, so a spent token could not be told from a new one; nothing was run or recorded";; esac
  fi
  [ "$c" -le "$n" ] || n=$c
  SE_GEN=$n
}
# suite_env_token PARTS [GEN] -> the token of a waiver of exactly PARTS (sorted, comma-separated) at this branch, head and declaration, for waiver number GEN (default: the next).
# SE_KEY (above) is no plan: it only names the files of the claims, so it keeps no record. The token a refusal prints (suite_env_token_line) is the plan the owner approves, and
# keeps one (`qargi plan show`): the verb and the object are those of the command line to repeat (SE_AGAIN: qargi feature verify NAME, qargi release verify VER), the lines are the
# project, the branch, the head, the declaration, one line for each part and the number of the waiver. The token is the same with or without the record.
suite_env_token() {
  local c=${1//[^,]/} pl='' n _ g v o
  if [ -n "${3:-}" ]; then
    for ((n = 0; n <= ${#c}; n++)); do pl+=' part:label'; done
    read -r _ g v o _ <<<"$SE_AGAIN"
    { printf '%s\n' "$PROJ" "$SE_BR" "$SE_HEAD" "$SUITE_ENV_ID"; tr , '\n' <<<"$1"; printf 'waiver %s\n' "${2:-$SE_GEN}"; } \
      | plan_token --basis "project:name branch:ref head:sha environment:sha$pl waiver:label" --verb "$g $v" --target "$PROJ:$o"
    return
  fi
  { printf '%s\n' "$PROJ" "$SE_BR" "$SE_HEAD" "$SUITE_ENV_ID"; tr , '\n' <<<"$1"; printf 'waiver %s\n' "${2:-$SE_GEN}"; } | plan_token
}
# suite_env_token_line PARTS -> the line that names the token of a refusal of PARTS and the command that waives them once
suite_env_token_line() {
  local t; t=$(suite_env_token "$1" '' record)
  echo "plan token: $t   (to run once without $1: $SE_AGAIN --waive-environment $1 --plan $t --approved \"<the owner's words>\")"
}
# suite_env_claim PARTS CODES -> called by suite_env_claim_now, when every check of suite_env_prepare and of the verb itself has passed and before the verb makes or
# touches anything else (the busy mark, the suite log, the reports): the waiver is used. The claim file number SE_GEN is made once, so a second verify at the same head that holds the same token loses
# here, with nothing run, nothing written and nothing audited; the winner raises KEY.count (under a lock: a deleted claim file does not reopen the token), and the
# audit line is written at the claim. A verb that stops before this point leaves the token as it was.
suite_env_claim() {
  local d=$DA_STATE/verify-env-waivers f rc=0
  f=$d/$SE_KEY.$SE_GEN
  mkdir -p "$d" 2>/dev/null || die "verify-env-waiver-dir: the directory $d for the waivers of verify.environment cannot be made; nothing was run or recorded"
  if ! ( set -C; : > "$f" ) 2>/dev/null; then
    [ -e "$f" ] || die "verify-env-waiver-dir: the claim $f of the waiver cannot be made; nothing was run or recorded"
    die "verify-env-waive-used: another verify at this head used the waiver at the same moment; nothing was run or recorded"
  fi
  ( umask 077; lock_open9 "$d/.lock"; flock 9 || exit 4; lock_ok 9 "$d/.lock"
    c=$(cat "$d/$SE_KEY.count" 2>/dev/null); case $c in ''|*[!0-9]*) c=0;; esac
    [ "$c" -ge $((SE_GEN + 1)) ] || { printf '%s\n' $((SE_GEN + 1)) > "$d/$SE_KEY.count.tmp" && mv -f "$d/$SE_KEY.count.tmp" "$d/$SE_KEY.count"; }
  ) || rc=$?
  [ "$rc" = 0 ] || die "verify-env-waiver-dir: the count of the waivers made at this head could not be kept in $d (status $rc: the lock or the write failed); nothing was run or recorded"
  SE_GEN=$((SE_GEN + 1))
  audit_log "verify:environment-waived" "$PROJ $SE_BR ${SE_HEAD:0:12} parts: $1$2"
}
# suite_env_not_member -> exits 2 in a member run: the owner's words are not a member's to give (the check is the one of project unset: a failure to tell is a refusal)
suite_env_not_member() {
  local mrc=0
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$(dirname "$SE")" || mrc=$?
  case $mrc in
    3) ;;
    0) echo "qargi: --waive-environment with --approved is not available in a member run: the waiver of a part of verify.environment is the owner's, with the owner's words; report the refusal and its token instead" >&2; exit 2;;
    *) echo "qargi: --waive-environment with --approved could not tell whether this is a member run (the check failed with status $mrc); refused: the waiver is the owner's" >&2; exit 2;;
  esac
}
# run_suite_cmd COMMAND LABEL -> runs one whole-suite command in the worktree WT: through run_clean as before when verify.environment is off; when on, through the
# launcher with the command in its argv only. The report of the launcher goes to ENV_DIR/LABEL.json and decides what the status means: a complete report
# makes the status the command's; a refusal or a missing report is noted in ENV_DIR (refused, noreport) for suite_env_settle and the status is never 0.
# Every command gets an empty file of its own, SKIPS_DIR/LABEL, named in SUITE_SKIPS: its skip report (docs/reference/skip-report.md), which suite_skips reads after the
# run. A file that cannot be made is no report: the command then runs without the name, and never with one that the caller of qargi has.
run_suite_cmd() {
  local cmd=$1 label=${2:-suite} rep rc=0 st route=scope skips=''
  if [ -n "${SKIPS_DIR:-}" ] && ( umask 077; set -C; : > "$SKIPS_DIR/$label" ) 2>/dev/null; then skips=$SKIPS_DIR/$label; fi
  # git's replace objects are off for the command too (a suite that reads a tracked file with `git show` sees what the checkout holds); with the launcher the setting is made
  # inside it, since the launcher builds the environment from an allowlist
  if [ -z "${SUITE_ENV:-}" ]; then run_clean "$WT" env -u SUITE_SKIPS GIT_NO_REPLACE_OBJECTS=1 ${skips:+"SUITE_SKIPS=$skips"} bash -c "$cmd"; return; fi
  rep=$ENV_DIR/$label.json
  local -a opt=()
  [ -z "${ENV_CPU_CODE:-}" ] || { opt=(--cpu-route no-scope --cpu-code "$ENV_CPU_CODE"); route=noscope; }
  [ -z "$skips" ] || opt+=(--skips "$skips")
  jq -e 'has("cpu_quota") and .cpu_quota == null' >/dev/null 2>&1 <<<"$SUITE_ENV" && route=noscope
  run_clean "$WT" env -u SUITE_SKIPS python3 -I "$SE" run --decl "$SUITE_ENV" --waive "${ENV_WAIVE:-}" --report "$rep" ${opt[@]+"${opt[@]}"} -- bash -c "$cmd" || rc=$?
  st=missing
  [ -f "$rep" ] && st=$(jq -r 'if .complete == true then (if ((.refused // []) | length) > 0 then "refused " + (.refused | join(" ")) else "ok" end) else "incomplete" end' "$rep" 2>/dev/null)
  case $st in
    ok) return "$rc";;
    refused*) printf '%s\n' "${st#refused }" >> "$ENV_DIR/refused"; return "$rc";;
    *) printf '%s %s\n' "$route" "$rc" >> "$ENV_DIR/noreport"; [ "$rc" != 0 ] || rc=125; return "$rc";;
  esac
}
# suite_env_settle -> after run_suite_logged, before anything is recorded: a run the launcher refused, or that left no report, ends the verb here. The verdict
# is read from the reports, never from an exit status alone: a lost scope is never a test failure. A refusal of a part during the run (the attempt had passed)
# prints the token for the refused parts and the parts already waived, as the attempt's refusal does; the waiver of the run just made is spent (suite_env_claim).
suite_env_settle() {
  local codes route parts
  [ -n "${SUITE_ENV:-}" ] && [ -n "${ENV_DIR:-}" ] || return 0
  # a run that ends here has no verdict and is no entry of the history either (the exit trap would append it as interrupted)
  if [ -s "$ENV_DIR/refused" ] || [ -s "$ENV_DIR/noreport" ]; then HIST_PENDING=''; fi
  if [ -s "$ENV_DIR/refused" ]; then
    codes=$(tr ' ' '\n' < "$ENV_DIR/refused" | awk 'NF && !s[$0]++' | tr '\n' ' '); codes=${codes% }
    parts=$({ jq -r '(.details // [])[] | select(.part != null) | .part' "$ENV_DIR"/*.json 2>/dev/null; tr , '\n' <<<"${ENV_WAIVE:-}"; } | awk 'NF && !s[$0]++' | LC_ALL=C sort | paste -sd, -)
    if [ -n "$parts" ]; then
      suite_env_token_line "$parts"
      die "${codes%% *}: the launcher refused this run (${codes// /, }); the suite did not run, nothing is recorded. Each refusal is in the log above; the owner may waive $parts for one run with the token above"
    fi
    die "${codes%% *}: the launcher refused this run (${codes// /, }) and the refusal belongs to no part, so it cannot be waived; the suite did not run, nothing is recorded"
  fi
  if [ -s "$ENV_DIR/noreport" ]; then
    route=$(awk 'NR == 1 {print $1}' "$ENV_DIR/noreport")
    if [ "$route" = scope ]; then
      die "verify-env-cpu-no-user-manager: the scope could not be made and the launcher left no report (the suite did not run to a verdict); nothing is recorded. The last lines of the log:"$'\n'"$(tail -5 "${SUITE_LOG:-/dev/null}" 2>/dev/null | sed 's/^/  /')"
    fi
    die "the launcher left no report on the no-scope route: a fault of the launcher, not a result of the suite; nothing is recorded. The last lines of the log:"$'\n'"$(tail -5 "${SUITE_LOG:-/dev/null}" 2>/dev/null | sed 's/^/  /')"
  fi
}
# suite_env_record -> the `environment` member of the suite record as JSON, `null` when the setting is off: the id, the launcher, the declaration, each part
# as applied | waived-failed | off (the worst over the commands of the run), the codes of waived parts, what was read back, the cleanup and what was left
suite_env_record() {
  local f
  [ -n "${SUITE_ENV:-}" ] || { echo null; return 0; }
  local -a files=()
  while IFS= read -r f; do files+=("$f"); done < <(find "${ENV_DIR:-/nonexistent}" -maxdepth 1 -name '*.json' 2>/dev/null | sort)
  [ "${#files[@]}" -gt 0 ] || { echo "the launcher left no report for this run: a run that no launcher report stands behind is not recorded" >&2; return 1; }
  # one launcher and one declaration over the whole run: a report of another id or launcher (the launcher replaced while the run was going) is no record
  jq -sc --arg id "$SUITE_ENV_ID" '
    def rank: ({"refused":3, "waived-failed":2, "applied":1, "off":0})[.] // 0;
    .[0] as $f
    | if any(.[]; .id != $id or .launcher != $f.launcher) then error("the reports of the launcher differ in their id or launcher version") else . end
    | {id:$id, launcher:$f.launcher, declared:$f.declared,
       parts: (reduce (.[] | (.parts // {}) | to_entries[]) as $e ({}; .[$e.key] = (if .[$e.key] == null or ($e.value | rank) > (.[$e.key] | rank) then $e.value else .[$e.key] end))),
       codes: ([.[] | (.codes // [])[]] | unique),
       readback: ($f.readback // {}), cleanup: $f.cleanup,
       leftovers: [.[] | (.leftovers // [])[]]}
    + (if any(.[]; (.survivors // []) | length > 0) then {survivors: [.[] | (.survivors // [])[]]} else {} end)' "${files[@]}"
}
run_suite() { # the project's test command in the worktree WT, or the declared gates (gates_load)
  if [ -n "${GATES:-}" ]; then run_gates; else run_suite_cmd "$TESTCMD" suite; fi
}
# run_suite_logged NAME -> run_suite with its output (both streams, on stdout) shown as it comes and kept in
# $DA_STATE/suite-logs/PROJECT.NAME.log (SUITE_LOG; mode 600; the last run of that name). The status is the suite's. A checkout whose tree is not established
# (SUITE_TREE: a checkout hook changed tracked files, git status failed, the tree could not be read) is refused (verify-tree-unknown, exit 1) before the suite runs.
# Under a waiver the token was claimed before the log is made (suite_env_claim_now: a losing verify must not clobber the winner's log), so a refusal here has spent it and
# written its audit line, and its message says so.
# checkout_state DIR -> 0 when git status of the checkout succeeds and reports no tracked change, 1 when it reports one, 2 when it fails. The capture lives in a local variable, so a
# variable of the same name in the caller's environment (a verify.environment env_pass, say) is never overwritten before the suite starts.
checkout_state() {
  local changes
  changes=$(GIT_NO_REPLACE_OBJECTS=1 git -C "$1" status --porcelain --untracked-files=no 2>/dev/null) || return 2
  [ -z "$changes" ]
}
run_suite_logged() {
  local rc cause=''
  # the tree the suite runs on, read in the worktree it runs in (record_suite writes it; it is never recomputed from a branch name later), without git's replace objects.
  # A checkout hook (post-checkout) that left a tracked file changed before the suite starts means the suite would not run on that tree.
  SUITE_TREE=$(GIT_NO_REPLACE_OBJECTS=1 git -C "$WT" rev-parse 'HEAD^{tree}' 2>/dev/null) || SUITE_TREE=''
  # The tree is kept only when git status succeeds and says nothing. What the check cannot see: untracked or ignored files, a change hidden by an index flag (assume-unchanged,
  # skip-worktree), and anything that changes the files after this moment. The entry of the history (HIST_TREE) is the tree of the requested head, read before the run, and is
  # recorded whatever this check finds; finish reads the record of the run, not the history.
  if [ -z "$SUITE_TREE" ]; then cause='tree-unread'
  else
    checkout_state "$WT"
    case $? in
      0) ;;
      1) cause='checkout-changed';;
      *) cause='status-failed';;
    esac
  fi
  # a pass counts only for the tree it ran on: a run whose tree is not established is not run and records nothing (feature finish would otherwise merge a tree the suite
  # never ran on). feature finish refuses a pass that holds no tree (finish-suite-unproven), so a record of an older qargi is verified again.
  if [ -n "$cause" ]; then
    SUITE_TREE=''
    case $cause in
      checkout-changed) REFUSE_MORE='a checkout hook (post-checkout, say) changed tracked files of the checkout before the suite started';;
      status-failed) REFUSE_MORE='whether the checkout was clean before the suite started could not be established (git status failed in it)';;
      *) REFUSE_MORE='the tree of the checkout could not be read';;
    esac
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse
    REFUSE_MORE+="; the suite was not run and no record was written${ENV_WAIVE:+. The waiver token was spent}"
    refuse verify-tree-unknown verb="${HIST_VERB:-feature verify}" branch="$HIST_BRANCH" cause="$cause"   # the calling verb (history_prepare): feature verify or release verify
  fi
  # The suite and the gates run with GIT_NO_REPLACE_OBJECTS=1: the launcher sets it in the environment it builds (the readback has it in env_names and env_forced) and warns
  # when verify.environment sets it to another value or passes it through; without the launcher run_suite_cmd sets it.
  SUITE_LOG=$DA_STATE/suite-logs/$PROJ.${1//\//_}.log
  GATES_FILE=$DA_STATE/suite-logs/$PROJ.${1//\//_}.gates.jsonl   # of this run, as the log is: two verifies at once keep their gate lists apart. Set here, not in run_gates: that runs in the pipeline's subshell
  ENV_DIR='' SKIPS_DIR=''
  if ( umask 077; mkdir -p "$DA_STATE/suite-logs" && : > "$SUITE_LOG" ) 2>/dev/null; then
    SKIPS_DIR=$DA_STATE/suite-logs/$PROJ.${1//\//_}.skips   # the skip reports of this run, one per command, beside the log; a run that cannot have them has no report, and nothing else changes
    rm -rf "$SKIPS_DIR"
    ( umask 077; mkdir "$SKIPS_DIR" ) 2>/dev/null || { SKIPS_DIR=''; echo "qargi: warning: the directory for the skip reports of this run cannot be made in $DA_STATE/suite-logs: the run has no skip report" >&2; }
    if [ -n "${SUITE_ENV:-}" ]; then   # the reports of the launcher, one per command of this run, beside the log
      ENV_DIR=$DA_STATE/suite-logs/$PROJ.${1//\//_}.env
      rm -rf "$ENV_DIR"
      ( umask 077; mkdir -p "$ENV_DIR" ) 2>/dev/null || die "verify-env-no-log: the directory $ENV_DIR for the reports of the launcher cannot be made; nothing was run${ENV_WAIVE:+. The waiver token was spent}"
    fi
    history_arm
    squeue_closed suite_piped   # the whole pipeline without the descriptor of the slot: tee has none, and the suite's subshell keeps the slot until the suite ends
    rc=$SUITE_RC
  else
    [ -z "${SUITE_ENV:-}" ] || die "verify-env-no-log: the suite log $SUITE_LOG cannot be created; with verify.environment the suite's output goes to a log and never to a terminal (the tty part); nothing was run${ENV_WAIVE:+. The waiver token was spent}"
    SUITE_LOG=''; history_arm; squeue_closed squeue_sub run_suite; rc=$?
  fi
  return "$rc"
}
# suite_piped -> run_suite with both streams through tee into the log; SUITE_RC is the suite's status (not tee's)
SUITE_RC=0 SUITE_TREE=''
suite_piped() { run_suite 2>&1 | tee "$SUITE_LOG"; SUITE_RC=${PIPESTATUS[0]}; }
# The history of the whole-suite runs (lib/history.py; docs/reference/history.md): one line for each run of feature verify and release verify, appended when the run
# ends, and with the result interrupted when the verb ends before it had a verdict (the exit trap, on_exit). It is evidence and no gate: nothing here changes what a
# verify decides, and a line that cannot be written is a warning.
#   history_prepare VERB NAME BRANCH HEAD   what the run is (VERB: feature verify | release verify; NAME: the feature or the version); nothing is recorded yet
#   history_arm                             the suite starts now: its start, its load average and the pending entry that the exit trap completes
#   history_end RESULT                      pass | fail | interrupted: appends the entry and, with it, keeps the log of the run
HISTW=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/history_write.py
HIST_PENDING='' HIST_VERB='' HIST_NAME='' HIST_BRANCH='' HIST_HEAD='' HIST_TREE='' HIST_START='' HIST_T0=0 HIST_LOAD0=''
history_prepare() {
  HIST_VERB=$1 HIST_NAME=$2 HIST_BRANCH=$3 HIST_HEAD=$4
  HIST_TREE=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$4^{tree}" 2>/dev/null) || HIST_TREE=''
}
history_arm() {
  local l=''
  [ -n "$HIST_VERB" ] || return 0
  { read -r l _ < /proc/loadavg; } 2>/dev/null || l=''
  HIST_LOAD0=$l HIST_START=$(now) HIST_T0=$SECONDS HIST_PENDING=1
}
history_end() {
  [ -n "${HIST_PENDING:-}" ] || return 0
  HIST_PENDING=''
  [ -n "$HIST_TREE" ] || { echo "qargi: warning: history: the tree of $HIST_HEAD is not known; no entry was written" >&2; return 0; }
  { [ -z "${SUITE_LOG:-}" ] || [ ! -f "$SUITE_LOG" ] || suite_failing_names "$SUITE_LOG"; } | python3 -I "$HISTW" suite --project "$PROJ" --verb="$HIST_VERB" --name="$HIST_NAME" \
    --branch="$HIST_BRANCH" --head="$HIST_HEAD" --tree="$HIST_TREE" --command="$TESTCMD" --env-id="${SUITE_ENV_ID:-}" --result="$1" --started="$HIST_START" \
    --seconds="$((SECONDS - HIST_T0))" --queue-wait-s="${SQ_WAIT:-0}" --load-start="$HIST_LOAD0" --log="${SUITE_LOG:-}" --gates="${GATES_FILE:-}" --names=- || true
}
# suite_failing_names LOG -> the failing-test lines of a suite log (`FAIL name`, `FAIL: name` and `--- FAIL: name`), each once, in the order they appear: what the failure
# report below prints and what the history of the run (history_end) stores
suite_failing_names() { grep -E '^(FAIL( |:)|--- FAIL: )' "$1" | awk '!s[$0]++' || true; }
# gate_order_advice LOG GATE -> one advice line when the failed gate GATE ran after a gate of its own tier that took at least 2 s more and at least
# twice as long (the `== gate` lines of run_gates in LOG): the declared order put a slower gate first. The seconds are whole seconds of $SECONDS, so a
# gate of milliseconds may read 1 s; the margin keeps such a reading from giving advice. Advice only: it changes no result and refuses nothing.
gate_order_advice() {
  local line
  line=$(awk -v g="$2" '
    # the start of a gate, `== gate NAME (TIER): ...`: its tier
    /^== gate .* \((feature|release)\): / { n = substr($0, 9); sub(/ \((feature|release)\): .*$/, "", n); t = substr($0, 9 + length(n) + 2); sub(/\).*$/, "", t)
      if (!(n in tier)) tier[n] = t; next }
    # the end of a gate that ran, `== gate NAME: pass|fail (Ns)`
    /^== gate .*: (pass|fail) \([0-9]+s\)$/ { n = substr($0, 9); sub(/: (pass|fail) \([0-9]+s\)$/, "", n); s = $NF; gsub(/[^0-9]/, "", s)
      if (n == g && $0 ~ /: fail \([0-9]+s\)$/) {
        for (k = 1; k <= m; k++) if (tier[ran[k]] == tier[g] && secs[k] + 0 >= s + 2 && secs[k] + 0 >= 2 * s && (slow == "" || secs[k] + 0 > slows + 0)) { slow = ran[k]; slows = secs[k] }
        if (slow != "") printf "advice: gate %s (%ss) failed after gate %s (%ss) of tier %s, which took longer: declare the gates cheapest first, since a run stops at the first failed gate\n", g, s, slow, slows, tier[g]
        exit }
      ran[++m] = n; secs[m] = s }' "$1")
  [ -z "$line" ] || printf '%s\n' "$line"
}
# suite_failure_report -> after a failed run_suite_logged, the last lines of the verb's output: the failing steps (`FAILED: step` lines of
# tests/run.sh) and failing tests (`FAIL name`, `FAIL: name` and `--- FAIL: name` lines) its report holds, where its own logs of the failed
# steps are (`logs of the failed steps: DIR`), and the log of the whole run. Any gate may print these lines (the help of feature verify names
# the patterns); a test command that prints none: its last lines stand in.
suite_failure_report() {
  local f=${SUITE_LOG:-} steps names dir gate
  if [ -n "$f" ] && [ -s "$f" ]; then
    steps=$(sed -n 's/^FAILED: //p' "$f" | awk '!s[$0]++')
    names=$(suite_failing_names "$f")
    dir=$(sed -n 's/^logs of the failed steps: //p' "$f" | tail -1)
    gate=$(sed -n 's/^== gate \(.*\): fail ([0-9]*s)$/\1/p' "$f" | head -1)
    [ -z "$gate" ] || echo "failing gate: $gate"
    [ -z "$gate" ] || gate_order_advice "$f" "$gate"
    if [ -n "$steps" ]; then echo "failing steps:"; printf '%s\n' "$steps" | head -20 | sed 's/^/  /'; fi
    if [ -n "$names" ]; then echo "failing tests:"; printf '%s\n' "$names" | head -20 | sed 's/^/  /'; fi
    if [ -z "$steps$names" ]; then echo "no failing test name in the output; its last lines:"; tail -5 "$f" | sed 's/^/  /'; fi
    [ -z "$dir" ] || echo "logs of the failed steps: $dir"
  fi
  [ -z "$f" ] || echo "log of the whole run: $f"
}
# suite_cmdline PID -> 0 when the process is a shell running a tests/run.sh
suite_cmdline() {
  # the shell opens a redirection before it applies a 2>/dev/null written after it, so the "no such file" of a process that has
  # exited would reach the real standard error; the group silences the open too
  local cl; cl=$({ tr '\0' ' ' < "/proc/$1/cmdline"; } 2>/dev/null) || return 1
  [[ $cl =~ ^(([^\ ]*/)?(bash|sh|dash|zsh)\ +(-[^\ ]+\ +)*)?([^\ ]*/)?tests/run\.sh(\ |$) ]]
}
# other_runs_warning -> warnings on stderr (the verb goes on) when something else of this project may be running a suite: a whole-suite
# run of qargi in progress (a live pid in $DA_STATE/busy), a local run of the registry for this repository with a file changed in the
# last QARGI_ACTIVE_MINUTES (default 10), or a tests/run.sh process whose directory belongs to this repository (Linux: /proc). Two suites
# at once slow each other and fail on timeouts they would not meet alone. A run of this user that holds or waits in the queue of the whole-suite runs
# (lib/suite_queue.sh) is not reported as an unexplained run: the queue names it (the line of the wait: the holder, the place), and the run that waits is served when
# the holder's suite has ended. Its processes (a busy mark of the holder, the tests/run.sh below its shell) are left out here.
other_runs_warning() {
  local rp mins=${QARGI_ACTIVE_MINUTES:-10} f b pid d line p cwd common anc q a qp
  rp=$(readlink -f -- "$REPO" 2>/dev/null) || rp=$REPO
  case $mins in ''|*[!0-9]*) mins=10;; esac
  qp=" $(python3 -I "$SQ_PY" pids --state "$DA_STATE" 2>/dev/null | tr -s '[:space:]' ' ') "
  for f in "$DA_STATE/busy/$PROJ."*.pid; do
    [ -e "$f" ] || continue
    pid=$(cat "$f" 2>/dev/null) || continue
    case $pid in ''|*[!0-9]*) continue;; esac
    kill -0 "$pid" 2>/dev/null || continue
    [ "$pid" != "$$" ] || continue   # this run's own mark
    case $qp in *" $pid "*) continue;; esac   # named by the queue
    b=${f##*/}; b=${b#"$PROJ".}; b=${b%.pid}
    case $b in verify-on.*) continue;; esac   # it waits for a run on another host
    echo "qargi: warning: another whole-suite run of $PROJ is in progress ($b, pid $pid): two suites at once slow both and can fail on timeouts; going on" >&2
  done
  reg_load
  for d in ${LRUNS_ORDER[@]+"${LRUNS_ORDER[@]}"}; do
    line=${LRUNS[$d]}
    [ "$(jq -r --arg p "$rp" 'select(.repo == $p and ((.cleaned // "") == "")) | "x"' <<<"$line" 2>/dev/null)" = x ] || continue
    [ -d "$d" ] || continue
    [ -n "$(find "$d" -maxdepth 4 -mmin "-$mins" -print -quit 2>/dev/null)" ] || continue
    echo "qargi: warning: the local run $d of $PROJ had activity in the last $mins minutes: its member may be running tests; going on" >&2
  done
  [ -d "/proc/$$" ] || return 0
  common=$(git_common "$REPO") || return 0
  anc=" "; q=$$
  while [ -n "$q" ] && [ "$q" -gt 1 ]; do anc="$anc$q "; q=$(awk '/^PPid:/ {print $2}' "/proc/$q/status" 2>/dev/null); done
  for p in /proc/[0-9]*; do
    pid=${p#/proc/}
    case $anc in *" $pid "*) continue;; esac
    suite_cmdline "$pid" || continue
    q=$(awk '/^PPid:/ {print $2}' "$p/status" 2>/dev/null)
    [ -z "$q" ] || ! suite_cmdline "$q" || continue   # a worker of a run counted already
    a=$pid   # a suite that runs below the shell of a run in the queue: the queue names that run
    while [ -n "$a" ] && [ "$a" -gt 1 ]; do
      case $qp in *" $a "*) continue 2;; esac
      a=$(awk '/^PPid:/ {print $2}' "/proc/$a/status" 2>/dev/null)
    done
    cwd=$(readlink "$p/cwd" 2>/dev/null) || continue
    [ "$(git_common "$cwd")" = "$common" ] || continue
    echo "qargi: warning: tests/run.sh is running in this repository (pid $pid, in $cwd): two suites at once slow both and can fail on timeouts; going on" >&2
  done
}
# suite_mode COMMAND -> how a suite command runs its steps, from its words: "-j N" and/or "shard I/K" ("" when it names neither)
suite_mode() {
  local mode=''
  if [[ $1 =~ (^|[[:space:]])-j[[:space:]]*([0-9]+)([[:space:]]|$) ]]; then mode="-j ${BASH_REMATCH[2]}"; fi
  if [[ $1 =~ --shard[[:space:]]+([0-9]+/[0-9]+)([[:space:]]|$) ]]; then mode="${mode:+$mode, }shard ${BASH_REMATCH[1]}"; fi
  printf '%s' "$mode"
}
# record_suite BRANCH SHA RESULT SECONDS: the record of the last whole-suite run of BRANCH (the head, the verdict, when, the command, how
# long it took and the mode the command names), which `release status` shows. It also holds `tree`, the tree of the checkout the suite ran in
# (run_suite_logged read it there), and `run`: "command" when the project's test command ran, "gates" when declared gates ran (as run_suite
# chooses). `feature finish` reads both to write its proof line (proof_line). With a skip report from every command of the run it holds `skips` (suite_skips).
# A run of develop may become the skip reference of its identity (skips_reference_keep). A record that cannot be made or written ends the verb with status 1. After a
# pass the record of an earlier run stays. After a fail it goes: an older pass of the same commit would let `feature finish` merge although the newest run failed.
record_suite() {
  local j
  j=$(suite_record "$2" "$3" "$4") || j=''
  record_keep "$1" "$2" "$3" <<<"$j"
  [ "$1" != develop ] || skips_reference_keep "" <<<"$j"
}
# record_keep BRANCH SHA RESULT -> the record on standard input (empty: it could not be made) becomes the record of BRANCH, or the verb ends as record_suite says
record_keep() {
  local f
  if ! record_put "$1"; then
    f=$(rec "$1")
    [ "$3" != pass ] || fail "the record of the whole-suite run of $1 could not be written ($f): this pass does not count, and a record of an earlier run stays as it was"
    record_drop "$1" || fail "the record of the whole-suite run of $1 could not be written, and the record of an earlier run could not be removed ($f): the suite failed at $2, and $f does not say so; remove it before any finish"
    fail "the record of the whole-suite run of $1 could not be written ($f): the suite failed at $2, and the record of an earlier run no longer counts; verify again once the file can be written"
  fi
}
# record_drop BRANCH -> BRANCH has no record of a run any more: the file is removed or, in a directory that refuses that, emptied (every reader takes an empty file for no
# run). Neither needs free space. The status is 1 when the old record is still there.
record_drop() {
  local f; f=$(rec "$1")
  rm -f -- "$f" 2>/dev/null || { : > "$f"; } 2>/dev/null
}
# record_put BRANCH -> the record on standard input becomes the record of BRANCH
record_put() { rdir_put "$(rec "$1")"; }
# rdir_put FILE -> standard input becomes FILE, a file of RDIR: a temporary file beside it and a rename, so that a reader sees the old one or the new one and never a
# part. The status is 1, and the old file stays, when it cannot be written or the input is empty (an empty line too: what `<<<` makes of an empty value).
rdir_put() {
  local t
  t=$(mktemp "$RDIR/.record.XXXXXX") || return 1
  if cat > "$t" && grep -q . "$t" && mv -f "$t" "$1"; then return 0; fi
  rm -f "$t"; return 1
}
# skips_reference COMMAND ENV_ID -> the file that holds the skip reference of the project for that identity (what `verified` compares: the test command or the gates, and
# the id of verify.environment, empty when off). The dot after the project keeps it apart from every record (rec: PROJECT-BRANCH.json); no release verb reads it.
skips_reference() { printf '%s/%s.skips-%s.json' "$RDIR" "$PROJ" "$(printf '%s\n%s' "$1" "$2" | sha256sum | cut -c1-16)"; }
# skips_local -> the record on standard input held to the skip reference of its identity (lib/suite_remote.py local_skips), as JSON; {"ok": false, "text"} when it cannot be
skips_local() {
  local j out; j=$(cat)
  out=$(python3 -I "$(dirname "$HISTW")/suite_remote.py" local --reference "$(skips_reference "$(jq -r '.command // ""' <<<"$j")" "$(jq -r '.environment.id // ""' <<<"$j")")" <<<"$j" 2>/dev/null) || out=''
  jq -ce 'select((.ok | type) == "boolean" and (.text | type) == "string")' <<<"$out" 2>/dev/null || jq -c '{ok: false, text: (.text? // "the list of the lines that develop did not run could not be read")}' <<<"${out:-null}"
}
# skips_digest -> what a plan binds the owner's words to: the lines not run in the record on standard input
skips_digest() { jq -c .skips | sha256sum | cut -c1-40; }
# skips_reference_keep [DIGEST] -> the record on standard input, which just became the record of develop, is the skip reference of its identity from now on (docs/reference/skip-report.md).
# It stays what it was after a record that is no pass with `skips`, and after a pass that left out more than it has, unless DIGEST (skips_digest) says that the owner's words were given for a plan
# with just these lines.
skips_reference_keep() {
  local j f held why
  j=$(jq -c 'select(.result == "pass" and (.skips | type) == "array") | {sha, at, command, environment_id: (.environment.id // null), skips}' 2>/dev/null) || j=''
  [ -n "$j" ] || return 0
  held=$(jq -c '. + {environment: {id: .environment_id}}' <<<"$j" | skips_local); why=''
  if [ "$(jq -r .ok <<<"$held")" != true ]; then
    why=$(jq -r .text <<<"$held")
    [ "${1:-}" = "$(skips_digest <<<"$j")" ] || { echo "note: the list of the lines that develop does not run stays what it was, and changes only with a finish on the owner's words for these lines: $why"; return 0; }
  fi
  f=$(skips_reference "$(jq -r '.command' <<<"$j")" "$(jq -r '.environment_id // ""' <<<"$j")")
  rdir_put "$f" <<<"$j" || { echo "qargi: warning: the skip reference $f could not be written: it stays what it was" >&2; return 0; }
  [ -z "$why" ] || echo "note: the $(jq '.skips | length' <<<"$j") line(s) that this run did not run are the list of develop from now on, on the owner's words: $why"
}
# skips_read FILE [GATE] -> the cases of one skip report as a JSON array of strings, in the order written and with repeats, each after "GATE: " when GATE is given; `null`
# when it is no report: no file, a link, or a last line that is not a whole line `end` (the suite stopped before it was done). An empty line is no case. A second `end`
# before the last line is no report either: two suites wrote into one file, and whether both were done cannot be told.
skips_read() {
  if [ ! -f "$1" ] || [ -L "$1" ]; then echo null; return 0; fi
  jq -Rsc --arg p "${2:+$2: }" 'split("\n") | if .[-1] != "" or .[-2] != "end" then null else .[:-2] | if index("end") != null then null else map(select(test("[^ \t\r]")) | $p + .) end end' "$1" 2>/dev/null || echo null
}
# suite_skips -> the cases the run just made did not run, as one JSON array over its commands (the test command, or each gate that ran, its name before each case);
# `null` when a command of the run left no report. A gate that did not run (an earlier one failed, or another covers it) has none to leave.
suite_skips() {
  local i name
  if [ -z "${SKIPS_DIR:-}" ]; then echo null; return 0; fi
  if [ -z "${GATES:-}" ]; then skips_read "$SKIPS_DIR/suite"; return 0; fi
  while IFS=$'\t' read -r i name; do
    skips_read "$SKIPS_DIR/$(printf 'gate-%03d' "$i")" "$name"
  done < <(jq -rn '[inputs] | to_entries[] | select(.value.result == "pass" or .value.result == "fail") | "\(.key)\t\(.value.name)"' "${GATES_FILE:-/dev/null}" 2>/dev/null) \
    | jq -sc 'if length == 0 or any(.[]; . == null) then null else add end'
}
# suite_record SHA RESULT SECONDS -> the record of the run just made, as one line of JSON (record_suite says what it holds)
suite_record() {
  local gj=null ej run=command
  # with declared gates the record also lists each gate's name, tier and result, in the order they ran
  if [ -n "${GATES:-}" ]; then run=gates; gj=$(jq -sc '.' "${GATES_FILE:-/dev/null}" 2>/dev/null) || gj='[]'; [ -n "$gj" ] || gj='[]'; fi
  # with verify.environment the record also holds what the launcher applied (suite_env_record); off: no such member, the record is as it always was
  ej=$(suite_env_record) || die "the environment of the run cannot be recorded (see above); nothing is recorded"; [ -n "$ej" ] || ej=null
  # the skips go through a file: a long list does not fit in an argument
  jq -nc --arg s "$1" --arg r "$2" --arg t "$(now)" --arg c "$TESTCMD" --argjson d "$3" --slurpfile k <(suite_skips) --arg m "$(suite_mode "$TESTCMD")" --argjson g "$gj" --argjson e "$ej" --arg tr "${SUITE_TREE:-}" --arg run "$run" \
    '{sha:$s, result:$r, at:$t, command:$c, seconds:$d, mode:$m} + (if $tr == "" then {} else {tree:$tr} end) + {run:$run} + (if $g == null then {} else {gates:$g} end) + (if $e == null then {} else {environment:$e} end) + (if $k[0] == null then {} else {skips:$k[0]} end)'
}
# gates_line BRANCH -> "  gates: NAME pass, NAME fail, NAME not run" from the last record of BRANCH; nothing when the record lists no gate. What is no visible character is
# printed as a question mark, here and in the lines of verify.environment: a record may hold the texts of another host (feature verify --on)
gates_line() {
  local f l; f=$(rec "$1"); [ -f "$f" ] || return 0
  l=$(jq -r '(.gates // []) | if length == 0 then empty else map("\(.name) \(.result)") | join(", ") | gsub("[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]"; "?") end' "$f" 2>/dev/null) || return 0
  [ -z "$l" ] || echo "  gates: $l"
}
# skips_line BRANCH -> "  lines not run: N ..." from the last record of BRANCH, when it holds `skips` (suite_skips); nothing for a run with no complete skip report. Lines and not
# cases: a suite may report every line of its log that speaks of a skip, and what such a line says is the suite's own.
skips_line() {
  local f n; f=$(rec "$1"); [ -f "$f" ] || return 0
  n=$(jq -r 'if (.skips | type) == "array" and (has("remote") | not) then .skips | length else empty end' "$f" 2>/dev/null) || return 0
  [ -z "$n" ] || echo "  lines not run: $n (the suite's own report)"
}
# remote_note BRANCH -> for a record of a run on another host, what the verdict line of `feature status` says of it: whose run it was, and whether it counts (remote_record_ok)
remote_note() {
  local j; j=$(cat "$(rec "$1")" 2>/dev/null) || return 0
  if remote_record_ok "$j"; then
    [ -z "$RR_HOST" ] || printf ' (run on another host, %s%s)' "$RR_HOST" "$(jq -r 'if .result == "pass" then "; counts for finish, not for a release" else "" end' <<<"$j")"
  else printf ' (run on another host, %s; %s)' "$RR_HOST" "$(jq -r --arg w "$RR_WHY" 'if .result == "pass" then "it does not count: " + $w else "not signed by an accepted key" end' <<<"$j")"; fi
}
# remote_lines BRANCH -> the lines of the plan of `feature finish` for a pass of a run on another host, which finish_remote_gate has checked; nothing for a run of this host
remote_lines() {
  jq -r 'select(has("remote")) | .remote as $r | ($r.reference | if type == "object" then . else {} end) as $f
    | "whole suite: pass at \(.sha[:7]), run on another host (\($r.principal)), ended \(.at), signature good",
      "  not run there: \(.skips | length) line(s), each also not run here at develop \($f.sha // "" | tostring | .[:7]) (local pass of \($f.at // "" | tostring | .[:10])); not run here, run there: \($f.lacking // "unknown") line(s)"' "$(rec "$1")" 2>/dev/null || true
}
# suite_history_line HEAD -> "  runs of this head, oldest first: fail (ran AT; took Ns), pass (...)": the whole-suite runs of the commit HEAD that the history holds
# (lib/history.py), the newest ten. The record of a branch holds the last run only, so a fail before a pass of the same commit is seen here and nowhere else. It is shown
# and refuses nothing. A run of another host names it, and one of another command or verify.environment says so. A single pass or fail of this host is the run the record
# shows, so it gets no line; a history that cannot be read gets the message of history.py on standard error.
suite_history_line() {
  python3 -I "$(dirname "$HISTW")/history.py" --project "$PROJ" --kind suite --head "$1" --limit 10 --json </dev/null | jq -r --arg c "$TESTCMD" --arg e "${SUITE_ENV_ID:-}" '
    .matched as $m | (.entries | reverse) as $r
    | if $m == 0 or ($m == 1 and ($r[0] | (.result == "pass" or .result == "fail") and (has("host") | not))) then empty
      else "  runs of this head, \(if $m > ($r | length) then "the newest \($r | length) of \($m)" else "oldest first" end): "
        + ($r | map("\(.result) (\(if .host then "on \(.host); " else "" end)\(if .command == $c and (.environment_id // "") == $e then "" else "another command or environment; " end)ran \(.started); took \(.seconds)s)") | join(", ")) end' || true
}
# proof_line BRANCH HEAD -> PROOF_LINE and PROOF_WHY (called directly, never in $( ): a subshell would lose them). The proof line of `feature finish` (docs/flow/git-flow.md,
# .github/proof.py reads it in CI): one line of ASCII, at most 400 bytes, what the verify record of BRANCH says of its head, as a claim and no proof:
#   [qargi-proof] v1 tree TREE head HEAD result pass at YYYYMMDDTHHMMSSZ seconds N qargi VERSION run command|gates suite SHA256 env 16HEX|none
# suite is the sha256 of the record's command (run command) or of its gate identity, jq -cjS '[.gates[] | {name, tier, result}]' (run gates); env is the first 16 hex of the
# sha256 of the record's verify.environment id. PROOF_LINE is empty, and PROOF_WHY is the first condition that failed, unless the record is one qargi would stand behind:
# it names the tree of HEAD now, the project's current command (or declared gates), the current verify.environment, and its time and seconds are well formed.
# The record file is read once, into one snapshot.
PROOF_LINE='' PROOF_WHY=''
PROOF_CLAIM='[claim] The line above is what qargi feature finish read from its verify record and it proves nothing by itself.'
proof_line() {
  local f snap fields cmd sha result tree run at secs envid gstate hastree want ver suite envd mark=$'\x1f'
  local -a vl=()
  PROOF_LINE='' PROOF_WHY=''
  f=$(rec "$1")
  [ -f "$f" ] || { PROOF_WHY='no verify record'; return 0; }
  snap=$(jq -c 'select(type == "object")' "$f" 2>/dev/null) || snap=''
  [ -n "$snap" ] && [ "$(wc -l <<<"$snap")" = 1 ] || { PROOF_WHY='the verify record is malformed'; return 0; }
  [ "$(jq 'has("remote")' <<<"$snap")" = false ] || { PROOF_WHY='the whole suite ran on another host'; return 0; }   # the line would claim a run that the record's host did not make
  # every field starts with a mark, so that an empty one is not lost when the line is split
  fields=$(jq -r --arg m "$mark" 'def s: if type == "string" then . else "" end;
    [ ($m + (.sha | s)), ($m + (.result | s)), ($m + (.tree | s)), ($m + (.run | s)), ($m + (.at | s)),
      ($m + (.seconds | if type == "number" and . >= 0 and . == floor and . < 1e12 then tostring else "" end)),
      ($m + ((.environment // {}) | (.id? // "") | s)),
      ($m + (if (.gates | type) == "array" and (.gates | length) > 0 then (if all(.gates[]; .result == "pass") then "pass" else "other" end) else "none" end)),
      ($m + (if has("tree") then "yes" else "" end)) ] | join("")' <<<"$snap" 2>/dev/null) || { PROOF_WHY='the verify record is malformed'; return 0; }
  fields=${fields#"$mark"}
  IFS=$mark read -r sha result tree run at secs envid gstate hastree <<<"$fields"
  cmd=$(jq -j '(.command | if type == "string" then . else "" end) + "x"' <<<"$snap" 2>/dev/null) || cmd='x'; cmd=${cmd%x}
  [ "$sha" = "$2" ] && [ "$result" = pass ] || { PROOF_WHY='the verify record is not a pass at the head'; return 0; }
  [ -n "$hastree" ] || { PROOF_WHY='the verify record has no tree (verify again with this qargi)'; return 0; }
  want=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "$2^{tree}" 2>/dev/null) || want=''
  [[ $tree =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] && [ "$tree" = "$want" ] || { PROOF_WHY='the recorded tree is not the tree of the head'; return 0; }
  case $run in
    command) [ "$cmd" = "$TESTCMD" ] && [ -z "${GATES:-}" ] || run='';;
    gates) [ "$gstate" = pass ] && [ -n "${GATES:-}" ] || run='';;
    *) run='';;
  esac
  [ -n "$run" ] || { PROOF_WHY="the verify record does not match the project's test command or gates"; return 0; }
  [ "$envid" = "${SUITE_ENV_ID:-}" ] || { PROOF_WHY='the verify record has another verify.environment'; return 0; }
  if ! [[ $at =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] || ! date -u -d "$at" +%s >/dev/null 2>&1 || ! [[ $secs =~ ^[0-9]+$ ]]; then
    PROOF_WHY='the verify record is malformed'; return 0
  fi
  mapfile -t vl < "$QARGI_TOOL/VERSION" 2>/dev/null || vl=()
  ver=${vl[0]:-}
  if [ "${#vl[@]}" != 1 ] || [ "${#ver}" -gt 80 ] || ! [[ $ver =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z.-]+)?$ ]]; then PROOF_WHY='the qargi version is unreadable'; return 0; fi
  if [ "$run" = command ]; then suite=$(printf '%s' "$cmd" | sha256sum | cut -d' ' -f1)
  else suite=$(jq -cjS '[.gates[] | {name, tier, result}]' <<<"$snap" | sha256sum | cut -d' ' -f1); fi
  envd=none; [ -z "$envid" ] || envd=$(printf '%s' "$envid" | sha256sum | cut -c1-16)
  PROOF_LINE="[qargi-proof] v1 tree $tree head $sha result pass at ${at//[-:]/} seconds $secs qargi $ver run $run suite $suite env $envd"
}
wcommit() { dry_stop wcommit; git -C "$WT" commit -q "$@" || die "the commit failed (is a git user.name and user.email set?)"; }


# merge_step INTO_SHA FROM KEY MESSAGE [LABEL] -> MERGED (the merge commit); a --no-ff merge made in a temporary worktree.
# On a conflict nothing moves: the worktree is kept as the place to resolve it (STATE/conflicts/PROJ-KEY) with the merge in
# progress, the conflicted files are listed and the command exits 3. Resolve and commit there, then run the same command with
# --resolved: the commit is used if it is a merge of exactly INTO_SHA and FROM, with nothing left unmerged. Running the command
# again without --resolved while a resolution is waiting is refused, not overwritten. Under review.trailer_policy reject a commit taken with --resolved whose message has
# a line the rule refuses is refused (trailer_merge_gate, finish-trailer-rejected) with its worktree kept, to amend it there. LABEL (default FROM) is what the messages call FROM: a commit
# that is only a sha, like the tagged master merge commit, is named by its tag.
# MERGE_MSG_FILE (empty unless a caller sets it; only feature finish does) names the file that holds the whole message instead of MESSAGE.
# MERGE_EXPECT_TREE (empty unless a caller sets it; feature merge and feature finish do, from --expect-tree) is the tree the merge must have: once the merge
# is built, a merge of another tree is refused (expect_tree_gate, merge-tree-unexpected, exit 1) before merge_step returns, so the caller moves no ref.
# The merge runs with rerere off: with rerere.enabled in the repository git resolves a conflict from its cache, stages the file, leaves no
# unmerged path and still exits non-zero, which would read as a failure without a conflict. A conflict is always one the lead resolves here.
MERGE_MSG_FILE='' MERGE_EXPECT_TREE=''
merge_step() {
  merge_build "$@"
  [ -z "$MERGE_EXPECT_TREE" ] || expect_tree_gate "$MERGED" "$MERGE_EXPECT_TREE" "${QARGI_VERB:-merge}" "${5:-$2}" "$3"
}
# expect_tree_gate MERGED TREE VERB LABEL KEY -> refuses (merge-tree-unexpected, exit 1) when the tree of the merge commit MERGED, read with git's replace objects off
# (the tree the commit stores), is not TREE: a pass counts only for the tree it ran on, and --expect-tree names that tree. LABEL names the branch merged; KEY is
# merge_step's: a resolution kept for --resolved (its .done file) is named, as merge_draft_gate names it. Nothing is moved: the merge commit stays an unreferenced object.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse
expect_tree_gate() {
  local m=$1 want=$2 got donef=$DA_STATE/conflicts/$PROJ-$5.done
  got=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse -q --verify "$m^{tree}" 2>/dev/null) || fail "the tree of the merge of $4 (${m:0:12}) could not be read: nothing was moved"
  [ "$got" != "$want" ] || return 0
  REFUSE_MORE="the merge of $4 as built has the tree $got, and --expect-tree names $want; no ref was moved, tagged or pushed"
  [ ! -f "$donef" ] || REFUSE_MORE+=". The merge you resolved by hand is kept ($donef) and is used again by --resolved: remove that file to merge anew"
  refuse merge-tree-unexpected verb="$3" branch="$4" tree="${got:0:12}" expected="${want:0:12}"
}
# merge_build INTO_SHA FROM KEY MESSAGE [LABEL] -> MERGED: merge_step without the check of MERGE_EXPECT_TREE
merge_build() {
  local into=$1 from=$2 key=$3 msg=$4 label=${5:-$2} dir from_sha files out donef di df dm
  dir=$DA_STATE/conflicts/$PROJ-$key; donef=$dir.done
  from_sha=$(g rev-parse "$from")
  if [ -n "${RESOLVED:-}" ]; then
    # a merge resolved earlier in this command whose refs have not moved yet: used again, so it is never resolved twice
    if [ -f "$donef" ] && read -r di df dm < "$donef" && [ "$di" = "$into" ] && [ "$df" = "$from_sha" ]; then MERGED=$dm; return 0; fi
    if [ -d "$dir" ]; then
      [ -z "$(git -C "$dir" diff --name-only --diff-filter=U)" ] && [ ! -f "$(git -C "$dir" rev-parse --git-path MERGE_HEAD)" ] \
        || die "the merge in $dir is not finished: resolve the conflicts, git add them, git commit, then run this again with --resolved"
      [ "$(git -C "$dir" rev-parse HEAD^1 2>/dev/null)" = "$into" ] && [ "$(git -C "$dir" rev-parse HEAD^2 2>/dev/null)" = "$from_sha" ] \
        || die "the commit in $dir is not a merge of $label into the current head (the branches moved, or it is not a merge commit): remove it with git worktree remove --force $dir and start over"
      MERGED=$(git -C "$dir" rev-parse HEAD)
      # under review.trailer_policy reject the merge the lead committed is held to the rule here, while its worktree is still there to amend it in: the finish would
      # refuse the same merge later. feature.sh names its verb in QARGI_VERB; release.sh, whose one verb that merges is release finish, does not
      trailer_merge_gate "${QARGI_VERB:-release finish}" "${BR:-$label}" "$MERGED" "Reword it there (git -C $dir commit --amend), then run the same command again with --resolved" "the merge you resolved in $dir"
      printf '%s %s %s\n' "$into" "$from_sha" "$MERGED" > "$donef"
      g worktree remove --force "$dir" >/dev/null 2>&1 || rm -rf "$dir"
      return 0
    fi
  elif [ -d "$dir" ]; then
    die "a merge is waiting to be resolved in $dir: finish it there (git add, git commit) and run this again with --resolved, or abandon it with git worktree remove --force $dir"
  elif [ -f "$donef" ] && read -r di df _ < "$donef" && [ "$di" = "$into" ] && [ "$df" = "$from_sha" ]; then
    die "a merge you resolved is waiting to be applied: run this again with --resolved (or abandon it with rm $donef)"
  fi
  rm -f "$donef"
  worktree "$into"
  # with MERGE_MSG_FILE (feature finish, with a proof line) the message is that file, byte for byte: no shortlog (merge.log), no cleanup of the lines
  local -a margs=(-m "$msg")
  [ -z "${MERGE_MSG_FILE:-}" ] || margs=(--no-log --cleanup=verbatim -F "$MERGE_MSG_FILE")
  if out=$(git -C "$WT" -c rerere.enabled=false merge -q --no-ff "${margs[@]}" "$from" 2>&1); then MERGED=$(git -C "$WT" rev-parse HEAD); cleanup; return 0; fi
  files=$(git -C "$WT" diff --name-only --diff-filter=U)
  if [ -z "$files" ] && [ -n "${MERGE_MSG_FILE:-}" ]; then
    # a failure with no conflict while the message was the proof line's file: a hook (commit-msg, pre-merge-commit) may have refused the line, so the merge is made once more with the subject alone,
    # which is the merge finish makes when a hook edits the claim. A failure of that merge too is a failure as for any merge; a conflict stays a conflict.
    git -C "$WT" merge --abort >/dev/null 2>&1 || git -C "$WT" reset -q --hard >/dev/null 2>&1
    echo "note: the merge with the proof line failed (${out%%$'\n'*}); the merge is made with the subject alone, no proof line; CI decides as for any push" >&2
    rm -f "$MERGE_MSG_FILE"; MERGE_MSG_FILE=''
    if out=$(git -C "$WT" -c rerere.enabled=false merge -q --no-ff -m "$msg" "$from" 2>&1); then MERGED=$(git -C "$WT" rev-parse HEAD); cleanup; return 0; fi
    files=$(git -C "$WT" diff --name-only --diff-filter=U)
  fi
  if [ -z "$files" ]; then cleanup; die "merging $label failed without a conflict: $out"; fi
  mkdir -p "$DA_STATE/conflicts"
  g worktree move "$WT" "$dir" >/dev/null 2>&1 || { cleanup; die "the merge of $label conflicts, and the worktree to resolve it in could not be kept; nothing was changed"; }
  WT=''
  echo "qargi: merging $label conflicts. Nothing was changed. Conflicted files:" >&2
  echo "$files" | sed 's/^/  /' >&2
  echo "Resolve them in $dir (the merge is in progress there): edit, git add, git commit." >&2
  echo "Then run the same command again with --resolved. (git worktree remove --force $dir abandons it.)" >&2
  exit 3
}
merge_forget() { local k; for k in "$@"; do rm -f "$DA_STATE/conflicts/$PROJ-$k.done"; done; }   # after the refs moved
# draft_paths REV... -> DRAFT_N, the number of paths under .qargi-drafts/ that git diff --name-only REV... names (a rename counted as the path it adds, a deletion
# not counted), and DRAFT_FILES, the first twenty of them comma-separated; status 1 when the diff cannot be listed. The names are read NUL-separated (a line feed
# in one is shown as ?), each one line of at most 200 characters with no comma or control character.
draft_paths() {
  local raw f
  DRAFT_N=0 DRAFT_FILES=''
  raw=$(set -o pipefail; g diff --ignore-submodules=none --name-only --no-renames --diff-filter=d -z "$@" -- | tr '\n\000' '?\n') || return 1
  while IFS= read -r f; do
    case $f in .qargi-drafts|.qargi-drafts/*) ;; *) continue;; esac
    DRAFT_N=$((DRAFT_N + 1))
    [ "$DRAFT_N" -gt 20 ] || DRAFT_FILES+=${DRAFT_FILES:+,}$(printf '%s' "$f" | tr -d '[:cntrl:]' | tr ',' '_' | cut -c1-200)
  done <<<"$raw"
}
# draft_diff_gate VERB BRANCH WHAT REV... -> refuses (draft-not-mergeable, exit 1) when git diff --name-only REV... names a path under .qargi-drafts/ (draft_paths): a
# member's draft enters the library through qargi skill|tool import --from-run, with its own review and plan, never with the code of a merge. WHAT says what the diff
# is, for the message of a diff that cannot be listed. The refusal names at most twenty paths. REFUSE_MORE, when set, is kept.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse
draft_diff_gate() {
  local verb=$1 branch=$2 what=$3
  shift 3
  draft_paths "$@" || fail "could not list what $what changes, so it is not known whether it carries a draft (.qargi-drafts/): nothing was changed"
  [ "$DRAFT_N" = 0 ] && return 0
  [ "$DRAFT_N" -le 20 ] || REFUSE_MORE="$DRAFT_N paths under .qargi-drafts/ in all; the first twenty are named${REFUSE_MORE:+. $REFUSE_MORE}"
  refuse draft-not-mergeable verb="$verb" branch="$branch" files="$DRAFT_FILES"
}
empty_tree() { # -> the id of the empty tree in the repository's object format
  case $(g rev-parse --show-object-format 2>/dev/null) in
    sha256) echo 6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321;;
    *) echo 4b825dc642cb6eb9a060e54bf8d69288fbee4904;;
  esac
}
# draft_gate BRANCH INTO VERB [LABEL] -> refuses (draft-not-mergeable, exit 1, nothing changed) when BRANCH adds or changes a path under .qargi-drafts/ since it
# parted from INTO (feature merge, feature finish, release finish, the head release push sends): a member's draft enters the library through qargi skill|tool import --from-run, never with the
# code of a merge, and a branch that deletes a draft again is not refused. BRANCH and INTO may be the commits the verb pinned; LABEL (default BRANCH) is the name the
# refusal gives. The diff is from their merge base (git diff INTO...BRANCH would be the same), or, when the two share no history (a detached branch, a snapshot
# master), from the empty tree: every path of BRANCH counts as added, so a draft in it is still refused, and the verb's own check of unrelated history speaks after.
# The merge itself is held to the same rule (merge_draft_gate): a resolution of a conflict can stage a draft that neither side had. So is every other merge
# into a branch that is not an agent branch: feature sync (develop into a feature), the join of master's history in release push, and the fast-forward
# of upstream sync, which brings the upstream line into upstream.into (draft_diff_gate on what it brings); so is the parking branch, which feature park
# resets to develop (refused) and parking_follow fast-forwards to it (left where it is), each against the parking branch's own tree.
draft_gate() {
  local base rc=0
  base=$(g merge-base "$2" "$1" 2>/dev/null) || rc=$?
  if [ "$rc" = 1 ] && [ -z "$base" ]; then
    base=$(empty_tree)
  elif [ "$rc" != 0 ] || [ -z "$base" ]; then
    fail "could not find where ${4:-$1} parted from $2, so it is not known whether it carries a draft (.qargi-drafts/): nothing was changed"
  fi
  draft_diff_gate "$3" "${4:-$1}" "${4:-$1} since it parted from $2" "$base" "$1"
}
# merge_draft_gate INTO MERGED VERB LABEL KEY -> the draft gate on the RESULT of a merge, after merge_step built it and before any ref is updated, tagged or published:
# refuses (draft-not-mergeable, exit 1) when the tree of the merge commit MERGED adds or changes a path under .qargi-drafts/ against INTO, the destination commit it
# was built on. Both inputs may pass the gate on the branch (draft_gate) while a conflict resolved by hand stages a draft, so the merge is held to the rule itself.
# LABEL names the branch merged; KEY is merge_step's: a resolution kept for --resolved (its .done file) is named, to be removed for a resolution anew. A merge that
# is INTO itself (nothing merged) passes. Nothing is moved: the merge commit stays an unreferenced object.
merge_draft_gate() {
  local into=$1 m=$2 donef=$DA_STATE/conflicts/$PROJ-$5.done
  [ "$m" != "$into" ] || return 0
  REFUSE_MORE="the merge of $4 as built (a conflict resolution included) adds them to ${into:0:12}; no ref was moved, tagged or pushed"
  [ ! -f "$donef" ] || REFUSE_MORE+=". The merge you resolved by hand is kept ($donef) and is used again by --resolved: remove that file to merge anew"
  draft_diff_gate "$3" "$4" "the merge of $4 into ${into:0:12}" "$into" "$m"
  REFUSE_MORE=''
}

# secret_scan_base TIP_STATE TIP BEFORE [BRANCH [NEW]] -> the first commit of the range a finish scans for a branch it pushes, the new tip NEW: the tip
# origin has (TIP_STATE found, asked live with remote_tip right before, never fetched), when this repository has it; BEFORE, the branch here before the
# merge, when its tip is not here (the push that would follow is refused anyway, because origin holds a commit the merge does not) or there is no origin.
# When origin has no such branch (absent) the push creates it with every commit of NEW that origin has on no ref, not only the merge: the start is
# then sent_base NEW, from the refs origin has, asked live (empty without NEW). When origin cannot be asked (unchecked) what it has cannot be known,
# and the start is empty. An empty start makes the range the whole history of NEW (secret_scan_check), a superset of what the push sends.
# When origin pushes elsewhere than it fetches (origin_push_differs: remote.origin.pushurl, url.X.pushInsteadOf, a second url), the tip the fetch address reports
# says nothing of the repository the push goes to: with BRANCH the tip is asked there (push_tip) and used when every push address has it and this
# repository has it; otherwise (no BRANCH, or a push address that lacks the branch or cannot be asked) it is empty, so the range is the whole
# history of the new tip (secret_scan_check), a superset of what the push sends. Whether a tip is here is read with replace objects off, as in the scan.
secret_scan_base() {
  if origin_push_differs; then
    [ -n "${4:-}" ] || { printf '\n'; return 0; }
    push_tip "$4"
    if [ "$RSTATE" = found ] && GIT_NO_REPLACE_OBJECTS=1 g cat-file -e "$RTIP^{commit}" 2>/dev/null; then printf '%s\n' "$RTIP"; else printf '\n'; fi
    return 0
  fi
  case $1 in
    found) if GIT_NO_REPLACE_OBJECTS=1 g cat-file -e "$2^{commit}" 2>/dev/null; then printf '%s\n' "$2"; else printf '%s\n' "$3"; fi;;
    absent) sent_base "${5:-}";;
    none) printf '%s\n' "$3";;
    *) printf '\n';;
  esac
}
# sent_base TIP -> the start of a range that holds every commit a push of TIP to origin sends, for a branch origin does not have: origin is asked live
# (git ls-remote origin, bounded like remote_tip) for every ref it has. Of those whose commit is here, git merge-base --all TIP REF... gives the best
# common ancestors of TIP and any of them, each of which origin has with its whole history, and the one that leaves the fewest commits to TIP is
# printed: a push sends no commit that a ref of origin reaches, so the range is a superset of what it sends. Empty, the whole history of TIP, when
# there is no TIP, origin cannot be asked, or none of its refs is here and shares history with TIP. Replace objects are off, as in the scan.
sent_base() {
  local out sha n least='' best=''
  local -a have=()
  { [ -n "${1:-}" ] && command -v timeout >/dev/null 2>&1; } || { printf '\n'; return 0; }
  out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote origin 2>/dev/null </dev/null) || { printf '\n'; return 0; }
  mapfile -t have < <(printf '%s\n' "$out" | awk '$1 ~ /^[0-9a-f]+$/ {print $1}' | LC_ALL=C sort -u \
                      | GIT_NO_REPLACE_OBJECTS=1 g cat-file --batch-check='%(objectname) %(objecttype)' 2>/dev/null | awk '$2 == "commit" {print $1}')
  [ "${#have[@]}" -gt 0 ] || { printf '\n'; return 0; }
  while read -r sha; do
    n=$(GIT_NO_REPLACE_OBJECTS=1 g rev-list --count "$sha..$1" 2>/dev/null) || continue
    if [ -z "$least" ] || [ "$n" -lt "$least" ]; then least=$n best=$sha; fi
  done < <(GIT_NO_REPLACE_OBJECTS=1 g merge-base --all "$1" "${have[@]}" 2>/dev/null)
  printf '%s\n' "$best"
}
# secret_scan_gate VERB LEFT BRANCH=A..B... -> refuses (finish-secret-scan, exit 1) unless the secret scan of each range passes: qargi secret-scan
# (lib/secret_scan.py over gitleaks, with the project's allowlist, $QARGI_CONF/secret-scan/PROJ.allow) of A..B, the commits the finish is about to put
# on BRANCH: from the tip origin has before the push (secret_scan_base) to the new tip, or with no push from the branch before the merge to the merge.
# A missing or skipped secret scan is a failed check: gitleaks not on PATH, an error of the scan, an allowlist that cannot be read, a finding that the
# allowlist does not allow, all refuse, and the refusal carries the verdict line of the scan (which names rule, file, commit and line, never the secret).
# A range whose two ends are one commit holds nothing to push and is not scanned; a range scanned already for another BRANCH (the tag of a release is
# on the master merge commit, so its commits are master's) is not scanned twice. Each pass is said on standard error. LEFT is what a refusal leaves
# (the more: line). Called after the merges are built and before the intent record, a tag, the push or any ref: nothing has moved when it refuses.
secret_scan_gate() { secret_scan_check finish-secret-scan "$@"; }
# push_scan_range BRANCH TIP FALLBACK... -> PSR, the range push_secret_scan scans for a push of TIP to BRANCH on origin: from the tip origin has for
# BRANCH, asked live (push_tip, never fetched) where the push goes: at the push addresses when origin has a push address that is not its fetch address
# (remote.origin.pushurl, url.X.pushInsteadOf, a second url), else at origin. That tip is used when this repository has that commit; else origin's tip of the first
# FALLBACK (the branch BRANCH was cut from: develop for a feature, master for a release or a hotfix) that this repository has, asked the same way; else
# the whole history of TIP (..TIP: origin has none of the branches, their tips are not here, or a push address cannot be asked). Each is a superset of
# what the push sends, which is every commit of TIP that the repository pushed to has on no ref. RSTATE, RTIP and RWHY of the caller are left as they were.
push_scan_range() {
  local br=$1 tip=$2 f RSTATE RTIP RWHY
  shift 2
  for f in "$br" "$@"; do
    push_tip "$f"
    if [ "$RSTATE" = found ] && GIT_NO_REPLACE_OBJECTS=1 g cat-file -e "$RTIP^{commit}" 2>/dev/null; then PSR="$RTIP..$tip"; return 0; fi
  done
  PSR="..$tip"
}
# push_secret_scan VERB LEFT BRANCH TIP FALLBACK... -> refuses (push-secret-scan, exit 1) unless the secret scan of what a push of TIP to BRANCH on
# origin sends passes (push_scan_range, secret_scan_check): every verb that pushes commits runs it right before its push, so no commit reaches
# origin unscanned. The pushes that send no commit of the project are not scanned: the deletion of a branch on origin (feature finish, release
# finish, branch prune), the records of the gate (refs/check-record/1/*, lib/gate_refs.py: commits of the gate's own records, never of the subject)
# and of the shared marshal (refs/qargi/*, lib/marshal_refs.py: claims and finishes, not the project's code).
push_secret_scan() {
  local verb=$1 left=$2 br=$3 tip=$4
  shift 4
  push_scan_range "$br" "$tip" "$@"
  secret_scan_check push-secret-scan "$verb" "$left" "$br=$PSR"
}
# secret_scan_check CODE VERB LEFT BRANCH=A..B... -> secret_scan_gate with the refusal CODE (finish-secret-scan, push-secret-scan). A range ..B (no A) is
# the whole history of B: the range ROOT..B and the commit ROOT, ROOT a root commit of B (every other root is in that range). ROOT is read with
# replace objects off, as the scan reads: a replace ref that made a commit of B parentless would start the range there, while the push sends the
# commits before it.
secret_scan_check() {
  local code=$1 verb=$2 left=$3 spec br a b out rc line seen=' ' outcome n what label root scan
  local -a fields
  shift 3
  for spec in "$@"; do
    br=${spec%%=*} a=${spec#*=}; b=${a#*..} a=${a%%..*}
    [ "$a" != "$b" ] || continue
    case $seen in *" $a..$b "*) continue;; esac
    seen+="$a..$b " line='' what='' root=''
    if [ -z "$a" ]; then
      root=$(GIT_NO_REPLACE_OBJECTS=1 g rev-list --max-parents=0 "$b" 2>/dev/null | head -n 1)
      [ -n "$root" ] || { a=$b; line="secret-scan fail: the root commit of ${b:0:12} could not be read, so its history was not scanned"; rc=1; }
      [ -z "$root" ] || a=$root
    fi
    for scan in range commit; do
      [ -z "$line" ] || break
      if [ "$scan" = range ]; then what="--range $a..$b" label="${a:0:12}..${b:0:12}"; elif [ -z "$root" ]; then continue; else what="--commit $root" label="the root ${root:0:12}"; fi
      # shellcheck disable=SC2086  # what is two words: the option and its value, neither of which holds a blank
      rc=0; out=$(cd "$REPO" && python3 -I "$QARGI_TOOL/lib/secret_scan.py" --project "$PROJ" $what 2>&1 </dev/null) || rc=$?
      line=$(printf '%s\n' "$out" | grep -E '^secret-scan[ :]' | tail -n 1)
      if [ "$rc" = 0 ] && [[ $line == "secret-scan pass "* ]]; then echo "qargi: secret scan of the commits for $br ($label): $line" >&2; line=''; continue; fi
      [ -n "$line" ] || line="secret-scan fail: the scan exited $rc and printed no verdict line"
    done
    [ -n "$line" ] || continue
    outcome=not-run n=0
    if [[ $line =~ ^secret-scan\ fail\ [0-9]+\ commits,\ [0-9]+\ allowed,\ ([0-9]+)\ not\ allowed: ]]; then outcome=findings n=${BASH_REMATCH[1]}; fi
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse
    REFUSE_MORE="$line. $left. The scan again, in $REPO: qargi secret-scan --project $PROJ ${what:---range $a..$b}"
    fields=(verb="$verb" branch="$br" base="${a:0:12}" tip="${b:0:12}" outcome="$outcome" not_allowed="$n" verdict="${line:0:200}")
    if [ "$code" = finish-secret-scan ]; then refuse finish-secret-scan "${fields[@]}"; else refuse push-secret-scan "${fields[@]}"; fi
  done
}
# ---- the attribution lines a finish refuses (review.trailer_policy reject)
# Read only by feature verify and finish, release verify, push and finish (a hotfix included) and a merge taken with --resolved, and only while the stored answers
# hold review.trailer_policy reject: with the rule off the one jq of trailer_load is the whole cost (no git runs, no line is printed, no token changes). The lines are
# the ones qargi review check refuses in a member's series, by the same matcher (scrub_trailer_hit, lib/lib.sh): a co-author line, a generated-with or generated-by
# line and each key of review.reject_trailers, on any line of a message that starts with it after characters that are no letter or digit. The commits read are the
# ones a step brings onto a long-lived branch for the first time: TIP --not each local branch of repo.long_lived (default master and develop) and, in a fork (the
# answers name an upstream), upstream.into, whose line is a third party's that upstream sync only fast-forwards. A commit a long-lived branch holds is never read,
# however it got there, so no rewrite of a pushed branch is ever asked.
TRAILER_LOADED='' TRAILER_ON='' TRAILER_LINE='' TRAILER_KEYS='' TRAILER_UP='' TRAILER_N=0 TRAILER_SHAS='' TRAILER_HITS='' TRAILER_WHY='' TRAILER_FIX='' TRAILER_PASS=''
TRAILER_NOT=()
# trailer_load -> the rule, read from the stored answers ($af) by one jq as the verb runs: TRAILER_ON (1 under reject, else empty); SCRUB_EXTRA, which the matcher
# reads (the keys of review.reject_trailers as scrub_declared reads them, lib/review.sh: a value that is no list is ["?"], which the matcher takes for a hit that says
# so); TRAILER_LINE, the canonical JSON of the rule that the plans of feature finish, release push and release finish add to their token (empty with the rule off);
# TRAILER_KEYS, the keys for a plan line; TRAILER_UP, upstream.into in a fork; and TRAILER_NOT, the arguments that leave the long-lived branches out of the range.
# Each names one branch as a glob whose first letter or digit is in brackets (--glob=refs/heads/[d]evelop): git appends /* to a pattern without a glob character,
# and a pattern that matches no branch adds nothing, so one git log reads the range whichever of the branches exist. A name no branch can have (empty, with a control
# character, a space or one of ~^:?*[\, or without a letter or digit to bracket) is left out: no such branch exists. A read that fails ends the verb, with nothing
# changed: it never counts as the rule off.
trailer_load() {
  local out n
  local -a tl=()
  out=$(jq -r '
    def branch_name: strings | select(test("^[^[:cntrl:] ~^:?*\\[\\\\]+$") and test("[A-Za-z0-9]"));
    ((.review? // {}) | if type == "object" then . else {} end) as $r
    | ($r.trailer_policy // "none") as $p
    | ($r.reject_trailers // [] | if type == "array" then . else ["?"] end) as $x
    | (if $p == "reject" then "on" else "off" end),
      ($x | tojson),
      (if $p == "reject" then {reject_trailers: $x, trailer_policy: "reject"} | tojson else "" end),
      ([$x[] | tostring | gsub("[[:cntrl:]]"; "?")] | join(", ")),
      ((.upstream? // {}) | if type == "object" and length > 0 then [.into // "upstream" | branch_name][0] // "" else "" end),
      ((.repo? // {}) | objects | .long_lived // ["master", "develop"] | arrays | .[] | branch_name)' "$af" 2>/dev/null) \
    || fail "could not read review.trailer_policy, review.reject_trailers, repo.long_lived and upstream.into of $PROJ ($af): nothing was changed"
  mapfile -t tl <<<"$out"
  case ${tl[0]:-} in on) TRAILER_ON=1;; off) TRAILER_ON='';; *) fail "could not read review.trailer_policy of $PROJ ($af): nothing was changed";; esac
  SCRUB_EXTRA=${tl[1]:-} TRAILER_LINE=${tl[2]:-} TRAILER_KEYS=${tl[3]:-} TRAILER_UP=${tl[4]:-}
  [ -n "$SCRUB_EXTRA" ] || fail "could not read review.reject_trailers of $PROJ ($af): nothing was changed"
  TRAILER_NOT=()
  for n in "$TRAILER_UP" "${tl[@]:5}"; do
    [[ $n =~ ^([^A-Za-z0-9]*)([A-Za-z0-9])(.*)$ ]] || continue
    TRAILER_NOT+=("--glob=refs/heads/${BASH_REMATCH[1]}[${BASH_REMATCH[2]}]${BASH_REMATCH[3]}")
  done
  TRAILER_LOADED=1
}
# trailer_scan TIP -> 0 when no commit of the range (TIP --not TRAILER_NOT, read with git's replace objects off) has a line the rule refuses; 1 when one has: TRAILER_N
# is the number of such commits, TRAILER_SHAS the first twenty as 12 hex digits, comma separated, and TRAILER_HITS the text of the more line (each as
# 'SHA line N: "TEXT" (WHY)', joined with '; '); 2 when the range or a message cannot be read (TRAILER_WHY says which, TRAILER_FIX what
# clears that cause): a failed check, never a pass. TIP is a commit id.
# First one git log of the whole range, and its commits as they are stored (below), into files of a directory of its own under TMPDIR (mode 700, removed before the function
# returns: a dry run makes nothing in the state), and one call of the matcher. The patterns are anchored at the start of a line and a record's first line (0x1e and the commit id) matches none, so
# no hit there means no commit has one (TRAILER_PASS=one). A hit, a read that failed or any output that is no hit line (grep can take a message with bytes that are no
# text in the locale for binary data and print no line) sends the check to the pass that decides (TRAILER_PASS=each): the range listed (rev-list, oldest first) and
# each message read alone and matched, as qargi review check reads a member's series.
# The history is the one the commits store (trailer_git): replace refs, the graft file (info/grafts) and the shallow file are not read, since each can cut a commit off
# from its parents and so hide the ones below it from the range. In a shallow clone a range that ends above the boundary reads as in a full one, and a range that reaches a
# commit the clone lacks cannot be listed, which fails the check.
# Messages are read as UTF-8 whatever i18n.logOutputEncoding and i18n.commitEncoding say: in an encoding such as UTF-16 no line of the output would match. A commit
# that names an encoding of its own (%e) is read twice, as git decodes it and as its bytes are stored: git takes the name from the configuration of whoever commits,
# so a message in plain ASCII can name UTF-16, which decodes to other characters, and a message in EBCDIC matches only decoded. A line refused in either is refused.
# git log prints a message up to its first NUL byte, and no encoding that is named behind a NUL in the headers (git commit writes neither, git hash-object --literally
# does), so the commit objects of the range are read as they are stored too (rev-list into one cat-file --batch): one that holds a NUL byte fails the check, with the commit named.
trailer_git() { GIT_NO_REPLACE_OBJECTS=1 GIT_GRAFT_FILE=/dev/null GIT_SHALLOW_FILE='' git -C "$REPO" "$@"; }
trailer_scan() {
  local d rc=0
  TRAILER_N=0 TRAILER_SHAS='' TRAILER_HITS='' TRAILER_WHY='' TRAILER_PASS=''
  TRAILER_FIX='repair the repository (git fsck; git fetch --unshallow for a shallow clone)'   # of the causes that are git's; every other one sets its own
  [[ $1 =~ ^[0-9a-f]{7,64}$ ]] || { TRAILER_WHY="'$1' is no commit id"; TRAILER_FIX='run the verb again with the branch at a commit'; return 2; }
  d=$(mktemp -d "${TMPDIR:-/tmp}/qargi-trailers.XXXXXX") \
    || { TRAILER_WHY="no temporary directory could be made under ${TMPDIR:-/tmp}"; TRAILER_FIX="make room under ${TMPDIR:-/tmp}, or set TMPDIR to a directory that can be written"; return 2; }
  _trailer_scan "$1" "$d" || rc=$?
  rm -rf -- "$d"
  return "$rc"
}
# trailer_stored COMMIT FILE -> writes the message of COMMIT into FILE as the commit object stores it (one git cat-file; the headers are not in it, nothing is decoded)
trailer_stored() { trailer_git cat-file commit "$1" > "$2.object" 2>/dev/null && sed '1,/^$/d' "$2.object" > "$2" 2>/dev/null; }
# trailer_nul FILE -> 0 when FILE holds a NUL byte, 1 when it holds none, 2 when it cannot be read
trailer_nul() { local n; n=$(set -o pipefail; LC_ALL=C tr -cd '\000' < "$1" 2>/dev/null | wc -c) && [[ $n =~ ^[[:space:]]*[0-9]+$ ]] || return 2; [ "$n" -gt 0 ]; }
# trailer_hit_split HIT -> what scrub_trailer_hit printed (LINE:TEXT<TAB>WHY), taken apart: TH_LINE (empty when it names no line), TH_TEXT as it is shown
# (scrub_first_lines) and TH_WHY. The split is at the last TAB: the text is the commit's and can hold TABs, the reason is qargi's and holds none. sed makes it, in time that
# grows with the length of the line (a pattern of the shell takes the square of it), and only the first 64 KiB of the text go on from there. scrub_first_lines drops the
# control characters of ASCII; what else a terminal acts on is dropped here, from the at most 300 characters it leaves: the C1 controls written as UTF-8 (U+0080 to
# U+009F, U+009B among them, which starts a sequence as ESC [ does) and the characters that set the direction of text (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to
# U+2069), again and again until none is left, since dropping one can bring the bytes of another together.
TH_LINE='' TH_TEXT='' TH_WHY=''
trailer_hit_split() {
  local text
  TH_LINE='' TH_TEXT=''
  TH_WHY=$(printf '%s\n' "$1" | LC_ALL=C sed 's/^.*\t//')
  text=$(printf '%s\n' "$1" | LC_ALL=C sed 's/\t[^\t]*$//' | LC_ALL=C cut -b1-65536)
  [[ $text =~ ^([0-9]+): ]] || return 0
  TH_LINE=${BASH_REMATCH[1]} TH_TEXT=$(scrub_first_lines "${text#*:}" \
    | LC_ALL=C sed -e ':a' -e 's/\xc2[\x80-\x9f]\|\xd8\x9c\|\xe2\x80[\x8e\x8f\xaa-\xae]\|\xe2\x81[\xa6-\xa9]//g' -e 'ta')
}
_trailer_scan() { # TIP DIR
  local tip=$1 d=$2 hit hrc revs c n=0 at gitbad enc=1 nul=1   # enc: a commit of the range may name an encoding; nul: one may hold a NUL byte (known to be none only once the range is read)
  local -a rl=()
  if trailer_git -c log.showSignature=false log --no-color --encoding=UTF-8 '--format=%x1e%H %e%n%B' "$tip" --not ${TRAILER_NOT[@]+"${TRAILER_NOT[@]}"} -- > "$d/range" 2>/dev/null; then
    # a commit that names an encoding: the bytes it stores are read too, appended to the same file
    hrc=0; LC_ALL=C grep -aqE $'^\036[0-9a-f]+ .' "$d/range" 2>/dev/null || hrc=$?
    [ "$hrc" != 1 ] || enc=''
    if (set -o pipefail; trailer_git rev-list "$tip" --not ${TRAILER_NOT[@]+"${TRAILER_NOT[@]}"} -- | trailer_git cat-file --batch) > "$d/stored" 2>/dev/null; then
      hrc=0; trailer_nul "$d/stored" || hrc=$?
      [ "$hrc" != 1 ] || nul=''
      if [ -z "$nul" ] && { [ -z "$enc" ] || cat "$d/stored" >> "$d/range" 2>/dev/null; }; then
        hrc=0; hit=$(scrub_trailer_hit "$d/range" 2>/dev/null) || hrc=$?
        if [ "$hrc" = 0 ] && [ -z "$hit" ]; then TRAILER_PASS=one; return 0; fi
      fi
    fi
  fi
  TRAILER_PASS=each
  revs=$(trailer_git rev-list --reverse "$tip" --not ${TRAILER_NOT[@]+"${TRAILER_NOT[@]}"} -- 2>/dev/null) \
    || { TRAILER_WHY="the commits of ${tip:0:12} that no long-lived branch holds could not be listed"
         [ "$(g rev-parse --is-shallow-repository 2>/dev/null)" != true ] || TRAILER_WHY+=": the repository is a shallow clone that lacks some of them; git fetch --unshallow brings them"
         return 2; }
  [ -z "$revs" ] || mapfile -t rl <<<"$revs"
  for c in ${rl[@]+"${rl[@]}"}; do
    if [ -n "$nul" ]; then
      hrc=2; ! trailer_stored "$c" "$d/message" || { hrc=0; trailer_nul "$d/message.object" || hrc=$?; }
      case $hrc in
        1) ;;
        0) TRAILER_WHY="the commit ${c:0:12} holds a NUL byte, and git does not show what stands behind it"
           TRAILER_FIX="reword ${c:0:12} on this branch, as a commit with a refused line is reworded: git then writes it anew without that byte"; return 2;;
        *) TRAILER_WHY="the message of ${c:0:12} could not be read"; return 2;;
      esac
    fi
    trailer_git -c log.showSignature=false log -1 --no-color --encoding=UTF-8 --format=%B "$c" -- > "$d/message" 2>/dev/null \
      || { TRAILER_WHY="the message of ${c:0:12} could not be read"; return 2; }
    gitbad='' hrc=0; hit=$(scrub_trailer_hit "$d/message" 2>/dev/null) || hrc=$?
    if [ "$hrc" = 0 ] && [ -z "$hit" ] && [ -n "$enc" ]; then
      if trailer_stored "$c" "$d/message"; then hit=$(scrub_trailer_hit "$d/message" 2>/dev/null) || hrc=$?; else hrc=1 gitbad=1; fi
    fi
    case $hrc in
      0) ;;
      2) TRAILER_WHY="review.reject_trailers could not be read"; TRAILER_FIX="see that jq runs and that review.reject_trailers of $PROJ is a list of trailer keys (qargi project validate $PROJ)"; return 2;;
      *) TRAILER_WHY="the message of ${c:0:12} could not be read"; [ -n "$gitbad" ] || TRAILER_FIX="see that files under ${TMPDIR:-/tmp} can be written and read"; return 2;;
    esac
    [ -n "$hit" ] || continue
    n=$((n + 1))
    [ "$n" -le 20 ] || continue
    trailer_hit_split "$hit"
    TRAILER_SHAS+=${TRAILER_SHAS:+,}${c:0:12}
    if [ -n "$TH_LINE" ]; then at="line $TH_LINE: \"$TH_TEXT\""
    else at="a line of its message that cannot be shown here (it holds bytes that are no text in this locale)"; fi
    TRAILER_HITS+="${TRAILER_HITS:+; }${c:0:12} $at ($TH_WHY)"
  done
  [ "$n" -le 20 ] || TRAILER_HITS+="; and $((n - 20)) more"
  TRAILER_N=$n
  [ "$n" = 0 ]
}
# trailer_gate VERB BRANCH TIP CLEAR -> with the rule on (trailer_load, read here when the verb has not), refuses (finish-trailer-rejected, exit 1) when a commit of
# BRANCH at TIP that no long-lived branch holds has a line the rule refuses (trailer_scan): the more line names each commit, the line and why, then CLEAR, how to clear
# it for this verb. A range or a message that cannot be read ends the verb (exit 1) and names what clears the cause (TRAILER_FIX): never a pass. With the rule off it returns at once and runs no git.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse
trailer_gate() {
  local rc=0 clear=''
  [ -n "$TRAILER_LOADED" ] || trailer_load
  [ -n "$TRAILER_ON" ] || return 0
  trailer_scan "$3" || rc=$?
  [[ $TRAILER_FIX != reword* ]] || clear=". $4"   # a commit to reword: CLEAR says how
  case $rc in
    0) return 0;;
    1) REFUSE_MORE="$TRAILER_HITS. $4"
       refuse finish-trailer-rejected verb="$1" branch="$2" count="$TRAILER_N" commits="$TRAILER_SHAS";;
    *) fail "$1: the attribution lines of the commits of $2 that no long-lived branch holds could not be checked ($TRAILER_WHY): nothing was run, merged, moved or pushed; clear it: $TRAILER_FIX$clear";;
  esac
}
# trailer_merge_gate VERB BRANCH COMMIT MORE [WHAT] -> the same for one merge commit a finishing verb made or the lead resolved (WHAT, default "the merge this finish
# made": hooks and templates run on them), read by one git cat-file: refused (finish-trailer-rejected, exit 1) when its message has a line the rule refuses. The more
# line says which commit and line, then MORE. A message that cannot be read ends the verb (exit 1). With the rule off it returns at once and runs no git.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse
trailer_merge_gate() {
  local c=$3 d hit hrc=0 at
  [ -n "$TRAILER_LOADED" ] || trailer_load
  [ -n "$TRAILER_ON" ] || return 0
  d=$(mktemp -d "${TMPDIR:-/tmp}/qargi-trailers.XXXXXX") || fail "$1: no temporary directory could be made under ${TMPDIR:-/tmp} for the check of the attribution lines of the merge ${c:0:12}: nothing was moved or pushed"
  if trailer_stored "$c" "$d/message"; then
    hit=$(scrub_trailer_hit "$d/message" 2>/dev/null) || hrc=$?
  else hrc=1; fi
  rm -rf -- "$d"
  [ "$hrc" = 0 ] || fail "$1: the message of the merge ${c:0:12} could not be read for its attribution lines: nothing was moved or pushed"
  [ -n "$hit" ] || return 0
  trailer_hit_split "$hit"
  if [ -n "$TH_LINE" ]; then at="line $TH_LINE of its message: \"$TH_TEXT\""
  else at="a line of its message cannot be shown here (it holds bytes that are no text in this locale)"; fi
  REFUSE_MORE="${c:0:12} is ${5:-the merge this finish made}; $at ($TH_WHY). $4"
  refuse finish-trailer-rejected verb="$1" branch="$2" count=1 commits="${c:0:12}"
}
# trailer_plan_line BRANCH TIP -> with the rule on, the plan line of a finish that the gate passed: the rule, its keys, how many commits of BRANCH at TIP no long-lived
# branch holds (one rev-list --count over the range the gate read) and, in a fork, that the upstream line is not read. Prints nothing with the rule off.
trailer_plan_line() {
  local n up=''
  [ -n "$TRAILER_LOADED" ] || trailer_load
  [ -n "$TRAILER_ON" ] || return 0
  n=$(trailer_git rev-list --count "$2" --not ${TRAILER_NOT[@]+"${TRAILER_NOT[@]}"} -- 2>/dev/null) && [[ $n =~ ^[0-9]+$ ]] \
    || fail "the commits of $1 that no long-lived branch holds could not be counted: nothing was changed"
  [ -z "$TRAILER_UP" ] || up="; the upstream line ($TRAILER_UP) is a third party's and is not read"
  echo "attribution lines (review.trailer_policy reject${TRAILER_KEYS:+; also refused: $TRAILER_KEYS}): none in the $n commit(s) of $1 that no long-lived branch holds$up"
}

# ---- the intent record of a finishing verb (release finish, feature finish)
# A finish pushes origin in one atomic push and moves the local branches after it, so a death between the two leaves origin finished and the
# local refs where they were. Before anything is tagged or pushed the verb writes $DA_STATE/finish-intent/PROJECT-KEY.json (KEY: release-VERSION,
# hotfix-VERSION or feature-NAME) under a lock: the verb, whether it pushes, and for every ref the value it has locally (local_old), the value
# origin has (origin_old) and the value the finish gives it (new; a tag's is filled in once the tag exists, its commit is `commit`), with
# ctx, the other values the remaining steps need, and done, the steps finished after the push. The record is removed when the last step is done.
# A run that finds a record asks origin live (intent_probe): at the new values the push happened and the run does only the steps not marked
# done; at the old values it never happened, the record and the tag it made are dropped and the finish begins again; any other value is
# refused with what differs. Nothing here replaces the plan token: completing is applied like any apply, with --plan and --approved.
intent_file() { printf '%s/finish-intent/%s-%s.json' "$DA_STATE" "$PROJ" "${1//\//_}"; }   # KEY
intent_has() { [ -f "$(intent_file "$1")" ]; }
intent_write() { # KEY JSON: create or replace the record, atomically, under its lock
  dry_stop intent_write
  local f; f=$(intent_file "$1")
  mkdir -p "$(dirname "$f")" && chmod 700 "$(dirname "$f")" 2>/dev/null
  # a flock that failed (or is not installed) took no lock: say so, never write as if it had (status 4, as in pid_lock)
  ( umask 077; lock_open9 "$f.lock"; flock 9 || exit 4; lock_ok 9 "$f.lock"; printf '%s\n' "$2" > "$f.tmp" && mv -f "$f.tmp" "$f" ) || {
    [ $? != 4 ] || flock_die "the intent record $f" "$f.lock"
    die "could not write the intent record $f: nothing was changed"
  }
}
# flock_die WHAT LOCKFILE: ends the verb after a flock that took no lock, saying whether the command is missing or the lock failed
flock_die() {
  command -v flock >/dev/null 2>&1 || die "could not take the lock for $1: the flock command (util-linux) is not installed, so two runs could not be kept apart; nothing was changed"
  die "could not take the lock for $1: flock on $2 failed (does that directory's file system support locks?); nothing was changed"
}
# A pid lock: a directory with the pid of its holder (and a token naming that process, so a pid given to another process later is not taken for it) in it,
# held while a verb runs, so a second verb of the same kind never mistakes the record of a running one for one that was cut off. A lock whose process is
# gone (a death) is taken over; the exit trap removes it. The check "is the holder gone" and the replacement are one step under a short flock on the
# directory's `.pidlock` (held in a subshell nothing outlives), so two takers of a stale lock cannot both get it: the second finds the first's live lock.
# (Not flock held for the verb's whole run: the lease renewer the verb starts would inherit the descriptor, outlive a killed verb and keep it.)
INTENT_LOCK=''
proc_token() { local s a; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 0; read -ra a <<<"${s##*) }"; echo "${a[19]:-}"; }   # PID -> its start time (field 22 of /proc/PID/stat)
proc_alive() { local t; kill -0 "$1" 2>/dev/null || return 1; [ -n "${2:-}" ] || return 0; t=$(proc_token "$1"); [ -z "$t" ] || [ "$t" = "$2" ]; }   # PID [TOKEN]
# pid_lock DIR WHAT -> takes the lock directory DIR for this verb (INTENT_LOCK is DIR, which the exit trap removes); dies "another WHAT is running" when its holder lives
pid_lock() {
  local d=$1 rc=0 out
  mkdir -p "$(dirname "$d")" && chmod 700 "$(dirname "$d")" 2>/dev/null
  out=$( ( lock_open9 "$(dirname "$d")/.pidlock"; flock 9 || exit 4   # a flock that failed (or is not installed) took no lock: say so, never go on as if it had
    lock_ok 9 "$(dirname "$d")/.pidlock"
    if ! mkdir "$d" 2>/dev/null; then
      pid='' tok=''; { read -r pid tok <"$d/pid"; } 2>/dev/null || true
      if [ -n "$pid" ]; then
        if proc_alive "$pid" "$tok"; then echo "$pid"; exit 3; fi
      elif [ -n "$(find "$d" -maxdepth 0 -newermt '-10 seconds' 2>/dev/null)" ]; then echo unknown; exit 3; fi   # no pid yet: a lock made in the last seconds is being taken
      rm -rf -- "$d"; mkdir "$d" || exit 1
    fi
    echo "$$ $(proc_token $$)" > "$d/pid" ) ) || rc=$?
  case $rc in
    0) INTENT_LOCK=$d;;
    3) die "another $2 is running (process $out, $d); nothing was changed";;
    4) command -v flock >/dev/null 2>&1 || die "could not take the lock $d: the flock command (util-linux) is not installed, so two runs of this verb could not be kept apart; nothing was changed"
       die "could not take the lock $d: flock on $(dirname "$d")/.pidlock failed (does that directory's file system support locks?); nothing was changed";;
    *) die "could not take the lock $d";;
  esac
}
intent_lock() { pid_lock "$(intent_file "$1").run" "finish of $1"; }   # KEY
intent_unlock() { [ -z "$INTENT_LOCK" ] || rm -rf "$INTENT_LOCK"; INTENT_LOCK=''; }
intent_get() { jq -r "$2" "$(intent_file "$1")"; }   # KEY JQ_FILTER
intent_update() { # KEY JQ_FILTER [jq args]: rewrite the record in place, under its lock
  dry_stop intent_update
  local f; f=$(intent_file "$1"); shift
  json_update "$f" "$@" || die "could not update the intent record $f"
}
intent_mark() { intent_update "$1" '.done = ((.done + [$s]) | unique)' --arg s "$2"; }   # KEY STEP
intent_marked() { jq -e --arg s "$2" '.done | index($s) != null' "$(intent_file "$1")" >/dev/null 2>&1; }   # KEY STEP
intent_clear() { local f; f=$(intent_file "$1"); rm -f "$f" "$f.lock" "$f.tmp"; }
# intent_probe KEY -> IP is new (origin holds the new values: complete the local steps), old (it holds the old ones: the push never happened) or
# local (a finish with no push: every local ref is at its old or new value). Dies naming each ref that differs, or when origin cannot be asked.
intent_probe() {
  local key=$1 f out='' rc=0 pushed ref lo oo new v cur n=0 nn=0 no=0 diff=''
  f=$(intent_file "$key"); pushed=$(jq -r '.pushed' "$f")
  if [ "$pushed" = true ]; then
    command -v timeout >/dev/null 2>&1 || die "there is no timeout command to bound the question to origin, so I cannot tell whether the interrupted finish reached it"
    # shellcheck disable=SC2046  # the refs of the record are words
    out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote origin $(jq -r '.refs[].ref' "$f") 2>&1) || rc=$?
    [ "$rc" = 0 ] || die "origin could not be asked (${out:0:120}): I cannot tell whether the interrupted finish reached it; nothing was changed"
  fi
  while IFS='|' read -r ref lo oo new; do
    n=$((n + 1))
    if [ "$pushed" = true ]; then
      v=$(awk -v r="$ref" '$2 == r {print $1; exit}' <<<"$out")
      if [ "$v" = "$oo" ]; then no=$((no + 1))
      elif [ -n "$new" ] && [ "$v" = "$new" ]; then nn=$((nn + 1))
      else diff+=$'\n'"  origin $ref is ${v:-absent}; the interrupted finish expected ${oo:-absent} before its push or ${new:-an unrecorded value} after"; fi
    else
      cur=$(g rev-parse -q --verify "$ref" 2>/dev/null || true)
      if [ -n "$new" ] && { [ "$cur" = "$lo" ] || [ "$cur" = "$new" ]; }; then nn=$((nn + 1))
      elif [ -z "$new" ] && [ "$cur" = "$lo" ]; then no=$((no + 1))
      else diff+=$'\n'"  $ref is ${cur:-absent} here; the interrupted finish expected ${lo:-absent} or ${new:-an unrecorded value}"; fi
    fi
  done < <(jq -r '.refs[] | "\(.ref)|\(.local_old)|\(.origin_old)|\(.new)"' "$f")
  [ -z "$diff" ] || die "an interrupted finish ($key) left a record, and the refs are not as it left them:$diff"$'\n'"Nothing was changed. Look at origin and at the branches; when the state is what you want, $(intent_remove_advice "$key")"
  if [ "$pushed" = true ]; then
    if [ "$nn" = "$n" ]; then IP=new; elif [ "$no" = "$n" ]; then IP=old; else die "an interrupted finish ($key) left a record, and origin holds some of its refs but not all (the push is atomic, so something else changed them). Nothing was changed. Look at origin; then $(intent_remove_advice "$key")"; fi
  elif [ "$no" = "$n" ]; then IP=old
  else IP=local; fi
}
# intent_drop KEY [--check] -> the push never happened: remove the tag the interrupted run made (only when it is the one the record names) and the record.
# With --check nothing is removed: it dies, as the removal would, when a tag of that name is not the one the record names (a plan checks this; only an apply removes).
intent_drop() {
  local key=$1 check=${2:-} f ref new commit cur
  f=$(intent_file "$key")
  while IFS='|' read -r ref new commit; do
    cur=$(g rev-parse -q --verify "$ref" 2>/dev/null || true); [ -n "$cur" ] || continue
    if [ "$cur" = "$new" ] || { [ -n "$commit" ] && [ "$(g rev-parse -q --verify "$ref^{commit}" 2>/dev/null || true)" = "$commit" ]; }; then
      [ -n "$check" ] || g tag -d "${ref#refs/tags/}" >/dev/null 2>&1 || true
    else die "$ref exists and is not the tag the interrupted finish made ($cur): nothing was changed"; fi
  done < <(jq -r '.refs[] | select(.ref | startswith("refs/tags/")) | "\(.ref)|\(.new)|\(.commit // "")"' "$f")
  [ -n "$check" ] || intent_clear "$key"
}
# intent_remove_advice KEY -> the words that tell a person to give the record up: the command that removes the file and, when the dead run left its tag here (the one the
# record names), the command that removes the tag too, so the next finish does not die at "the tag exists already"; a tag that is not the record's is said to be left alone
intent_remove_advice() {
  local key=$1 f ref new commit cur out
  f=$(intent_file "$key"); out="remove it with: rm $(printf '%q' "$f")"
  while IFS='|' read -r ref new commit; do
    cur=$(g rev-parse -q --verify "$ref" 2>/dev/null || true); [ -n "$cur" ] || continue
    if [ "$cur" = "$new" ] || { [ -n "$commit" ] && [ "$(g rev-parse -q --verify "$ref^{commit}" 2>/dev/null || true)" = "$commit" ]; }; then
      out+=" and the tag the interrupted finish made here: git -C $(printf '%q' "$REPO") tag -d $(printf '%q' "${ref#refs/tags/}") (check first that origin has no such tag)"
    else out+="; the tag ${ref#refs/tags/} here is not the one it made, so leave it"; fi
  done < <(jq -r '.refs[] | select(.ref | startswith("refs/tags/")) | "\(.ref)|\(.new)|\(.commit // "")"' "$f" 2>/dev/null)
  printf '%s' "$out"
}
# move_ref REF NEW OLD -> update-ref REF to NEW from OLD; done already (REF is NEW) is not an error; any other value is
move_ref() {
  dry_stop move_ref
  local cur; cur=$(g rev-parse -q --verify "$1" 2>/dev/null || true)
  [ "$cur" = "$2" ] && return 0
  g update-ref "$1" "$2" "$3"
}

# no_merge_base A B -> 0 when the branches A and B share no history (git merge-base finds nothing, exit 1: for example a master that is
# one parentless snapshot commit); a missing ref is not that (it fails the other way)
no_merge_base() { local rc=0; g merge-base "$1" "$2" >/dev/null 2>&1 || rc=$?; [ "$rc" = 1 ]; }
# what a merge would bring in, for the plan the person approves: BASE BRANCH. A submodule that .gitmodules sets to `ignore = all` is listed too. With no merge base the files are the difference of the two
# trees (git diff BASE...BRANCH has nothing to compare with and stops with "no merge base")
show_incoming() {
  local base=$1 br=$2 n range="$1...$2"
  if no_merge_base "$base" "$br"; then range="$base $br"; echo "  note: $base and $br share no history (no merge base): the files below are the difference of their trees"; fi
  n=$(g rev-list --count "$base..$br")
  echo "  brings $n commit(s) into $base:"
  g log --format='    %h %s' "$base..$br" | head -30
  [ "$n" -le 30 ] || echo "    ... and $((n - 30)) more"
  # shellcheck disable=SC2086  # RANGE is one range or two refs
  echo "  files changed: $(g diff --ignore-submodules=none --shortstat $range | sed 's/^ *//')"
  # shellcheck disable=SC2086
  g diff --ignore-submodules=none --name-only $range | head -30 | sed 's/^/    /'
  # shellcheck disable=SC2086
  [ "$(g diff --ignore-submodules=none --name-only $range | wc -l)" -le 30 ] || echo "    ... (more files)"
}
# backlog_path -> the file the answer backlog.file names, as a path (~/ expanded, a relative path taken from the repository), or nothing when it is unset
backlog_path() {
  local f; f=$(jq -r '.backlog.file // ""' "$af" 2>/dev/null) || return 0
  [ -n "$f" ] || return 0
  f=${f/#\~/$HOME}
  case $f in /*) ;; *) f=$REPO/$f;; esac
  printf '%s\n' "$f"
}
# backlog_file -> the backlog file for a backlog verb: dies, naming the answer, when it is unset or the file is not there
backlog_file() {
  local f; f=$(backlog_path)
  [ -n "$f" ] || die "no backlog answer for $PROJ: qargi project set $PROJ backlog.file PATH (a markdown file of items written '- [some-id] text'; it may be outside the repository)"
  [ -f "$f" ] || die "the backlog file $f (backlog.file) does not exist"
  printf '%s\n' "$f"
}
# backlog_note BASE BRANCH -> informational, for a finish plan: the open backlog items whose id the messages of the commits BRANCH brings into BASE
# name, among the items of the list under the heading backlog.section when that is set. Prints nothing when backlog.file is unset or its file is missing
# or unreadable (or has no such heading); it never fails and never acts.
backlog_note() {
  local f ids bs
  f=$(backlog_path) && [ -n "$f" ] && [ -f "$f" ] || return 0
  bs=$(jq -r '.backlog.section // ""' "$af" 2>/dev/null) || bs=''
  ids=$(g log --format='%B' "$1..$2" 2>/dev/null | python3 -I "$(dirname "$0")/backlog.py" named "$f" ${bs:+--section "$bs"} 2>/dev/null) || return 0
  [ -z "$ids" ] || echo "  backlog items named in these commits: $ids"
}
# project_load [FLOW_VERB]: PROJ (or inferred) -> af, REPO, TESTCMD, METH. A flow verb (a verb that needs develop and master: feature, release, hotfix, the branch
# housekeeping, the upstream line, the changelog numbers) passes its own name, as the refusal says it ("release start"): on a project whose methodology has no such
# flow (methodology.json flow plain) it is refused here, once for all of them, before it reads or changes anything (methodology-no-flow, exit 2). A gitflow project,
# and the project of a methodology that is not found, is never refused, and no other process starts for it. A methodology whose flow is not gitflow (plain, or a
# flow that cannot be read or is not a valid value: methodology.py flow says unknown) is refused too: the flow verbs fail closed, never run as gitflow. The verbs
# of the other kinds pass no name.
project_load() {
  [ -n "$PROJ" ] || PROJ=$(pymod help infer)
  af=$DA_CONF/projects/$PROJ.json
  [ -f "$af" ] || die "no stored answers for '$PROJ': qargi project attach DIR, or --project"
  REPO=$(jq -r '.repo.path // ""' "$af"); REPO=${REPO/#\~/$HOME}
  [ -d "$REPO/.git" ] || [ -f "$REPO/.git" ] || die "the answers for $PROJ name no local repository (repo.path)"
  METH=$(jq -r '.methodology // "gitflow"' "$af")
  if [ -n "${1:-}" ] && [ "$METH" != gitflow ] \
     && [ "$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import methodology as M; print(M.flow(sys.argv[2]))' "$QARGI_TOOL/lib" "$METH" 2>/dev/null)" != gitflow ]; then
    local fv=$1 PROJECT=$PROJ   # PROJECT: the project of the contract line of the refusal
    case $fv in *[!a-z0-9\ :-]*|[!a-z]*) fv=${fv%% *};; esac   # a verb the user mistyped is named by its area only: the refusal takes a verb of lower-case words
    refuse methodology-no-flow verb="$fv" methodology="$METH"
  fi
  TESTCMD=$(jq -r '.test_command // ""' "$af")
  DETACHED=$(jq -r '(.repo.detached // [])[]' "$af")   # newline-separated: the detached long-lived branches
  DELETE_MERGED=$(jq -r '.branches.delete_merged // "local"' "$af")   # local | local+remote: where feature finish deletes the merged feature branch
  PUSH_FEATURES=$(jq -r '.branches.push_features // "never"' "$af")   # never | when-shared | always: whether the flow pushes feature branches
  PUSH_DEVELOP=$(jq -r 'if .branches.push_develop == false then "false" else "true" end' "$af")   # true (default) | false: whether feature finish pushes develop
  WT_ROOT=$(jq -r '.worktrees.root // ""' "$af"); WT_ROOT=${WT_ROOT/#\~/$HOME}   # where qargi makes worktrees: ROOT/<branch>
  [ -n "$WT_ROOT" ] || WT_ROOT=$DA_STATE/worktrees/$PROJ
  PARK=$(jq -r '.repo.parking_branch // "scratch"' "$af")   # the branch the main checkout rests on while qargi moves develop
  RDIR=$DA_STATE/releases; [ "${QARGI_DRY:-}" = 1 ] || mkdir -p "$RDIR"   # a dry run makes no directory
}

# plain_branch -> the one long-lived branch of the project when its methodology has the plain flow, else nothing
plain_branch() {
  [ "$METH" != gitflow ] && [ "$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import methodology as M; print(M.flow(sys.argv[2]))' "$QARGI_TOOL/lib" "$METH" 2>/dev/null)" = plain ] || return 0
  jq -r '(.repo.long_lived // [])[0] // ""' "$af"
}
# marshal_flow FUNC ARGS...: runs the shell API function FUNC (marshal_check or marshal_start) for a flow verb. Unless the lead gave --assume-unreachable-ok
# (ASSUME_UNREACHABLE, set by the verb's option parsing) it adds --need-remote: a shared marshal whose remote cannot be asked is then an exit 3 and nothing
# is changed. With the flag the verb goes on, and what marshal_store.py wrote into the override file becomes an audit line marshal:unreachable-ok. A project
# whose marshal is local (the default) or off never reaches a remote and is not affected either way.
marshal_flow() {
  local ovf='' frc=0
  if [ -n "${ASSUME_UNREACHABLE:-}" ]; then ovf=$(mktemp "$DA_STATE/.marshal-override.XXXXXX" 2>/dev/null) || ovf=''
  else set -- "$@" --need-remote; fi
  QARGI_MARSHAL_OVERRIDE_OUT=$ovf "$@" || frc=$?
  [ -z "$ovf" ] || marshal_override_audit "$ovf" "$frc"
  return "$frc"
}
# marshal_unreachable_refuse NAME: the end of a flow verb that could not ask the marshal (exit 3, nothing changed; the marshal's own message, printed
# before, says what could not be reached and why). It names the flag of the flow verbs: the marshal's message names the one of qargi marshal check.
marshal_unreachable_refuse() {
  echo "qargi: feature ${verb:-the verb} $1 is refused: the marshal could not be asked, so it is not known whether another lead holds $1. If you know none does, run it again with --assume-unreachable-ok (audited as marshal:unreachable-ok)" >&2
  exit 3
}
# marshal_gate NAME -> asks the marshal whether this identity may change feature NAME. An explicit refusal (status 1, the message already printed) ends the
# verb with exit 1 and changes nothing; so does a shared marshal whose remote cannot be asked (status 3, exit 3) unless --assume-unreachable-ok was given
# (marshal_flow). Warnings pass through on stderr, and any other failure (script missing, an exception) is a warning too.
marshal_gate() {
  local rc=0 err
  err=$(mktemp "$DA_STATE/.marshal-gate.XXXXXX" 2>/dev/null) || err=/dev/null
  marshal_flow marshal_check "$PROJ" "$1" 2>"$err" || rc=$?
  if [ "$err" != /dev/null ]; then
    cat "$err" >&2
    if [ "$rc" = 1 ] && grep -q '^Traceback' "$err"; then rc=70; fi   # an exception also exits 1, but it is not a refusal
    rm -f "$err"
  fi
  [ "$rc" -ne 0 ] || return 0
  [ "$rc" -ne 1 ] || exit 1
  if [ "$rc" = 3 ] && [ -z "${ASSUME_UNREACHABLE:-}" ]; then marshal_unreachable_refuse "$1"; fi
  echo "qargi: warning: the marshal could not be asked (status $rc); going on" >&2
}
# hold_begin NAME / hold_end -> the lease of NAME is renewed while a long step runs. An interrupt leaves through the EXIT trap,
# which stops the renewer; hold_end stops it at once and puts the interrupt traps back.
hold_begin() { trap 'exit 130' INT; trap 'exit 143' TERM; marshal_hold_start "$PROJ" "$1"; }
hold_end() { marshal_hold_stop; trap - INT TERM; }
