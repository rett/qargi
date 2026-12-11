# shellcheck shell=bash disable=SC2034
# Shared part of the merger scripts of conformance group M (spec section 12, step 6, "Land"). A merger script is run by the
# implementation under test, outside the sandbox, with the caller's environment minus GIT_* and CHECK_RECORD_*; so everything it needs
# (the repository, the two refs, the expected tree) is on its command line, and it sets its own git identity and configuration.
#
# Options (every variant): --repo DIR --into REFNAME --from REFNAME --expect-tree TREE (all four required; REFNAMEs are full refnames)
#   --expect-base OID    the value of the placeholder {expect-base}; when given, the merger lands only on top of exactly this commit
#   --marker FILE        the merger appends a line to FILE as soon as it starts (the fixture asserts "the merger never ran")
#   --log FILE           the merger writes `key=value` lines to FILE: expect-tree, expect-base (when given), built-tree, outcome,
#                        and preview (with --require-preview)
#   --require-preview    check that `git for-each-ref refs/check-record/preview/` lists the preview commit (parents O and F, tree =
#                        the expected tree) under the name refs/check-record/preview/<its oid>, and log `preview=ok` or `preview=missing`
#
# A merger exits 0 after it moved the target, 1 when it refused (nothing moved), 2 on a usage error.

set -u

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME='Merger Author' GIT_AUTHOR_EMAIL=merger-author@example.invalid GIT_AUTHOR_DATE=2026-01-01T00:00:00Z
export GIT_COMMITTER_NAME='Merger Committer' GIT_COMMITTER_EMAIL=merger-committer@example.invalid GIT_COMMITTER_DATE=2026-01-01T00:00:00Z

MG_REPO=; MG_INTO=; MG_FROM=; MG_EXPECT_TREE=; MG_EXPECT_BASE=; MG_MARKER=; MG_LOG=; MG_REQUIRE_PREVIEW=0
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
      --repo|--into|--from|--expect-tree|--expect-base|--marker|--log)
        [ $# -ge 2 ] || mg_die "$1 needs a value"
        case $1 in
          --repo) MG_REPO=$2 ;; --into) MG_INTO=$2 ;; --from) MG_FROM=$2 ;; --expect-tree) MG_EXPECT_TREE=$2 ;;
          --expect-base) MG_EXPECT_BASE=$2 ;; --marker) MG_MARKER=$2 ;; --log) MG_LOG=$2 ;;
        esac
        shift 2 ;;
      --require-preview) MG_REQUIRE_PREVIEW=1; shift ;;
      *) mg_die "unknown argument '$1'" ;;
    esac
  done
  [ -n "$MG_REPO" ] && [ -n "$MG_INTO" ] && [ -n "$MG_FROM" ] && [ -n "$MG_EXPECT_TREE" ] || mg_die "--repo, --into, --from and --expect-tree are required"
  [ -z "$MG_MARKER" ] || printf 'ran\n' >> "$MG_MARKER"
  mg_log expect-tree "$MG_EXPECT_TREE"
  [ -z "$MG_EXPECT_BASE" ] || mg_log expect-base "$MG_EXPECT_BASE"
}

# mg_resolve: MG_O and MG_F, the commits of the two full refnames; with --expect-base, refuse unless MG_O is that commit.
mg_resolve() {
  MG_O=$(mg_git rev-parse --verify --quiet "$MG_INTO^{commit}") || mg_refuse "$MG_INTO does not resolve"
  MG_F=$(mg_git rev-parse --verify --quiet "$MG_FROM^{commit}") || mg_refuse "$MG_FROM does not resolve"
  if [ -n "$MG_EXPECT_BASE" ] && [ "$MG_EXPECT_BASE" != "$MG_O" ]; then
    mg_refuse "$MG_INTO is $MG_O, not the expected base $MG_EXPECT_BASE"
  fi
}

# mg_preview_check: the preview commit is held under refs/check-record/preview/<oid> at this moment (--require-preview).
mg_preview_check() {
  [ "$MG_REQUIRE_PREVIEW" = 1 ] || return 0
  local ref obj tree parents ok=missing
  while read -r ref obj; do
    [ -n "$ref" ] || continue
    [ "${ref##*/}" = "$obj" ] || continue
    tree=$(mg_git rev-parse "$obj^{tree}") || continue
    parents=$(mg_git rev-list --parents -n 1 "$obj" | cut -d' ' -f2-)
    if [ "$tree" = "$MG_EXPECT_TREE" ] && [ "$parents" = "$MG_O $MG_F" ]; then ok=ok; fi
  done < <(mg_git for-each-ref --format='%(refname) %(objectname)' refs/check-record/preview/)
  mg_log preview "$ok"
}

# mg_build_tree [lie]: MG_TREE is the tree of `merge --no-ff` of MG_O and MG_F; with `lie`, the tree has one more file, lie.txt.
mg_build_tree() {
  MG_TREE=$(mg_git merge-tree --write-tree "$MG_O" "$MG_F") || mg_refuse "the merge of $MG_FROM into $MG_INTO conflicts"
  if [ "${1:-}" = lie ]; then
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

# mg_require_expected_tree: refuse, before any ref moves, when the built tree is not the expected one.
mg_require_expected_tree() {
  [ "$MG_TREE" = "$MG_EXPECT_TREE" ] || mg_refuse "built tree $MG_TREE differs from the expected tree $MG_EXPECT_TREE"
}

# mg_land PARENT...: commit MG_TREE with these parents and move MG_INTO to it, compare-and-swap against MG_O.
mg_land() {
  local p; local -a pa=()
  for p in "$@"; do pa+=(-p "$p"); done
  MG_NEW=$(mg_git commit-tree "$MG_TREE" "${pa[@]}" -m "merge $MG_FROM into $MG_INTO") || mg_refuse "commit-tree failed"
  mg_git update-ref "$MG_INTO" "$MG_NEW" "$MG_O" || mg_refuse "$MG_INTO moved: the compare-and-swap against $MG_O failed"
  mg_log outcome "landed $MG_NEW"
}
