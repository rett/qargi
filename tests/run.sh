#!/usr/bin/env bash
# Runs the tests and the linter listed in tests/suite.txt. No API access, no private data.
#
#   bash tests/run.sh [-j N] [--tier fast|all] [--only PATTERN] [--shard i/K] [--shuffle SEED] [--repeat N] [--enforce-budgets] [--keep-going]
#                     [--changed-from REF | --changed-files FILE] [--plan] [--durations FILE] [--save-durations FILE] [--manifest FILE]
#
#   -j N             run N steps at a time (default: the number of CPUs, at most the cgroup CPU quota when there is one;
#                     -j 1 runs the steps one after the other, phase by phase, in the manifest's order)
#   --tier T          fast: the steps marked fast (about a minute); all: every step (default)
#   --only PAT        only the steps whose command matches the extended regular expression PAT
#   --changed-from REF   with --tier fast: also the steps whose `covers` globs match a file changed since REF (git diff REF...HEAD),
#                     and those whose command names a changed file; a step with no `covers` is not added by its globs
#   --changed-files FILE  the same with the changed paths read from FILE, one per line
#   --plan            print the selection (with the shard plan under --shard) and exit without running anything
#   --shard i/K       the i-th of K parts (1 <= i <= K) of the selected steps. The steps are dealt longest first, each to the
#                     least loaded part, by their recorded duration (--durations) or else their budget; the plan of all K parts
#                     is printed, and the inventory check runs in every part
#   --shuffle SEED    run the parallel steps of each phase in a random order, the same for the same SEED (a number, or auto); the seed is
#                     printed in the summary. The serial steps run last in every mode
#   --repeat N        run every selected step N times (to find a test that fails now and then)
#   --enforce-budgets a step that takes more than 1.5x its budget fails (without it the step is only reported)
#   --keep-going      run every phase, also after a failed one (for a run by hand; see the phases below)
#   --durations FILE  read the durations of a former run (lines of `seconds command`) for --shard and for
#                     the order of the steps; without it the order takes those of durations.txt beside the manifest, if it is there (a shard plan never does)
#   --save-durations FILE  write this run's durations in that format
#   --manifest FILE   read FILE instead of tests/suite.txt
#
# The manifest has one step per line, fields separated by `|`: tier (fast|full), mode (par: may run beside others; serial: runs
# alone, after the pool), timeout and time budget in seconds, the command, and optionally the `covers` globs (the files the step
# tests, space separated). A step that takes more than 1.5x its budget is reported (a warning). A budget is the last recorded duration of the step, rounded up by a tenth.
# Every step runs in a session of its own with a fresh HOME and a TMPDIR of its own, no standard input and no open file but its output;
# one that takes longer than its timeout, or leaves a process running, fails. The directories at the top level of the suite's TMPDIR
# are compared before and after every step: one the step removed, or left, is named in its block and in the summary (a warning: with
# TMPDIR unset that place is /tmp, shared with every other process on the host).
# The python3 of the tests reads the compiled form of lib/ from a cache the run makes for itself, outside the checkout (tests/bytecode.py): read-only, checked by
# hash against the source at every import, and a step during which it changed fails.
# The phases: the selected steps run in three phases, one after the other. Phase 1 is the parallel steps budgeted at 30 s or less; phase 2 the
# other parallel steps that cover the change: a `covers` glob of the step matches a changed file, or its command names one. The changed files are
# those of --changed-from or --changed-files when one is given, else the files of the tested tree that differ from its merge base with develop
# (refs/heads/develop, else refs/remotes/origin/develop; `git diff --name-only BASE` and the files git does not track nor ignore). With
# neither ref (or no git repository) phase 2 is empty, as it is when nothing changed, and its steps run in phase 3. Phase 3 is the rest, the
# serial steps last. The phases only order the steps: which steps a run selects is the same with them. A phase that has a failed step still
# runs every one of its steps, and the run stops at the end of that phase: the later phases are not started. It exits 1 and names those phases
# and their steps. A failed inventory counts as a failure of the first phase that has steps (phase 2 when phase 1 is empty), and the stop line
# says so. --keep-going runs on.
# Output: one block per step, printed when it ends (so in completion order, never interleaved), then a summary. The log of a
# failed step is kept in a directory the block names. `FAILED: <command>` marks a failed step and the last line is
# `total: Ns (passed|FAILED)`; the exit status is 1 on any failure, and on a selection of no step (`no step selected`: an --only that
# matches nothing, a shard that holds no step; --plan only prints and is exempt), and 2 on a usage error or a failed `git diff` of --changed-from.
# The skip report: with SUITE_SKIPS naming a file (`qargi` gives each suite command an empty one), the run appends one line per case that did not run,
# `STEP COMMAND<TAB>TEXT`, and a last line `end` after the last step. TEXT is `TEST ID<TAB>REASON` for a skip of unittest (tests/hermetic.py) and, for every
# line of the step's log that holds the word skip in any letter case, that line. A step of a phase the run did not start (a failed phase stopped it) is one
# line (one for each step, also with --repeat), `STEP COMMAND<TAB>not run: phase P was not started (phase F failed)`, before `end`. A run that was cut off, or could not write a line, leaves no `end`. The report
# never changes the result, and no step sees the file: each has one of its own.
set -u
# hermetic: nothing of the caller's cloud binding or qargi setup reaches the tests, and HOME is a fresh directory
# (each test also scrubs itself, see tests/hermetic.sh and tests/hermetic.py)
for _v in $(compgen -e); do case $_v in ANTHROPIC_*|QARGI_*) unset "$_v";; esac; done
# python writes no bytecode into the checkout from the steps: tests/hermetic.py is imported before it can say so itself
# (python3 -I ignores this variable; the python3 of tests/hermetic.sh and tests/hermetic.py adds -B)
export PYTHONDONTWRITEBYTECODE=1
SKIPS=${SUITE_SKIPS:-}; unset SUITE_SKIPS   # the skip report of this run, or empty: a step gets a file of its own (run_one), so a run.sh a test starts never writes here
case $SKIPS in ''|/*) ;; *) SKIPS=$PWD/$SKIPS;; esac
SUITE_TMP=${TMPDIR:-/tmp}   # the caller's temporary directory: WORK is made in it, and its top level is watched (dirset below)
WORK=$(mktemp -d) || exit 1
HOME=$WORK/home; export HOME; mkdir -p "$HOME" "$WORK/out"
KEEP=
PYC=   # the bytecode cache of the run (below), read-only: made writable before it is removed
trap 'for _p in $(jobs -p); do kill "$_p" 2>/dev/null; done; [ ! -d "$WORK/pyc" ] || chmod -R u+rwX "$WORK/pyc"; rm -rf "$WORK"' EXIT
trap 'exit 130' INT TERM
cd "$(dirname "$0")/.." || exit 1

usage_die() {
  echo "tests/run.sh: $*" >&2
  echo "usage: bash tests/run.sh [-j N] [--tier fast|all] [--only PATTERN] [--shard i/K] [--shuffle SEED] [--repeat N] [--enforce-budgets] [--keep-going] [--changed-from REF | --changed-files FILE] [--plan] [--durations FILE] [--save-durations FILE] [--manifest FILE]" >&2
  exit 2
}
need_val() { [ "$2" -ge 2 ] || usage_die "$1 needs a value"; }
# the CPUs the run may use: nproc, at most the quota of the cgroup (quota / period, rounded up) when one is set
cpus=$(nproc 2>/dev/null || echo 1)
if [ -r /sys/fs/cgroup/cpu.max ]; then
  read -r _q _p < /sys/fs/cgroup/cpu.max
  if [[ ${_q:-max} =~ ^[0-9]+$ && ${_p:-} =~ ^[1-9][0-9]*$ ]]; then
    _c=$(((_q + _p - 1) / _p)); [ "$_c" -ge 1 ] || _c=1
    [ "$_c" -ge "$cpus" ] || cpus=$_c
  fi
fi
jobs=$cpus; tier=all; only=; shard=; manifest=tests/suite.txt; shuffle=; repeat=1; enforce=0; durfile=; savefile=; changed_from=; changed_files=; plan_only=0; keep_going=0
while [ $# -gt 0 ]; do
  case $1 in
    -j) need_val "$1" $#; jobs=$2; shift 2;;
    -j[0-9]*) jobs=${1#-j}; shift;;
    --tier) need_val "$1" $#; tier=$2; shift 2;;
    --only) need_val "$1" $#; only=$2; shift 2;;
    --shard) need_val "$1" $#; shard=$2; shift 2;;
    --shuffle) need_val "$1" $#; shuffle=$2; shift 2;;
    --repeat) need_val "$1" $#; repeat=$2; shift 2;;
    --enforce-budgets) enforce=1; shift;;
    --keep-going) keep_going=1; shift;;
    --changed-from) need_val "$1" $#; changed_from=$2; shift 2;;
    --changed-files) need_val "$1" $#; changed_files=$2; shift 2;;
    --plan) plan_only=1; shift;;
    --durations) need_val "$1" $#; durfile=$2; shift 2;;
    --save-durations) need_val "$1" $#; savefile=$2; shift 2;;
    --manifest) need_val "$1" $#; manifest=$2; shift 2;;
    -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0;;
    *) usage_die "unknown argument: $1";;
  esac
done
[[ $jobs =~ ^[1-9][0-9]*$ ]] || usage_die "-j needs a positive number: $jobs"
[[ $repeat =~ ^[1-9][0-9]*$ ]] || usage_die "--repeat needs a positive number: $repeat"
case $tier in fast|all) ;; *) usage_die "--tier is fast or all: $tier";; esac
if [ "$shuffle" = auto ]; then shuffle=$((RANDOM * 32768 + RANDOM)); fi
[ -z "$shuffle" ] || [[ $shuffle =~ ^[0-9]+$ ]] || usage_die "--shuffle needs a number or auto: $shuffle"
shard_i=1; shard_k=1
if [ -n "$shard" ]; then
  [[ $shard =~ ^([1-9][0-9]*)/([1-9][0-9]*)$ ]] || usage_die "--shard needs i/K: $shard"
  shard_i=${BASH_REMATCH[1]}; shard_k=${BASH_REMATCH[2]}
  [ "$shard_i" -le "$shard_k" ] || usage_die "--shard i/K needs 1 <= i <= K: $shard"
fi
[ -f "$manifest" ] || usage_die "no manifest: $manifest"
[ -z "$durfile" ] || [ -f "$durfile" ] || usage_die "no durations file: $durfile"
[ -z "$changed_from" ] || [ -z "$changed_files" ] || usage_die "--changed-from and --changed-files exclude each other"
[ -z "$changed_files" ] || [ -f "$changed_files" ] || usage_die "no file of changed paths: $changed_files"

# ---- the manifest
s_tier=(); s_mode=(); s_tmo=(); s_bud=(); s_cmd=(); s_cov=(); bad=()
trim() { local v=$1; v=${v#"${v%%[![:space:]]*}"}; v=${v%"${v##*[![:space:]]}"}; printf '%s' "$v"; }
n=0
while IFS= read -r line || [ -n "$line" ]; do
  n=$((n + 1))
  case $(trim "$line") in ''|'#'*) continue;; esac
  IFS='|' read -r f_tier f_mode f_tmo f_bud f_cmd f_cov extra <<<"$line"
  f_tier=$(trim "$f_tier"); f_mode=$(trim "$f_mode"); f_tmo=$(trim "$f_tmo"); f_bud=$(trim "$f_bud"); f_cmd=$(trim "$f_cmd"); f_cov=$(trim "${f_cov:-}")
  case $f_tier in fast|full) ;; *) bad+=("$manifest:$n: the tier is fast or full: $f_tier"); continue;; esac
  case $f_mode in par|serial) ;; *) bad+=("$manifest:$n: the mode is par or serial: $f_mode"); continue;; esac
  [[ $f_tmo =~ ^[1-9][0-9]*$ && $f_bud =~ ^[1-9][0-9]*$ ]] || { bad+=("$manifest:$n: the timeout and the budget are positive whole seconds"); continue; }
  [ -n "$f_cmd" ] || { bad+=("$manifest:$n: no command"); continue; }
  [ -z "${extra:-}" ] || { bad+=("$manifest:$n: too many fields (a | in the command?)"); continue; }
  s_tier+=("$f_tier"); s_mode+=("$f_mode"); s_tmo+=("$f_tmo"); s_bud+=("$f_bud"); s_cmd+=("$f_cmd"); s_cov+=("$f_cov")
done < "$manifest"
total_steps=${#s_cmd[@]}

# ---- the inventory: every tests/test_* is listed, every tests/ path a step names exists, no step is listed twice
inventory() {
  local f c w i j listed
  local -a ws   # the words of a command, read without expanding them (the linter's step names globs)
  for f in tests/test_*; do
    [ -f "$f" ] || continue
    listed=0
    for c in "${s_cmd[@]+"${s_cmd[@]}"}"; do read -ra ws <<<"$c"; for w in "${ws[@]}"; do [ "$w" = "$f" ] && listed=1; done; done
    [ "$listed" = 1 ] || bad+=("$f is not listed in $manifest")
  done
  for c in "${s_cmd[@]+"${s_cmd[@]}"}"; do
    case $c in shellcheck\ *) continue;; esac
    read -ra ws <<<"$c"
    for w in "${ws[@]}"; do case $w in tests/*) [ -e "$w" ] || bad+=("$manifest lists $w, which does not exist");; esac; done
  done
  for ((i = 0; i < total_steps; i++)); do for ((j = i + 1; j < total_steps; j++)); do
    [ "${s_cmd[i]}" != "${s_cmd[j]}" ] || bad+=("$manifest lists '${s_cmd[i]}' twice")
  done; done
  return 0
}
inventory

# ---- the weight of a step for ordering and sharding: its recorded duration, else its budget
declare -A rec=()
if [ -n "$durfile" ]; then
  while read -r d c; do [[ $d =~ ^[0-9]+$ ]] && [ -n "$c" ] && rec["$c"]=$d; done < "$durfile"
fi
weight() { local c=${s_cmd[$1]}; echo "${rec[$c]:-${s_bud[$1]}}"; }
# the steps given, longest first, ties in manifest order
by_weight() { local i; for i in "$@"; do printf '%s %s\n' "$((100000 - $(weight "$i")))" "$i"; done | sort -n -k1,1 -k2,2n | awk '{print $2}'; }

# ---- the changed files: a step outside the tier is selected when one of its `covers` globs matches a changed file, or its command
# names one (a changed test runs). Without --changed-from / --changed-files nothing is changed and this selects nothing.
changed=()
load_changed() {
  if [ -n "$changed_from" ]; then
    git rev-parse -q --verify "$changed_from^{commit}" >/dev/null || usage_die "--changed-from: no such revision: $changed_from"
    local diff_out
    diff_out=$(git diff --name-only "$changed_from...HEAD" 2>&1) || { printf 'tests/run.sh: --changed-from: git diff %s...HEAD failed: %s\n' "$changed_from" "$diff_out" >&2; exit 2; }
    [ -z "$diff_out" ] || mapfile -t changed <<<"$diff_out"
  elif [ -n "$changed_files" ]; then
    mapfile -t changed < "$changed_files"
  fi
}
covers_any() {   # covers_any STEP FILE...: 0 when one of the files matches a covers glob of the step or is a word of its command
  local i=$1 f g w
  local -a gs ws
  shift
  [ $# -gt 0 ] || return 1
  read -ra gs <<<"${s_cov[i]}"; read -ra ws <<<"${s_cmd[i]}"
  for f in "$@"; do
    [ -n "$f" ] || continue
    for w in "${ws[@]}"; do [ "$w" = "$f" ] && return 0; done
    for g in "${gs[@]}"; do
      # shellcheck disable=SC2254  # the glob of the manifest is a pattern on purpose
      case $f in $g) return 0;; esac
    done
  done
  return 1
}
changed_covers() { covers_any "$1" "${changed[@]+"${changed[@]}"}"; }   # changed_covers STEP: covers_any of the changed files
load_changed

# ---- the selection
sel=()
for ((i = 0; i < total_steps; i++)); do
  [ "$tier" = all ] || [ "${s_tier[i]}" = fast ] || changed_covers "$i" || continue
  if [ -n "$only" ]; then grep -Eq -- "$only" <<<"${s_cmd[i]}" || continue; fi
  sel+=("$i")
done
plan=
if [ "$shard_k" -gt 1 ]; then
  load=(); cnt=(); for ((i = 0; i < shard_k; i++)); do load+=(0); cnt+=(0); done
  mine=()
  if [ ${#sel[@]} -gt 0 ]; then
    # shellcheck disable=SC2046
    for i in $(by_weight "${sel[@]}"); do
      best=0; for ((j = 1; j < shard_k; j++)); do [ "${load[j]}" -ge "${load[best]}" ] || best=$j; done
      load[best]=$((load[best] + $(weight "$i"))); cnt[best]=$((cnt[best] + 1))
      [ "$best" = $((shard_i - 1)) ] && mine+=("$i")
    done
  fi
  sel=("${mine[@]+"${mine[@]}"}")
  plan="shard plan (planned seconds):"
  for ((i = 0; i < shard_k; i++)); do plan+=" $((i + 1))/$shard_k=${load[i]}s(${cnt[i]} steps)"; done
fi

if [ "$plan_only" = 1 ]; then   # the selection and the plan, nothing run
  [ -z "$plan" ] || echo "$plan"
  for i in "${sel[@]+"${sel[@]}"}"; do printf '%s %s\n' "$(weight "$i")" "${s_cmd[i]}"; done
  [ ${#bad[@]} -eq 0 ] || { printf '%s\n' "${bad[@]}"; exit 1; }
  exit 0
fi

# ---- the phases (see the head of this file): phase_files are the changed files phase 2 is chosen by, phase_from says what they are; with no
# file given and neither develop nor origin/develop to compare with, phase_from is empty and phase 2 has no step
CHEAP=30
phase_files=(); phase_from=
nfiles() { if [ "$1" = 1 ]; then echo "1 file"; else echo "$1 files"; fi; }
if [ -n "$changed_from$changed_files" ]; then
  phase_files=("${changed[@]+"${changed[@]}"}")
  phase_from="the $(nfiles "${#phase_files[@]}") of ${changed_from:+--changed-from $changed_from}${changed_files:+--changed-files}"
else
  for _r in refs/heads/develop refs/remotes/origin/develop; do
    _b=$(git rev-parse -q --verify "$_r^{commit}" 2>/dev/null) && _b=$(git merge-base "$_b" HEAD 2>/dev/null) || continue
    _d=$({ git -c core.quotePath=false diff --name-only "$_b" -- && git -c core.quotePath=false ls-files --others --exclude-standard; } 2>/dev/null) || continue
    [ -z "$_d" ] || mapfile -t phase_files <<<"$_d"
    phase_from="the $(nfiles "${#phase_files[@]}") changed since ${_r#refs/*/} (merge base ${_b:0:12})"
    break
  done
