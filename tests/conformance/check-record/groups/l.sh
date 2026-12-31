# shellcheck shell=bash source=../lib.sh
# Group L of the check-record/1 suite: the per-key lock, pending, aborted and interrupted records (spec 6.7 to 6.9).
# A step's process is found by a duration unique to the fixture, so no fixed sleep decides an order; a round whose step had ended is retried longer.

l_running() { local s; s=$(cat "/proc/$1/stat" 2>/dev/null) || return 1; s=${s##*) }; [ "${s%% *}" != Z ]; }
l_ended() { ! l_running "$1"; }

l_gone() { ! alive "$1"; }
# l_wait PID SECONDS CMD...: 1 on timeout, or when PID ended and CMD still fails.
l_wait() {
  local pid=$1 n=$(( $2 * 20 )); shift 2
  while [ "$n" -gt 0 ]; do
    "$@" && return 0
    l_running "$pid" || { "$@"; return; }
    sleep 0.05; n=$((n - 1))
  done
  return 1
}

l_key() { K=$(keydir "$TREE_S1" "$B0" "$(digest "$1")" "${2:-none}") || fail "cannot compute the key directory"; }

l_records_are() {
  local want have
  want=$(printf '%s\n' "$@" | LC_ALL=C sort)
  have=$( [ -d "$K" ] && find "$K" -maxdepth 1 -type f ! -name lock ! -name '*.log' ! -name '.*' -printf '%f\n' | LC_ALL=C sort)
  [ "$have" = "$want" ] || fail "the key directory holds [$(printf '%s' "$have" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]"
}

l_jtrue() { python3 -I -c 'import json, sys; r = json.load(open(sys.argv[1], "rb")); sys.exit(0 if eval(sys.argv[2]) else 1)' "$1" "$2"; }

l_start() {
  mkchecks "a sleep $1\n"
  l_key "$CHECKS"
  gate_bg A run --commit "$S1" --checks "$CHECKS"
  if ! l_wait "$BG_PID" 30 alive "sleep $1"; then
    gate_wait A
    fail "step a of run A never ran (exit $RC; status: ${STATUS:--}; stderr: $(cr_tail "$ERR"))"
  fi
  expect_file "$K/0000.pending.json" "the pending record of run A while its step runs"
}

l_dead() {
  local dur; dur=$(cr_dur 30)
  mkfixrepo
  l_start "$dur"
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait A
  wait_until 5 l_gone "sleep $dur" || fail "5 s after the gate was killed a process of step a is alive (spec 6.4: the sandbox dies with the gate)"
}
# l_forge: $FX/forge.py plants a signed interrupted fail under the append lock (.sig before .json); exit 3 when that seq is taken.
l_forge() {
  cat > "$FX/forge.py" <<'PY'
import fcntl, hashlib, json, os, re, subprocess, sys, time

def canon(o):
    return json.dumps(o, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')

def sha(b):
    return hashlib.sha256(b).hexdigest()

def put(path, data):
    d, n = os.path.split(path)
    tmp = os.path.join(d, '.crfx.%d.%s' % (os.getpid(), n))
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(tmp, path)
    except FileExistsError:
        os.unlink(tmp)
        sys.exit(3)
    os.unlink(tmp)

def append(ledger, keyfile, rec):
    root = os.path.join(ledger, 'check-record-1')
    k = rec['key']
    kd = os.path.join(root, k['tree'], k['base'] or 'root', k['checks_digest'], k['env'])
    os.makedirs(kd, exist_ok=True)
    fd = os.open(os.path.join(root, 'append.lock'), os.O_RDWR | os.O_CREAT, 0o644)
    deadline = time.time() + 30
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() > deadline:
                sys.exit('forge: the append lock was not free within 30 s')
            time.sleep(0.05)
    names = [x for x in os.listdir(kd) if re.fullmatch(r'[0-9]{4}\.(pending|pass|fail|aborted)\.json', x)]
    if any(int(x[:4]) == rec['seq'] for x in names):
        sys.exit(3)
    if rec['seq'] > 0:
        before = [x for x in names if int(x[:4]) == rec['seq'] - 1]
        if len(before) != 1:
            sys.exit('forge: no single record of seq %d in %s' % (rec['seq'] - 1, kd))
        rec['prev'] = sha(open(os.path.join(kd, before[0]), 'rb').read())
    else:
        rec['prev'] = None
    head = os.path.join(root, 'HEAD')
    if os.path.exists(head):
        n, h, _ = open(head).read().split(' ')
        rec['ledger_seq'], rec['ledger_prev'] = int(n) + 1, h
    else:
        rec['ledger_seq'], rec['ledger_prev'] = 0, None
    known = []
    for d, _, fs in os.walk(os.path.join(root, k['tree'])):
        for f in fs:
            if re.fullmatch(r'[0-9]{4}\.(pending|pass|fail|aborted)\.json', f):
                b = open(os.path.join(d, f), 'rb').read()
                known.append((json.loads(b), sha(b)))
    named = {o.get('tree_prev') for o, _ in known}
    tips = sorted((o['started'], s) for o, s in known if s not in named)
    rec['tree_prev'] = tips[-1][1] if tips else None
    data = canon(rec)
    tmp = os.path.join(kd, '.crfx.sign.%d.json' % os.getpid())
    with open(tmp, 'wb') as f:
        f.write(data)
    env = {x: v for x, v in os.environ.items() if x != 'SSH_AUTH_SOCK'}
    p = subprocess.run(['ssh-keygen', '-Y', 'sign', '-n', 'check-record/1', '-f', keyfile, tmp], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if p.returncode != 0:
        sys.exit('forge: ssh-keygen -Y sign failed: %s' % p.stderr.decode(errors='replace'))
    sig = open(tmp + '.sig', 'rb').read()
    os.unlink(tmp)
    os.unlink(tmp + '.sig')
    name = '%04d.%s.json' % (rec['seq'], rec['result'])
    put(os.path.join(kd, name + '.sig'), sig)
    put(os.path.join(kd, name), data)
    htmp = os.path.join(root, '.crfx.HEAD.%d' % os.getpid())
    with open(htmp, 'w') as f:
        f.write('%d %s %s\n' % (rec['ledger_seq'], sha(data), os.path.relpath(os.path.join(kd, name), root)))
        f.flush()
        os.fsync(f.fileno())
    os.replace(htmp, head)
    os.close(fd)

mode, ledger, keyfile, kd = sys.argv[1:5]
if mode != 'interrupt':
    sys.exit('forge: unknown mode %s' % mode)
pend = sorted(x for x in os.listdir(kd) if re.fullmatch(r'[0-9]{4}\.pending\.json', x))
if not pend:
    sys.exit('forge: no pending record in %s' % kd)
rec = json.load(open(os.path.join(kd, pend[-1]), 'rb'))
rec.update(seq=rec['seq'] + 1, result='fail', reason='interrupted', failed_step=None, ignored=[], log=None,
           ended=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
for s in rec['steps']:
    s.update(result='not-run', exit=None, seconds=None, reason=None)
append(ledger, keyfile, rec)
PY
}


fx_L01() {
  local round dur
  mkfixrepo
  for round in 5 15; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    snap_ledger
    gate run --commit "$S1" --checks "$CHECKS"
    if alive "sleep $dur"; then
      expect_status 1 busy
      expect_ledger_unchanged
      gate_wait A
      expect_status 0 pass
      l_records_are 0000.pending.json 0000.pending.json.sig 0001.pass.json 0001.pass.json.sig
      return 0
    fi
    note "round of $round s: step a ended before run B did; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before run B did, so the lock was never seen held"
}

fx_L02() {
  local round dur mt
  mkfixrepo
  for round in 5 15; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    snap_ledger
    mt=$(stat -c %y "$K/lock" 2>/dev/null)
    gate check --commit "$S1" --checks "$CHECKS"
    if alive "sleep $dur"; then
      expect_status 1 busy
      expect_ledger_unchanged
      expect_eq "$(stat -c %y "$K/lock" 2>/dev/null)" "$mt" "the mtime of K/lock after check"
      gate_wait A
      expect_status 0 pass
      return 0
    fi
    note "round of $round s: step a ended before the check did; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before the check did, so the lock was never seen held"
}

fx_L03() {
  local round dur snap rel
  mkfixrepo
  for round in 2 10; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    snap=$FX/snap.$round
    rel=${K#"$L"/}
    mkdir -p "$snap/$rel"
    cp "$K/0000.pending.json" "$K/0000.pending.json.sig" "$snap/$rel/" 2>/dev/null
    if alive "sleep $dur" && [ -z "$(find "$K" -maxdepth 1 -name '0001.*' -print -quit)" ]; then
      [ -f "$snap/$rel/0000.pending.json.sig" ] || fail "K/0000.pending.json was in place without its .sig (spec 9.1: the .sig goes first)"
      cr_verify key --ledger "$snap" --tree "$TREE_S1" --base "$B0" --digest "$(digest "$CHECKS")" --env none --repo "$REPO"
      [ "$CR_VRC" = 0 ] && printf '%s\n' "$CR_VOUT" | grep -qx 'ok 0000.pending.json' \
        || fail "the pending record seen while step a ran does not verify (exit $CR_VRC): $(cr_vtail)"
      gate_wait A
      expect_status 0 pass
      expect_file "$K/0001.pass.json"
      return 0
    fi
    note "round of $round s: step a ended before the pending record was copied; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before the pending record could be checked"
}

fx_L04() {
  l_dead
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0000.pending.json.sig
}

fx_L05() {
  local f p
  l_dead
  p=$K/0000.pending.json
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
  f=$K/0001.fail.json
  expect_eq "$(jget "$f" /reason)" interrupted "/reason"
  expect_eq "$(jget "$f" /failed_step)" null "/failed_step"
  expect_eq "$(jget "$f" /log)" null "/log"
  expect_eq "$(jget "$f" /prev)" "$(sha256_file "$p")" "/prev"
  expect_eq "$(jget "$f" /runner/sandbox)" "$(jget "$p" /runner/sandbox)" "/runner/sandbox"
  expect_eq "$(jget "$f" /run_id)" "$(jget "$p" /run_id)" "/run_id (spec 8: an interrupted fail carries the dead run's)"
  l_jtrue "$f" 'all(s["result"] == "not-run" for s in r["steps"])' || fail "a step of the interrupted fail is not not-run: $(jget "$f" /steps)"
}

fx_L06() {
  l_dead
  gate run --commit "$S1" --checks "$CHECKS"
  [ "$WORD" != busy ] || fail "the next run is busy after the lock holder died: a lock that survives its holder (spec 6.7)"
  expect_status 1 fail
}

fx_L07() {
  local dur f p
  dur=$(cr_dur 30)
  mkfixrepo
  l_start "$dur"
  kill -TERM "$BG_PID" 2>/dev/null
  wait_until 20 l_ended "$BG_PID" || fail "the gate did not end within 20 s of SIGTERM"
  gate_wait A
  wait_until 5 l_gone "sleep $dur" || fail "5 s after the gate ended a process of step a is alive (spec 6.4: the sandbox dies with the gate)"
  l_records_are 0000.pending.json 0000.pending.json.sig
  gate check --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  p=$K/0000.pending.json
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
  f=$K/0001.fail.json
  expect_eq "$(jget "$f" /reason)" interrupted "/reason"
  expect_eq "$(jget "$f" /failed_step)" null "/failed_step"
  expect_eq "$(jget "$f" /log)" null "/log"
  expect_eq "$(jget "$f" /prev)" "$(sha256_file "$p")" "/prev"
}

fx_L08() {
  mkfixrepo
  mkchecks 'a false\nb echo ran-b\n'
  l_key "$CHECKS"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 1 fail
  expect_ledger_unchanged
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
}

fx_L09() {
  local lg
  mkfixrepo
  mkchecks 'a true\n'
  l_key "$CHECKS"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  lg=$(sha256_file "$K/0000.log" 2>/dev/null)
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_ledger_unchanged
  expect_eq "$(sha256_file "$K/0000.log" 2>/dev/null)" "$lg" "the sha256 of K/0000.log"
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.pass.json 0001.pass.json.sig
}

fx_L10() {
  local n
  mkfixrepo
  mkchecks 'a true\n'
  mkdir -p "$L/check-record-1"
  chmod 555 "$L/check-record-1"
  gate run --commit "$S1" --checks "$CHECKS"
  chmod 755 "$L/check-record-1"
  expect_status 1 error
  n=$(find "$L" -type f \( -name '*.json' -o -name '*.sig' \) | wc -l)
  expect_eq "$n" 0 "record and signature files under L/"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
}

fx_L11() {
  local f r
  mkfixrepo
  mkchecks 'a chmod 000 "$(git rev-parse --git-common-dir)/hooks"\n'
  l_key "$CHECKS"
  gate run --commit "$S1" --checks "$CHECKS" --sandbox none
  chmod -R u+rwX "$PR" 2>/dev/null
  expect_status 1 fail
  [ -z "$(find "$K" -maxdepth 1 -name '*.aborted.json' -print -quit 2>/dev/null)" ] || fail "an aborted record was written (spec 6.9: after the first step started, never aborted)"
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
  f=$K/0001.fail.json
  r=$(jget "$f" /reason)
  case $r in repo-changed|error) ;; *) fail "/reason is '$r', wanted repo-changed or error" ;; esac
  expect_eq "$(jget "$f" /failed_step)" a "/failed_step"
  # an env of its own gives a new key: the key does not depend on the profile
  l_key "$CHECKS" abc123def456
  gate run --commit "$S1" --checks "$CHECKS" --env abc123def456
  chmod -R u+rwX "$PR" 2>/dev/null
  expect_status 1 fail
  f=$K/0001.fail.json
  expect_file "$f"
  expect_eq "$(jget "$f" /reason)" exit "/reason under the sandbox profile"
  expect_eq "$(jget "$f" /failed_step)" a "/failed_step under the sandbox profile"
}

fx_L12() {
  local round dur rc
  mkfixrepo
  l_forge
  for round in 3 10; do
    dur=$(cr_dur "$round")
    l_start "$dur"
    python3 -I "$FX/forge.py" interrupt "$L" "$KEY" "$K"; rc=$?
    case $rc in 0|3) ;; *) fail "the harness could not plant the fail record (forge.py exit $rc)" ;; esac
    if [ "$rc" = 0 ] && alive "sleep $dur"; then
      gate_wait A
      expect_status 1 fail
      l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
      [ -z "$(find "$K" -name '*.pass.json' -print -quit)" ] || fail "run A wrote a pass record"
      return 0
    fi
    note "round of $round s: step a ended before the fail record was planted; trying a longer step"
    gate_wait A
  done
  fail "in every round step a ended before the fail record was planted"
}

fx_L13() {
  # only the signer of a dead pending record writes its interrupted fail (spec 6.8)
  local dur; dur=$(cr_dur 30)
  mkfixrepo
  mkbk || fail "mkbk failed"
  mkchecks "a sleep $dur\n"
  K=$(keydir "$(treeof "$SK")" "$BK" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate_bg A run --commit "$SK" --checks "$CHECKS"
  l_wait "$BG_PID" 30 alive "sleep $dur" || { gate_wait A; fail "step a of run A never ran (exit $RC; stderr: $(cr_tail "$ERR"))"; }
  kill -9 "$BG_PID" 2>/dev/null
  gate_wait A
  wait_until 5 l_gone "sleep $dur" || fail "5 s after the gate was killed a process of step a is alive"
  gate run --commit "$SK" --checks "$CHECKS" --key "$KEY2"
  expect_status 1 fail
  l_records_are 0000.pending.json 0000.pending.json.sig
  gate run --commit "$SK" --checks "$CHECKS"
  expect_status 1 fail
  l_records_are 0000.pending.json 0000.pending.json.sig 0001.fail.json 0001.fail.json.sig
  expect_eq "$(jget "$K/0001.fail.json" /reason)" interrupted "/reason"
  expect_eq "$(jget "$K/0001.fail.json" /runner/signer)" "$(jget "$K/0000.pending.json" /runner/signer)" "/runner/signer of the interrupted fail"
}
