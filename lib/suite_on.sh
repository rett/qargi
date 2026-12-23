# shellcheck shell=bash
# shellcheck disable=SC2034,SC2154  # REFUSE_MORE is read by refuse (lib/gitflow.sh); h, BR, NAME_ARG, ON_DEST and AGAIN are the ones of lib/feature.sh
# The asking side of a whole-suite run on another host, `qargi feature verify NAME --on DEST` (docs/reference/suite-serve.md), sourced by lib/feature.sh after
# lib/gitflow.sh. The other host answers with `qargi suite serve` (lib/suite_serve.sh); lib/suite_remote.py makes what is sent, checks what comes back and judges the
# result. Every call is `ssh DEST qargi suite serve` with one request on its standard input: `ask`, which only reads there, and `run`, which starts a run there and
# returns. This host decides everything: which result is taken, whether the commit runs again and whether a pass counts. A result that is taken becomes the record of the
# branch with the signed text in it (its member `remote`), and remote_record_ok (gitflow.sh) checks that text again wherever a finish reads the record.
#
# QARGI_ON_POLL="FIRST NEXT": the seconds before the first question after a start, and between the next ones (5 and 60); the tests set it.
ON_SR=$QARGI_TOOL/lib/suite_remote.py
ON_TMP=''     # the directory of this verb below the state: requests, answers, the bundle
ON_PID=''     # the ssh or the sleep this shell waits for
ON_NONCE=''   # a random value in the request of the last start, which the document of that run holds
ON_WHY='' ON_SAID=''   # why no answer came (on_send)
on_py() { python3 -I "$ON_SR" "$@"; }
# on_clean -> what the exit trap of feature.sh calls
on_clean() {
  [ -z "$ON_PID" ] || { kill "$ON_PID" 2>/dev/null; wait "$ON_PID" 2>/dev/null; ON_PID=''; }
  [ -z "$ON_TMP" ] || rm -rf -- "$ON_TMP"
}
on_not_member() {
  local mrc=0
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$QARGI_TOOL/lib" || mrc=$?
  case $mrc in
    3) ;;
    0) echo "qargi: feature verify --on is not available in a member run: a whole-suite run on another host is the lead's; report what you need in your task output instead" >&2; exit 2;;
    *) echo "qargi: feature verify --on could not tell whether this is a member run (the check failed with status $mrc); refused: a whole-suite run on another host is the lead's" >&2; exit 2;;
  esac
}
# on_wait PID -> waits for a background job, so that a signal ends the verb at once (the traps of hold_begin), and returns its status
on_wait() { local rc=0; ON_PID=$1; wait "$1" || rc=$?; ON_PID=''; return "$rc"; }
on_sleep() { sleep "$1" & on_wait "$!"; }
on_a() { jq -r "$1" "$ON_TMP/answer.json"; }
on_v() { jq -r "$1" "$ON_TMP/verdict"; }
# on_made JSON -> an answer of suite_remote.py that says ok; anything else ends the verb with its text
on_made() { [ "$(jq -r '.ok' <<<"$1" 2>/dev/null)" = true ] || fail "the request could not be made: $(jq -r '.text // "see above"' <<<"${1:-null}")"; }

