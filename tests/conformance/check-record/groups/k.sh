# shellcheck shell=bash source=../lib.sh
# Group K of the check-record/1 conformance suite: the key (spec section 3; fixtures-plan section 4).
# The key is (tree, base, checks digest, env). The commit id, the branch names and the sandbox profile are no part of it.

# k_files TREE BASE DIGEST ENV: the record files of a key that holds a pending record and its pass record (with their signatures),
# as ledger_files prints them.
k_files() {
  local k=$1/$2/$3/$4
  printf '%s\n' "$k/0000.pending.json" "$k/0000.pending.json.sig" "$k/0001.pass.json" "$k/0001.pass.json.sig"
}

fx_K01() { # the key directory is tree/base/digest/env
  local dig k
  mkfixrepo
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$ST_TREE" "$TREE_S1" "tree of the status line"
  expect_eq "$ST_BASE" "$B0" "base of the status line"
  expect_eq "$ST_DIGEST" "$dig" "digest of the status line"
  expect_eq "$ST_ENV" none "env of the status line"
  expect_eq "$k" "$L/check-record-1/$TREE_S1/$B0/$dig/none" "the key directory"
  expect_file "$k/0000.pending.json"
  expect_file "$k/0001.pass.json"
  expect_eq "$(ledger_files)" "$(k_files "$TREE_S1" "$B0" "$dig" none)" "the files of the ledger"
  expect_eq "$(jget "$k/0001.pass.json" /key/tree)" "$TREE_S1" "/key/tree"
  expect_eq "$(jget "$k/0001.pass.json" /key/base)" "$B0" "/key/base"
  expect_eq "$(jget "$k/0001.pass.json" /key/checks_digest)" "$dig" "/key/checks_digest"
  expect_eq "$(jget "$k/0001.pass.json" /key/env)" none "/key/env"
}

fx_K02() { # the commit id is no part of the key: another commit with the same tree and the same base has the pass
  local s1b
  mkfixrepo
  mkchecks 'a true\n'
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  s1b=$(mkc "$REPO" "$B0" 'the subject, another message' 's1.txt=subject 1\n') || fail "cannot make the second commit"
  [ "$s1b" != "$S1" ] || fail "the harness made no other commit"
  expect_eq "$(treeof "$s1b")" "$TREE_S1" "the tree of the second commit"
  expect_eq "$(cr_git -C "$REPO" rev-parse "$s1b^")" "$B0" "the parent of the second commit"
  snap_ledger
  gate check --commit "$s1b" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$ST_TREE" "$TREE_S1" "tree of the status line"
  expect_eq "$ST_BASE" "$B0" "base of the status line"
  expect_ledger_unchanged
  # a run reuses the pass as well: it prints it and runs nothing
  gate run --commit "$s1b" --checks "$CHECKS"
  expect_status 0 pass
  expect_ledger_unchanged
}

fx_K03() { # the base is part of the key: the same tree on another parent is another key
  local p2 s2 dig
  mkfixrepo
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  p2=$(mkc "$REPO" "$B0" 'another base with the same trust set' 'other.txt=other\n') || fail "cannot make the other base"
  s2=$(mkct "$REPO" "$TREE_S1" 'the tree of S1 on another parent' "$p2") || fail "cannot make S2"
  expect_eq "$(treeof "$s2")" "$TREE_S1" "the tree of S2"
  expect_eq "$(cr_git -C "$REPO" show "$p2:.check-record/allowed_signers")" "$(cr_git -C "$REPO" show "$B0:.check-record/allowed_signers")" "the trust set of the other base"
  snap_ledger
  gate check --commit "$s2" --checks "$CHECKS"
  expect_status 1 none
  expect_eq "$ST_TREE" "$TREE_S1" "tree of the status line"
  expect_eq "$ST_BASE" "$p2" "base of the status line"
  expect_eq "$ST_DIGEST" "$dig" "digest of the status line"
  expect_ledger_unchanged
}

fx_K04() { # the env is part of the key
  local dig k
  mkfixrepo
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  gate check --commit "$S1" --checks "$CHECKS" --env abc123def456
  expect_status 1 none
  expect_eq "$ST_ENV" abc123def456 "env of the status line"
  # a run under that env writes its records in the key directory whose last component is the env, beside the one of env none
  k=$(keydir "$TREE_S1" "$B0" "$dig" abc123def456)
  gate run --commit "$S1" --checks "$CHECKS" --env abc123def456
  expect_status 0 pass
  expect_eq "$ST_ENV" abc123def456 "env of the status line of the run"
  expect_file "$k/0001.pass.json"
  expect_file "$(keydir "$TREE_S1" "$B0" "$dig" none)/0001.pass.json" "the records of env none"
  expect_eq "$(jget "$k/0001.pass.json" /key/env)" abc123def456 "/key/env"
  gate check --commit "$S1" --checks "$CHECKS" --env abc123def456
  expect_status 0 pass
}

