# shellcheck shell=bash source=../lib.sh
# Group D of the check-record/1 conformance suite: the checks digest, the pins and the golden record (spec section 5;
# fixtures-plan section 3). The digests are compared with the ones digest.py computes, never with what an implementation says alone.

# d_refused LABEL ARGS...: run S1 with the checks file CHECKS and ARGS; it must be refused: exit 2, no status line, no ledger change.
d_refused() {
  local label=$1 now; shift
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" "$@"
  [ "$RC" = 2 ] || fail "$label: exit $RC, wanted 2 (status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  [ -z "$WORD" ] || fail "$label: a status line '$STATUS' was printed, wanted none"
  now=$(cr_ledger_entries "$L")
  [ "$now" = "$SNAP" ] || fail "$label: the ledger changed: was [$(printf '%s' "$SNAP" | tr '\n' ' ')], now [$(printf '%s' "$now" | tr '\n' ' ')]"
  return 0
}

fx_D01() { # the worked example of spec 5
  mkfixrepo
  mkchecks '# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n'
  printf '#!/bin/sh\nexec make test\n' > "$W/run-tests.sh"
  expect_eq "$(sha256_file "$CHECKS")" 1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667 "sha256 of the checks file of spec 5"
  expect_eq "$(sha256_file "$W/run-tests.sh")" 4ce958798e7a2b471a52ec3041c1e854f38ea0a17a9ee864d9ae1fef0e767347 "sha256 of the pin of spec 5"
  gate check --commit "$S1" --checks "$CHECKS" --pin "$W/run-tests.sh"
  expect_status 1 none
  expect_eq "$ST_DIGEST" 06615fd79b78743f733b9cacb358ddf0b4740562cfba7776a8408cfd85ad9dfb "the digest of the status line"
}

fx_D02() { # the pins are sorted by name: the order on the command line does not matter
  local d1 d2 dig k
  mkfixrepo
  mkchecks 'x true\n'
  printf 'bbb\n' > "$W/b.sh"
  printf 'aaa\n' > "$W/a.sh"
  dig=$(digest "$CHECKS" "$W/a.sh" "$W/b.sh")
  gate check --commit "$S1" --checks "$CHECKS" --pin "$W/b.sh" --pin "$W/a.sh"
  expect_status 1 none
  d1=$ST_DIGEST
  gate check --commit "$S1" --checks "$CHECKS" --pin "$W/a.sh" --pin "$W/b.sh"
  expect_status 1 none
  d2=$ST_DIGEST
  expect_eq "$d1" "$d2" "the digests of the two orders"
  expect_eq "$d1" "$dig" "the digest of digest.py"
  # a later run, with the pins in the reverse order, records them sorted by name
  gate run --commit "$S1" --checks "$CHECKS" --pin "$W/b.sh" --pin "$W/a.sh"
  expect_status 0 pass
  expect_eq "$ST_DIGEST" "$dig" "the digest of the run"
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  expect_eq "$(jget "$k/0001.pass.json" /checks/pins/0/name)" a.sh "/checks/pins/0/name"
  expect_eq "$(jget "$k/0001.pass.json" /checks/pins/1/name)" b.sh "/checks/pins/1/name"
  expect_eq "$(jget "$k/0001.pass.json" /checks/pins/0/sha256)" "$(sha256_file "$W/a.sh")" "/checks/pins/0/sha256"
  expect_eq "$(jget "$k/0001.pass.json" /checks/pins/1/sha256)" "$(sha256_file "$W/b.sh")" "/checks/pins/1/sha256"
}

fx_D03() { # a pin cannot be forged by text in the checks file
  local h da db
  mkfixrepo
  printf 'pinned\n' > "$W/c1"
  h=$(sha256_file "$W/c1")
  # (a) the line that the pin would add to a naive digest is a step of the checks file, and there is no pin
  mkchecks "ok true\npin c1 $h\n" "$W/checks-a"
  gate check --commit "$S1" --checks "$W/checks-a"
  expect_status 1 none
  da=$ST_DIGEST
  expect_eq "$da" "$(digest "$W/checks-a")" "digest (a)"
  # (b) the checks file has the first step only, and the pin c1 has that sha256
  mkchecks 'ok true\n' "$W/checks-b"
  gate check --commit "$S1" --checks "$W/checks-b" --pin "$W/c1"
  expect_status 1 none
  db=$ST_DIGEST
  expect_eq "$db" "$(digest "$W/checks-b" "$W/c1")" "digest (b)"
  [ "$da" != "$db" ] || fail "the digests of (a) and (b) are equal ($da): a pin and text in the checks file collide"
  return 0
}

