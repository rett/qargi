#!/usr/bin/env bash
# Shared helpers for the qargi skill. Registry and tracker live outside
# the repository, under ~/.qargi/config and ~/.qargi/state.
set -u

# Where the data lives (lib/paths.py does the same for the Python scripts; keep the two in step; its docstring has the
# whole story): QARGI_CONF and QARGI_STATE name a directory (tests do), else QARGI_HOME/config and QARGI_HOME/state,
# else ~/.qargi/config and ~/.qargi/state. XDG_CONFIG_HOME and XDG_STATE_HOME are not used for qargi's data (the ant
# CLI keeps its login in the former).
# A dev run (a checkout other than the one install.sh recorded in the live <config>/install.json, with nothing named)
# keeps its data in <tool root>/.qargi instead, so a branch checkout never touches live data.
QARGI_TOOL=$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")
DA_ROOT=${QARGI_HOME:-$HOME/.qargi}
if [ -z "${QARGI_CONF:-}${QARGI_STATE:-}${QARGI_HOME:-}" ] && [ -f "$HOME/.qargi/config/install.json" ]; then
  _rec=$(jq -r '.tool_root // empty' "$HOME/.qargi/config/install.json" 2>/dev/null) || _rec=''
  if [ -n "$_rec" ] && [ "$(readlink -f "$_rec")" != "$QARGI_TOOL" ]; then DA_ROOT=$QARGI_TOOL/.qargi; fi
fi
DA_CONF=${QARGI_CONF:-$DA_ROOT/config}
DA_STATE=${QARGI_STATE:-$DA_ROOT/state}
REG=$DA_CONF/instances.json
TRK=$DA_STATE/sessions.json
MEMBERS_FILE=$DA_CONF/agents.json   # the members you named (qargi agent add): {"schema": 2, "projects": {PROJECT: {NAME: {roles, file, model, effort, ...}}}}
export BETA=managed-agents-2026-04-01

# pymod MODULE ARGS...: runs lib/MODULE.py's main() with ARGS, as `python3 -I lib/MODULE.py ARGS` does, and answers with its exit status. The module is
# imported, not run as a script: python compiles a script on every run and caches only what it imports (the __pycache__ next to the source, which
# install.sh --user and qargi upgrade fill), so the large modules start faster (the lifecycle, attempts, starts at every step of a run);
# bin/qargi holds the same text (tests/test_startup.py checks that they agree). sys.argv is what the script had (argv[0] the module's path); gates.main
# takes the whole argv, the others take it without the name.
PYMOD_SRC='import sys; sys.path.insert(0, sys.argv.pop(1)); m = __import__(sys.argv.pop(1)); sys.argv[0] = m.__file__; sys.exit(m.main(sys.argv if m.__name__ == "gates" else sys.argv[1:]))'
pymod() { python3 -I -c "$PYMOD_SRC" "$QARGI_TOOL/lib" "$@"; }

# The first load makes the directories (mode 700) and the three files (mode 600). It writes only what is missing or wrong, so a load that finds
# everything in place changes nothing and runs on a read-only file system without a diagnostic (a chmod is a write there even when it would
# change nothing): a missing directory is made, a directory that group or others may use, or whose mode cannot be read, is set to 700 (one with
# fewer rights for its owner, made read-only on purpose, is left so; a link to a directory counts as the directory it points to), a missing file is
# made, an existing file is left as it is. A write that is needed and fails says so.
# DA_NOSETUP, set in the environment of a read-only caller (qargi doctor and the scripts it runs), skips all of it: nothing is created or changed,
# and a file that is not there stays not there.
if [ -z "${DA_NOSETUP:-}" ]; then
  _da_dirs=("$DA_CONF" "$DA_STATE")
  [ -n "${QARGI_CONF:-}${QARGI_STATE:-}" ] || _da_dirs+=("$DA_ROOT")
  for _d in "${_da_dirs[@]}"; do
    [ -d "$_d" ] || mkdir -p "$_d" || continue
    _m=$(stat -L -c %a -- "$_d") || _m=777  # -L: the mode of what a link points to; an unknown mode gets the chmod (and a failing chmod says so)
    if (( 8#$_m & 8#077 )) && ! _why=$(chmod 700 "$_d" 2>&1) && [[ " ${DA_MODE_SAID:-} " != *" $_d "* ]]; then
      echo "qargi: note: $_d has the mode $_m, open to other users of this host, and it could not be changed to 700 (${_why##*: })" >&2
      export DA_MODE_SAID="${DA_MODE_SAID:-} $_d"   # once for a command, whatever scripts it runs
    fi
  done
  # whole or not at all: a file cut short on a full disk would be taken for one that is there
  _da_make() { # FILE TEXT
    [ ! -f "$1" ] || return 0
    _why=$( { ( umask 077; printf '%s\n' "$2" > "$1.new.$$" ) && mv -n -- "$1.new.$$" "$1"; } 2>&1 ) || [ -f "$1" ] || echo "qargi: $1: ${_why##*: }; the file is missing and could not be made" >&2
    [ ! -e "$1.new.$$" ] || rm -f -- "$1.new.$$"
  }
  _da_make "$REG" '{}'; _da_make "$TRK" '{}'; _da_make "$MEMBERS_FILE" '{"schema":2,"projects":{}}'
  unset -f _da_make; unset _da_dirs _d _m _why
fi
members_shape_say() { # what to do about an agents.json that members_shape_ok refuses
  if [ -e "$MEMBERS_FILE" ]; then echo "qargi: agents.json is not in the current shape: move it aside and add the members again (qargi agent add NAME --project P)" >&2
  else echo "qargi: $MEMBERS_FILE is missing, so the members are not known: qargi makes it once it can write to $DA_CONF" >&2; fi
}
members_shape_ok() { # -> 0 when agents.json is in the current shape: {} or {"schema": 2, "projects": {P: {NAME: record}}} (qargi agent and qargi upgrade ask)
  jq -e 'type == "object" and (length == 0 or (.schema == 2 and ((keys - ["schema", "projects"]) | length) == 0 and (.projects | type) == "object"
    and (.projects | all(.[]; type == "object" and all(.[]; type == "object")))))' "$MEMBERS_FILE" >/dev/null 2>&1
}

