# shellcheck shell=bash
# Sourced by verify-owner-tag.sh and verify-owner-bootstrap.sh: what the two owner-trust checks of CI share (docs/flow/owner-keys.md).
# The owner's principal and application are fixed here, never read from a variable, an input or the repository under test.
# Workflows pass OWNER_SIGNERS and OWNER_BOOTSTRAP through `env:` only, never as `${{ }}` in the text of a script.

# shellcheck disable=SC2034  # OWNER_APPLICATION is read by the scripts that source this file
OWNER_PRINCIPAL=qargi-owner OWNER_APPLICATION=ssh:qargi-owner
OT_NAME=${OT_NAME:-owner-trust}

# ot_die STATUS MESSAGE: exit STATUS (1 refused, 2 usage)
ot_die() {
  printf '%s: %s\n' "$OT_NAME" "$2" >&2
  exit "$1"
}

# the verifiers run from the trusted checkout DIR, never from the subject under test; sets OT_VERIFIER
ot_verifier() {
  [ -n "$1" ] && [ -d "$1" ] || ot_die 2 "the trusted checkout ${1:-(none)} is not a directory"
  OT_VERIFIER=$(cd "$1" && pwd -P) || ot_die 2 "cannot enter the trusted checkout $1"
  [ -f "$OT_VERIFIER/lib/owner_sig.py" ] || ot_die 2 "the trusted checkout $OT_VERIFIER has no lib/owner_sig.py: it cannot verify an owner signature"
}

# sets OT_SIGNERS, a fresh file with OWNER_SIGNERS, checked
ot_signers() {
  local d
  [ -n "${RUNNER_TEMP:-}" ] && [ -d "$RUNNER_TEMP" ] || ot_die 2 "RUNNER_TEMP (${RUNNER_TEMP:-unset}) is not a directory"
  [ -n "${OWNER_SIGNERS+set}" ] || ot_die 1 "signers-check: the variable OWNER_SIGNERS is missing: set the repository variable OWNER_SIGNERS to the owner signers file"
  [[ $OWNER_SIGNERS == *[![:space:]]* ]] || ot_die 1 "signers-check: the variable OWNER_SIGNERS is empty (an unset repository variable reads as empty): set it to the owner signers file"
  d=$(mktemp -d -p "$RUNNER_TEMP" owner-signers.XXXXXXXX) || ot_die 2 "cannot make a directory under $RUNNER_TEMP"
  printf '%s\n' "$OWNER_SIGNERS" > "$d/owner_signers" || ot_die 2 "cannot write $d/owner_signers"
  chmod 0400 "$d/owner_signers" || ot_die 2 "cannot make $d/owner_signers read-only"
  python3 -I - "$OT_VERIFIER/lib" "$d/owner_signers" "$OWNER_PRINCIPAL" <<'PY' || exit 1
import hashlib, sys
lib, path, principal = sys.argv[1:4]
sys.path.append(lib)
import owner_sig as O
with open(path, "rb") as f:
    data = f.read(O.MAX_SIGNERS + 1)
try:
    entries = O.parse_signers(data)
except O.OwnerSigError as e:
    print("owner-trust: signers-check: OWNER_SIGNERS is not a valid owner signers file: %s" % e, file=sys.stderr)
    sys.exit(1)
mine = [e for e in entries if e.principal == principal and O.NS_GIT in e.namespaces]
if not mine:
    print("owner-trust: signers-check: OWNER_SIGNERS lists no key of %s for the namespace %s" % (principal, O.NS_GIT), file=sys.stderr)
    sys.exit(1)
print("signers-check: ok: %d key(s) of %s for %s, OWNER_SIGNERS sha256:%s"
      % (len(mine), principal, O.NS_GIT, hashlib.sha256(data).hexdigest()))
PY
  # shellcheck disable=SC2034  # OT_SIGNERS is read by the scripts that source this file
  OT_SIGNERS=$d/owner_signers
}

