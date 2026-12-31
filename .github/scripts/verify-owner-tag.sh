#!/usr/bin/env bash
# verify-owner-tag.sh --tag V --repo DIR --verifier TRUSTED [--output FILE]: the owner's signature on release tag V, checked with TRUSTED's code, never the
# tagged commit's own. --output gets tag-object=ID and commit=ID, the object that was read: what is published must be that one.
# Exit 0 verified (or unsigned while the project has no owner key), 1 refused, 2 usage.
set -u
OT_NAME=verify-owner-tag
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P) || exit 2
# shellcheck source-path=SCRIPTDIR source=owner-trust.sh
. "$here/owner-trust.sh"

tag="" repo="" verifier="" output=""
while [ $# -gt 0 ]; do
  case $1 in
    --tag|--repo|--verifier|--output)
      [ $# -ge 2 ] || ot_die 2 "$1 needs a value"
      case $1 in --tag) tag=$2 ;; --repo) repo=$2 ;; --verifier) verifier=$2 ;; --output) output=$2 ;; esac
      shift 2 ;;
    *) ot_die 2 "unknown argument $1 (usage: verify-owner-tag.sh --tag V --repo DIR --verifier TRUSTED [--output FILE])" ;;
  esac
done
[[ $tag =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || ot_die 2 "not a release tag: ${tag:-(none)}"
[ -n "$repo" ] && [ -d "$repo" ] || ot_die 2 "the repository ${repo:-(none)} is not a directory"
ot_verifier "$verifier"
OT_REPO=$(cd "$repo" && pwd -P) || ot_die 2 "cannot enter $repo"

git_dir=$(ot_git rev-parse --absolute-git-dir) || ot_die 2 "$OT_REPO is not a git repository"
oid=$(ot_git rev-parse --verify --quiet --end-of-options "refs/tags/$tag") || ot_die 1 "there is no tag $tag in $OT_REPO"
type=$(ot_git cat-file -t "$oid") || ot_die 1 "cannot read the object $oid of tag $tag"
[ "$type" = tag ] || ot_die 1 "tag $tag is a $type, not an annotated tag object: a release tag is the owner's signed tag"
commit=$(ot_git rev-parse --verify --quiet --end-of-options "$oid^{commit}") || ot_die 1 "tag $tag ($oid) does not point at a commit"

pin() {
  [ -z "$output" ] || printf 'tag-object=%s\ncommit=%s\n' "$oid" "$commit" >> "$output" || ot_die 2 "cannot write $output"
}

if ot_no_owner_key "$commit"; then
  header=$(ot_git cat-file tag "$oid" | sed '/^$/q')
  [[ $header == "object $commit"$'\n'"type commit"$'\n'"tag $tag"$'\n'"tagger "* && $(grep -c '' <<<"$header") = 4 ]] ||
    ot_die 1 "tag $tag ($oid) is not a plain annotated tag named $tag that points at the commit $commit"
  ! ot_git cat-file tag "$oid" | grep -a -q '^-----BEGIN ' ||
    ot_die 1 "tag $tag ($oid) holds a signature block, and OWNER_SIGNERS is not set: it cannot be verified"
  pin
  echo "tag $tag is UNSIGNED and was not verified: OWNER_SIGNERS is not set and nothing shows an owner key in use (no .check-record/ in its history, no signed release tag); object=$oid commit=$commit"
  echo "::warning title=Unsigned release tag::Tag $tag is unsigned and was not verified. OWNER_SIGNERS is not set, and nothing shows an owner key in use."
  exit 0
fi
ot_signers

python3 -I - "$OT_VERIFIER/lib" "$OT_SIGNERS" "$git_dir" "$oid" "$tag" "$commit" "$OWNER_PRINCIPAL" "$OWNER_APPLICATION" <<'PY' || exit 1
import sys
lib, signers_path, git_dir, oid, tag, commit, principal, application = sys.argv[1:9]
sys.path.append(lib)
import owner_sig as O
with open(signers_path, "rb") as f:
    data = f.read(O.MAX_SIGNERS + 1)
try:
    signers = O.Signers(signers_path, False, data, O.parse_signers(data))
    r = O.verify_object(git_dir, oid, "tag", signers=signers, principal=principal, application=application, tag_name=tag, target=commit)
except O.OwnerSigError as e:
    print("verify-owner-tag: tag %s (%s) refused: %s" % (tag, oid, e), file=sys.stderr)
    sys.exit(1)
print("owner tag verified: %s object=%s commit=%s signer=%s type=%s key=%s flags=%s signers=sha256:%s (%s)"
      % (tag, r["object_id"], r["target"], r["principal"], r["key_type"], r["key_fingerprint"],
         "none" if r.get("flags") is None else "0x%02x" % r["flags"], r["signers_sha256"], r["note"]))
PY

pin
exit 0