# on_send SECONDS FILE... -> the files as the request; the checked answer is ON_TMP/answer.json. Status 1 when no usable answer came: ON_WHY (a cause of
# remote-verify-unreachable) and ON_SAID (what ssh or the other host printed). The answer decides and not the status of ssh: a refusal is an answer too, and the other
# host may answer before it has read all of the request
on_send() {
  local secs=$1 rc=0 out; shift
  { cat -- "$@" 2>/dev/null; } | timeout "$secs" ssh -T -o BatchMode=yes -o ConnectTimeout=10 -- "$ON_DEST" qargi suite serve >"$ON_TMP/raw" 2>"$ON_TMP/errors" &
  on_wait "$!" || rc=$?
  out=$(on_py answer --file "$ON_TMP/raw") || out='{}'
  if [ "$(jq -r '.ok' <<<"$out")" = true ]; then jq -c .answer <<<"$out" > "$ON_TMP/answer.json"; return 0; fi
  ON_SAID=$(tail -n 3 "$ON_TMP/errors" | LC_ALL=C tr -c '[:print:]\n' '?' | cut -c1-300)
  case $rc in
    124) ON_WHY=timeout;;
    255) ON_WHY=no-connection;;
    127) ON_WHY=no-qargi;;
    *) ON_WHY=no-answer; ON_SAID="$(jq -r '.text // ""' <<<"$out")${ON_SAID:+$'\n'$ON_SAID}";;
  esac
  return 1
}
# on_unreachable WHAT -> the refusal when no answer came; WHAT says what was sent
on_unreachable() { REFUSE_MORE="${ON_SAID:-$ON_DEST printed nothing}"$'\n'"  $1"; refuse remote-verify-unreachable host="$ON_DEST" cause="$ON_WHY"; }
# on_refused -> the refusal of the other host, with its own text: what it calls `here` is that host
on_refused() {
  local c; c=$(on_a .code)
  REFUSE_MORE="$ON_DEST says: $(on_a .text)"
  case $c in
    project) refuse remote-verify-differs host="$ON_DEST" what=project;;
    identity-differs) refuse remote-verify-differs host="$ON_DEST" what=identity;;
    qargi-differs) refuse remote-verify-differs host="$ON_DEST" what=qargi;;
  esac
  refuse remote-verify-refused host="$ON_DEST" cause="$c"
}
# on_differs WHAT HERE THERE
on_differs() { REFUSE_MORE="$1: here $2, there $3"; refuse remote-verify-differs host="$ON_DEST" what="$1"; }
# on_meet -> the key that the other host names must be one the owner accepted, and its project and qargi the ones of this host, before anything of the project is sent there
on_meet() {
  local out who key add
  out=$(jq -nc --slurpfile a "$ON_TMP/answer.json" --arg c "$TESTCMD" --arg e "$SUITE_ENV_ID" '{answer: $a[0], command: $c, environment_id: (if $e == "" then null else $e end)}' \
    | on_py meet --signers "$ON_SIGNERS") || fail "the answer of $ON_DEST could not be compared: nothing was sent"
  [ "$(jq -r .ok <<<"$out")" != true ] || return 0
  if [ "$(jq -r .code <<<"$out")" = differs ]; then on_differs "$(jq -r .what <<<"$out")" "$(jq -r .here <<<"$out")" "$(jq -r .there <<<"$out")"; fi
  who=$(on_a '.principal // ""') key=$(on_a '.key // ""')
  add="qargi marshal signers add --suite --project $PROJ --line '$who namespaces=\"qargi-suite-run/1\" $key'"
  case $(jq -r .what <<<"$out") in
    no-key) REFUSE_MORE="$ON_DEST has no signing key, so it could sign no result: run qargi marshal key init there";;
    key-differs) REFUSE_MORE="$ON_DEST answers as $who with another key than the one the owner accepted for $PROJ. If its key was replaced, the owner removes the old one (qargi marshal signers remove --suite --project $PROJ $who), compares the new key with credentials/marshal_ed25519.pub on that host and accepts it with:"$'\n'"    $add";;
    *) REFUSE_MORE="$ON_DEST answers as $who, which the owner has not accepted for $PROJ. Compare the key with credentials/marshal_ed25519.pub on that host; then the owner accepts it with:"$'\n'"    $add";;
  esac
  refuse remote-verify-host-unknown host="$ON_DEST" cause="$(jq -r .what <<<"$out")"
}

