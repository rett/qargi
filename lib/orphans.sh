#!/usr/bin/env bash
# The qargi-run.XXXXXX directories that no run of the lead's registry names; it only reads (`qargi local clean --orphans`, `qargi doctor`).
# orphan_scan ROOT DAYS sets ORPH_LIST ("PATH MTIME" each), ORPH_KEPT and ORPH_TOTAL. As a program (ROOT DAYS) it exits 2 when ROOT is no directory,
# and loads lib.sh without its setup, so that `qargi doctor` creates nothing.
type reg_load >/dev/null 2>&1 || DA_NOSETUP=1 . "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

orphan_scan() {
  local oroot=$1 days=$2 nowe cutoff d t e mt age rd rst
  local -A named=()
  nowe=$(date +%s); cutoff=$((nowe - days * 86400))
  reg_load
  for d in ${LRUNS_ORDER[@]+"${LRUNS_ORDER[@]}"}; do
    t=$(reg_get "$d" tmpdir); [ -n "$t" ] || continue
    named[$(readlink -m -- "$t")]=$d
  done
  ORPH_LIST=(); ORPH_KEPT=0; ORPH_TOTAL=0
  for e in "$oroot"/qargi-run.??????; do
    [ -e "$e" ] || [ -L "$e" ] || continue
    ORPH_TOTAL=$((ORPH_TOTAL + 1))
    if [ -L "$e" ] || [ ! -d "$e" ]; then echo "kept $e: not a directory prepare makes (a link or a file)"; ORPH_KEPT=$((ORPH_KEPT + 1)); continue; fi
    mt=$(stat -c %Y -- "$e" 2>/dev/null) || mt=''
    [[ $mt =~ ^[0-9]{1,12}$ ]] || { echo "kept $e: its age cannot be read"; ORPH_KEPT=$((ORPH_KEPT + 1)); continue; }
    age=$(( (nowe - mt) / 86400 ))
    if [ -n "${named[$e]+x}" ]; then
      rd=${named[$e]}; if [ -d "$rd" ]; then rst="its run directory $rd exists"; else rst="the run directory $rd is gone"; fi
      echo "kept $e (${age}d old): named by the registry ($rst)"; ORPH_KEPT=$((ORPH_KEPT + 1)); continue
    fi
    if [ ! -O "$e" ]; then echo "kept $e (${age}d old): not owned by this user"; ORPH_KEPT=$((ORPH_KEPT + 1)); continue; fi
    if [ "$mt" -gt "$cutoff" ] || [ -n "$(find "$e" -xdev -newermt "@$cutoff" -print -quit 2>/dev/null)" ]; then
      echo "kept $e (${age}d old): named by no registry, but it or something in it changed within ${days} day(s)"; ORPH_KEPT=$((ORPH_KEPT + 1)); continue
    fi
    echo "orphan $e (${age}d old, named by no registry)"; ORPH_LIST+=("$e $mt")
  done
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  [ $# = 2 ] && [ -d "$1" ] && [ ! -L "$1" ] || { echo "usage: orphans.sh ROOT DAYS (ROOT a directory, not a link)" >&2; exit 2; }
  orphan_scan "$(readlink -f -- "$1")" "$2"
  echo "total $ORPH_TOTAL orphan ${#ORPH_LIST[@]} kept $ORPH_KEPT"
fi
