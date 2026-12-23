# shellcheck shell=bash
# Sourced by verify-owner-tag.sh and verify-owner-bootstrap.sh: what the two owner-trust checks of CI share.
#
# The owner's principal and application are fixed here, never read from a variable, an input or the repository under test: a
# signature counts only when it is by OWNER_PRINCIPAL, and an sk key only with the application OWNER_APPLICATION (the owner's release
# credential, made with verify-required). The lines of the repository variable OWNER_SIGNERS for the owner's keys name this
# principal, as the owner signers file on the lead's host does (the project answer owner.principal is the same word).
#
# OWNER_SIGNERS is the owner signers file, a repository variable (public keys, not a secret) that the repository's admins can edit.
# A workflow passes it to the step through `env:` and never writes `${{ vars.OWNER_SIGNERS }}` into the text of a script. ot_signers
# writes it, as data (printf '%s\n'), to a fresh file of its own under RUNNER_TEMP and refuses it (signers-check, exit 1) when it is
# missing, empty or not a valid owner signers file (the grammar of lib/owner_sig.py, read by the trusted revision's own parser) or
# when no line lists a key of OWNER_PRINCIPAL for the namespace git. A run with no usable trust input fails, on every event, but for the
# one state below.
#
# Before the owner has a key there is nothing to verify, and ot_no_owner_key says so: both variables are blank (spaces, tabs and line
# ends only), no commit in the history under test has a .check-record entry (also one removed later), the trusted checkout has none, and
# no release tag of the repository is signed. The last two, like the first entry, show that the project has an owner key: there a blank
# variable is a mistake or tampering, and it fails as before. This state is weaker: nobody's signature is checked in it. Setting
# OWNER_SIGNERS ends it; after the first signed release tag or .check-record commit, clearing the variable does not bring it back
# (docs/flow/owner-keys.md).
#
# OWNER_BOOTSTRAP is the list of the owner's pinned bootstrap commits, a second repository variable that only the repository's admins
# can edit (the editors of OWNER_SIGNERS): one full commit id per line, in the object format of the repository under test; blank lines
# are ignored, and unset or empty means no pins. The owner pins a bootstrap commit after its first green owner-trust run, so that it
# stays valid after the key that signed it is retired (docs/flow/owner-keys.md). A workflow passes it through `env:` only, as
# OWNER_SIGNERS. ot_pins writes it, as data, to a fresh file of its own under RUNNER_TEMP and refuses it (pins-check, exit 1) when a line
# is anything but a full commit id of that format: an abbreviated id, an id of the other format, a pattern, a comment, white space around
# an id, a CR line end. The verifier reads the same rules again (verify-record.py bootstrap --pins, rev 3 D9).
#
# What these checks are: advisory. They stop a mistake (an unsigned tag, a tag or bootstrap commit signed by another key) before a
# release is published or a trust set is relied on; they do not stop someone who can already write a tag or the protected branches,
# or edit the workflow or the variable. The tag ruleset and the branch rules of the repository are the control over who writes.
#
# Functions: ot_die STATUS MESSAGE; ot_verifier DIR (sets OT_VERIFIER, the trusted checkout the verifiers are taken from);
# ot_signers (sets OT_SIGNERS, the file written from OWNER_SIGNERS); ot_pins (sets OT_PINS, the file written from OWNER_BOOTSTRAP, and
# OT_PIN_COUNT; needs OT_REPO); ot_history COMMIT (refuses a history of OT_REPO that is not whole); ot_no_owner_key COMMIT (true in the
# state above; needs OT_REPO and OT_VERIFIER); ot_git ARGS (git on OT_REPO with no replacement objects and no system or global
# configuration).

# shellcheck disable=SC2034  # OWNER_APPLICATION is read by the scripts that source this file
OWNER_PRINCIPAL=qargi-owner OWNER_APPLICATION=ssh:qargi-owner
OT_NAME=${OT_NAME:-owner-trust}

# ot_die STATUS MESSAGE: MESSAGE on stderr, prefixed with the script's name; exit STATUS (1 refused, 2 usage)
ot_die() {
  printf '%s: %s\n' "$OT_NAME" "$2" >&2
  exit "$1"
}

# ot_verifier DIR: DIR is the checkout of the trusted revision; the verifiers run from it, never from the subject under test
ot_verifier() {
  [ -n "$1" ] && [ -d "$1" ] || ot_die 2 "the trusted checkout ${1:-(none)} is not a directory"
  OT_VERIFIER=$(cd "$1" && pwd -P) || ot_die 2 "cannot enter the trusted checkout $1"
  [ -f "$OT_VERIFIER/lib/owner_sig.py" ] || ot_die 2 "the trusted checkout $OT_VERIFIER has no lib/owner_sig.py: it cannot verify an owner signature"
}

# ot_signers: OWNER_SIGNERS written to a fresh file under RUNNER_TEMP and checked (signers-check); sets OT_SIGNERS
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
sys.path.insert(0, lib)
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

# ot_pins: OWNER_BOOTSTRAP (unset or empty: no pins) written to a fresh file under RUNNER_TEMP and checked (pins-check) against the object
# format of OT_REPO; sets OT_PINS and OT_PIN_COUNT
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

# ot_history COMMIT: COMMIT is a commit of OT_REPO and its history is whole and the objects' own; else exit 2
ot_history() {
  local grafts
  [ "$(ot_git rev-parse --is-shallow-repository)" = false ] ||
    ot_die 2 "$OT_REPO is a shallow clone: the bootstrap transition is looked for in the whole history (fetch-depth 0)"
  grafts=$(ot_git rev-parse --path-format=absolute --git-path info/grafts) || ot_die 2 "$OT_REPO is not a git repository"
  [ ! -s "$grafts" ] || ot_die 2 "$OT_REPO has a grafts file: the history it shows is not the objects' own"
  [ "$(ot_git cat-file -t "$1" 2>/dev/null)" = commit ] || ot_die 2 "$1 is not a commit of $OT_REPO"
}

# ot_no_owner_key COMMIT: 0 when the variables are blank and nothing shows an owner key in use, for the history of COMMIT; 1 otherwise, with
# the reason on stderr when the variables are blank; exit 2 when the history or the tags cannot be read. Every commit is compared with each
# of its parents by its top-level entry, so a removed entry, one behind a merge or in a root commit, and one of any type are all found
# (--ignore-submodules=none: diff-tree would leave out a gitlink that the .gitmodules of the work tree under test marks ignore = all).
# A release tag counts as signed when git itself finds a signature in the message of the tag object that the ref names, as `git tag -s`
# writes it; a hand-made form that git does not recognise there (a tag that wraps a signed tag, a signature only in a header) does not count.
# The step of .github/workflows/owner-trust.yml applies the same rule itself while the trusted revision has no scripts: change both.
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

# ot_git ARGS: git on OT_REPO as the verifiers read it (replacement objects off, no system or global configuration)
ot_git() {
  GIT_NO_REPLACE_OBJECTS=1 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git --no-replace-objects -C "$OT_REPO" "$@"
}
