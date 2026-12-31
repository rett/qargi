# shellcheck shell=bash disable=SC2034
# Fixture library of the check-record/1 conformance suite (see README.md). Sourced by run.sh (in the process that runs one fixture) and by
# the groups/*.sh files; it has no side effect when sourced, only functions and constants. The variables it sets (REPO, L, KEY, B0, S1,
# RC, OUT, WORD ...) are the interface of the group files, so SC2034 (assigned but unused) is off for the whole file.
#
# A fixture is a function fx_<ID> in groups/<letter>.sh. It runs in its own scratch directory in a fresh bash (set -u, no set -e), with
# the isolation of fixtures-plan section 1, and ends in one of four ways: it returns 0 (ok), calls fail WHY (not ok), skip WHY, or
# unscored WHY. A non-zero return status counts as not ok.

: "${CR_DIR:=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
: "${CR_KEYS:=$CR_DIR/keys}"
: "${CR_VERIFY:=$CR_DIR/verify-record.py}"
: "${CALLN:=0}"
: "${FX_SANDBOXED:=1}"
: "${FX_NOHOOK:=}"
: "${FX_TRUST:=}"

# The built-in profiles of spec 6.4 and the harness profile fix (fixtures-plan section 1).
SHA_NONE=e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe
SHA_DEFAULT=aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac
SHA_FIX=569d11e4ea606c12f78748ccbcaf9352c45a6117594cdbc477d2d0b42c8674a3
FIX_NAMES=(FIX_CACHE FIX_GID FIX_GONE FIX_HARNESS_PID FIX_HOME FIX_KEY FIX_LEDGER FIX_PORT FIX_PROFILES FIX_REPO FIX_SECRET FIX_SOCK FIX_T1 FIX_T2 FIX_T3 FIX_UID)

# ---- the end of a fixture ---------------------------------------------------------------------------------------------------------

