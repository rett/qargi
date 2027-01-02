#!/usr/bin/env bash
# `qargi review check OUT` checks a collected series; `qargi review apply` is the step between it and `qargi feature merge NAME BRANCH`: put a collected,
# verified series on a task branch of the real repository.
#
#   review.sh check OUT [--allow-empty] [--lead]                     checks a member's output (RUN_DIR/out, or the run directory) with review_check.py; the
#       registered run's class is validated before the lead's lease is renewed
#   review.sh apply RUN_DIR [--branch BRANCH] [--project P]  agent/<slug> at the run's base with the patches applied; only a run whose manifest, in the
#       copy local verify saved, says DONE
#   review.sh apply --from-saved ID [--branch BRANCH] [--project P]
#       the same from the copy `local verify` saved of the run when it passed ($QARGI_STATE/runs/ID: its OUT, its snapshots, its record),
#       for a run whose directory is gone (a reboot that emptied a tmpfs); the same checks: review check of the saved OUT, local verify
#       --saved ID (the refs against the saved snapshot), the lead's registry for the repository, slug and base. Refused while the run
#       directory still exists (apply that), and once applied (the saved copy records it, as RUN/applied does).
#   review.sh done RUN|--branch BRANCH [--done CMD] [--why TEXT]   the task check
#   review.sh save RUN [--force]                              the final message of a read-only run (standard input) stored as RUN/out/report.md, with a minimal
#       manifest.json when OUT has none; the lead's, for a member whose file tool was refused. No overwrite of a report without --force.
#   review.sh widen RUN_DIR --scope PATH [--scope PATH]... --why TEXT   the lead accepts paths outside the run's SCOPE: a record in its registry line
#       (scope_widened) that check and apply honour and print; task.md and the member's manifest are never written.
#
# The project of apply is the run's, from the lead's registry (the one local prepare recorded), whatever the current directory or QARGI_PROJECT says; --project must
# agree with it (a mismatch is refused), and a run that records no project needs --project. check and save, like local verify and clean, look no project up.
#
# The branch is made in a temporary worktree of the project's repository (repo.path), so the user's checkout is never touched;
# no ref other than the new branch changes. A patch that does not apply removes the worktree and the branch again.
if [ "${1:-}" = check ] && [ -n "${QARGI_MEMBER_RUN:-}" ]; then export DA_NOSETUP=1; fi
. "$(dirname "$0")/lib.sh"
git() { command git "$@" 7>&-; }

