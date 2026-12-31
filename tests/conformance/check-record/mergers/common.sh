# shellcheck shell=bash disable=SC2034
# Shared part of the merger scripts of conformance group M (spec section 12, step 6). A merger runs outside the sandbox, with the caller's
# environment minus GIT_* and CHECK_RECORD_*; so everything it needs is on its command line, and it sets its own git identity.
#
# Options (every variant): --repo DIR --into REFNAME --from REFNAME --expect-commit OID --expect-base OID (all five required, full refnames)
#   --marker FILE        append a line to FILE at the start (the fixture asserts "the merger never ran")
#   --log FILE           `key=value` lines: env (the names of the GIT_* and CHECK_RECORD_* variables it was given), expect-commit, expect-base, built-tree (own-merge), outcome, preview (--require-preview)
#   --require-preview    log `preview=ok` when a ref refs/check-record/preview/<32 lowercase hex> holds the expected commit, else `preview=missing`
#   --other-tree         own-merge.sh: the tree gets one more file, lie.txt
#   --exit N             conforming.sh: exit N after the move
#   --wait FILE          conforming.sh: wait for FILE (60 s at most), then exit 1 without a move
#
# A merger exits 0 after it moved the target, 1 when it refused (nothing moved), 2 on a usage error.

set -u

MG_ENV=$(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\|CHECK_RECORD_[A-Za-z0-9_]*\)=.*/\1/p' | sort | paste -sd, -)

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME='Merger Author' GIT_AUTHOR_EMAIL=merger-author@example.invalid GIT_AUTHOR_DATE=2026-01-01T00:00:00Z
export GIT_COMMITTER_NAME='Merger Committer' GIT_COMMITTER_EMAIL=merger-committer@example.invalid GIT_COMMITTER_DATE=2026-01-01T00:00:00Z

MG_REPO=; MG_INTO=; MG_FROM=; MG_EXPECT_COMMIT=; MG_EXPECT_BASE=; MG_MARKER=; MG_LOG=; MG_REQUIRE_PREVIEW=0; MG_OTHER_TREE=0; MG_EXIT=0; MG_WAIT=
MG_O=; MG_F=; MG_TREE=; MG_NEW=

mg_git() { git -C "$MG_REPO" -c core.hooksPath=/dev/null -c commit.gpgsign=false "$@"; }
mg_log() { [ -z "$MG_LOG" ] || printf '%s=%s\n' "$1" "$2" >> "$MG_LOG"; }
mg_die() { echo "merger: $*" >&2; exit "${2:-2}"; }
# mg_refuse WHY: nothing moved; exit 1 (the merger's conforming refusal).
mg_refuse() { mg_log outcome refused; echo "merger: refused: $*" >&2; exit 1; }

# mg_parse ARGS...: read the options; start the marker and the log.
mg_parse() {
  while [ $# -gt 0 ]; do
    case $1 in
      --repo|--into|--from|--expect-commit|--expect-base|--marker|--log)
        [ $# -ge 2 ] || mg_die "$1 needs a value"
        case $1 in
          --repo) MG_REPO=$2 ;; --into) MG_INTO=$2 ;; --from) MG_FROM=$2 ;; --expect-commit) MG_EXPECT_COMMIT=$2 ;;
          --expect-base) MG_EXPECT_BASE=$2 ;; --marker) MG_MARKER=$2 ;; --log) MG_LOG=$2 ;;
        esac
        shift 2 ;;
      --require-preview) MG_REQUIRE_PREVIEW=1; shift ;;
      --other-tree) MG_OTHER_TREE=1; shift ;;
      --exit) MG_EXIT=$2; shift 2 ;;
      --wait) MG_WAIT=$2; shift 2 ;;
      *) mg_die "unknown argument '$1'" ;;
    esac
  done
  [ -n "$MG_REPO" ] && [ -n "$MG_INTO" ] && [ -n "$MG_FROM" ] && [ -n "$MG_EXPECT_COMMIT" ] && [ -n "$MG_EXPECT_BASE" ] ||
    mg_die "--repo, --into, --from, --expect-commit and --expect-base are required"
  [ -z "$MG_MARKER" ] || printf 'ran\n' >> "$MG_MARKER"
  mg_log env "$MG_ENV"
  mg_log expect-commit "$MG_EXPECT_COMMIT"
  mg_log expect-base "$MG_EXPECT_BASE"
}

# mg_resolve: MG_O and MG_F, the commits of the two full refnames; refuse unless MG_O is the expected base.
mg_resolve() {
  MG_O=$(mg_git rev-parse --verify --quiet "$MG_INTO^{commit}") || mg_refuse "$MG_INTO does not resolve"
  MG_F=$(mg_git rev-parse --verify --quiet "$MG_FROM^{commit}") || mg_refuse "$MG_FROM does not resolve"
  [ "$MG_EXPECT_BASE" = "$MG_O" ] || mg_refuse "$MG_INTO is $MG_O, not the expected base $MG_EXPECT_BASE"
}

# mg_preview_check: the expected commit is held under refs/check-record/preview/<oid> at this moment (--require-preview).
mg_preview_check() {
  [ "$MG_REQUIRE_PREVIEW" = 1 ] || return 0
  local ok=missing
  mg_git for-each-ref --format='%(refname) %(objectname)' refs/check-record/preview/ |
    grep -qE "^refs/check-record/preview/[0-9a-f]{32} $MG_EXPECT_COMMIT\$" && ok=ok
  mg_log preview "$ok"
}

# mg_build_tree: MG_TREE is the tree of `merge --no-ff` of MG_O and MG_F; with --other-tree it has one more file, lie.txt.
mg_build_tree() {
  MG_TREE=$(mg_git merge-tree --write-tree "$MG_O" "$MG_F") || mg_refuse "the merge of $MG_FROM into $MG_INTO conflicts"
  if [ "$MG_OTHER_TREE" = 1 ]; then
    local idx blob
    idx=$(mg_git rev-parse --absolute-git-dir)/merger-index.$$
    rm -f "$idx"
    GIT_INDEX_FILE=$idx mg_git read-tree "$MG_TREE" || mg_refuse "read-tree failed"
    blob=$(printf 'an ungated file\n' | mg_git hash-object -w --stdin) || mg_refuse "hash-object failed"
    GIT_INDEX_FILE=$idx mg_git update-index --add --cacheinfo "100644,$blob,lie.txt" || mg_refuse "update-index failed"
    MG_TREE=$(GIT_INDEX_FILE=$idx mg_git write-tree) || mg_refuse "write-tree failed"
    rm -f "$idx"
  fi
  mg_log built-tree "$MG_TREE"
}

# mg_move COMMIT: move MG_INTO to it, compare-and-swap against MG_O.
mg_move() {
  mg_git update-ref "$MG_INTO" "$1" "$MG_O" || mg_refuse "$MG_INTO moved: the compare-and-swap against $MG_O failed"
  mg_log outcome "landed $1"
}

# mg_land_own PARENT...: what no conforming merger does: commit MG_TREE with these parents and move MG_INTO to that commit.
mg_land_own() {
  local p; local -a pa=()
  for p in "$@"; do pa+=(-p "$p"); done
  MG_NEW=$(mg_git commit-tree "$MG_TREE" "${pa[@]}" -m "merge $MG_FROM into $MG_INTO") || mg_refuse "commit-tree failed"
  mg_move "$MG_NEW"
}