fx_D04() { # an !ignored declaration is part of the checks file bytes, so of the digest
  local d1
  mkfixrepo
  mkchecks 'a true\n' "$W/checks-1"
  mkchecks '!ignored build/\na true\n' "$W/checks-2"
  gate check --commit "$S1" --checks "$W/checks-1"
  expect_status 1 none
  d1=$ST_DIGEST
  expect_eq "$d1" "$(digest "$W/checks-1")" "digest without the declaration"
  gate check --commit "$S1" --checks "$W/checks-2"
  expect_status 1 none
  expect_eq "$ST_DIGEST" "$(digest "$W/checks-2")" "digest with the declaration"
  [ "$ST_DIGEST" != "$d1" ] || fail "the digest does not change with an !ignored declaration ($d1)"
  return 0
}

fx_D05() { # a pin that does not exist
  mkfixrepo
  mkchecks 'a true\n'
  d_refused "a pin that does not exist" --pin "$W/nofile"
}

fx_D06() { # two pins with one name
  mkfixrepo
  mkchecks 'a true\n'
  mkdir "$W/x" "$W/y"
  printf 'one\n' > "$W/x/t.sh"
  printf 'two\n' > "$W/y/t.sh"
  d_refused "two pins named t.sh" --pin "$W/x/t.sh" --pin "$W/y/t.sh"
}

fx_D07() { # a pin that is a directory
  mkfixrepo
  mkchecks 'a true\n'
  mkdir "$W/dir"
  d_refused "a directory as a pin" --pin "$W/dir/"
}

fx_D08() { # the private copy of a pin is run, not the original (rewritten in place while step w runs)
  local dig k want
  mkfixrepo
  # The step runs the pin with sh: spec 5 does not say that the copy keeps the execute bit of the original.
  mkchecks 'w sleep 2\np sh "$GATE_PINS/p.sh"\n'
  printf 'exit 0\n' > "$W/p.sh"
  dig=$(digest "$CHECKS" "$W/p.sh")
  want=$(sha256_file "$W/p.sh")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  gate_bg run run --commit "$S1" --checks "$CHECKS" --pin "$W/p.sh"
  wait_for "$k/0000.pending.json" 30 || fail "the pending record did not appear within 30 s"
  printf 'exit 1\n' > "$W/p.sh"
  gate_wait run
  expect_status 0 pass
  expect_eq "$ST_DIGEST" "$dig" "the digest is that of the original pin"
  expect_eq "$(jget "$k/0001.pass.json" /checks/pins/0/name)" p.sh "/checks/pins/0/name"
  expect_eq "$(jget "$k/0001.pass.json" /checks/pins/0/sha256)" "$want" "/checks/pins/0/sha256"
  expect_eq "$(jget "$k/0001.pass.json" /steps/1/result)" pass "step p"
}

fx_D09() { # the pins are read-only
  local dig k
  mkfixrepo
  cat > "$W/checks" <<'EOF'
w sh -c 'echo x >> "$GATE_PINS/p.sh"'
EOF
  CHECKS=$W/checks
  printf 'exit 0\n' > "$W/p.sh"
  dig=$(digest "$CHECKS" "$W/p.sh")
  k=$(keydir "$TREE_S1" "$B0" "$dig" none)
  gate run --commit "$S1" --checks "$CHECKS" --pin "$W/p.sh"
  expect_status 1 fail
  expect_eq "$(jget "$k/0001.fail.json" /failed_step)" w "/failed_step"
  expect_eq "$(jget "$k/0001.fail.json" /reason)" exit "/reason"
  expect_eq "$(cat "$W/p.sh")" 'exit 0' "the original pin"
}