# Naming convention (see docs/flow/README.md): <project>-<component>[-<role>]. Project and role
# are single lower-case tokens (no dashes) so a name parses unambiguously; the
# role comes from a fixed list. The environment and the memory stores belong to the
# project: <project>-environment, <project>-memory, <project>-reference; the agent
# and the deployment belong to a role: <project>-<role>, <project>-deployment-<role>.
# An instance is <project>-<role>; a session is named <instance>-<task-slug>.
# A role is a directory with role.json (its class, write or read-only, and a description) and ROLE.md (its instructions).
# Four ship with qargi (build, write, review, test; <tool>/roles); you add your own under <config>/roles. Role names are one
# lower-case token, unique across both places, and never "lead", "worker" or "reviewer" (the last two are the cloud bases).
ROLE_BUILTIN="build review write test"
role_dir() { # name -> the directory of the role, or fails (a base name is never a role, whatever directory carries it)
  local d
  ! is_base "$1" || return 1
  for d in "$QARGI_TOOL/roles/$1" "$DA_CONF/roles/$1"; do
    if [ -f "$d/role.json" ] && [ -f "$d/ROLE.md" ]; then echo "$d"; return 0; fi
  done
  return 1
}
role_names() { # the built-in roles, then yours in name order
  local r d
  for r in $ROLE_BUILTIN; do echo "$r"; done
  for d in "$DA_CONF"/roles/*/; do
    r=$(basename "$d")
    case " $ROLE_BUILTIN " in *" $r "*) continue;; esac
    if [ -f "$d/role.json" ] && [ -f "$d/ROLE.md" ] && printf '%s' "$r" | grep -Eq '^[a-z][a-z0-9]{0,23}$' && [ "$r" != lead ] && ! is_base "$r"; then echo "$r"; fi
  done
}
role_class() { # name -> write | read-only (lead: coordinator)
  [ "$1" != lead ] || { echo coordinator; return 0; }
  local d; d=$(role_dir "$1") || return 1
  jq -r '.class // "write"' "$d/role.json"
}
# The two cloud bases are instance names too: worker (write) and reviewer (read-only), from the bases of model-defaults.json.
_QARGI_DEFAULTS=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/model-defaults.json
base_class() { # name -> the class of a base (worker, reviewer), or fails when the name is not a base
  [ -f "$_QARGI_DEFAULTS" ] || return 1
  jq -er --arg n "$1" '.bases[$n].class // empty' "$_QARGI_DEFAULTS" 2>/dev/null
}
is_base() { base_class "$1" >/dev/null; }
instance_class() { # name -> write | read-only | coordinator; never fails, and a name or a class it does not know is read-only
  local c
  [ "$1" != lead ] || { echo coordinator; return 0; }
  if is_base "$1"; then c=$(base_class "$1"); else c=$(role_class "$1" 2>/dev/null) || c=''; fi
  case $c in write|read-only) echo "$c";; *) echo read-only;; esac
}
class_abilities() { # BASE [PROJECT_JSON] -> a JSON array: the abilities of a base, and those of the project's own profiles that use it
  local f=${2:-}; [ -f "$f" ] && jq -e . "$f" >/dev/null 2>&1 || f=''
  jq -nc --arg b "$1" --slurpfile d "$_QARGI_DEFAULTS" --argjson p "$([ -n "$f" ] && cat "$f" || echo '{}')" \
    '(($d[0].bases[$b].abilities // []) + [($p.profiles // {})[] | select(.base == $b) | (.abilities // [])[]]) | unique' 2>/dev/null || echo '[]'
}
# run_class RUN -> the class of a local run: write or read-only. The lead's registry says (prepare records it: the run directory is a member's to
# write, and a class file there would let a write run pass for a read-only one). An absent or invalid class is refused. Nothing in the run directory is read.
run_class() {
  local c
  reg_has "$1" || reg_load
  reg_has "$1" || { echo "qargi: $1 is not in the lead's registry; nothing was done" >&2; return 1; }
  # Validate the JSON value before decoding: shell substitution strips LF and NUL.
  c=$(reg_json "$1" '.class | select(. == "write" or . == "read-only")') || return 1
  case $c in '"write"') echo write; return 0;; '"read-only"') echo read-only; return 0;; esac
  echo "qargi: the lead's registry has no valid class for $1 (expected write or read-only); nothing was done" >&2
  return 1
}
# actor_label -> sets ACTOR (this session's coordinator label, QARGI_ACTOR) and ACTOR_FEATURE (the feature the label names), both empty without a label.
# Unset or empty is no label and starts nothing. A value that is set and not of the form <lead-id>:coord:<feature>:<n> is exit 2 with the form on stderr (lib/help.py
# actor-parse decides, the one reader of the form); bin/qargi refuses such a value before any verb, so this only guards a script that runs on its own. The label is
# attribution: nothing here compares it as an identity (QARGI_LEAD stays the lead's).
# shellcheck disable=SC2034  # ACTOR and ACTOR_FEATURE are read by the scripts that source this file (local.sh)
actor_label() {
  ACTOR='' ACTOR_FEATURE=''
  [ -n "${QARGI_ACTOR:-}" ] || return 0
  ACTOR_FEATURE=$(pymod help actor-parse "$QARGI_ACTOR") || { ACTOR_FEATURE=''; return 2; }
  ACTOR=$QARGI_ACTOR
}
# actor_check KIND WHERE VALUE -> the narrowing of a coordinator label at the point of use: a script asks it once it has resolved what it acts on (the run, the
# feature, the base of a run to prepare), so what is checked is what the script acts on, with no second parse of the command line (the gate in bin/qargi, lib/help.py
# actor_gate, is the first line and an early refusal of the same; this is the authoritative one). No label (QARGI_ACTOR unset or empty): returns 0 at once, with no
# process. Under one it asks `help.py actor-check` (KIND: feature, prepare-base, run-base, run-unknown, run-word; WHERE is the verb as a refusal says it): 0 to go on,
# 2 with the refusal ("refused under the coordinator label ...; nothing was changed"). The caller exits on a non-zero return: actor_check ... || exit $?
actor_check() { [ -n "${QARGI_ACTOR:-}" ] || return 0; pymod help actor-check "$@"; }
# actor_run_check WHERE RUN -> actor_check for a run the script has resolved: refused when the word starts with a dash, when the lead's registry does not name the run,
# or when its registry base is not feature/<the label's feature> (the registry is the lead's: nothing in the run directory is believed)
actor_run_check() {
  [ -n "${QARGI_ACTOR:-}" ] || return 0
  case $2 in -*) actor_check run-word "$1" "$2"; return;; esac
  reg_load
  if reg_has "$2"; then actor_check run-base "$1" "$(reg_get "$2" base)"; else actor_check run-unknown "$1" "$2"; fi
}
# The same bounded, unambiguous selection as review check and lead advice.
out_has_report() {
  python3 -I "$QARGI_TOOL/lib/reports.py" present "$1"
}
# The lead's registry of local runs ($DA_STATE/local-runs.jsonl, one JSON line per run, written by `local prepare`, mode 600) is what decides what a run is
# and where it came from: its directory, slug, base, temporary directory and the repository (repo: a real path; or url and cred: a repository URL and the path
# of its credential file, never a token). The run directory is a member's to write, so nothing in it that says the same is believed (see run_record).
#   reg_load            fills LRUNS (real path of each run directory the registry names -> its last line) and LRUNS_ORDER (those paths, first seen first)
#   reg_where VAR FILTER, reg_column VAR FIELD, reg_prefetch DIR...   for many runs with one process
#   reg_has DIR         0 when the registry names the directory DIR (compared by real path)
#   reg_get DIR FIELD   the text of FIELD in the registry's line for DIR (empty when absent or not a string)
#   reg_json DIR FILTER the compact JSON a jq FILTER makes of the registry's line for DIR (nothing when the run is not in it); 1, with the reason on stderr, when
#                       jq fails: the caller fails too, a failed read never reads as nothing
#   reg_is DIR FILTER   0 when reg_json DIR FILTER is true, 1 when it is anything else; a read that fails ends the verb (fail)
#   reg_record DIR      run_record from the registry alone, for a run whose directory is gone (its saved copy: local verify --saved)
#   reg_id ID           the run directory of the registry whose name is ID (qargi.XXXXXX), when exactly one has it
#   reg_edit DIR drop|cleaned   rewrites the registry under its lock: drops the lines of DIR, or marks them cleaned (a time), mode 600
# The line also holds what prepare took from the lead's answers, the one copy that verify, clean and review apply believe: the class of the run (class:
# write or read-only), the stored project of its repository (project) and answers, an object with the answers that decide what verification accepts (runs.owned_refs, repo.long_lived,
# repo.parking_branch, git.author, review.keep_author, review.scrub, review.trailer_policy, review.reject_trailers).
# A path is compared by its real path; the run directory of a line may be gone (a reboot that emptied a tmpfs, a clean), and the path is then
# taken as written, resolved as far as it exists (readlink -m).
declare -gA LRUNS=()   # -g: lib.sh is sourced from inside a function by some callers
# The fields of the lines are read once, by the same jq as the lines: LRF[RUN<US>KEY] is a string field (reg_get answers from it, no process); LRX[RUN<US>KEY] marks a string field
# whose value holds a backslash, a tab or a line break, which reg_get reads with jq as it always did; RLC remembers where a path resolved (readlink -m) since the last reg_load.
declare -gA LRF=() LRX=() LRRAW=() LRFILL=() RLC=()
LRUNS_ORDER=()
_US=$'\x1f'
_REG_SIG=''
_REG_FIELDS='. as $o | [keys_unsorted[] | select((($o[.] | type) == "string") and ((contains("=") or contains("\t") or startswith("!") or startswith("#")) | not))
    | if ($o[.] | (contains("\\") or contains("\t") or contains("\n") or contains("\r"))) then "!" + . else . + "=" + $o[.] end]
  + (if has("lifecycle") then ["#lifecycle"] else [] end) + (if has("model_confirmed") then ["#extras"] else [] end) + (if .model_confirmed == true then ["#confirmed"] else [] end)
  + (if ($o.answers | type) == "object" then (($o.answers | tojson) as $a | if ($a | (contains("\\") or contains("\t") or contains("\n") or contains("\r"))) then ["!@answers"] else ["@answers=" + $a] end) else [] end)'
reg_load() { _reg_read || fail "could not read the lead's registry of runs $DA_STATE/local-runs.jsonl: nothing was changed"; }
# reg_preload: reg_load in the shell of a verb whose next readers each load in a $(...) of their own. A failure is silent: the next reg_load reads again and says it.
reg_preload() { _reg_read || return 0; }
# _readlinks VAR PATH...: VAR becomes the array of where each PATH resolves (readlink -m), in order. Asked in portions, since the arguments of one call have a size
# limit. A PATH that cannot be placed has no element, so a caller compares the counts; the status is 1 when a readlink failed.
_readlinks() {
  local -n _rl=$1
  local i rc=0
  local -a out=()
  _rl=(); shift
  for ((i = 1; i <= $#; i += 5000)); do
    mapfile -d '' -t out < <(readlink -mz -- "${@:i:5000}" 2>/dev/null)
    wait $! || rc=1
    _rl+=(${out[@]+"${out[@]}"})
  done
  return $rc
}
_reg_read() {
  local f=$DA_STATE/local-runs.jsonl r line rr i n prog sig=''
  local -a PATHS=() ROWS=() RES=()
  local LC_ALL=C   # the text is split by bytes: in a multibyte locale each step counts characters, for every line of the registry
  # a registry that is the same file as when this process last read it (the same device, inode, size and modification time to the nanosecond: every writer renames a new file
  # over it or appends) is not read again; where each path resolves (RLC) is asked again, as it was for every call
  [ -f "$f" ] && sig=$(stat -c '%d:%i:%s:%y' -- "$f" 2>/dev/null) || sig=''
  if [ -n "$sig" ] && [ "$sig:${REG_BULK:-}" = "${_REG_SIG:-}" ]; then RLC=(); return 0; fi
  _REG_SIG=''
  LRUNS=(); LRUNS_ORDER=(); LRF=(); LRX=(); LRRAW=(); LRFILL=(); RLC=()
  [ -f "$f" ] || return 0
  _REG_SIG="$sig:${REG_BULK:-}"
  # the runs come first, a row each, then the lines in the same order, so that no line is searched for its run. @tsv doubles every backslash; that is undone.
  # REG_BULK, set by a caller that will ask for the fields of most runs, adds the fields to each line (_REG_FIELDS: KEY=VALUE, or !KEY for one to read with jq),
  # split by tab without a process; else a run's fields are read when one is first asked for (_reg_fill).
  prog='[inputs | fromjson? | select(type == "object" and (.run | type) == "string" and (.run | length) > 0)] | (.[] | [.run] | @tsv), (.[] | '
  if [ -n "${REG_BULK:-}" ]; then prog+="[tojson] + ($_REG_FIELDS) | @tsv)"; else prog+='tojson)'; fi
  # a command substitution, split in memory: mapfile reads a pipe a byte at a time, three times slower, and a here-string as long as the registry is written to a
  # temporary file first, whose write can fail (a full file system, the file size limit) and left no row. A read that fails ends the verb: a registry that
  # cannot be read is never taken for one with no run in it (a run not found, a run not closed, no scrub declared), and nothing is changed on such a read.
  r=$(jq -nRr "$prog" "$f" 2>/dev/null) || { _REG_SIG=''; return 1; }
  [ -n "$r" ] || return 0
  local IFS=$'\n' -
  set -f
  # shellcheck disable=SC2206  # the split is the point: a line break is the only separator (IFS) and no pattern is expanded (set -f); no row is empty
  ROWS=($r)
  n=$((${#ROWS[@]} / 2)); PATHS=("${ROWS[@]:0:n}")
  if [[ "${PATHS[*]}" == *\\* ]]; then PATHS=("${PATHS[@]//\\\\/\\}"); fi
  # a path that cannot be placed is passed over
  _readlinks RES "${PATHS[@]}" || true
  if [ "${#RES[@]}" != "${#PATHS[@]}" ]; then
    RES=(); for i in "${!PATHS[@]}"; do RES[i]=$(readlink -m -- "${PATHS[i]}" 2>/dev/null) || RES[i]=''; done
  fi
  for ((i = 0; i < n; i++)); do
    rr=${RES[i]:-} line=${ROWS[n + i]}
    [[ -n $rr ]] || continue
    if [ -n "${REG_BULK:-}" ]; then
      r=$line; line=${r%%$'\t'*}; LRRAW[$rr]=${r:${#line}+1}
      [[ $line != *\\* ]] || line=${line//\\\\/\\}
    fi
    [[ -n ${LRUNS[$rr]+x} ]] || LRUNS_ORDER+=("$rr")   # a later line of the same run replaces the earlier one
    LRUNS[$rr]=$line
  done
}
# _reg_fill RUN: puts the string fields of the line of RUN (a real path the registry names) in LRF and LRX, once
_reg_fill() {
  local rr=$1 v n tail
  local -a F=()
  [ -z "${LRFILL[$rr]+x}" ] || return 0
  if [ -n "${LRRAW[$rr]+x}" ]; then tail=${LRRAW[$rr]}
  else
    # the line is given to jq through a pipe and both are checked (a here-string as long as a pipe's capacity goes through a temporary file, whose write can
    # fail): a read that fails ends the verb, never reads as a line with no field in it (no closed, no cleaned, no repository)
    tail=$(set -o pipefail; printf '%s\n' "${LRUNS[$rr]}" | jq -r "($_REG_FIELDS) | @tsv" 2>/dev/null) || fail "could not read the line of $rr in the lead's registry of runs: nothing was changed"
  fi
  LRFILL[$rr]=1
  local IFS=$'\t'
  local -
  set -f
  # shellcheck disable=SC2206  # the split is the point: a tab is the only separator (IFS) and no pattern is expanded (set -f)
  F=($tail)
  for ((n = 0; n < ${#F[@]}; n++)); do
    v=${F[n]}
    case $v in
      '!'*) LRX[$rr$_US${v#!}]=1;;
      '#'*) LRF[$rr$_US$v]=1;;
      *=*) LRF[$rr$_US${v%%=*}]=${v#*=};;
    esac
  done
}
# reg_rp VAR PATH: VAR is where the registry files PATH (readlink -m), remembered until the next reg_load: no process the second time
reg_rp() {
  local -n _o=$1
  if [ -z "${RLC[$2]+x}" ]; then RLC[$2]=$(readlink -m -- "$2" 2>/dev/null) || { unset "RLC[$2]"; return 1; }; fi
  _o=${RLC[$2]}
}
# reg_has also reads the fields of the run's line (_reg_fill) in the caller's shell: a read that fails ends the verb there, and the fields a later $(reg_get ...)
# asks for are read already, so no substitution reads them again (where a failure ends the substitution, not the verb)
reg_has() { local rr; reg_rp rr "$1" || return 1; [ -n "${LRUNS[$rr]+x}" ] || return 1; _reg_fill "$rr"; }
# reg_val VAR DIR FIELD: VAR is the text of FIELD in the registry's line for DIR (empty when absent or not a string); no process unless the value has an escape in it
# reg_row VAR KEY FIELD: reg_val for a KEY of LRUNS as it is (a loop over LRUNS_ORDER): reg_load resolved it, so it is not resolved again
reg_val() {
  local -n _v=$1
  local _rr
  _v=''
  reg_rp _rr "$2" || return 0
  _reg_row "$2" "$3"
}
reg_row() {
  local -n _v=$1
  local _rr=$2
  _v=''
  _reg_row "$2" "$3"
}
_reg_row() {   # GIVEN FIELD, with _v and _rr of reg_val or reg_row
  [ -n "${LRUNS[$_rr]+x}" ] || return 0
  _reg_fill "$_rr"
  if [[ $2 =~ ^[A-Za-z0-9_]+$ ]]; then
    if [ -n "${LRF[$_rr$_US$2]+x}" ]; then _v=${LRF[$_rr$_US$2]}; return 0; fi
    [ -n "${LRX[$_rr$_US$2]+x}" ] || return 0
  fi
  _v=$(set -o pipefail; printf '%s\n' "${LRUNS[$_rr]}" | jq -r --arg k "$2" 'if (.[$k] | type) == "string" then .[$k] else "" end' 2>/dev/null) \
    || fail "could not read $2 of $1 in the lead's registry of runs: nothing was changed"
}
# _reg_rows: the lines of LRUNS in the order of LRUNS_ORDER, in one write
_reg_rows() {
  local d IFS=$'\n'
  local -a l=()
  for d in "${LRUNS_ORDER[@]}"; do l+=("${LRUNS[$d]}"); done
  printf '%s\n' "${l[*]}"
}
# reg_where VAR FILTER [JQ ARGS...]: VAR becomes the array of the KEYs of LRUNS, in order, whose line the jq FILTER says true of, asked of one jq for all lines. A
# line FILTER fails on is none of them. 1, and VAR is empty, when jq fails.
reg_where() {
  local -n _w=$1
  local filter=$2 out i
  local IFS=$'\n'
  _w=(); shift 2
  [ "${#LRUNS_ORDER[@]}" -gt 0 ] || return 0
  out=$(set -o pipefail; _reg_rows | jq -nr "$@" "foreach inputs as \$row (-1; . + 1; if (try (\$row | $filter) catch false) == true then . else empty end)" 2>/dev/null) || return 1
  for i in $out; do _w+=("${LRUNS_ORDER[i]}"); done
}
# reg_column VAR FIELD: VAR becomes an array with what reg_row gives of FIELD for each of LRUNS_ORDER, in order, asked of one jq. A value that is not one line of
# text, and every value when that jq fails, is read by itself (reg_row, which ends the verb on a read that fails).
reg_column() {
  local -n _c=$1
  local out i d IFS=$'\n' -
  _c=()
  [ "${#LRUNS_ORDER[@]}" -gt 0 ] || return 0
  set -f
  if out=$(set -o pipefail; _reg_rows \
      | jq -r --arg k "$2" '.[$k] | if type != "string" then "=" elif contains("\n") or (tojson | contains("\\u0000")) then "!" else "=" + . end' 2>/dev/null); then
    # shellcheck disable=SC2206  # the split is the point: a line break is the only separator (IFS) and no pattern is expanded (set -f); no row is empty
    _c=($out)
  fi
  [ "${#_c[@]}" = "${#LRUNS_ORDER[@]}" ] || { _c=("${LRUNS_ORDER[@]}"); _c=("${_c[@]/*/!}"); }
  for i in "${!_c[@]}"; do
    if [[ ${_c[i]} = =* ]]; then _c[i]=${_c[i]#=}; else reg_row d "${LRUNS_ORDER[i]}" "$2"; _c[i]=$d; fi
  done
}
# reg_prefetch PATH...: where each PATH resolves and the fields of its line, asked once for all, for the readers below. Whatever this cannot answer they read themselves.
reg_prefetch() {
  local i rr out IFS=$'\n' -
  local -a res=() keys=() rows=()
  [ $# -gt 0 ] && _readlinks res "$@" && [ "${#res[@]}" = $# ] || return 0
  for ((i = 1; i <= $#; i++)); do
    rr=${res[i - 1]}; RLC[${!i}]=$rr
    [ -z "${LRUNS[$rr]+x}" ] || [ -n "${LRFILL[$rr]+x}${LRRAW[$rr]+x}" ] || keys+=("$rr")
  done
  [ "${#keys[@]}" -gt 0 ] || return 0
  out=$(set -o pipefail; for rr in "${keys[@]}"; do printf '%s\n' "${LRUNS[$rr]}"; done | jq -r "($_REG_FIELDS) | @tsv" 2>/dev/null) || return 0
  set -f
  # shellcheck disable=SC2206  # as in _reg_read; every line has at least its run, so no row is empty
  rows=($out)
  [ "${#rows[@]}" = "${#keys[@]}" ] || return 0
  for i in "${!keys[@]}"; do LRRAW[${keys[i]}]=${rows[i]}; done
}
reg_get() {
  local _rg
  reg_val _rg "$1" "$2"
  printf '%s\n' "$_rg"
}
# reg_ans VAR DIR: VAR is the answers of the line for DIR as compact JSON (what reg_json DIR '.answers // empty' prints for an object), or empty
# reg_legacy DIR: 0 when the line has no lifecycle marker (a run prepared before the lifecycle, or one whose marker was stripped: lib/attempts.py decides which)
reg_ans() {
  local -n _a=$1
  local _rr
  _a=''
  reg_rp _rr "$2" || return 0
  [ -n "${LRUNS[$_rr]+x}" ] || return 0
  _reg_fill "$_rr"
  if [ -n "${LRF[$_rr$_US@answers]+x}" ]; then _a=${LRF[$_rr$_US@answers]}; return 0; fi
  [ -z "${LRX[$_rr$_US@answers]+x}" ] || _a=$(reg_json "$2" '.answers // empty') || fail "nothing was changed"
}
reg_legacy() {
  local rr
  reg_rp rr "$1" || return 1
  [ -n "${LRUNS[$rr]+x}" ] || return 1
  _reg_fill "$rr"
  [ -z "${LRF[$rr$_US#lifecycle]+x}" ]
}
# reg_extras DIR: 0 when the project of the run had extra runtimes at prepare: prepare writes model_confirmed for those runs only (runtime and model it writes for every run)
reg_extras() {
  local rr
  reg_rp rr "$1" || return 1
  [ -n "${LRUNS[$rr]+x}" ] || return 1
  _reg_fill "$rr"
  [ -n "${LRF[$rr$_US#extras]+x}" ]
}
# reg_confirmed DIR: reg_is DIR .model_confirmed, with no process when the fields of the line are read
reg_confirmed() {
  local rr
  reg_rp rr "$1" || return 1
  [ -n "${LRUNS[$rr]+x}" ] || return 1
  _reg_fill "$rr"
  [ -n "${LRF[$rr$_US#confirmed]+x}" ]
}
# reg_mark DIR KEY VALUE -> sets KEY to VALUE (a string) in the registry's line for the run DIR, in place, under the registry's lock (the one
# prepare appends under), mode 600 kept; a run the registry does not name is left alone, and a failure is not the caller's (the mark is a
# record, the run's own files stay what verify and clean decide on). verify marks a run verified, clean marks it cleaned: the run keeps its
# one line, and the readers (marshal status, handoff, report) see the truth after the run directory is gone.
reg_json() {
  local rr out; reg_rp rr "$1" || return 0
  [ -n "${LRUNS[$rr]+x}" ] || return 0
  # through a pipe, both ends checked (a here-string as long as a pipe's capacity goes through a temporary file, whose write can fail)
  out=$(set -o pipefail; printf '%s\n' "${LRUNS[$rr]}" | jq -c "$2" 2>/dev/null) || { echo "qargi: could not read the line of $1 in the lead's registry of runs" >&2; return 1; }
  [ -z "$out" ] || printf '%s\n' "$out"
}
reg_is() { local v; v=$(reg_json "$1" "$2") || fail "nothing was changed"; [ "$v" = true ]; }
# file_rewrite FILE STAGE_DIR FN [ARGS...] -> replace FILE with the bytes FN writes with fw_line, mode 600.
# STAGE_DIR is controlled by the lead. A staged file in the directory of FILE is renamed over it. One in another directory (the lead's state, for a FILE in a run
# directory, which may be on another filesystem, where mv copies into FILE itself and a copy cut off leaves FILE partial for a retry to trust) is published by
# a copy into a temporary file in the directory of FILE, synced, checked and renamed over FILE within that directory, then its directory synced: FILE is the
# old file or the new one whole, never a part. The staged file is removed only once the rename succeeded, or by the exit trap when the rewrite fails (both
# temporary files, FILE left as it was); a process killed meanwhile leaves it (an apply's in its lock directory, which the next apply or clean removes).
# fw_line TEXT writes TEXT and one line feed. A failed write ends the rewrite.
file_rewrite() {
  local f=$1 stage_dir=$2 candidate flags=$-; shift 2
  ( umask 077
    _fw_tmp='' _fw_pub='' _fw_size=0 _fw_interrupted=0
    trap 'rm -f -- ${_fw_tmp:+"$_fw_tmp"} ${_fw_pub:+"$_fw_pub"}' EXIT
    # Defer exit until cleanup owns the new name. A failed open must leave an occupied name alone.
    trap '_fw_interrupted=1' HUP INT TERM PIPE XFSZ
    # Create and open the staging file in one noclobber redirection.
    candidate=$(mktemp -u -- "$stage_dir/${f##*/}.tmp.XXXXXXXXXX") || exit 1
    set -C
    exec 8> "$candidate" || exit 1
    [[ $flags == *C* ]] || set +C
    [ -f /dev/fd/8 ] && [ ! -L "$candidate" ] && [ "$candidate" -ef /dev/fd/8 ] || exit 1
    _fw_tmp=$candidate
    trap 'exit 1' HUP INT TERM PIPE XFSZ
    [ "$_fw_interrupted" = 0 ] || exit 1
    chmod 600 /dev/fd/8 || exit 1
    "$@" || exit 1
    [ ! -L "$_fw_tmp" ] && [ "$_fw_tmp" -ef /dev/fd/8 ] || exit 1
    exec 8>&- || exit 1
    [ "$(stat -c %s -- "$_fw_tmp")" = "$_fw_size" ] || exit 1
    local dir=.
    [[ $f != */* ]] || dir=${f%/*}
    if [ "$stage_dir" -ef "${dir:-/}" ]; then
      mv -fT -- "$_fw_tmp" "$f" || exit 1
      _fw_tmp=''
      exit 0
    fi
    # the publication: a temporary file in the directory of FILE, made and opened in one noclobber redirection as the staged one is, the staged bytes copied in
    # through that descriptor and synced; its size and identity checked, it is renamed within the directory while the descriptor is still open
    candidate=$(mktemp -u -- "${dir:-/}/.${f##*/}.pub.XXXXXXXXXX") || exit 1
    set -C
    exec 9> "$candidate" || exit 1
    [[ $flags == *C* ]] || set +C
    [ -f /dev/fd/9 ] && [ ! -L "$candidate" ] && [ "$candidate" -ef /dev/fd/9 ] || exit 1
    _fw_pub=$candidate
    chmod 600 /dev/fd/9 || exit 1
    cat -- "$_fw_tmp" >&9 || exit 1
    sync -- /dev/fd/9 || exit 1
    [ "$(stat -L -c %s -- /dev/fd/9)" = "$_fw_size" ] && [ ! -L "$_fw_pub" ] && [ "$_fw_pub" -ef /dev/fd/9 ] || exit 1
    mv -fT -- "$_fw_pub" "$f" || exit 1
    _fw_pub=''
    exec 9>&- || exit 1
    sync -- "${dir:-/}" || exit 1
  )
}
fw_line() { local LC_ALL=C; printf '%s\n' "$1" >&8 || exit 1; _fw_size=$((_fw_size + ${#1} + 1)); }   # LC_ALL=C: ${#1} counts bytes
# fw_file FILE writes the bytes of FILE, a file of the lead's: a read or a write that fails ends the rewrite, and a FILE that changes while it is copied fails the size check
fw_file() { local n; n=$(stat -c %s -- "$1") && [[ $n =~ ^[0-9]+$ ]] && cat -- "$1" >&8 || exit 1; _fw_size=$((_fw_size + n)); }
# dir_exchange A B: swap the two directories A and B in one step of the kernel (renameat2 with RENAME_EXCHANGE): a process killed at any moment leaves
# each name holding one of them whole. 0 when they were swapped; 3 when libc, the kernel or the file system cannot exchange (nothing moved: the caller
# falls back to two renames); 1 for any other failure (nothing moved). Once swapped, the directory that holds each name and the two directories are synced,
# so a crash after the exchange does not lose it; a sync that fails is said on stderr and the exchange stands (0).
dir_exchange() {
  local rc=0
  python3 -I -c '
import ctypes, errno, os, sys
try:
    fn = ctypes.CDLL(None, use_errno=True).renameat2
except (OSError, AttributeError):
    sys.exit(3)
if fn(-100, os.fsencode(sys.argv[1]), -100, os.fsencode(sys.argv[2]), 2) == 0:
    sys.exit(0)
sys.exit(3 if ctypes.get_errno() in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP) else 1)' "$1" "$2" || rc=$?
  [ "$rc" = 0 ] || return "$rc"
  dir_sync "$1" "$2" || echo "qargi: warning: $1 and $2 were exchanged, but the exchange could not be synced to disk" >&2
  return 0
}
# dir_sync PATH...: sync each PATH and the directory that holds it (the name a rename made or exchanged is durable once its directory is synced)
dir_sync() {
  local p d ps=()
  for p in "$@"; do
    d=.; [[ $p != */* ]] || { d=${p%/*}; d=${d:-/}; }
    ps+=("$p" "$d")
  done
  sync -- "${ps[@]}"
}

# Call in a subshell so descriptor 9 holds the stable append/rewrite lock
# for the whole operation. Use the locked helpers inside, never flock again.
reg_lock() {
  local lock=$DA_STATE/local-runs.jsonl.lock
  lock_open9 "$lock" && flock 9 && lock_ok 9 "$lock"
}

check_removal_locked() { # cleanup|publish OWNER ROOT... under reg_lock
  python3 -I -c '
import os, sys
sys.path.insert(0, sys.argv[1])
import attempts as A
try:
    fd = A.directory(os.path.abspath(sys.argv[2]), private_leaf=False)
    A.need(os.path.samestat(os.fstat(fd), os.stat(sys.argv[2])), "ambiguous registry directory")
    mode, owner = sys.argv[3:5]
    A.need(mode == "cleanup" or (mode == "publish" and owner), "invalid removal check")
    A.check_removal(fd, A.removal_roots(sys.argv[5:]), owner or None, publication=mode == "publish")
except (A.Refuse, OSError, ValueError) as e:
    sys.exit("qargi: " + str(e))' "$QARGI_TOOL/lib" "$DA_STATE" "$@"
}

# Check all roots together. The callback receives the original arguments
# and never takes another lock. Keep verification and Git outside.
guard_removal() (
  local owner=$1 remove=$2
  shift 2
  reg_lock && check_removal_locked cleanup "$owner" "$@" || exit 1
  "$remove" "$@"
)

# Recheck both names under the registry lock after waiting for it.
saved_restore() {
  [ ! -L "$DA_STATE/runs" ] && [ ! -L "$1" ] && [ -d "$1" ] && [ -O "$1" ] &&
    [ ! -L "$2" ] && [ ! -e "$2" ] && mv -T -- "$1" "$2" 2>/dev/null
}

# saved_recover ID: put back the saved copy of the run ID ($DA_STATE/runs/ID) that a save of local verify, cut off between its two renames, left aside: on a
# file system that cannot exchange two directories (dir_exchange) save_run renames the previous copy to runs/.retired.ID.XXXXXX and then the new one into
# place, and only a whole copy ever carries that name. Only when runs/ID is not there; of several such copies, the one last changed. Says on stderr what it put
# back. 0 when there was nothing to put back too; 1 when a copy is aside and cannot be put back. The caller decides that the run is one the copy may come back for.
# Verify, close, review apply --from-saved and clean (including stale) all recover here.
saved_recover() {
  local id=$1 d c best='' bt=-1 t owner
  case $id in qargi.??????) ;; *) return 0;; esac
  d=$DA_STATE/runs/$id
  [ ! -e "$d" ] && [ ! -L "$d" ] || return 0
  for c in "$DA_STATE/runs/.retired.$id".??????; do
    [ -d "$c" ] && [ ! -L "$c" ] && [ -O "$c" ] || continue
    t=$(stat -c %Y -- "$c" 2>/dev/null) && [[ $t =~ ^[0-9]{1,12}$ ]] || continue
    [ "$t" -le "$bt" ] || { best=$c; bt=$t; }
  done
  [ -n "$best" ] || return 0
  # The rename can hide a registration below the retired name from a
  # subsequent removal check. Bind the owner and protect both names here.
  owner=$(reg_load && reg_id "$id") &&
    ( reg_lock && check_removal_locked publish "$owner" "$best" "$d" && saved_restore "$best" "$d" ) || {
    echo "qargi: the saved copy of $id that a save of local verify, cut off, left in $best could not be put back in $d" >&2
    return 1
  }
  echo "qargi: note: put back the saved copy of $id that a save of local verify, cut off, left in $best" >&2
  # the rename is durable once runs/ is synced; a sync that fails is said and the copy stays put back
  dir_sync "$d" || echo "qargi: warning: the saved copy put back in $d could not be synced to disk" >&2
}
# saved_aside ID -> prints a copy of the run ID that saved_recover would put back (runs/ID is not there, and a directory of this user runs/.retired.ID.XXXXXX is) and
# succeeds; 1 when there is none. It only reads: a plan names such a run instead of planning without the copy.
saved_aside() {
  local c
  case $1 in qargi.??????) ;; *) return 1;; esac
  [ ! -e "$DA_STATE/runs/$1" ] && [ ! -L "$DA_STATE/runs/$1" ] || return 1
  for c in "$DA_STATE/runs/.retired.$1".??????; do
    [ -d "$c" ] && [ ! -L "$c" ] && [ -O "$c" ] && { printf '%s\n' "$c"; return 0; }
  done
  return 1
}
# reg_rewrite [--hit] [--text TEXT]... FN [ARGS...] -> the lead's registry rewritten under its lock (file_rewrite): FN ARGS... is called for each line with `line` set to it, and
# the line written is `line` as FN leaves it, none when FN sets drop=1; FN sets hit=1 on a line it changed. A non-zero status of FN, a read of the registry
# that fails, or with --hit no line hit, leaves the registry as it was (non-zero). The caller sees that the registry exists: a missing one is a failure here.
reg_rewrite() {
  ( reg_lock && reg_rewrite_locked "$@" )
}
reg_rewrite_locked() { # same arguments, already under reg_lock
  local f=$DA_STATE/local-runs.jsonl
  file_rewrite "$f" "$DA_STATE" _reg_lines "$f" "$@"
}
_reg_lines() { # FILE [--hit] [--text TEXT]... FN [ARGS...]
  local f=$1 need=0 hits=0 line drop hit regtext reglines=() regi regruns='' regreals='' LC_ALL=C; shift
  local -a regrun=() regreal=()   # what _reg_line_run and _reg_line_real have read, for this rewrite only
  local -a texts=() asked=() regnew=() dropped=()
  if [ "$1" = --hit ]; then need=1; shift; fi
  while [ "$1" = --text ]; do texts+=("$2"); shift 2; done
  # read takes a read error for the end of the file, so the whole registry comes from cat, whose status is checked before FN sees a line: a registry read only
  # in part is never written back as the whole of it. No reader is left to wait for after the lines: bash can lose the status of a process substitution that
  # ends early (its wait then fails with "not a child of this shell"), and FN may start or reap processes of its own
  regtext=$(cat -- "$f" && printf .) || return 1   # the dot keeps the line breaks at the end, which $(...) would remove
  regtext=${regtext%.}
  # the lines as read gives them: none for an empty file, and a last line without a line break is a line
  [ -z "$regtext" ] || mapfile -t reglines <<<"${regtext%$'\n'}" || return 1
  _reg_asked
  for regi in ${asked[@]+"${asked[@]}"}; do
    line=${reglines[regi]}
    drop=0 hit=0
    "$@" || return 1
    hits=$((hits + hit))
    if [ "$drop" = 1 ]; then dropped+=("$regi"); else regnew[regi]=$line; fi
  done
  # only now: FN may ask for the runs of all the lines as they were (_reg_line_run)
  for regi in ${regnew[@]+"${!regnew[@]}"}; do reglines[regi]=${regnew[regi]}; done
  for regi in ${dropped[@]+"${dropped[@]}"}; do unset "reglines[regi]"; done
  [ "${#reglines[@]}" = 0 ] || { local IFS=$'\n'; fw_line "${reglines[*]}"; }
  [ "$need" = 0 ] || [ "$hits" -gt 0 ]
}
# --text TEXT (repeatable): the caller's word that FN leaves a line with no TEXT and no backslash (an escape could spell one) alone.
# _reg_asked -> asked, the numbers of the lines FN is called for: those with one of texts or a backslash in them. All of them when there are no texts, when one
# cannot stand in a line as it is (a quote, a backslash, a control character), and when grep fails.
_reg_asked() {
  local t n rc=0 IFS=$'\n'
  local -a find=(-e '\')
  asked=("${!reglines[@]}")
  [ "${#texts[@]}" != 0 ] && [ "${#reglines[@]}" != 0 ] || return 0
  for t in "${texts[@]}"; do
    if [ -z "$t" ] || [[ $t == *[\"\\[:cntrl:]]* ]]; then return 0; fi
    find+=(-e "$t")
  done
  n=$(set -o pipefail; printf '%s\n' "${regtext%$'\n'}" | LC_ALL=C grep -anF "${find[@]}" 2>/dev/null | cut -d: -f1) || rc=$?
  case $rc in 0|1) ;; *) return 0;; esac
  asked=()
  for t in $n; do asked+=("$((t - 1))"); done
}
# _reg_run_of -> the run a registry line names (a string), or nothing (a line that is no JSON object, or has no run)
_reg_run_of() { jq -r 'if type == "object" and (.run | type) == "string" then .run else empty end' <<<"$line" 2>/dev/null || true; }
# _reg_line_run VAR: VAR is what _reg_run_of prints for the line FN is called for. The runs of all the lines are read by one jq the first time FN asks. A line that
# jq cannot answer in one line of text (no JSON object, more than one, no run, a run with a line break or a NUL), and every line when that jq fails, is read by itself.
_reg_line_run() {
  local -n _lr=$1
  local out IFS=$'\n' -
  if [ -z "$regruns" ]; then
    regruns=1
    # for a few lines, each by itself is the cheaper way
    if [ "${#asked[@]}" -gt 8 ] && out=$(set -o pipefail; printf '%s\n' "${reglines[@]}" | jq -Rr '(try fromjson catch null) as $o
        | if ($o | type) == "object" and ($o.run | type) == "string" and $o.run != "" and ($o.run | tojson | (contains("\\n") or contains("\\u0000")) | not) then "=" + $o.run else "!" end' 2>/dev/null); then
      set -f
      # shellcheck disable=SC2206  # the split is the point: a line break is the only separator (IFS) and no pattern is expanded (set -f); no row is empty
      regrun=($out)
      [ "${#regrun[@]}" = "${#reglines[@]}" ] || regrun=()
    fi
  fi
  case ${regrun[regi]:-} in =*) _lr=${regrun[regi]#=};; *) _lr=$(_reg_run_of);; esac
}
# _reg_line_real VAR RUN: VAR is where RUN, the run _reg_line_run gave for this line, resolves (readlink -m), or empty. All the lines are asked for at once the
# first time; when it cannot place each of them, and for a line that was read by itself, readlink is asked for the one.
_reg_line_real() {
  local -n _lp=$1
  local i
  local -a ask=() at=() res=()
  if [ -z "$regreals" ]; then
    regreals=1
    for i in "${!regrun[@]}"; do case ${regrun[i]} in =*) ask+=("${regrun[i]#=}"); at+=("$i");; esac; done
    _readlinks res ${ask[@]+"${ask[@]}"} || res=()
    if [ "${#ask[@]}" = "${#res[@]}" ]; then
      for i in "${!at[@]}"; do [ "${res[i]%$'\n'}" != "${res[i]}" ] || regreal[${at[i]}]=${res[i]}; done   # a line break at the end: $(...) below drops it
    fi
  fi
  if [ -n "${regreal[regi]:-}" ]; then _lp=${regreal[regi]}; else _lp=$(readlink -m -- "$2" 2>/dev/null) || _lp=''; fi
}
reg_mark() {
  local f=$DA_STATE/local-runs.jsonl rr
  rr=$(readlink -f -- "$1" 2>/dev/null) || rr=$1
  [ -f "$f" ] || return 0
  reg_rewrite --text "$rr" --text "$1" _reg_mark_line "$rr" "$1" "$2" "$3" 2>/dev/null || true
}
_reg_mark_line() { # RR GIVEN KEY VALUE: the line whose run is RR or GIVEN gets KEY = VALUE
  local r
  _reg_line_run r
  [ -n "$r" ] && { [ "$r" = "$1" ] || [ "$r" = "$2" ]; } || return 0
  line=$(jq -c --arg k "$3" --arg v "$4" '.[$k] = $v' <<<"$line") && hit=1
}
# reg_del RUN KEY: delete a display mirror under the SAME stable registry lock
# as prepare/reg_mark/reg_edit. Unlike reg_mark, report failure so a lifecycle
# caller can warn/reconcile. Reload LRUNS after a successful edit. Never decide
# attempt authority from a mirror; attempts.py owns that commit.
reg_del() {
  local f=$DA_STATE/local-runs.jsonl rr
  rr=$(readlink -m -- "$1" 2>/dev/null) || return 1
  [ -f "$f" ] || { reg_load; return 0; }
  reg_rewrite _reg_del_line "$rr" "$2" && reg_load
}
_reg_del_line() { # RR KEY: the line whose run resolves to RR loses KEY
  local r real
  _reg_line_run r
  [ -n "$r" ] || return 0
  _reg_line_real real "$r"
  [ "$real" = "$1" ] || return 0
  line=$(jq -c --arg k "$2" 'del(.[$k])' <<<"$line") && hit=1
}

# lc_lock RUN: nonblocking lifecycle lock on fd 7. Reuses the inherited open
# description only for the same run; no environment token is trusted. Python
# opens every path component without following links. The handshake keeps that
# plain inode open until bash duplicates it through /proc, avoiding a shell
# redirection through an attacker-selected pathname (or a FIFO that can block).
# The permanent .locks/ID.lock is NEVER deleted by lifecycle drop/cleanup.
# Order: lifecycle -> apply pid lock -> leaf locks. Nested execs retain fd 7;
# members and arbitrary/background children MUST close it (7>&-/close_fds=True).
# This helper does not unlock; process exit releases the open description.
lc_lock() {
  local lc_path lc_read lc_write lc_pid lc_rc=0
  local -a QARGI_LC_OPEN
  local QARGI_LC_OPEN_PID
  if { : >&7; } 2>/dev/null; then
    pymod attempts lock-match "$1" || return 1
  else
    coproc QARGI_LC_OPEN { pymod attempts lock-open "$1" 7>&-; }
    lc_pid=$QARGI_LC_OPEN_PID
    lc_read=${QARGI_LC_OPEN[0]}; lc_write=${QARGI_LC_OPEN[1]}
    if IFS= read -r lc_path <&"$lc_read" && [[ $lc_path =~ ^/proc/[0-9]+/fd/[0-9]+$ ]]; then
      exec 7>>"$lc_path" || lc_rc=1
    else
      lc_rc=1
    fi
    # Closing input releases the opener even on an error (read(1) sees EOF).
    exec {lc_write}>&-
    exec {lc_read}<&-
    wait "$lc_pid" || lc_rc=1
    [ "$lc_rc" = 0 ] || { echo 'qargi: could not open lifecycle lock; nothing was done' >&2; return 1; }
  fi
  flock -n 7 || { echo 'qargi: lifecycle lock busy or unsupported; nothing was done' >&2; return 1; }
  pymod attempts lock-check "$1"
}
# Shared production entry points. Only an inherited, actually held fd grants
# nesting; environment values never suppress a lifecycle check.
lc() { pymod attempts "$@"; }
lc_ready() {
  lc_lock "$1" || return 1
  # shellcheck disable=SC2034 # consumed by local.sh/review.sh
  LC_SCHEMA=$(lc "${2:-ready}" "$1") || return 1
}
lc_base_sha() { lc base-sha "$1" | jq -er .; }
# lc_saved_copy RUN -> the path of the run's current verified saved copy, the one the lifecycle accepted (lc saved-copy). When there is none, it says which run, the path
# it looked for and the next command, after the lifecycle's own reason, and returns 3: a run whose directory is there is verified again (local verify saves a new copy);
# one whose directory is gone cannot be, and local list shows what is left of it
lc_saved_copy() {
  local p
  if p=$(set -o pipefail; lc saved-copy "$1" | jq -er .); then printf '%s\n' "$p"; return 0; fi
  if [ -d "$1" ]; then
    echo "qargi: $1 has no current verified saved copy: looked for $DA_STATE/runs/${1##*/}. Next: qargi local verify $1 (a passing verify saves one)" >&2
  else
    echo "qargi: $1 has no current verified saved copy: looked for $DA_STATE/runs/${1##*/}, and the run directory is gone, so it cannot be verified again. Next: qargi local list shows what is left of it; qargi local clean $1 --discard drops it" >&2
  fi
  return 3
}
# lc_saved_missing ID: the saved copy runs/ID is not there to read (gone, a link, or not laid out as a saved copy). For a run with a lifecycle record that the registry
# names, the lifecycle is asked first (lc_saved_copy, under the run's lock): when it has no current verified saved copy, that says which run, the path and the next
# command, and this returns 3. Otherwise 0, and the caller refuses by the layout as it did.
lc_saved_missing() {
  local srun
  reg_load
  srun=$(reg_id "$1") || return 0
  reg_is "$srun" 'has("lifecycle")' || return 0
  lc_ready "$srun" || return 3
  lc_saved_copy "$srun" >/dev/null || return 3
  return 0
}
reg_record() {
  RUN_REPO='' RUN_URL='' RUN_CRED='' RUN_ANS=''
  reg_has "$1" || { echo "qargi: $1 is not in the lead's registry ($DA_STATE/local-runs.jsonl): only a run made by qargi local prepare on this machine is trusted" >&2; return 1; }
  RUN_REPO=$(reg_get "$1" repo); RUN_URL=$(reg_get "$1" url); RUN_CRED=$(reg_get "$1" cred)
  RUN_ANS=$(reg_json "$1" 'if has("answers") then .answers else empty end') || return 1
  [ -n "$RUN_REPO" ] || [ -n "$RUN_URL" ] || { echo "qargi: the lead's registry names no repository for $1: it cannot be verified" >&2; return 1; }
}
reg_id() {
  local d hit='' n=0
  case $1 in qargi.??????) ;; *) return 1;; esac
  for d in ${LRUNS_ORDER[@]+"${LRUNS_ORDER[@]}"}; do [ "${d##*/}" != "$1" ] || { hit=$d; n=$((n + 1)); }; done
  [ "$n" = 1 ] && printf '%s\n' "$hit"
}
reg_edit() {
  local f=$DA_STATE/local-runs.jsonl rr
  [ -f "$f" ] || return 0
  # Lifecycle cleanup has already bound the exact prepared name under its lock.
  # Resolving a replacement symlink here could edit a different run's row too.
  if [ "${3:-}" = exact ]; then rr=$1
  else rr=$(readlink -m -- "$1" 2>/dev/null) || return 1; fi
  # Which agent worked in the run: gone before the line says cleaned, so a clean that stops here is repeated and forgets it again.
  if [ -e "$DA_STATE/run-owners" ] || [ -L "$DA_STATE/run-owners" ]; then
    QARGI_STATE=$DA_STATE python3 -I "$QARGI_TOOL/lib/run_owner.py" forget "$rr" || return 1
  fi
  local -a only=()
  [ "${3:-}" != exact ] || only=(--text "$rr")
  reg_rewrite ${only[@]+"${only[@]}"} _reg_edit_line "$rr" "$2" "${3:-}" "$(now)"
}
# a line is the run's when its run, resolved as far as it exists (as it is written: exact), is the same path; any other line, a malformed one too, is kept as it is
_reg_edit_line() { # RR drop|cleaned [exact] TIME
  local r match
  _reg_line_run r; match=$r
  [ -n "$r" ] || return 0
  [ "$3" = exact ] || _reg_line_real match "$r"
  [ "$match" = "$1" ] || return 0
  hit=1
  if [ "$2" = drop ]; then drop=1; return 0; fi
  line=$(jq -c --arg t "$4" '.cleaned = $t' <<<"$line")
}
# run_record RUN -> 0 and sets RUN_REPO, RUN_URL, RUN_CRED and RUN_ANS from the registry (reg_load first); 1 with the reason on stderr when the registry does not
# name the run, names no repository for it, or the run directory's own repo.path, repo.url or cred.path (which a member can write) differ from it or are not
# plain files. verify, clean, run and review apply take the repository, the URL and the credential path from these variables and from nothing else: git run
# in a repository a member chose reads its configuration (core.sshCommand, credential.helper ...), and a URL and a credential path chosen by a member send
# any file the lead can read as a token to a host of its choice.
run_record() {
  local run=$1 name want got
  reg_record "$run" || return 1
  for name in repo.path repo.url cred.path; do
    case $name in repo.path) want=$RUN_REPO;; repo.url) want=$RUN_URL;; *) want=$RUN_CRED;; esac
    if [ -z "$want" ]; then
      [ ! -e "$run/$name" ] && [ ! -L "$run/$name" ] || { echo "qargi: $run/$name exists but the lead's registry records none: the run directory was changed after prepare" >&2; return 1; }
      continue
    fi
    [ -f "$run/$name" ] && [ ! -L "$run/$name" ] || { echo "qargi: $run/$name is missing or not a plain file, and the lead's registry records $want: the run directory was changed after prepare" >&2; return 1; }
    got=$(cat -- "$run/$name" 2>/dev/null || true)
    [ "$got" = "$want" ] || { echo "qargi: $run/$name says '$got' but the lead's registry says '$want': the run directory was changed after prepare, nothing was run against it" >&2; return 1; }
  done
}
# project_of REPO URL -> the stored project whose repo.path (or repo.url) is the one given; nothing when there is none
project_of() {
  local f rp ru
  for f in "$DA_CONF"/projects/*.json; do
    [ -f "$f" ] || continue
    rp=$(jq -r '.repo.path // ""' "$f" 2>/dev/null); rp=${rp/#\~/$HOME}; ru=$(jq -r '.repo.url // ""' "$f" 2>/dev/null)
    if [ -n "$1" ]; then [ -n "$rp" ] && [ "$(readlink -f "$rp")" = "$(readlink -f "$1")" ] || continue
    else [ -n "$ru" ] && [ "${ru%.git}" = "${2%.git}" ] || continue; fi
    basename "$f" .json; return 0
  done
  return 0
}
# run_answers -> prints (JSON) the answers that decide what verification accepts for the run reg_record/run_record just read: the snapshot prepare took into
# the lead's registry (RUN_ANS), never the stored project's file, which anything running as the lead's user can write or add a decoy of. A record
# with no snapshot prints nothing.
run_answers() {
  [ -z "${RUN_ANS:-}" ] || printf '%s\n' "$RUN_ANS"
  return 0
}
# run_project RUN -> the stored project a registered run was made for (reg_load first): the one prepare recorded
run_project() {
  reg_get "$1" project
}
DA_ROLES=${QARGI_ROLES:-$(role_names | tr '\n' ' ' | sed 's/ $//')}
valid_project() { printf '%s' "$1" | grep -Eq '^[a-z][a-z0-9]{0,23}$'; }
# "lead" is the team coordinator: an instance role of its own, defined by the project's teams, not a work role.
valid_role() { local r; for r in $DA_ROLES lead; do [ "$r" = "$1" ] && return 0; done; return 1; }
valid_slug() { printf '%s' "$1" | grep -Eq '^[a-z0-9][a-z0-9-]{0,40}$'; }
# split_instance NAME: sets PROJECT and ROLE, or dies with the rule.
split_instance() {
  PROJECT=${1%%-*}; ROLE=${1#*-}
  if [ "$PROJECT-$ROLE" != "$1" ] || ! valid_project "$PROJECT" || { ! valid_role "$ROLE" && ! is_base "$ROLE"; }; then
    die "'$1' is not a standard instance name: <project>-<role> with a lower-case project (letters, digits) and a role from: $DA_ROLES, or a base: worker, reviewer"
  fi
}

# project_provider PROJECT [SURFACE]: prints the runtime the project uses on a surface (local or cloud): models.provider in its answers is a
# name (a runtime, or a family with exactly one runtime on the surface) or an object {local, cloud}. Every verb passes the surface it runs
# on (members run on local, instances and sessions on cloud). There is no default: a project with no provider, a surface its answers leave
# unset, an unknown project or none at all is refused by lib/provider.py `of`, which prints the one message (qargi: project P has no
# [local|cloud] provider: set one with qargi project set P models.provider[.SURFACE] NAME) and exits 2; a single name that was resolved
# through its family is noted on stderr. Without a surface it answers only when models.provider is one name or names the same runtime for
# both surfaces. Run in $(...) the helper cannot end its caller, so every caller propagates the status:
#   prov=$(project_provider "$p" local) || exit $?
project_provider() { # project-or-empty [surface]
  local p
  p=$(pymod provider of "${1:-}" --conf "$DA_CONF" ${2:+--surface "$2"} </dev/null) || return $?
  printf '%s' "$p" | grep -Eq '^[a-z][a-z0-9-]*$' || { echo "qargi: models.provider '$p' is not a provider name (lower-case letters, digits and '-')" >&2; return 1; }
  echo "$p"
}
# project_provider_if_set PROJECT SURFACE: like project_provider for a caller that adds something only when a provider is set. No project, a project
# that is not stored, or no provider for the surface: prints nothing and succeeds ("no addendum"). A provider that is set and does not resolve (an unknown
# runtime, a family that names none or several, answers that cannot be read): prints the reason on stderr and fails, so the caller refuses instead of
# leaving out what the runtime would have added.
project_provider_if_set() { # project-or-empty surface
  local p
  p=$(pymod provider of-if-set "${1:-}" --conf "$DA_CONF" --surface "$2" </dev/null) || return $?
  [ -z "$p" ] || printf '%s' "$p" | grep -Eq '^[a-z][a-z0-9-]*$' || { echo "qargi: models.provider '$p' is not a provider name (lower-case letters, digits and '-')" >&2; return 1; }
  [ -z "$p" ] || echo "$p"
}
# cloud_note PROJECT TOPIC: the notes topic TOPIC of the definition of the runtime the project uses on the cloud surface (output-dir and
# clone-dir: where a hosted session keeps its outputs and its clones). The core names no hosted directory; the runtime's definition does.
# Prints the text; on failure (no cloud runtime for the project, or it has no such topic) prints the reason on stderr and returns its status.
# The answer is the cloud runtime's whatever runtime the lead's own session is on: the question is put with QARGI_LEAD_RUNTIME unset (in a
# subshell, so the caller keeps its own), since that variable is for the notes a lead reads and would here refuse the question when it names
# no usable runtime, or answer it from the lead's runtime when that one lists the topic as its own.
cloud_note() { # project topic
  ( unset QARGI_LEAD_RUNTIME; pymod provider notes "$2" --project "$1" --surface cloud </dev/null )
}
# barrier_guard SURFACE PROJECT-or-empty [RUNTIME]: a read-only role is about to run on SURFACE, on RUNTIME (default: the project's provider
# for the surface). Exits 2 with the reason and the `qargi provider accept` command when the project's own provider has no read-only barrier
# there and the project did not accept that; a partial barrier passes and prints its note on stderr. A RUNTIME that is one of the project's
# extra runtimes (models.extra_runtimes.local) needs a barrier of its own: the acceptance of the project's provider does not count for it, and
# without one it is refused with runtime-barrier-missing (exit 1). (lib/provider.py require-barrier decides.)
barrier_guard() {
  local rc=0 prov=${3:-}
  [ -n "$prov" ] || prov=$(project_provider "${2:-}" "$1") || exit $?   # no default provider: a project with none for this surface is refused here (exit 2)
  pymod provider require-barrier "$prov" "$1" ${2:+--project "$2"} || rc=$?
  if [ "$rc" = 4 ]; then
    refuse runtime-barrier-missing name="$prov"
  fi
  [ "$rc" = 0 ] || exit "$rc"
}

# mem_index STORE: JSON lines {path,id} of every memory of a store (metadata only).
mem_index() {
  ant beta:memory-stores:memories list --memory-store-id "$1" --path-prefix / --view basic --max-items -1 </dev/null 2>/dev/null \
    | jq -c 'select(.type=="memory") | {path, id}'
}
# mem_dump STORE: JSON lines of every memory of a store, with content (QARGI_CANON_FIXTURE_DIR replaces the cloud in tests).
mem_dump() {
  if [ -n "${QARGI_CANON_FIXTURE_DIR:-}" ]; then cat "$QARGI_CANON_FIXTURE_DIR/$1.jsonl"; return; fi
  local out err why rc=0
  err=$(mktemp) || return 1
  out=$(ant beta:memory-stores:memories list --memory-store-id "$1" --path-prefix / --view full --max-items -1 </dev/null 2>"$err") || rc=$?
  why=$(grep -v '^[[:space:]]*$' "$err" | head -1 | cut -c1-160); rm -f "$err"
  # a failing list is not an empty store: status 1 and the reason on standard error
  [ "$rc" = 0 ] || { echo "${why:-the store list failed (status $rc)}" >&2; return 1; }
  jq -c 'select(.type=="memory") | {type, id, path, content, content_sha256}' <<<"$out"
}

# mem_exec_ops STORE PLAN_JSON: run a plan's steps ({ops: [move|create|update|marker]}) against a store, in order;
# stops at the first failure. canon.sh plans with Python and execute with this.
mem_exec_ops() {
  local store=$1 plan=$2 n=0 op f
  while IFS= read -r op <&3; do
    case $(jq -r .op <<<"$op") in
      move)
        ant beta:memory-stores:memories update --memory-store-id "$store" --memory-id "$(jq -r .id <<<"$op")" \
          --path "$(jq -r .to <<<"$op")" </dev/null >/dev/null 2>&1 || die "move failed: $(jq -r .from <<<"$op")";;
      create|marker|update)
        f=$(mktemp); jq -j .content <<<"$op" > "$f"
        if [ -n "$(jq -r '.id // empty' <<<"$op")" ]; then
          sha=$(jq -r '.sha // empty' <<<"$op"); pre=()
          [ -z "$sha" ] || pre=(--precondition "{type: content_sha256, content_sha256: \"$sha\"}")
          printf 'content: "@%s"\n' "$f" | ant beta:memory-stores:memories update --memory-store-id "$store" \
            --memory-id "$(jq -r .id <<<"$op")" "${pre[@]}" >/dev/null 2>&1 || { rm -f "$f"; die "update failed (changed meanwhile?): $(jq -r .path <<<"$op")"; }
        else
          printf 'content: "@%s"\n' "$f" | ant beta:memory-stores:memories create --memory-store-id "$store" \
            --path "$(jq -r .path <<<"$op")" >/dev/null 2>&1 || { rm -f "$f"; die "create failed: $(jq -r .path <<<"$op")"; }
        fi
        rm -f "$f";;
    esac
    n=$((n+1))
  done 3< <(jq -c '.ops[]' "$plan")
  echo "applied $n step(s)"
}

# mem_read STORE ID: the content of one memory.
mem_read() {
  ant beta:memory-stores:memories retrieve --memory-store-id "$1" --memory-id "$2" </dev/null 2>/dev/null | jq -r '.content // empty'
}

# res_name COMPONENT: the cloud resource name for the current $PROJECT and $ROLE.
res_name() {
  case $1 in
    environment) echo "$PROJECT-environment";;
    agent) echo "$PROJECT-$ROLE";;
    deployment) echo "$PROJECT-deployment-$ROLE";;
    *) return 1;;
  esac
}

# A temporary checkout can hold independent work even after its branch
# disappears. Only legacy retry may inspect and release a named checkout.
apply_checkout_guard() {
  local path
  [ -r "$DA_STATE" ] && [ -x "$DA_STATE" ] || fail "cannot inspect $DA_STATE for interrupted checkouts"
  for path in "$DA_STATE"/apply-wt."${1##*/}".*; do
    [ -e "$path" ] || [ -L "$path" ] || continue
    [ "$path" = "${2:-}" ] || refuse apply-checkout-remains path="$(refusal_text "$path")"
  done
}

# A path or ref can exceed the catalogue's one-line limit. Never turn a
# refusal into a renderer defect or print a shortened path as a command.
refusal_text() {
  if [[ -n $1 && ${#1} -le 200 && $1 != *[[:cntrl:]]* ]]; then printf '%s' "$1"
  else printf '%s' '(unprintable or too long)'; fi
}

die() { echo "qargi: $*" >&2; exit 1; }
# fail MESSAGE...: a failure that is not a rule (a tool that did not run, a file that cannot be written): the output and the exit status of die. tests/refusal-sites.txt
# counts the die calls that are not yet either this or a refusal, and the count may only go down.
fail() { echo "qargi: $*" >&2; exit 1; }
url_signed_in() { # URL
  local rc=0
  printf '%s' "$1" | python3 -I "$(dirname "$0")/attach.py" holds-sign-in || rc=$?
  case $rc in 0) return 0;; 3) return 1;; *) fail "whether the address of the repository holds a sign-in could not be told; nothing was done";; esac
}
# no_commit_why GIT OID -> for a caller that could not get the commit OID leads to (GIT is its function that runs git in the repository): `points at no commit`
# only when git reads every object on the way and the last one, a tree or a blob; else `cannot be read: REASON`, git's own reason in printable ASCII. An object that is
# corrupt or missing is thus never said to be of another kind, or a tag that is not there
no_commit_why() {
  local run=$1 oid=$2 end='' t='' why=''
  if end=$("$run" rev-parse -q --verify "$oid^{}" 2>/dev/null) && [ -n "$end" ]; then
    t=$("$run" cat-file -t "$end" 2>/dev/null) || t=''
    case $t in tree|blob) if "$run" cat-file "$t" "$end" >/dev/null 2>&1; then echo "points at no commit"; return 0; fi;; esac
    why=$(LC_ALL=C "$run" cat-file -p "$end" 2>&1 >/dev/null) || :
  fi
  [ -n "$why" ] || why=$(LC_ALL=C "$run" rev-parse -q --verify "$oid^{}" 2>&1 >/dev/null) || :
  [ -n "$why" ] || why=$(LC_ALL=C "$run" cat-file -p "$oid" 2>&1 >/dev/null) || :
  printf 'cannot be read: %s\n' "$(git_why "${why:-git gives no reason}")"
}
# git_why TEXT -> the last line of what git said, without its prefix, in printable ASCII and at most 300 characters (the reason comes last)
git_why() { printf '%s\n' "$1" | LC_ALL=C tr -c ' -~\n' '?' | sed -n '/[^ ]/h; ${g;s/^\(fatal\|error\|warning\): //;p;}' | cut -c1-300; }
# refuse CODE key=value...: a rule refused the verb. lib/refusals.json holds the rule, why it exists and the next step; lib/refusal.py prints the contract line
# (qargi-refusal/1 and a JSON object) and the human lines on standard error, and answers with the code's exit status (70 for a caller that is wrong: an unknown
# code or field, a value of the wrong type, a code that is not live). The verb, the project and the role of the line are the script's `verb` (or QARGI_VERB),
# PROJECT and QARGI_ROLE, as far as they are names. refuse exits with that status; run only on the refusal path (it starts python).
refuse() { _refusal refuse "$@"; exit $?; }
# notice CODE key=value...: the same message and next step from the catalogue as `qargi: note [CODE] ...`, with no contract line, and returns 0: for a verb that
# did its work and names a rule that will apply later. A caller that is wrong exits 70.
notice() { local rc=0; _refusal notice "$@" || rc=$?; [ "$rc" = 0 ] || exit "$rc"; }
_refusal() { # refuse|notice CODE key=value...
  local mode=$1; shift
  python3 -I "$QARGI_TOOL/lib/refusal.py" "$mode" --verb "${QARGI_VERB:-${verb:-}}" --project "${PROJECT:-}" --role "${QARGI_ROLE:-}" "$@"
}
# dry_stop HELPER: a dry run (QARGI_DRY=1, as `--dry-run` sets it; unset, empty and 0 are a normal run) changes nothing, so a helper that writes calls this first: reached in a dry run it is a
# defect of the verb, not a refusal, and exits 70 naming the helper, before it takes a lock or makes a file. Outside a dry run it returns at once.
dry_stop() {
  [ "${QARGI_DRY:-}" != 1 ] || { echo "qargi: defect: $1 was reached in a dry run (QARGI_DRY is set): a dry run changes nothing, so this path must not write" >&2; dry_void "$1"; }
}
# dry_void WHAT -> ends the dry run of a verb with 70. In a subshell exit ends only that: USR1 ends the verb, and where the caller blocks or ignores it (bash cannot undo that) the
# mark does, which g, ghq, the printers of a token and the exit trap read (dry_go). A missing mark voids the run too. It is not exported: a dry run inside this one has its own.
DRY_MARK='' DRY_TRAP=''
dry_void() {
  [ -z "$DRY_MARK" ] || { printf '%s\n' "$1" >> "$DRY_MARK" || rm -f -- "$DRY_MARK"; } 2>/dev/null
  [ -z "$DRY_TRAP" ] || [ "$BASHPID" = "$$" ] || kill -USR1 "$$" 2>/dev/null
  exit 70
}
dry_go() { [ -z "$DRY_MARK" ] || { [ -f "$DRY_MARK" ] && [ ! -s "$DRY_MARK" ]; } || exit 70; }
usage_die() { echo "qargi: $*" >&2; exit 2; }   # a usage error (unknown option, missing argument, a usage line): exit 2, as the manual page promises
need_val() { # OPTION "$#" -> exit 2 when a valued option is the last word: call it first in each valued branch of an option loop
  [ "$2" -ge 2 ] || { echo "qargi: $1 needs a value" >&2; exit 2; }
}
run_clean() { # DIR COMMAND...: runs a command in DIR without the project's cloud binding: a suite, a release check or a scrub must not see it
  local dir=$1; shift
  (cd "$dir" && env -u ANTHROPIC_PROFILE -u QARGI_CLOUD_WORKSPACE -u QARGI_CLOUD_PROJECT "$@") 7>&-
}
# The one matcher of attribution lines: qargi review check (scrub_in, lib/review.sh) reads a member's series with it and the finishing verbs (trailer_scan, lib/gitflow.sh)
# the commits no long-lived branch holds, under review.trailer_policy reject; both set SCRUB_EXTRA, the keys of review.reject_trailers, before the call.
# scrub_trailer_hit FILE -> prints "LINE:TEXT<TAB>WHY" for the first line of the commit message in FILE that the trailer policy rejects (the built-in two: a
# co-author and a generated-with trailer; then each key of review.reject_trailers, a trailer key of letters, digits and hyphens where * stands for any run of them),
# the line counted from the first line of the message; prints nothing when none is. A key that is no such thing is not guessed at: it is a hit that says so.
# Returns 1 when the message cannot be read, 2 when the keys cannot be read: grep reads the file (a here-string longer than a pipe goes through a temporary file,
# whose write can fail), its status 1 alone is "no match" and any other is a read that failed; jq reads the keys from a pipe, its status checked, and they are
# split in memory. A read that failed never means no trailer.
scrub_trailer_hit() {
  local hit k ere keys grc
  local -a kl=()
  [ -f "$1" ] && [ -r "$1" ] || return 1
  grc=0; hit=$(grep -inE -m1 '^[^[:alnum:]]*(co-authored-by[[:space:]]*:|generated[ -](with|by)([^[:alnum:]]|$))' -- "$1") || grc=$?
  case $grc in 0) printf '%s\treview.trailer_policy is reject\n' "$hit"; return 0;; 1) ;; *) return 1;; esac
  keys=$(set -o pipefail; printf '%s\n' "$SCRUB_EXTRA" | jq -r '.[]? | tostring' 2>/dev/null) || return 2
  local IFS=$'\n' -
  set -f
  # shellcheck disable=SC2206  # the split is the point: a line break is the only separator (IFS) and no pattern is expanded (set -f)
  kl=($keys)
  for k in ${kl[@]+"${kl[@]}"}; do
    if ! [[ $k =~ ^[A-Za-z0-9*-]+$ ]]; then printf '1:%s\treview.reject_trailers has an entry that is no trailer key\n' "$k"; return 0; fi
    ere=${k//\*/[A-Za-z0-9-]*}
    grc=0; hit=$(grep -inE -m1 "^[^[:alnum:]]*($ere)[[:space:]]*:" -- "$1") || grc=$?
    case $grc in 0) printf '%s\treview.reject_trailers names %s\n' "$hit" "$k"; return 0;; 1) ;; *) return 1;; esac
  done
  return 0
}
# scrub_first_lines TEXT -> the first three non-empty lines of TEXT on one line, joined with ' | ', control characters dropped, at most 300 characters
scrub_first_lines() {
  printf '%s\n' "$1" | LC_ALL=C tr -d '\000-\010\013-\037\177' | sed -e '/^[[:space:]]*$/d' | head -n 3 | awk 'NR > 1 {printf " | "} {printf "%s", $0}' | cut -c1-300
}