# scrub_declared RUN -> 0 when the lead's registry holds, for the run, a take-in scrub (review.scrub) or a trailer policy (review.trailer_policy reject).
# The answers are the copy `local prepare` took into the registry, never the stored project's file; a run with no copy has none.
# SCRUB_CMD gets the command (a JSON string or list of words), SCRUB_TRAILERS the policy, SCRUB_EXTRA the trailer keys review.reject_trailers adds to the
# built-in two (a JSON list of strings; they count only under the policy reject). Each read is checked: one that fails declares a scrub that fails (SCRUB_ERR
# says which read, and scrub_in fails on it before anything else), never a run with no scrub.
scrub_declared() {
  local a rr
  SCRUB_CMD='' SCRUB_TRAILERS=none SCRUB_EXTRA='[]' SCRUB_ERR=''
  reg_load; reg_has "$1" || return 1
  reg_rp rr "$1" || return 1
  a=$(jq -c 'if (.answers | type) == "object" then .answers else empty end' <<<"${LRUNS[$rr]}" 2>/dev/null) \
    || { SCRUB_ERR="could not read the answers of the run in the lead's registry"; return 0; }
  [ -n "$a" ] || return 1
  SCRUB_CMD=$(jq -c '(.review? // {}) | objects | .scrub // empty' <<<"$a" 2>/dev/null) || { SCRUB_ERR="could not read review.scrub of the run"; return 0; }
  SCRUB_TRAILERS=$(jq -r '(.review? // {}) | objects | .trailer_policy // "none"' <<<"$a" 2>/dev/null) || { SCRUB_ERR="could not read review.trailer_policy of the run"; return 0; }
  SCRUB_EXTRA=$(jq -c '(.review? // {}) | objects | .reject_trailers // [] | if type == "array" then . else ["?"] end' <<<"$a" 2>/dev/null) || SCRUB_EXTRA='["?"]'
  [ -n "$SCRUB_CMD" ] || [ "$SCRUB_TRAILERS" = reject ]
}
# task_block_gate RUN DIR -> refuses (task-block-changed) when the task block in DIR (the run directory, or its saved copy) is not the one local prepare
# wrote: its last line against the DONE of the run's registry line, its SCOPE against the scope there. A run whose line has no DONE is not compared.
task_block_gate() {
  local row why
  row=$(reg_json "$1" '{done, scope, task_block}') || return 1
  [ -n "$row" ] || return 0
  why=$(printf '%s\n' "$row" | python3 -I "$(dirname "$0")/task_check.py" block "$2/task.md") || fail "could not compare the task block of $1 with the lead's registry"
  [ -z "$why" ] || refuse task-block-changed run="$(refusal_text "$1")" part="$why"
}
# done_note RUN -> one line for each way the DONE of the run loses the failure of a command: a `;`, a pipe
done_note() {
  local d
  d=$(reg_get "$1" "done"); [ -n "$d" ] || return 0
  ! python3 -I "$(dirname "$0")/done_words.py" --joined "$d" \
    || echo "NOTE the DONE of the run joins commands with ';': only the last one's exit status counts, so a failure before it is not seen"
  ! python3 -I "$(dirname "$0")/done_words.py" --piped "$d" \
    || echo "NOTE the DONE of the run has a pipe: only the exit status of its last command counts, so a failure before it is not seen"
}
# patch_list VAR DIR -> VAR holds the regular files *.patch directly in DIR, sorted by the bytes of their names (LC_ALL=C sort -z, the order
# review_check.py checks the numbering in, whatever the lead's locale; a name with a space or a line break in it stays one name); returns 1 when find, sort
# or tr fails: a list read in part, or not at all, is never taken for the whole (the caller refuses, with nothing changed)
patch_list() {
  local -n _pl=$1
  local _t _pre=$2/
  _pl=()
  # the list is read whole by a command substitution whose status is checked before a name is taken: no reader is left to wait for (bash can lose the
  # status of a process substitution that ends early, and its wait then fails with "not a child of this shell"). $(...) drops a NUL, so each name is
  # printed alone (%f) and ended by a '/', the one byte besides NUL that no name holds; the names sort as the paths that share DIR's prefix would
  _t=$(set -o pipefail; find "$2" -maxdepth 1 -name '*.patch' -type f -printf '%f\0' | LC_ALL=C sort -z | tr '\0' /) || return 1
  [[ $2 != */ ]] || _pre=$2   # the path as find prints it below DIR
  while [ -n "$_t" ]; do _pl+=("$_pre${_t%%/*}"); _t=${_t#*/}; done
}
# same_as_copy DIR LABEL -> the patches of DIR are the copy apply made before local verify ($AP/patches, $n of them) byte for byte: the same names, each file
# the same; else it refuses (exit 1, nothing applied yet; the message ends with $VSTAY, what the refusal leaves of the verify). LABEL names DIR's output in the message.
same_as_copy() {
  local p; local -a sac
  patch_list sac "$1" 2>/dev/null || fail "could not list the patches of $2 $1: $VSTAY"
  [ ${#sac[@]} = "$n" ] || fail "$2 holds ${#sac[@]} patch(es), the copy made before verify $n: $VSTAY"
  for p in "${sac[@]}"; do
    cmp -s -- "$p" "$AP/patches/${p##*/}" || fail "${p##*/} of $2 is not the copy made before verify: $VSTAY"
  done
}
# manifest_done OUT STAGE -> the manifest.json of OUT says status DONE (that string, exactly); else it refuses (apply-not-done, exit 1, nothing applied). STAGE
# is before-verify or after-verify: where the refusal leaves the run (not verified by this apply, or verified as local verify left it). review check passes a
# BLOCKED run, whose report is the honest record of a failed task, and a manifest whose status is no known one, but no review or judge overrides a failed check:
# a series whose manifest does not say DONE is never applied. apply asks it of the run's OUT before local verify and of the lead-owned copy verify saved, whose
# answer decides. The status is named as blocked (BLOCKED, in any case), other (any other text, "done" included) or none (no status, or no manifest to read).
manifest_done() {
  # shellcheck disable=SC2034  # QARGI_VERB is read by refuse (lib/lib.sh): the verb of the contract line
  local st QARGI_VERB="review apply"
  st=$(jq -r 'if type == "object" and (.status | type) == "string" and .status != "" then
                (if .status == "DONE" then "is-done" elif (.status | ascii_upcase | gsub("^\\s+|\\s+$"; "")) == "BLOCKED" then "blocked" else "other" end)
              else "none" end' "$1/manifest.json" 2>/dev/null) || st=none
  [ "$st" != is-done ] || return 0
  case $st in blocked|other) ;; *) st=none;; esac   # an empty file, or more than one document, says nothing
  refuse apply-not-done verb="review apply" out="$1" status="$st" stage="$2"
}
# scrub_run RUN OUT [FILES] -> prints the one verdict line and returns 0 (ok) or 1 (FAIL). The series (OUT/patches, applied with git am --keep-cr on the commit the run's
# base branch had at prepare, as review apply applies it) is made in a throw-away shared clone of the run's repository (the registry's, never the run directory's):
# no worktree entry, branch or tag is made in the repository itself, so no temporary ref is left behind. The policy is checked on the applied commits first;
# then the command runs in the clone, checked out at the tip, with QARGI_SCRUB_BASE and QARGI_SCRUB_TIP set to the range. FILES is where the run's refs.before and
# bare.git are (default RUN; the saved copy for a run applied with --from-saved, whose directory is gone).
# scrub_tmp RUN -> a new temporary directory for a scrub of RUN in the state, scrub-wt.RUN-ID.XXXXXX (scrub-wt.XXXXXX for a RUN that is no run directory): one a killed
# scrub leaves is told by its run's id, and clean --orphans removes it once that run is finished (apply_orphan_scan in local.sh)
scrub_tmp() {
  local id=${1%/}; id=${id##*/}
  case $id in qargi.??????) mktemp -d "$DA_STATE/scrub-wt.$id.XXXXXX";; *) mktemp -d "$DA_STATE/scrub-wt.XXXXXX";; esac
}
scrub_run() {
  local tmp rc=0
  tmp=$(scrub_tmp "$1") || { echo "scrub: FAIL could not make a temporary directory"; return 1; }
  scrub_in "$1" "$2" "$tmp" "${3:-$1}" || rc=$?
  rm -rf -- "$tmp"
  return "$rc"
}
# scrub_check RUN OUT -> the scrub of `review check`, verdict line as scrub_run's: the patches of OUT/patches are copied once into the scrub's temporary
# directory (the lead's; the run directory is a member's to write, and a member's process may still be alive), the copy is scrubbed, and a passing scrub
# records the digest of that copy (scrub_ok_set): what is recorded as passed is what was scrubbed, never the run's patches as they are after the scrub. Each
# listing is checked and a patch that is no regular file by the time it is copied fails the scrub, as in review apply.
scrub_check() {
  local tmp rc=0 p n=0
  local -a src=() cl=()
  tmp=$(scrub_tmp "$1") || { echo "scrub: FAIL could not make a temporary directory"; return 1; }
  if ! patch_list src "$2/patches" 2>/dev/null; then echo "scrub: FAIL could not list the patches of $2/patches"; rc=1
  elif ! mkdir -p "$tmp/in/patches"; then echo "scrub: FAIL could not make a directory for the copy of the patches"; rc=1
  else
    for p in "${src[@]}"; do cp -P -- "$p" "$tmp/in/patches/" 2>/dev/null || { echo "scrub: FAIL could not copy $p"; rc=1; break; }; n=$((n + 1)); done
    if [ "$rc" = 0 ]; then
      if ! patch_list cl "$tmp/in/patches" 2>/dev/null; then echo "scrub: FAIL could not list the copied patches in $tmp/in/patches"; rc=1
      elif [ ${#cl[@]} != "$n" ]; then echo "scrub: FAIL a patch of $2/patches changed while it was copied (not a regular file)"; rc=1
      else scrub_in "$1" "$tmp/in" "$tmp" "$1" || rc=$?; fi
    fi
  fi
  [ "$rc" != 0 ] || scrub_ok_set "$1" "$tmp/in"   # review apply skips the scrub it has just seen pass for this series
  rm -rf -- "$tmp"
  return "$rc"
}
scrub_in() {
  local run=$1 out=$2 tmp=$3 files=$4 repo base sha tip c hit why text rc=0 p revs msg lcrec
  local -a patches=() cmd
  [ -z "${SCRUB_ERR:-}" ] || { echo "scrub: FAIL $SCRUB_ERR"; return 1; }
  repo=$(reg_get "$run" repo); base=$(reg_get "$run" base)
  [ -n "$repo" ] || { echo "scrub: FAIL the registry names no local repository for the run"; return 1; }
  lcrec=$(reg_json "$run" 'has("lifecycle")') || { echo "scrub: FAIL could not read the run's line in the lead's registry"; return 1; }
  if [ "$lcrec" = true ]; then
    sha=$(lc_base_sha "$run") || return 1
  else
  sha=$(awk -v b="refs/heads/$base" '$1=="local" && $2==b {print $3}' "$files/refs.before" 2>/dev/null || true)
  [ -n "$sha" ] || sha=$(git -C "$files/bare.git" rev-parse -q --verify "refs/heads/$base" 2>/dev/null || true)
  fi
  if [ -z "$sha" ] || ! git -C "$repo" cat-file -e "$sha^{commit}" 2>/dev/null; then echo "scrub: FAIL cannot tell the run's base commit (branch '$base')"; return 1; fi
  patch_list patches "$out/patches" 2>/dev/null || { echo "scrub: FAIL could not list the patches of $out/patches"; return 1; }
  if ! { git clone -q --shared --no-checkout -- "$repo" "$tmp/t" && git -C "$tmp/t" -c advice.detachedHead=false checkout -q --detach "$sha"; } >/dev/null 2>&1; then
    echo "scrub: FAIL could not make a temporary checkout of ${sha:0:12}"; return 1
  fi
  for p in "${patches[@]}"; do
    # the lead's hooks and signing do not run on a throw-away commit; the committer is a fixed one (the author is the patch's). --keep-cr: the scrub sees the
    # bytes the member committed (without it git am drops the CR of a line that ends in CRLF); --patch-format=mbox as in apply_series
    if ! git -C "$tmp/t" -c core.hooksPath=/dev/null -c commit.gpgsign=false -c user.name=qargi-scrub -c user.email=scrub@localhost am -q --3way --keep-cr --patch-format=mbox "$p" >/dev/null 2>&1; then
      echo "scrub: FAIL $(basename "$p") does not apply on ${sha:0:12}"; return 1
    fi
  done
  tip=$(git -C "$tmp/t" rev-parse --verify -q HEAD) || { echo "scrub: FAIL could not read the tip of the applied series"; return 1; }
  if [ "$SCRUB_TRAILERS" = reject ]; then
    # the commits are listed whole, and each message is read, before a verdict: a list or a message that cannot be read fails the scrub, never passes as empty
    revs=$(git -C "$tmp/t" rev-list --reverse "$sha..$tip") \
      || { echo "scrub: FAIL could not list the commits of the series (${sha:0:12}..${tip:0:12}) for the trailer policy"; return 1; }
    local -a rl=()
    local hrc
    local IFS=$'\n' -
    set -f
    # shellcheck disable=SC2206  # the split is the point, in memory: a line break is the only separator (IFS) and no pattern is expanded (set -f)
    rl=($revs)
    set +f; IFS=$' \t\n'
    for c in ${rl[@]+"${rl[@]}"}; do
      # the message goes to a file of the lead's (the scrub's directory), its write checked, and grep reads that file
      git -C "$tmp/t" log -1 --format=%B "$c" > "$tmp/message" || { echo "scrub: FAIL could not read the message of ${c:0:12} for the trailer policy"; return 1; }
      hrc=0; hit=$(scrub_trailer_hit "$tmp/message") || hrc=$?
      case $hrc in
        0) ;;
        2) echo "scrub: FAIL could not read review.reject_trailers for the trailer policy"; return 1;;
        *) echo "scrub: FAIL could not read the message of ${c:0:12} for the trailer policy"; return 1;;
      esac
      if [ -n "$hit" ]; then
        why=${hit#*$'\t'}; hit=${hit%%$'\t'*}
        echo "scrub: FAIL $why: ${c:0:12} line ${hit%%:*} of its message carries \"$(scrub_first_lines "${hit#*:}")\""; return 1
      fi
    done
  fi
  if [ -n "$SCRUB_CMD" ]; then
    # the command is read whole, each read checked, before it runs: a read that fails is a failed scrub, never a shorter or an empty command that passes
    local ctype words w
    local -a wl=()
    ctype=$(jq -r 'type' <<<"$SCRUB_CMD" 2>/dev/null) || { echo "scrub: FAIL could not read review.scrub"; return 1; }
    if [ "$ctype" = array ]; then
      # the words are read whole by a command substitution whose status is checked: no reader is left to wait for (bash can lose the status of a process
      # substitution that ends early, and its wait then fails with "not a child of this shell"). $(...) drops a NUL, so each word is one line, its
      # backslashes doubled and its line breaks written \n, which printf %b reads back; a word that holds a NUL (project validate refuses one) fails the scrub
      words=$(jq -r '.[] | tostring | if (explode | any(. == 0)) then error("a word holds a NUL") else gsub("\\\\"; "\\\\") | gsub("\n"; "\\n") end' \
        <<<"$SCRUB_CMD" 2>/dev/null && printf .) || { echo "scrub: FAIL could not read review.scrub"; return 1; }   # the dot keeps an empty last word
      words=${words%.}; cmd=()
      [ -z "$words" ] || mapfile -t wl <<<"${words%$'\n'}" || { echo "scrub: FAIL could not read review.scrub"; return 1; }
      for w in "${wl[@]}"; do printf -v w '%b' "$w"; cmd+=("$w"); done
      # run by a fixed executable, the words its arguments: env takes a first word with a '=' in it for an assignment, runs nothing and exits 0
      cmd=(bash -c 'exec -- "$@"' _ "${cmd[@]}")
    else
      text=$(jq -r '.' <<<"$SCRUB_CMD" 2>/dev/null) || { echo "scrub: FAIL could not read review.scrub"; return 1; }
      cmd=(bash -c "$text")
    fi
    text=$(run_clean "$tmp/t" env QARGI_SCRUB_BASE="$sha" QARGI_SCRUB_TIP="$tip" "${cmd[@]}" </dev/null 2>&1) || rc=$?
    if [ "$rc" != 0 ]; then text=$(scrub_first_lines "$text"); echo "scrub: FAIL ${text:-exit $rc, no output}"; return 1; fi
  fi
  echo "scrub: ok"
}
# The verdict of a passing scrub is recorded for the series it passed. scrub_series_hash OUT -> the sha256 of a version line (qargi-scrub-record/3: a record an
# earlier qargi wrote never matches: one with no version line, under a decoding of the scrub since fixed, and one of version 2, whose check hashed the live
# patches after the scrub, so it may name a series the scrub never passed), the names and contents of OUT/patches/*.patch in order, then of the declared
# scrub (SCRUB_CMD, SCRUB_TRAILERS and SCRUB_EXTRA, so a changed command or trailer list is never taken as passed); returns 1 when the patches cannot be listed
# and hashed whole (find, sort, xargs and sha256sum checked under pipefail), so no record names, and no apply matches, a series read in part. The record is the
# lead's, in its state directory (the run directory is a member's to write, and the saved copy of a run has none): scrub_ok/RUN-ID holds that hash. `review check`
# writes it, over the copy of the patches it scrubbed (scrub_check), when the scrub passes and removes it when the scrub or the check fails; `review apply` skips the scrub when the record names the series it is about
# to apply, and runs it otherwise (a hash that cannot be made matches nothing).
scrub_series_hash() {
  local h
  h=$(set -o pipefail
      { printf 'qargi-scrub-record/3\n'
        ( cd "$1/patches" && find . -maxdepth 1 -name '*.patch' -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum ) || exit 1
        printf '%s\n%s\n%s\n' "$SCRUB_CMD" "$SCRUB_TRAILERS" "$SCRUB_EXTRA"; } | sha256sum | cut -d' ' -f1) || return 1
  [[ $h =~ ^[0-9a-f]{64}$ ]] || return 1
  printf '%s\n' "$h"
}
scrub_ok_file() { printf '%s/scrub_ok/%s' "$DA_STATE" "${1##*/}"; }
scrub_ok_set() { # RUN OUT
  local f rec; f=$(scrub_ok_file "$1"); mkdir -p "$(dirname "$f")" 2>/dev/null || return 0
  rec=$(mktemp "$f.XXXXXX") || return 0
  scrub_series_hash "$2" > "$rec" && mv -T -- "$rec" "$f" || rm -f "$rec"
}
scrub_ok_clear() { rm -f -- "$(scrub_ok_file "$1")"; }
scrub_ok_has() { # RUN OUT -> 0 when the record names this series
  local f h; f=$(scrub_ok_file "$1"); [ -f "$f" ] && [ ! -L "$f" ] || return 1
  h=$(scrub_series_hash "$2") || return 1
  [ "$(head -n 1 -- "$f" 2>/dev/null)" = "$h" ]
}
# widened_of RUN -> the records `qargi review widen` appended to the lead's registry line of RUN (scope_widened), as a compact JSON list; [] when there are none.
# review check and review apply give it to review_check.py as QARGI_SCOPE_WIDENED: the paths it adds to the SCOPE of the task block are accepted, and each record is printed.
widened_of() { local w; w=$(reg_json "$1" 'if (.scope_widened | type) == "array" then .scope_widened else [] end') || return 1; printf '%s\n' "${w:-[]}"; }

verb=${1:-}; shift || true
if [ "$verb" = check ]; then
  # qargi review check OUT [--allow-empty] [--lead]: review_check.py reads one output directory; the lead's registry knows the run it belongs to, so the
  # A registered run's class is validated before its feature lease is renewed (no project is needed, none is loaded).
  . "$(dirname "$0")/marshal.sh"
  # the argument is a run's OUT (the run is its parent directory) or the run directory itself, which review_check.py also takes (RUN/out)
  SRUN='' SOUT=''
  for a in "$@"; do
    case $a in -*) ;; *)
      SOUT=$(python3 -I "$QARGI_TOOL/lib/reports.py" output "$a") || exit 1
      SRUN=$(dirname "$SOUT")
      break;;
    esac
  done
  MCALL=''; mcrc=0; member_call || mcrc=$?
  case $mcrc in 0) MCALL=1;; 1) ;; *) member_call_refuse "review check";; esac
  CLASS_RUN=''   # set below only for the lead's check of a run of its registry: an inherited value never names the run whose records are read
  if [ -z "$MCALL" ] && [ -n "$SRUN" ] && [ -f "$SRUN/refs.before" ] && [ -f "$SRUN/ability" ]; then
    reg_load
    CLASS_RUN=$SRUN
    if ! reg_has "$CLASS_RUN"; then
      CLASS_RUN=$(reg_id "${SRUN##*/}") || { echo "qargi: the lead's registry names no run for $SRUN; its class is unknown" >&2; exit 3; }
    fi
    actor_run_check "review check" "$CLASS_RUN" || exit $?   # a coordinator label: the run whose lease is renewed below is of its feature, whatever the argument looked like
    RCLASS=$(run_class "$CLASS_RUN") || exit 3
    lc_ready "$CLASS_RUN" || exit 3
    [ "$LC_SCHEMA" != true ] || lc product-matches "$CLASS_RUN" >/dev/null || exit 3
    marshal_touch_run "$CLASS_RUN"   # renew only after the lead's authoritative class validation
    # the runtime the run was prepared for, from the lead's registry line only (never from a file of the run directory, which a member can write): printed for a run of a
    # project that had extra runtimes at prepare (reg_extras), and for no other. The model is the one asked for: no runtime reports which model answered, so the line says
    # "requested at prepare", and "override verified" when the runtime's per-dispatch model override is (never "confirmed").
    rt=''; ! reg_extras "$CLASS_RUN" || rt=$(reg_get "$CLASS_RUN" runtime)
    if [ -n "$rt" ]; then
      md=$(reg_get "$CLASS_RUN" model); mc=''
      if [ -n "$md" ]; then
        if reg_is "$CLASS_RUN" '.model_confirmed'; then mc=' (requested at prepare, override verified)'; else mc=' (requested at prepare, not confirmed)'; fi
        md=" model=$md"
      fi
      printf 'runtime=%s%s%s\n' "$rt" "$md" "$mc" | LC_ALL=C tr -d '\000-\010\013-\037\177'
    fi
  fi
  # The lead's check of a report-only run of its registry leaves one entry in the history of the project (lib/history.py): the facts of the report come from
  # review_check.py through a file of the state, the rest from the registry's line of the run. Evidence only: the exit status below is the check's.
  HFACTS=''
  if [ -z "$MCALL" ] && [ -n "${CLASS_RUN:-}" ]; then HFACTS=$(mktemp "$DA_STATE/.review-facts.XXXXXX" 2>/dev/null) || HFACTS=''; fi
  # the paths `qargi review widen` added to the SCOPE of a run of the lead's registry, from its registry line only (always set: an inherited value never counts)
  WIDENED=''; if [ -z "$MCALL" ] && [ -n "${CLASS_RUN:-}" ]; then WIDENED=$(widened_of "$CLASS_RUN") || exit 1; task_block_gate "$CLASS_RUN" "$SRUN"; done_note "$CLASS_RUN"; fi
  rc=0; QARGI_REVIEW_FACTS=$HFACTS QARGI_SCOPE_WIDENED=$WIDENED python3 -I "$(dirname "$0")/review_check.py" "$@" || rc=$?
  if [ -n "$HFACTS" ]; then
    if [ -s "$HFACTS" ]; then
      hproj=$(reg_get "$CLASS_RUN" project)
      if reg_is "$CLASS_RUN" 'has("lifecycle")'; then hsha=$(lc_base_sha "$CLASS_RUN" 2>/dev/null) || hsha=''
      else hsha=$(awk -v b="refs/heads/$(reg_get "$CLASS_RUN" base)" '$1=="local" && $2==b {print $3}' "$CLASS_RUN/refs.before" 2>/dev/null | head -n 1); fi
      if [ -n "$hproj" ]; then
        python3 -I "$(dirname "$0")/history_write.py" review --project "$hproj" --run "${CLASS_RUN##*/}" --slug "$(reg_get "$CLASS_RUN" slug)" --facts "$HFACTS" --out="$SOUT" \
          --base="$(reg_get "$CLASS_RUN" base)" --base-sha="$hsha" --role="$(reg_get "$CLASS_RUN" ability)" --class="$RCLASS" --profile="$(reg_get "$CLASS_RUN" profile)" --runtime="$(reg_get "$CLASS_RUN" runtime)" \
          --model="$(reg_get "$CLASS_RUN" model)" || true
      fi
    fi
    rm -f -- "$HFACTS"
  fi
  # The project's declared take-in scrub (answers review.scrub and review.trailer_policy; neither set: nothing more is checked or printed) runs on a series
  # that has patches, after the check above; a failing scrub fails the check
  if [ -n "$MCALL" ]; then
    echo "scrub: not run (a member's structural check; the lead's check runs it)"
  elif [ "$rc" != 2 ] && [ -n "$SRUN" ] && [ -d "$SOUT/patches" ] && (cd -- "$SOUT/patches" 2>/dev/null && compgen -G '*.patch' >/dev/null) && scrub_declared "$SRUN"; then
    if [ "$rc" != 0 ]; then echo "scrub: not run (the series check failed)"
    elif ! scrub_check "$SRUN" "$SOUT"; then rc=1; fi
    [ "$rc" = 0 ] || scrub_ok_clear "$SRUN"
  fi
  exit "$rc"
