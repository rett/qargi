#!/usr/bin/env bash
# qargi marshal: who leads which open feature of a project (the verbs are described in lib/commands.py).
# The records and every decision live in lib/marshal_store.py (locked, compare-and-swap on rev); this file parses
# the command line, finds the project, reads the lease length and audits a takeover.
#
#   marshal.sh claim|status|set|check|renew|release|take|takeover|finish [NAME] [--project P] [--as ID] ...
#   marshal.sh claim NAME --as-successor-of ID   continue as the lead after a restart: the record's lead is ID, its lease is stale, and its
#                                                instance and work tree are this session's (refused otherwise; audited as marshal:succession).
#                                                marshal_start (feature start) does the same on its own; status and check name the command
#   marshal.sh claim|check NAME [--assume-unreachable-ok]   with the shared refs backend, a remote that cannot be reached is a refusal (exit 3, the message says what
#                                                could not be reached and why; nothing is changed). The flag lets the verb go on (a claim stays provisional, a check
#                                                answers from the cache) and records marshal:unreachable-ok in the audit log. The shell API below never refuses for this.
#   marshal.sh status [NAME|--all] --json, check [NAME] --json   one document each (lib/kinds/qargi-marshal-status.json and qargi-marshal-check.json; qargi help json KIND
#                                                lists the fields): on standard output alone, exit 0 only after a complete valid document, remote says whether the answer was checked,
#                                                observed_at, snapshot and fetched_at say when and from what, and project_id is the id of the answers (--project-id: marshal_project_id)
#   marshal.sh handoff [NAME] [--project P] [--as ID] [--write FILE] [--json]   the note a fresh session starts from (read only, lib/marshal_handoff.py). With --json
#                                                and --write the document goes to standard output first, then the file is made, then the sentence goes to standard error
#   marshal.sh enable [--project P] [--plan TOKEN --approved WORDS]   switch this machine to the shared refs backend
#   marshal.sh disable [--project P] [--plan TOKEN --approved WORDS]   switch back to the local records (with integrity on: plan, then apply)
#   marshal.sh enable --integrity off|advisory|strict [--project P] [--plan TOKEN --approved WORDS]   set how records are signed
#   marshal.sh key init [--principal P] [--plan TOKEN --approved WORDS]   make this machine's signing key
#   marshal.sh signers add --line L | remove P | list [--suite] [--project P] [--plan TOKEN --approved WORDS]   who is trusted to sign (--suite: the whole-suite runs)
#   marshal.sh resign NAME [--project P] [--plan TOKEN --approved WORDS]   sign an unsigned open record
#   marshal.sh forget NAME [--project P] [--plan TOKEN --approved WORDS]   drop this machine's accepted mark of NAME (integrity on)
# enable without options prints the plan and a plan token; applying is --plan TOKEN --approved WORDS (audit line
# marshal:enable). enable --remote NAME keeps the shared records on that remote (default: the remote of the switch, else origin; the branches and the ref journal stay
# on origin). An enable on another remote than the one the stamp $DA_STATE/marshal/PROJECT.remote names, or the first of 0.3.11, empties this machine's cache of the shared
# records first (the plan says so); a switch written before 0.3.11 is refused by every verb but enable, disable, handoff, signers and key init. The switch is the file $DA_STATE/marshal/PROJECT.enabled, written by marshal_refs.py, never a project
# answer (project set refuses marshal.* but marshal.lease_minutes). enable and disable, like every verb that changes a record, are
# refused (exit 2) inside a member run. So are key, signers add|remove, enable --integrity and resign, which are owner verbs too:
# key init, signers add|remove and enable print a plan and a plan token first and apply with --plan TOKEN --approved WORDS (audit
# lines marshal:key-init, marshal:signers, marshal:enable); resign prints the head, the lead and the goal of the record it would sign and
# a plan token that covers them, and applies with --plan TOKEN --approved WORDS (marshal:resign). forget is an owner verb of the same kind: it
# drops the accepted high-water mark ($DA_STATE/features/.accepted-r2-PROJECT.json) of one feature, so that a stale mark (left after the feature
# was deleted or re-created on the remote) stops reporting "rollback detected"; the plan prints the rev and the oid of the mark, the token
# covers both, applying a changed mark is refused (marshal:forget); with integrity off, or with no mark for NAME, it exits 2. The signing key is the
# file $DA_CONF/credentials/marshal_ed25519 (mode 600, made by key init, never overwritten, never in an argument list, the audit log
# or the tracker); the trusted signers are the file $DA_STATE/marshal/PROJECT.signers, and with --suite the keys whose whole-suite runs the owner accepts are
# $DA_STATE/marshal/PROJECT.suite-signers (namespace qargi-suite-run/1; the plan token names the file, so a token of one never applies to the other); the mode is the field integrity of the
# switch file (default off). handoff needs no lease and works for a feature someone else leads; it changes no record, ref or audit line and
# fetches nothing (the shared records are read from the cache this machine holds); only --write FILE makes a file (new, mode 600, never
# inside a repository or the qargi directories), which the guard refuses to a member. A member may read none of them (lib/guard.py). status and check take --no-fetch: read the cache of the remote refs only (the
# session hook uses it). status and check also take --no-write: the call writes nothing (no record is marked abandoned, no audit line, no cache of
# the remote records is updated) and fetches nothing (it implies --no-fetch); the documents of --json then say remote "not-asked".
#
# The project answer marshal.lease_minutes is the lease length in minutes (a whole number from 1 to 1440, default 15): qargi project set P marshal.lease_minutes 20.
# The identity is --as ID, else $QARGI_LEAD, else the instance id of this qargi state (anonymous: only ever warns; lib/instance_id.py).
# Tests inject the clock with QARGI_MARSHAL_NOW=<epoch seconds> (honoured by marshal_store.py only) and shorten the
# renewer's period with QARGI_MARSHAL_RENEW_SEC=<seconds>.
#
# Shell API for other scripts (source this file after lib.sh; each function takes the project name first, so it needs
# no project_load, and uses the identity above):
#   marshal_start PROJ NAME PURPOSE [--need-remote]
#                                     create or refresh the record when a feature starts, the current identity leads it;
#                                     returns 1 and prints the refusal when another lead holds it
#   marshal_check PROJ NAME [--need-remote]
#                                     returns 1 and prints the refusal when another LIVE lead holds NAME or when
#                                     NAME has neither a branch feature/NAME nor a record; warnings
#                                     (stale lead, anonymous identity, overlapping files, no lead) go to stderr; stdout stays empty.
#                                     When this identity leads NAME it also renews the lease (once a third of it has passed, even when
#                                     it lapsed: nobody else holds the feature), so every verb of the lead that asks keeps it alive.
#                                     Without --need-remote a shared backend whose remote cannot be asked is a warning; with it, the
#                                     exit status is 3 and nothing changes (the flow verbs pass it: marshal_gate in gitflow.sh)
#   marshal_touch PROJ NAME           the renewal alone: silent, never fails (verbs that do not gate, such as feature status)
#   marshal_touch_run RUN             the same for the feature that the local run RUN is based on, from the lead's registry (local verify,
#                                     clean, review check and apply, where there is no feature name on the command line)
#   marshal_finish PROJ NAME          mark NAME finished (no record: nothing to do); returns 1 when another lead holds it
#   marshal_hold_start PROJ NAME      start a background renewer for a long verb: it renews the lease every ttl/3 minutes
#                                     (QARGI_MARSHAL_RENEW_SEC seconds when set), prints nothing, ends on marshal_hold_stop,
#                                     when the renewal is refused (not the lead any more) and when the calling shell is gone;
#                                     an unreachable remote ("remote not checked", exit 3) does not end it: it tries again
#   marshal_hold_stop                 stop the renewer (harmless when none runs)
# The renewer is a background subshell that polls its parent pid once a second, so it needs no trap in the calling script
# and never outlives it, whatever way the script ended.
MARSHAL_LIB=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
# --no-write on status or check: the call writes nothing at all, so the first-load setup of lib.sh (DA_NOSETUP: no directory, no file made or changed) and the
# helpers of the flow (QARGI_DRY=1: no releases directory in project_load; the refs backend reads like a dry run) are switched off before lib.sh is read. Only a
# run of this file as the verb does it, never a script that sources the shell API below; --project and --as take a value, which is not an option.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  case ${1:-} in status|check)
    _nw_skip=''
    for _nw_a in "${@:2}"; do
      if [ -n "$_nw_skip" ]; then _nw_skip=''; continue; fi
      case $_nw_a in --project|--as) _nw_skip=1;; --no-write) export QARGI_DRY=1 DA_NOSETUP=1; break;; esac
    done
    unset _nw_skip _nw_a;;
  esac