# Cloud verbs that create or drive a session need --asked "<what the user
# said>": the quote is stored in the tracker so the choice is auditable.
# Commands that call audit_log append their supplied request and approval words here.
audit_log() { # verb [detail]
  dry_stop audit_log
  local f=$DA_STATE/audit.log line rc=0
  # AUDIT_ORIGIN (set by the supervisor only) adds an origin field, so its lines can be told from the owner's
  line=$(jq -nc --arg t "$(now)" --arg v "$1" --arg d "${2:-}" --arg a "${ASKED:-}" --arg p "${APPROVED:-}" --arg n "${NESTED_SKIPPED:-}" --arg o "${AUDIT_ORIGIN:-}" \
    '{ts:$t, verb:$v, detail:$d, asked:$a, approved:$p, nested:($n != "")} + (if $o == "" then {} else {origin:$o} end)') || return 1
  # one whole line, appended under an exclusive flock on audit.log.lock beside the log (the python writers take the same lock); a flock
  # that failed (or is not installed) took no lock: say so and write nothing, as pid_lock does
  ( umask 077; lock_open9 "$f.lock"; flock 9 || exit 4; lock_ok 9 "$f.lock"; printf '%s\n' "$line" >> "$f" ) || rc=$?
  case $rc in
    0) ;;
    4) command -v flock >/dev/null 2>&1 || die "could not take the lock $f.lock: the flock command (util-linux) is not installed, so two writers of the audit log could not be kept apart; nothing was written"
       die "could not take the lock $f.lock: flock on $f.lock failed (does that directory's file system support locks?); nothing was written";;
    *) die "could not append to the audit log $f";;
  esac
  chmod 600 "$f" 2>/dev/null || true
}