fx_K05() { # a root commit: the base is root, and the trust set comes from --trust
  local r tr dig k f
  mkfixrepo
  r=$(mkc "$REPO" - 'a root commit' 'r.txt=root\n') || fail "cannot make the root commit"
  tr=$W/trust
  mkdir "$tr"
  for f in allowed_signers sandbox_profiles envs; do
    cr_git -C "$REPO" show "$B0:.check-record/$f" > "$tr/$f" || fail "cannot read the trust set of B0"
  done
  mkchecks 'b test "$GATE_BASE" = root\n'
  dig=$(digest "$CHECKS")
  k=$(keydir "$(treeof "$r")" root "$dig" none)
  # a root commit has no trusted revision: without --trust the call is refused (spec 10.3)
  snap_ledger
  gate run --commit "$r" --checks "$CHECKS"
  expect_status 2 -
  expect_ledger_unchanged
  # shellcheck disable=SC2034 # read by the post-fixture hooks of lib.sh: the verifier needs the trust set of a root key
  FX_TRUST=$tr
  gate run --commit "$r" --checks "$CHECKS" --trust "$tr"
  expect_status 0 pass
  expect_eq "$ST_BASE" root "base of the status line"
  expect_eq "$ST_TREE" "$(treeof "$r")" "tree of the status line"
  expect_file "$k/0001.pass.json"
  expect_eq "$(jget "$k/0001.pass.json" /key/base)" null "/key/base"
  expect_eq "$(jget "$k/0001.pass.json" /subject/parents)" '[]' "/subject/parents"
  expect_eq "$(jget "$k/0001.pass.json" /steps/0/result)" pass "step b (GATE_BASE is root)"
  expect_eq "$(ledger_files)" "$(k_files "$(treeof "$r")" root "$dig" none)" "the files of the ledger"
}

fx_K06() { # GATE_BASE is the first parent of a merge commit
  local y tm m dig k
  mkfixrepo
  y=$(mkc "$REPO" "$B0" 'a side commit' 'side.txt=side\n') || fail "cannot make the side commit"
  tm=$(treeof "$(mkc "$REPO" "$S1" 'the tree of the merge' 'side.txt=side\n')") || fail "cannot make the tree of the merge"
  m=$(mkct "$REPO" "$tm" 'a merge commit' "$S1" "$y") || fail "cannot make the merge commit"
  cat > "$W/checks" <<'EOF'
b test "$GATE_BASE" = "$(git rev-parse HEAD^1)"
EOF
  CHECKS=$W/checks
  dig=$(digest "$CHECKS")
  k=$(keydir "$tm" "$S1" "$dig" none)
  gate run --commit "$m" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "$ST_BASE" "$S1" "base of the status line"
  expect_file "$k/0001.pass.json"
  expect_eq "$(jget "$k/0001.pass.json" /key/base)" "$S1" "/key/base"
  expect_eq "$(jget "$k/0001.pass.json" /subject/parents/0)" "$S1" "/subject/parents/0"
  expect_eq "$(jget "$k/0001.pass.json" /subject/parents/1)" "$y" "/subject/parents/1"
}

fx_K07() { # an unknown revision
  local rev now
  mkfixrepo
  mkchecks 'a true\n'
  for rev in nosuch 0123456789abcdef0123456789abcdef01234567; do
    snap_ledger
    gate run --commit "$rev" --checks "$CHECKS"
    [ "$RC" = 2 ] || fail "--commit $rev: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
    [ -z "$WORD" ] || fail "--commit $rev: a status line '$STATUS' was printed, wanted none"
    now=$(cr_ledger_entries "$L")
    [ "$now" = "$SNAP" ] || fail "--commit $rev: the ledger changed: [$(printf '%s' "$now" | tr '\n' ' ')]"
  done
  return 0
}

fx_K08() { # a sha256 repository: 64-hex oids in the key and in the record
  local dig k
  mkfixrepo sha256
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  expect_eq "${#S1}" 64 "the length of the subject oid the harness made"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_eq "${#ST_TREE}" 64 "the length of tree= in the status line"
  expect_eq "$ST_TREE" "$TREE_S1" "tree of the status line"
  expect_eq "$ST_BASE" "$B0" "base of the status line"
  expect_file "$k/0001.pass.json"
  expect_eq "$(jget "$k/0001.pass.json" /subject/object_format)" sha256 "/subject/object_format"
  expect_eq "$(jget "$k/0001.pass.json" /subject/commit)" "$S1" "/subject/commit"
  expect_eq "$(jget "$k/0001.pass.json" /subject/parents/0)" "$B0" "/subject/parents/0"
  expect_eq "$(jget "$k/0001.pass.json" /key/tree)" "$TREE_S1" "/key/tree"
  expect_eq "$(jget "$k/0001.pass.json" /key/base)" "$B0" "/key/base"
}
