#!/usr/bin/env bash
# qargi upgrade: move the installed tool (the root-owned checkout install.sh recorded, for example /opt/qargi) to a newer
# branch or tag of its origin, relink it, and say which members need `qargi agent refresh` and which skills of your library differ from the shipped ones.
#
#   upgrade.sh [--branch B | --tag T]                         plan: fetch, show what would change and print a plan token
#   upgrade.sh [--branch B | --tag T] --plan TOKEN --approved "<your go-ahead>"    apply exactly that plan
#
# Without --branch or --tag the checkout's current branch is used. A branch on the current branch moves only forward
# (merge --ff-only); another branch is checked out at the fetched tip; a tag is checked out detached. The git commands that
# write into the root-owned checkout run through sudo (QARGI_SUDO names another command, '' none); install.sh --user then
# runs as you and relinks every runtime recorded for the install (<live config>/install.d). The plan lists those runtimes, one
# line each; the plan token does not bind them. With no runtime recorded the apply refuses before anything is fetched or moved
# and says to run install.sh --user first. Members and agents cannot use it (the guard refuses the verb). Nothing is pushed anywhere.
. "$(dirname "$0")/lib.sh"

BRANCH='' TAG=''
while [ $# -gt 0 ]; do
  case $1 in
    --branch) need_val "$1" $#; BRANCH=$2; shift 2;;
    --tag) need_val "$1" $#; TAG=$2; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    *) usage_die "usage: qargi upgrade [--branch B | --tag T] [--plan TOKEN --approved \"...\"]";;
  esac
done
PLAN_ARG=${PLAN_ARG:-}; APPROVED=${APPROVED:-}
[ -z "$BRANCH" ] || [ -z "$TAG" ] || usage_die "give --branch or --tag, not both"
for v in "$BRANCH" "$TAG"; do
  [ -n "$v" ] || continue
  printf '%s' "$v" | grep -Eq '^[A-Za-z0-9._/-]*$' && [ "${v#-}" = "$v" ] || die "a branch or tag name: letters, digits, . _ / - only"
done