# sets OT_PINS, a fresh file with OWNER_BOOTSTRAP, checked, and OT_PIN_COUNT; needs OT_REPO
ot_pins() {
  local d fmt width line n=0 count=0 shown tab=$'\t' why
  [ -n "${RUNNER_TEMP:-}" ] && [ -d "$RUNNER_TEMP" ] || ot_die 2 "RUNNER_TEMP (${RUNNER_TEMP:-unset}) is not a directory"
  fmt=$(ot_git rev-parse --show-object-format) || ot_die 2 "cannot read the object format of $OT_REPO"
  case $fmt in sha1) width=40 ;; sha256) width=64 ;; *) ot_die 2 "$OT_REPO has the object format $fmt, which the pins do not know" ;; esac
  d=$(mktemp -d -p "$RUNNER_TEMP" owner-bootstrap.XXXXXXXX) || ot_die 2 "cannot make a directory under $RUNNER_TEMP"
  if [ -n "${OWNER_BOOTSTRAP:-}" ]; then
    printf '%s\n' "$OWNER_BOOTSTRAP" > "$d/pins" || ot_die 2 "cannot write $d/pins"
  else
    : > "$d/pins" || ot_die 2 "cannot write $d/pins"
  fi
  chmod 0400 "$d/pins" || ot_die 2 "cannot make $d/pins read-only"
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    [ -n "${line//[ $tab]/}" ] || continue
    if [ "${#line}" != "$width" ] || [[ ! $line =~ ^[0-9a-f]+$ ]]; then
      shown=${line//[![:print:]]/?}
      ot_die 1 "pins-check: line $n of OWNER_BOOTSTRAP is not a full commit id of this $fmt repository ($width lower-case hex digits, one per line): '${shown:0:80}'"
    fi
    count=$((count + 1))
  done < "$d/pins"
  if [ "$count" = 0 ]; then
    if [ -z "${OWNER_BOOTSTRAP+set}" ]; then why="unset"; elif [ -z "$OWNER_BOOTSTRAP" ]; then why="empty"; else why="blank lines only"; fi
    echo "pins-check: ok: no pinned bootstrap commit (OWNER_BOOTSTRAP is $why)"
  else
    echo "pins-check: ok: $count pinned bootstrap commit(s), OWNER_BOOTSTRAP sha256:$(sha256sum < "$d/pins" | cut -d' ' -f1)"
  fi
  # shellcheck disable=SC2034  # OT_PINS and OT_PIN_COUNT are read by the scripts that source this file
  OT_PINS=$d/pins OT_PIN_COUNT=$count
}

# exit 2 unless the history of COMMIT is whole and has no replaced objects
ot_history() {
  local grafts
  [ "$(ot_git rev-parse --is-shallow-repository)" = false ] ||
    ot_die 2 "$OT_REPO is a shallow clone: the bootstrap transition is looked for in the whole history (fetch-depth 0)"
  grafts=$(ot_git rev-parse --path-format=absolute --git-path info/grafts) || ot_die 2 "$OT_REPO is not a git repository"
  [ ! -s "$grafts" ] || ot_die 2 "$OT_REPO has a grafts file: the history it shows is not the objects' own"
  [ "$(ot_git cat-file -t "$1" 2>/dev/null)" = commit ] || ot_die 2 "$1 is not a commit of $OT_REPO"
}

# 0 when the variables are blank and nothing in the history of COMMIT shows an owner key in use; 1 otherwise; exit 2 when that cannot be read.
# --ignore-submodules=none: else diff-tree leaves out a gitlink that the .gitmodules under test marks ignore = all.
# .github/workflows/owner-trust.yml applies the same rule itself while the trusted revision has no scripts: change both.
ot_no_owner_key() {
  local found signed
  [[ "${OWNER_SIGNERS:-}${OWNER_BOOTSTRAP:-}" != *[!$' \t\n']* ]] || return 1
  ot_history "$1"
  found=$(set -o pipefail; ot_git rev-list "$1" | ot_git diff-tree --stdin --root -m --no-commit-id --name-only --ignore-submodules=none -- .check-record) ||
    ot_die 2 "cannot read the history of $1"
  signed=$(ot_git for-each-ref --format='%(if)%(contents:signature)%(then)%(refname:strip=2)%(end)' 'refs/tags/[0-9]*.[0-9]*.[0-9]*') ||
    ot_die 2 "cannot read the release tags of $OT_REPO"
  if [ -n "$found" ]; then found=".check-record/ is in the history of $1"
  elif [ -e "$OT_VERIFIER/.check-record" ] || [ -L "$OT_VERIFIER/.check-record" ]; then found="the trusted revision has .check-record/"
  elif [ -n "$signed" ]; then found="a release tag is signed (${signed##*$'\n'})"
  else return 0; fi
  echo "$OT_NAME: OWNER_SIGNERS must be set: $found" >&2
  return 1
}

# git on OT_REPO with replacement objects off and no system or global configuration
ot_git() {
  GIT_NO_REPLACE_OBJECTS=1 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git --no-replace-objects -C "$OT_REPO" "$@"
}
