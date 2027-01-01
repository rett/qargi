#!/usr/bin/env bash
# shellcheck disable=SC2154  # af, REPO, PROJ come from gitflow.sh (project_load)
# The backlog of a project, the markdown file that the answer backlog.file names: backlog.sh list|add|done|graph (lib/backlog.py reads and writes it).
# graph never runs the setup of lib.sh, so it creates nothing.
if [ "${1:-}" = graph ]; then export DA_NOSETUP=1; fi
. "$(dirname "$0")/lib.sh"
if [ "${1:-}" = graph ]; then
  shift
  export QARGI_CONF=$DA_CONF
  exec python3 -B -I "$(dirname "$0")/backlog_graph.py" "$@"
fi

verb=${1:-}; shift || true
PROJ='' PLAN_ARG='' APPROVED='' JSON='' EVIDENCE='' EVSET='' DETAIL='' DETSET='' POS=()
USAGE="usage: qargi backlog list [--json] [--project P] | add ID TEXT [--detail TEXT] [--project P] | done ID [ID...] --evidence TEXT [--project P] [--plan T --approved WORDS]"
while [ $# -gt 0 ]; do
  case $1 in
    --project) need_val "$1" $#; PROJ=$2; shift 2;; --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;; --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --evidence) need_val "$1" $#; EVIDENCE=$2; EVSET=1; shift 2;;
    --detail) need_val "$1" $#; DETAIL=$2; DETSET=1; shift 2;;
    --json) JSON=1; shift;;
    -*) usage_die "unknown option $1";;
    *) POS+=("$1"); shift;;
  esac
done
export PLAN_ARG
case $verb in
  list) [ ${#POS[@]} = 0 ] && [ -z "$EVSET" ] && [ -z "$DETSET" ] && [ -z "$PLAN_ARG" ] && [ -z "$APPROVED" ] || usage_die "$USAGE";;
  add) [ ${#POS[@]} = 2 ] && [ -z "$JSON" ] && [ -z "$EVSET" ] && [ -z "$PLAN_ARG" ] && [ -z "$APPROVED" ] || usage_die "$USAGE";;
  done) [ ${#POS[@]} -ge 1 ] && [ -z "$JSON" ] && [ -z "$DETSET" ] || usage_die "$USAGE";;
  *) usage_die "$USAGE";;
esac
. "$(dirname "$0")/gitflow.sh"
project_load
BF=$(backlog_file) || exit 1
BL=$(dirname "$0")/backlog.py

BO=()
ba=$(jq -r '.backlog.archive // ""' "$af" 2>/dev/null) || ba=''
if [ -n "$ba" ]; then ba=${ba/#\~/$HOME}; case $ba in /*) ;; *) ba=$REPO/$ba;; esac; BO+=(--archive "$ba"); fi
bs=$(jq -r '.backlog.section // ""' "$af" 2>/dev/null) || bs=''
[ -z "$bs" ] || BO+=(--section "$bs")

case $verb in
  list)
    if [ -n "$JSON" ]; then python3 -I "$BL" list "$BF" --json ${BO[@]+"${BO[@]}"}; else python3 -I "$BL" list "$BF" ${BO[@]+"${BO[@]}"}; fi;;
  add)
    if [ -n "$DETSET" ]; then python3 -I "$BL" add "$BF" "${POS[0]}" "${POS[1]}" "$DETAIL" ${BO[@]+"${BO[@]}"} || exit 1
    else python3 -I "$BL" add "$BF" "${POS[0]}" "${POS[1]}" ${BO[@]+"${BO[@]}"} || exit 1; fi
    audit_log "backlog:add" "$PROJ ${POS[0]}";;
  done)
    [ -n "$EVSET" ] || usage_die "done needs --evidence TEXT: the words that show the item is done (they go into the archive)"
    for i in "${POS[@]}"; do case $i in *,*) usage_die "ID: one id at a time, separated by spaces, not commas (got '$i')";; esac; done
    IDS=$(IFS=,; echo "${POS[*]}")
    SHOWN=${POS[*]}
    plan=$(python3 -I "$BL" plan "$BF" "$IDS" "$EVIDENCE" ${BO[@]+"${BO[@]}"}) || exit 1
    tok=$(python3 -I "$BL" token "$BF" "$IDS" "$EVIDENCE" ${BO[@]+"${BO[@]}"}) || exit 1
    printf '%s\n' "$plan"
    if [ -z "$PLAN_ARG$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi backlog done $SHOWN --evidence \"...\" --plan $tok)"; exit 0; fi
    need_go_plan "$tok" "backlog done"   # the token is needed also when the caller is itself approved: it has not approved this plan
    said=$(python3 -I "$BL" apply "$BF" "$IDS" "$EVIDENCE" ${BO[@]+"${BO[@]}"}) || exit 1
    printf '%s\n' "$said"
    into=${said%%$'\n'*}; into=${into#*: moved to }
    audit_log "backlog:done" "$PROJ $SHOWN moved to ${into% and removed from "$BF"}";;
esac