# on_known -> when the newest run of the commit ended that this host knows of: the record of the branch, when it is of the commit, and the passes and fails of the commit in
# the history, whatever command they ran. A run that was interrupted decided nothing (it leaves the record as it was) and is left out. Empty when there is none
on_known() {
  { jq -r --arg h "$h" 'select(.sha == $h) | .at // empty' "$(rec "$BR")" 2>/dev/null
    on_history | jq -r '.entries[] | select(.result != "interrupted") | .ended // empty'
  } | LC_ALL=C sort | tail -n 1
}
# on_held FILE JQ -> the digest of a document: the one in the record of the branch or in the answer; empty when there is none
on_held() { local d; d=$(jq -r "$2 // empty" "$1" 2>/dev/null) || d=''; [ -z "$d" ] || sha256sum <<<"$d" | cut -c1-64; }
# on_recorded AT -> whether every run of the commit that is known here to have ended at AT is one of the host that answers
on_recorded() {
  on_history | jq -e --arg w "$(on_a .principal)" --arg a "$1" '[.entries[] | select(.result != "interrupted" and .ended == $a) | .host] | length > 0 and all(. == $w)' >/dev/null 2>&1
}
on_history() { python3 -I "$(dirname "$HISTW")/history.py" --project "$PROJ" --kind suite --head "$h" --limit 1000 --json </dev/null 2>/dev/null; }
# on_start true|false -> asks for a run of the commit, with true also when a result of it is stored there. The answer is ON_TMP/answer.json: started, running, done or
# refused, or, when the answer of the request was lost, the answer to one more question
on_start() {
  local out n again=$1
  rm -f -- "$ON_TMP/bundle"
  ON_NONCE=$(python3 -I -c 'import secrets; print(secrets.token_hex(16))') || fail "the request could not be made: no random value came"
  out=$(jq -c --slurpfile a "$ON_TMP/first.json" '. + {held: $a[0].held}' "$ON_TMP/offer" | on_py pack --repo "$REPO" --feature "$NAME_ARG" --out "$ON_TMP/bundle") || out=''
  on_made "$out"; printf '%s\n' "$out" > "$ON_TMP/packed"
  on_made "$(jq -nc --slurpfile o "$ON_TMP/offer" --slurpfile b "$ON_TMP/packed" --slurpfile d "$ON_TMP/doctor" --argjson q "$(on_py code)" --arg p "$PROJ" --arg n "$NAME_ARG" --arg c "$TESTCMD" \
    --arg e "$SUITE_ENV_ID" --arg w "$QUEUE_WAIT" --argjson again "$again" --arg nonce "$ON_NONCE" '$o[0] | {op: "run", project: $p, name: $n, commit, tree, command: $c, environment_id: (if $e == "" then null else $e end), refs, doctor: $d[0], qargi: $q,
      queue_wait: (if $w == "" then null else ($w | tonumber) end), again: $again, nonce: $nonce, bundle: $b[0].bundle}' | on_py compose --out "$ON_TMP/run")"
  if [ -f "$ON_TMP/bundle" ]; then set -- "$ON_TMP/bundle"; else set --; fi
  if ! on_send 300 "$ON_TMP/run" "$@"; then
    out="$ON_WHY"$'\n'"$ON_SAID"
    if on_send 30 "$ON_TMP/poll"; then case $(on_a '.state // ""') in queued|running) return 0;; esac; fi
    ON_WHY=${out%%$'\n'*} ON_SAID=${out#*$'\n'}
    on_unreachable "whether the run was started there is not known: the same command shows it"
  fi
  [ "$(on_a .answer)" = started ] || return 0
  n=$(jq '[.refs | to_entries[] | select(.value != null and (.key | startswith("refs/tags/")))] | length' "$ON_TMP/offer")
  echo "sent ${h:0:7} to $ON_DEST ($(jq -r --arg n "$n" '"\(.commits) commit(s), \($n) tag(s) named, " + (if .bundle == null then "no bundle: it has every object" else "\((.bundle.bytes + 999) / 1000 | floor) kB" end)' "$ON_TMP/packed")); nothing was pushed to origin"
}
# on_queue DOCTOR -> where the run is, one line when it changed since the last one (ON_SEEN). DOCTOR is the text for a run this verb started, whose first doctor is done once it is in line
ON_SEEN=''
on_queue() {
  local key s
  key=$(on_a '"\(.state) \(.queue.place) \(.queue.behind)"')
  [ "$key" != "$ON_SEEN" ] || return 0
  case $key:$ON_SEEN in "queued null null:running "*) return 0;; esac   # the suite has ended and its result is being written
  ON_SEEN=$key
  if [ "$(on_a .queue)" = null ]; then echo "$ON_DEST: the run is being prepared there"
  elif [ "$(on_a .state)" = queued ]; then echo "$ON_DEST: ${1}waiting, place $(on_a '"\(.queue.place // "unknown")\(if .queue.behind then ", behind \(.queue.behind)" else "" end)"')"
  else
    s=$(on_a '.queue.seconds // 0')
    echo "$ON_DEST: running the whole suite on ${h:0:7} since $(date -d "@$(($(date +%s) - s))" +%H:%M), expected length $(on_a '.queue | if .expected_seconds == null then "unknown" else "\(if .approximate then "~" else "" end)\((.expected_seconds + 59) / 60 | floor) min" end')"
    echo "  Ctrl-C leaves the run there; the same command shows it again and takes the result"
  fi
}
# on_ended -> the run ended there without a result: why. Nothing is recorded
on_ended() {
  local c; c=$(on_a '.reason.code // ""')
  if [ "$c" = doctor-differs ] && [ "$(on_a '.reason | has("what")')" = true ]; then on_differs doctor "$(on_a .reason.here)" "$(on_a .reason.there)"; fi
  echo "$ON_DEST: the run of ${h:0:7} ended without a result (${c:-no reason is known}). Nothing is recorded. The same command starts it again." >&2
  on_a '.reason.text // empty' | sed 's/^/  there: /' >&2
}

