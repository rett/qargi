#!/usr/bin/env bash
# The owner's signature on the bootstrap transition of the check-record trust set, for .github/workflows/owner-trust.yml.
#
#   verify-owner-bootstrap.sh --repo DIR --commit C --verifier TRUSTED
#
# The commit that first adds .check-record/ cannot be gated (no trusted revision holds a trust set yet), so it lands outside the gate
# and counts only when the owner signed it (docs/flow/gate.md). This script finds that commit in the history of C (the full id of the
# commit under test) and verifies exactly it with the reference verifier of TRUSTED (the checkout of a trusted revision: the base of a
# pull request, the branch before a push, master on a manual run; never the change under test):
#
#   verify-record.py bootstrap --repo DIR --commit T --target T^1 --owner-signers FILE --policy qargi-owner --principal P --application A --pins PINS
#
# with P and A fixed (owner-trust.sh), FILE from OWNER_SIGNERS and PINS from OWNER_BOOTSTRAP (the owner's pinned bootstrap commits). T^1
# ties nothing: this asks who signed T, not if it can land. A bootstrap transition is a commit reachable from C whose
# tree has a .check-record entry while none of its parents' trees has one (a root commit with the entry is one); every such commit is
# verified, so a trust set that was removed and added again, or two added on two branches, is each the owner's. The history is read
# whole (a shallow repository or a grafts file is refused) with replacement objects off. No transition: nothing to verify, exit 0.
#
# A transition is accepted when its id is pinned (`bootstrap accepted pinned=...`) or when its owner signature verifies now (`bootstrap
# accepted signer=...`); items 1 and 2 hold for both. A transition accepted by its signature and not pinned gets a notice (the workflow
# command ::notice) naming the id to add to OWNER_BOOTSTRAP: the owner pins it after the first green run, so that it stays valid after
# the key that signed it is retired. Nothing here writes the variable.
#
# Environment: OWNER_SIGNERS, OWNER_BOOTSTRAP and RUNNER_TEMP, as owner-trust.sh says: a missing, empty or invalid OWNER_SIGNERS and an
# invalid OWNER_BOOTSTRAP are refused on every run, also when there is no transition; an unset or empty OWNER_BOOTSTRAP pins nothing. The
# one exception is a project with no owner key yet (ot_no_owner_key: both variables blank, no .check-record entry in the history, no signed
# release tag): the script says that it verified nothing, and passes.
# Exit 0 accepted (or no transition, or no owner key yet), 1 refused, 2 usage. Advisory (owner-trust.sh).
set -u
OT_NAME=verify-owner-bootstrap
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P) || exit 2
# shellcheck source-path=SCRIPTDIR source=owner-trust.sh
. "$here/owner-trust.sh"

repo="" commit="" verifier=""
while [ $# -gt 0 ]; do
  case $1 in
    --repo|--commit|--verifier)
      [ $# -ge 2 ] || ot_die 2 "$1 needs a value"
      case $1 in --repo) repo=$2 ;; --commit) commit=$2 ;; --verifier) verifier=$2 ;; esac
      shift 2 ;;
    *) ot_die 2 "unknown argument $1 (usage: verify-owner-bootstrap.sh --repo DIR --commit C --verifier TRUSTED)" ;;
  esac