fi
if [ "$verb" = save ]; then
  # qargi review save RUN [--force]: a read-only run whose member returned its report as its final message (its file tool refused, or it has none): the lead
  # stores the message from standard input as RUN/out/report.md, with a minimal manifest.json when OUT has none. No shell text of the member is involved.
  SRUN='' FORCE=''
  for a in "$@"; do
    case $a in
      --force) FORCE=1;;
      -*) usage_die "unknown option $a (usage: qargi review save RUN [--force] < MESSAGE)";;
      *) [ -z "$SRUN" ] || usage_die "unexpected argument $a (usage: qargi review save RUN [--force] < MESSAGE)"; SRUN=$a;;
    esac
  done
  [ -n "${SRUN%/}" ] || usage_die "usage: qargi review save RUN [--force] < MESSAGE (the member's final message on standard input)"
  # the lead's, as `review apply` is: the guard refuses it from a member. Only the variable refuses it here; the lead's save made from a directory in a run (member_call) stores the report
  [ -z "${QARGI_MEMBER_RUN:-}" ] || die "qargi review save is the lead's: a member returns its report in its final message and the lead stores it"
  SRUN=${SRUN%/}
  [ -d "$SRUN" ] && [ ! -L "$SRUN" ] || die "$SRUN is not a run directory (a link, or no such directory): nothing was written"
  RUN=$(readlink -f -- "$SRUN") || die "no such run directory: $SRUN"
  SOUT=$RUN/out
  { [ -f "$RUN/refs.before" ] && [ -f "$RUN/ability" ] && case ${RUN##*/} in qargi.??????) true;; *) false;; esac; } \
    || die "$RUN is not a run prepared by qargi local prepare: nothing was written"
  reg_load; reg_has "$RUN" || die "the lead's registry names no run $RUN (a directory a member made is not one): nothing was written"
  RCLASS=$(run_class "$RUN") || exit 3
  [ "$RCLASS" = read-only ] \
    || die "$RUN is not a read-only run ($(cat "$RUN/ability" 2>/dev/null || echo build)): its product is patches, and the lead takes them in with qargi local verify; nothing was written"
  [ -d "$SOUT" ] && [ ! -L "$SOUT" ] || die "$SOUT is a link or not a directory: a member put it there (look at the run); nothing was written"
  [ ! -t 0 ] || usage_die "give the member's final message on standard input: qargi review save $SRUN < message.md"
  MSG=$(mktemp "$SOUT/.report.XXXXXX") || die "could not write in $SOUT: nothing was written"
  trap 'rm -f -- "$MSG"' EXIT
  head -c 1048577 > "$MSG" || fail "could not read the message from standard input: nothing was written"
  grep -q '[^[:space:]]' "$MSG" || die "the message on standard input is empty: nothing was written"
  [ -z "$(tail -c 1 "$MSG")" ] || echo >> "$MSG"
  if [ -z "$FORCE" ] && { [ -e "$SOUT/report.md" ] || [ -L "$SOUT/report.md" ]; }; then
    die "$SOUT/report.md exists already: nothing was written (--force replaces it)"
  fi
  rbase=$(reg_get "$RUN" base)
  if reg_is "$RUN" 'has("lifecycle")'; then rsha=$(lc_base_sha "$RUN") || exit 3
  else rsha=$(awk -v b="refs/heads/$rbase" '$1=="local" && $2==b {print $3}' "$RUN/refs.before" 2>/dev/null | head -n 1); fi
  python3 -I "$QARGI_TOOL/lib/reports.py" publish "$SOUT" "$MSG" "report.md" "$rbase" "$rsha" \
    "$(reg_get "$RUN" ability)" "$(reg_get "$RUN" slug)" "the report is the final message, stored by the lead (qargi review save)" || exit 1
  echo "next: qargi review check $SOUT --lead"
  exit 0
fi
# url_same URL -> the URL without a trailing / and .git, as two URLs of one repository are compared (widen and review apply)
url_same() { local u=${1%/}; u=${u%.git}; printf '%s' "${u%/}"; }
if [ "$verb" = widen ]; then
  # qargi review widen RUN_DIR --scope PATH [--scope PATH]... --why TEXT: the lead accepts paths outside the SCOPE it set at local prepare. One record (at, by, lead, old,
  # new, added, why) is appended to scope_widened in the run's line of the lead's registry, under the registry's lock; RUN/task.md and the member's manifest are never
  # written. review check and review apply then accept the added paths and print who widened the scope, when and why. It only adds paths (a path inside the scope already
  # is not added, and none left is a refusal), and refuses a member, a run that is not the lead's, read-only, closed, cleaned or applied (or being applied), a run whose
  # task block records no SCOPE, a path that is not a plain relative path, holds a pattern or reaches a protected location of the guard (a project's skills or agents
  # directory, or a directory that holds one at the run's base), a run whose base tree cannot be read, and an empty reason. A refusal changes nothing. What the
  # series itself adds below a widened path in such a location is failed by review_check.py.
  WRUN='' WWHY='' WHY_SET='' WADD=()
  WUSE='usage: qargi review widen RUN_DIR --scope PATH [--scope PATH]... --why TEXT'
  while [ $# -gt 0 ]; do
    case $1 in
      --scope) need_val "$1" $#; WADD+=("$2"); shift 2;;
      --why) need_val "$1" $#; WWHY=$2; WHY_SET=1; shift 2;;
      -*) usage_die "unknown option $1 ($WUSE)";;
      *) [ -z "$WRUN" ] || usage_die "unexpected argument $1 ($WUSE)"; WRUN=$1; shift;;
    esac
  done
  [ -n "${WRUN%/}" ] && [ ${#WADD[@]} -gt 0 ] && [ -n "$WHY_SET" ] || usage_die "$WUSE"
  # the lead's: the guard refuses the verb to a member, and so does the verb itself, for the member mark and for a call made from a directory in a run
  [ -z "${QARGI_MEMBER_RUN:-}" ] || refuse widen-lead-only verb="review widen"
  mcrc=0; member_call || mcrc=$?
  case $mcrc in 0) refuse widen-lead-only verb="review widen";; 1) ;; *) member_call_refuse "review widen";; esac
  WRUN=${WRUN%/}
  [ -d "$WRUN" ] && [ ! -L "$WRUN" ] || fail "$WRUN is not a run directory (a link, or no such directory): nothing was changed"
  RUN=$(readlink -f -- "$WRUN") || fail "no such run directory: $WRUN"
  { [ -f "$RUN/refs.before" ] && [ -f "$RUN/ability" ] && case ${RUN##*/} in qargi.??????) true;; *) false;; esac; } \
    || fail "$RUN is not a run prepared by qargi local prepare: nothing was changed"
  reg_load; reg_has "$RUN" || fail "the lead's registry names no run $RUN (a directory a member made is not one): nothing was changed"
  actor_run_check "review widen" "$RUN" || exit $?
  # wrefuse REASON TEXT: the refusal of this widening, TEXT first (what exactly was refused), then the rule (lib/refusals.json widen-refused)
  wrefuse() { echo "qargi: $2" >&2; refuse widen-refused verb="review widen" run="$RUN" reason="$1"; }
  [[ $WWHY =~ [^[:space:]] ]] || wrefuse no-reason "--why is empty: say why the scope is widened (it is recorded and printed with every check of the run)"
  [[ $WWHY != *[[:cntrl:]]* ]] || wrefuse no-reason "--why holds a control character (a line break, a tab): give the reason as one line"
  [ "${#WWHY}" -le 500 ] || wrefuse no-reason "--why is longer than 500 characters: give the reason in short"
  # the guards read the registry in the verb's own shell (reg_val): a read that fails ends the verb, never reads as a run that is neither closed nor cleaned
  reg_val wcl "$RUN" cleaned; [ -z "$wcl" ] || wrefuse taken-in "$RUN was cleaned: nothing of it is taken in any more"
  reg_val wcl "$RUN" closed; [ -z "$wcl" ] || wrefuse taken-in "$RUN is closed ($(reg_get "$RUN" closed_by)): its patches were taken in already"
  RCLASS=$(run_class "$RUN") || exit 3
  [ "$RCLASS" != read-only ] || wrefuse read-only "$RUN is a read-only run: its product is a report, which has no paths to limit"
  # one lead verb on a run at a time: an apply holds this lock from before its check to its record, so the scope cannot change under it
  lc_lock "$RUN" || exit 3
  wid=${RUN##*/}
  for f in "$DA_STATE/apply/$wid.json" "$RUN/applied" "$DA_STATE/runs/$wid/applied"; do
    if [ -e "$f" ] || [ -L "$f" ]; then wrefuse taken-in "$RUN was applied, or an apply of it was started ($f): its series is taken in already"; fi
  done
  reg_load; reg_val wcl "$RUN" cleaned; reg_val wcc "$RUN" closed; [ -z "$wcl$wcc" ] || wrefuse taken-in "$RUN was closed or cleaned meanwhile"
  # the run's base commit and the lead's repository (the registry's, never the run directory's): a directory that holds a protected location there is refused too.
  # A run made from a repository URL records no local path: its base is read in the repository (repo.path) of the project the registry names for the run, when
  # that project's repo.url is the run's URL (as review apply takes such a run). A base tree that cannot be read is a refusal: nothing is widened unseen.
  wrepo=$(reg_get "$RUN" repo) wurl=$(reg_get "$RUN" url) wsha='' wside=local
  if [ -z "$wrepo" ]; then
    [ -n "$wurl" ] || fail "the lead's registry names no repository for $RUN, so its base tree cannot be read: nothing was changed"
    wside=remote   # the snapshot of a run of a URL holds the URL's refs (remote lines)
    wpj=$(run_project "$RUN") wpf=''
    valid_project "$wpj" && wpf=$DA_CONF/projects/$wpj.json && [ -f "$wpf" ] \
      || fail "$RUN was made from the repository URL $wurl and the lead's registry names no stored project for it, so its base tree cannot be read: nothing was changed"
    whave=$(jq -r '.repo.url // ""' "$wpf" 2>/dev/null) || whave=''
    [ -n "$whave" ] && [ "$(url_same "$whave")" = "$(url_same "$wurl")" ] \
      || fail "$RUN was made from the repository URL $wurl, not from the repository of $wpj (${whave:-no repository URL is recorded for it}), so its base tree cannot be read: nothing was changed"
    wrepo=$(jq -r '.repo.path // ""' "$wpf" 2>/dev/null) || wrepo=''; wrepo=${wrepo/#\~/$HOME}
    [ -n "$wrepo" ] && { [ -d "$wrepo/.git" ] || [ -f "$wrepo/.git" ]; } \
      || fail "the answers of $wpj name no local repository (repo.path) to read the base tree of $RUN in: nothing was changed"
  fi
  if reg_is "$RUN" 'has("lifecycle")'; then wsha=$(lc_base_sha "$RUN") || exit 3
  else wsha=$(awk -v s="$wside" -v b="refs/heads/$(reg_get "$RUN" base)" '$1==s && $2==b {print $3}' "$RUN/refs.before" 2>/dev/null | head -n 1); fi
  [ -n "$wsha" ] || fail "cannot tell the base commit of $RUN, so cannot tell what the paths hold: nothing was changed"
  wold=$(widened_of "$RUN") || fail "nothing was changed"
  # the scope as it is (the SCOPE line of RUN/task.md, read as review_check.py reads it, and the paths earlier records added) and the paths given, checked
  wcalc=$(python3 -I - "$(dirname "$0")" "$RUN/task.md" "$wold" "$wrepo" "$wsha" "${WADD[@]}" 7>&- <<'PY'
import json, os, re, subprocess, sys
lib, task, recs, repo, sha, given = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6:]
sys.path.insert(0, lib)
def stop(m, code=1):                    # 1: a failure; 3: a path refused, 4: no SCOPE, 5: nothing to add (the reason of widen-refused)
    print("qargi: " + m, file=sys.stderr); sys.exit(code)
try:
    text = open(task, errors="replace").read()
except OSError:
    stop("%s cannot be read: the run's task block records no SCOPE to widen" % task, 4)
m = re.search(r"(?m)^[ \t]*(?:[-*][ \t]+)?SCOPE:[ \t]*(.*)$", text)          # as review_check.py task_scope reads it
scope = [p for p in re.split(r"[,\s]+", m.group(1)) if p] if m else []
if scope in ([], ["none"]):
    stop("the task block of the run records no SCOPE (review check then takes the member's own scope[]): there is nothing to widen", 4)
for r in json.loads(recs or "[]"):
    scope += [p for p in (r.get("added") or []) if isinstance(p, str) and p not in scope]
from scope_match import in_scope                                             # the matcher of review_check.py
import guard
try:
    held = [tuple(c) for c in guard.resource_dirs()[0]]
except Exception as e:
    stop("cannot tell the protected locations of the guard (%s)" % (" ".join(str(e).split())[:200] or type(e).__name__))
def reaches(comps, above=True):
    """the protected location a path of these components is in or names, or (above) would hold by its name (the first component of one), or None"""
    for c in held:
        n = len(c)
        if any(tuple(comps[k:k + n]) == c for k in range(len(comps) - n + 1)) or above and any(tuple(comps[-k:]) == c[:k] for k in range(1, min(n, len(comps)) + 1)):
            return "/".join(c)
    return None
if not repo or not sha:
    stop("no repository or base commit to read the run's base tree in")
p = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "-z", "--name-only", sha], capture_output=True)
if p.returncode:
    stop("cannot read the tree of the base commit %s in %s, so cannot tell what the paths hold" % (sha[:12], repo))
files = [f.decode("utf-8", "surrogateescape") for f in p.stdout.split(b"\0") if f]
added, inside = [], []
for g in given:
    p = g[2:] if g.startswith("./") else g
    p = p.rstrip("/")
    comps = p.split("/")
    if not p or g.startswith("/") or re.search(r"[\s,\x00-\x1f\x7f]", g) or any(c in ("", ".", "..") for c in comps):
        stop("--scope '%s': a path inside the repository, relative, with no space, comma, control character, empty, . or .. component in it" % g, 3)
    if any(c in g for c in "*?["):
        stop("--scope '%s' holds a pattern: write each path out (a file or a directory)" % g, 3)
    if ".git" in comps:
        stop("--scope '%s' names the repository's own git directory" % g, 3)
    r = reaches(comps)
    if r:
        stop("--scope '%s' would include %s, a location the guard protects (installed skills or agent definitions): it is never widened to" % (g, r), 3)
    for f in files:
        if f == p or f.startswith(p + "/"):
            if reaches(f.split("/"), above=False):
                stop("--scope '%s' holds %s at the run's base, a location the guard protects (installed skills or agent definitions): it is never widened to" % (g, f), 3)
    if in_scope(p, scope) or p in added:
        inside.append(p)
    else:
        added.append(p)
if not added:
    stop("every path given is inside the SCOPE already (%s): nothing to widen" % ", ".join(scope), 5)
print(json.dumps({"old": scope, "new": scope + added, "added": added, "inside": inside}))
PY
  ) || { wrc=$?; case $wrc in 3) wrefuse path "the path above is refused";; 4) wrefuse no-scope "the run's task block records no SCOPE";; 5) wrefuse nothing-to-add "no path is left to add";; *) fail "nothing was changed";; esac; }
  wby=${QARGI_LEAD:-$(id -un 2>/dev/null || echo unknown)}
  wrec=$(jq -c --arg at "$(now)" --arg by "$wby" --arg user "$(id -un 2>/dev/null || echo unknown)" --arg why "$WWHY" \
    '{at:$at, by:$by, user:$user, old:.old, new:.new, added:.added, why:$why}' <<<"$wcalc") || fail "could not make the record: nothing was changed"
  # appended to the run's line (every line of the run, as reg_mark marks them) under the registry's lock: reg_rewrite (lib.sh) renames only a whole new file over
  # the registry; on any failure, or a signal, the registry and the audit log are left as they were.
  wreg=$DA_STATE/local-runs.jsonl
  widen_line() { # RUN ID RECORD: the line whose run resolves to RUN gets RECORD appended to its scope_widened
    local r
    case $line in *"$2"*) ;; *) return 0;; esac
    r=$(_reg_run_of)
    [ -n "$r" ] && [ "$(readlink -m -- "$r" 2>/dev/null)" = "$1" ] || return 0
    line=$(jq -c --argjson w "$3" '.scope_widened = ((if (.scope_widened | type) == "array" then .scope_widened else [] end) + [$w])' <<<"$line") && hit=1
  }
  [ -f "$wreg" ] && reg_rewrite --hit --text "$wid" widen_line "$RUN" "$wid" "$wrec" || fail "could not record the widened scope in $wreg: nothing was changed"
  # the widening is recorded from here on: an audit line that cannot be written is said, with the record, and the verb ends with 1 after its report
  wst=0
  if ! ( audit_log "review:widen" "$RUN +$(jq -r '.added | join(",")' <<<"$wrec"): $WWHY" ); then
    echo "qargi: the widening is recorded in $wreg and stays recorded (review check and review apply honour it), but its audit line could not be written to $DA_STATE/audit.log; the record: $wrec" >&2
    wst=1
  fi
  echo "widened the SCOPE of $RUN by $wby: added $(jq -r '.added | join(", ")' <<<"$wrec")"
  echo "  old: $(jq -r '.old | join(", ")' <<<"$wrec")"
  echo "  new: $(jq -r '.new | join(", ")' <<<"$wrec")"
  echo "  why: $WWHY"
  [ "$(jq -r '.inside | length' <<<"$wcalc")" = 0 ] || echo "  inside the SCOPE already, not added: $(jq -r '.inside | join(", ")' <<<"$wcalc")"
  echo "recorded in the lead's registry; $RUN/task.md and the member's manifest are unchanged"
  echo "next: qargi review check $RUN/out"
  exit "$wst"
