#!/usr/bin/env bash
# qargi upgrade: upgrade.sh [--branch B | --tag T] [--plan TOKEN [--approved "..."]]. Without --plan it fetches and prints the plan; the rules
# are in docs/install-and-upgrade/README.md, Upgrading the installed tool. A reminder that the plan token does not cover is a note: line.
# GIT_DIR and the like win over git -C, and git sets them in its hooks: nothing here may see them
for v in $(git rev-parse --local-env-vars 2>/dev/null); do unset "$v"; done
. "$(dirname "$0")/lib.sh"
# shellcheck disable=SC2034  # verb is read by _refusal (lib/lib.sh): a refusal names the verb it refuses
verb=upgrade

BRANCH='' TAG=''
while [ $# -gt 0 ]; do
  case $1 in
    --branch) need_val "$1" $#; BRANCH=$2; shift 2;;
    --tag) need_val "$1" $#; TAG=$2; shift 2;;
    --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    *) usage_die "usage: qargi upgrade [--branch B | --tag T] [--plan TOKEN [--approved \"...\"]]";;
  esac
done
PLAN_ARG=${PLAN_ARG:-}; APPROVED=${APPROVED:-}
[ -z "$BRANCH" ] || [ -z "$TAG" ] || usage_die "give --branch or --tag, not both"
for v in "$BRANCH" "$TAG"; do
  [ -n "$v" ] || continue
  printf '%s' "$v" | grep -Eq '^[A-Za-z0-9._/-]*$' && [ "${v#-}" = "$v" ] || die "a branch or tag name: letters, digits, . _ / - only"
done

lib=$(dirname "$(readlink -f "$0")")
mrc=0; python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs; sys.exit(0 if marshal_refs.in_member_run() else 3)' "$lib" || mrc=$?
case $mrc in
  3) ;;
  0) refuse member-lead-verb;;
  *) echo "qargi: upgrade could not tell whether this is a member run (the check failed with status $mrc); refused; nothing was changed" >&2; exit 2;;
esac
root=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import paths; print(paths.installed_tool_root() or "")' "$lib")
[ -n "$root" ] && [ -d "$root/.git" ] || die "no installed tool is recorded (install.json): install it first, for example sudo git clone https://github.com/rett/qargi /opt/qargi && /opt/qargi/install.sh --user"
[ -x "$root/install.sh" ] || die "$root has no install.sh"
# the lock, the audit log and the waiting finishes are those of the installed tool, whatever QARGI_STATE says and whichever checkout this is
live_state=$(python3 -I -c 'import os, sys; sys.path.insert(0, sys.argv[1]); import paths; print(os.path.join(paths.live_root(), "state"))' "$lib")
[ -d "$live_state" ] || ( umask 077; mkdir -p "$live_state" ) || fail "could not make $live_state; the installed checkout is not changed"
audit() { DA_STATE=$live_state audit_log upgrade "$1"; }
# Taken before the runtimes, the checkout, the target and its signature are read, so that the token is made of what is there after the wait, and held to
# the end of install.sh. The git that writes gets the descriptor closed (8>&-): its maintenance may go on in the background.
if [ -n "$PLAN_ARG" ]; then
  lock=$live_state/upgrade.lock
  lock_open 8 "$lock" || fail "could not take the lock $lock: the flock command (util-linux) is not installed; the installed checkout is not changed"
  flock -n 8 || { echo "qargi: note: another qargi upgrade is applying (it holds $lock); waiting for it to end" >&2; flock 8 || fail "could not take the lock $lock; the installed checkout is not changed"; }
  lock_ok 8 "$lock"
fi
# NAME<TAB>SKILLS DIRECTORY for each recorded runtime; a recorded command with no runtime is an install too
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
command_only=''
[ -n "$runtimes" ] || [ ! -f "$liveconf/install.d/shared.manifest" ] || command_only=1
if [ -n "$PLAN_ARG" ] && [ -z "$runtimes$command_only" ]; then
  die "no runtime is recorded for the install in $liveconf/install.d, so there is nothing to relink; install one first: $root/install.sh --user (the default runtime; --runtime NAME for another), then plan again. The installed checkout is not changed"
fi

SUDO=${QARGI_SUDO-sudo}
if [ -w "$root/.git" ]; then SUDO=''; fi
# --no-replace-objects: what is read, shown and checked out is the object itself. An option, not the environment: sudo may drop that
g() { git --no-replace-objects -c safe.directory="$root" -C "$root" "$@"; }
gw() { if [ -n "$SUDO" ]; then $SUDO git --no-replace-objects -c safe.directory="$root" -C "$root" "$@"; else g "$@"; fi; }   # for what writes the checkout