fi
if [ -z "$durfile" ] && [ -f "$(dirname "$manifest")/durations.txt" ]; then   # the order only: the selection, the plan and the phases are decided above and by the budgets
  while read -r d c; do [[ $d =~ ^[0-9]+$ ]] && [ -n "$c" ] && rec["$c"]=$d; done < "$(dirname "$manifest")/durations.txt"
fi
s_phase=()
for i in "${sel[@]+"${sel[@]}"}"; do
  if [ "${s_mode[i]}" = serial ]; then s_phase[i]=3
  elif [ "${s_bud[i]}" -le "$CHEAP" ]; then s_phase[i]=1
  elif covers_any "$i" "${phase_files[@]+"${phase_files[@]}"}"; then s_phase[i]=2
  else s_phase[i]=3; fi
done
# the work list, phase by phase: the parallel steps of the phase (longest first, or shuffled), each repeated, then its serial ones (phase 3 only).
# ph_from[P], ph_ser[P] and ph_to[P] are where the items of phase P, its serial ones and the next phase start in it_step.
it_step=(); it_rep=(); ph_from=(); ph_ser=(); ph_to=(); ph_steps=()
for p in 1 2 3; do
  pool=(); ser=()
  for i in "${sel[@]+"${sel[@]}"}"; do
    [ "${s_phase[i]}" = "$p" ] || continue
    if [ "${s_mode[i]}" = serial ]; then ser+=("$i"); else pool+=("$i"); fi
  done
  ph_steps[p]=$((${#pool[@]} + ${#ser[@]}))
  if [ "$jobs" -gt 1 ] && [ ${#pool[@]} -gt 0 ]; then
    # shellcheck disable=SC2207
    pool=($(by_weight "${pool[@]}"))
  fi
  ps=(); pr=()
  for ((r = 1; r <= repeat; r++)); do for i in "${pool[@]+"${pool[@]}"}"; do ps+=("$i"); pr+=("$r"); done; done
  if [ -n "$shuffle" ] && [ ${#ps[@]} -gt 0 ]; then
    order=$(for ((k = 0; k < ${#ps[@]}; k++)); do echo "$k"; done | awk -v seed="$shuffle" 'BEGIN { srand(seed) } { printf "%.12f %s\n", rand(), $0 }' | sort -n -k1,1 | awk '{print $2}')
    ns=(); nr=()
    for k in $order; do ns+=("${ps[k]}"); nr+=("${pr[k]}"); done
    ps=("${ns[@]}"); pr=("${nr[@]}")
  fi
  ph_from[p]=${#it_step[@]}
  it_step+=("${ps[@]+"${ps[@]}"}"); it_rep+=("${pr[@]+"${pr[@]}"}")
  ph_ser[p]=${#it_step[@]}
  for ((r = 1; r <= repeat; r++)); do for i in "${ser[@]+"${ser[@]}"}"; do it_step+=("$i"); it_rep+=("$r"); done; done
  ph_to[p]=${#it_step[@]}
done
# the phases hold the selection, each step once: a work list that does not is the runner's fault, and the run fails on it
if [ "$((ph_steps[1] + ph_steps[2] + ph_steps[3]))" != "${#sel[@]}" ] || [ "${#it_step[@]}" != "$((${#sel[@]} * repeat))" ]; then
  echo "tests/run.sh: the phases hold ${#it_step[@]} items for ${#sel[@]} selected steps: a fault of the runner" >&2; exit 2
fi
nsteps() { if [ "$1" = 1 ]; then echo "1 ${2:+$2 }step"; else echo "$1 ${2:+$2 }steps"; fi; }   # nsteps N [WORD]: "1 step", "2 parallel steps"
phase_text() {   # phase_text P: what phase P runs
  case $1 in
    1) echo "$(nsteps "${ph_steps[1]}" parallel) budgeted at ${CHEAP} s or less";;
    2) if [ -n "$phase_from" ]; then echo "$(nsteps "${ph_steps[2]}" other) that cover$([ "${ph_steps[2]}" != 1 ] || echo s) $phase_from"
       else echo "none: no develop or origin/develop to compare the tree with, so the steps that cover the change run in phase 3"; fi;;
    3) echo "$(nsteps "${ph_steps[3]}" other), the serial ones last";;
  esac
}

# ---- the bytecode cache of the run: the compiled lib/ and the modules of python it uses (tests/bytecode.py), so that a python3 a test starts does not
# compile them again. Every file is checked by hash against its source at each import, so an edited source is never run from an old file. That says
# nothing of the code in the file, so nothing may change in the cache once it is made: it is outside the checkout, made fresh by every run and read-only,
# and its state (pyc_state: each entry's mode, inode, size and time of last change, which no program can set back) is compared before and after every step. A
# step during which it changed fails, whatever it said, and the steps that start later run without the cache. A cache that cannot be made is said and
# left out: the steps are then slower, nothing else.
pyc_state() { find "$WORK/pyc" -printf '%P|%y|%m|%i|%s|%C@\n' 2>&1 | LC_ALL=C sort | cksum; }
make_pyc() {
  local i need=0
  [ -f tests/bytecode.py ] && [ -d lib ] || return 0   # a runner copied beside other tests has none
  for i in "${it_step[@]+"${it_step[@]}"}"; do case ${s_cmd[i]} in shellcheck\ *) ;; *) need=1;; esac; done
  [ "$need" = 1 ] || return 0
  if python3 -I -B tests/bytecode.py "$PWD" "$WORK/pyc" "$jobs" >"$WORK/out/pyc.log" 2>&1; then
    PYC=$WORK/pyc; PYC_STATE=$(pyc_state)
  else
    echo "tests/run.sh: no bytecode cache, the steps are slower: $(tail -n 1 "$WORK/out/pyc.log")"
  fi
}

# ---- one step. It runs in a session of its own (so a timeout, or the end of the step, reaches every process it started), with
# no standard input and no open file but its output. Its output goes to $WORK/out/K.log, its seconds to K.sec, its process group
# to K.pgid, the processes left over to K.left and its status to K.rc (written last).
step_exec() {   # step_exec PGIDFILE TIMEOUT COMMAND...
  local pf=$1 t=$2 f n
  shift 2
  echo $$ > "$pf"
  # no redirection on the loop itself: bash keeps the original standard error on a high descriptor while the loop runs, and this loop closes it
  for f in /proc/self/fd/*; do n=${f##*/}; if [ "$n" -gt 2 ] 2>/dev/null; then eval "exec $n>&-"; fi; done
  exec timeout -k 5 "$t" "$@"
}
# the linter, in batches of twenty files through xargs, $SC_JOBS at a time, one log per batch: the output of a failed batch is
# printed whole, after all have ended. The step's options go to every batch as they are written; each operand is expanded here, and one that
# names no file (a glob that matches nothing, or a name that is not there) fails the step before anything is linted: the shell would pass
# the word itself on.
# sc_parse STEP -> SC_OPTS (the options of a shellcheck step, `--` among them, an option's value beside it) and SC_FILES (its operands, each
# expanded as the shell expands it); 1, said on standard output, when an operand names no file or the step has none.
sc_parse() {
  local -a words names; local w i=1 end=0
  SC_OPTS=() SC_FILES=()
  read -ra words <<<"$1"
  [ "${words[0]:-}" = shellcheck ] || { echo "shellcheck: not a shellcheck step: $1"; return 1; }
  while [ "$i" -lt "${#words[@]}" ]; do
    w=${words[i]}; i=$((i + 1))
    if [ "$end" = 0 ]; then
      case $w in
        --) SC_OPTS+=("$w"); end=1; continue;;
        -[eifoPsSW]|--include|--exclude|--format|--rcfile|--enable|--source-path|--shell|--severity|--wiki-link-count)
          SC_OPTS+=("$w" "${words[i]:-}"); i=$((i + 1)); continue;;
        -?*) SC_OPTS+=("$w"); continue;;
      esac
    fi
    shopt -s nullglob
    # shellcheck disable=SC2206
    names=($w)
    shopt -u nullglob
    # a glob expands to names that are there; a name without a glob character stays as it is, there or not
    { [ "${#names[@]}" -gt 0 ] && [ -e "${names[0]}" ]; } || { echo "shellcheck: $w names no file (in the step: $1)"; return 1; }
    SC_FILES+=("${names[@]}")
  done
  [ "${#SC_FILES[@]}" -gt 0 ] || { echo "shellcheck: the step names no file: $1"; return 1; }
}
run_shellcheck() {
  local rc f any=0
  sc_parse "$1" || return 1
  mkdir -p "$SC_DIR"
  printf '%s\0' "${SC_FILES[@]}" | xargs -0 -n 20 -P "$SC_JOBS" sh -c 'shellcheck "$@" > "$0/$$.log" 2>&1 || { echo failed >> "$0/$$.failed"; exit 1; }' "$SC_DIR" "${SC_OPTS[@]}"
  rc=$?
  for f in "$SC_DIR"/*.failed; do [ -e "$f" ] || continue; any=1; cat "${f%.failed}.log"; done
  [ "$rc" -eq 0 ] && [ "$any" -eq 0 ] && return 0
  echo "shellcheck: a batch failed (xargs exit status $rc)"
  return 1
}
# ---- the shared place a step could touch: the top level of the suite's TMPDIR. Every step's own directory is under WORK, so what is there is
# the caller's and the steps' neighbours, and nothing of the suite makes or removes one there while the steps run. The set of directories
# there is taken before and after each step: one that is gone was removed by the step, one that is new was left by it. Both are named in the
# step's block and in the summary, as a warning: with TMPDIR unset the place is /tmp, shared with every process on the host, and a change can
# be another's. (/dev/shm is not watched: on a host that dispatches work, the temporary directories of other runs come and go there during a
# step, and every step running at that moment would be blamed.) The runner's own directory of kept logs is left out of the set.
dirset() {   # the directories at the top level of the suite's TMPDIR, one path per line, sorted
  find "$SUITE_TMP" -mindepth 1 -maxdepth 1 -type d ! -name 'qargi-suite-logs.*' 2>/dev/null | LC_ALL=C sort
}
dirs_changed() {   # dirs_changed BEFORE AFTER -> a line "removed PATH" per directory gone, then "left PATH" per new one; nothing when the sets are the same
  LC_ALL=C comm -23 "$1" "$2" | sed 's/^/removed /'
  LC_ALL=C comm -13 "$1" "$2" | sed 's/^/left /'
}
run_one() {
  local k=$1 i=${it_step[$1]} h=$WORK/home-$1 t=$WORK/tmp-$1 r pg left pyc=$PYC
  local -a words
  mkdir -p "$h" "$t"
  case ${s_cmd[i]} in
    shellcheck\ *) words=(bash -c "$(declare -f sc_parse run_shellcheck); run_shellcheck \"\$1\"" _ "${s_cmd[i]}");;   # a step that runs shellcheck, whatever its options
    *) read -ra words <<<"${s_cmd[i]}";;
  esac
  [ -z "$pyc" ] || [ "$(pyc_state)" = "$PYC_STATE" ] || pyc=
  dirset > "$WORK/out/$k.dirs0"
  : > "$WORK/out/$k.skips"
  local s=$SECONDS
  SUITE_SKIPS=${SKIPS:+$WORK/out/$k.skips} QARGI_TEST_PYC=$pyc HOME=$h TMPDIR=$t SC_JOBS=$jobs SC_DIR=$WORK/sc-$k setsid -w bash -c "$(declare -f step_exec); step_exec \"\$@\"" _ "$WORK/out/$k.pgid" "${s_tmo[i]}" "${words[@]}" \
    </dev/null >"$WORK/out/$k.log" 2>&1
  r=$?
  echo $((SECONDS - s)) > "$WORK/out/$k.sec"
  pg=$(cat "$WORK/out/$k.pgid" 2>/dev/null)
  if [ -n "$pg" ] && kill -0 -- "-$pg" 2>/dev/null; then
    sleep 0.3
    if kill -0 -- "-$pg" 2>/dev/null; then
      left=$(pgrep -a -g "$pg" 2>/dev/null)
      printf '%s\n' "${left:-process group $pg is still running}" > "$WORK/out/$k.left"
      kill -KILL -- "-$pg" 2>/dev/null
    fi
  fi
  [ -z "$pyc" ] || [ "$(pyc_state)" = "$PYC_STATE" ] || echo changed > "$WORK/out/$k.pyc"
  dirset > "$WORK/out/$k.dirs1"
  dirs_changed "$WORK/out/$k.dirs0" "$WORK/out/$k.dirs1" > "$WORK/out/$k.dirs"
  rm -rf "$h" "$t" "$WORK/sc-$k"
  echo $r > "$WORK/out/$k.rc"
}

rc=0; inv_failed=0; failed=(); slow=(); dirs=(); times=(); done_cmd=(); done_sec=()
keep_log() {   # keep_log K: copies the log of a failed step where it stays after the run, and prints where
  cp "$WORK/out/$1.log" "$KEEP/$1-$(tr -c 'A-Za-z0-9._' '_' <<<"${s_cmd[${it_step[$1]}]}" | cut -c1-80).log"
  ls -d "$KEEP/$1-"*
}
# merge_skips K: the skips of a finished step go to the report of the run: the step's own report (unittest's skips), then the lines of its log that hold the
# word skip. The count unittest prints, `OK (skipped=N)`, is left out when the N cases are in the step's own report: it names no case, and a host that
# skips fewer cases would print a line that no other run has. The counts of the conformance runners (SKIP_COUNTS), which print a line of its own for every
# case they skip, stay out for the same reason, and so does the name of the run's own directory, new in every run: a path below it is written as TMP. Control
# characters are dropped, so that a line stays one line.
# SKIP_COUNTS: `# 25 ok, 1 skipped, 0 not ok` and `# sandbox skips (1): Z01` (tests/conformance/check-record/run.sh), `conformance: codex: 5 ok, 0 FAIL, 2 skip` (lib/conformance/run.sh)
SKIP_COUNTS='# [0-9]+ ok, [0-9]+ skipped, [0-9]+ not ok|# sandbox skips \([0-9]+\):( [A-Z][0-9]+)+|conformance: [a-z0-9-]+: [0-9]+ ok, [0-9]+ FAIL, [0-9]+ skip'
skips_cut=0
merge_skips() {
  [ -n "$SKIPS" ] || return 0
  local own=$WORK/out/$1.skips n
  n=$(wc -l < "$own") && {
    cat "$own"
    LC_ALL=C grep -ai skip "$WORK/out/$1.log" | LC_ALL=C grep -avxE "(OK|FAILED) \((.*, )?skipped=$n(, .*)?\)|$SKIP_COUNTS"
  } | LC_ALL=C tr -d '\000-\010\013-\037\177' | STEP=${s_cmd[${it_step[$1]}]} DIR=$WORK awk '{
    line = ""
    while ((at = index($0, ENVIRON["DIR"])) > 0) {
      line = line substr($0, 1, at - 1) "TMP"; $0 = substr($0, at + length(ENVIRON["DIR"])); sub(/^[^][:space:]"\047(),:;]*/, "")
    }
    print ENVIRON["STEP"] "\t" line $0 }' >> "$SKIPS" || skips_cut=1
}
# excerpt LOG: what the block of a failed step shows of its log, in the log's order, `--` where lines are left out: the first 60 lines that name a failure,
# with the 6 after each of the first 15, the first 10 other lines that speak of an error with the 6 after each, and the last 20. A line is cut at 1500 characters.
excerpt() {
  LC_ALL=C awk '
    function keep(n, more,  i) { for (i = n; i <= n + more; i++) show[i] = 1 }
    { line[NR] = length($0) > 1500 ? substr($0, 1, 1500) " [cut]" : $0 }
    /^[[:space:]]*(not ok|FAIL|ERROR:)/ { if (++named <= 60) keep(NR, named <= 15 ? 6 : 0); next }
    /Error|error:/ { if (++errors <= 10) keep(NR, 6) }
    END {
      keep(NR > 20 ? NR - 19 : 1, 19)
      for (i = 1; i <= NR; i++) if (i in show) { if (last && i > last + 1) print "--"; print line[i]; last = i }
      if (named > 60) print "(" named - 60 " more lines name a failure: see the log)"
    }' "$1"
}
report() {   # the block of one finished step, printed in one piece
  local k=$1 i=${it_step[$1]} r sec text label over=0 fail=0
  r=$(cat "$WORK/out/$k.rc"); sec=$(cat "$WORK/out/$k.sec"); label="== ${s_cmd[i]}"
  [ "$repeat" -le 1 ] || label+=" (run ${it_rep[k]} of $repeat)"
  text=$label
  [ $((2 * sec)) -le $((3 * s_bud[i])) ] || over=1
  { [ "$r" != 0 ] || [ -e "$WORK/out/$k.left" ] || [ -e "$WORK/out/$k.pyc" ] || { [ "$over" = 1 ] && [ "$enforce" = 1 ]; }; } && fail=1
  if [ "$fail" = 0 ]; then
    text+=$'\n'$(tail -3 "$WORK/out/$k.log")
  else
    text+=$'\n'$(excerpt "$WORK/out/$k.log")
    text+=$'\n'"exit status $r, $(wc -c <"$WORK/out/$k.log") bytes of output"
    if [ "$r" = 124 ] || [ "$r" = 137 ]; then text+=$'\n'"TIMEOUT: ${s_cmd[i]} was stopped after ${s_tmo[i]}s"; fi
    if [ -e "$WORK/out/$k.left" ]; then text+=$'\n'"LEFT RUNNING after ${s_cmd[i]} (killed):"$'\n'"$(cat "$WORK/out/$k.left")"; fi
    if [ -e "$WORK/out/$k.pyc" ]; then text+=$'\n'"BYTECODE CACHE CHANGED while ${s_cmd[i]} ran (by it or by a step beside it): what it ran may not be the source, so its result does not count"; fi
    if [ "$r" = 0 ] && [ ! -e "$WORK/out/$k.left" ] && [ ! -e "$WORK/out/$k.pyc" ]; then text+=$'\n'"OVER BUDGET: ${sec}s, budget ${s_bud[i]}s (--enforce-budgets)"; fi
    [ -n "$KEEP" ] || KEEP=$(mktemp -d "${TMPDIR:-/tmp}/qargi-suite-logs.XXXXXX")
    text+=$'\n'"log: $(keep_log "$k")"
    text+=$'\n'"FAILED: ${s_cmd[i]}"; rc=1; failed+=("${s_cmd[i]}")
  fi
  text+=$'\n'"   (${sec}s)"
  if [ "$over" = 1 ]; then
    text+=$'\n'"   WARN over budget: ${sec}s, budget ${s_bud[i]}s"; slow+=("${sec}s (budget ${s_bud[i]}s) ${s_cmd[i]}")
  fi
  if [ -s "$WORK/out/$k.dirs" ]; then
    text+=$'\n'"   WARN directories outside its own changed: $(paste -sd, "$WORK/out/$k.dirs" | sed 's/,/, /g')"
    dirs+=("${s_cmd[i]}: $(paste -sd, "$WORK/out/$k.dirs" | sed 's/,/, /g')")
  fi
  times+=("$sec ${s_cmd[i]}"); done_cmd+=("${s_cmd[i]}"); done_sec+=("$sec")
  merge_skips "$k"
  printf '%s\n' "$text"
}

t0=$SECONDS
[ -z "$plan" ] || echo "$plan"
if [ ${#bad[@]} -gt 0 ]; then
  echo "== inventory ($manifest, tests/test_*)"
  printf '%s\n' "${bad[@]}"
  echo "FAILED: inventory"; rc=1; failed+=("inventory"); inv_failed=1
fi
if [ ${#sel[@]} -eq 0 ]; then   # a run that checked nothing is no pass (--plan, which only prints, is exempt)
  echo "tests/run.sh: no step selected (tier $tier, only ${only:-none}, shard ${shard:-none}): nothing was checked"
  echo "FAILED: no step selected"; rc=1; failed+=("no step selected")
fi

make_pyc
running=()
reap() {   # prints the finished steps not printed yet
  local x
  for x in "${!running[@]}"; do
    if [ -e "$WORK/out/${running[x]}.rc" ]; then report "${running[x]}"; unset "running[$x]"; fi
  done
  running=("${running[@]+"${running[@]}"}")
}
[ ${#sel[@]} -eq 0 ] || echo "phases: 1 $(phase_text 1); 2 $(phase_text 2); 3 $(phase_text 3)"
stopped=0; notrun=(); first=0   # first: the first phase that has steps, which a failed inventory counts in
for p in 1 2 3; do
  [ "${ph_from[p]}" -lt "${ph_to[p]}" ] || continue
  [ "$first" != 0 ] || first=$p
  if [ "$stopped" != 0 ]; then notrun+=("phase $p ($(nsteps "${ph_steps[p]}"))"); continue; fi
  echo "-- phase $p of 3: $(phase_text "$p")"
  for ((k = ph_from[p]; k < ph_ser[p]; k++)); do
    while [ ${#running[@]} -ge "$jobs" ]; do wait -n 2>/dev/null; reap; done
    run_one "$k" & running+=("$k")
  done
  while [ ${#running[@]} -gt 0 ]; do wait -n 2>/dev/null; reap; done
  wait
  # the steps that run alone (the linter, which uses every CPU itself)
  for ((k = ph_ser[p]; k < ph_to[p]; k++)); do run_one "$k"; report "$k"; done
  [ "$rc" = 0 ] || [ "$keep_going" = 1 ] || stopped=$p
done
if [ ${#notrun[@]} -gt 0 ]; then
  why=; [ "$inv_failed" = 0 ] || [ "$stopped" != "$first" ] || why=" (the failed inventory counts in it, the first phase that has steps)"
  echo "-- phase $stopped failed$why, so the run stops: not run $(printf '%s, ' "${notrun[@]}" | sed 's/, $//'); --keep-going runs every phase"
  if [ -n "$SKIPS" ]; then   # a step that was not started is a line of the report
    for ((k = ph_to[stopped]; k < ${#it_step[@]}; k++)); do
      [ "${it_rep[k]}" = 1 ] || continue   # one line for each step: with --repeat N a step has N items
      for p in 1 2 3; do [ "$k" -ge "${ph_from[p]}" ] && [ "$k" -lt "${ph_to[p]}" ] && break; done
      printf '%s\tnot run: phase %s was not started (phase %s failed)\n' "${s_cmd[${it_step[k]}]}" "$p" "$stopped"
    done >> "$SKIPS" || skips_cut=1
  fi
fi
if [ -n "$SKIPS" ]; then   # the last line says that the report is whole
  { [ "$skips_cut" = 0 ] && echo end >> "$SKIPS"; } || echo "tests/run.sh: the skip report $SKIPS could not be written: it has no last line 'end'" >&2
fi

# ---- the summary
read -r l1 l5 l15 _ < /proc/loadavg 2>/dev/null || { l1='?'; l5='?'; l15='?'; }
echo "== summary: ${#sel[@]} of $total_steps steps$([ ${#changed[@]} -eq 0 ] || echo ", ${#changed[@]} changed files"); -j $jobs (nproc $(nproc 2>/dev/null || echo ?), load $l1 $l5 $l15), tier $tier, only ${only:-none}, shard ${shard:-none}, shuffle seed ${shuffle:-none}, repeat $repeat"
if [ ${#failed[@]} -gt 0 ]; then echo "failed steps (${#failed[@]}):"; printf '  %s\n' "${failed[@]}"; else echo "failed steps: none"; fi
[ ${#notrun[@]} -eq 0 ] || echo "not run, after phase $stopped failed: $(printf '%s, ' "${notrun[@]}" | sed 's/, $//')"
if [ ${#times[@]} -gt 0 ]; then
  echo "slowest:"
  printf '%s\n' "${times[@]}" | sort -rn -k1,1 | head -10 | awk '{t = $1; $1 = ""; printf "  %5ss %s\n", t, substr($0, 2)}'
fi
if [ ${#slow[@]} -gt 0 ]; then echo "over 1.5x their budget$([ "$enforce" = 1 ] || echo ' (warning)'):"; printf '  %s\n' "${slow[@]}"; fi
if [ ${#dirs[@]} -gt 0 ]; then echo "directories outside a step's own changed (warning; the top level of $SUITE_TMP):"; printf '  %s\n' "${dirs[@]}"; fi
[ -z "$KEEP" ] || echo "logs of the failed steps: $KEEP"
if [ "$shard_k" -gt 1 ]; then   # planned against actual for this part (the seconds of its steps added up)
  actual=0; for sec in "${done_sec[@]+"${done_sec[@]}"}"; do actual=$((actual + sec)); done
  echo "shard $shard_i/$shard_k: planned ${load[shard_i - 1]}s, the steps took ${actual}s together"
fi
if [ -n "$savefile" ]; then
  for ((k = 0; k < ${#done_cmd[@]}; k++)); do echo "${done_sec[k]} ${done_cmd[k]}"; done > "$savefile"
fi
echo "total: $((SECONDS - t0))s ($([ $rc = 0 ] && echo passed || echo FAILED))"
exit $rc