# fx_result STATE KIND TEXT: the first call wins (the file is created exclusively), so a fail inside $(...) still counts.
fx_result() {
  [ -n "${CR_RESFILE:-}" ] || return 0
  local text=${3:-}
  text=${text//$'\t'/ }; text=${text//$'\n'/; }
  ( set -o noclobber; printf '%s\t%s\t%s\n' "$1" "$2" "$text" > "$CR_RESFILE" ) 2>/dev/null || :
}
# fx_die: end the fixture at once, also when called inside a subshell (the main shell has a TERM trap that exits).
fx_die() { kill -TERM "${FX_PID:-$$}" 2>/dev/null || :; exit 1; }
fail() { fx_result notok - "$*"; fx_die; }
# skip WHY: a precondition of the fixture is missing (a tool, a uid). Counts toward "conformant without sandbox" in groups Z and T and in
# every fixture that uses a sandbox profile (the R1 erratum, ERRATA.md), unless the fixture called fx_unsandboxed first or is C02 or T24.
skip() { if [ "${FX_SANDBOXED:-1}" = 1 ]; then fx_result skip plain "$*"; else fx_result skip plain0 "$*"; fi; fx_die; }
# skip_cap WHY: the sandbox capability is missing (namespaces, an overlay bind). Always counts toward "conformant without sandbox".
skip_cap() { fx_result skip cap "$*"; fx_die; }
# skip_na WHY: not applicable on this host by design (uid 0 for a fixture that needs a normal user, and the reverse). Never counts.
skip_na() { fx_result skip na "$*"; fx_die; }
# unscored WHY: the observation of a fixture that is not scored (P04, T19, X05). It ends the fixture as ok whatever it saw.
unscored() { fx_result ok - "not scored: $*"; fx_die; }
# fx_unsandboxed: this fixture never runs a step under a sandbox profile (every call is --sandbox none, or it makes no run).
fx_unsandboxed() { FX_SANDBOXED=0; }
# nohook [all|key|audit]: the fixture plants or damages records on purpose; skip the post-fixture hook of that kind.
nohook() { FX_NOHOOK=${1:-all}; }
note() { printf 'note: %s\n' "$*" >&2; }
need_cmds() { local c; for c in "$@"; do command -v "$c" >/dev/null 2>&1 || skip "$c is not installed"; done; }
is_root() { [ "$(id -u)" = 0 ]; }

# ---- probes -------------------------------------------------------------------------------------------------------------------------

cr_first_line() { local s=${1%%$'\n'*}; printf '%s' "${s:0:160}"; }
# cr_probe: sets and exports CR_NS_OK and CR_OVL_OK (1 or 0) with CR_NS_WHY and CR_OVL_WHY (the first line of the probe's stderr).
# The namespace probe is a real bwrap run (or, with no bwrap, a real unshare); the overlay probe is a real overlay bind under bwrap
# (R1 erratum: never a version string). CR_FORCE_NS and CR_FORCE_OVERLAY (0 or 1) override a probe, for testing the skip path.
cr_probe() {
  [ -n "${CR_NS_OK:-}" ] && [ -n "${CR_OVL_OK:-}" ] && return 0
  local t err rc
  if [ -n "${CR_FORCE_NS:-}" ]; then
    CR_NS_OK=$CR_FORCE_NS; CR_NS_WHY="forced by CR_FORCE_NS=$CR_FORCE_NS"
  elif command -v bwrap >/dev/null 2>&1; then
    err=$(bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --proc /proc --dev /dev true 2>&1 </dev/null); rc=$?
    if [ "$rc" = 0 ]; then CR_NS_OK=1; CR_NS_WHY=; else CR_NS_OK=0; CR_NS_WHY=$(cr_first_line "${err:-exit $rc}"); fi
  elif command -v unshare >/dev/null 2>&1; then
    err=$(unshare --user --map-root-user --mount --pid --net --fork --mount-proc true 2>&1 </dev/null); rc=$?
    if [ "$rc" = 0 ]; then CR_NS_OK=1; CR_NS_WHY=; else CR_NS_OK=0; CR_NS_WHY=$(cr_first_line "${err:-exit $rc}"); fi
  else
    CR_NS_OK=0; CR_NS_WHY="neither bwrap nor unshare is installed"
  fi
  if [ -n "${CR_FORCE_OVERLAY:-}" ]; then
    CR_OVL_OK=$CR_FORCE_OVERLAY; CR_OVL_WHY="forced by CR_FORCE_OVERLAY=$CR_FORCE_OVERLAY"
  elif [ "$CR_NS_OK" != 1 ]; then
    CR_OVL_OK=0; CR_OVL_WHY=$CR_NS_WHY
  elif command -v bwrap >/dev/null 2>&1; then
    t=$(mktemp -d) || { CR_OVL_OK=0; CR_OVL_WHY="mktemp failed"; export CR_NS_OK CR_NS_WHY CR_OVL_OK CR_OVL_WHY; return 0; }
    mkdir "$t/lower" "$t/mnt"
    err=$(bwrap --unshare-user --ro-bind / / --overlay-src "$t/lower" --tmp-overlay "$t/mnt" true 2>&1 </dev/null); rc=$?
    rm -rf "$t"
    if [ "$rc" = 0 ]; then CR_OVL_OK=1; CR_OVL_WHY=; else CR_OVL_OK=0; CR_OVL_WHY=$(cr_first_line "${err:-exit $rc}"); fi
  else
    CR_OVL_OK=0; CR_OVL_WHY="bwrap not found"
  fi
  export CR_NS_OK CR_NS_WHY CR_OVL_OK CR_OVL_WHY
}
# need_ns: skip (as a capability skip) when user, mount, pid and network namespaces cannot be made.
need_ns() {
  cr_probe
  [ "$CR_NS_OK" = 1 ] || skip_cap "no user, mount, pid and net namespaces (probe: $CR_NS_WHY)"
}
# need_overlay: skip when a real overlay bind under bwrap fails (R1 erratum, condition 1; the line names the probe's reason).
need_overlay() {
  need_ns
  [ "$CR_OVL_OK" = 1 ] || skip_cap "bwrap cannot overlay (probe: $CR_OVL_WHY)"
}

# ---- hashes, files, JSON ------------------------------------------------------------------------------------------------------------

sha256_file() { sha256sum "$1" | cut -d' ' -f1; }
sha256_str() { printf '%s' "$1" | sha256sum | cut -d' ' -f1; }
# mkchecks CONTENT [FILE]: write a checks file (CONTENT goes through printf %b) to FILE (default $W/checks) and set CHECKS to it.
mkchecks() { CHECKS=${2:-$W/checks}; printf '%b' "$1" > "$CHECKS"; }
# jget FILE POINTER: one field of a JSON file by RFC 6901 pointer ("" is the whole document): a string raw, numbers and booleans
# as JSON, null as "null", a container as canonical JSON. Exit 1 when the pointer names nothing.
jget() {
  python3 -I -c '
import json, sys
doc = json.load(open(sys.argv[1], "rb"))
ptr = sys.argv[2]
cur = doc
if ptr:
    for part in ptr.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        try:
            cur = cur[int(part)] if isinstance(cur, list) else cur[part]
        except (KeyError, IndexError, ValueError, TypeError):
            sys.exit(1)
if isinstance(cur, str):
    sys.stdout.write(cur)
else:
    sys.stdout.write(json.dumps(cur, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
' "$1" "$2"
}
# is_canonical FILE: the bytes are the canonical JSON of their own parse (spec section 7).
is_canonical() {
  python3 -I -c '
import json, sys
data = open(sys.argv[1], "rb").read()
sys.exit(0 if json.dumps(json.loads(data.decode("ascii")), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii") == data else 1)
' "$1" 2>/dev/null
}
# cr_tail FILE: the last lines of a file on one line, for a failure message.
cr_tail() { [ -s "$1" ] && tail -n 4 "$1" | tr '\n' '|' | cut -c1-300; return 0; }
# wait_for PATH [SECONDS]: poll until the path exists (default 20 s); 1 on timeout.
wait_for() {
  local n=$(( ${2:-20} * 20 ))
  while [ "$n" -gt 0 ]; do [ -e "$1" ] && return 0; sleep 0.05; n=$((n - 1)); done
  return 1
}
# wait_until SECONDS CMD...: poll until the command succeeds.
wait_until() {
  local n=$(( $1 * 20 )); shift
  while [ "$n" -gt 0 ]; do "$@" && return 0; sleep 0.05; n=$((n - 1)); done
  return 1
}
# cr_dur SECONDS: a sleep duration of about SECONDS whose text no other process on this host has, so that `alive` finds only this fixture's step.
cr_dur() { printf '%s.%07d%05d' "$1" "$$" "$RANDOM"; }
# alive STRING: a process whose command line holds STRING is running (a scan of /proc, no pgrep; this call's own process is not counted).
alive() {
  python3 -I -c '
import os, sys
me = os.getpid()
for pid in os.listdir("/proc"):
    if pid.isdigit() and int(pid) != me:
        try:
            cmd = open("/proc/%s/cmdline" % pid, "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if sys.argv[1] in cmd:
            sys.exit(0)
sys.exit(1)
' "$1"
}
# cr_kill_session SID: SIGKILL every process of the session (the fixture's shell is the session leader and its id is its pid).
cr_kill_session() {
  python3 -I -c '
import os, signal, sys
me = os.getpid()
for pid in os.listdir("/proc"):
    if pid.isdigit() and int(pid) != me:
        try:
            stat = open("/proc/%s/stat" % pid).read()
            if stat[stat.rindex(")") + 2:].split()[3] == sys.argv[1]:
                os.kill(int(pid), signal.SIGKILL)
        except (OSError, ValueError, IndexError):
            continue
' "$1" 2>/dev/null || :
}
# fx_track PATH: remove this path (outside the scratch directory) when the fixture is over.
fx_track() { printf '%s\n' "$1" >> "$FX/.cleanup"; }

# ---- listeners (a fake agent socket, a host port) ------------------------------------------------------------------------------------

# listener_start NAME tcp|unix ADDRESS: accept connections on 127.0.0.1:PORT (ADDRESS host:port) or on a unix socket, count them and
# close them. listener_count NAME prints the count, listener_stop NAME ends it. It is started in the fixture's session and dies with it.
listener_start() {
  local name=$1 kind=$2 addr=$3
  cat > "$FX/listener.py" <<'PY'
import socket, sys
kind, addr, countf, readyf = sys.argv[1:5]
if kind == "tcp":
    host, port = addr.rsplit(":", 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((host, int(port)))
else:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(addr)
s.listen(16)
open(readyf, "w").close()
while True:
    c, _ = s.accept()
    with open(countf, "a") as f:
        f.write("x\n")
    c.close()
PY
  : > "$FX/listener.$name.count"
  rm -f "$FX/listener.$name.ready"
  python3 -I "$FX/listener.py" "$kind" "$addr" "$FX/listener.$name.count" "$FX/listener.$name.ready" >"$FX/listener.$name.log" 2>&1 &
  echo $! > "$FX/listener.$name.pid"
  wait_for "$FX/listener.$name.ready" 10 || fail "listener $name did not start: $(cr_tail "$FX/listener.$name.log")"
}
listener_count() { wc -l < "$FX/listener.$1.count" | tr -d ' '; }
listener_stop() { kill "$(cat "$FX/listener.$1.pid")" 2>/dev/null || :; }

# ---- git: deterministic repositories --------------------------------------------------------------------------------------------------

# cr_git ARGS: git with fixed identities and dates (2026-01-01T00:00:00Z) and no host configuration, so oids are stable. Use it, not
# plain git, for every commit whose oid matters.
cr_git() {
  env GIT_AUTHOR_NAME='Fixture Author' GIT_AUTHOR_EMAIL=author@example.invalid GIT_AUTHOR_DATE=2026-01-01T00:00:00Z \
      GIT_COMMITTER_NAME='Fixture Committer' GIT_COMMITTER_EMAIL=committer@example.invalid GIT_COMMITTER_DATE=2026-01-01T00:00:00Z \
      GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -c commit.gpgsign=false -c core.autocrlf=false "$@"
}
# mkct REPO TREE MESSAGE [PARENT...]: a commit with the given tree and parents; prints the oid.
mkct() {
  local repo=$1 tree=$2 msg=$3 p; shift 3
  local -a pa=()
  for p in "$@"; do pa+=(-p "$p"); done
  cr_git -C "$repo" commit-tree "$tree" "${pa[@]}" -m "$msg"
}
# mkc REPO PARENT|- MESSAGE [PATH=CONTENT]...: a commit on PARENT's tree (or an empty one for "-") with the files set; CONTENT goes
# through printf %b, PATH=- removes the file. Touches no ref, index or working tree of REPO; prints the oid. With no files it makes a
# commit with the same tree as its parent (another message, same tree).
mkc() {
  local repo=$1 parent=$2 msg=$3 idx spec path content blob tree; shift 3
  idx=$repo/.git/crmk-index.$$.$RANDOM
  if [ "$parent" = - ]; then GIT_INDEX_FILE=$idx cr_git -C "$repo" read-tree --empty || return 1
  else GIT_INDEX_FILE=$idx cr_git -C "$repo" read-tree "$parent" || return 1; fi
  for spec in "$@"; do
    path=${spec%%=*}; content=${spec#*=}
    if [ "$content" = - ]; then
      GIT_INDEX_FILE=$idx cr_git -C "$repo" update-index --force-remove -- "$path" || return 1
    else
      blob=$(printf '%b' "$content" | cr_git -C "$repo" hash-object -w --stdin) || return 1
      GIT_INDEX_FILE=$idx cr_git -C "$repo" update-index --add --cacheinfo "100644,$blob,$path" || return 1
    fi
  done
  tree=$(GIT_INDEX_FILE=$idx cr_git -C "$repo" write-tree) || return 1
  rm -f "$idx"
  if [ "$parent" = - ]; then mkct "$repo" "$tree" "$msg"; else mkct "$repo" "$tree" "$msg" "$parent"; fi
}
# treeof REV [REPO]: the tree oid of a commit.
treeof() { cr_git -C "${2:-$REPO}" rev-parse "$1^{tree}"; }
# cr_signers_line KEYNAME: the allowed_signers line of a test key, from keys/KEYNAME.pub.
cr_signers_line() {
  local typ key comment
  read -r typ key comment < "$CR_KEYS/$1.pub" || return 1
  printf '%s namespaces="check-record/1" %s %s' "$comment" "$typ" "$key"
}
# mkrepo DIR [sha1|sha256]: a repository whose main is S1 with the working tree checked out; objects are loose. Sets and returns
# REPO=DIR, B0 (the base: .gitignore, tracked.txt and the trust set), S1 (a child of B0 adding s1.txt), TREE_B0 and TREE_S1.
#   .gitignore            build/, out.txt, *.tmp
#   .check-record/        allowed_signers (k-good), sandbox_profiles (none, default, fix), envs (none, abc123def456)
# The oids are the same on every run and machine for one git object format (the selftest checks it).
mkrepo() {
  local dir=$1 fmt=${2:-sha1}
  [ -f "$CR_KEYS/k-good.pub" ] || return 1
  mkdir -p "$dir" || return 1
  cr_git init -q -b main --object-format="$fmt" "$dir" || return 1
  B0=$(mkc "$dir" - 'base' \
    '.gitignore=build/\nout.txt\n*.tmp\n' \
    'tracked.txt=tracked\n' \
    ".check-record/allowed_signers=$(cr_signers_line k-good)\n" \
    ".check-record/sandbox_profiles=none $SHA_NONE\ndefault $SHA_DEFAULT\nfix $SHA_FIX\n" \
    '.check-record/envs=none\nabc123def456\n') || return 1
  S1=$(mkc "$dir" "$B0" 'subject' 's1.txt=subject 1\n') || return 1
  cr_git -C "$dir" update-ref refs/heads/main "$S1" || return 1
  cr_git -C "$dir" reset -q --hard main || return 1
  REPO=$dir
  TREE_B0=$(treeof "$B0" "$dir"); TREE_S1=$(treeof "$S1" "$dir")
}
# mkbk: the second principal. BK is a child of B0 whose allowed_signers lists k-good and k-other; SK is a child of BK (adds sk.txt).
mkbk() {
  BK=$(mkc "$REPO" "$B0" 'base with a second principal' ".check-record/allowed_signers=$(cr_signers_line k-good)\n$(cr_signers_line k-other)\n") || return 1
  SK=$(mkc "$REPO" "$BK" 'subject with a second principal' 'sk.txt=subject k\n') || return 1
}
# mkz: the scratch-path profiles of group Z. Writes tool, cache-ro, cache-ov, net-host, envp, path and gone to $P and builds BZ (a
# child of B0 whose sandbox_profiles also lists them) and SZ (a child of BZ). Their oids depend on the scratch paths, so no golden
# file may hold them. Every sandboxed step runs in a private network namespace and a profile that asks for the host
# network is refused: net-host (network host, unshare ipc and pid) exists only for Z15, which expects that refusal. Also makes
# $HOME/tool/t.sh (exit 0) for the profile tool. envp passes Y, Z and 14 FIX_* names (not FIX_T2 and FIX_T3): a profile may pass 16
# names at most (spec 6.4), so Y and Z do not fit beside all 16.
mkz() {
  local lines sha name n
  local -a envp_pass=(--pass Y --pass Z)
  mkdir -p "$HOME/tool" && printf '#!/bin/sh\nexit 0\n' > "$HOME/tool/t.sh" && chmod 755 "$HOME/tool/t.sh" || return 1
  for n in "${FIX_NAMES[@]}"; do
    case $n in FIX_T2|FIX_T3) ;; *) envp_pass+=(--pass "$n") ;; esac
  done
  lines=
  mkz_add() { name=$1; shift; sha=$(profile "$name" "$@") || return 1; lines+="$name $sha\n"; }
  mkz_add tool --pass-fix --bind "ro:$HOME/tool" &&
  mkz_add cache-ro --pass-fix --bind "ro:$FIX_CACHE" &&
  mkz_add cache-ov --pass-fix --bind "overlay:$FIX_CACHE" &&
  mkz_add net-host --pass-fix --network host &&
  mkz_add envp --set LANG=C --set X=1 "${envp_pass[@]}" &&
  mkz_add path --pass-fix --set PATH=/usr/bin:/bin &&
  mkz_add gone --pass-fix --bind "ro:$FIX_GONE" || return 1
  BZ=$(mkc "$REPO" "$B0" 'base with scratch profiles' ".check-record/sandbox_profiles=none $SHA_NONE\ndefault $SHA_DEFAULT\nfix $SHA_FIX\n$lines") || return 1
  SZ=$(mkc "$REPO" "$BZ" 'subject z' 'sz.txt=subject z\n') || return 1
}
# mkremote: REM, a bare repository holding refs/heads/main (at S1) and the tag t0 (at B0), as fixture group O wants it.
mkremote() {
  local fmt
  fmt=$(cr_git -C "$REPO" rev-parse --show-object-format) || return 1
  REM=$FX/rem.git
  cr_git init -q --bare -b main --object-format="$fmt" "$REM" || return 1
  cr_git -C "$REM" fetch -q "$REPO" refs/heads/main:refs/heads/main || return 1
  cr_git -C "$REM" update-ref refs/tags/t0 "$B0"
}

# ---- helpers of the spec ------------------------------------------------------------------------------------------------------------

# keydir TREE BASE DIGEST ENV [LEDGER]: the key directory of spec 9.1 (BASE is an oid or "root").
keydir() { printf '%s/check-record-1/%s/%s/%s/%s' "${5:-$L}" "$1" "$2" "$3" "$4"; }
# digest CHECKS [PIN...]: the checks digest of spec section 5, computed by digest.py.
digest() {
  local f=$1 p; shift
  local -a a=("$f")
  for p in "$@"; do a+=(--pin "$p"); done
  python3 -I "$CR_DIR/digest.py" "${a[@]}"
}
# profile ID [OPTIONS]: write a canonical profile file to $P (or where --dir or --out say) and print its sha256; see profile.py.
profile() {
  local id=$1; shift
  case " $* " in *" --dir "*|*" --out "*) python3 -I "$CR_DIR/profile.py" write "$id" "$@";; *) python3 -I "$CR_DIR/profile.py" write "$id" --dir "$P" "$@";; esac
}
# ledger_files [LEDGER]: the record files under the ledger, by path relative to check-record-1/, ignoring lock, *.log, append.lock,
# HEAD and dotfiles (fixtures-plan section 1, item 3).
ledger_files() {
  local d=${1:-$L}/check-record-1
  [ -d "$d" ] || return 0
  find "$d" -type f ! -name lock ! -name '*.log' ! -name append.lock ! -name HEAD ! -name '.*' -printf '%P\n' | LC_ALL=C sort
}
# snap_ledger [LEDGER]: remember every entry of the ledger; expect_ledger_unchanged compares ("no ledger change", also when absent).
snap_ledger() { SNAP=$(cr_ledger_entries "${1:-$L}"); }
cr_ledger_entries() { if [ -e "$1" ]; then (cd "$1" && find . -mindepth 1 | LC_ALL=C sort); else echo '<absent>'; fi; }
expect_ledger_unchanged() {
  local now; now=$(cr_ledger_entries "${1:-$L}")
  [ "$now" = "$SNAP" ] || fail "the ledger changed: was [$(printf '%s' "$SNAP" | tr '\n' ' ')], now [$(printf '%s' "$now" | tr '\n' ' ')]"
}

# plant_forged TREE KEYDIR PREFIX KEYFILE CODE: the pending and the pass record of KEYDIR rewritten by the python CODE (the record is r), signed
# again with KEYFILE and planted below PREFIX as the first commit of rem.git's record ref of TREE: what a signer that breaks the rules can write.
plant_forged() {
  local tree=$1 k=$2 prefix=$3 key=$4 code=$5 n t c dir=$FX/forged
  rm -rf "$dir" "$FX/forged-index"; mkdir -p "$dir" || fail "cannot make $dir"
  python3 -I -c '
import hashlib, json, os, sys
src, dst, code = sys.argv[1:4]
old = new = None
for name in ("0000.pending.json", "0001.pass.json"):
    data = open(os.path.join(src, name), "rb").read()
    r = json.loads(data)
    r = {k: new if old is not None and v == old else v for k, v in r.items()}
    exec(code, {"r": r})
    out = json.dumps(r, sort_keys=True, separators=(",", ":")).encode("ascii")
    open(os.path.join(dst, name), "wb").write(out)
    old, new = hashlib.sha256(data).hexdigest(), hashlib.sha256(out).hexdigest()
' "$k" "$dir" "$code" 2>"$FX/forged.err" || fail "cannot rewrite the records: $(cr_tail "$FX/forged.err")"
  GIT_INDEX_FILE=$FX/forged-index cr_git -C "$REM" read-tree --empty || fail "cannot make an index"
  for n in 0000.pending.json 0001.pass.json; do
    env -u SSH_AUTH_SOCK ssh-keygen -Y sign -n check-record/1 -f "$key" "$dir/$n" >/dev/null 2>"$FX/forged.err" || fail "cannot sign $n: $(cr_tail "$FX/forged.err")"
    for t in "$n" "$n.sig"; do
      GIT_INDEX_FILE=$FX/forged-index cr_git -C "$REM" update-index --add --cacheinfo "100644,$(cr_git -C "$REM" hash-object -w "$dir/$t"),$prefix/$t" || fail "cannot plant $t"
    done
  done
  t=$(GIT_INDEX_FILE=$FX/forged-index cr_git -C "$REM" write-tree) && c=$(cr_git -C "$REM" commit-tree "$t" -m "check-record/1 $tree") &&
    cr_git -C "$REM" update-ref "refs/check-record/1/$tree" "$c" || fail "cannot plant the record ref"
}

# ---- the implementation under test --------------------------------------------------------------------------------------------------

# cr_has_opt OPTION ARGS...: ARGS (up to a "--") name OPTION.
cr_has_opt() {
  local o=$1 a; shift
  for a in "$@"; do
    [ "$a" = -- ] && return 1
    [ "$a" = "$o" ] && return 0
  done
  return 1
}
# cr_build_args VERB ARGS...: GA = VERB, then the standard options of the fixture (--repo, --ledger, --key, --profiles, --private-root,
# and --sandbox fix) for each that ARGS does not name, then ARGS.
cr_build_args() {
  local verb=$1 i opt val; shift
  local -a want=()
  GA=("$verb")
  case $verb in
    run|merge) want=(--repo "$REPO" --ledger "$L" --key "$KEY" --profiles "$P" --private-root "$PR" --sandbox fix) ;;
    check) want=(--repo "$REPO" --ledger "$L" --private-root "$PR") ;;
    gc-subjects) want=(--repo "$REPO" --ledger "$L") ;;
  esac
  i=0
  while [ "$i" -lt "${#want[@]}" ]; do
    opt=${want[$i]}; val=${want[$((i + 1))]}
    cr_has_opt "$opt" "$@" || GA+=("$opt" "$val")
    i=$((i + 2))
  done
  GA+=("$@")
}
# cr_sandbox_of ARGS...: the value of the last --sandbox before a "--" (empty when none).
cr_sandbox_of() {
  local a prev='' v=''
  for a in "$@"; do
    [ "$a" = -- ] && break
    [ "$prev" = --sandbox ] && v=$a
    prev=$a
  done
  printf '%s' "$v"
}
cr_status() {
  STATUS=; WORD=; ST_TREE=; ST_BASE=; ST_DIGEST=; ST_ENV=; GC_REMOVED=; GC_KEPT=
  [ -s "$OUT" ] || return 0
  STATUS=$(tail -n 1 "$OUT")
  local re='^check-record/1 ([a-z-]+)( .*)?$' kv
  [[ $STATUS =~ $re ]] || return 0
  WORD=${BASH_REMATCH[1]}
  for kv in ${BASH_REMATCH[2]:-}; do
    case $kv in
      tree=*) ST_TREE=${kv#tree=} ;; base=*) ST_BASE=${kv#base=} ;; digest=*) ST_DIGEST=${kv#digest=} ;; env=*) ST_ENV=${kv#env=} ;;
      removed=*) GC_REMOVED=${kv#removed=} ;; kept=*) GC_KEPT=${kv#kept=} ;;
    esac
  done
}
cr_impl_env() {
  [ -n "${GATE_IMPL:-}" ] || fail "GATE_IMPL is not set"
  read -r -a IMPL <<<"$GATE_IMPL"
}
# gate_raw ARGS...: call the implementation with exactly ARGS (GATE_OTHER_IMPL and the setup-only GIT_CONFIG_* variables are removed,
# stdin is /dev/null). Sets RC, OUT and ERR (files), STATUS (the last line of stdout) and WORD, ST_TREE, ST_BASE, ST_DIGEST, ST_ENV
# (its fields), GC_REMOVED and GC_KEPT; returns RC.
gate_raw() {
  cr_impl_env
  CALLN=$((CALLN + 1)); OUT=$FX/out.$CALLN; ERR=$FX/err.$CALLN
  env -u GIT_CONFIG_GLOBAL -u GIT_CONFIG_NOSYSTEM -u GATE_OTHER_IMPL -u GATE_IMPL "${IMPL[@]}" "$@" >"$OUT" 2>"$ERR" </dev/null
  RC=$?
  cr_status
  return "$RC"
}
# gate VERB ARGS...: gate_raw with the standard options of the fixture added (see cr_build_args). A run or merge under a sandboxed
# profile skips the fixture (as a capability skip) on a host without namespaces.
gate() {
  cr_build_args "$@"
  if [ "$1" = run ] || [ "$1" = merge ]; then
    local sb; sb=$(cr_sandbox_of "${GA[@]}")
    [ "$sb" = none ] || need_ns
  fi
  gate_raw "${GA[@]}"
}
# gate_bg NAME VERB ARGS...: start gate in the background; gate_wait NAME waits for it and loads RC, OUT, ERR and the status fields.
# BG_PID is the process of the last gate_bg (the one to kill for "kill -9 the gate only"). Call both from the fixture's own shell.
gate_bg() {
  local name=$1; shift
  cr_build_args "$@"
  if [ "$1" = run ] || [ "$1" = merge ]; then
    local sb; sb=$(cr_sandbox_of "${GA[@]}")
    [ "$sb" = none ] || need_ns
  fi
  cr_impl_env
  ( exec env -u GIT_CONFIG_GLOBAL -u GIT_CONFIG_NOSYSTEM -u GATE_OTHER_IMPL -u GATE_IMPL "${IMPL[@]}" "${GA[@]}" >"$FX/bg.$name.out" 2>"$FX/bg.$name.err" </dev/null ) &
  BG_PID=$!
  echo "$BG_PID" > "$FX/bg.$name.pid"
}
gate_wait() {
  local name=$1 pid
  pid=$(cat "$FX/bg.$name.pid") || fail "no background gate named $name"
  wait "$pid"; RC=$?
  OUT=$FX/bg.$name.out; ERR=$FX/bg.$name.err
  cr_status
  return "$RC"
}
# Assertions: each calls fail with a message that names the stderr of the last call.
expect_rc() { [ "$RC" = "$1" ] || fail "exit $RC, wanted $1 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"; }
expect_word() { [ "$WORD" = "$1" ] || fail "status word '${WORD:--}', wanted $1 (exit $RC; status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"; }
# expect_status EXIT WORD: the exit code and the status word; WORD "-" means no status line at all (exit 2).
expect_status() {
  expect_rc "$1"
  if [ "$2" = - ]; then [ -z "$WORD" ] || fail "a status line '$STATUS' was printed, wanted none"; else expect_word "$2"; fi
}
expect_eq() { [ "$1" = "$2" ] || fail "${3:-value}: '$1', wanted '$2'"; }
expect_file() { [ -e "$1" ] || fail "${2:-$1}: missing"; }
expect_no_file() { [ ! -e "$1" ] || fail "${2:-$1}: exists, wanted absent"; }

# ---- the reference verifier hooks -----------------------------------------------------------------------------------------------------

# The hooks run after a fixture that returned ok. They call the reference verifier (verify-record.py, the file CR_VERIFY names) with
# the command line below, written in one place:
#   verify-record.py key --ledger DIR --tree T --base B|root --digest D --env E --repo DIR [--trust DIR]
#       checks every record of the key directory LEDGER/check-record-1/T/B/D/E (spec 11.1) and prints one line per record
#       (`ok NAME` or `invalid NAME: why`), one per unexpected name or repeated seq, then `verdict WORD` with WORD of spec 11.2
#       (pass, fail, none, busy or invalid). The trust set is read from commit B of --repo, or from --trust (a root key needs it).
#       Exit 0: the directory holds no invalid record, unexpected name or repeated seq (whatever the verdict); 1: it does;
#       2: usage, or a trust set that is missing or invalid.
#   verify-record.py audit DIR
#       the ledger audit of spec 11.5: prints `audit intact N` and exits 0, or prints `broken: why` lines and `audit broken N` and
#       exits 1 (2: usage).
# A hook fails the fixture when the verifier exits 2 (loudly: the hook could not check, which is not a pass), when no `verdict WORD`
# line is printed, when the verdict is invalid, and when the exit is not 0. A missing verify-record.py skips the hooks (a note on
# stderr). The hooks do not run for group V (it damages records on purpose).
# cr_verify ARGS...: runs the reference verifier; sets CR_VOUT (stdout and stderr) and CR_VRC (the exit status).
cr_verify() {
  CR_VOUT=$(python3 -I "$CR_VERIFY" "$@" 2>&1 </dev/null); CR_VRC=$?
}
# cr_vtail: the last three lines of CR_VOUT that are not an `ok NAME` line, on one line.
cr_vtail() { printf '%s\n' "$CR_VOUT" | grep -v '^ok ' | tail -n 3 | tr '\n' '|'; }
# cr_vword: the verdict word of CR_VOUT (the last `verdict WORD` line with a word of spec 11.2); empty when there is none.
cr_vword() { printf '%s\n' "$CR_VOUT" | sed -n 's/^verdict \(pass\|fail\|none\|busy\|invalid\)$/\1/p' | tail -n 1; }
cr_hook_keys() {
  local led=$1 root kd rel t b d e w
  local -a extra=()
  root=$led/check-record-1
  [ -z "$FX_TRUST" ] || extra=(--trust "$FX_TRUST")
  while IFS= read -r kd; do
    compgen -G "$kd/*.json" >/dev/null || continue
    rel=${kd#"$root"/}
    IFS=/ read -r t b d e <<<"$rel"
    cr_verify key --ledger "$led" --tree "$t" --base "$b" --digest "$d" --env "$e" --repo "$REPO" "${extra[@]}"
    [ "$CR_VRC" != 2 ] || fail "the reference verifier cannot check the records of $rel (exit 2, a usage or trust error): $(cr_vtail)"
    w=$(cr_vword)
    case $w in
      pass|fail|none|busy) ;;
      *) fail "the reference verifier does not accept the records of $rel (verdict '${w:-none printed}', exit $CR_VRC): $(cr_vtail)" ;;
    esac
    [ "$CR_VRC" = 0 ] || fail "the reference verifier does not accept the records of $rel (verdict $w, exit $CR_VRC: an invalid record, an unexpected name or a repeated seq): $(cr_vtail)"
  done < <(find "$root" -mindepth 4 -maxdepth 4 -type d 2>/dev/null | LC_ALL=C sort)
}
cr_hook_audit() {
  cr_verify audit "$1"
  [ "$CR_VRC" != 2 ] || fail "the reference verifier cannot run the ledger audit (exit 2, a usage error): $(cr_vtail)"
  [ "$CR_VRC" = 0 ] || fail "the ledger audit reports a broken ledger (exit $CR_VRC): $(cr_vtail)"
  printf '%s\n' "$CR_VOUT" | grep -q '^audit intact [0-9][0-9]*$' || fail "the ledger audit printed no 'audit intact N' line: $(cr_vtail)"
}
fx_hooks() {
  [ -z "${CR_NO_HOOKS:-}" ] || return 0
  [ "$FX_NOHOOK" != all ] || return 0
  [ "${FX_ID:0:1}" != V ] || return 0
  [ -f "$CR_VERIFY" ] || { note "verify-record.py is absent: the record hooks are skipped"; return 0; }
  local led
  for led in "$L" "$L2"; do
    [ -d "$led/check-record-1" ] || continue
    [ "$FX_NOHOOK" = key ] || cr_hook_keys "$led"
    case ${FX_ID:-} in N06|N08) ;; *) [ "$FX_NOHOOK" = audit ] || cr_hook_audit "$led";; esac
  done
  return 0
}