LISTED=30
# plain: one line only, since a file of the target must not print a second line of the plan
ascii() { LC_ALL=C tr -c ' -~\n' '?'; }
plain() { local l=${1%%$'\n'*}; printf '%s' "$l" | LC_ALL=C tr -c ' -~' '?' | cut -c1-80; }
# `detached HEAD at` can be no branch: a branch name has no space
where() { printf '%s %s' "$(if [ -n "$1" ]; then printf '%s' "$1" | ascii; else echo "detached HEAD at"; fi)" "$(g rev-parse --short "$2")"; }

# sig_state -> SIG_BASIS, what the token binds of the signature of TAG_REF (the id refs/tags/T holds, never a peeled one), and SIG_LINE, what the plan
# prints. The basis names no person and leaves out the wording of the reason. A helper that fails reads as not-checked, never as one of the
# other states. The words of a state are those of ts_tag_state in lib/release.sh.
sig_state() {
  local doc
  doc=$(python3 -I "$lib/release_sign.py" tag-state --repo "$root" --git-dir "$root/.git" --oid "$TAG_REF" --tag "$TAG" --target "$new_sha" 2>/dev/null </dev/null) || doc=''
  doc=$(jq -r '(.receipt // {}) as $r
    | (if .state == "signed" then
         ["signed \($r.key_fingerprint) line \($r.line) signers \($r.signers_sha256[0:12])",
          "signed by \($r.key_type) \($r.key_fingerprint), listed for git as \($r.principal) (line \($r.line) of \(.signers_path)"
          + (if .unprotected == true then "; not protected: this user can rewrite it" else "" end) + ")"
          + (if .application_checked == false then "; application \($r.application), not compared: no project names one for the installed tool" else "" end)]
       elif .state == "unsigned" then ["unsigned \(.code)", "unsigned: \(.why)"]
       elif .state == "no-key" then ["no-key \(.code)", "cannot be checked here: no key in use on this host ([\(.code)] \(.why))"]
       elif .state == "not-verified" then ["not-verified \(.code)", "does not verify: [\(.code)] \(.why)"]
       elif .state == "not-checked" then ["not-checked", "not checked: [\(.code)] \(.why)"]
       else empty end)
    | map(gsub("[^ -~]"; "?")) | join("\u001f")' <<<"$doc" 2>/dev/null) || doc=''
  IFS=$'\x1f' read -r SIG_BASIS SIG_LINE <<<"$doc"
  [ -n "$SIG_BASIS" ] && [ -n "$SIG_LINE" ] || { SIG_BASIS=not-checked; SIG_LINE="not checked: the helper gave no answer"; }
  # an ssh-keygen that cannot verify security key signatures at all gives sig-invalid for a sound one
  if [ "$SIG_BASIS" = "not-verified sig-invalid" ] && [ "$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import owner_sig; print("no" if any(why for _, why in owner_sig.sk_probe()) else "yes")' "$lib" 2>/dev/null)" = no ]; then
    SIG_LINE+="; the ssh-keygen of this host does not verify every type of security key signature (qargi doctor, owner-sk), so for a tag signed with a security key the key tool can be the cause, not the tag"
  fi
}

# conditions -> SIGNED (the rule upgrade_signed), RULE_WHY and RULE_FIX (set when the rules are not understood), NEWVERBS, and NEEDS, one ID<TAB>REASON
# for each condition that fails. An answer of lib/upgrade_auto.py that is not whole reads as the strict rule and a failed condition.
conditions() {
  local out
  out=$(python3 -I "$lib/upgrade_auto.py" "$root" "$cur_sha" "$new_sha" "$cur_branch" "$kind" "$target") || out=''
  [[ $out == signed$'\t'*$'\nwhy\t'*$'\nrepair\t'*$'\nnew\t'*$'\nend' ]] ||
    out=$'signed\trequired\nwhy\tthe conditions could not be checked\nrepair\tlook at the installed checkout with qargi doctor\nnew\t\nrule\tthe conditions could not be checked\nend'
  mapfile -t NEEDS <<<"$out"
  SIGNED=${NEEDS[0]#*$'\t'}; RULE_WHY=${NEEDS[1]#*$'\t'}; RULE_FIX=${NEEDS[2]#*$'\t'}; NEWVERBS=${NEEDS[3]#*$'\t'}; NEEDS=("${NEEDS[@]:4:${#NEEDS[@]}-5}")
  [ "$QARGI_TOOL" = "$(readlink -f "$root")" ] || NEEDS=($'tool\t'"this is the qargi of $QARGI_TOOL, and only the installed one ($root) judges without words" "${NEEDS[@]}")
}
# waits_there -> the waiting finishes that the target could not go on with: it has no lib/finish_request.py, or a lower SCHEMA
waits_there() {
  local there
  there=$(g show "$new_sha:lib/finish_request.py" 2>/dev/null | sed -n 's/^SCHEMA = \([0-9][0-9]*\)\b.*/\1/p' | head -n 1)
  python3 -I -c '
import os, re, sys
sys.path.insert(0, sys.argv[1])
import finish_request as F
d = os.path.join(sys.argv[2], "finish-intent")
names = sorted(os.listdir(d)) if os.path.isdir(d) else []
if int(sys.argv[3] or 0) < F.SCHEMA:
    for p in sorted({m[1] for m in (re.fullmatch(r"(.+?)-feature-.+\.json", n) for n in names) if m}):
        for line in F.waits(sys.argv[2], p):
            print("%s: %s" % (p, line))' "$lib" "$live_state" "$there"
}

unsigned() { [ "$SIGNED" != any ] && [[ $SIG_BASIS != "signed "* ]]; }

cur_branch=$(g branch --show-current)
cur_sha=$(g rev-parse HEAD)
was_ref=''   # what the tag names here before the fetch, which replaces it
if [ -n "$TAG" ]; then kind=tag target=$TAG ref="refs/tags/$TAG"; label="tag $TAG"; fetch_spec="+refs/tags/$TAG:refs/tags/$TAG"
  was_ref=$(g rev-parse -q --verify "$ref") || was_ref=''
else BRANCH=${BRANCH:-$cur_branch}; [ -n "$BRANCH" ] || die "the installed tool is on a detached HEAD; give --branch or --tag"
  kind=branch target=$BRANCH ref="refs/remotes/origin/$BRANCH"; label="branch $BRANCH"; fetch_spec="+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"; fi

if [ -n "$was_ref" ]; then
  # Kept before the fetch can replace the tag, so that every later plan can tell. A dry run writes nothing, so it must not replace the tag either:
  # without the + git refuses to
  seen=$live_state/upgrade-replaced-tags
  if [ "${QARGI_DRY:-}" = 1 ]; then fetch_spec=${fetch_spec#+}
  elif ! grep -qxF "$TAG $was_ref" "$seen" 2>/dev/null; then
    ( umask 077; { [ -z "$(tail -c 1 "$seen" 2>/dev/null)" ] || echo; printf '%s %s\n' "$TAG" "$was_ref"; } >> "$seen" ) || fail "could not keep in $seen what $label is here, so a replaced tag would be forgotten; nothing was fetched"
  fi
fi
gw fetch --quiet origin "$fetch_spec" 8>&- || die "could not fetch $label from origin (git -C $root remote -v shows where it points; the sudo prompt needs a terminal$([ "${QARGI_DRY:-}" != 1 ] || [ -z "$was_ref" ] || echo "; a dry run does not take a tag that origin replaced, because it cannot remember that"))"
now_ref=$(g rev-parse --verify --quiet "$ref") || die "$label is not on origin"
new_sha=$(g rev-parse --verify --quiet "$now_ref^{commit}" 2>/dev/null) || fail "$label of origin (${now_ref:0:12}) $(no_commit_why g "$now_ref"); the installed checkout is not changed"

if [ "$cur_sha" = "$new_sha" ]; then echo "the installed tool at $root is already at $label ($(g rev-parse --short HEAD)); if an earlier upgrade stopped before its install, finish it with: $root/install.sh --user"; exit 0; fi

mode=checkout
if [ -z "$TAG" ] && [ "$BRANCH" = "$cur_branch" ]; then
  rc=0; why=$(LC_ALL=C g merge-base --is-ancestor "$cur_sha" "$new_sha" 2>&1) || rc=$?
  [ "$rc" -le 1 ] || fail "whether $label is a fast-forward of the installed tool cannot be told: $(git_why "$why"); the installed checkout is not changed"
  [ "$rc" = 0 ] || die "$label is not a fast-forward of the installed tool ($(g rev-parse --short HEAD)); the installed checkout is not changed"
  mode=fast-forward
fi

TAG_REF='' tag_object=none SIG_BASIS=none SIG_LINE=''
if [ -n "$TAG" ]; then
  TAG_REF=$now_ref
  [ "$(g cat-file -t "$TAG_REF" 2>/dev/null)" != tag ] || tag_object=$TAG_REF
  sig_state
fi
replaced=''   # an apply prints it before the token check, which can refuse for it
[ -z "$was_ref" ] || [ "$was_ref" = "$now_ref" ] || replaced="the tag $TAG here was ${was_ref:0:12} before this fetch; origin's is ${now_ref:0:12}, and the fetch replaced it"
# line N of the hashed text is label N of --basis, and each line after the last label is one more runtime
basis=("$root" "$cur_sha" "${cur_branch:+branch }${cur_branch:-detached}" "$kind" "$target" "$new_sha" "$tag_object" "$mode" "$SIG_BASIS")
if [ -n "$runtimes" ]; then while IFS=$'\t' read -r rt dir; do basis+=("$rt in $dir"); done <<<"$runtimes"; fi
token=$(printf '%s\n' "${basis[@]}" | plan_token --basis "root:path current:sha from:name kind:label target:ref commit:sha tag-object:name mode:label signature:name runtime:name" --verb upgrade --target "machine:$root")

if [ -z "$PLAN_ARG" ]; then
  conditions
  echo "upgrade $root: $(where "$cur_branch" "$cur_sha") -> $label $(g rev-parse --short "$new_sha") ($mode)"
  from_v=$(g show "$cur_sha:VERSION" 2>/dev/null) || from_v='?'
  to_v=$(g show "$new_sha:VERSION" 2>/dev/null) || to_v='?'
  echo "version: $(plain "$from_v") -> $(plain "$to_v")"
  if [ -n "$TAG" ]; then
    if [ "$tag_object" = none ]; then echo "tag $TAG: no tag object (a lightweight tag on ${new_sha:0:12})"; else echo "tag $TAG: tag object ${tag_object:0:12}"; fi
    if [ "$SIGNED" = any ]; then echo "signature: $SIG_LINE; shown only, the apply does not refuse it"
    else echo "signature: $SIG_LINE; the owner's rule upgrade_signed asks for a signed target"; fi
    [ -z "$replaced" ] || echo "note: $replaced"
  fi
  url=$(g remote get-url origin 2>/dev/null | ascii | sed -E 's#(://)[^/@]*@#\1#'); raw=$(g config --local --get remote.origin.url 2>/dev/null | ascii | sed -E 's#(://)[^/@]*@#\1#')
  echo "note: origin is $raw$([ "$url" = "$raw" ] || echo ", which your git configuration (url.insteadOf) sends to $url")${SUDO:+ (by your git configuration; the fetch ran through $SUDO, which can have another one)}"
  [ -z "$NEWVERBS" ] || echo "note: new verbs that run without your words, by the target's own table: $NEWVERBS"
  ahead=$(g rev-list --count "$cur_sha..$new_sha" 2>/dev/null) || ahead='?'
  behind=$(g rev-list --count "$new_sha..$cur_sha" 2>/dev/null) || behind='?'
  listed=''; if [ "$ahead" != '?' ] && [ "$ahead" -gt "$LISTED" ]; then listed=" (the newest $LISTED are listed)"; fi
  echo "commits: $ahead new$listed"; g log --oneline --no-decorate "-$LISTED" "$cur_sha..$new_sha" 2>/dev/null | ascii | sed 's/^/  /'
  [ "$behind" = 0 ] || echo "commits left behind: $behind that the installed checkout has and the target does not"
  g diff --ignore-submodules=none --stat "$cur_sha" "$new_sha" | tail -1 | sed 's/^/files:/'
  held=$(waits_there) || held='which finishes wait for origin could not be read'
  [ -z "$held" ] || printf 'note: the apply refuses this target, which cannot go on with a finish that waits: %s\n' "$held" | ascii
  words=' --approved "..."'
  if unsigned; then
    echo "note: the apply refuses this target, with the owner's words too: the rule upgrade_signed $([ -n "$RULE_WHY" ] && echo "reads as" || echo is) $SIGNED, and it carries no signature of a key in use here${RULE_WHY:+; not understood: $RULE_WHY; the way out: $RULE_FIX}"
  elif [ ${#NEEDS[@]} = 0 ]; then words=''; echo "note: needs no words of the owner: every condition holds now; the apply reads them again"
  else for v in "${NEEDS[@]}"; do echo "note: needs the owner's words [${v%%$'\t'*}]: ${v#*$'\t'}"; done; fi
  if [ -n "$runtimes" ]; then
    echo "runtimes recorded for the install (install.sh --user of the new checkout refreshes each):"
    while IFS=$'\t' read -r rt dir; do echo "  $rt in $dir"; done <<<"$runtimes"
  elif [ -n "$command_only" ]; then
    echo "runtimes: none, the command is installed without skills; install.sh --user of the new checkout relinks it and adds no runtime"
  else
    echo "runtimes: none recorded in $liveconf/install.d, so the apply refuses; install one first: $root/install.sh --user"
  fi
  if edits=$(g --no-optional-locks status --porcelain --untracked-files=no 2>/dev/null); then
    [ -z "$edits" ] || echo "note: tracked files of the installed checkout differ from its commit: $(wc -l <<<"$edits") (git -c safe.directory=$root -C $root status names them); the plan does not cover local edits and the apply does not remove them, and git refuses the move when the target changes the same file"
  else echo "note: whether tracked files of the installed checkout were edited is not checked (git status failed)"; fi
  echo "what approving runs: install.sh --user of the target commit, as you (it relinks the recorded runtimes and adds missing baseline packs to your library, unlinked); where you cannot write to the installed checkout, the git commands that move it and the compile of its lib/ to bytecode run with sudo (QARGI_SUDO names another command)"
  echo "after the apply, the version installed checks every stored project (qargi doctor --stored, offline); that check changes nothing"
  echo "plan token: $token   (apply with: --plan $token$words; qargi plan show $token lists what it covers)"
  exit 0
fi

[ -z "$replaced" ] || echo "note: $replaced"
need_plan "$token"
# the fetch above can wait at a password prompt
at_branch=$(g branch --show-current); at_sha=$(g rev-parse HEAD)
[ "$at_sha" = "$cur_sha" ] && [ "$at_branch" = "$cur_branch" ] ||
  fail "the installed checkout moved during the apply (now $(where "$at_branch" "$at_sha"), planned $(where "$cur_branch" "$cur_sha")); nothing was changed; plan again"
# read again, before the checkout moves
conditions
held=$(waits_there) || fail "whether a finish waits for origin could not be read; the installed checkout is not changed"
[ -z "$held" ] || { printf '  %s\n' "$held" | ascii >&2; refuse finish-request-waits; }
if unsigned; then
  if [ -n "$RULE_WHY" ]; then ( refuse upgrade-rules-unread ) || rc=$?; printf '  not understood: %s\n  repair: %s\n' "$RULE_WHY" "$RULE_FIX" >&2
  else ( refuse upgrade-unsigned ) || rc=$?; fi
  if [ -n "$TAG" ]; then echo "  here: $label: $SIG_LINE" >&2; else echo "  here: $label is no tag, and only the signature of a tag is checked" >&2; fi
  exit "$rc"
fi
# install.sh --user writes its records here once the checkout has moved: tried before that, with more bytes than they take
conf_writes() {
  local d t
  for d in "$liveconf" "$liveconf/install.d"; do
    [ -d "$d" ] || continue
    t=$(mktemp "$d/.qargi-upgrade.XXXXXX") || return 1
    head -c 262144 /dev/zero > "$t" || { rm -f -- "$t"; return 1; }
    rm -f -- "$t" || return 1
  done
  chmod 700 "$liveconf"
}
conf_writes || fail "$liveconf cannot be written (above), and install.sh --user of the target writes there; the installed checkout is not changed"
if [ -n "$cur_branch" ]; then back=$(printf 'checkout -B %q' "$cur_branch"); else back='checkout --detach'; fi
back=$(printf '%sgit -C %q %s %s && %q --user' "${SUDO:+$SUDO }" "$root" "$back" "$cur_sha" "$root/install.sh")
if [ -n "$APPROVED" ]; then audit "$label $(g rev-parse --short "$new_sha")"
elif [ ${#NEEDS[@]} != 0 ]; then
  ( refuse upgrade-needs-words "conditions=$(printf '%s\n' "${NEEDS[@]%%$'\t'*}" | paste -sd,)" ) || rc=$?
  printf '  %s\n' "${NEEDS[@]/$'\t'/: }" >&2
  exit "$rc"
else
  audit "$label $cur_sha -> $new_sha, without words: its conditions held; back: $back"
fi
# git merge --ff-only succeeds and does nothing when HEAD is already past the planned commit, and a user who writes there by hand does not share
# the lock: nothing of the checkout runs unless HEAD is the planned commit on the planned branch (detached for a tag)
moved_ok() {
  local want=$BRANCH
  at_branch=$(g branch --show-current); at_sha=$(g rev-parse HEAD)
  if [ "$at_sha" = "$new_sha" ] && [ "$at_branch" = "$want" ]; then return 0; fi
  audit "$label: stopped, the checkout is at $(where "$at_branch" "$at_sha")"
  fail "the installed checkout is not where the plan moves it: $root is now at $(where "$at_branch" "$at_sha"), planned $(where "$want" "$new_sha"). Something else moved it during the apply. Nothing of it was run and install.sh was not: look at it (git -c safe.directory=$root -C $root log), then plan again with qargi upgrade"
}

not_moved() { audit "$label: git did not move the checkout, it is at $(where "$(g branch --show-current)" "$(g rev-parse HEAD)")"; die "$1"; }
# to the commit id of the plan, never to a name that can move
if [ "$mode" = fast-forward ]; then gw merge --quiet --ff-only "$new_sha" 8>&- || not_moved "could not fast-forward $root"
elif [ -n "$TAG" ]; then gw checkout --quiet --detach "$new_sha" 8>&- || not_moved "could not check out $label"
else
  gw checkout --quiet -B "$BRANCH" "$new_sha" 8>&- || not_moved "could not check out $label"
  moved_ok
  gw branch --quiet --set-upstream-to="origin/$BRANCH" "$BRANCH" >/dev/null 2>&1 8>&- || true   # a checkout of an id sets no upstream
fi
moved_ok
# Compiled by the one who owns the checkout, since the guard is imported from it on every tool call of a member; compiling runs nothing of it.
if [ -n "$SUDO" ]; then $SUDO python3 -I -m compileall -q "$root/lib" >/dev/null 2>&1 || echo "qargi: note: the bytecode of $root/lib was not compiled, so qargi __guard starts slower (run: $SUDO python3 -I -m compileall -q $root/lib)" >&2; fi
"$root/install.sh" --user || die "the checkout moved but install.sh --user failed; run $root/install.sh --user yourself, or go back with: $back"
if [ -n "$APPROVED" ]; then echo "upgraded $root to $label $(g rev-parse --short "$new_sha") (approved: $APPROVED)"
else
  echo "upgraded $root to $label $(g rev-parse --short "$new_sha") from $(g rev-parse --short "$cur_sha") (without the owner's words: every condition held)"
  echo "the way back: $back   (store the rule upgrade=ask with it, or the next upgrade goes forward again)"
fi
exec 8>&-   # what follows only reads and reports: nothing in it makes a finished upgrade fail
# doctor --stored answers 0, or 1 on a failure; any other status, or no output, is a check that did not run (a version without --stored, for one).
# The limit is more than twice what doctor gives one of its verbs, so that one slow verb does not end the check. timeout puts the check in a process
# group of its own, which the interrupt key does not reach, so the interrupt is passed on.
echo "checking every stored project with the version now installed (qargi doctor --stored, offline; at most 5 minutes)"
err=$(mktemp) || err=/dev/null
rc=0; st=$(timeout -k 10 300 "$root/bin/qargi" doctor --stored 2>"$err" </dev/null & p=$!; trap 'kill "$p" 2>/dev/null; [ "$err" = /dev/null ] || rm -f "$err"; trap - INT; kill -INT "$BASHPID"' INT; wait "$p") || rc=$?
case $rc in
  124|137) why="stopped at the limit of 5 minutes";;
  # timeout prints the quotes of a UTF-8 locale; LC_ALL=C for it would be the locale of the check too
  *) why=$(git_why "$(tail -c 4000 "$err" 2>/dev/null | LC_ALL=C sed "s/\xe2\x80[\x98\x99]/'/g")"); why="exit $rc${why:+: $why}";;
esac
[ "$err" = /dev/null ] || rm -f "$err"
if [ "$rc" -le 1 ] && [ -n "$st" ]; then
  printf 'stored projects, checked by the version now installed (qargi doctor --stored, offline; nothing was changed):\n%s\n' "$st"
else
  echo "qargi: note: the stored projects were not checked (qargi doctor --stored: $why); run qargi doctor PROJECT for each" >&2
fi

st=$(python3 -I "$lib/packs_check.py" stale "$root/packs" "$DA_CONF/packs" 2>/dev/null || true)
[ -z "$st" ] || printf 'skills in your library that differ from the shipped ones (nothing was changed):\n%s\n' "$(sed 's/^/  /' <<<"$st")"