fi
# pick_author: AUTH_MODE (reset | keep), AUTH ("Name <email>") and AUTH_SRC (where it comes from, or why the member's author stays) from the run's answers.
# review.keep_author true keeps the member's author; else git.author, else the repository's user.name/user.email; with none of them the member's stays.
# Both answers are checked as `project validate` checks them: a hand-edited file that breaks them is refused before anything is applied.
AUTH_RE='^([^<>]*[^<>[:space:]]) <([^<>[:space:]@]+@[^<>[:space:]@]+)>$'
pick_author() {
  local keep a n e aj
  # the answers are the run's own, taken into the lead's registry at prepare (run_record: RUN_ANS); the stored file is not read
  aj=${RUN_ANS:-}; [ -n "$aj" ] || aj='{}'
  keep=$(jq -r '(.review // {}) | .keep_author // false | if type == "boolean" then tostring else "bad" end' <<<"$aj" 2>/dev/null) || keep=bad
  [ "$keep" != bad ] || die "review.keep_author in the answers of $PROJ is not true or false (qargi project set $PROJ review.keep_author true); nothing was applied"
  a=$(jq -r '(.git // {}) | .author // "" | if type == "string" then . else error("not a string") end' <<<"$aj" 2>/dev/null) \
    || die "git.author in the answers of $PROJ is not a string like 'Example Author <author@example.com>' (qargi project set $PROJ git.author ...); nothing was applied"
  AUTH='' AUTH_MODE=keep AUTH_SRC=''
  if [ "$keep" = true ]; then AUTH_SRC='answer review.keep_author'; return 0; fi
  if [ -n "$a" ]; then
    { [[ $a =~ $AUTH_RE ]] && [[ $a != *[[:cntrl:]]* ]]; } \
      || die "git.author in the answers of $PROJ is not 'Name <email>' ($a): qargi project set $PROJ git.author 'Example Author <author@example.com>'; nothing was applied"
    AUTH=$a AUTH_MODE=reset AUTH_SRC='answer git.author'; return 0
  fi
  n=$(g config user.name 2>/dev/null || true); e=$(g config user.email 2>/dev/null || true)
  if [ -n "$n" ] && [ -n "$e" ]; then
    # read from the repository's configuration, which a member can also write when it can write the repository: checked as git.author is
    a="$n <$e>"
    { [[ $a =~ $AUTH_RE ]] && [[ $a != *[[:cntrl:]]* ]]; } \
      || die "the repository's user.name and user.email ($a) are not a plain 'Name <email>' (no < > or control characters in the name, no spaces or extra @ in the address): fix them in $REPO, or give git.author (qargi project set $PROJ git.author 'Example Author <author@example.com>'); nothing was applied"
    AUTH=$a AUTH_MODE=reset AUTH_SRC="the repository's user.name and user.email; no answer git.author"; return 0
  fi
  AUTH_SRC='no answer git.author and no user.name and user.email in the repository'
}
# apply_series WT PATCH...: git am --keep-cr of each patch in the worktree, in order (without --keep-cr git am drops the CR of a line that ends in CRLF, and the
# file is no longer the member's), each read as a mail in mbox format (--patch-format=mbox, as review check reads it: git am that tells the format itself follows
# an StGit series to the patch files it lists); with AUTH_MODE=reset every applied commit then has its author set to AUTH (the date stays, the committer is what git am used).
# MEMBERS gets the distinct authors the patches carried. On failure FAIL is the patch and FAILMSG says what failed (a patch that does not apply is aborted, so the worktree is left clean).
apply_series() {
  local wt=$1 p m; shift
  MEMBERS='' failmsg=''
  for p in "$@"; do
    if ! git -C "$wt" am -q --3way --keep-cr --patch-format=mbox "$p" >/dev/null 2>&1; then fail=$p; failmsg="$(basename "$p") does not apply on $sha"; git -C "$wt" am --abort >/dev/null 2>&1 || true; return 0; fi
    m=$(git -C "$wt" log -1 --format='%an <%ae>')
    case "; $MEMBERS;" in *"; $m;"*) ;; *) MEMBERS=${MEMBERS:+$MEMBERS; }$m;; esac
    if [ "$AUTH_MODE" = reset ] && [ "$m" != "$AUTH" ]; then
      # a mechanical rewrite of the commit just made: the lead's hooks do not run on it, it is never signed (no passphrase prompt), and its message is kept
      # as it is (--cleanup=verbatim: a commit.cleanup=strip would drop the lines that start with #)
      git -C "$wt" -c core.hooksPath=/dev/null commit -q --amend --no-edit --cleanup=verbatim --no-gpg-sign --author="$AUTH" >/dev/null 2>&1 \
        || { fail=$p; failmsg="could not reset the author of $(basename "$p") to $AUTH"; return 0; }
    fi
  done
}
RUN_ARG='' BRANCH='' PROJ='' SAVED='' DCMD='' DWHY='' DSET='' DAT=''
DUSE="usage: qargi review done RUN [--at BRANCH-OR-COMMIT] [--done COMMAND --why TEXT] | qargi review done --branch BRANCH --done COMMAND [--why TEXT] [--project P]"
while [ $# -gt 0 ]; do
  case $verb:$1 in
    done:--done) need_val "$1" $#; DCMD=$2 DSET=1; shift 2; continue;;
    done:--why) need_val "$1" $#; DWHY=$2 DSET=1; shift 2; continue;;
    done:--at) need_val "$1" $#; [ -n "$2" ] || usage_die "$DUSE"; DAT=$2; shift 2; continue;;
  esac
  case $1 in
    --project) need_val "$1" $#; PROJ=$2; shift 2;; --branch) need_val "$1" $#; BRANCH=$2; shift 2;;
    --from-saved) need_val "$1" $#; SAVED=$2; shift 2;;
    -*) usage_die "unknown option $1";;
    *) [ -z "$RUN_ARG" ] || usage_die "unexpected argument $1"; RUN_ARG=$1; shift;;
  esac