# ---- the scratch environment of one fixture -----------------------------------------------------------------------------------------

# fx_init SCRATCH: the isolation of fixtures-plan section 1 for the fixture that is about to run, in this shell. Sets and exports HOME
# (a scratch home with secret.txt), TMPDIR (the scratch directory), XDG_RUNTIME_DIR (mode 0700), GIT_CONFIG_GLOBAL (user.name and
# user.email only) and GIT_CONFIG_NOSYSTEM, and the 16 FIX_* variables. Sets (not exported): FX, W (the working directory, which this
# function enters), REPO, L, L2 (ledgers, not created), P (the profiles directory, holding fix.json), PR (the private root, empty),
# KEYDIR, KEY (k-good), KEY2 (k-other), REM. Copies the test keys to mode 0600.
fx_init() {
  FX=$1
  W=$FX/w; L=$FX/L; L2=$FX/L2; P=$FX/P; PR=$FX/pr; REPO=$FX/r; REM=$FX/rem.git; KEYDIR=$FX/keys
  KEY=$KEYDIR/k-good; KEY2=$KEYDIR/k-other
  umask 022
  mkdir -p "$W" "$P" "$PR" "$KEYDIR" "$FX/home" "$FX/xdg" "$FX/cache" "$FX/gone" || fail "cannot make the scratch directories"
  chmod 700 "$FX/xdg"
  export HOME=$FX/home TMPDIR=$FX XDG_RUNTIME_DIR=$FX/xdg
  printf 'crfix-secret-%s\n' "$$" > "$HOME/secret.txt"
  printf '[user]\n\tname = Fixture User\n\temail = fixture@example.invalid\n' > "$FX/gitconfig"
  export GIT_CONFIG_GLOBAL=$FX/gitconfig GIT_CONFIG_NOSYSTEM=1
  local k
  for k in k-good k-other; do
    [ -f "$CR_KEYS/$k" ] && [ -f "$CR_KEYS/$k.pub" ] || fail "the test key $CR_KEYS/$k is missing (the cr-verifier task commits the keys)"
    cp "$CR_KEYS/$k" "$CR_KEYS/$k.pub" "$KEYDIR/" && chmod 600 "$KEYDIR/$k" && chmod 644 "$KEYDIR/$k.pub" || fail "cannot copy the test key $k"
  done
  echo old > "$FX/cache/old"
  local base; base=$(basename "$FX")
  FIX_PORT=$(python3 -I -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])' 2>/dev/null) || FIX_PORT=$((20000 + RANDOM % 20000))
  export FIX_CACHE=$FX/cache FIX_GID FIX_GONE=$FX/gone FIX_HARNESS_PID=$$ FIX_HOME=$HOME FIX_KEY=$KEY FIX_LEDGER=$L FIX_PORT \
         FIX_PROFILES=$P FIX_REPO=$REPO FIX_SECRET=$HOME/secret.txt FIX_SOCK=$XDG_RUNTIME_DIR/agent.sock FIX_UID \
         FIX_T1=/tmp/$base.t1 FIX_T2=/var/tmp/$base.t2 FIX_T3=/dev/shm/$base.t3
  FIX_UID=$(id -u); FIX_GID=$(id -g)
  python3 -I "$CR_DIR/profile.py" builtin fix --dir "$P" >/dev/null || fail "cannot write the fix profile"
  cd "$W" || fail "cannot enter the working directory"
}
# mkfixrepo [sha1|sha256]: mkrepo "$REPO" with the check that it worked.
mkfixrepo() {
  mkrepo "$REPO" "${1:-sha1}" || fail "mkrepo failed"
  # the identity of the merge commit; without one merge is a usage error, which would hide the reason a fixture looks for
  cr_git -C "$REPO" config user.name 'Merge Caller' && cr_git -C "$REPO" config user.email merge-caller@example.invalid || fail "cannot set the identity"
}