done
[[ $commit =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] || ot_die 2 "--commit takes the full object id of the commit under test, not ${commit:-(none)}"
[ -n "$repo" ] && [ -d "$repo" ] || ot_die 2 "the repository ${repo:-(none)} is not a directory"
ot_verifier "$verifier"
reference=$OT_VERIFIER/tests/conformance/check-record/verify-record.py
[ -f "$reference" ] || ot_die 2 "the trusted checkout $OT_VERIFIER has no tests/conformance/check-record/verify-record.py"
OT_REPO=$(cd "$repo" && pwd -P) || ot_die 2 "cannot enter $repo"
trusted_rev=$(git -C "$OT_VERIFIER" rev-parse --verify --quiet HEAD 2>/dev/null) || trusted_rev="(not a git checkout)"
echo "trusted verifier: $OT_VERIFIER at $trusted_rev"

if ot_no_owner_key "$commit"; then
  echo "nothing was verified: OWNER_SIGNERS and OWNER_BOOTSTRAP are not set, and nothing needs the owner's signature yet (no .check-record/ in the history of $commit, no signed release tag)"
  echo "::notice title=Nothing was verified::OWNER_SIGNERS and OWNER_BOOTSTRAP are not set, and nothing needs the owner's signature yet. Setting OWNER_SIGNERS ends this state."
  exit 0
fi
ot_signers
ot_history "$commit"
ot_pins

# has_trust REV: the tree of REV has a .check-record entry
has_trust() { [ -n "$(ot_git ls-tree "$1" -- .check-record)" ]; }

transitions=()
candidates=$(ot_git rev-list --full-history --topo-order --reverse "$commit" -- .check-record) || ot_die 2 "cannot read the history of $commit"
for c in $candidates; do
  has_trust "$c" || continue
  parents=$(ot_git rev-parse "$c^@") || ot_die 2 "cannot read the parents of $c"
  first=1
  for p in $parents; do
    if has_trust "$p"; then first=0; break; fi
  done
  [ "$first" = 0 ] || transitions+=("$c")
done

if [ ${#transitions[@]} -eq 0 ]; then
  echo "no bootstrap transition: .check-record/ is not in the history of $commit; nothing to verify"
  exit 0
fi

failed=0 pinned=0 unpinned=()
for c in "${transitions[@]}"; do
  target=$(ot_git rev-parse --verify --quiet "$c^1") || target=$c
  out=$(python3 -I "$reference" bootstrap --repo "$OT_REPO" --commit "$c" --target "$target" --owner-signers "$OT_SIGNERS" \
          --policy qargi-owner --principal "$OWNER_PRINCIPAL" --application "$OWNER_APPLICATION" --pins "$OT_PINS" 2>&1 </dev/null)
  rc=$?
  # the verifier prints the subject's path names escaped (ascii()); its output is echoed as one line all the same, a CR or LF written
  # out as \r or \n, so that nothing of it starts a line of the log, which the runner would read as its command (::error, ::add-mask)
  out=${out//$'\r'/\\r}; out=${out//$'\n'/\\n}
  case $rc in
    0) echo "bootstrap transition $c: $out"
       case $out in
         "bootstrap accepted pinned=$c "*) pinned=$((pinned + 1)) ;;
         *) unpinned+=("$c") ;;
       esac ;;
    1) echo "bootstrap transition $c: $out" >&2; failed=1
       case $out in
         *": sig-key: "*|*": sig-expired: "*)
           echo "bootstrap transition $c: its key is not listed now and its id is not in OWNER_BOOTSTRAP; when it is the owner's own bootstrap, signed before the key was retired, the owner checks it and pins its id (docs/flow/owner-keys.md)" >&2 ;;
       esac ;;
    *) echo "bootstrap transition $c: the trusted verifier could not decide (exit $rc): $out" >&2; failed=1 ;;
  esac
done
[ "$failed" = 0 ] || ot_die 1 "a bootstrap transition of $commit is not signed by the owner (${#transitions[@]} transition(s) checked)"
echo "owner bootstrap verified: ${#transitions[@]} transition(s) in the history of $commit, $pinned pinned, ${#unpinned[@]} by a signature only"
for c in "${unpinned[@]}"; do
  echo "unpinned: bootstrap transition $c verifies by its signature and is not in OWNER_BOOTSTRAP"
  echo "::notice title=Pin the owner bootstrap::The bootstrap transition $c verifies by the owner's signature and is not pinned. A repository admin adds the line $c to the repository variable OWNER_BOOTSTRAP, so that it stays valid after the key that signed it is retired (docs/flow/owner-keys.md)."
done
exit 0