done
. "$(dirname "$0")/gitflow.sh"
# The project of an apply is the run's: the one `local prepare` recorded in the lead's registry (reg_get project), not the one the current directory or QARGI_PROJECT
# implies, so the verb gives the same answer from any directory. --project stays as an override that must agree with the run. A run that names no project is applied
# with --project only (its repository is still checked against the project's below); a registry that names a project with no stored answers is refused here, with
# the name, rather than as "no stored answers for ''". A run the registry does not know is left to the checks below, which refuse it; with no project to be had
# from --project or from here, it is refused now by the registry's own message.
if [ "$verb" = "done" ]; then
  # shellcheck disable=SC2034  # lib.sh uses the full verb in the refusal contract
  QARGI_VERB="review done"
  case ${RUN_ARG:+run}:$BRANCH in
    run:) [ -z "$PROJ$SAVED" ] && { [ -z "$DSET" ] || [ -n "$DCMD" ]; } || usage_die "$DUSE";;
    :?*) [ -z "$SAVED$DAT" ] && [ -n "$DCMD" ] || usage_die "$DUSE";;
    *) usage_die "$DUSE";;
  esac
  mcrc=0; member_call || mcrc=$?
  case $mcrc in 0) refuse member-lead-verb;; 1) ;; *) member_call_refuse "review done";; esac
  reg_load
  if [ -n "$RUN_ARG" ]; then
    if ! PRUN=$(reg_id "$RUN_ARG"); then PRUN=$(readlink -m -- "$RUN_ARG") || fail "no such run: $RUN_ARG"; fi
    reg_has "$PRUN" || fail "the lead's registry names no run $RUN_ARG: nothing was run"
    actor_run_check "review done" "$PRUN" || exit $?
    PROJ=$(run_project "$PRUN")
  fi
  [ -z "$PROJ" ] || [ -z "$RUN_ARG" ] || { valid_project "$PROJ" && [ -f "$DA_CONF/projects/$PROJ.json" ]; } || fail "$PRUN was prepared for project $PROJ, which has no stored answers: nothing was run"
fi
if [ "$verb" = apply ]; then
  PRUN=''
  if [ -n "$SAVED" ]; then
    case $SAVED in qargi.??????) reg_load; PRUN=$(reg_id "$SAVED") || PRUN='';; esac
  elif [ -n "${RUN_ARG%/}" ]; then
    PRUN=$(readlink -f -- "$RUN_ARG" 2>/dev/null) || PRUN=''
    [ -z "$PRUN" ] || reg_load
  fi
  if [ -n "$PRUN" ] && reg_has "$PRUN"; then
    RPJ=$(run_project "$PRUN")
    if [ -z "$RPJ" ]; then
      [ -n "$PROJ" ] || fail "the lead's registry names no project for $PRUN (its repository was in no stored project when it was prepared): give --project PROJECT, the project of its repository; nothing was applied"
    else
      valid_project "$RPJ" || fail "the lead's registry names '$RPJ' as the project of $PRUN, which is not a project name: nothing was applied"
      [ -z "$PROJ" ] || [ "$PROJ" = "$RPJ" ] \
        || fail "--project $PROJ is not the project of $PRUN: the lead's registry says it was prepared for $RPJ (leave --project out, or give --project $RPJ); nothing was applied"
      [ -f "$DA_CONF/projects/$RPJ.json" ] \
        || fail "$PRUN was prepared for project $RPJ, which has no stored answers (qargi project list shows what is stored; qargi project attach DIR stores a repository again); nothing was applied"
      PROJ=$RPJ
    fi
  elif [ -n "$PRUN" ] && [ -z "$PROJ" ] && [ -z "$(pymod help infer)" ]; then
    fail "$PRUN is not in the lead's registry ($DA_STATE/local-runs.jsonl): only a run made by qargi local prepare on this machine is trusted, and no project is known (give --project); nothing was applied"
  fi
fi
# shellcheck disable=SC2154  # PROJ comes from project_load
project_load
# run_repo_refusal RUN_REPO RUN_URL -> nothing when the repository a run was made from is the repository of the selected project, else the refusal. A run made from a local
# repository is compared by real path; a run made from a URL (no local path recorded) by the URL, against the project's repo.url (a trailing / and .git do not count).
# An empty path with an empty URL names no repository and is left to the registry's own refusal.
run_repo_refusal() {
  local rep=$1 url=$2 have
  if [ -n "$rep" ]; then
    [ "$(readlink -f "$rep")" = "$(readlink -f "$REPO")" ] || printf 'the run was made from %s, not from the repository of %s (%s)' "$rep" "$PROJ" "$REPO"
  elif [ -n "$url" ]; then
    # shellcheck disable=SC2154  # af comes from project_load
    have=$(jq -r '.repo.url // ""' "$af" 2>/dev/null) || have=''
    [ -n "$have" ] && [ "$(url_same "$have")" = "$(url_same "$url")" ] \
      || printf 'the run was made from the repository URL %s, not from the repository of %s (%s)' "$url" "$PROJ" "${have:-no repository URL is recorded for it}"
  fi
  return 0
}
# done_base TIP -> where TIP parted from the feature or long-lived branch nearest to it (empty: none)
done_base() {
  local b m n best='' min=''
  while IFS= read -r b; do
    m=$(g merge-base "$b" "$1" 2>/dev/null) && [ "$m" != "$1" ] || continue
    n=$(g rev-list --count "$m..$1") || continue
    if [ -z "$min" ] || [ "$n" -lt "$min" ]; then min=$n best=$m; fi
  done < <(g for-each-ref --format='%(refname)' refs/heads/feature/ refs/heads/develop refs/heads/master refs/heads/main)
  printf '%s' "$best"
}
# done_failed BRANCH TIP BASE -> the checks that $DCMD would stand in for; 4: none, since it failed there itself or has its verdict
done_failed() {
  local sb
  sb=$(task_check_box) || fail "could not read task_check.sandbox of $PROJ"
  python3 -I "$QARGI_TOOL/lib/task_check.py" failed --repo "$REPO" --branch "$1" --commit "$2" --base "$3" --sandbox "$sb" "--done=$DCMD" </dev/null
}
# done_branch_run: a branch that a run stands behind takes its check from the run: PRUN is set when that run has none yet. A command that failed on the
# work of the branch before is run for itself, and clears that failure only
done_branch_run() {
  local own rc=0 cmd t
  t=$(sha_of "$BRANCH")
  ! jq -e --arg b "$BRANCH" '(.repo.long_lived // ["master", "develop"]) | index($b) != null' "$af" >/dev/null || fail "$BRANCH is a long-lived branch, and a task check is of work before its merge: nothing was run"
  own=$(python3 -I "$QARGI_TOOL/lib/task_check.py" owner --repo "$REPO" --branch "$BRANCH" --project "$PROJ" </dev/null) || rc=$?
  [ "$rc" = 0 ] || fail "whether a run stands behind $BRANCH could not be read: nothing was run"
  [ -n "$own" ] || return 0
  PRUN=${own%%$'\t'*} cmd=${own#*$'\t'}
  if [ -n "$cmd" ] && [ "$cmd" != "$DCMD" ] && [ -n "$t" ]; then
    done_failed "$BRANCH" "$t" "$(done_base "$t")" >/dev/null || rc=$?
    case $rc in 0) ;; 4) PRUN=''; return 0;; *) fail "whether '$DCMD' failed on $BRANCH before could not be read: nothing was run";; esac
  fi
  [ -z "$cmd" ] || fail "$BRANCH is the branch of the run $PRUN, whose check is '$cmd': qargi review done $PRUN runs it, and with --done and --why the lead replaces it; nothing was run"
  actor_run_check "review done" "$PRUN" || exit $?
}
if [ "$verb" = "done" ] && [ -n "$BRANCH" ]; then done_branch_run; fi
# The repository of the run against the selected project's, before anything of the apply is read or resumed (an earlier apply of the run included): a run made from
# a URL is taken to a project only when the URL is the project's own, whether the project came from the registry or from --project.
if [ -n "${PRUN:-}" ] && reg_has "$PRUN"; then
  msg=$(run_repo_refusal "$(reg_get "$PRUN" repo)" "$(reg_get "$PRUN" url)")
  [ -z "$msg" ] || fail "$msg; nothing was $([ "$verb" = apply ] && echo applied || echo run)"
fi