lib=$(dirname "$(readlink -f "$0")")
root=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import paths; print(paths.installed_tool_root() or "")' "$lib")
[ -n "$root" ] && [ -d "$root/.git" ] || die "no installed tool is recorded (install.json): install it first, for example sudo git clone https://github.com/rett/qargi /opt/qargi && /opt/qargi/install.sh --user"
[ -x "$root/install.sh" ] || die "$root has no install.sh"
# The runtimes recorded for the install (<live config>/install.d, read and checked by lib/install_record.py): one NAME<TAB>SKILLS DIRECTORY line
# each. install.sh --user refreshes every one of them; the plan shows them, the plan token does not bind them (the installer of the new checkout
# decides what is relinked), and an apply with none recorded refuses before anything is fetched or moved.
liveconf=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import paths; print(paths.live_conf())' "$lib")
runtimes=$(python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import install_record as IR
try:
    for kind, name, path in IR.manifests(sys.argv[2]):
        if kind == "runtime":
            print("%s\t%s" % (name, ", ".join(IR.read(path).header["root"])))
except (IR.Refused, OSError) as e:
    sys.exit("qargi: %s" % e)
' "$lib" "$liveconf") || die "the install records in $liveconf/install.d cannot be read (above), so install.sh --user would refuse them; the installed checkout is not changed"
if [ -n "$APPROVED" ] && [ -n "$PLAN_ARG" ] && [ -z "$runtimes" ]; then
  die "no runtime is recorded for the install in $liveconf/install.d, so there is nothing to relink; install one first: $root/install.sh --user (the default runtime; --runtime NAME for another), then plan again. The installed checkout is not changed"
fi

SUDO=${QARGI_SUDO-sudo}
if [ -w "$root/.git" ]; then SUDO=''; fi
g() { git -c safe.directory="$root" -C "$root" "$@"; }             # read as you
gw() { if [ -n "$SUDO" ]; then $SUDO git -c safe.directory="$root" -C "$root" "$@"; else g "$@"; fi; }   # write (root-owned checkout)

cur_branch=$(g branch --show-current)
cur_sha=$(g rev-parse HEAD)
if [ -n "$TAG" ]; then ref="refs/tags/$TAG"; label="tag $TAG"; fetch_spec="+refs/tags/$TAG:refs/tags/$TAG"
else BRANCH=${BRANCH:-$cur_branch}; [ -n "$BRANCH" ] || die "the installed tool is on a detached HEAD; give --branch or --tag"
  ref="refs/remotes/origin/$BRANCH"; label="branch $BRANCH"; fetch_spec="+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"; fi

gw fetch --quiet origin "$fetch_spec" || die "could not fetch $label from origin (git -C $root remote -v shows where it points; the sudo prompt needs a terminal)"
new_sha=$(g rev-parse --verify --quiet "$ref^{commit}") || die "$label is not on origin"
token=$(printf '%s\n%s\n%s\n' "$root" "$cur_sha" "$new_sha" | sha256sum | cut -c1-12)

if [ "$cur_sha" = "$new_sha" ]; then echo "the installed tool at $root is already at $label ($(g rev-parse --short HEAD))"; exit 0; fi

mode=checkout
if [ -z "$TAG" ] && [ "$BRANCH" = "$cur_branch" ]; then
  g merge-base --is-ancestor "$cur_sha" "$new_sha" || die "$label is not a fast-forward of the installed tool ($(g rev-parse --short HEAD)); the installed checkout is not changed"
  mode=ff
fi

if [ -z "$APPROVED" ] || [ -z "$PLAN_ARG" ]; then
  echo "upgrade $root: ${cur_branch:-detached} $(g rev-parse --short "$cur_sha") -> $label $(g rev-parse --short "$new_sha") ($mode)"
  echo "version: $(cat "$root/VERSION" 2>/dev/null || echo ?) -> $(g show "$new_sha:VERSION" 2>/dev/null || echo ?)"
  echo "commits:"; g log --oneline --no-decorate -30 "$cur_sha..$new_sha" 2>/dev/null | sed 's/^/  /'
  g diff --stat "$cur_sha" "$new_sha" | tail -1 | sed 's/^/files:/'
  if [ -n "$runtimes" ]; then
    echo "runtimes (install.sh --user relinks each):"
    while IFS=$'\t' read -r rt dir; do echo "  $rt in $dir"; done <<<"$runtimes"
  else
    echo "runtimes: none recorded in $liveconf/install.d, so the apply refuses; install one first: $root/install.sh --user"
  fi
  echo "plan token: $token   (apply with: --plan $token --approved \"...\")"
  exit 0
fi

[ "$PLAN_ARG" = "$token" ] || die "the plan changed or --plan is wrong: run the plan again, then apply exactly that with --plan $token"
audit_log upgrade "$label $(g rev-parse --short "$new_sha")"
if [ "$mode" = ff ]; then gw merge --quiet --ff-only "$ref" || die "could not fast-forward $root"
elif [ -n "$TAG" ]; then gw checkout --quiet --detach "$ref" || die "could not check out $label"
else gw checkout --quiet -B "$BRANCH" "$ref" || die "could not check out $label"; fi
# the bytecode of the root-owned checkout (the guard is imported from it on every tool call of a member: bin/qargi): compiled by the one who owns it,
# as the git writes are; install.sh --user compiles the rest as you. Only compiles: nothing of the checkout is run. Not fatal: the tool runs without it, slower.
if [ -n "$SUDO" ]; then $SUDO python3 -I -m compileall -q "$root/lib" >/dev/null 2>&1 || echo "qargi: note: the bytecode of $root/lib was not compiled, so qargi __guard starts slower (run: $SUDO python3 -I -m compileall -q $root/lib)" >&2; fi
"$root/install.sh" --user || die "the checkout moved but install.sh --user failed; run $root/install.sh --user yourself"
echo "upgraded $root to $label $(g rev-parse --short HEAD) (approved: $APPROVED)"
n=$(jq -r '(.projects // {}) | to_entries[] | .key as $p | .value | keys[] | "qargi agent refresh " + . + " --project " + $p' "$MEMBERS_FILE" 2>/dev/null || true)
[ -z "$n" ] || printf 'members to refresh if the member definition changed:\n%s\n' "$(sed 's/^/  /' <<<"$n")"
# the skills of your library that the checkout now in place ships (packs/) and whose copy differs from the shipped one: one line each, with the command
# that takes the shipped text. Read only: the library is changed by the seed verb, with a plan and your approval (lib/packs_check.py, stale)
st=$(python3 -I "$lib/packs_check.py" stale "$root/packs" "$DA_CONF/packs" 2>/dev/null || true)
[ -z "$st" ] || printf 'skills in your library that differ from the shipped ones (nothing was changed):\n%s\n' "$(sed 's/^/  /' <<<"$st")"