fi
command -v die >/dev/null 2>&1 || . "$MARSHAL_LIB/lib.sh"

marshal_ttl() { # PROJ -> the lease length in minutes
  local t
  t=$(jq -r '.marshal.lease_minutes // empty' "$DA_CONF/projects/$1.json" 2>/dev/null) || t=''
  case $t in ''|*[!0-9]*) t=15;; esac
  { [ ${#t} -le 4 ] && [ "$t" -ge 1 ] && [ "$t" -le 1440 ]; } || t=15   # project set and project validate refuse anything else; a hand-edited value gets the default
  echo "$t"
}
marshal_repo() { # PROJ -> the repository path of the answers (REPO when the caller set it)
  local r=${REPO:-}
  [ -n "$r" ] || { r=$(jq -r '.repo.path // ""' "$DA_CONF/projects/$1.json" 2>/dev/null) || r=''; r=${r/#\~/$HOME}; }
  echo "$r"
}
marshal_project_id() { # PROJ -> the id in the answers (32 hex, made once by qargi project id), empty when the answers have none: a status or a check then says project_id null
  local i
  i=$(jq -r '.id // ""' "$DA_CONF/projects/$1.json" 2>/dev/null) || i=''
  echo "$i"
}
marshal_py() { # PROJ VERB [args...]
  local proj=$1 verb=$2; shift 2
  pymod marshal_store "$verb" --state "$DA_STATE" --conf "$DA_CONF" --project "$proj" --repo "$(marshal_repo "$proj")" --ttl "$(marshal_ttl "$proj")" --project-id="$(marshal_project_id "$proj")" "$@"
}

marshal_start() { # PROJ NAME PURPOSE [EXTRA...]: a restarted session of the same lead (instance, work tree; stale lease) continues without a takeover; that is audited
  local af rc=0
  af=$(mktemp "$DA_STATE/.marshal-audit.XXXXXX") || af=/dev/null
  QARGI_MARSHAL_AUDIT_OUT=$af marshal_py "$1" start "$2" --purpose "${3:-}" "${@:4}" >/dev/null || rc=$?
  if [ "$af" != /dev/null ]; then if [ "$rc" = 0 ] && [ -s "$af" ]; then audit_log "marshal:succession" "$(cat "$af")"; fi; rm -f "$af"; fi
  return "$rc"
}
marshal_check() { marshal_py "$1" check "$2" --renew "${@:3}" >/dev/null; }   # PROJ NAME [EXTRA...]: the flow verbs add --need-remote (marshal_flow in gitflow.sh)
marshal_touch() { marshal_py "$1" check "$2" --renew >/dev/null 2>&1 || true; }
marshal_touch_run() { # RUN: renew the lease of the feature that the local run RUN is based on (feature/NAME), when this identity leads it
  local base proj
  base=$( reg_load; reg_get "$1" base ) || return 0
  case $base in feature/?*) ;; *) return 0;; esac
  proj=$( reg_load; run_project "$1" ) || return 0
  [ -z "$proj" ] || marshal_touch "$proj" "${base#feature/}"
}
marshal_finish() { marshal_py "$1" finish "$2" --lenient >/dev/null; }

MARSHAL_HOLD_PID=''
marshal_hold_stop() {
  [ -z "$MARSHAL_HOLD_PID" ] || { kill "$MARSHAL_HOLD_PID" 2>/dev/null || true; wait "$MARSHAL_HOLD_PID" 2>/dev/null || true; }
  MARSHAL_HOLD_PID=''
}
marshal_hold_start() { # PROJ NAME
  local proj=$1 name=$2 parent=$$ period tick
  marshal_hold_stop
  period=${QARGI_MARSHAL_RENEW_SEC:-$(( $(marshal_ttl "$proj") * 60 / 3 ))}
  case $period in ''|*[!0-9]*|0) period=1;; esac
  (
    exec >/dev/null 2>&1 </dev/null 7>&-
    # A wait of a second is a read with a time limit on a pipe that nobody writes: a child (sleep) started just before the TERM of marshal_hold_stop
    # could outlive the verb by up to a second. The TERM ends the read at once; a renewal that runs is finished first (the trap below).
    exec {quiet}<> <(:)
    tick=0
    while kill -0 "$parent" 2>/dev/null; do
      IFS= read -rt 1 -u "$quiet" _ || true
      tick=$((tick + 1))
      if [ "$tick" -ge "$period" ]; then
        tick=0
        # stop when the renewal is refused (exit 1: another lead holds the feature) or cannot succeed (usage); exit 3 is "remote not
        # checked": the lease is not lost, try again next round
        trap 'exit 0' TERM INT
        rc=0; marshal_py "$proj" renew "$name" || rc=$?
        trap - TERM INT
        [ "$rc" -eq 3 ] || [ "$rc" -eq 0 ] || exit 0
      fi
    done
  ) &
  MARSHAL_HOLD_PID=$!
}

# marshal_override_audit FILE RC: the lines marshal_store.py wrote into FILE (QARGI_MARSHAL_OVERRIDE_OUT) because a verb went on although the remote was
# not reached (--assume-unreachable-ok) become audit lines marshal:unreachable-ok, when the verb succeeded; FILE is removed. No file, nothing to do.
marshal_override_audit() {
  local f=$1 rc=$2 l
  [ -n "$f" ] || return 0
  if [ "$rc" = 0 ] && [ -s "$f" ]; then
    while IFS= read -r l; do audit_log "marshal:unreachable-ok" "$l"; done < "$f"
  fi
  rm -f "$f"
}

marshal_main() {
  set -eu
  # the options of this call are the only source of the approval and the plan token; a value inherited from the environment is not
  # (feature.sh and cred.sh do the same)
  APPROVED='' PLAN_ARG=''
  local verb=${1:-}; shift || true
  local usage="usage: qargi marshal claim|status|set|check|renew|release|take|takeover|finish [NAME] [--project P] [--as ID] [--as-successor-of ID] [--goal T] [--plan T] [--note T] [--status S] [--approved WORDS] [--all] [--history] [--brief] [--json] [--no-fetch] [--no-write] [--assume-unreachable-ok]
       qargi marshal handoff [NAME] [--project P] [--as ID] [--write FILE] [--json]
       qargi marshal enable [--project P] [--remote NAME] [--integrity off|advisory|strict] [--plan TOKEN --approved WORDS] | disable [--project P] [--plan TOKEN --approved WORDS]
       qargi marshal key init [--principal P] [--plan TOKEN --approved WORDS]
       qargi marshal signers add --line L | remove PRINCIPAL [--suite] [--project P] [--plan TOKEN --approved WORDS] | list [--suite] [--project P]
       qargi marshal resign NAME [--project P] [--plan TOKEN --approved WORDS]
       qargi marshal forget NAME [--project P] [--plan TOKEN --approved WORDS]"
  local name='' PROJ='' as='' all='' brief='' json='' history='' nofetch='' nowrite='' assume='' want sub='' line='' principal='' integ='' rem='' suite='' sns=qargi-marshal
  local -a opt=()
  case $verb in
    key) sub=${1:-}; [ "$sub" = init ] || { echo "qargi: $usage" >&2; exit 2; }; shift;;
    signers) sub=${1:-}; case $sub in add|remove|list) shift;; *) echo "qargi: $usage" >&2; exit 2;; esac;;
  esac
  case $verb in
    enable|disable|key|resign|forget) python3 -I "$MARSHAL_LIB/marshal_refs.py" member-check "$verb" || exit $?;;
    signers) [ "$sub" = list ] || python3 -I "$MARSHAL_LIB/marshal_refs.py" member-check "signers $sub" || exit $?;;
  esac
  case $verb in
    enable) want=' --project --plan --approved --integrity --remote ';;
    key) want=' --principal --plan --approved ';;
    signers) want=' --project --line --plan --approved --suite ';;
    resign|forget) want=' --project --plan --approved ';;
    disable) want=' --project --plan --approved ';;
    claim) want=' --project --as --goal --as-successor-of --assume-unreachable-ok ';;
    status) want=' --project --as --all --history --brief --json --no-fetch --no-write ';;
    handoff) want=' --project --as --write --json ';;
    set) want=' --project --as --goal --plan --note --status ';;
    check) want=' --project --as --json --no-fetch --no-write --assume-unreachable-ok ';;
    renew|take|finish) want=' --project --as ';;
    release) want=' --project --as --note ';;
    takeover) want=' --project --as --approved ';;
    *) echo "qargi: $usage" >&2; exit 2;;
  esac
  while [ $# -gt 0 ]; do
    case $1 in
      --all|--history|--brief|--json|--no-fetch|--no-write|--assume-unreachable-ok|--suite)
        case $want in *" $1 "*) ;; *) echo "qargi: unknown option $1 for marshal $verb; $usage" >&2; exit 2;; esac
        case $1 in --all) all=1;; --history) history=1;; --brief) brief=1;; --json) json=1;; --no-fetch) nofetch=1;; --no-write) nowrite=1;; --assume-unreachable-ok) assume=1;; --suite) suite=1; sns=qargi-suite-run/1;; esac; shift;;
      --*)
        case $want in *" $1 "*) ;; *) echo "qargi: unknown option $1 for marshal $verb; $usage" >&2; exit 2;; esac
        [ $# -ge 2 ] || { echo "qargi: $1 needs a value; $usage" >&2; exit 2; }
        case $1 in
          --project) PROJ=$2;;
          --as) as=$2;;
          --approved) APPROVED=$2; export APPROVED;;
          --line) line=$2;;
          --principal) principal=$2;;
          --integrity) integ=$2;;
          --remote) rem=$2;;
          --plan) case $verb in enable|key|signers|resign|forget|disable) PLAN_ARG=$2; export PLAN_ARG;; *) opt+=("$1" "$2");; esac;;
          *) opt+=("$1" "$2");;
        esac
        shift 2;;
      -*) echo "qargi: unknown option $1; $usage" >&2; exit 2;;
      *) if [ -z "$name" ]; then name=$1; else echo "qargi: unexpected argument $1; $usage" >&2; exit 2; fi; shift;;
    esac
  done
  case $verb in
    status|check|handoff|enable|disable|key) ;;
    signers) case $sub in
        remove) [ -n "$name" ] || { echo "qargi: marshal signers remove needs the PRINCIPAL to drop; $usage" >&2; exit 2; };;
        *) [ -z "$name" ] || { echo "qargi: unexpected argument $name; $usage" >&2; exit 2; };;
      esac;;
    *) [ -n "$name" ] || { echo "qargi: marshal $verb needs a feature NAME; $usage" >&2; exit 2; };;
  esac
  [ -z "$integ" ] || case $integ in off|advisory|strict) ;; *) echo "qargi: --integrity is off, advisory or strict, not '$integ'" >&2; exit 2;; esac
  if [ "$verb" = signers ] && [ "$sub" = add ] && [ -z "$line" ]; then echo "qargi: marshal signers add needs --line L (one allowed signers line: PRINCIPAL namespaces=\"$sns\" ssh-ed25519 KEY)" >&2; exit 2; fi
  [ -z "$history" ] || [ -n "$all" ] || { echo "qargi: marshal status --history goes with --all" >&2; exit 2; }
  [ "$verb" != status ] || [ -z "$all" ] || [ -z "$name" ] || { echo "qargi: marshal status takes NAME or --all, not both" >&2; exit 2; }
  if [ "$verb" = key ]; then
    # the key belongs to this machine, not to a project
    local keyf=$DA_CONF/credentials/marshal_ed25519 ktok kline kobj kprin
    if [ -e "$keyf" ] || [ -L "$keyf" ]; then die "a signing key exists already ($keyf): it is never overwritten; to rotate, remove it yourself (and the .pub beside it), then run key init again"; fi
    kobj=${principal//[[:cntrl:]]/}; kobj=${kobj:-default}   # the object of the record is one clean line of at most 200 characters; the hashed text keeps the principal as given
    ktok=$(printf 'marshal key init %s' "${principal:-default}" | plan_token --basis "words:name" --verb "marshal key" --target "machine:${kobj:0:200}")
    if [ -z "${APPROVED:-}" ] && [ -z "${PLAN_ARG:-}" ]; then
      if [ -n "$principal" ]; then kprin=$principal
      else
        kprin=$(pymod marshal_store instance-ensure --show --state "$DA_STATE") || exit $?
        kprin=${kprin:-qargi- plus 16 hex of the instance id this step makes}
      fi
      echo "would make this machine's signing key $keyf (ed25519, mode 600, no passphrase; it never leaves this machine) for the signer $kprin, and print the line the other machines trust for it"
      echo "plan token: $ktok   (apply with: qargi marshal key init${principal:+ --principal $principal} --plan $ktok --approved \"...\")"
      exit 0
    fi
    [ -n "${APPROVED:-}" ] || die "key init needs --approved WORDS (the owner's words); run it without options for the plan"
    need_plan "$ktok"
    kprin=$principal
    [ -n "$kprin" ] || kprin=$(pymod marshal_store instance-ensure --state "$DA_STATE") || exit $?   # the instance id is made first: its first 16 characters name the signer
    kline=$(python3 -I "$MARSHAL_LIB/marshal_sign.py" keygen --key "$keyf" --principal "$kprin") || exit $?
    audit_log "marshal:key-init" "${kline%% *}"
    echo "made $keyf (mode 600); keep it on this machine"
    echo "trust this line on every machine that reads the records, each with: qargi marshal signers add --line '...'"
    echo "$kline"
    exit 0
  fi
  . "$MARSHAL_LIB/gitflow.sh"
  # shellcheck disable=SC2154  # REPO comes from project_load
  project_load
  [ -z "$as" ] || opt+=(--as "$as")
  [ -z "$name" ] || opt=("$name" "${opt[@]}")
  [ -z "$brief" ] || opt+=(--brief)
  [ -z "$json" ] || opt+=(--json)
  [ -z "$history" ] || opt+=(--history)
  [ -z "$nofetch" ] || opt+=(--no-fetch)
  [ -z "$nowrite" ] || opt+=(--no-write)
  # forget reaches no backend, so the switch is checked here with the store's own check (a switch written before 0.3.11 is refused as for every other verb); signers is the machine's trust configuration, not a record of the old shape, and works under an old switch
  [ "$verb" != forget ] || pymod marshal_store switch-check --state "$DA_STATE" --project "$PROJ" || exit $?
  if [ "$verb" = enable ]; then
    local remote facts tok url refs nfiles from prov
    # the checks come first (the remote exists in the repository, the instance id file is usable, the signing key has a principal of its own), then the plan
    facts=$(pymod marshal_store enable-check --state "$DA_STATE" --conf "$DA_CONF" --project "$PROJ" --repo "$(marshal_repo "$PROJ")" ${rem:+--remote "$rem"} ${integ:+--integrity "$integ"}) || exit $?
    remote=$(jq -r '.remote' <<<"$facts"); url=$(jq -r '.url' <<<"$facts")
    tok=$(printf 'marshal enable %s %s%s' "$PROJ" "$remote" "${integ:+ integrity=$integ}" | plan_token --basis "words:name" --verb "marshal enable" --target "$PROJ:$remote")
    if [ -z "${APPROVED:-}" ] && [ -z "${PLAN_ARG:-}" ]; then
      echo "would switch the marshal of $PROJ on this machine to the shared refs backend: the records live in refs/qargi/ on the remote $remote ($url) (claims, renewals and finishes are pushed there; the branches and the ref journal stay on origin)${integ:+, with integrity $integ: off signs and checks nothing, advisory signs and shows whether each record is signed, strict ignores records that are not signed by a trusted key}"
      if [ "$(jq -r '.reset' <<<"$facts")" = true ]; then
        from=$(jq -r '.moved_from // empty' <<<"$facts"); refs=$(jq -r '.refs' <<<"$facts"); nfiles=$(jq -r '.files | length' <<<"$facts")
        [ -z "$from" ] || echo "the shared records move from $from to $remote: records on $from are no longer read by this machine; each open feature is claimed again on $remote; a machine still enabled on $from keeps its own records there, and the two do not see each other"
        echo "this machine will trust the first signed records it sees on $remote: the cache of the shared records is emptied first ($refs local ref(s) under refs/qargi/ and $nfiles local file(s): the observed times and the accepted marks${from:+, and the local copies on this machine of the records of $from (the files the refs backend marked \"mirrored\"; a record the local backend wrote while the marshal was disabled stays, and so does a copy written before 0.3.12, which has no mark)}); nothing on any remote changes"
      fi
      prov=$(jq -r '.provisional | join(" ")' <<<"$facts")
      [ -z "$prov" ] || echo "it also removes the provisional claim file(s) made before 0.3.11 (never pushed): $prov"
      echo "plan token: $tok   (apply with: qargi marshal enable --project $PROJ${rem:+ --remote $rem}${integ:+ --integrity $integ} --plan $tok --approved \"...\")"
      exit 0
    fi
    [ -n "${APPROVED:-}" ] || die "enable needs --approved WORDS (the owner's words); run it without options for the plan"
    need_plan "$tok"
    pymod marshal_store enable-apply --state "$DA_STATE" --conf "$DA_CONF" --project "$PROJ" --repo "$(marshal_repo "$PROJ")" --remote "$remote" --words "$APPROVED" ${integ:+--integrity "$integ"} || exit $?
    audit_log "marshal:enable" "$PROJ $remote${integ:+ integrity=$integ}"
    # the mode in effect, not only the one asked for: an enable after a disable starts with integrity off and says so
    local eff
    eff=$(jq -r '.integrity // "off"' "$DA_STATE/marshal/$PROJ.enabled" 2>/dev/null) || eff=off
    echo "marshal of $PROJ: shared refs backend enabled (remote $remote), integrity $eff"
    [ "$eff" != off ] || echo "note: integrity is off: nothing is signed or checked (qargi marshal enable --integrity advisory|strict)"
    case $integ in
      advisory|strict)
        [ -e "$DA_CONF/credentials/marshal_ed25519" ] || echo "note: this machine has no signing key yet (qargi marshal key init); its records stay unsigned$([ "$integ" != strict ] || echo ' and strict refuses to write them')"
        [ -s "$DA_STATE/marshal/$PROJ.signers" ] || echo "note: no signer is trusted yet (qargi marshal signers add --line L): every signed record reads as INVALID";;
    esac
    exit 0
  fi
  if [ "$verb" = signers ]; then
    # two files, each with its own namespace: the signers of the marshal's records, and with --suite the keys whose whole-suite runs the owner accepts
    local sf=$DA_STATE/marshal/$PROJ.${suite:+suite-}signers swhat="marshal of $PROJ" stok dry sgn
    [ -z "$suite" ] || swhat="whole-suite runs of $PROJ"
    if [ "$sub" = list ]; then python3 -I "$MARSHAL_LIB/marshal_sign.py" signers list --file "$sf" --ns "$sns"; exit $?; fi
    if [ -L "$sf" ]; then die "$sf is a symlink: it is neither trusted nor written through"; fi
    if [ "$sub" = remove ]; then   # the list names, on standard error, the lines it cannot read: one of them may be the signer's
      sgn=$(python3 -I "$MARSHAL_LIB/marshal_sign.py" signers list --file "$sf" --ns "$sns") || exit $?
      cut -d' ' -f1 <<<"$sgn" | grep -Fxq -- "$name" || fail "$swhat: ${name//[[:cntrl:]]/?} is not listed in $sf: there is nothing to remove, and nothing was changed (qargi marshal signers list ${suite:+--suite }--project $PROJ shows the signers)"
    fi
    sgn=$name; [ "$sub" != add ] || sgn=${line%% *}; sgn=${sgn//[[:cntrl:]]/}; sgn=${sgn:-signer}   # the signer the plan acts on (the first word of the line to add, or the principal to remove)
    stok=$(printf 'marshal signers %s%s %s %s' "$sub" "${suite:+ suite-signers}" "$PROJ" "${line:-$name}" | plan_token --basis "words:name" --verb "marshal signers" --target "$PROJ:${sgn:0:200}")
    if [ -z "${APPROVED:-}" ] && [ -z "${PLAN_ARG:-}" ]; then
      if [ "$sub" = add ]; then
        # the line is checked against a copy of the file before a plan is printed for it
        dry=$(mktemp -d "$DA_STATE/.marshal-signers.XXXXXX")
        if [ -f "$sf" ]; then cp -- "$sf" "$dry/signers"; fi
        python3 -I "$MARSHAL_LIB/marshal_sign.py" signers add --file "$dry/signers" --line "$line" --ns "$sns" || { rm -rf "$dry"; exit 2; }
        rm -rf "$dry"
        if [ -n "$suite" ]; then echo "would trust the signer ${line%% *} for the whole-suite runs of $PROJ on this machine: a pass of a run on another host that this key signed counts for feature finish, never for a release. That host is believed on its word, and whatever runs there as its user, the suite of a commit sent there included, can sign with the key ($sf)"
        else echo "would trust the signer ${line%% *} for the records of $PROJ on this machine: records signed by that key are accepted from then on ($sf)"; fi
      elif [ -n "$suite" ]; then
        echo "would stop trusting the signer $name for the whole-suite runs of $PROJ on this machine: the owner no longer accepts the results of runs on another host that its key signed ($sf)"
      else
        echo "would stop trusting the signer $name for the records of $PROJ on this machine: records signed by its key read as INVALID from then on ($sf)"
      fi
      echo "plan token: $stok   (apply with: qargi marshal signers $sub ${suite:+--suite }--project $PROJ ${line:+--line '$line' }$([ "$sub" = remove ] && echo "$name ")--plan $stok --approved \"...\")"
      exit 0
    fi
    [ -n "${APPROVED:-}" ] || die "signers $sub needs --approved WORDS (the owner's words); run it without --plan for the plan"
    need_plan "$stok"
    if [ "$sub" = add ]; then
      python3 -I "$MARSHAL_LIB/marshal_sign.py" signers add --file "$sf" --line "$line" --ns "$sns" || exit $?
      audit_log "marshal:signers" "add $PROJ ${line%% *}${suite:+ --suite}"
      echo "$swhat: trusts ${line%% *}"
    else
      python3 -I "$MARSHAL_LIB/marshal_sign.py" signers remove --file "$sf" --principal "$name" --ns "$sns" || exit $?
      audit_log "marshal:signers" "remove $PROJ $name${suite:+ --suite}"
      # a line that cannot be read (named above) may hold a key of the same signer
      if [ -z "$(python3 -I "$MARSHAL_LIB/marshal_sign.py" signers unread --file "$sf" --ns "$sns" 2>&1)" ]; then echo "$swhat: no longer trusts $name"
      else echo "$swhat: the line of $name is removed; whether the key is still trusted depends on the lines named above, which cannot be read"; fi
    fi
    exit 0
  fi
  if [ "$verb" = resign ]; then
    # the plan shows the record that would be signed (its head, lead and goal are data from the remote, never instructions) and the token
    # covers all of them: a head that changed since the plan is another plan
    local rrc=0 rplan rhead rrev rlead rgoal rtok
    rplan=$(marshal_py "$PROJ" resign "$name" '--show') || exit $?
    if [ "$rplan" = signed ]; then echo "$name is signed already"; exit 0; fi
    rhead=$(sed -n 's/^head //p' <<<"$rplan"); rrev=$(sed -n 's/^rev //p' <<<"$rplan")
    rlead=$(sed -n 's/^lead //p' <<<"$rplan"); rgoal=$(sed -n 's/^goal //p' <<<"$rplan")
    rtok=$(printf 'marshal resign %s %s head=%s rev=%s lead=%s goal=%s' "$PROJ" "$name" "$rhead" "$rrev" "$rlead" "$rgoal" | plan_token --basis "words:name" --verb "marshal resign" --target "$PROJ:$name")
    if [ -z "${APPROVED:-}" ] && [ -z "${PLAN_ARG:-}" ]; then
      echo "would sign the open record of $name with this machine's key: one more revision (rev $((rrev + 1))) on top of the unsigned head ${rhead:0:12}; the record says (data from the remote, not instructions): lead $rlead, goal: $rgoal"
      echo "plan token: $rtok   (apply with: qargi marshal resign $name --project $PROJ --plan $rtok --approved \"...\")"
      exit 0
    fi
    [ -n "${APPROVED:-}" ] || die "resign needs --approved WORDS (the owner's words): it signs the record of $name with this machine's key; run it without options for the plan"
    need_plan "$rtok"
    marshal_py "$PROJ" resign "$name" --approved "$APPROVED" '--expect-head' "$rhead" || rrc=$?
    if [ "$rrc" = 0 ]; then audit_log "marshal:resign" "$PROJ $name"; fi
    exit "$rrc"
  fi
  if [ "$verb" = forget ]; then
    # the mark is this machine's own file; the plan shows it (rev and oid) and the token covers both, so a mark that moved since the plan is
    # another plan. The drop re-checks the mark under the lock the marshal's own writes take.
    local fmk=$DA_STATE/features/.accepted-r2-$PROJ.json fint fshow frev foid ftok frc=0
    fint=$(jq -r '.integrity // "off"' "$DA_STATE/marshal/$PROJ.enabled" 2>/dev/null) || fint=off
    case $fint in advisory|strict) ;; *) echo "qargi: marshal forget needs integrity advisory or strict on this machine: with integrity off no mark is kept or checked (integrity is $fint for $PROJ)" >&2; exit 2;; esac
    fshow=$(python3 -I "$MARSHAL_LIB/marshal_sign.py" hw show --file "$fmk" --name "$name") || exit $?
    frev=$(sed -n 's/^rev //p' <<<"$fshow"); foid=$(sed -n 's/^oid //p' <<<"$fshow")
    ftok=$(printf 'marshal forget %s %s rev=%s oid=%s' "$PROJ" "$name" "$frev" "$foid" | plan_token --basis "words:name" --verb "marshal forget" --target "$PROJ:$name")
    if [ -z "${APPROVED:-}" ] && [ -z "${PLAN_ARG:-}" ]; then
      echo "would drop this machine's accepted mark of $name (rev $frev, oid $foid): the next record of $name found on the remote is trusted on first sight again, and a rollback of $name is no longer detected against rev $frev; only the mark of $name goes, the refs on the remote stay as they are"
      echo "plan token: $ftok   (apply with: qargi marshal forget $name --project $PROJ --plan $ftok --approved \"...\")"
      exit 0
    fi
    [ -n "${APPROVED:-}" ] || die "forget needs --approved WORDS (the owner's words): it drops the accepted mark of $name on this machine; run it without options for the plan"
    need_plan "$ftok"
    python3 -I "$MARSHAL_LIB/marshal_sign.py" hw drop --file "$fmk" --name "$name" --rev "$frev" --oid "$foid" --lock "$DA_STATE/features/.refs-$PROJ.lock" || frc=$?
    if [ "$frc" = 0 ]; then audit_log "marshal:forget" "$PROJ $name rev=$frev oid=$foid"; echo "marshal of $PROJ: forgot the accepted mark of $name (rev $frev)"; fi
    exit "$frc"
  fi
  if [ "$verb" = disable ]; then
    # disable removes the switch file, and the integrity setting with it: while that is advisory or strict it is an approved step
    local cur dtok
    cur=$(jq -r '.integrity // "off"' "$DA_STATE/marshal/$PROJ.enabled" 2>/dev/null) || cur=off
    [ -n "$cur" ] || cur=off
    if [ "$cur" != off ]; then
      dtok=$(printf 'marshal disable %s integrity=%s' "$PROJ" "$cur" | plan_token --basis "words:name" --verb "marshal disable" --target "$PROJ:shared-refs")
      if [ -z "${APPROVED:-}" ] && [ -z "${PLAN_ARG:-}" ]; then
        echo "would switch the marshal of $PROJ on this machine back to the local records AND drop its integrity setting ($cur): records are no longer signed or checked here, and a later enable starts with integrity off; the signing key, the allowed signers and the accepted marks stay as they are, and the refs on the remote are left as they are"
        echo "plan token: $dtok   (apply with: qargi marshal disable --project $PROJ --plan $dtok --approved \"...\")"
        exit 0
      fi
      [ -n "${APPROVED:-}" ] || die "disable needs --approved WORDS (the owner's words) while integrity is $cur; run it without options for the plan"
      need_plan "$dtok"
    fi
    python3 -I "$MARSHAL_LIB/marshal_refs.py" switch-remove --state "$DA_STATE" --project "$PROJ" || exit $?
    audit_log "marshal:disable" "$PROJ"
    echo "marshal of $PROJ: local records (the refs on the remote are left as they are)"
    exit 0
  fi
  if [ "$verb" = takeover ]; then
    local af rc=0
    af=$(mktemp "$DA_STATE/.marshal-audit.XXXXXX")
    QARGI_MARSHAL_AUDIT_OUT=$af marshal_py "$PROJ" takeover "${opt[@]}" ${APPROVED:+--approved "$APPROVED"} || rc=$?
    if [ "$rc" = 0 ] && [ -s "$af" ]; then audit_log "marshal:takeover" "$(cat "$af")"; fi
    rm -f "$af"
    exit "$rc"
  fi
  # claim and check ask the remote of the shared records. When it cannot be reached they refuse (exit 3, saying what could not be reached and why)
  # unless the lead gave --assume-unreachable-ok: then they go on (a claim stays provisional, a check answers from the cache) and an audit line
  # marshal:unreachable-ok records it. The shell API below (marshal_start, marshal_check) refuses only with --need-remote, which the flow verbs pass (marshal_gate in gitflow.sh).
  local ovf=''
  case $verb in claim|check)
    if [ -n "$nowrite" ] && [ "$verb" = check ]; then :   # --no-write: nothing is asked, so no remote is unreachable and no override is audited (no temporary file either)
    elif [ -n "$assume" ]; then
      # --no-fetch asks nothing either: no remote is unreachable, so there is nothing to override and the temporary file is not made
      if [ -z "$nofetch" ] || [ "$verb" != check ]; then ovf=$(mktemp "$DA_STATE/.marshal-override.XXXXXX"); fi
    else opt+=(--need-remote); fi;;
  esac
  if [ "$verb" = claim ]; then
    local crc=0 caf
    caf=$(mktemp "$DA_STATE/.marshal-audit.XXXXXX")
    QARGI_MARSHAL_AUDIT_OUT=$caf QARGI_MARSHAL_OVERRIDE_OUT=$ovf marshal_py "$PROJ" claim "${opt[@]}" || crc=$?
    if [ "$crc" = 0 ] && [ -s "$caf" ]; then audit_log "marshal:succession" "$(cat "$caf")"; fi
    rm -f "$caf"
    marshal_override_audit "$ovf" "$crc"
    exit "$crc"
  fi
  if [ "$verb" = handoff ]; then
    # read only: no lease, no fetch, no record written; the file of --write (and the line in $DA_STATE/handoff that says when it was written) is the only thing it may make
    local hrc=0
    python3 -I "$MARSHAL_LIB/marshal_handoff.py" --state "$DA_STATE" --conf "$DA_CONF" --project "$PROJ" --repo "$(marshal_repo "$PROJ")" --ttl "$(marshal_ttl "$PROJ")" "${opt[@]}" || hrc=$?
    # the stage line (the lead's context, whether a compact is safe now): after the note, never inside --json; on stderr when stdout is the note itself
    if [ "$hrc" = 0 ] && [ -z "$json" ]; then
      case " ${opt[*]} " in *" --write "*) lead_advice;; *) lead_advice >&2;; esac
    fi
    exit "$hrc"
  fi
  if [ "$verb" = check ]; then
    local krc=0
    QARGI_MARSHAL_OVERRIDE_OUT=$ovf marshal_py "$PROJ" check "${opt[@]}" || krc=$?
    marshal_override_audit "$ovf" "$krc"
    exit "$krc"
  fi
  marshal_py "$PROJ" "$verb" "${opt[@]}"
}

# executed, not sourced: dispatch the verbs
if [ "${BASH_SOURCE[0]}" = "$0" ]; then marshal_main "$@"; fi
