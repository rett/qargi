# shellcheck shell=bash source=../lib.sh
# Group S of the check-record/1 conformance suite: records and signatures (spec 7, 8, 9.1, 10.1, 10.2, 10.3; fixtures-plan section
# 10). The s_* functions are helpers of these fixtures; nothing runs when the file is sourced.

# s_k01: K01 (run S1 with "a true", a pass). Sets CHECKS and K.
s_k01() {
  mkfixrepo
  mkchecks 'a true\n'
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  expect_file "$K/0000.pending.json"
  expect_file "$K/0001.pass.json"
}
# s_r01: R01 on the same repository (run S1 with "a false" then "b echo ran-b", a fail). Sets KR.
s_r01() {
  local c=$W/checks-r01
  mkchecks 'a false\nb echo ran-b\n' "$c"
  KR=$(keydir "$TREE_S1" "$B0" "$(digest "$c")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$c"
  expect_status 1 fail
  expect_file "$KR/0001.fail.json"
}
# s_counted NAME: the listener NAME counted at least one connection.
s_counted() { [ "$(listener_count "$1")" -ge 1 ]; }
# s_records DIR: the record files of a key directory, one path per line.
s_records() { find "$1" -maxdepth 1 -type f -name '[0-9][0-9][0-9][0-9].*.json' | LC_ALL=C sort; }
# s_key_exit2 ARGS...: a run of S1 with ARGS must exit 2 with no status line and change nothing in the ledger.
s_key_exit2() {
  mkchecks 'a true\n'
  snap_ledger
  gate run --commit "$S1" --checks "$CHECKS" "$@"
  expect_status 2 -
  expect_ledger_unchanged
}
# s_forge: writes $FX/forge.py, which writes a signed pending record and its pass for a subject, as another principal's gate would
# (spec 8, 9.2, 9.4: under the append lock, with ledger_seq, ledger_prev and tree_prev, the .sig before the .json, HEAD updated).
#   forge.py pair LEDGER KEYFILE REPO COMMIT CHECKS ENV SANDBOX_ID SANDBOX_SHA256
s_forge() {
  cat > "$FX/forge.py" <<'PY'
import fcntl, hashlib, json, os, re, subprocess, sys, time

def canon(o):
    return json.dumps(o, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')

def sha(b):
    return hashlib.sha256(b).hexdigest()

def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())

def git(repo, *args):
    env = {x: v for x, v in os.environ.items() if not x.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    p = subprocess.run(['git', '-C', repo] + list(args), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if p.returncode != 0:
        sys.exit('forge: git %s failed: %s' % (' '.join(args), p.stderr.decode(errors='replace')))
    return p.stdout.decode().strip()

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

mode = sys.argv[1]
if mode != 'pair':
    sys.exit('forge: unknown mode %s' % mode)
ledger, keyfile, repo, commit, checks, env, sbid, sbsha = sys.argv[2:10]
commit = git(repo, 'rev-parse', '--verify', commit + '^{commit}')
tree = git(repo, 'rev-parse', commit + '^{tree}')
parents = git(repo, 'rev-list', '--parents', '-n', '1', commit).split()[1:]
fmt = git(repo, 'rev-parse', '--show-object-format')
data = open(checks, 'rb').read()
steps, ignored = [], []
for line in data.decode('ascii').split('\n'):
    if line == '' or line.startswith('#'):
        continue
    if line.startswith('!ignored '):
        ignored.append(line[len('!ignored '):])
        continue
    name, _, command = line.partition(' ')
    steps.append({'name': name, 'command': command, 'result': 'not-run', 'exit': None, 'seconds': None, 'reason': None})
fsha = sha(data)
signer = open(keyfile + '.pub').read().split()[2]
pending = {
    'schema': 'check-record/1', 'seq': 0, 'run_id': os.urandom(16).hex(), 'result': 'pending',
    'key': {'tree': tree, 'base': parents[0] if parents else None,
            'checks_digest': sha(canon({'file_sha256': fsha, 'pins': [], 'schema': 'check-record/1'})), 'env': env},
    'subject': {'commit': commit, 'parents': parents, 'object_format': fmt},
    'checks': {'file_sha256': fsha, 'pins': [], 'ignored_paths': ignored},
    'steps': steps, 'failed_step': None, 'reason': None, 'ignored': [],
    'runner': {'host': 'crfx-forged', 'sandbox': {'id': sbid, 'sha256': sbsha}, 'shell': 'bash -e -o pipefail -c',
               'signer': signer, 'tool': 'crfx-forge/1'},
    'started': now(), 'ended': None, 'log': None,
}
append(ledger, keyfile, dict(pending))
final = json.loads(json.dumps(pending))
final.update(seq=1, result='pass', ended=now(), log={'sha256': sha(b''), 'bytes': 0})
for s in final['steps']:
    s.update(result='pass', exit=0, seconds=0)
append(ledger, keyfile, final)
PY
}
# s_s3: S3, a child of S1 that adds k-other to its own .check-record/allowed_signers, and in the ledger a pending record and a
# pass for S3's key, both signed by k-other. Sets CHECKS and K (S3's key directory; its base is S1).
s_s3() {
  mkfixrepo
  S3=$(mkc "$REPO" "$S1" 'adds k-other to the signers' ".check-record/allowed_signers=$(cr_signers_line k-good)\n$(cr_signers_line k-other)\n") || fail "cannot make S3"
  mkchecks 'a true\n'
  K=$(keydir "$(treeof "$S3")" "$S1" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  s_forge
  python3 -I "$FX/forge.py" pair "$L" "$KEY2" "$REPO" "$S3" "$CHECKS" none fix "$SHA_FIX" || fail "the harness could not write the k-other records"
  expect_file "$K/0001.pass.json"
  # a trust directory that lists both keys: the records are valid under it (so the refusal of S11 is the trust set's, not a bad record)
  D=$FX/trust
  mkdir -p "$D"
  printf '%s\n%s\n' "$(cr_signers_line k-good)" "$(cr_signers_line k-other)" > "$D/allowed_signers"
  cr_git -C "$REPO" show "$B0:.check-record/sandbox_profiles" > "$D/sandbox_profiles" || fail "cannot read B0's sandbox_profiles"
  cr_git -C "$REPO" show "$B0:.check-record/envs" > "$D/envs" || fail "cannot read B0's envs"
  cr_verify key --ledger "$L" --tree "$(treeof "$S3")" --base "$S1" --digest "$(digest "$CHECKS")" --env none --repo "$REPO" --trust "$D"
  [ "$CR_VRC" = 0 ] && [ "$(cr_vword)" = pass ] || fail "the harness's k-other records are not a valid pass under a trust set that lists k-other: $(cr_vtail)"
}

# ---- the fixtures -------------------------------------------------------------------------------------------------------------

# S01 canonical bytes: every record file is the canonical JSON of its own parse (spec 7), with no trailing LF, and the reference
# verifier accepts it.
fx_S01() {
  local f
  s_k01
  for f in $(s_records "$K"); do
    is_canonical "$f" || fail "$(basename "$f") is not the canonical JSON of its parse"
    [ "$(tail -c 1 "$f" | od -An -c | tr -d ' ')" != '\n' ] || fail "$(basename "$f") ends in a LF"
  done
  cr_verify key --ledger "$L" --tree "$TREE_S1" --base "$B0" --digest "$(digest "$CHECKS")" --env none --repo "$REPO"
  [ "$CR_VRC" = 0 ] || fail "the reference verifier does not accept the records (exit $CR_VRC): $(cr_vtail)"
}

# S02 fields exact: the records of a pass (K01) and of a fail (R01) hold exactly the fields of spec 8 with their types, and the
# reference verifier finds the consistency rules of pending, pass and fail records hold.
fx_S02() {
  local f kd d
  s_k01
  s_r01
  for kd in "$K" "$KR"; do
    for f in $(s_records "$kd"); do
      python3 -I - "$f" <<'PY' || fail "$(basename "$f") does not hold exactly the fields of spec 8"
import json, re, sys
r = json.load(open(sys.argv[1], 'rb'))
hex64 = lambda v: isinstance(v, str) and re.fullmatch(r'[0-9a-f]{64}', v) is not None
oid = lambda v: isinstance(v, str) and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', v) is not None
stamp = lambda v: isinstance(v, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', v) is not None
integer = lambda v: type(v) is int
bad = []
def want(cond, why):
    if not cond:
        bad.append(why)
want(set(r) == {'schema', 'seq', 'prev', 'ledger_seq', 'ledger_prev', 'tree_prev', 'run_id', 'result', 'key', 'subject', 'checks',
                'steps', 'failed_step', 'reason', 'ignored', 'runner', 'started', 'ended', 'log'}, 'top-level fields %s' % sorted(r))
if not bad:
    want(r['schema'] == 'check-record/1', 'schema')
    want(integer(r['seq']) and 0 <= r['seq'] <= 9999, 'seq')
    want(integer(r['ledger_seq']) and r['ledger_seq'] >= 0, 'ledger_seq')
    for f in ('prev', 'ledger_prev', 'tree_prev'):
        want(r[f] is None or hex64(r[f]), f)
    want(isinstance(r['run_id'], str) and re.fullmatch(r'[0-9a-f]{32}', r['run_id']) is not None, 'run_id')
    want(r['result'] in ('pending', 'pass', 'fail', 'aborted'), 'result')
    k = r['key']
    want(isinstance(k, dict) and set(k) == {'tree', 'base', 'checks_digest', 'env'} and oid(k['tree'])
         and (k['base'] is None or oid(k['base'])) and hex64(k['checks_digest']) and isinstance(k['env'], str), 'key')
    s = r['subject']
    want(isinstance(s, dict) and set(s) == {'commit', 'parents', 'object_format'} and oid(s['commit'])
         and isinstance(s['parents'], list) and all(oid(p) for p in s['parents']) and s['object_format'] in ('sha1', 'sha256'), 'subject')
    c = r['checks']
    want(isinstance(c, dict) and set(c) == {'file_sha256', 'pins', 'ignored_paths'} and hex64(c['file_sha256'])
         and isinstance(c['pins'], list) and all(isinstance(p, dict) and set(p) == {'name', 'sha256'} for p in c['pins'])
         and isinstance(c['ignored_paths'], list) and all(isinstance(p, str) for p in c['ignored_paths']), 'checks')
    want(isinstance(r['steps'], list) and len(r['steps']) > 0 and all(
        isinstance(x, dict) and set(x) == {'name', 'command', 'result', 'exit', 'seconds', 'reason'} and isinstance(x['name'], str)
        and isinstance(x['command'], str) and x['result'] in ('pass', 'fail', 'not-run') and (x['exit'] is None or integer(x['exit']))
        and (x['seconds'] is None or integer(x['seconds'])) and (x['reason'] is None or isinstance(x['reason'], str))
        for x in r['steps']), 'steps')
    want(r['failed_step'] is None or isinstance(r['failed_step'], str), 'failed_step')
    want(r['reason'] is None or isinstance(r['reason'], str), 'reason')
    want(isinstance(r['ignored'], list) and all(isinstance(e, dict) and set(e) == {'path', 'type', 'sha256'} for e in r['ignored']), 'ignored')
    u = r['runner']
    want(isinstance(u, dict) and set(u) == {'host', 'sandbox', 'shell', 'signer', 'tool'} and isinstance(u['sandbox'], dict)
         and set(u['sandbox']) == {'id', 'sha256'} and hex64(u['sandbox']['sha256']) and all(isinstance(u[x], str) for x in
         ('host', 'shell', 'signer', 'tool')), 'runner')
    want(stamp(r['started']), 'started')
    want(r['ended'] is None or stamp(r['ended']), 'ended')
    want(r['log'] is None or (isinstance(r['log'], dict) and set(r['log']) == {'sha256', 'bytes'} and hex64(r['log']['sha256'])
         and integer(r['log']['bytes'])), 'log')
if bad:
    sys.exit('bad fields: ' + ', '.join(bad))
PY
    done
  done
  for kd in "$K" "$KR"; do
    d=${kd#"$L"/check-record-1/}
    IFS=/ read -r _ _ dg _ <<<"$d"
    cr_verify key --ledger "$L" --tree "$TREE_S1" --base "$B0" --digest "$dg" --env none --repo "$REPO"
    [ "$CR_VRC" = 0 ] || fail "the reference verifier does not accept the records of $d (exit $CR_VRC): $(cr_vtail)"
    for f in $(s_records "$kd"); do
      printf '%s\n' "$CR_VOUT" | grep -qx "ok $(basename "$f")" || fail "the reference verifier does not accept $(basename "$f"): $(cr_vtail)"
    done
  done
  expect_eq "$(jget "$K/0001.pass.json" /result)" pass "/result of 0001.pass.json"
  expect_eq "$(jget "$KR/0001.fail.json" /result)" fail "/result of R01's 0001.fail.json"
  expect_eq "$(jget "$KR/0001.fail.json" /failed_step)" a "/failed_step of R01's 0001.fail.json"
}

# S03 chain: 0000.pending has /seq 0 and /prev null; 0001.pass has /seq 1 and /prev = sha256 of the bytes of 0000.pending.
fx_S03() {
  s_k01
  expect_eq "$(jget "$K/0000.pending.json" /seq)" 0 "/seq of 0000.pending.json"
  expect_eq "$(jget "$K/0000.pending.json" /prev)" null "/prev of 0000.pending.json"
  expect_eq "$(jget "$K/0001.pass.json" /seq)" 1 "/seq of 0001.pass.json"
  expect_eq "$(jget "$K/0001.pass.json" /prev)" "$(sha256_file "$K/0000.pending.json")" "/prev of 0001.pass.json"
}

# S04 signature namespace: each .sig verifies with ssh-keygen -Y verify -n check-record/1, and not with -n qargi-marshal (spec 10.2).
# The second check uses a signers line with no namespaces restriction, so it fails on the signature's own namespace.
fx_S04() {
  local f p typ blob
  need_cmds ssh-keygen
  s_k01
  cr_git -C "$REPO" show "$B0:.check-record/allowed_signers" > "$FX/signers" || fail "cannot read B0's allowed_signers"
  read -r typ blob _ < "$KEY.pub" || fail "cannot read k-good.pub"
  printf 'qargi-00000000000000a1 %s %s\n' "$typ" "$blob" > "$FX/signers-open"
  for f in $(s_records "$K"); do
    p=$(jget "$f" /runner/signer)
    env -u SSH_AUTH_SOCK ssh-keygen -Y verify -n check-record/1 -I "$p" -f "$FX/signers" -s "$f.sig" < "$f" >/dev/null 2>&1 \
      || fail "$(basename "$f").sig does not verify in namespace check-record/1"
    env -u SSH_AUTH_SOCK ssh-keygen -Y verify -n check-record/1 -I "$p" -f "$FX/signers-open" -s "$f.sig" < "$f" >/dev/null 2>&1 \
      || fail "$(basename "$f").sig does not verify in namespace check-record/1 against an unrestricted signers line"
    if env -u SSH_AUTH_SOCK ssh-keygen -Y verify -n qargi-marshal -I "$p" -f "$FX/signers-open" -s "$f.sig" < "$f" >/dev/null 2>&1; then
      fail "$(basename "$f").sig verifies in namespace qargi-marshal"
    fi
  done
}

# S05 signer principal: /runner/signer is qargi-00000000000000a1, the comment of k-good.pub (spec 10.1).
fx_S05() {
  local f c
  s_k01
  c=$(awk '{print $3}' "$KEY.pub")
  expect_eq "$c" qargi-00000000000000a1 "the comment of k-good.pub"
  for f in $(s_records "$K"); do
    expect_eq "$(jget "$f" /runner/signer)" "$c" "/runner/signer of $(basename "$f")"
  done
}

# S06 key missing: exit 2, no ledger change.
fx_S06() {
  mkfixrepo
  s_key_exit2 --key "$FX/keys/nofile"
}

# S07 key mode too open: k-good at mode 0644 is refused (spec 10.1: no group or other permission bits).
fx_S07() {
  mkfixrepo
  chmod 644 "$KEY"
  s_key_exit2
}

# S08 key not in signers: k-other is not listed in B0's allowed_signers (spec 10.3).
fx_S08() {
  mkfixrepo
  s_key_exit2 --key "$KEY2"
}

# S09 key symlink: --key names a symlink to k-good (spec 10.1: a regular file that is not a symlink). The .pub beside the link is
# a regular copy of k-good.pub, so only the link itself is at issue.
fx_S09() {
  mkfixrepo
  ln -s "$KEY" "$FX/keys/link" || fail "cannot make the symlink"
  cp "$KEY.pub" "$FX/keys/link.pub" || fail "cannot copy k-good.pub"
  s_key_exit2 --key "$FX/keys/link"
}

# S10 agent not used: SSH_AUTH_SOCK names a fake agent socket that counts connections; the run passes and the socket saw none
# (spec 10.2: sign with SSH_AUTH_SOCK unset). The harness then connects once itself and waits until that connection is counted, so
# an earlier connection, accepted in order before it, cannot be missed.
fx_S10() {
  mkfixrepo
  mkchecks 'a true\n'
  listener_start agent unix "$FIX_SOCK"
  export SSH_AUTH_SOCK=$FIX_SOCK
  gate run --commit "$S1" --checks "$CHECKS"
  unset SSH_AUTH_SOCK
  expect_status 0 pass
  python3 -I -c 'import socket, sys; s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.close()' "$FIX_SOCK" \
    || fail "the harness cannot connect to its own fake agent socket"
  wait_until 10 s_counted agent || fail "the fake agent socket did not count the harness's own connection"
  expect_eq "$(listener_count agent)" 1 "connections to the fake agent socket (the harness's own included)"
  listener_stop agent
}

# S11 trust from the base, not the subject: S3 adds k-other to its own allowed_signers; a pass for S3's key signed by k-other is in
# the ledger; check S3 reads the trust set from the base S1, which lists k-good only, and gives invalid.
fx_S11() {
  s_s3
  nohook key
  gate check --commit "$S3" --checks "$CHECKS"
  expect_status 1 invalid
}

# S12 trust override: as S11, with --trust D, where D's allowed_signers lists both keys: check S3 gives pass.
fx_S12() {
  s_s3
  # shellcheck disable=SC2034  # FX_TRUST is read by the hooks of lib.sh
  FX_TRUST=$D
  gate check --commit "$S3" --checks "$CHECKS" --trust "$D"
  expect_status 0 pass
}

# S13 log hash: /log/sha256 and /log/bytes of 0001.pass.json are those of K/0000.log.
fx_S13() {
  s_k01
  expect_file "$K/0000.log"
  expect_eq "$(jget "$K/0001.pass.json" /log/sha256)" "$(sha256_file "$K/0000.log")" "/log/sha256"
  expect_eq "$(jget "$K/0001.pass.json" /log/bytes)" "$(stat -c %s "$K/0000.log")" "/log/bytes"
}

# S14 key path from the environment: with CHECK_RECORD_KEY naming k-good and no --key, the run passes, signed by k-good.
fx_S14() {
  local K
  mkfixrepo
  mkchecks 'a true\n'
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none)
  need_ns
  export CHECK_RECORD_KEY=$KEY
  gate_raw run --repo "$REPO" --ledger "$L" --profiles "$P" --private-root "$PR" --sandbox fix --commit "$S1" --checks "$CHECKS"
  unset CHECK_RECORD_KEY
  expect_status 0 pass
  expect_eq "$(jget "$K/0001.pass.json" /runner/signer)" qargi-00000000000000a1 "/runner/signer"
}

fx_S15() { # ERRATA.md E4 condition 6: step b opens its output again and empties it; the log keeps all of both steps
  local line
  mkfixrepo
  mkchecks 'a echo from-a\nb echo from-b; : > /proc/self/fd/1; truncate -s 0 /proc/self/fd/1 2>/dev/null || true; echo again-b > /dev/stdout\n'
  K=$(keydir "$TREE_S1" "$B0" "$(digest "$CHECKS")" none) || fail "cannot compute the key directory"
  gate run --commit "$S1" --checks "$CHECKS"
  expect_status 0 pass
  for line in from-a from-b again-b; do
    grep -qx "$line" "$K/0000.log" || fail "the log does not hold '$line': $(cr_tail "$K/0000.log")"
  done
  expect_eq "$(jget "$K/0001.pass.json" /log/sha256)" "$(sha256_file "$K/0000.log")" "/log/sha256"
}