# An approval applies to the plan the user saw: plans print a token (a hash of what
# would be done) and apply must be given that token. Calls nested inside an approved
# apply (provisioning seeding its stores) may skip it, through need_plan_nested alone.
# plan_token [--basis "LABELS" --verb VERB --target PROJECT:OBJECT]: the token of the plan on standard input (12 hex digits of its sha256). With --basis the plan is also kept in
# STATE/plans/TOKEN.json (lib/refusal.py; mode 600, seven days; nothing under QARGI_DRY=1) as the record qargi.plan/0 that `qargi plan show TOKEN` prints: line N takes the Nth word
# of LABELS and the lines after the last word belong to it, so a later need_plan can say which labels moved (a word given again for the next lines, as for a list that is in the
# middle of a plan, is one label to need_plan). A plan that is one printf of words, or of `|` fields, is one line with one word: the record splits the hashed text on a newline only. A word is `label` or `label:kind` (ref, path, name, sha, label or count;
# none is name, the conservative kind: a lead-chosen text). VERB is the verb as lib/commands.py names it (`release start`); the target is the project and the one object the verb
# acts on (a feature, a version, a branch): the call site says both, nothing is read off the command line. The token is the same with or without --basis, and it is always printed:
# a failure to keep the record (no temporary file, a copy that cannot be written, a target the record refuses) is a note on standard error, never a missing or a different token. A call missing its labels, --verb or --target is a usage error (exit 2, no token): every site gives them.
plan_token() {
  local tok
  [ "${1:-}" = --basis ] || { tok=$(sha256sum | cut -c1-12); dry_go; printf '%s\n' "$tok"; return; }
  [ $# -ge 2 ] || usage_die "plan_token --basis needs the labels: one word for each line of the plan"
  local labels=$2 pverb='' ptarget='' plan rc=0
  shift 2
  while [ $# -gt 0 ]; do
    case $1 in
      --verb) [ $# -ge 2 ] || usage_die "plan_token --verb needs a value"; pverb=$2; shift 2;;
      --target) [ $# -ge 2 ] || usage_die "plan_token --target needs a value"; ptarget=$2; shift 2;;
      *) usage_die "plan_token: unknown option $1";;
    esac
  done
  [ -n "$pverb" ] && [ -n "$ptarget" ] || usage_die "plan_token --basis needs --verb VERB and --target PROJECT:OBJECT: the record says what the plan is for"
  if ! plan=$(mktemp 2>/dev/null); then   # the token never depends on the record: with no file to keep it in, the token of the input is still printed
    echo "qargi: note: no temporary file could be made, so the plan is not kept and a stale token will not say what moved" >&2
    tok=$(sha256sum | cut -c1-12); dry_go; printf '%s\n' "$tok"
    return 0
  fi
  tok=$(tee "$plan" | sha256sum | cut -c1-12)   # the token is of the input itself: a copy that cannot be written (a full TMPDIR) loses the record, never the token (basis store refuses a file that does not hash to it)
  if [ "${QARGI_DRY:-}" != 1 ]; then
    QARGI_STATE=$DA_STATE python3 -I "$QARGI_TOOL/lib/refusal.py" basis store "$tok" "$labels" --verb "$pverb" --target "$ptarget" < "$plan" || rc=$?
    case $rc in
      0) ;;
      70) echo "qargi: note: the plan was not kept (the defect above); the token is the same, but a stale token will not say what moved" >&2;;   # the store is a reading aid: its failure never changes or removes the token
      *) echo "qargi: note: the basis of the plan could not be kept, so a stale token will not say what moved" >&2;;
    esac
  fi
  rm -f "$plan"
  dry_go
  printf '%s\n' "$tok"
}
need_plan() { # expected-token; the caller's --plan value is $PLAN_ARG; always checked, whatever the environment holds
  [ -n "${1:-}" ] || fail "internal error: no plan token to check; nothing was changed"   # an empty token is never a plan: an empty --plan must not equal it
  [ "${PLAN_ARG:-}" = "$1" ] && return 0
  local tokarg=() moved # the token is shown only when it is one (12 hex digits): a refusal never becomes a defect of the caller for it
  [[ $1 =~ ^[0-9a-f]{12}$ ]] && tokarg=("token=$1")
  [ -n "${PLAN_ARG:-}" ] || refuse plan-missing ${tokarg[@]+"${tokarg[@]}"}
  # the labels whose lines differ between the plan that was shown and this one, when both were planned with plan_token --basis
  moved=$(QARGI_STATE=$DA_STATE python3 -I "$QARGI_TOOL/lib/refusal.py" basis moved "$PLAN_ARG" "$1" 2>/dev/null) && [ -n "$moved" ] || moved=unrecorded
  refuse plan-stale "moved=$moved" ${tokarg[@]+"${tokarg[@]}"}
}
# member_call -> 0 when this call is a member's, 1 when it is the lead's, 2 when that cannot be told. A member started by `qargi local run` carries QARGI_MEMBER_RUN;
# one that works in the lead's own session (no local run) does not, so the call also counts as a member's when its current directory is in a run `qargi local prepare`
# made (the clone, OUT or the run directory: marshal_refs.in_member_run) or in the TMP the lead's registry names for a run. A test that cannot be made (a read of the
# registry, a TMP that cannot be resolved, a test that does not run) is 2, which the caller refuses (member_call_refuse): never the lead's on a doubt, and never a
# member's check passed on a read that failed. The in-run test answers "not in a run" with its own status, 10: python's own failures (an import or runtime
# error exits 1) are never read as that answer.
member_call() {
  local mrc=0 here t tmps
  local -a tl=() res=()
  [ -z "${QARGI_MEMBER_RUN:-}" ] || return 0
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 10)' "$QARGI_TOOL/lib" 2>/dev/null || mrc=$?
  case $mrc in 0) return 0;; 10) ;; *) return 2;; esac
  here=$(pwd -P 2>/dev/null) || return 2
  [ -f "$DA_STATE/local-runs.jsonl" ] || return 1
  # the TMPs of the registry, read whole first and split in memory (a here-string longer than a pipe goes through a temporary file, whose write can fail and
  # leave no TMP to compare): a read that fails is a test that cannot be made, never a registry with no TMP in it
  tmps=$(jq -Rr 'fromjson? | select(type == "object") | .tmpdir | strings | select(startswith("/"))' "$DA_STATE/local-runs.jsonl" 2>/dev/null) || return 2
  local IFS=$'\n' -
  set -f
  # shellcheck disable=SC2206  # the split is the point: a line break is the only separator (IFS) and no pattern is expanded (set -f)
  tl=($tmps)
  _readlinks res ${tl[@]+"${tl[@]}"} || res=()
  if [ "${#tl[@]}" = "${#res[@]}" ]; then
    for t in ${res[@]+"${res[@]}"}; do
      while [ "${t%$'\n'}" != "$t" ]; do t=${t%$'\n'}; done   # as $(...) below
      [ -n "$t" ] || return 2
      case $here in "$t"|"$t"/*) return 0;; esac
    done
    return 1
  fi
  # one that cannot be placed: each in turn, since a match before it is an answer
  for t in ${tl[@]+"${tl[@]}"}; do
    t=$(readlink -m -- "$t" 2>/dev/null) && [ -n "$t" ] || return 2
    case $here in "$t"|"$t"/*) return 0;; esac
  done
  return 1
}
# member_call_refuse VERB: the refusal of a call member_call cannot classify (status 2); nothing was done
member_call_refuse() { fail "$1: cannot tell whether this call is a member's or the lead's (the lead's registry of runs or its TMP directories cannot be read): nothing was done"; }
# lead_apply VERB: an apply that no owner's words stand before is the lead's: a member's call is refused (member-lead-verb, exit 2), and so is one that cannot be told from a
# member's. The guard of a runtime refuses these verbs too, but not every member has one.
lead_apply() {
  local mc=0
  member_call || mc=$?
  case $mc in 1) return 0;; 0) QARGI_VERB=$1; echo "qargi: $1 is the lead's, and this is a member run; nothing was changed" >&2; refuse member-lead-verb;; *) member_call_refuse "qargi $1";; esac
}
# need_go_plan TOKEN VERB: the check of an apply of class go (lib/approvals.json): the token of the plan, as need_plan checks it, and no words of the owner. Words that are given
# are taken and go into the audit line; without them the line has none.
need_go_plan() {
  lead_apply "$2"
  need_plan "$1"
}
# push_answer_token NAME PATH VERB: the plan token of a widening of the push answers of the project NAME (lib/gated_answers.py PUSH_ANSWERS) by qargi project
# VERB of PATH. Standard input holds the eight rows of `gated_answers.py push-changed` (PATH<TAB>OLD<TAB>NEW<TAB>KIND); the token covers the project, the path
# and, of each row, the answer and its old and new value: the rows the plan shows. Another value, a narrowing moved in or a stored value changed meanwhile
# give other rows and another token
push_answer_token() {
  { printf '%s\n%s\n' "$1" "$2"; cut -f1-3; } | plan_token --basis "project:name path:name push-answers:name" --verb "project $3" --target "$1:$2"
}
phrase_in() { # PHRASE WORDS: succeeds when WORDS carry PHRASE as words, in any letter case and with any blanks between them; a hyphen and an underscore are part of a word, so
  # "xphrase", "phrase-x" and "x-phrase" do not carry "phrase" (the phrase of a run option, the reads phrase of a runtime)
  [ -n "${1:-}" ] || return 1       # an empty phrase is never carried
  python3 -I -c 'import re, sys
words = " ".join(sys.argv[2].lower().split())
sys.exit(0 if re.search(r"(?<![\w-])" + re.escape(sys.argv[1]) + r"(?![\w-])", words) else 1)' "$1" "${2:-}"
}
need_plan_nested() { # as need_plan, but a call nested in an approved apply (QARGI_NESTED set) skips the check; canon apply only
  [ -z "${QARGI_NESTED:-}" ] || { NESTED_SKIPPED=1; return 0; }   # the audit line says "nested" only when the check was skipped
  need_plan "$1"
}

need_asked() {
  audit_log "asked:${verb:-cmd}" "${NAME:-${ARG:-}}"
  [ -n "${ASKED:-}" ] || die "cloud verbs need --asked \"<the user's request that names this cloud instance>\"; cloud is never chosen automatically"
}

# The locks of the shell code. lock_open FD PATH opens a lock without following a link and without blocking, checks the open file, and leaves it on
# descriptor FD; the caller takes flock FD on it as before, then calls lock_ok FD PATH, which checks it again and that PATH still names the file it holds
# locked, before the critical section. The checks read the open descriptor with python3's fstat (the type, the owner and the link count as numbers) and
# the name with lstat, never what a stat command prints: GNU stat's %F is translated in a non-English locale (a valid lock read as another kind of file
# there), and another platform's stat has other options and output.
# lock_check FD PATH -> one word: ok (descriptor FD is open on a regular file of this user with one name, and PATH, not followed, names that file), type
# (not such a file: a FIFO, a directory, a second name of another file), gone (the file has no name left, or PATH names another file or nothing: renamed
# over, removed and made again) or unread (the descriptor cannot be read, or python3 did not run)
lock_check() {
  python3 -I -c 'import os, stat, sys
fd, p = int(sys.argv[1]), sys.argv[2]
try:
    st = os.fstat(fd)
except OSError:
    sys.exit(print("unread"))
if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink > 1:
    print("type")
elif st.st_nlink == 0:
    print("gone")
else:
    try:
        lt = os.lstat(p)
    except OSError:
        lt = None
    print("ok" if lt is not None and (lt.st_dev, lt.st_ino) == (st.st_dev, st.st_ino) else "gone")' "$1" "$2" 2>/dev/null || echo unread
}
# lock_held FD PATH -> status 0 when PATH (not followed) still names the regular file open on descriptor FD (lock_check ok)
lock_held() { [ "$(lock_check "$1" "$2")" = ok ]; }
# lock_ok FD PATH: lock_check FD PATH is ok, else the verb ends with nothing done. After flock FD a PATH that no longer names the
# file it holds is refused: a second writer that opened the new file would hold a lock of its own beside this one.
lock_ok() {
  case $(lock_check "$1" "$2") in
    ok) ;;
    type) fail "the lock $2 is not a regular file of this user with one name; nothing was done";;
    gone) fail "the lock $2 was replaced or removed after it was opened, so it is not the file that is locked; nothing was done";;
    *) fail "cannot read the lock $2; nothing was done";;
  esac
}
# lock_open FD PATH: the lock PATH (made, mode 600 under the umask, when missing) opened for appending, so the open never truncates it, on descriptor FD
# (one digit) of the calling shell; run it in the shell that holds the lock. A shell redirection follows a symbolic link and blocks on a FIFO with no
# reader, so a python3 helper opens PATH (O_WRONLY|O_APPEND|O_CREAT|O_NOFOLLOW|O_NONBLOCK) and checks the open file: a symbolic link there, a FIFO, a
# device, a directory or a file that is not a regular file of this user with one name is refused at once. The helper keeps that file open while the
# shell opens /proc/PID/fd/N of it, which names the file the helper holds and never PATH again, then exits (the handshake of lc_lock); the shell's
# descriptor is checked to be that file (test -ef, no process), and the caller's lock_ok under flock checks it again, by name. A refusal ends the shell before anything is written. With no flock command
# it opens nothing and returns 4: the caller's flock FD then fails, and the caller says that flock is not installed, as it always did.
lock_open() {
  local fd=$1 p=$2 lo_read lo_write lo_pid st pid n dev ino rc=0
  local -a QARGI_LOCK_OPEN
  local QARGI_LOCK_OPEN_PID
  [[ $fd =~ ^[0-9]$ ]] || fail "internal error: lock_open takes a descriptor 0 to 9, not $fd"
  command -v flock >/dev/null 2>&1 || return 4
  coproc QARGI_LOCK_OPEN { exec python3 -I -c 'import errno, os, stat, sys
p = sys.argv[1]
try:
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
except OSError as e:
    try:
        st = os.lstat(p)
    except OSError:
        st = None
    link = e.errno == errno.ELOOP or (st is not None and stat.S_ISLNK(st.st_mode))
    print("link" if link else "type" if st is not None and not stat.S_ISREG(st.st_mode) else "err", flush=True)
else:
    st = os.fstat(fd)
    ok = stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
    print("ok %d %d %d %d" % (os.getpid(), fd, st.st_dev, st.st_ino) if ok else "type", flush=True)
sys.stdin.buffer.read(1)' "$p"; }
  lo_pid=$QARGI_LOCK_OPEN_PID lo_read=${QARGI_LOCK_OPEN[0]} lo_write=${QARGI_LOCK_OPEN[1]}
  read -r st pid n dev ino <&"$lo_read" || st=''
  if [ "$st" = ok ] && [[ $pid =~ ^[0-9]+$ && $n =~ ^[0-9]+$ && $dev =~ ^[0-9]+$ && $ino =~ ^[0-9]+$ ]]; then
    eval "exec $fd>>\"/proc/$pid/fd/$n\"" && [ "/proc/self/fd/$fd" -ef "/proc/$pid/fd/$n" ] || rc=1   # the file the helper holds (test's own stat: no process)
  else rc=1; fi
  exec {lo_write}>&-   # the helper reads to the end of its input and exits, on an error too
  exec {lo_read}<&-
  wait "$lo_pid" || rc=1
  case $st in
    link) fail "the lock $p is a symbolic link; nothing was done";;
    type) fail "the lock $p is not a regular file of this user with one name; nothing was done";;
    ok) [ "$rc" = 0 ] || fail "could not open the lock $p; nothing was done";;
    *) fail "could not open the lock $p; nothing was done";;
  esac
}
# lock_open9 PATH: lock_open 9 PATH, the descriptor of the subshells that hold a lock for a write
lock_open9() { lock_open 9 "$1"; }
# json_update FILE JQ_FILTER [jq args...]: atomic, locked in-place update. Under the lock FILE.lock, jq's whole output is taken and written by the checked
# writer (lib/packs_render.py write_whole): a temporary file .qargi-*.tmp in the directory of FILE, written, synced and given the owner, group, mode and
# extended attributes (the access ACL among them) of FILE, then renamed over the name FILE, the name the lock is taken for: a symbolic link there is
# replaced, never written through. A step that fails (the lock, jq, the write) says so and leaves FILE as it was and no temporary file; the status is then
# not 0. The lock is opened by lock_open9, so the open never truncates it, follows no link and never blocks, and it must be a regular file of this user with
# one name: a symbolic link there, a FIFO, or a second name of another file, is refused before anything is written, and so is a lock that no longer names
# the file flock holds (lock_ok after the flock).
json_update() {
  dry_stop json_update
  local file=$1 filter=$2; shift 2
  (
    lock_open9 "$file.lock"
    flock 9 || { echo "qargi: could not take the lock $file.lock; $file is as it was" >&2; exit 1; }
    lock_ok 9 "$file.lock"
    python3 -I -c 'import os, subprocess, sys
sys.path.insert(0, sys.argv[1])
import packs_render as PR
f = sys.argv[2]
try:
    r = subprocess.run(["jq"] + sys.argv[4:] + [sys.argv[3], f], stdout=subprocess.PIPE)
except OSError as e:
    sys.exit("qargi: could not update %s (jq did not run: %s): it is as it was" % (f, e.strerror or e))
if r.returncode:
    sys.exit("qargi: could not update %s (jq ended with %d): it is as it was" % (f, r.returncode))
try:
    PR.write_whole(f, r.stdout, None if os.path.exists(f) else 0o600)
except OSError as e:
    sys.exit("qargi: could not write %s (%s): it is as it was" % (f, e.strerror or e))' "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" "$file" "$filter" "$@"
  )
}

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# need_repo_url PROJECT VERB: for a verb that hands the repository to a cloud agent or asks its host about it, before it calls either. A name with no stored
# answers passes: the verb says that itself.
need_repo_url() {
  if jq -e '.repo.url == ""' "$DA_CONF/projects/$1.json" >/dev/null 2>&1; then refuse project-no-url verb="$2" project="$1"; fi
}

# A cloud call that fails on an expired login should say so.
ant_ok() {
  ant auth status >/dev/null 2>&1 || die "ant is not logged in (run: ant auth login${QARGI_CLOUD_PROJECT:+, or: qargi cloud login $QARGI_CLOUD_PROJECT})"
  # a project bound to a workspace (qargi cloud): the profile in use must still reach it, so nothing lands in another one
  if [ -n "${QARGI_CLOUD_WORKSPACE:-}" ]; then
    [ "$(python3 -I "$(dirname "${BASH_SOURCE[0]}")/cloud.py" workspace "${ANTHROPIC_PROFILE:-default}" 2>/dev/null)" = "$QARGI_CLOUD_WORKSPACE" ] \
      || die "ant profile ${ANTHROPIC_PROFILE:-?} does not reach workspace $QARGI_CLOUD_WORKSPACE, which project ${QARGI_CLOUD_PROJECT:-?} is bound to: qargi cloud check ${QARGI_CLOUD_PROJECT:-}"
  fi
}

inst_get() { jq -e --arg n "$1" '.[$n]' "$REG" 2>/dev/null || die "no instance named $1 (see: list)"; }

# newest idle session of an instance, or empty
inst_idle_session() {
  jq -r --arg n "$1" '[to_entries[] | select(.value.instance==$n and .value.status=="idle" and (.value.closed_at==null))]
    | sort_by(.value.created) | last | .key // empty' "$TRK"
}

# Why a session went idle. The session object has no stop_reason; the reason is on the session.status_idle events
# (the thread_status_idle ones are per thread and ignored). Prints {type, event_ids} of the last one, or nothing.
idle_stop() { # sid
  ant beta:sessions:events list --session-id "$1" --max-items -1 </dev/null 2>/dev/null \
    | jq -sc '[.[] | if type == "array" then .[] else . end | select(.type == "session.status_idle" and .stop_reason.type != null)]
        | sort_by(.processed_at) | last // empty | {type: .stop_reason.type, event_ids: (.stop_reason.event_ids // null)}'
}

# Refresh one tracker row from the API. stop_reason is the type of the last session.status_idle event while the
# session is idle (end_turn, requires_action, retries_exhausted, budget_reached) and empty otherwise; stop_event_ids
# are the events a requires_action waits on. qargi stop also ends with end_turn: see interrupt_sent_at.
# TRK_STOP: that type, written or not.
# Status 1: the session could not be read; 2: the row could not be written, and json_update said why.
# shellcheck disable=SC2034  # read by watch.sh
trk_refresh() {
  local sid=$1 s stop=''
  TRK_STOP=''
  s=$(ant beta:sessions retrieve --session-id "$sid" 2>/dev/null) || return 1
  [ "$(jq -r .status <<<"$s")" != idle ] || stop=$(idle_stop "$sid")
  TRK_STOP=$(jq -r --argjson stop "${stop:-null}" '$stop.type // .stop_reason.type // empty' <<<"$s")
  json_update "$TRK" '.[$s] += {status: $st.status, stop_reason: ($stop.type // $st.stop_reason.type // null), stop_event_ids: ($stop.event_ids // null),
      last_seen: $t, last_processed_at: ($st.updated_at // null), list_cost: ($st.usage.list_cost.amount // null)}' \
    --arg s "$sid" --arg t "$(now)" --argjson st "$s" --argjson stop "${stop:-null}" || return 2
}
trk_need() { # SID: trk_refresh, and the verb ends here when the row is not current
  local rc=0
  trk_refresh "$1" || rc=$?
  case $rc in
    0) ;;
    2) fail "the state of session $1 could not be stored in $TRK, so nothing more was done";;
    *) fail "cannot read session $1";;
  esac
}

cred_file() { # project -> expanded credential file path, or empty
  local f; f=$(jq -r '.repo.credential_file // ""' "$DA_CONF/projects/$1.json" 2>/dev/null)
  [ -z "$f" ] || printf '%s' "${f/#\~/$HOME}"
}

# git environment that authenticates over https with the token and nothing else.
# Sets GIT_ASKPASS to lib/askpass.sh, which reads the file named by QARGI_ASKPASS_FILE at call time (the token is never in argv, and no
# helper file is made, so there is nothing to clean up).
git_auth_env() { # credential-file -> exports for the caller's subshell
  export QARGI_ASKPASS_FILE=$1 GIT_ASKPASS=$QARGI_TOOL/lib/askpass.sh GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_SSH_COMMAND=false
}
# git_common DIR -> the ref journal's repo key, shared by every worktree and the bare repository if there is one.
git_common() {
  local c
  [ -n "$1" ] && c=$(git -C "$1" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  readlink -f -- "$c"
}
# journal_old_keys DIR -> a JSON array (for jq --argjson rs) of the keys of the older form that belong to the repository of DIR: the resolved paths of its
# work trees, each proven one of this repository now, which the writers wrote as repo before the journal was keyed by
# git_common; [] when there is none, and when DIR's common directory cannot be resolved (1). lib/journal_keys.py decides; every reader of the journal
# passes the array with the common directory to JOURNAL_REPO_JQ. A path that is gone or cannot be proven a work tree of this repository is not in it.
journal_old_keys() {
  local k
  [ -n "${1:-}" ] && k=$(python3 -I "$QARGI_TOOL/lib/journal_keys.py" old "$1" 2>/dev/null) && [ -n "$k" ] || { echo '[]'; return 1; }
  printf '%s\n' "$k"
}
# the jq function every reader of the ref journal tests a line with: repo_here($r; $rs) holds when the line's repo is $r, the common directory (git_common,
# "" for none: then no line holds), or one of $rs, the keys of the older form (journal_old_keys)
# shellcheck disable=SC2034  # read by the scripts that source this file (local.sh, gitflow.sh, ref.sh)
JOURNAL_REPO_JQ='def repo_here($r; $rs): .repo as $x | $r != "" and ($x == $r or any($rs[]; . == $x));'
# url_key URL -> the one spelling of a repository URL that the ref journal records and `local verify` compares: https://HOST/PATH with
# no user or password, no trailing / and no .git (git@HOST:PATH and ssh://git@HOST/PATH give the same); a local path stays a path
url_key() {
  local u=$1 h
  case $u in '') return 0;; /*) u=${u%/}; printf '%s\n' "${u%.git}"; return 0;; *://*) u=${u#*://};; *:*) u=${u/:/\/};; esac
  h=${u%%/*}; u=${u#"$h"}; h=${h##*@}; u=${u%/}
  printf 'https://%s%s\n' "$h" "${u%.git}"
}

# The system prompt of a cloud agent of ROLE: the cloud preamble (names the role), the agent
# contract (contract/), and the role's instructions (roles/<role>/ROLE.md, the same text a local member's task block carries), or for the lead its contract. Provisioning and refresh-prompt
# build it the same way, so an agent can always be brought back in line with the tool.
# The teams of a project as text for the lead's prompt: members, bases, scopes, standards,
# rounds and budget, so a lead started from the console needs only a task.
lead_teams_block() { # project
  local f=$DA_CONF/projects/$1.json
  [ -f "$f" ] || return 0
  jq -r '. as $c
    | "\n# Teams of project \($c.project)\nRepository: \($c.repo.url). Branches no member may touch: \($c.repo.long_lived | join(", ")).\n"
    + ($c.teams | to_entries | map(
        "\n## Team \(.key)\nMembers (start in this order): \(.value.members | join(", ")). At most \(.value.max_rounds // 2) revise rounds. Budget \(.value.budget_cents // $c.budget_cents) cents.\n"
        + "Base branch per member: " + (.value.members | map("\(.) = \($c.roles[.].base)") | join("; ")) + "  (@dispatcher: the branch the person who started you names).\n"
        + "Each member: CLONE /workspace/<role>, OUT_PREFIX <role>--, SCOPE as below (none = the whole task).\n"
        + "Scopes: " + ((.value.scopes // {}) | if length == 0 then "none" else (to_entries | map("\(.key): \(.value | join(", "))") | join("; ")) end) + "\n"
        + "Standards for the reviewer: " + ((.value.standards // []) | if length == 0 then "none" else join(", ") end) + "\n") | join(""))
    + "\n# Push\n" + (if (($c.lead.push.cloud // "none") == "branches") then
        "You may create branches named \($c.lead.push.branch_pattern // "agent/*") and push to them, and open pull requests, with the GitHub tools you have. Carry each member\u0027s commits one at a time with their messages, so the series stays reviewable. Merging a pull request and creating a release are asked of the person by the platform: request them only after the reviewer\u0027s verdict is accept and the person has told you to, and never work around a refusal. Never push any other branch or a tag, never delete a branch, never force-push. Members never push and you never tell them to.\n"
      else "You never push. Members never push. Deliver patches; the coordinator who dispatched you applies and publishes them.\n" end)
    + "\nIf the first message is a plain task rather than a TEAM brief, use the only team above (or ask which), build the entry of each member from these definitions, ask for the base branch if it is @dispatcher, and proceed.\n"' "$f"
}

# tools_off ROLE PROJECT_JSON: the built-in tools a cloud role does not get (roles.<role>.tools_off overrides the default).
tools_off() {
  local d='web_search web_fetch edit write'; [ "$(instance_class "$1")" != write ] || d='web_search web_fetch'   # any class but write: no edit, no write
  if [ -f "$2" ] && jq -e --arg r "$1" '.roles[$r].tools_off' "$2" >/dev/null 2>&1; then jq -r --arg r "$1" '.roles[$r].tools_off | join(" ")' "$2"; else echo "$d"; fi
}

# The directory that holds provision/, contract/ and skills/: the one above lib/, in the checkout and in an installed copy alike.
prompt_root() {
  echo "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.."
}

# cloud_contract CLASS [PROJECT]: the member contract of a cloud prompt: the core (core.md), the part of the class (write.md or read-only.md: a class
# that is neither gets the read-only part, as instance_class reads an unknown class), then the contract addenda of the runtime the
# project uses on the cloud surface (resources.contract_addenda of its definition: its own rules about its surface, which the neutral contract
# does not name). Without a project, or for a project with no cloud provider set, there is no addendum: no runtime is ever assumed. A project whose
# cloud provider is set but does not resolve, and a runtime whose addenda cannot be read (a file missing, not text, a library pack changed since it was
# sealed), fail the prompt rather than leaving them out. So does a core or a class part that cannot be read: each read is checked on its own, so the
# status of a later one never hides it.
cloud_contract() { # class [project]
  local ct prov part='read-only'; ct=$(prompt_root)/contract
  [ "$1" != write ] || part='write'
  shift
  cat "$ct/core.md" || return 1
  echo
  cat "$ct/$part.md" || return 1
  prov=$(project_provider_if_set "${1:-}" cloud) || { echo "qargi: the prompt of a cloud agent of project ${1:-} cannot be made: its cloud provider does not resolve, so the contract addenda of its runtime would be left out" >&2; return 1; }
  [ -n "$prov" ] || return 0
  pymod provider addenda "$prov" cloud
}

agent_prompt() { # role [project]
  local root; root=$(prompt_root)
  local tpl=$root/provision/templates rs=$root/provision/role-seeds/$1
  # a base (worker, reviewer) is a role-neutral agent: the role text comes with each session, so the agent itself holds only a short fallback
  if is_base "$1"; then cat "$tpl/base-system.md"; return 0; fi
  sed "s/{{ROLE}}/$1/g" "$tpl/cloud-preamble.md"
  # the lead delegates and reports; the worker contract (patches, clones) is the members' own
  [ "$1" = lead ] || cloud_contract "$(instance_class "$1")" "${2:-}" || return 1
  local rd; if rd=$(role_dir "$1"); then echo; cat "$rd/ROLE.md"; fi
  [ ! -f "$rs/contract.md" ] || cat "$rs/contract.md"
  [ "$1" != lead ] || [ -z "${2:-}" ] || lead_teams_block "$2" || return 1
}

# The hashes that say whether a cloud agent's prompt is out of date, with no cloud call. sha is the hash of the whole
# rendered prompt (what refresh-prompt would push); skill is the hash of the files that change most, the contract as the prompt carries it
# (cloud_contract: the core and the class part of contract/ and the cloud runtime's addenda) and the role text (roles/<role>/ROLE.md). Prints {sha, skill}.
prompt_stamp() { # role project
  # the prompt and the contract are rendered into variables first (a trailing x keeps the final newlines for the hash): a pipeline inside $(...)
  # cannot report the status of its first stage, and the hash of a partial prompt (an addendum that cannot be read) must never be recorded
  local p c sha k
  p=$(agent_prompt "$1" "$2" && printf x) || return 1; p=${p%x}
  c=$({ cloud_contract "$(instance_class "$1")" "$2" || exit 1; cat "$(role_dir "$1" 2>/dev/null)/ROLE.md" 2>/dev/null; true; } 2>/dev/null && printf x) || return 1; c=${c%x}
  sha=$(printf '%s' "$p" | sha256sum | cut -c1-16); k=$(printf '%s' "$c" | sha256sum | cut -c1-16)
  jq -nc --arg s "$sha" --arg k "$k" '{sha: $s, skill: $k}'
}

# prompt_state INSTANCE: current | stale skill | stale prompt | unknown | unrendered | none. Compares the prompt rendered now with the
# hash recorded when the agent was provisioned or last refreshed. A registry entry with no hash is unknown, never stale; one whose prompt
# cannot be rendered now (stored answers that cannot be read) is unrendered; a local instance has no cloud prompt, and a name whose role is
# gone has none to render (none).
prompt_state() {
  local n=$1 rec old oldk cur
  rec=$(jq -c --arg n "$n" '.[$n] // empty' "$REG" 2>/dev/null)
  [ -n "$rec" ] && [ "$(jq -r .location <<<"$rec")" = cloud ] || { echo none; return 0; }
  valid_project "${n%%-*}" && valid_role "${n#*-}" || { echo none; return 0; }
  old=$(jq -r '.prompt.sha // empty' <<<"$rec"); oldk=$(jq -r '.prompt.skill // empty' <<<"$rec")
  [ -n "$old" ] || { echo unknown; return 0; }
  cur=$(prompt_stamp "${n#*-}" "${n%%-*}") || { echo unrendered; return 0; }
  if [ "$(jq -r .sha <<<"$cur")" = "$old" ]; then echo current
  elif [ -n "$oldk" ] && [ "$(jq -r .skill <<<"$cur")" != "$oldk" ]; then echo "stale skill"
  else echo "stale prompt"; fi
}

# prompt_record INSTANCE: remember the hashes of the prompt the cloud agent now has (provisioned or refreshed).
prompt_record() {
  local n=$1 st
  st=$(prompt_stamp "${n#*-}" "${n%%-*}") || return 0
  ! jq -e --arg n "$n" --argjson p "$st" 'has($n) and (.[$n].prompt | type == "object" and del(.at) == $p)' "$REG" >/dev/null 2>&1 || return 0
  json_update "$REG" 'if has($n) then .[$n].prompt = ($p + {at: $t}) else . end' --arg n "$n" --argjson p "$st" --arg t "$(now)"
}

# applied_line RUN BRANCH BASE TIP (a reg_rewrite FN): the run's line gets applied_tip. The gate of the merges reads it: this line outlives `local clean`.
applied_line() {
  local r
  case $line in *"${1##*/}"*) ;; *) return 0;; esac
  r=$(_reg_run_of)
  [ -n "$r" ] && [ "$(readlink -m -- "$r" 2>/dev/null)" = "$1" ] || return 0
  line=$(jq -c --arg b "$2" --arg f "$3" --arg t "$4" '.applied_tip = {branch: $b, base: $f, tip: $t}' <<<"$line") && hit=1
}
# done_check DONE REPO BASE [SCOPE...]: refuses a DONE that is no command line with real command words (the rules: taskblock_check in local.sh)
done_check() {
  local done=$1 repo=$2 base=$3 s p ok w0 tw first; shift 3
  [ -n "$done" ] || usage_die "the task needs --done COMMAND: the check that says the task is done, as a command (make test, bash tests/x.sh)"
  case $done in *$'\n'*) usage_die "--done is one command line, not several lines: put them in a script and give its path";; esac
  bash -n -c "$done" >/dev/null 2>&1 || usage_die "--done '$done' is not a command line: bash cannot parse it (it reads as prose)"
  tw=$(python3 -I "$(dirname "$0")/done_words.py" "$done" 2>/dev/null) || fail "could not read the --done line: python3 is needed to check it"
  [ -n "$tw" ] || usage_die "--done '$done' is not a command: it has no command word"
  first=1
  while IFS= read -r w0; do
    case $w0 in
      *'$'*|*'`'*) ;;   # a variable or a substitution as the command word: there is nothing to look up
      */*)
        if [ -n "$first" ]; then   # a later command may follow a cd, so only the first one is looked up
          p=${w0#./}; ok=''
          case $w0 in
            /*) [ -f "$w0" ] && ok=1;;
            *) if [ -z "$repo" ]; then ok=1
               else
                 git -C "$repo" cat-file -e "refs/heads/$base:$p" 2>/dev/null && ok=1
                 for s in "$@"; do
                   s=${s#./}; s=${s%/}
                   # shellcheck disable=SC2053  # a --scope path may be a glob
                   if [ "$p" = "$s" ] || [[ $p == "$s"/* ]] || [[ $p == $s ]]; then ok=1; fi
                 done
               fi;;
          esac
          [ -n "$ok" ] || usage_die "--done '$done' is not a command: $w0 is not an existing script (it is not a file of $base, nor under a --scope path)"
        fi;;
      *) type -P -- "$w0" >/dev/null || compgen -b -- "$w0" | grep -qxF -- "$w0" || compgen -k -- "$w0" | grep -qxF -- "$w0" \
           || usage_die "--done '$done' is not a command: $w0 is not an executable, a shell builtin or an existing script (it reads as prose)";;
    esac
    first=''
  done <<<"$tw"
  ! python3 -I "$(dirname "$0")/done_words.py" --joined "$done" \
    || echo "qargi: note: the --done line joins commands with ';': only the last one's exit status counts. Join them with && or start with set -e;" >&2
  ! python3 -I "$(dirname "$0")/done_words.py" --piped "$done" \
    || echo "qargi: note: the --done line has a pipe: only the exit status of its last command counts. Start with set -o pipefail;" >&2
}