# The apply marker. A run is applied once, and what says so is a record in the lead's own state, $DA_STATE/apply/RUNID.json, not the file `applied` in the run directory
# (a member's to write, and kept only because local.sh reads it). The record is made (exclusively) before the branch is, and says how far the apply got:
# status started (the branch is being made), built (the branch is at `tip`; the remaining steps are not all done), done. A run that finds it started or built
# checks the original collection. A legacy start may be retried before the branch advances.
# a built one is finished from the record (apply_record), the patches are not read again. steps lists the ones of apply_record that are done.
# The path rule is shared with `qargi local clean RUN` (apply_state_drop in local.sh), which removes the record of a run it cleans: apply/RUN-ID.json. The temporary
# directories of an apply carry the run's id in their names (apply-in.RUN-ID.XXXXXX holds the copy of the patches, apply-wt.RUN-ID.XXXXXX the worktree), so the ones
# an apply that was killed leaves are attributed to their run by clean, and to none by `local clean --orphans`.
apply_rec_file() { printf '%s/apply/%s.json' "$DA_STATE" "${1##*/}"; }   # RUN
apply_mark() { json_update "$amark" '.steps = ((.steps + [$s]) | unique)' --arg s "$1" || fail "the step $1 could not be recorded in $amark ($BRANCH was made at ${tip:0:12}): run qargi review apply again to finish it"; }   # STEP
apply_marked() { jq -e --arg s "$1" '.steps | index($s) != null' "$amark" >/dev/null 2>&1; }
# done_line RUN COMMAND WHY WHO TREE (a reg_rewrite FN): the run's line gets the check the lead named, and keeps the one it replaces
done_line() {
  local r
  case $line in *"${1##*/}"*) ;; *) return 0;; esac
  r=$(_reg_run_of)
  [ -n "$r" ] && [ "$(readlink -m -- "$r" 2>/dev/null)" = "$1" ] || return 0
  line=$(jq -c --arg n "$2" --arg w "$3" --arg by "$4" --arg t "$5" --arg at "$(now)" '
    (if (.done // "") == "" then . else .done_replaced = ((.done_replaced // []) + [{old: .done, new: $n, why: $w, by: $by, tree: $t, at: $at}]) end)
    | .done = $n | .done_from = "lead"' <<<"$line") && hit=1
}
# done_why OLD WHAT: a check that replaces OLD needs a reason ($DWHY), and one that replaces nothing takes none
done_why() {
  if [ -z "$1" ]; then [ -z "$DWHY" ] || usage_die "--why goes with a check that is replaced, and $2 has none yet"; return 0; fi
  [[ $DWHY =~ [^[:space:]] ]] && [[ $DWHY != *[[:cntrl:]]* ]] && [ "${#DWHY}" -le 500 ] || usage_die "replacing the check '${1%%$'\n'*}' needs --why TEXT: the reason in one line, at most 500 characters"
}
# done_name RUN BRANCH TIP BASE: the lead's --done ($DCMD, $DWHY) becomes the check of RUN (empty: of a branch without a run), unless another one failed on the content of TIP
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
done_name() {
  local old='' sb out rc=0 who=${QARGI_LEAD:-$(id -un 2>/dev/null || echo unknown)}
  [ -z "$1" ] || old=$(reg_get "$1" "done")
  [ "$old" != "$DCMD" ] || fail "'$DCMD' is the check of $1 already: qargi review done $1${DAT:+ --at $DAT} runs it"
  sb=$(task_check_box) || fail "could not read task_check.sandbox of $PROJ"
  [ -z "$1" ] || done_why "$old" "$1"
  if branch_exists "$2"; then done_check "$DCMD" "$REPO" "$2"; else done_check "$DCMD" '' ''; fi
  out=$(python3 -I "$QARGI_TOOL/lib/task_check.py" bars --repo "$REPO" --run "$1" --commit "$3" --sandbox "$sb" "--done=$DCMD" </dev/null) || rc=$?
  case $rc in
    0) ;;
    1) REFUSE_MORE="failed on this content, with its log: $out"; refuse task-check-kept branch="$(refusal_text "$2")" commit="${3:0:12}";;
    *) fail "whether another check failed on ${3:0:12} could not be read: nothing was changed or run";;
  esac
  if [ -z "$1" ]; then
    # without a run nothing is replaced before the first failure, so what failed is what a new command stands in for
    rc=0; old=$(done_failed "$2" "$3" "$4") || rc=$?
    case $rc in 0) done_why "$old" "$2";; 4) ;; *) fail "whether another check of $2 failed could not be read: nothing was changed or run";; esac
    return 0
  fi
  reg_rewrite --hit --text "${1##*/}" done_line "$1" "$DCMD" "$DWHY" "$who" "$(g rev-parse "$3^{tree}")" || fail "could not record the check in the lead's registry: nothing was changed or run"
  audit_log "review:done-named" "$1 ${old:+$old -> }$DCMD${DWHY:+: $DWHY}"
}
# done_path_gate RUN -> refuses a PATH in which a file of the task could be found as a command, before anything is written
done_path_gate() {
  local sb out rc=0
  sb=$(task_check_box) || fail "could not read task_check.sandbox of $PROJ"
  out=$(python3 -I "$QARGI_TOOL/lib/task_check.py" path --repo "$REPO" --run "$1" --sandbox "$sb" </dev/null 7>&-) || rc=$?
  # shellcheck disable=SC2034  # refuse prints REFUSE_MORE
  case $rc in
    0) ;;
    1) REFUSE_MORE="PATH has $out"; refuse task-check-path verb="$QARGI_VERB";;
    *) fail "the PATH for the task check could not be examined: nothing was changed or run";;
  esac
}
# done_is_suite DONE -> is it, as a string, the test command of the project or the command of a gate it declares? Those wait their turn in the suite queue
done_is_suite() { jq -e --arg d "$1" '.test_command == $d or any((.gates // [])[]; .command == $d)' "$af" >/dev/null 2>&1; }
# done_release BRANCH -> "VERSION" or "VERSION --hotfix" when BRANCH is the release or hotfix branch of a version, by the names of the methodology
done_release() {
  python3 -I - "$QARGI_TOOL/lib" "$METH" "$1" <<'PY'
import re, sys; sys.path.insert(0, sys.argv[1]); import methodology as M
names = M.load(sys.argv[2])[2].get("branches") or {}
for kind, flag in (("release", ""), ("hotfix", " --hotfix")):
    before, version, after = names.get(kind, "").partition("{version}")
    got = version and re.fullmatch(re.escape(before) + r"([0-9]+\.[0-9]+\.[0-9]+)" + re.escape(after), sys.argv[3])
    if got:
        print(got[1] + flag)
        break
PY
}
# done_check_run RUN BRANCH BASE [TIP] -> the task check of RUN (empty: the lead's --done) on the tip of BRANCH, or on TIP when the branch is gone; its exit status is that of
# lib/task_check.py run
done_check_run() {
  local t sb rc=0 d base v; local -a tc
  t=$(sha_of "$2"); [ -n "$t" ] || t=$(g rev-parse -q --verify "${4:-}^{commit}") || fail "no local branch $2, so there is nothing to check${1:+: apply the run first (qargi review apply)}"
  done_path_gate "$1"
  base=${3:-$([ -n "$1" ] || done_base "$t")}
  [ -z "$DCMD" ] || done_name "$1" "$2" "$t" "$base"
  sb=$(task_check_box) || fail "could not read task_check.sandbox of $PROJ"
  tc=(--repo "$REPO" --run "$1" --commit "$t" --branch "$2" --base "$base" --project "$PROJ" --sandbox "$sb" "--done=$DCMD" "--at=$DAT" "--why=$DWHY")
  d=$DCMD; [ -n "$d" ] || d=$(reg_get "$1" "done")
  # status exits 3 when there is no verdict yet; a stored one is printed without waiting
  if done_is_suite "$d" && { python3 -I "$QARGI_TOOL/lib/task_check.py" status "${tc[@]}" </dev/null >/dev/null 2>&1 7>&-; [ $? = 3 ]; }; then
    squeue_acquire "review done" "$(basename "${1:-$2}")" "$t"
  fi
  squeue_closed squeue_sub python3 -I "$QARGI_TOOL/lib/task_check.py" run "${tc[@]}" </dev/null 7>&- || rc=$?
  squeue_release
  [ "$rc" = 0 ] || return "$rc"
  echo "next:"
  v=$(done_release "$2") || fail "the branch names of the methodology $METH could not be read; the verdict above is recorded"
  if [ -n "$v" ]; then echo "  qargi release verify $v, then qargi release finish $v"; return 0; fi
  if [ -n "$DAT" ] || [[ $2 = feature/* ]]; then case $2 in agent/*) ;; *) echo "  the merge or finish that asked for this check, again"; return 0;; esac; fi
  if [ -n "$(plain_branch)" ]; then echo "  qargi review merge $2"; else echo "  qargi feature merge NAME $2    (NAME: the feature this task belongs to)"; fi
  [ -z "$1" ] || echo "  qargi local clean $1$([ -d "$1" ] || echo "   (its directory is gone: once the work is merged, clean drops its record and the saved copy)")"
}
# apply_record -> the steps after the branch is built: the journal line, the audit line, the scrub record, the `applied` file of the run (and of its saved copy), the
# snapshot the run is compared against; the marker is `done` last. Reads RUN SRC SAVED BRANCH sha tip AUTH_LINE npatch amark (set by the apply, or from the marker).
apply_record() {
  local rec aline
  apply_marked journal || { journal_line "$REPO" "refs/heads/$BRANCH" "" "$tip" review:apply '' "$AUTH_LINE"; apply_mark journal; }
  apply_marked audit || { audit_log "review:apply" "$RUN $BRANCH ${tip:0:12}: $AUTH_LINE"; apply_mark audit; }
  echo "applied $npatch patch(es) on $BRANCH, from ${sha:0:12} to ${tip:0:12}:"
  g log --reverse --format='  %h %s' "$sha..$tip"
  echo "$AUTH_LINE"
  scrub_ok_clear "$RUN"
  # The applied marker, and each copy of it below, is staged in the apply's own lock directory and published by file_rewrite: through a temporary file in the
  # directory of the marker, synced and renamed there (the rename replaces a link in the name), never by a mv across filesystems, which copies into the name
  # itself and, cut off, leaves a partial marker for a retry or clean to trust. The lock directory is this apply's while it runs: gone, another verb took it.
  [ -d "$amark.run" ] && [ ! -L "$amark.run" ] || die "the lock of this apply ($amark.run) is gone, so nothing more is recorded: $BRANCH was made at ${tip:0:12}; run qargi review apply again to finish it"
  if ! apply_marked run_file; then
    file_rewrite "$SRC/applied" "$amark.run" fw_line "$BRANCH $tip $(now)" || die "could not write $SRC/applied ($BRANCH was made at ${tip:0:12}): run qargi review apply again to finish it"
    apply_mark run_file
  fi
  # the branch is a change `local verify` would report: record it in the snapshot the run is compared against. The new snapshot is staged in the apply's own lock
  # directory (apply/RUN-ID.json.run, held from pid_lock to the end of the verb, in the lead's state where the guard refuses a member's write): a staged file that an
  # apply killed with SIGKILL leaves is removed with that lock, by the next apply of the run (which takes the lock over) or by `local clean` of it
  if ! apply_marked snapshot; then
    if grep -q '^local ' "$SRC/refs.before"; then
      file_rewrite "$SRC/refs.before" "$amark.run" snap_branch "$SRC/refs.before" "$BRANCH" "$tip" \
        || die "could not update the snapshot $SRC/refs.before: $BRANCH was made at ${tip:0:12}; run qargi review apply again to finish it"
    else
      [ "$?" -eq 1 ] || fail "could not read $SRC/refs.before. Run qargi review apply again to finish it"
    fi
    apply_mark snapshot
  fi
  # every applied marker the apply owes is there before the record says done: the saved copy's (so the copy is never applied twice, and a clean of the run, its
  # directory gone, does not take the saved work for never applied) and the run directory's, each one that is there. Each is written from the record (BRANCH, tip),
  # never copied from another marker: an apply resumed from another source than the one that was cut off (review apply --from-saved after the run directory was lost,
  # or a live retry of a run with a lifecycle record, which resumes before it selects the saved copy) finds the marker it wrote missing. A marker that cannot be
  # written stops the apply before it is done, and the retry writes it. The line written is the one of $SRC/applied when that names BRANCH at tip, so the markers
  # agree byte for byte.
  rec=$DA_STATE/runs/${RUN##*/}
  aline="$BRANCH $tip $(now)"
  ! apply_marker_ok "$SRC" || IFS= read -r aline < "$SRC/applied" || aline="$BRANCH $tip $(now)"
  apply_marker "$rec" "$aline" || die "could not record the apply in the saved copy $rec/applied: run qargi review apply again to finish it"
  apply_marker "$RUN" "$aline" || die "could not mirror apply in $RUN/applied: run qargi review apply again to finish it"
  apply_marked registry || { reg_rewrite --hit --text "${RUN##*/}" applied_line "$RUN" "$BRANCH" "$sha" "$tip" || fail "could not record the apply in the lead's registry: run qargi review apply again to finish it"; apply_mark registry; }
  json_update "$amark" '.status = "done"' || fail "$amark could not record that the apply is done ($BRANCH was made at ${tip:0:12}): run qargi review apply again to finish it"
}
# apply_marker_ok DIR: DIR/applied is a plain file whose first two words name BRANCH at tip, as the record of the apply says (reads BRANCH tip)
apply_marker_ok() {
  local ab='' at=''
  [ -f "$1/applied" ] && [ ! -L "$1/applied" ] || return 1
  read -r ab at _ < "$1/applied" 2>/dev/null || [ -n "$ab" ] || return 1
  [ "$ab" = "$BRANCH" ] && [ "$at" = "$tip" ]
}
# apply_marker DIR LINE: DIR/applied names BRANCH at tip: one that does is left as it is; a missing one, or one that names anything else (a link, a part of a line),
# is written with LINE (file_rewrite, staged in the apply's lock directory). Nothing for a DIR that is not a directory: a run directory or a saved copy that is gone.
# Reads BRANCH tip amark; non-zero when the write fails.
apply_marker() {
  [ -d "$1" ] && [ ! -L "$1" ] || return 0
  ! apply_marker_ok "$1" || return 0
  file_rewrite "$1/applied" "$amark.run" fw_line "$2"
}
# snap_branch SNAPSHOT BRANCH TIP (a file_rewrite FN): the lines of the snapshot with refs/heads/BRANCH at TIP, its line made or replaced (the name compared
# whole, never as a pattern): the local lines, then the others (those of the remote), each group sorted by its bytes (LC_ALL=C, as snapshot in local.sh sorts them;
# a snapshot an earlier release wrote may hold either in the order of a locale). Write each checked group with its embedded line feeds intact.
snap_branch() {
  local loc rest
  loc=$(set -o pipefail; { awk -v p="local refs/heads/$2 " 'index($0, "local ") == 1 && index($0, p) != 1' "$1" && printf 'local refs/heads/%s %s\n' "$2" "$3"; } | LC_ALL=C sort) \
    && rest=$(set -o pipefail; awk 'index($0, "local ") != 1' "$1" | LC_ALL=C sort) || return 1
  fw_line "$loc"
  [ -z "$rest" ] || fw_line "$rest"
}
# Never infer ownership from ancestry. A legacy start can be unwound
# only before the first commit in the run's own clean worktree.
retry_legacy_start() {
  local mb=$1 mbase=$2 cur wt changes flags entry head rc=0 ref=refs/heads/$1
  local advice="Preserve $mb, its worktree and $amark. Check for active Git children and inspect the branch before manual recovery"
  [ -z "$BRANCH" ] || [ "$BRANCH" = "$mb" ] || refuse apply-retry-branch branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
  g show-ref --verify --quiet "$ref" || rc=$?
  wt=$(set -o pipefail; g worktree list --porcelain -z | python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from local_run import A, interrupted_checkout
try:
    print(interrupted_checkout(sys.stdin.buffer.read(), *sys.argv[2:]))
except A.Refuse as e:
    sys.exit(str(e))' "$QARGI_TOOL/lib" "$DA_STATE/apply-wt.${RUN##*/}." "$ref") || refuse apply-worktrees-unknown branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
  apply_checkout_guard "$RUN" "$wt"
  if [ "$rc" = 0 ]; then
    cur=$(g rev-parse --verify "$ref") && [ "$cur" = "$mbase" ] || refuse apply-base-changed branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
    [ -n "$wt" ] || refuse apply-checkout-missing branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
    [ -d "$wt" ] && [ ! -L "$wt" ] && head=$(git -C "$wt" symbolic-ref HEAD) && [ "$head" = "$ref" ] \
      && head=$(git -C "$wt" rev-parse HEAD) && [ "$head" = "$mbase" ] \
      && flags=$(git -C "$wt" ls-files -v) || refuse apply-checkout-unverified branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
    while IFS= read -r entry; do
      case $entry in
        [a-zS]' '*)
          refuse apply-index-flags branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")";;
      esac
    done <<<"$flags" || fail "cannot inspect index flags. $advice"
    changes=$(git -C "$wt" status --porcelain --ignored --untracked-files=all --ignore-submodules=none) && [ -z "$changes" ] \
      || refuse apply-checkout-dirty branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
    g worktree remove "$wt" || fail "could not release the interrupted checkout. $advice"
    g update-ref --no-deref -d "$ref" "$mbase" || refuse apply-branch-raced branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
  elif [ "$rc" != 1 ] || [ -n "$wt" ]; then
    refuse apply-branch-absence branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
  fi
  BRANCH=$mb
  rm -f "$amark" "$amark.lock"
}

# Done refuses, built finishes bookkeeping, a safe legacy start retries.
apply_resume() {
  local st mb mbase cur pid ptoken
  st=$(jq -r '.status' "$amark" 2>/dev/null) || st=''
  mb=$(jq -r '.branch' "$amark" 2>/dev/null) || mb=''
  # the process that made the record (its pid and start time) is still running: that apply is under way, not cut off (the lock above says the same; the record
  # is the second witness, for a lock directory that was removed). Only a record whose process is gone is resumed.
  if [ "$st" = started ] || [ "$st" = built ]; then
    pid=$(jq -r '.pid // empty' "$amark" 2>/dev/null) || pid=''; ptoken=$(jq -r '.ptoken // empty' "$amark" 2>/dev/null) || ptoken=''
    [ -n "$pid" ] || die "$amark has no process id, so I cannot tell whether the apply that made it is still running: remove it if you are sure it is not. Nothing was changed"
    ! proc_alive "$pid" "$ptoken" || die "another apply of $RUN is under way (process $pid, $amark): nothing was changed"
    if [ "$st" = started ] && [ "$LC_SCHEMA" = true ]; then
      refuse apply-children-unknown run="$(refusal_text "$RUN")"
    fi
    g check-ref-format "refs/heads/$mb" || refuse apply-invalid-branch record="$(refusal_text "$amark")"
    mbase=$(python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from local_run import A, resume_product
try:
    print(resume_product(A.Store(sys.argv[2]), sys.argv[3], sys.argv[4]))
except (A.Refuse, OSError, ValueError, KeyError, TypeError) as e:
    sys.exit("qargi: " + str(e))' "$lib" "$RUN" "$st" "$mb" </dev/null) \
      || refuse apply-evidence-conflict branch="$(refusal_text "$mb")" record="$(refusal_text "$amark")"
  fi
  case $st in
    done) die "this run was applied already ($mb at $(jq -r '.tip' "$amark" | cut -c1-12)): qargi $([ -n "$(plain_branch)" ] && echo review || echo feature) merge, then qargi local clean $RUN";;
    built)
      BRANCH=$mb; tip=$(jq -r '.tip' "$amark"); sha=$(jq -r '.base' "$amark"); AUTH_LINE=$(jq -r '.auth_line' "$amark"); npatch=$(jq -r '.npatch' "$amark")
      cur=$(sha_of "$BRANCH")
      if [ "$cur" != "$tip" ]; then
        echo "qargi: $BRANCH is $([ -n "$cur" ] && echo "at ${cur:0:12}" || echo gone) now" >&2
        refuse apply-built-moved run="$(refusal_text "$RUN")" branch="$(refusal_text "$BRANCH")" tip="${tip:0:12}" record="$(refusal_text "$amark")"
      fi
      echo "an earlier apply of $RUN was cut off after $BRANCH was built at ${tip:0:12}: finishing it (the patches are not applied again)"
      apply_record || exit 1
      done_check_run "$RUN" "$BRANCH" "$sha"; exit $?;;
    started) retry_legacy_start "$mb" "$mbase";;
    *) die "$amark is not a record of an apply (status '$st'): remove it if you are sure the run was not applied. Nothing was changed";;
  esac
}