fx_D10() { # golden record bytes: the pass record with its varying fields fixed equals golden/pass-record.json
  local k out
  need_cmds bash
  mkfixrepo
  mkchecks 'a true\n'
  k=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none)
  gate run --commit "$S1" --checks "$CHECKS" --sandbox default
  expect_status 0 pass
  expect_file "$k/0000.pending.json"
  expect_file "$k/0001.pass.json"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/id)" default "/runner/sandbox/id"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/sha256)" "$SHA_DEFAULT" "/runner/sandbox/sha256"
  expect_eq "$(jget "$k/0001.pass.json" /ledger_seq)" 1 "/ledger_seq"
  expect_eq "$(jget "$k/0001.pass.json" /run_id)" "$(jget "$k/0000.pending.json" /run_id)" "/run_id against the pending record's"
  # The fields that vary are replaced by the values golden/build-pass-record.sh documents; each is checked first. The golden record
  # agrees with its own definitions (rev 3, delta item D7: the digest, key.base, runner.shell and the step fields).
  out=$(python3 -I -c '
import hashlib, json, re, sys

pending_path, record_path, golden_path = sys.argv[1:4]
pending_bytes = open(pending_path, "rb").read()
record_bytes = open(record_path, "rb").read()
golden = open(golden_path, "rb").read()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


problems = []


def need(ok, why):
    if not ok:
        problems.append(why)


def is_str(x):
    return isinstance(x, str)


try:
    rec = json.loads(record_bytes.decode("ascii"))
    pend = json.loads(pending_bytes.decode("ascii"))
    need(canonical(rec) == record_bytes, "the record is not the canonical JSON of its own parse")
    stamp = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
    hex64 = re.compile(r"[0-9a-f]{64}\Z")
    pending_sha = hashlib.sha256(pending_bytes).hexdigest()
    for f in ("started", "ended"):
        need(is_str(rec[f]) and stamp.match(rec[f]), "/%s is not YYYY-MM-DDTHH:MM:SSZ" % f)
        rec[f] = "2026-01-01T00:00:00Z"
    for s in rec["steps"]:
        need(isinstance(s["seconds"], int) and not isinstance(s["seconds"], bool) and s["seconds"] >= 0, "a step has no integer seconds")
        s["seconds"] = 0
    need(is_str(rec["runner"]["tool"]) and re.match(r"[^/\s]+/\S+\Z", rec["runner"]["tool"]), "/runner/tool is not NAME/VERSION")
    rec["runner"]["tool"] = "fixture/0"
    need(is_str(rec["runner"]["host"]) and re.match(r"[\x21-\x7e]+\Z", rec["runner"]["host"]), "/runner/host is not an opaque id")
    rec["runner"]["host"] = "fixture-host"
    log = rec["log"]
    need(isinstance(log, dict) and sorted(log) == ["bytes", "sha256"] and is_str(log["sha256"]) and hex64.match(log["sha256"])
         and isinstance(log["bytes"], int) and not isinstance(log["bytes"], bool), "/log is not {sha256, bytes}")
    rec["log"] = {"bytes": 0, "sha256": "0" * 64}
    for f in ("prev", "ledger_prev", "tree_prev"):
        need(rec[f] == pending_sha, "/%s is not the sha256 of the pending record (%s, wanted %s)" % (f, rec[f], pending_sha))
        rec[f] = "0" * 64
    need(rec["run_id"] == pend["run_id"] and is_str(rec["run_id"]) and re.match(r"[0-9a-f]{32}\Z", rec["run_id"]),
         "/run_id is not the pending record\x27s 32 hex")
    rec["run_id"] = "0" * 32
    if not problems and canonical(rec) != golden:
        gold = json.loads(golden.decode("ascii"))
        for f in sorted(set(rec) | set(gold)):
            if rec.get(f, "<absent>") != gold.get(f, "<absent>"):
                problems.append("/%s differs: record %s, golden %s" % (f, json.dumps(rec.get(f, "<absent>"), sort_keys=True), json.dumps(gold.get(f, "<absent>"), sort_keys=True)))
        if not problems:
            problems.append("the canonical bytes differ from the golden file")
except Exception as e:
    problems.append("the record could not be read: %s: %s" % (type(e).__name__, e))
if problems:
    print("; ".join(problems))
    sys.exit(1)
' "$k/0000.pending.json" "$k/0001.pass.json" "$CR_DIR/golden/pass-record.json" 2>&1) || fail "the pass record is not the golden record: $out"
  return 0
}

fx_D11() { # the sandbox profile is outside the digest and the key: default and none give one digest and one key directory
  local dig k
  mkfixrepo
  mkchecks 'a true\n'
  dig=$(digest "$CHECKS")
  # check has no sandbox option (spec 13; X10): the two profiles are chosen where the records are written, in two ledgers.
  gate check --commit "$S1" --checks "$CHECKS" --ledger "$L"
  expect_status 1 none
  expect_eq "$ST_DIGEST" "$dig" "the digest of check (first ledger)"
  gate check --commit "$S1" --checks "$CHECKS" --ledger "$L2"
  expect_status 1 none
  expect_eq "$ST_DIGEST" "$dig" "the digest of check (second ledger)"
  gate run --commit "$S1" --checks "$CHECKS" --ledger "$L" --sandbox default
  expect_status 0 pass
  expect_eq "$ST_DIGEST" "$dig" "the digest of the run under default"
  gate run --commit "$S1" --checks "$CHECKS" --ledger "$L2" --sandbox none
  expect_status 0 pass
  expect_eq "$ST_DIGEST" "$dig" "the digest of the run under none"
  k=$(keydir "$TREE_S1" "$B0" "$dig" none "$L")
  expect_file "$k/0001.pass.json" "the record under default"
  k=$(keydir "$TREE_S1" "$B0" "$dig" none "$L2")
  expect_file "$k/0001.pass.json" "the record under none, in the same key directory"
  expect_eq "$(jget "$(keydir "$TREE_S1" "$B0" "$dig" none "$L")/0001.pass.json" /runner/sandbox/id)" default "/runner/sandbox/id under default"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/id)" none "/runner/sandbox/id under none"
  expect_eq "$(jget "$k/0001.pass.json" /runner/sandbox/sha256)" "$SHA_NONE" "/runner/sandbox/sha256 under none"
  expect_eq "$(ledger_files "$L2")" "$(ledger_files "$L")" "the record files of the two ledgers (one key directory)"
  gate check --commit "$S1" --checks "$CHECKS" --ledger "$L"
  expect_status 0 pass
  gate check --commit "$S1" --checks "$CHECKS" --ledger "$L2"
  expect_status 0 pass
}