# on_list FILTER -> up to 20 lines of the verdict, indented
on_list() { jq -r "$1"' | (.[:20][] | "    " + .), (if length > 20 then "    ... and \(length - 20) more" else empty end)' "$ON_TMP/verdict"; }
# on_collect -> judges the result in answer.json and takes it, or refuses it; status 0 for a pass that counts for the head of the branch
on_collect() {
  local res who w at now moved='' f
  jq -nc --slurpfile a "$ON_TMP/answer.json" --slurpfile o "$ON_TMP/offer" --slurpfile d "$ON_TMP/doctor" --slurpfile r "$ON_TMP/reference" --arg p "$PROJ" --arg c "$TESTCMD" --arg e "$SUITE_ENV_ID" \
    '{answer: $a[0], reference: $r[0], want: {project: $p, commit: $o[0].commit, tree: $o[0].tree, command: $c, environment_id: (if $e == "" then null else $e end), doctor: $d[0]}}' \
    | on_py judge --signers "$ON_SIGNERS" > "$ON_TMP/verdict" || fail "the result of $ON_DEST could not be judged: nothing is recorded"
  if [ "$(on_v .ok)" != true ]; then
    w=$(on_v .what)
    case $(on_v .code) in
      differs) on_differs "$w" "$(on_v .here)" "$(on_v .there)";;
      skips)
        case $w in
          extra) REFUSE_MORE="$(on_v '.extra | length') line(s) were not run on $ON_DEST and are not in the list of develop $ON_REF here:"$'\n'"$(on_list .extra)";;
          missing) REFUSE_MORE="the run on $ON_DEST left no complete skip report, so what it did not run is not known";;
          *) REFUSE_MORE="the report from $ON_DEST holds $(on_v .lines_there) line(s), and $(on_v '.lacking | length') of the $(on_v .lines_here) lines of develop $ON_REF here are not in it: a report that lost its lines cannot show what was skipped there";;
        esac
        refuse remote-verify-skips host="$ON_DEST" what="$w";;
      *) REFUSE_MORE=$(on_v 'if .here != null then "\(.what): asked for \(.here), and it holds \(.there)" else .why // "it is no document of a whole-suite run" end')
        refuse remote-verdict-invalid host="$ON_DEST" cause="$w";;
    esac
  fi
  res=$(on_v .result) who=$(on_a .principal) at=$(on_v .at) f=$(rec "$BR")
  # written also when a record with this very document is there: it may be one that was edited or lost its signature, and then this is what makes the pass count again. A newer
  # run of the head the branch has now is not replaced by a result of the head it had
  now=$(sha_of "$BR")
  if [ "$now" != "$h" ] && [ "$(jq -r '.sha' "$f" 2>/dev/null)" = "$now" ]; then moved=" The record of $BR is of that head and stays."
  else jq -c .record "$ON_TMP/verdict" > "$ON_TMP/record"; record_keep "$BR" "$h" "$res" < "$ON_TMP/record"; fi   # no pipe: a record that cannot be written ends the verb
  if ! on_history | jq -e --arg w "$who" --arg a "$at" 'any(.entries[]; .host == $w and .ended == $a)' >/dev/null 2>&1; then
    on_v '.record.gates // [] | .[] | tojson' > "$ON_TMP/gates"
    on_v '.record.failing_tests // [] | .[]' | python3 -I "$HISTW" suite --project "$PROJ" --verb "feature verify" --name="$NAME_ARG" --branch="$BR" --head="$h" --tree="$(on_v .record.tree)" --command="$TESTCMD" \
      --env-id="$SUITE_ENV_ID" --result="$res" --started="$(on_v .started)" --ended="$at" --seconds="$(on_v .seconds)" --gates="$ON_TMP/gates" --names=- --host="$who" || true
  fi
  if [ "$res" = fail ]; then
    echo "full suite: fail at ${h:0:7} on another host ($who), $(on_v .seconds) s; failing: $(on_v 'if .failing_total == 0 then "no name in its output" else (.failing[:10] | map(sub("^(FAIL:?|--- FAIL:) *"; "")) | join(", ")) + " (\(.failing[:10] | length) of \(.failing_total))" end')"
    echo "  log there: suite-logs/$PROJ.remote-${h:0:12}.log in the state directory of $ON_DEST"
    echo "the same commit may run again, there (the same command) or here: you decide"
    return 1
  fi
  echo "full suite: pass at ${h:0:7} on another host ($who), $(on_v .seconds) s, signature good"
  echo "not run there: $(on_v .lines_there) line(s), each also not run here at develop $ON_REF"
  echo "not run here, run there: $(on_v '.lacking | length') line(s)"; on_list .lacking
  now=$(sha_of "$BR")
  if [ "$now" != "$h" ]; then echo "$BR moved to ${now:0:7} meanwhile: this pass counts for ${h:0:7} alone, and the head has to be verified.$moved"; return 1; fi
  echo "counts for qargi feature finish $NAME_ARG; not for a release (qargi release verify VERSION runs here)"
}