case $verb in
  apply)
    # shellcheck disable=SC2034  # lib.sh uses the full verb in the refusal contract
    QARGI_VERB="review apply"
    # the lead's: the guard refuses it to a member, and lib/attempts.py refuses a marked call the records that the verify below writes. Only the variable refuses it here:
    # the lead's apply made from a directory in a run (member_call) goes on
    [ -z "${QARGI_MEMBER_RUN:-}" ] || refuse apply-lead-only verb="review apply"
    lib=$(dirname "$0")
    if [ -n "$SAVED" ]; then
      # SRC is the lead's saved copy of the run: what the run directory would hold for apply (out, refs.before, class, ability, applied)
      [ -z "$RUN_ARG" ] || usage_die "give RUN_DIR or --from-saved ID, not both"
      case $SAVED in qargi.??????) ;; *) usage_die "--from-saved takes the id of a run: the name of its directory, qargi.XXXXXX";; esac
      SRC=$DA_STATE/runs/$SAVED
      if [ ! -e "$SRC" ] && [ ! -L "$SRC" ]; then
        # a save of local verify cut off between its two renames (a file system that cannot exchange two directories) left the previous copy aside, whole:
        # it is put back for a run that the registry names, that is not cleaned and whose directory is gone
        reg_load
        if srun=$(reg_id "$SAVED") && [ ! -e "$srun" ] && [ ! -L "$srun" ]; then reg_val scl "$srun" cleaned; [ -n "$scl" ] || saved_recover "$SAVED" || exit 1; fi
      fi
      # the lifecycle of a run it records is asked before the layout refusal: it says what to run next when it has no current saved copy (lc_saved_missing)
      [ -d "$SRC" ] && [ ! -L "$SRC" ] && [ -d "$SRC/out" ] && [ -f "$SRC/refs.before" ] \
        || { lc_saved_missing "$SAVED" || exit 3; die "no saved copy of $SAVED in $DA_STATE/runs (local verify saves one when a run passes)"; }
      reg_load; RUN=$(reg_id "$SAVED") || die "the lead's registry names no run $SAVED (or more than one): nothing was applied"
      [ ! -e "$RUN" ] || die "the run directory $RUN still exists: apply it (qargi review apply $RUN); nothing was applied"
    else
      [ -n "${RUN_ARG%/}" ] || usage_die "usage: qargi review apply RUN_DIR|--from-saved ID [--branch BRANCH] [--project P]"
      RUN=$(readlink -f -- "$RUN_ARG") || die "no such run directory: $RUN_ARG"   # the registry names real paths, and git -C WT am is given paths of the run
      SRC=$RUN
    fi
    [ -f "$SRC/refs.before" ] && [ -d "$SRC/out" ] || usage_die "apply needs a RUN dir made by qargi local prepare"
    lc_ready "$RUN" || exit 3
    if [ -n "$SAVED" ] && [ "$LC_SCHEMA" = true ]; then lc_saved_copy "$RUN" >/dev/null || exit 3; fi
    RCLASS=$(run_class "$RUN") || exit 3
    marshal_touch_run "$RUN"   # the lead's apply keeps its lease on the feature the run is based on
    [ "$RCLASS" != read-only ] \
      || die "$RUN is a read-only run ($(cat "$SRC/ability" 2>/dev/null || echo review)): its product is a report, never patches. Read $SRC/out/report.md; nothing was applied"
    appid=${RUN##*/}; amark=$(apply_rec_file "$RUN")
    # one apply of a run at a time: a second one finds the lock of the first (a pid lock, like the finishing verbs') and stops before it touches the record,
    # the branch or the worktree; the lock of an apply that was killed is taken over
    pid_lock "$amark.run" "apply of $RUN"
    done_path_gate "$RUN"
    if [ -e "$amark" ] || [ -L "$amark" ]; then apply_resume; fi   # a record of an earlier apply of this run: refuse, finish it or clear what it left
    [ ! -L "$SRC/applied" ] && { [ ! -e "$SRC/applied" ] || [ -f "$SRC/applied" ]; } || die "$SRC/applied is a link or not a plain file: a member put it there (look at the run; nothing was applied)"
    [ ! -f "$SRC/applied" ] || die "this run was applied already ($(cut -d' ' -f1 "$SRC/applied")): qargi $([ -n "$(plain_branch)" ] && echo review || echo feature) merge, then qargi local clean $RUN"
    reg_load; reg_val rcl "$RUN" closed; [ -z "$rcl" ] || die "this run was closed ($(reg_get "$RUN" closed_by)): its patches were applied by hand. qargi local clean $RUN removes it; nothing was applied"
    WIDENED=$(widened_of "$RUN") || fail "nothing was applied"   # the paths qargi review widen added to the run's SCOPE (the lead's registry line), [] for none
    task_block_gate "$RUN" "$SRC"
    QARGI_SCOPE_WIDENED=$WIDENED python3 -I "$lib/review_check.py" "$SRC/out" || die "review check refuses $SRC/out: nothing was applied"
    manifest_done "$SRC/out" before-verify   # asked again below of the copy verify saves, whose answer decides
    # The patches are the files of out/patches, copied once into a directory of the lead's own (the run directory is a member's to write, and a member's process
    # may still be alive): the hash of the series, the scrub and git am all read that copy, so what was scrubbed is what is applied. A link that took the place of a
    # file in the meantime is copied as a link and refused. Read as a list, so a name with a space or a newline in it stays one name. The product is listed once,
    # copied and the copy listed, each listing checked, all before local verify saves the product and marks the run verified (RUN/verified, the saved copy, the
    # registry): a listing that fails refuses here with the run as it was, and the apply goes on from this copy only, never from a second listing of the run.
    AP=$(mktemp -d "$DA_STATE/apply-in.$appid.XXXXXX") || die "could not make a temporary directory in $DA_STATE for the patches"
    trap 'on_exit; [ -z "${AP:-}" ] || rm -rf -- "$AP"' EXIT
    mkdir "$AP/patches" || die "could not make a directory for the patches in $AP"
    patch_list PRESRC "$SRC/out/patches" 2>/dev/null || fail "could not list the patches of $SRC/out/patches: nothing was applied"
    n=0
    for p in "${PRESRC[@]}"; do cp -P -- "$p" "$AP/patches/" 2>/dev/null || die "could not copy $p: nothing was applied"; n=$((n + 1)); done
    patch_list patches "$AP/patches" || fail "could not list the copied patches in $AP/patches: nothing was applied"
    [ ${#patches[@]} -gt 0 ] || die "$SRC/out/patches holds no patches: nothing to apply"
    [ ${#patches[@]} = "$n" ] || die "a patch of $SRC/out/patches changed while it was copied (not a regular file): nothing was applied"
    # the saved copy of a run with no lifecycle record before verify (its device and inode, none when there is none): the save of verify renames a new directory
    # into its place, so a copy with the same inode after verify is one that verify did not make
    svid=''; [ -n "$SAVED" ] || [ "$LC_SCHEMA" = true ] || svid=$(stat -c %d:%i -- "$DA_STATE/runs/$appid" 2>/dev/null) || svid=''
    if [ -n "$SAVED" ]; then "$lib/local.sh" verify --saved "$SAVED" || die "local verify refuses the saved copy $SAVED: nothing was applied"
    else "$lib/local.sh" verify "$RUN" || die "local verify refuses $RUN: nothing was applied"; fi
    # The output verify saved passes review check and its series is the copy made before verify, byte for byte (same_as_copy), for every run: a collector
    # still writing OUT after the check or the copy changed what verify saved, and the apply refuses rather than apply a series other than the checked and saved
    # one. Each of these reads the copy verify saved, so it comes after verify, which has published its state by then: for a run with a lifecycle record the
    # lifecycle accepted the saved generation and verify marked the run (the registry, RUN/verified), and that acceptance is the lifecycle's, never undone by an
    # apply. A refusal here, a listing of the saved copy that fails included, leaves that verified state as local verify left it and changes nothing else (no
    # branch, no apply record, no copy of the patches left), and says so: the run stays verified, with the saved copy of what verify saw; the next apply checks,
    # copies, verifies and compares again.
    VSTAY="nothing was applied; the run stays verified, as local verify left it (the next apply checks, copies, verifies and compares again)"
    if [ "$LC_SCHEMA" = true ]; then
      SRC=$(lc_saved_copy "$RUN") || die "re-verification required: no accepted product; nothing was applied"
      # This is the lead-owned copy selected by private authority above. The
      # public/member check already guarded the live input; its marker names
      # that run, not this private copy.
      env -u QARGI_MEMBER_RUN QARGI_SCOPE_WIDENED="$WIDENED" python3 -I "$lib/review_check.py" "$SRC/out" || die "review check refuses the accepted saved output: $VSTAY"
      same_as_copy "$SRC/out/patches" "the accepted saved output"
      VOUT=$SRC/out
    elif [ -n "$SAVED" ]; then
      same_as_copy "$SRC/out/patches" "the saved copy $SRC"   # checked above, and verify --saved does not write it
      VOUT=$SRC/out
    else
      sv=$DA_STATE/runs/$appid
      [ -d "$sv" ] && [ ! -L "$sv" ] && [ "$(stat -c %d:%i -- "$sv" 2>/dev/null)" != "$svid" ] \
        || fail "local verify made no saved copy of $RUN to compare with the copy made before verify: $VSTAY"
      QARGI_SCOPE_WIDENED=$WIDENED python3 -I "$lib/review_check.py" "$sv/out" || fail "review check refuses the saved copy $sv/out: $VSTAY"
      same_as_copy "$sv/out/patches" "the saved copy $sv"
      VOUT=$sv/out
    fi
    # the lead-owned copy whose series is applied below (the one way to apply_series passes here) says DONE: a BLOCKED run is never taken in
    manifest_done "$VOUT" after-verify
    # the repository, the slug and the base are the lead's registry's (looked up by real path, so ./run and run/ are the same run), never the run directory's own files
    reg_load
    if [ -n "$SAVED" ]; then reg_record "$RUN" || exit 1; else run_record "$RUN" || exit 1; fi
    msg=$(run_repo_refusal "$RUN_REPO" "$RUN_URL"); [ -z "$msg" ] || die "$msg"
    slug=$(reg_get "$RUN" slug); base=$(reg_get "$RUN" base)
    [ -n "$BRANCH" ] || { [ -n "$slug" ] || die "the run records no slug: give --branch"; BRANCH=agent/$slug; }
    git check-ref-format "refs/heads/$BRANCH" || die "'$BRANCH' is not a branch name"
    [ -n "$base" ] || die "the registry records no base branch for $RUN"
    # the base commit: the one the base branch had when prepare took its snapshot
    if [ "$LC_SCHEMA" = true ]; then sha=$(lc_base_sha "$RUN") || exit 3
    else sha=$(awk -v b="refs/heads/$base" '$1=="local" && $2==b {print $3}' "$SRC/refs.before")
    [ -n "$sha" ] || [ "$SRC" != "$RUN" ] || sha=$(git -C "$RUN/bare.git" rev-parse -q --verify "refs/heads/$base" 2>/dev/null || true)
    fi
    [ -n "$sha" ] || die "cannot tell the run's base commit (branch '$base')"
    g cat-file -e "$sha^{commit}" 2>/dev/null || die "the base commit $sha is not in $REPO"
    branch_exists "$BRANCH" && die "$BRANCH exists already: choose another with --branch, or delete it first"
    # The declared take-in scrub (review.scrub, review.trailer_policy) is the lead's: it runs here, before anything is made, unless a passing `review check` recorded
    # the same series (the record is over the patches and the declared scrub; a change to either runs it again). An apply made from a
    # directory in a run (member_call) runs it too; a call with the member mark was refused at the start.
    if scrub_declared "$RUN"; then
      if [ "$LC_SCHEMA" != true ] && [ -z "$SCRUB_ERR" ] && scrub_ok_has "$RUN" "$AP"; then echo "scrub: skipped (review check passed it for this series)"
      else
        text=$(scrub_run "$RUN" "$AP" "$SRC") || { echo "$text"; die "the declared scrub refuses the series: nothing was applied"; }
        echo "$text"
      fi
    fi
    # the committer: what the repository has configured, else the author of the patches
    if [ -z "$(g config user.name || true)" ] || [ -z "$(g config user.email || true)" ]; then
      first=${patches[0]}
      GIT_COMMITTER_NAME=$(sed -n 's/^From: \(.*\) <.*>$/\1/p' "$first" | head -1)
      GIT_COMMITTER_EMAIL=$(sed -n 's/^From: .* <\(.*\)>$/\1/p' "$first" | head -1)
      [ -n "$GIT_COMMITTER_NAME" ] && [ -n "$GIT_COMMITTER_EMAIL" ] || die "no git user.name/user.email in $REPO and the first patch has no author"
      export GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
    fi
    # the author of the applied commits: the lead's (answer git.author, else the repository's user.name/user.email), unless the answer review.keep_author
    # is true or neither identity exists; the committer is the one above. What the member wrote is recorded in the ref journal and the audit log.
    pick_author
    # the series this apply applies, byte for byte: the sha256 of the lines "SHA256 of a patch" of the copy in $AP, in the order git am takes them (the copy is
    # the saved generation's series, same_as_copy above). A take-in of a draft from the run (lib/packs_run_draft.py) compares it with the series of the current
    # verified generation: a stable patch id ignores whitespace, so it cannot tell two generations apart whose bytes differ only there
    series=$(set -o pipefail; for p in "${patches[@]}"; do sha256sum < "$p" | cut -c1-64 || exit 1; done | sha256sum | cut -c1-64) && [[ $series =~ ^[0-9a-f]{64}$ ]] \
      || fail "could not read the digest of the patches in $AP: nothing was applied"
    # the apply record is made before the branch is, in the lead's state (made exclusively: a second apply of the run finds it)
    mkdir -p "$(dirname "$amark")"
    ( set -C; umask 077; jq -nc --arg run "$RUN" --arg src "$SRC" --arg b "$BRANCH" --arg base "$sha" --arg at "$(now)" \
        --arg pid "$$" --arg ptoken "$(proc_token $$)" --arg series "$series" \
        '{schema:1, run:$run, src:$src, branch:$b, base:$base, series:$series, status:"started", steps:[], at:$at, pid:($pid|tonumber), ptoken:$ptoken}' > "$amark" ) 2>/dev/null \
      || die "could not make the apply record $amark (is another apply of $RUN under way?): nothing was applied"
    WT=$(mktemp -d "$DA_STATE/apply-wt.$appid.XXXXXX")
    g worktree add -q -b "$BRANCH" "$WT" "$sha" 2>/dev/null || { rm -rf "$WT"; WT=''; rm -f "$amark" "$amark.lock"; die "could not make a temporary worktree for $BRANCH"; }
    fail=''
    apply_series "$WT" "${patches[@]}"
    tip=$(git -C "$WT" rev-parse HEAD)
    cleanup
    if [ -n "$fail" ]; then
      g branch -D "$BRANCH" >/dev/null 2>&1 || true
      rm -f "$amark" "$amark.lock"
      die "$failmsg; the worktree and $BRANCH were removed, nothing else changed"
    fi
    if [ "$AUTH_MODE" = reset ]; then AUTH_LINE="author reset to $AUTH ($AUTH_SRC); member author recorded in the ref journal: $MEMBERS"
    else AUTH_LINE="author kept as the member's ($AUTH_SRC): $MEMBERS"; fi
    json_update "$amark" '.status = "built" | .tip = $t | .auth_line = $a | .npatch = ($n | tonumber)' --arg t "$tip" --arg a "$AUTH_LINE" --arg n "${#patches[@]}" || {
      g branch -D "$BRANCH" >/dev/null 2>&1 || true
      rm -f "$amark" "$amark.lock"
      fail "the apply could not be recorded in $amark; $BRANCH was removed, nothing else changed"
    }
    npatch=${#patches[@]}
    apply_record || exit 1
    done_check_run "$RUN" "$BRANCH" "$sha"; exit $?;;
  "done")
    RUN=${PRUN:-}
    if [ -z "$RUN" ]; then done_check_run "" "$BRANCH" ""; exit $?; fi
    [ "$(reg_get "$RUN" class)" != read-only ] || fail "$RUN is a read-only run: its product is a report, and there is nothing to check"
    at=$(reg_json "$RUN" 'if (.applied_tip | type) == "object" then .applied_tip else empty end') || exit 1
    [ -n "$at" ] || at=$(jq -c 'select(.status == "done")' "$(apply_rec_file "$RUN")" 2>/dev/null) || at=''
    [ -n "$at" ] || at=$(jq -nc --arg s "$(reg_get "$RUN" slug)" '{branch: "agent/\($s)", base: "", tip: ""}')
    if [ -n "$DAT" ]; then
      t=$(jq -r .tip <<<"$at")
      [ -n "$t" ] || fail "no applied commit of $RUN is recorded, so whether $DAT contains its work is not known: qargi review apply $RUN, or after a git am by hand qargi local close $RUN --applied-by-am --at BRANCH; nothing was run"
      dt=$(g rev-parse -q --verify "refs/heads/$DAT^{commit}") || dt=$(g rev-parse -q --verify "$DAT^{commit}") || fail "no branch or commit $DAT in $REPO: nothing was run"
      GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$t" "$dt" || fail "$DAT does not contain the work of $RUN as it was applied (${t:0:12}): nothing was run"
      done_check_run "$RUN" "$DAT" "$(jq -r .base <<<"$at")" "$dt"; exit $?
    fi
    done_check_run "$RUN" "$(jq -r .branch <<<"$at")" "$(jq -r .base <<<"$at")" "$(jq -r .tip <<<"$at")"; exit $?;;
  *) usage_die "usage: qargi review check OUT [--allow-empty] [--lead] | qargi review save RUN [--force] < MESSAGE | qargi review apply RUN_DIR|--from-saved ID [--branch BRANCH] [--project P] | qargi review done RUN [--at BRANCH-OR-COMMIT | --done COMMAND --why TEXT] | qargi review done --branch agent/SLUG --done COMMAND | qargi review merge agent/SLUG | qargi review widen RUN_DIR --scope PATH [--scope PATH]... --why TEXT";;
esac