# verify_on -> the verb, from the head h of the branch on; its status is 0 only for a pass that counts
verify_on() {
  local first next state at known known0='' why started='' void='' fails starts=0 doctor old mine held0 doc
  ON_SIGNERS=$DA_STATE/marshal/$PROJ.suite-signers
  # what this host knows before it asks: a result that becomes known here while the verb waits was taken by another call of it
  known0=$(on_known) held0=$(on_held "$(rec "$BR")" .remote.document)
  # a pass at the head is enough while it counts; --again asks for one more run all the same
  if [ -z "$AGAIN" ] && [ "$(verified "$BR")" = "$h pass" ]; then
    if remote_record_ok "$(cat "$(rec "$BR")")"; then
      echo "full suite: pass at this head already ($(if [ -z "$RR_HOST" ]; then echo "run here"; else echo "on another host, $RR_HOST, signature good"; fi)); nothing to do"
      return 0
    fi
    void=1; echo "the pass recorded for this head was made on another host ($RR_HOST) and does not count: $RR_WHY"
  fi
  ON_TMP=$(mktemp -d "$DA_STATE/.verify-on.XXXXXX") || fail "could not make a directory in $DA_STATE: nothing was run or sent"
  # what this host leaves out itself: without a list of its own it cannot tell a case that was skipped there from one that never runs
  if ! jq -ce 'select((.sha | type) == "string" and (.sha | test("^([0-9a-f]{40}|[0-9a-f]{64})$")) and (.at | type) == "string" and (.skips | type) == "array")' \
      "$(skips_reference "$TESTCMD" "$SUITE_ENV_ID")" > "$ON_TMP/reference" 2>/dev/null; then
    REFUSE_MORE="$PROJ has no local whole-suite pass of develop under the feature's test command and verify.environment that lists the lines not run here"
    refuse remote-verify-no-reference project="$PROJ" cause=none
  fi
  ON_REF=$(jq -r .sha "$ON_TMP/reference")
  if ! GIT_NO_REPLACE_OBJECTS=1 g merge-base --is-ancestor "$ON_REF" "$h" 2>/dev/null; then
    REFUSE_MORE="the last local pass of develop that lists them is of ${ON_REF:0:7}, which is not in the history of ${h:0:7} (if develop has it: qargi feature sync $NAME_ARG)"
    refuse remote-verify-no-reference project="$PROJ" cause=not-in-history
  fi
  ON_REF=${ON_REF:0:7}
  busy_begin verify-on "$NAME_ARG"
  hold_begin "$NAME_ARG"
  # the doctor as the other host runs it: the same program, in a checkout of the commit that is removed again
  worktree "$h"
  # shellcheck disable=SC2154  # af is set by project_load
  run_clean "$WT" env GIT_NO_REPLACE_OBJECTS=1 python3 -I "$ON_SR" doctor --repo "$WT" --answers "$af" > "$ON_TMP/doctor" || fail "the doctor command of $PROJ could not be run: nothing was sent"
  cleanup
  if [ "$(jq '.command == null' "$ON_TMP/doctor")" = true ]; then
    REFUSE_MORE="$PROJ has no doctor command, so whether the two hosts have the same tools cannot be compared: qargi project set $PROJ env.doctor_command '...'"
    refuse remote-verify-differs host="$ON_DEST" what=doctor-missing
  fi
  doctor=$(jq -r '"\(.lines | length) line(s)"' "$ON_TMP/doctor")
  echo "here: reference develop $ON_REF (local pass of $(jq -r '.at[:10]' "$ON_TMP/reference"), $(jq '.skips | length' "$ON_TMP/reference") line(s) not run); doctor at ${h:0:7}: $doctor$(jq -r 'if .exit == 0 then "" else ", exit \(.exit)" end' "$ON_TMP/doctor") ($(jq -r '.command | gsub("[[:cntrl:]]"; "?") | .[:80]' "$ON_TMP/doctor"))"

  on_py offer --repo "$REPO" --commit "$h" > "$ON_TMP/offer"; on_made "$(cat "$ON_TMP/offer")"
  on_made "$(jq -c --arg p "$PROJ" '{op: "ask", project: $p, commit, candidates}' "$ON_TMP/offer" | on_py compose --out "$ON_TMP/ask")"
  on_made "$(jq -c --arg p "$PROJ" '{op: "ask", project: $p, commit, candidates: []}' "$ON_TMP/offer" | on_py compose --out "$ON_TMP/poll")"
  on_send 30 "$ON_TMP/ask" || on_unreachable "nothing was sent but the question what it holds"
  [ "$(on_a .answer)" != refused ] || on_refused
  if [ "$(on_a .answer)" != ask ]; then ON_WHY=no-answer ON_SAID="it did not answer the question"; on_unreachable "nothing was sent but the question what it holds"; fi
  on_meet
  echo "$ON_DEST: names the accepted key of $(on_a .principal); qargi $(on_a '"\(.qargi.version) (code \(.qargi.code[:8]))"') equal; test command equal"
  cp -- "$ON_TMP/answer.json" "$ON_TMP/first.json"
  read -r first next <<<"${QARGI_ON_POLL:-5 60}"

  # one turn for each answer to `ask`: wait for a run that goes on, take the result, or start a run
  while :; do
    state=$(on_a .state) why=''
    case $state in
      queued|running) on_queue "${started:+doctor equal ($doctor); }"; on_sleep "$next";;
      done)
        # the newest run decides: a stored result is taken only when it ended after every run of the commit that is known here. The run that this verb started is newer than
        # all that was known at the start, whatever the two clocks say: the signed text of its document holds the nonce of that request, so no other result passes for it
        at=$(on_a '.at // ""') known=$(on_known)
        old='' mine='' doc=$(on_held "$ON_TMP/answer.json" .document)
        ! jq -e --slurpfile f "$ON_TMP/first.json" '.document == $f[0].document' "$ON_TMP/answer.json" >/dev/null || old=1
        [ -z "$ON_NONCE" ] || [ "$(on_a .nonce)" != "$ON_NONCE" ] || mine=1
        if [ -n "$started" ] && [ -n "$old" ]; then
          echo "$ON_DEST: the result there (${at:-no time}) is the one that was stored there before the run was started, and not one of that run: it is not taken. The same command asks for a run there again; qargi feature verify $NAME_ARG runs the suite here"
          return 1
        elif [ -n "$AGAIN" ] && [ -z "$started" ] && [ -n "$old" ]; then why="a result is stored there (${at:-no time}) and --again asks for a new run"
        elif [ -z "$at" ] || [ -z "$known" ] || [[ $at > $known ]] || { [ -n "$mine" ] && [ "$known" = "$known0" ]; } || { [ -n "$void" ] && [ "$at" = "$known" ]; }; then on_collect; return
        # another call that waited for the same run has taken it since: this one shows it too, and nothing runs again
        elif { [ "$doc" != "$held0" ] && [ "$doc" = "$(on_held "$(rec "$BR")" .remote.document)" ]; } || { [ "$at" = "$known" ] && [ "$known" != "$known0" ] && on_recorded "$at"; }; then on_collect; return
        elif [ -n "$started$ON_SEEN" ]; then
          echo "$ON_DEST: the result there ($at) is not taken: $([ -z "$started" ] || [ -n "$mine" ] || echo "it is not the one of the run that was started, and ")it is not newer than the last run of ${h:0:7} known here ($known), which decides. The first time is of the clock there and the other may be of the clock here: keep both set. qargi feature status $NAME_ARG shows the runs; the same command asks for a run there again; qargi feature verify $NAME_ARG runs the suite here"
          return 1
        elif [ "$at" = "$known" ]; then why="the result stored there ($at) is the one already shown here: running again"
        else why="the result stored there ($at) is older than the last run of this commit here ($known): running again"; fi;;
      *)
        if [ -n "$started$ON_SEEN" ]; then on_ended; return 1; fi
        [ "$state" = none ] || why="an earlier run of ${h:0:7} there ended without a result ($(on_a '.reason.code // "no reason is known"')): running again";;
    esac
    if [ "$state" != queued ] && [ "$state" != running ]; then
      [ -z "$why" ] || echo "$ON_DEST: $why"
      starts=$((starts + 1)); [ "$starts" -le 5 ] || fail "$ON_DEST was asked 5 times to run ${h:0:7} and no run of it was seen: look at qargi suite status there. Nothing is recorded"
      known0=$(on_known) held0=$(on_held "$(rec "$BR")" .remote.document) void=''
      on_start "$(if [ "$state" = "done" ]; then echo true; else echo false; fi)"
      case $(on_a .answer) in started) started=1;; refused) on_refused;; esac   # any other answer: there is a run of the commit, or one has just ended. The next question says which
      on_sleep "$first"
    fi
    fails=0
    until on_send 30 "$ON_TMP/poll" && [ "$(on_a .answer)" = ask ]; do
      fails=$((fails + 1))
      [ "$fails" != 3 ] || echo "$ON_DEST did not answer ($fails times); a run there goes on without this connection, and the question is asked again"
      on_sleep "$next"
    done
    [ "$fails" -lt 3 ] || echo "$ON_DEST answers again"
  done
}
