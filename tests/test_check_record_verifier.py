#!/usr/bin/env python3
"""tests/conformance/check-record/verify-record.py, the reference verifier of check-record/1, on hand-built ledgers and mirrors
signed with the suite's test-only keys: every verdict row of spec 11.2, the record checks of spec 11.1, the ledger audit (11.5),
every item of CI acceptance (11.4) with forks and late roots, and the bootstrap rule (10.4). The records are built here from the
spec's field table, never by qargi. Offline; skips when ssh-keygen or git is not installed.
The policy mode `bootstrap --policy qargi-owner` (ERRATA.md E2) is compared with qargi's lib/owner_sig.py, which this test (never the
verifier) imports: its fixed vectors (tests/fixtures/owner-sig/) give the same outcome and the same refusal code in both, and so do
mutated signatures, signers files of the refusal matrix and the key distinctness rule; commits signed by skforge.py's test-only sk
credentials are accepted or refused end to end, in sha1 and sha256 repositories.
Run: python3 tests/test_check_record_verifier.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import base64, datetime, fcntl, hashlib, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
import owner_sig_harness as H  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SUITE = os.path.join(HERE, 'conformance', 'check-record')
VERIFY = os.path.join(SUITE, 'verify-record.py')
SKFORGE = os.path.join(SUITE, 'skforge.py')
KEYS = os.path.join(SUITE, 'keys')
A = 'qargi-00000000000000a1'
B = 'qargi-00000000000000b2'
OWNER = 'check-record-test-owner'
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
DEFAULT_SHA = 'aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac'
DEFAULT = {'id': 'default', 'sha256': DEFAULT_SHA}
NONE = {'id': 'none', 'sha256': NONE_SHA}
DATE = '1767225600 +0000'
AUTO = object()


def setUpModule():
    for tool in ('ssh-keygen', 'git'):
        if not shutil.which(tool):
            raise unittest.SkipTest('%s is not installed: the verifier tests need it' % tool)


def load_verifier():
    spec = importlib.util.spec_from_file_location('verify_record', VERIFY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(file_bytes, pins=()):
    """Spec 5, written again here so the test does not trust the verifier's own digest."""
    pin_list = sorted(({'name': n, 'sha256': sha(b)} for n, b in pins), key=lambda p: p['name'])
    return sha(canonical({'file_sha256': sha(file_bytes), 'pins': pin_list, 'schema': 'check-record/1'}))


def tool_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'SSH_AUTH_SOCK'}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='T', GIT_AUTHOR_EMAIL='t@example.invalid',
               GIT_COMMITTER_NAME='T', GIT_COMMITTER_EMAIL='t@example.invalid', GIT_AUTHOR_DATE=DATE, GIT_COMMITTER_DATE=DATE)
    env.update(extra)
    return env


def git(repo, *args, data=None, **extra):
    p = subprocess.run(['git', '-C', repo] + list(args), input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=tool_env(**extra), timeout=60)
    if p.returncode != 0:
        raise AssertionError('git %s: %s' % (' '.join(args), p.stderr.decode()))
    return p.stdout.decode().strip()


def first_parent(repo, commit):
    return git(repo.path, '--no-replace-objects', 'rev-parse', commit + '^1')


class Keys:
    """Copies of the test keys at mode 0600 (git keeps them at 0644)."""

    def __init__(self, tmp):
        self.dir = os.path.join(tmp, 'keys')
        os.makedirs(self.dir)
        for name in ('k-good', 'k-other', 'owner'):
            for ext in ('', '.pub'):
                shutil.copy(os.path.join(KEYS, name + ext), os.path.join(self.dir, name + ext))
            os.chmod(os.path.join(self.dir, name), 0o600)
        self.path = {A: os.path.join(self.dir, 'k-good'), B: os.path.join(self.dir, 'k-other'),
                     OWNER: os.path.join(self.dir, 'owner')}

    def pub(self, principal):
        with open(self.path[principal] + '.pub') as f:
            return f.read().split()[1]

    def sign(self, principal, data, ns='check-record/1'):
        d = tempfile.mkdtemp(dir=self.dir)
        msg = os.path.join(d, 'm')
        with open(msg, 'wb') as f:
            f.write(data)
        p = subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', ns, '-f', self.path[principal], msg],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tool_env(), timeout=60)
        if p.returncode != 0:
            raise AssertionError('ssh-keygen sign: %s' % p.stderr.decode())
        with open(msg + '.sig', 'rb') as f:
            sig = f.read()
        shutil.rmtree(d)
        return sig


def trust_files(keys, signers=(A,), profiles=(('none', NONE_SHA), ('default', DEFAULT_SHA)), envs=('none', 'abc123def456')):
    return {
        'allowed_signers': ''.join('%s namespaces="check-record/1" ssh-ed25519 %s\n' % (p, keys.pub(p)) for p in signers).encode(),
        'sandbox_profiles': ('# id sha256\n' + ''.join('%s %s\n' % x for x in profiles)).encode(),
        'envs': ''.join('%s\n' % e for e in envs).encode(),
    }


class Repo:
    """A repository with fixed dates: R0 (no trust set), B0 (R0 plus the trust set), S1 (a child of B0)."""

    def __init__(self, tmp, keys, fmt='sha1', signers=(A,)):
        self.path = os.path.join(tmp, 'r-' + fmt)
        self.fmt = fmt
        subprocess.run(['git', 'init', '-q', '--object-format=' + fmt, self.path], check=True, env=tool_env(), timeout=60)
        self.r0 = self.commit({'tracked.txt': b'tracked\n'}, [], 'R0')
        files = {'tracked.txt': b'tracked\n'}
        files.update({'.check-record/' + k: v for k, v in trust_files(keys, signers).items()})
        self.b0 = self.commit(files, [self.r0], 'B0')
        self.b0_files = files
        self.s1 = self.commit(dict(files, **{'a.txt': b'a\n'}), [self.b0], 'S1')

    def tree(self, files):
        idx = os.path.join(os.path.dirname(self.path), 'index.%s' % self.fmt)
        if os.path.exists(idx):
            os.unlink(idx)
        for path, data in sorted(files.items()):
            oid = git(self.path, 'hash-object', '-w', '--stdin', data=data)
            git(self.path, 'update-index', '--add', '--cacheinfo', '100644,%s,%s' % (oid, path), GIT_INDEX_FILE=idx)
        return git(self.path, 'write-tree', GIT_INDEX_FILE=idx)

    def commit(self, files, parents, msg):
        args = ['commit-tree', self.tree(files), '-m', msg]
        for p in parents:
            args += ['-p', p]
        return git(self.path, *args)

    def tree_of(self, rev):
        return git(self.path, 'rev-parse', rev + '^{tree}')


class Ledger:
    """A ledger written the way spec 9 lays it out, by one principal, with its ledger chain, HEAD and tree chain."""

    def __init__(self, root, keys, principal=A):
        self.root = os.path.join(root, 'check-record-1')
        self.keys, self.principal = keys, principal
        self.lseq, self.lsha = -1, None
        self.tree_last = {}
        self.files = {}     # (key, name) -> bytes, for the mirror

    def keydir(self, key):
        tree, base, dig, env = key
        return os.path.join(self.root, tree, base or 'root', dig, env)

    def know(self, tree, record_sha):
        """What a fetch of the record ref teaches: the latest record of the tree."""
        self.tree_last[tree] = record_sha

    def add(self, key, obj, name, raw=None, signer=None, sign=True):
        """Writes OBJ (its ledger and tree fields filled in unless set) as NAME in KEY's directory, with its .sig."""
        if obj.get('ledger_seq', AUTO) is AUTO:
            obj['ledger_seq'] = self.lseq + 1
            obj['ledger_prev'] = self.lsha
        if obj.get('tree_prev', AUTO) is AUTO:
            obj['tree_prev'] = self.tree_last.get(key[0])
        data = raw if raw is not None else canonical(obj)
        d = self.keydir(key)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), 'wb') as f:
            f.write(data)
        sig = self.keys.sign(signer or self.principal, data) if sign else None
        if sig is not None:
            with open(os.path.join(d, name + '.sig'), 'wb') as f:
                f.write(sig)
            self.files[(key, name + '.sig')] = sig
        self.files[(key, name)] = data
        s = sha(data)
        self.lseq, self.lsha = obj['ledger_seq'], s
        self.tree_last[key[0]] = s
        with open(os.path.join(self.root, 'HEAD'), 'w') as f:
            f.write('%d %s %s\n' % (self.lseq, s, os.path.relpath(os.path.join(d, name), self.root)))
        return s


class World:
    """One repository, the key of S1 under checks `a true\\n`, and helpers that write the records of whole runs."""
    CHECKS = b'a true\n'

    def __init__(self, tc, fmt='sha1', signers=(A,)):
        self.tc = tc
        self.tmp = tempfile.mkdtemp(prefix='crv.')
        tc.addCleanup(shutil.rmtree, self.tmp, True)
        self.keys = Keys(self.tmp)
        self.repo = Repo(self.tmp, self.keys, fmt, signers)
        self.fmt = fmt
        self.trust = os.path.join(self.tmp, 'trust')
        os.makedirs(self.trust)
        for k, v in trust_files(self.keys, (A, B)).items():
            with open(os.path.join(self.trust, k), 'wb') as f:
                f.write(v)
        self.checks_file = os.path.join(self.tmp, 'checks')
        with open(self.checks_file, 'wb') as f:
            f.write(self.CHECKS)
        self.ledger_dir = os.path.join(self.tmp, 'L')
        self.ledger = Ledger(self.ledger_dir, self.keys, A)

    def key(self, commit=None, dig=None, env='none'):
        commit = commit or self.repo.s1
        parents = self.parents(commit)
        return (self.repo.tree_of(commit), parents[0] if parents else None, dig or digest(self.CHECKS), env)

    def parents(self, commit):
        line = git(self.repo.path, 'rev-list', '--parents', '-n', '1', commit).split()
        return line[1:]

    def base_obj(self, key, commit, seq, result, run_id, sandbox=DEFAULT, signer=A, steps=None, checks_bytes=None):
        checks_bytes = checks_bytes if checks_bytes is not None else self.CHECKS
        names = steps or [('a', 'true')]
        return {
            'schema': 'check-record/1', 'seq': seq, 'prev': None, 'ledger_seq': AUTO, 'ledger_prev': None, 'tree_prev': AUTO,
            'run_id': run_id, 'result': result,
            'key': {'tree': key[0], 'base': key[1], 'checks_digest': key[2], 'env': key[3]},
            'subject': {'commit': commit, 'parents': self.parents(commit), 'object_format': self.fmt},
            'checks': {'file_sha256': sha(checks_bytes), 'pins': [], 'ignored_paths': []},
            'steps': [{'name': n, 'command': c, 'result': 'not-run', 'exit': None, 'seconds': None, 'reason': None} for n, c in names],
            'failed_step': None, 'reason': None, 'ignored': [],
            'runner': {'host': 'test-host-1', 'sandbox': dict(sandbox), 'shell': 'bash -e -o pipefail -c', 'signer': signer,
                       'tool': 'test-builder/1'},
            'started': '2026-01-01T00:00:00Z', 'ended': None, 'log': None,
        }

    def run(self, final='pass', key=None, commit=None, ledger=None, seq=0, prev=None, sandbox=DEFAULT, run_id=None, edit=None,
            log=b'log of the run\n', checks_bytes=None):
        """Writes a pending record at SEQ and, unless FINAL is 'pending', its ending record ('pass', 'fail', 'aborted' or
        'interrupted'). EDIT(obj) may change the ending record before it is written. Returns [(name, sha256)]."""
        ledger = ledger or self.ledger
        commit = commit or self.repo.s1
        key = key or self.key(commit)
        run_id = run_id or ('%032x' % (len(ledger.files) + 1 + 7919 * seq))
        signer = ledger.principal
        out = []
        pend = self.base_obj(key, commit, seq, 'pending', run_id, sandbox, signer, checks_bytes=checks_bytes)
        pend['prev'] = prev
        name = '%04d.pending.json' % seq
        s = ledger.add(key, pend, name)
        out.append((name, s))
        if final == 'pending':
            return out
        if log is not None:
            with open(os.path.join(ledger.keydir(key), '%04d.log' % seq), 'wb') as f:
                f.write(log)
        result = 'fail' if final == 'interrupted' else final
        obj = self.base_obj(key, commit, seq + 1, result, run_id, sandbox, signer, checks_bytes=checks_bytes)
        obj['prev'] = s
        obj['ended'] = '2026-01-01T00:00:05Z'
        obj['log'] = {'sha256': sha(log), 'bytes': len(log)} if log is not None else None
        if final == 'pass':
            for st in obj['steps']:
                st.update(result='pass', exit=0, seconds=1)
        elif final == 'fail':
            obj['steps'][0].update(result='fail', exit=1, seconds=1, reason='exit')
            obj.update(failed_step=obj['steps'][0]['name'], reason='exit')
        elif final == 'interrupted':
            obj.update(reason='interrupted', log=None)
        elif final == 'aborted':
            obj.update(reason='infrastructure')
        if edit:
            edit(obj)
        name = '%04d.%s.json' % (seq + 1, result)
        out.append((name, ledger.add(key, obj, name)))
        return out

    # -- the verifier
    def verify(self, *args):
        p = subprocess.run([sys.executable, VERIFY] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=tool_env(), timeout=300)
        return p.returncode, p.stdout.decode(), p.stderr.decode()

    def key_mode(self, key=None, *extra):
        key = key or self.key()
        return self.verify('key', self.ledger.keydir(key), '--repo', self.repo.path, *extra)

    def verdict(self, key=None, *extra):
        rc, out, err = self.key_mode(key, *extra)
        lines = out.strip().splitlines()
        self.tc.assertTrue(lines and lines[-1].startswith('verdict '), out + err)
        return lines[-1].split()[1], rc, out


# ======================================================================================================== pure functions

class Pure(unittest.TestCase):
    def setUp(self):
        self.v = load_verifier()

    def test_worked_digest(self):
        """Spec 5's worked example."""
        f = b'# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n'
        pin = b'#!/bin/sh\nexec make test\n'
        self.assertEqual(sha(f), '1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667')
        self.assertEqual(self.v.checks_digest(sha(f), [('run-tests.sh', sha(pin))]),
                         '06615fd79b78743f733b9cacb358ddf0b4740562cfba7776a8408cfd85ad9dfb')
        self.assertEqual(digest(f, [('run-tests.sh', pin)]), '06615fd79b78743f733b9cacb358ddf0b4740562cfba7776a8408cfd85ad9dfb')

    def test_builtin_profiles(self):
        """The bytes of spec 6.4's built-in profiles hash to the values the verifier trusts for `none`."""
        none = b'{"binds":[],"env":{"pass":[],"set":[]},"id":"none","network":"host","schema":"check-record-sandbox/1","unshare":[]}'
        dflt = (b'{"binds":[],"env":{"pass":[],"set":[]},"id":"default","network":"loopback","schema":"check-record-sandbox/1",'
                b'"unshare":["ipc","net","pid"]}')
        self.assertEqual(sha(none), NONE_SHA)
        self.assertEqual(self.v.NONE_SHA, NONE_SHA)
        self.assertEqual(sha(dflt), DEFAULT_SHA)
        self.assertEqual(self.v.canonical(json.loads(none)), none)

    def test_strict_parse(self):
        for bad in (b'{"a":1.5}', b'{"a":NaN}', b'{"a":1,"a":2}', '{"a":"é"}'.encode()):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.v.strict_load(bad)

    def test_trust_lines(self):
        v = self.v
        with self.assertRaises(v.TrustError):
            v.parse_envs(b'none\nnone\n')
        with self.assertRaises(v.TrustError):
            v.parse_envs(b'no ne\n')
        with self.assertRaises(v.TrustError):
            v.parse_envs(b'none\r\n')
        for dots in (b'.', b'..'):
            with self.assertRaises(v.TrustError):
                v.parse_envs(b'none\n' + dots + b'\n')
        self.assertEqual(v.parse_envs(b'...\n.a\na..\n'), {'...', '.a', 'a..'})
        with self.assertRaises(v.TrustError):
            v.parse_profiles(b'none ' + b'0' * 64 + b'\n')
        with self.assertRaises(v.TrustError):
            v.parse_profiles(b'default ' + b'a' * 63 + b'\n')
        with self.assertRaises(v.TrustError):
            v.parse_signers(b'x namespaces="qargi-marshal" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILPGTvlupcNgQkpNUMqOA0lGdsJOSUKuiSg43CpTeIyf\n')
        with self.assertRaises(v.TrustError):
            v.parse_signers(b'x namespaces="check-record/1" ssh-rsa AAAAB3NzaC1yc2E=\n')
        self.assertEqual(v.parse_envs(b'# c\n\nnone\nabc123def456'), {'none', 'abc123def456'})
        self.assertEqual(len(v.parse_signers(b'qargi-00000000000000a1 namespaces="check-record/1" ssh-ed25519 '
                                             b'AAAAC3NzaC1lZDI1NTE5AAAAILPGTvlupcNgQkpNUMqOA0lGdsJOSUKuiSg43CpTeIyf\n')), 1)

    def test_independent_of_lib(self):
        """The verifier cross-checks qargi, so it must not import qargi's code."""
        with open(VERIFY) as f:
            src = f.read()
        self.assertNotIn('sys.path', src)
        for word in ('check_record', 'marshal_sign', "'lib'", '"lib"', '/lib/', 'import owner_sig', 'skforge'):
            self.assertNotIn(word, src)
        with open(SKFORGE) as f:
            src = f.read()
        self.assertNotIn('sys.path', src)
        for word in ('import owner_sig', 'import verify', 'spec_from_file_location', "'lib'", '"lib"', '/lib/'):
            self.assertNotIn(word, src)

    def test_keys(self):
        """The committed test keys: ed25519, no passphrase, with the principals the fixtures plan names."""
        for name, principal in (('k-good', A), ('k-other', B), ('owner', OWNER)):
            with open(os.path.join(KEYS, name + '.pub')) as f:
                kind, _, comment = f.read().split()
            self.assertEqual((kind, comment), ('ssh-ed25519', principal))
        with open(os.path.join(KEYS, 'README.md')) as f:
            self.assertIn('TEST ONLY', f.read())


# ======================================================================================================== key mode: verdicts

class Verdicts(unittest.TestCase):
    """Each row of spec 11.2."""

    def setUp(self):
        self.w = World(self)

    def test_pass(self):
        self.w.run('pass')
        word, rc, out = self.w.verdict(None, '--require-objects')
        self.assertEqual((word, rc), ('pass', 0), out)
        self.assertIn('ok 0000.pending.json', out)
        self.assertIn('ok 0001.pass.json', out)

    def test_pass_with_trust_dir_and_checks(self):
        """--trust instead of the base; item 10 with the checks file."""
        self.w.run('pass')
        rc, out, err = self.w.verify('key', self.w.ledger.keydir(self.w.key()), '--trust', self.w.trust,
                                     '--checks', self.w.checks_file, '--expect', 'pass')
        self.assertEqual(rc, 0, out + err)

    def test_fail(self):
        self.w.run('fail')
        word, rc, out = self.w.verdict()
        self.assertEqual((word, rc), ('fail', 0), out)

    def test_none(self):
        word, rc, out = self.w.verdict()
        self.assertEqual((word, rc), ('none', 0), out)
        self.assertFalse(os.path.exists(self.w.ledger.keydir(self.w.key())), 'the verifier created the key directory')

    def test_aborted_is_none(self):
        self.w.run('aborted', log=None)
        self.assertEqual(self.w.verdict()[:2], ('none', 0))

    def test_aborted_then_pass(self):
        recs = self.w.run('aborted')
        self.w.run('pass', seq=2, prev=recs[1][1])
        self.assertEqual(self.w.verdict()[:2], ('pass', 0))

    def test_dead_pending_is_fail(self):
        self.w.run('pending')
        self.assertEqual(self.w.verdict()[:2], ('fail', 0))
        self.assertEqual(self.w.verdict(None, '--no-lock')[:2], ('fail', 0))

    def test_busy(self):
        self.w.run('pending')
        lock = os.path.join(self.w.ledger.keydir(self.w.key()), 'lock')
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.w.verdict()[:2], ('busy', 0))
        self.assertEqual(self.w.verdict(None, '--no-lock')[:2], ('fail', 0), 'CI cannot test a lock: a pending record is a dead run')
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertEqual(self.w.verdict()[:2], ('fail', 0))

    def test_interrupted(self):
        self.w.run('interrupted', log=None)
        word, rc, out = self.w.verdict()
        self.assertEqual((word, rc), ('fail', 0), out)

    def test_fail_beside_pass(self):
        """V12 and V12b: a valid fail decides, whatever else the directory holds."""
        recs = self.w.run('pass')
        key = self.w.key()
        with open(os.path.join(self.w.ledger.keydir(key), '0000.pending.json')) as f:
            run_id = json.load(f)['run_id']
        fail = self.w.base_obj(key, self.w.repo.s1, 1, 'fail', run_id)
        fail['prev'] = recs[0][1]
        fail['ended'] = '2026-01-01T00:00:05Z'
        fail['log'] = {'sha256': sha(b'log of the run\n'), 'bytes': 15}
        fail['steps'][0].update(result='fail', exit=1, seconds=1, reason='exit')
        fail.update(failed_step='a', reason='exit')
        self.w.ledger.add(key, fail, '0001.fail.json')
        word, rc, out = self.w.verdict()
        self.assertEqual((word, rc), ('fail', 1), out)
        self.assertIn('repeated seq 0001', out)
        with open(os.path.join(self.w.ledger.keydir(key), 'notes.txt'), 'w') as f:
            f.write('x')
        word, rc, out = self.w.verdict()
        self.assertEqual(word, 'fail', out)
        self.assertIn('unexpected notes.txt', out)

    def test_ignored_names(self):
        """V15: dotfiles, the lock and logs are ignored, and a missing log invalidates nothing."""
        self.w.run('pass')
        d = self.w.ledger.keydir(self.w.key())
        os.unlink(os.path.join(d, '0000.log'))
        for n in ('.tmp.x', 'lock'):
            with open(os.path.join(d, n), 'w') as f:
                f.write('x')
        self.assertEqual(self.w.verdict()[:2], ('pass', 0))

    def test_orphan_sig_is_ignored(self):
        """The .sig goes in place before its .json (spec 9.1): a crash in between leaves a signature alone."""
        self.w.run('pending')
        d = self.w.ledger.keydir(self.w.key())
        shutil.copy(os.path.join(d, '0000.pending.json.sig'), os.path.join(d, '0001.pass.json.sig'))
        self.assertEqual(self.w.verdict()[:2], ('fail', 0))

    def test_expect(self):
        self.w.run('pass')
        self.assertEqual(self.w.key_mode(None, '--expect', 'pass')[0], 0)
        self.assertEqual(self.w.key_mode(None, '--expect', 'fail')[0], 1)

    def test_sha256_repository(self):
        w = World(self, fmt='sha256')
        w.run('pass')
        word, rc, out = w.verdict(None, '--require-objects')
        self.assertEqual((word, rc), ('pass', 0), out)
        self.assertEqual(len(w.key()[0]), 64)


# ======================================================================================================== key mode: invalid records

class Invalid(unittest.TestCase):
    """Spec 11.1: each way a record is not valid makes the verdict invalid (V04 to V29)."""

    def setUp(self):
        self.w = World(self)
        self.recs = self.w.run('pass')
        self.key = self.w.key()
        self.dir = self.w.ledger.keydir(self.key)
        self.pass_path = os.path.join(self.dir, '0001.pass.json')

    def obj(self, name='0001.pass.json'):
        with open(os.path.join(self.dir, name), 'rb') as f:
            return json.loads(f.read())

    def put(self, name, data, signer=A, ns='check-record/1'):
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(data)
        with open(os.path.join(self.dir, name + '.sig'), 'wb') as f:
            f.write(self.w.keys.sign(signer, data, ns))

    def resign(self, edit, name='0001.pass.json'):
        o = self.obj(name)
        edit(o)
        self.put(name, canonical(o))

    def assertInvalid(self, why=None, key=None):
        word, rc, out = self.w.verdict(key)
        self.assertEqual((word, rc), ('invalid', 1), out)
        if why:
            self.assertIn(why, out)

    def test_tampered(self):
        o = self.obj()
        o['steps'][0]['seconds'] = 2
        with open(self.pass_path, 'wb') as f:
            f.write(canonical(o))
        self.assertInvalid('does not verify')

    def test_missing_sig(self):
        os.unlink(self.pass_path + '.sig')
        self.assertInvalid('no .sig')

    def test_wrong_signer(self):
        """V06: k-other is not in B0's allowed signers."""
        with open(self.pass_path, 'rb') as f:
            self.put('0001.pass.json', f.read(), signer=B)
        self.assertInvalid('find-principals')

    def test_signer_field_not_the_key(self):
        """runner.signer must be the principal that signed."""
        o = self.obj()
        o['runner']['signer'] = B
        self.put('0001.pass.json', canonical(o), signer=A)
        self.assertInvalid('not the signer')

    def test_marshal_namespace(self):
        """V13: a qargi-marshal signature of the same bytes is not a check record's signature."""
        with open(self.pass_path, 'rb') as f:
            self.put('0001.pass.json', f.read(), ns='qargi-marshal')
        self.assertInvalid('namespace check-record/1')

    def test_noncanonical(self):
        o = self.obj()
        self.put('0001.pass.json', json.dumps(o, sort_keys=True).encode())
        self.assertInvalid('canonical')

    def test_trailing_newline(self):
        with open(self.pass_path, 'rb') as f:
            self.put('0001.pass.json', f.read() + b'\n')
        self.assertInvalid('canonical')

    def test_extra_field(self):
        self.resign(lambda o: o.update(note='x'))
        self.assertInvalid('fields are not those')

    def test_missing_pending(self):
        for n in ('0000.pending.json', '0000.pending.json.sig'):
            os.unlink(os.path.join(self.dir, n))
        self.assertInvalid('prev names no valid record')

    def test_broken_prev(self):
        self.resign(lambda o: o.update(prev='0' * 64))
        self.assertInvalid('prev names no valid record')

    def test_wrong_key_directory(self):
        """V11: records moved to another key's directory."""
        other = (self.key[0], self.w.repo.r0, self.key[2], 'none')
        d = self.w.ledger.keydir(other)
        os.makedirs(os.path.dirname(d))
        shutil.move(self.dir, d)
        rc, out, err = self.w.verify('key', d, '--trust', self.w.trust)
        self.assertIn('verdict invalid', out)
        self.assertIn('is not the key of the directory', out)

    def test_subject_mismatch(self):
        """V16: with the objects, the subject commit's tree must be key.tree."""
        other = self.w.repo.commit(dict(self.w.repo.b0_files, **{'b.txt': b'b\n'}), [self.w.repo.b0], 'S1b')
        self.resign(lambda o: o['subject'].update(commit=other))
        self.assertInvalid("the subject commit's tree is not key.tree")

    def test_base_not_first_parent(self):
        self.resign(lambda o: o['subject'].update(parents=[self.w.repo.r0]))
        self.assertInvalid('key.base is not the first parent')

    def test_digest_not_of_checks(self):
        self.resign(lambda o: o['checks'].update(file_sha256='1' * 64))
        self.assertInvalid('key.checks_digest is not the digest')

    def test_inconsistent_pass(self):
        """V17: a pass with a failed step."""
        def edit(o):
            o['steps'][0].update(result='fail', exit=1, reason='exit')
        self.resign(edit)
        self.assertInvalid('a pass record has a step')

    def test_oversize(self):
        """V18: padded beyond 1 MiB (here with a long host id, re-signed)."""
        self.resign(lambda o: o['runner'].update(host='x' * 1048576))
        self.assertInvalid('larger than')

    def test_record_after_pass(self):
        """V25: nothing follows a pass."""
        o = self.w.base_obj(self.key, self.w.repo.s1, 2, 'pending', '%032x' % 9)
        o['prev'] = self.recs[1][1]
        self.w.ledger.add(self.key, o, '0002.pending.json')
        self.assertInvalid('follows a pass record')

    def test_aborted_without_pending(self):
        """V24."""
        w = World(self)
        o = w.base_obj(w.key(), w.repo.s1, 0, 'aborted', '%032x' % 3)
        o.update(reason='infrastructure', ended='2026-01-01T00:00:05Z', tree_prev='2' * 64)
        w.ledger.add(w.key(), o, '0000.aborted.json')
        word, rc, out = w.verdict()
        self.assertEqual(word, 'invalid', out)
        self.assertIn('seq 0 is not pending', out)

    def test_fork_without_fail(self):
        """V21: an aborted record beside the pass, both chained to the pending record."""
        o = self.w.base_obj(self.key, self.w.repo.s1, 1, 'aborted', self.obj('0000.pending.json')['run_id'])
        o.update(prev=self.recs[0][1], reason='infrastructure', ended='2026-01-01T00:00:05Z')
        self.w.ledger.add(self.key, o, '0001.aborted.json')
        self.assertInvalid('repeated seq 0001')

    def test_sandbox_differs_from_pending(self):
        """V26: none is listed in B0, so only the difference makes it invalid."""
        self.resign(lambda o: o['runner'].update(sandbox=dict(NONE)))
        self.assertInvalid('runner.sandbox differs from the pending record')

    def test_sandbox_not_listed(self):
        """V27."""
        w = World(self)
        w.run('pass', sandbox={'id': 'other', 'sha256': '3' * 64})
        word, rc, out = w.verdict()
        self.assertEqual(word, 'invalid', out)
        self.assertIn('is not in the trusted sandbox_profiles', out)

    def test_env_not_listed(self):
        """V29's records, read by the verifier: key.env must be in the trusted envs (item 8)."""
        w = World(self)
        w.run('pass', key=w.key(env='0123456789ab'))
        word, rc, out = w.verdict(w.key(env='0123456789ab'))
        self.assertEqual(word, 'invalid', out)
        self.assertIn('is not in the trusted envs', out)

    def test_ledger_fields(self):
        """V28."""
        self.resign(lambda o: o.update(ledger_seq=0))
        self.assertInvalid('ledger_seq is 0 but ledger_prev is set')

    def test_changed_log(self):
        """V15b."""
        with open(os.path.join(self.dir, '0000.log'), 'ab') as f:
            f.write(b'x')
        self.assertInvalid('0000.log does not match')

    def test_unknown_file(self):
        """V14."""
        with open(os.path.join(self.dir, 'notes.txt'), 'w') as f:
            f.write('x')
        self.assertInvalid('unexpected notes.txt')

    def test_tree_prev_of_final(self):
        self.resign(lambda o: o.update(tree_prev=None))
        self.assertInvalid('has no tree_prev')

    def test_ignored_outside(self):
        self.resign(lambda o: o.update(ignored=[{'path': 'out.txt', 'type': 'file', 'sha256': '4' * 64}]))
        self.assertInvalid('outside every declared path')

    def test_other_checks_file(self):
        """Item 10: the checks file given is not the one the record names."""
        other = os.path.join(self.w.tmp, 'checks2')
        with open(other, 'wb') as f:
            f.write(b'a true\n# b\n')
        rc, out, err = self.w.verify('key', self.dir, '--repo', self.w.repo.path, '--checks', other)
        self.assertIn('verdict invalid', out)
        self.assertIn('checks differ from the checks file', out)

    def test_trust_from_base_not_subject(self):
        """S11: S3 adds k-other to its own allowed signers; a pass signed by k-other for S3's key is invalid."""
        w = self.w
        files = dict(w.repo.b0_files, **{'a.txt': b'a\n'})
        files.update({'.check-record/' + k: v for k, v in trust_files(w.keys, (A, B)).items()})
        s3 = w.repo.commit(files, [w.repo.s1], 'S3')
        lb = Ledger(w.ledger_dir, w.keys, B)
        w.run('pass', commit=s3, ledger=lb)
        word, rc, out = w.verdict(w.key(s3))
        self.assertEqual(word, 'invalid', out)
        rc, out, err = w.verify('key', w.ledger.keydir(w.key(s3)), '--trust', w.trust, '--expect', 'pass')
        self.assertEqual(rc, 0, out + err)


class Usage(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_root_needs_trust(self):
        key = self.w.key(self.w.repo.r0)
        self.assertIsNone(key[1])
        rc, out, err = self.w.key_mode(key)
        self.assertEqual(rc, 2, out + err)
        self.w.run('pass', key=key, commit=self.w.repo.r0)
        rc, out, err = self.w.verify('key', self.w.ledger.keydir(key), '--trust', self.w.trust, '--repo', self.w.repo.path,
                                     '--expect', 'pass')
        self.assertEqual(rc, 0, out + err)

    def test_no_trust_set_at_base(self):
        """The key of B0 reads its trust set from R0, which has none: exit 2."""
        rc, out, err = self.w.key_mode(self.w.key(self.w.repo.b0))
        self.assertEqual(rc, 2, out + err)
        self.assertIn('trust set has no', err)

    def test_bad_calls(self):
        for args in ([], ['frob'], ['key'], ['key', '/nonexistent/x'], ['audit'], ['ci', '--repo', self.w.repo.path],
                     ['key', '--force'], ['ci', '--repo', self.w.repo.path, '--commit', 'nosuch', '--digest', '0' * 64]):
            with self.subTest(args=args):
                self.assertEqual(self.w.verify(*args)[0], 2)


# ======================================================================================================== audit

class Audit(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.s2 = self.w.repo.commit(dict(self.w.repo.b0_files, **{'a.txt': b'a\n'}), [self.w.repo.r0], 'S2 other base')

    def audit(self):
        rc, out, err = self.w.verify('audit', self.w.ledger_dir)
        return rc, out + err

    def test_empty(self):
        self.assertEqual(self.audit(), (0, 'audit intact 0\n'))

    def test_intact_across_keys(self):
        self.w.run('pass')
        self.w.run('aborted', key=self.w.key(self.s2), commit=self.s2)
        rc, out = self.audit()
        self.assertEqual(rc, 0, out)
        self.assertIn('audit intact 4', out)

    def test_deleted_pair(self):
        """N06: the next record names a missing one."""
        recs = self.w.run('pass')
        self.w.run('pass', key=self.w.key(self.s2), commit=self.s2)
        d = self.w.ledger.keydir(self.w.key())
        for n in (recs[1][0], recs[1][0] + '.sig'):
            os.unlink(os.path.join(d, n))
        rc, out = self.audit()
        self.assertEqual(rc, 1, out)
        self.assertIn('no record has ledger_seq 1', out)
        self.assertIn('ledger_prev names no record of ledger_seq 1', out)

    def test_stale_head(self):
        recs = self.w.run('pass')
        with open(os.path.join(self.w.ledger.root, 'HEAD'), 'w') as f:
            f.write('0 %s %s\n' % (recs[0][1], os.path.relpath(os.path.join(self.w.ledger.keydir(self.w.key()), recs[0][0]),
                                                                   self.w.ledger.root)))
        rc, out = self.audit()
        self.assertEqual(rc, 1, out)
        self.assertIn('HEAD (0 ', out)

    def test_tampered_head(self):
        self.w.run('pass')
        with open(os.path.join(self.w.ledger.root, 'HEAD')) as f:
            n, _, path = f.read().split()
        with open(os.path.join(self.w.ledger.root, 'HEAD'), 'w') as f:
            f.write('%s %s %s\n' % (n, '5' * 64, path))
        self.assertEqual(self.audit()[0], 1)

    def test_head_absent(self):
        self.w.run('pass')
        os.unlink(os.path.join(self.w.ledger.root, 'HEAD'))
        rc, out = self.audit()
        self.assertEqual(rc, 1, out)
        self.assertIn('HEAD is absent', out)

    def test_two_records_one_seq(self):
        """A fork of the ledger chain: two records with one ledger_seq."""
        recs = self.w.run('pass')
        # rewind the writer to ledger_seq 0, so the other key's pending record takes ledger_seq 1 as well
        self.w.ledger.lseq, self.w.ledger.lsha = 0, recs[0][1]
        self.w.run('pending', key=self.w.key(self.s2), commit=self.s2)
        rc, out = self.audit()
        self.assertEqual(rc, 1, out)
        self.assertIn('ledger_seq 1 is held by', out)


# ======================================================================================================== CI

class CI(unittest.TestCase):
    """Spec 11.4: a commit C = S1 pushed to a target at B0, whose trust set lists k-good and k-other."""

    def setUp(self):
        self.w = World(self, signers=(A, B))
        self.repo = self.w.repo
        self.tree = self.repo.tree_of(self.repo.s1)
        self.la = self.w.ledger
        self.lb = Ledger(os.path.join(self.w.tmp, 'L2'), self.w.keys, B)
        self.files = {}
        self.tip = None

    def push(self, *ledgers, drop=()):
        """A fast-forward of the record ref: the union of the mirror and these ledgers' records of the tree, minus DROP."""
        for led in ledgers:
            for (key, name), data in led.files.items():
                if key[0] == self.tree:
                    self.files['%s/%s/%s/%s/%s' % (key[1] or 'root', key[2], key[3], led.principal, name)] = data
        for path in list(self.files):
            if path.rsplit('/', 1)[-1] in drop or path in drop:
                del self.files[path]
        self.tip = self.repo.commit(self.files, [self.tip] if self.tip else [], 'check-record/1 %s' % self.tree)
        git(self.repo.path, 'update-ref', 'refs/check-record/1/' + self.tree, self.tip)
        return self.tip

    def fetch(self, *ledgers):
        """What `run --remote` learns: the latest known record of the tree (spec 9.4)."""
        known = {}
        for path, data in self.files.items():
            if path.endswith('.json'):
                known[sha(data)] = json.loads(data)
        named = {o['tree_prev'] for o in known.values()}
        tips = [(o['started'], s) for s, o in known.items() if s not in named]
        for led in ledgers:
            if tips:
                led.know(self.tree, max(tips)[1])

    def ci(self, dig=None, env='none', *extra):
        rc, out, err = self.w.verify('ci', '--repo', self.repo.path, '--commit', self.repo.s1, '--target', self.repo.b0,
                                     '--require-objects', '--digest', dig or digest(World.CHECKS), '--env', env, *extra)
        last = out.strip().splitlines()[-1] if out.strip() else ''
        self.assertTrue(last.startswith('ci '), out + err)
        word = last.split()[2].split('=')[1]
        return rc, last.split()[1], word, out + err

    def test_a_field_of_the_wrong_type_crashes_nothing(self):
        """Each part of the ci mode that reads the records, on a record with one value of another kind, beside whole records."""
        class Stored:   # the mirror's files as record_tree and blob show them; everything else is the repository's
            def __init__(self, git, files):
                self.git, self.files = git, files

            def __getattr__(self, name):
                return getattr(self.git, name)

            def record_tree(self, rev):
                return [('100644', 'blob', sha(d), p) for p, d in self.files.items()]

            def blob(self, oid):
                return next(d for d in self.files.values() if sha(d) == oid)

        self.w.run('pass')
        self.push(self.la)
        self.fetch(self.lb)
        self.w.run('pass', key=self.key(b'b true\n'), ledger=self.lb, checks_bytes=b'b true\n')
        self.push(self.lb)
        v = load_verifier()
        real = v.Git(self.repo.path)
        trust = v.Trust.from_rev(real, self.repo.b0, self.w.tmp)
        good = next(p for p in self.files if p.endswith('/%s/0001.pass.json' % A))
        rec, mkey = json.loads(self.files[good]), tuple(good.split('/')[:3])

        def paths(x, at=()):
            for k, y in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
                yield at + (k,)
                yield from paths(y, at + (k,))
        for path in paths(rec):
            for value in (-7, 'x', True, [], {}, [[]]):
                bad = json.loads(json.dumps(rec))
                at = bad
                for k in path[:-1]:
                    at = at[k]
                if at[path[-1]] == value:
                    continue
                at[path[-1]] = value
                g = Stored(real, dict(self.files, **{good: canonical(bad)}))
                m = v.Mirror(g, None)
                late = v.late_check(m, None)
                for s in m.records:
                    late(s)
                self.assertNotEqual(v.mirror_key_verdict(m, self.tree, mkey, trust, g, late)[0], 'pass', (path, value))
                v.misplaced(m, self.tree)
                self.assertFalse([w for w in v.principal_audit(m) if not w.startswith((A, B))], (path, value))

    def key(self, checks=None, env='none'):
        return self.w.key(dig=digest(checks or World.CHECKS), env=env)

    def test_accepted(self):
        """O08; also with the checks file instead of the digest."""
        self.w.run('pass')
        self.push(self.la)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (0, 'accepted', 'pass'), out)
        rc, out, err = self.w.verify('ci', '--repo', self.repo.path, '--commit', self.repo.s1, '--checks', self.w.checks_file,
                                     '--target', self.repo.b0, '--require-objects')
        self.assertEqual(rc, 0, out + err)

    def test_require_objects(self):
        """D4: a record whose subject commit is not in the repository is invalid."""
        ghost = 'f' * len(self.repo.s1)
        parents = self.w.parents
        self.w.parents = lambda c: [self.repo.b0] if c == ghost else parents(c)
        self.w.run('pass', commit=ghost, key=self.key())
        self.push(self.la)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'invalid'), out)
        self.assertIn('is not in the repository', out)

    def test_target_and_require_objects_are_required(self):
        """ERRATA.md E4: C2 is gated by a key that its own parent C1 brings. CI judges it against the real head B0, and a call that leaves
        the target or the flag out decides nothing."""
        w = self.w = World(self)                # B0 lists k-good only
        self.repo, self.lb = w.repo, Ledger(os.path.join(w.tmp, 'L2'), w.keys, B)
        files = dict(w.repo.b0_files, **{'.check-record/' + k: v for k, v in trust_files(w.keys, (A, B)).items()})
        c1 = w.repo.commit(files, [w.repo.b0], 'C1')
        c2 = w.repo.commit(dict(files, **{'a.txt': b'a\n'}), [c1], 'C2')
        self.tree = w.repo.tree_of(c2)
        w.run('pass', commit=c2, key=w.key(c2), ledger=self.lb)
        self.push(self.lb)
        args = ['ci', '--repo', w.repo.path, '--commit', c2, '--digest', digest(World.CHECKS)]
        for extra, says in (([], '--target is missing'), (['--require-objects'], '--target is missing'),
                            (['--target', '', '--require-objects'], '--target is missing'),
                            (['--target', w.repo.b0], '--require-objects is missing')):
            with self.subTest(extra=extra):
                rc, out, err = w.verify(*args, *extra)
                self.assertEqual((rc, out), (2, ''), err)
                self.assertIn(says, err)
        rc, out, err = w.verify(*args, '--target', w.repo.b0, '--require-objects')
        self.assertEqual(rc, 1, out + err)
        self.assertIn('item 2', out)
        self.assertIn('item 4', out)

    def test_item1_no_trust_set(self):
        """Y01: a commit on R0, whose trusted revision holds no trust set."""
        c = self.repo.commit({'tracked.txt': b'tracked\n', 'a.txt': b'a\n'}, [self.repo.r0], 'C on R0')
        rc, out, err = self.w.verify('ci', '--repo', self.repo.path, '--commit', c, '--digest', digest(World.CHECKS),
                                     '--target', self.repo.r0, '--require-objects')
        self.assertEqual(rc, 1, out + err)
        self.assertIn('item 1', out)

    def test_item2_target(self):
        self.w.run('pass')
        self.push(self.la)
        rc, out, err = self.w.verify('ci', '--repo', self.repo.path, '--commit', self.repo.s1, '--digest', digest(World.CHECKS),
                                     '--target', self.repo.s1, '--require-objects')
        self.assertEqual(rc, 1, out + err)
        self.assertIn('item 2', out)

    def test_item3_env(self):
        k = self.key(env='0123456789ab')
        self.w.run('pass', key=k)
        self.push(self.la)
        rc, res, word, out = self.ci(env='0123456789ab')
        self.assertEqual((rc, res), (1, 'rejected'), out)
        self.assertIn('item 3', out)

    def test_item4_no_ref(self):
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'none'), out)

    def test_item4_fail(self):
        self.w.run('fail')
        self.push(self.la)
        self.assertEqual(self.ci()[:3], (1, 'rejected', 'fail'))

    def test_item4_other_signer_fail_outranks(self):
        """O09: A's pass and B's fail for the same key."""
        self.w.run('pass')
        self.push(self.la)
        self.fetch(self.lb)
        self.w.run('fail', ledger=self.lb)
        self.push(self.lb)
        self.assertEqual(self.ci()[:3], (1, 'rejected', 'fail'))

    def test_item4_principal_directory(self):
        """O11: records moved under another principal's directory."""
        self.w.run('pass')
        self.push(self.la)
        self.files = {p.replace('/%s/' % A, '/%s/' % B): d for p, d in self.files.items()}
        self.push()
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'invalid'), out)
        self.assertIn('is not the principal directory', out)

    def test_item4_unlisted_signer(self):
        """The trust set of B0 is read, not the mirror's claims: a signer listed nowhere is invalid."""
        w = World(self)        # B0 lists k-good only
        self.w, self.repo, self.la = w, w.repo, w.ledger
        self.tree = self.repo.tree_of(self.repo.s1)
        self.lb = Ledger(os.path.join(w.tmp, 'L2'), w.keys, B)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb)
        self.assertEqual(self.ci()[:3], (1, 'rejected', 'invalid'))

    def test_item5_none_profile(self):
        """O10: a mirror pass written under none."""
        self.w.run('pass', sandbox=NONE)
        self.push(self.la)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'pass'), out)
        self.assertIn('item 5', out)

    def test_item5_one_sandboxed_pass_decides(self):
        """A pass under none beside a sandboxed pass of another principal: the sandboxed one decides."""
        self.w.run('pass', sandbox=NONE)
        self.push(self.la)
        self.fetch(self.lb)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb)
        self.assertEqual(self.ci()[:3], (0, 'accepted', 'pass'))

    def test_item6_fail_under_other_digest(self):
        """O12."""
        self.w.run('fail', key=self.key(b'a false\n'), checks_bytes=b'a false\n')
        self.w.run('pass')
        self.push(self.la)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'pass'), out)
        self.assertIn('item 6', out)

    def test_item6_pending_under_other_digest(self):
        """O13: an unfinished pending record counts as a dead run."""
        self.w.run('pending', key=self.key(b'a false\n'), checks_bytes=b'a false\n')
        self.w.run('pass')
        self.push(self.la)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res), (1, 'rejected'), out)
        self.assertIn('item 6', out)

    def test_item6_other_env(self):
        """O14: the refusal is per env."""
        self.w.run('fail', key=self.key(b'a false\n'), checks_bytes=b'a false\n')
        self.w.run('pass', key=self.key(env='abc123def456'))
        self.push(self.la)
        self.assertEqual(self.ci(env='abc123def456')[:3], (0, 'accepted', 'pass'))

    def test_item7_deleted_record(self):
        """O17: B's records name A's fail, which a rewrite of the ref removed."""
        fail = self.w.run('fail', key=self.key(b'a false\n'), checks_bytes=b'a false\n')
        self.push(self.la)
        self.fetch(self.lb)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb, drop=(fail[1][0], fail[1][0] + '.sig'))
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res), (1, 'rejected'), out)
        self.assertIn('item 7', out)

    def test_item8_late_root(self):
        """O19: B ran without fetching; its root reached the ref after A's."""
        self.w.run('pass', key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.la)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'invalid'), out)
        self.assertIn('late root', out)

    def test_item8_honest_race(self):
        """O20: both wrote tree_prev null for the same key; the second to push is late, and CI refuses for good."""
        self.w.run('pass')
        self.w.run('pass', ledger=self.lb)
        self.push(self.la)
        self.push(self.lb)
        self.assertEqual(self.ci()[:3], (1, 'rejected', 'invalid'))

    def test_item8_two_roots_in_first_commit(self):
        """When the oldest commit that adds records adds two roots, there is no first root: every pass is from a late root."""
        self.w.run('pass')
        self.w.run('pass', ledger=self.lb, key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.la, self.lb)
        rc, decision, word, out = self.ci()
        self.assertEqual((rc, decision, word), (1, 'rejected', 'invalid'))
        self.assertIn('the record ref has no first root', out)

    def test_item8_fail_from_late_root_counts(self):
        """A fail that descends from a late root still counts."""
        self.w.run('pass', key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.la)
        self.w.run('fail', ledger=self.lb)
        self.push(self.lb)
        self.assertEqual(self.ci()[:3], (1, 'rejected', 'fail'))

    def test_fetch_then_run(self):
        """O15: B's pass of another digest is fetched first, so A's pending names it; accepted."""
        self.w.run('pass', ledger=self.lb, key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.lb)
        self.fetch(self.la)
        recs = self.w.run('pass')
        self.push(self.la)
        with open(os.path.join(self.la.keydir(self.key()), recs[0][0])) as f:
            self.assertIsNotNone(json.load(f)['tree_prev'])
        self.assertEqual(self.ci()[:3], (0, 'accepted', 'pass'))

    def test_fork_of_two_passes(self):
        """O21: A and B fetch the same latest record and both pass the same key."""
        self.w.run('pass', key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.la)
        self.fetch(self.la, self.lb)
        self.w.run('pass')
        self.w.run('pass', ledger=self.lb)
        self.push(self.la)
        self.push(self.lb)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (0, 'accepted', 'pass'), out)

    def test_fork_with_fail_branch(self):
        """O22 (a) and (b)."""
        self.w.run('pass', key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.la)
        self.fetch(self.la, self.lb)
        self.w.run('pass')
        self.w.run('fail', ledger=self.lb)
        self.push(self.la, self.lb)
        self.assertEqual(self.ci()[:3], (1, 'rejected', 'fail'))

    def test_fork_with_fail_under_other_digest(self):
        self.w.run('pass', key=self.key(b'a false\nb true\n'), checks_bytes=b'a false\nb true\n')
        self.push(self.la)
        self.fetch(self.la, self.lb)
        self.w.run('pass')
        self.w.run('fail', ledger=self.lb, key=self.key(b'c true\n'), checks_bytes=b'c true\n')
        self.push(self.la, self.lb)
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res, word), (1, 'rejected', 'pass'), out)
        self.assertIn('item 6', out)

    def test_stray_path(self):
        self.w.run('pass')
        self.push(self.la)
        self.files['README'] = b'x'
        self.push()
        rc, res, word, out = self.ci()
        self.assertEqual((rc, res), (1, 'rejected'), out)
        self.assertIn('outside the layout', out)


    def test_objects_as_stored(self):
        """ERRATA.md E4: a replacement ref shows S1 for a commit with no records, and no mode follows it; a graft file is exit 2."""
        self.w.run('pass')
        self.push(self.la)
        x = self.repo.commit(dict(self.repo.b0_files, **{'a.txt': b'not gated\n'}), [self.repo.b0], 'X')
        git(self.repo.path, 'replace', x, self.repo.s1)
        args = ['ci', '--repo', self.repo.path, '--digest', digest(World.CHECKS), '--target', self.repo.b0, '--require-objects', '--commit']
        rc, out, err = self.w.verify(*args, x)
        self.assertEqual(rc, 1, out + err)
        self.assertIn('there is no record ref', out)
        self.assertEqual(self.w.verify(*args, self.repo.s1)[0], 0)
        grafts = os.path.join(self.repo.path, '.git', 'info', 'grafts')
        os.makedirs(os.path.dirname(grafts), exist_ok=True)
        open(grafts, 'w').close()
        self.assertEqual(self.w.verify(*args, self.repo.s1)[0], 0)
        with open(grafts, 'w') as f:
            f.write('%s\n' % self.repo.s1)
        rc, out, err = self.w.verify(*args, self.repo.s1)
        self.assertEqual((rc, out), (2, ''), err)
        self.assertIn('graft file', err)
        self.assertEqual(self.w.key_mode()[0], 2)
        os.unlink(grafts)
        os.mkdir(grafts)
        self.assertEqual(self.w.verify(*args, self.repo.s1)[0], 2)

    def test_the_trust_set_of_the_base_as_stored(self):
        """The key mode: a base that lists k-good alone, shown by a replacement ref as one that lists k-other too."""
        w = World(self)
        lb = Ledger(os.path.join(w.tmp, 'L2'), w.keys, B)
        w.run('pass', ledger=lb)
        files = dict(w.repo.b0_files, **{'.check-record/' + k: v for k, v in trust_files(w.keys, (A, B)).items()})
        git(w.repo.path, 'replace', w.repo.b0, w.repo.commit(files, [w.repo.r0], 'more signers'))
        rc, out, err = w.verify('key', lb.keydir(w.key()), '--repo', w.repo.path)
        self.assertEqual((rc, out.strip().splitlines()[-1]), (1, 'verdict invalid'), out + err)


# ======================================================================================================== bootstrap

class Bootstrap(unittest.TestCase):
    """Spec 10.4 (group Y): C adds the three trust files on R0 and carries the owner's commit signature."""

    def setUp(self):
        self.w = World(self)
        self.repo = self.w.repo
        self.owner_signers = os.path.join(KEYS, 'owner.signers')

    def signed(self, files, parents, signer=OWNER, repo=None):
        """A commit signed the way git signs one: an SSH signature (namespace git) of the object without its signature
        header, in a gpgsig header (gpgsig-sha256 in a sha256 repository)."""
        repo = repo or self.repo
        tree = repo.tree(files)
        head = b'tree %s\n' % tree.encode()
        for p in parents:
            head += b'parent %s\n' % p.encode()
        head += b'author T <t@example.invalid> %s\ncommitter T <t@example.invalid> %s\n' % (DATE.encode(), DATE.encode())
        body = b'\nAdd the trust set\n'
        if signer is None:
            obj = head + body
        else:
            sig = self.w.keys.sign(signer, head + body, ns='git').rstrip(b'\n').split(b'\n')
            name = b'gpgsig' if repo.fmt == 'sha1' else b'gpgsig-sha256'
            obj = head + name + b' ' + sig[0] + b''.join(b'\n ' + line for line in sig[1:]) + b'\n' + body
        return git(repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=obj)

    def trust_added(self, **over):
        files = {'tracked.txt': b'tracked\n'}
        tf = trust_files(self.w.keys)
        tf.update(over)
        files.update({'.check-record/' + k: v for k, v in tf.items()})
        return files

    def boot(self, c, repo=None, target=None):
        rc, out, err = self.w.verify('bootstrap', '--repo', (repo or self.repo).path, '--commit', c, '--target', target or first_parent(repo or self.repo, c),
                                     '--owner-signers', self.owner_signers)
        return rc, out + err

    def test_accepted(self):
        """Y02."""
        rc, out = self.boot(self.signed(self.trust_added(), [self.repo.r0]))
        self.assertEqual(rc, 0, out)
        self.assertIn('bootstrap accepted signer=%s' % OWNER, out)

    def test_accepted_sha256(self):
        repo = Repo(self.w.tmp, self.w.keys, 'sha256')
        rc, out = self.boot(self.signed(self.trust_added(), [repo.r0], repo=repo), repo)
        self.assertEqual(rc, 0, out)

    def test_unsigned(self):
        """Y03."""
        rc, out = self.boot(self.signed(self.trust_added(), [self.repo.r0], signer=None))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 3', out)

    def test_wrong_signer(self):
        """Y04: k-good is not in the owner signers file."""
        rc, out = self.boot(self.signed(self.trust_added(), [self.repo.r0], signer=A))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 3', out)

    def test_tampered(self):
        """The signature covers the object: a commit that reuses it with another message does not verify."""
        c = self.signed(self.trust_added(), [self.repo.r0])
        raw = subprocess.run(['git', '-C', self.repo.path, 'cat-file', 'commit', c], stdout=subprocess.PIPE, check=True,
                             env=tool_env(), timeout=60).stdout
        c2 = git(self.repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=raw.replace(b'Add the', b'Add a'))
        rc, out = self.boot(c2)
        self.assertEqual(rc, 1, out)

    def test_the_target(self):
        """Y32: the commit's one parent is the target; Y33: a call without a target decides nothing."""
        r = self.repo
        r1 = r.commit({'tracked.txt': b'tracked\n', 'evil.txt': b'evil\n'}, [r.r0], 'not gated')
        r2 = r.commit({'tracked.txt': b'tracked\n', 'evil.txt': b'evil\n', 'b': b'b\n'}, [r1], 'moved on')
        c = self.signed(dict(self.trust_added(), **{'evil.txt': b'evil\n'}), [r1])
        for target in (r.r0, r2, c):
            rc, out = self.boot(c, target=target)
            self.assertEqual(rc, 1, out)
            self.assertIn('item 1: the commit\'s one parent %s is not the target %s' % (r1, target), out)
        self.assertEqual(self.boot(c, target=r1)[0], 0)
        for extra, says in (([], '--target is missing'), (['--target', ''], '--target is missing'), (['--target', 'nowhere'], 'is not a commit')):
            rc, out, err = self.w.verify('bootstrap', '--repo', r.path, '--commit', c, '--owner-signers', self.owner_signers, *extra)
            self.assertEqual((rc, out), (2, ''), err)
            self.assertIn(says, err)

    def test_other_changes(self):
        """Y05."""
        files = dict(self.trust_added(), **{'tracked.txt': b'changed\n'})
        rc, out = self.boot(self.signed(files, [self.repo.r0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 2', out)

    def test_a_hidden_submodule(self):
        """Y31: neither the .gitmodules of the work tree nor the configuration hides an added gitlink from item 2."""
        r = self.repo
        gm = {'tracked.txt': b'tracked\n', '.gitmodules': b'[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n'}
        r1 = r.commit(gm, [r.r0], 'R1')
        plain = self.signed(dict(self.trust_added(), **gm), [r1])
        idx = os.path.join(self.w.tmp, 'index.link')
        git(r.path, 'read-tree', plain, GIT_INDEX_FILE=idx)
        git(r.path, 'update-index', '--add', '--cacheinfo', '160000,%s,sub' % r.s1, GIT_INDEX_FILE=idx)
        tree, make = git(r.path, 'write-tree', GIT_INDEX_FILE=idx), r.tree
        r.tree = lambda files: tree
        linked = self.signed({}, [r1])
        r.tree = make
        for name, hide in (('nothing hides it', lambda: None),
                           ('.gitmodules', lambda: git(r.path, 'checkout', '-q', '--detach', r1)),
                           ('diff.ignoreSubmodules', lambda: git(r.path, 'config', 'diff.ignoreSubmodules', 'all'))):
            hide()
            with self.subTest(name):
                self.assertEqual(self.boot(plain)[0], 0)
                rc, out = self.boot(linked)
                self.assertEqual(rc, 1, out)
                self.assertIn("item 2: the commit does not differ", out)
                self.assertIn("A 'sub'", out)

    def test_trust_set_present(self):
        """Y06: on B0, the change goes through the gate."""
        files = dict(self.repo.b0_files, **{'.check-record/envs': b'none\nabc123def456\nx\n'})
        rc, out = self.boot(self.signed(files, [self.repo.b0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 1', out)

    def test_invalid_trust_file(self):
        """Y07."""
        rc, out = self.boot(self.signed(self.trust_added(envs=b'none\nnone\n'), [self.repo.r0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 2', out)

    def test_two_parents(self):
        rc, out = self.boot(self.signed(self.trust_added(), [self.repo.r0, self.repo.b0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 1', out)

    def test_two_files_only(self):
        files = self.trust_added()
        del files['.check-record/envs']
        rc, out = self.boot(self.signed(files, [self.repo.r0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 2', out)


# ======================================================================================================== skforge.py

def forge(*args, data=b''):
    p = subprocess.run([sys.executable, '-I', SKFORGE] + list(args), input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=120)
    if p.returncode != 0:
        raise AssertionError('skforge %s: %s' % (' '.join(args), p.stderr.decode()))
    return p.stdout


def sk_fields(armored):
    """(key blob, namespace, algorithm, signature data, flags, counter) of an sk SSHSIG, read here (not by the verifier)."""
    blob = base64.b64decode(b''.join(armored.strip().split(b'\n')[1:-1]))
    assert blob[:10] == b'SSHSIG\0\0\0\1', blob[:10]
    o, parts = 10, []
    for _ in range(5):
        n = int.from_bytes(blob[o:o + 4], 'big')
        parts.append(blob[o + 4:o + 4 + n])
        o += 4 + n
    assert o == len(blob)
    key, ns, _, _, sig = parts
    n = int.from_bytes(sig[:4], 'big')
    alg, o = sig[4:4 + n], 4 + n
    m = int.from_bytes(sig[o:o + 4], 'big')
    data, tail = sig[o + 4:o + 4 + m], sig[o + 4 + m:]
    assert len(tail) == 5, tail
    return key, ns, alg, data, tail[0], int.from_bytes(tail[1:], 'big')


class Forge(unittest.TestCase):
    """skforge.py, the test-only security-key signer of group Y: OpenSSH authenticates what it signs."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='crv-forge.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.signers = os.path.join(self.tmp, 'allowed')
        with open(self.signers, 'w') as f:
            for kind in ('sk-ed25519', 'sk-ecdsa'):
                f.write('o@x namespaces="git" %s\n' % forge('pub', kind, 'ssh:qargi-owner').decode().strip())

    def keygen(self, sig, message, ns='git'):
        p = os.path.join(self.tmp, 'sig')
        with open(p, 'wb') as f:
            f.write(sig)
        return subprocess.run(['ssh-keygen', '-Y', 'verify', '-f', self.signers, '-I', 'o@x', '-n', ns, '-s', p], input=message,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=tool_env(), timeout=60)

    def test_openssh_authenticates_both_kinds(self):
        """Both kinds, any flags (OpenSSH does not read them), ECDSA integers of each length class: ssh-keygen says Good."""
        for kind, flags, lens in (('sk-ed25519', '0x05', None), ('sk-ed25519', '0x00', None), ('sk-ecdsa', '0x05', '33,32'),
                                  ('sk-ecdsa', '0x01', '32,33'), ('sk-ecdsa', '0x05', '31,32'), ('sk-ecdsa', '0x04', '32,31')):
            with self.subTest(kind=kind, flags=flags, lens=lens):
                sig = forge('sign', kind, 'ssh:qargi-owner', 'git', flags, '9', *(['--lens', lens] if lens else []), data=b'm\n')
                k = self.keygen(sig, b'm\n')
                self.assertEqual(k.returncode, 0, k.stdout)
                self.assertIn(b'Good "git" signature for o@x with', k.stdout)
                key, ns, alg, data, got_flags, counter = sk_fields(sig)
                self.assertEqual((ns, got_flags, counter), (b'git', int(flags, 16), 9))
                self.assertEqual(alg, {'sk-ed25519': b'sk-ssh-ed25519@openssh.com', 'sk-ecdsa': b'sk-ecdsa-sha2-nistp256@openssh.com'}[kind])
                if lens:
                    r_len = int.from_bytes(data[:4], 'big')
                    s_len = int.from_bytes(data[4 + r_len:8 + r_len], 'big')
                    self.assertEqual(8 + r_len + s_len, len(data))
                    for got, want in ((r_len, int(lens.split(',')[0])), (s_len, int(lens.split(',')[1]))):
                        self.assertTrue(got <= 31 if want == 31 else got == want, (got, want))
                else:
                    self.assertEqual(len(data), 64)

    def test_what_openssh_refuses(self):
        """Another message, namespace or application, and a changed flags byte: ssh-keygen refuses (the flags are signed)."""
        sig = forge('sign', 'sk-ed25519', 'ssh:qargi-owner', 'git', '0x05', '9', data=b'm\n')
        self.assertNotEqual(self.keygen(sig, b'n\n').returncode, 0)
        self.assertNotEqual(self.keygen(sig, b'm\n', ns='file').returncode, 0)
        other = forge('sign', 'sk-ed25519', 'ssh:other', 'git', '0x05', '9', data=b'm\n')
        self.assertNotEqual(self.keygen(other, b'm\n').returncode, 0)
        blob = base64.b64decode(b''.join(sig.strip().split(b'\n')[1:-1]))
        raised = blob[:-5] + bytes([blob[-5] | 0x80]) + blob[-4:]
        t = base64.b64encode(raised).decode()
        armored = ('-----BEGIN SSH SIGNATURE-----\n%s\n-----END SSH SIGNATURE-----\n'
                   % '\n'.join(t[i:i + 70] for i in range(0, len(t), 70))).encode()
        self.assertNotEqual(self.keygen(armored, b'm\n').returncode, 0)

    def test_deterministic_and_fixed_keys(self):
        """The public keys are fixed (derived from labels), and one input gives one signature."""
        self.assertEqual(forge('pub', 'sk-ed25519', 'ssh:qargi-owner'), forge('pub', 'sk-ed25519', 'ssh:qargi-owner'))
        self.assertNotEqual(forge('pub', 'sk-ed25519', 'ssh:qargi-owner'), forge('pub', 'sk-ed25519', 'ssh:qargi-grant'))
        a = forge('sign', 'sk-ecdsa', 'a', 'git', '5', '1', data=b'x')
        self.assertEqual(a, forge('sign', 'sk-ecdsa', 'a', 'git', '5', '1', data=b'x'))


# ======================================================================================================== policy qargi-owner

sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
import owner_sig as O  # noqa: E402  (the test compares the verifier with it; the verifier never imports it)

with open(os.path.join(HERE, 'fixtures', 'owner-sig', 'vectors.json')) as _f:
    OVEC = json.load(_f)
OMSG = OVEC['message'].encode('ascii')
OPRINCIPAL = OVEC['principal']
OKEYS = OVEC['keys']
OAPP = OVEC['applications']
ONOW = datetime.datetime(2026, 12, 12, 12, 0, 0, tzinfo=datetime.timezone.utc)


def oapp(ns):
    return OAPP['grant'] if ns == O.NS_GRANT else OAPP['owner']


def oline(key, ns=None, principal=None, extra=''):
    k = OKEYS[key]
    if ns is None:
        ns = 'git,qargi-release-file/1' if k['type'] == O.ED else 'git,qargi-release-file/1,qargi-grant/1'
    return '%s namespaces="%s"%s %s %s' % (principal or OPRINCIPAL, ns, extra, k['public'], key)


def osigners(lines=None):
    return ('\n'.join([oline(k) for k in sorted(OKEYS)] if lines is None else lines) + '\n').encode('ascii')


def oarmor(blob):
    t = base64.b64encode(blob).decode('ascii')
    return '-----BEGIN SSH SIGNATURE-----\n%s\n-----END SSH SIGNATURE-----\n' % '\n'.join(t[i:i + 70] for i in range(0, len(t), 70))


def oblob(armored):
    return base64.b64decode(''.join(armored.strip().split('\n')[1:-1]))


class OwnerPolicy(unittest.TestCase):
    """The verifier's reading of the owner rules against qargi's: same outcome, same code (the messages may differ)."""

    def setUp(self):
        self.v = load_verifier()
        self.tmp = tempfile.mkdtemp(prefix='crv-owner.')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    # -- the two readings
    def theirs(self, armored, ns, data=None, message=OMSG, now=ONOW, principal=OPRINCIPAL, application=AUTO):
        data = osigners() if data is None else data
        try:
            snap = O.Signers('owner_signers', True, data, O.parse_signers(data))
            r = O.verify(message, armored, signers=snap, principal=principal, namespace=ns, now=now, git_object=(ns == O.NS_GIT),
                         application=oapp(ns) if application is AUTO else application)
        except O.OwnerSigError as e:
            return e.code, None
        return 'accept', r

    def mine(self, armored, ns, data=None, message=OMSG, now=ONOW, principal=OPRINCIPAL, application=AUTO, allowed=None):
        data = osigners() if data is None else data
        try:
            r = self.v.owner_check(data, principal, oapp(ns) if application is AUTO else application, ns, message, armored, self.tmp,
                                   now=now, allowed_signers=allowed)
        except self.v.OwnerRefusal as e:
            return e.code, None
        return 'accept', r

    def same(self, armored, ns, **kv):
        (a, ra), (b, rb) = self.mine(armored, ns, **kv), self.theirs(armored, ns, **kv)
        self.assertEqual(a, b, 'verifier %s, owner_sig %s' % (a, b))
        if a == 'accept':
            for k in ('principal', 'namespace', 'key_fingerprint', 'key_type', 'flags', 'software_key', 'note', 'line', 'signers_sha256'):
                self.assertEqual(ra[k], rb[k], k)
        return a

    def parse_same(self, armored):
        """ow_signature and O.parse_signature: both refuse with one code, or both read the same fields."""
        try:
            m = self.v.ow_signature(armored)
        except self.v.OwnerRefusal as e:
            m = e.code
        try:
            t = O.parse_signature(armored)
            t = {'key_blob': t.key.blob, 'type': t.key.type, 'app': t.key.application, 'namespace': t.namespace, 'flags': t.flags,
                 'counter': t.counter, 'blob': t.blob}
        except O.OwnerSigError as e:
            t = e.code
        self.assertEqual(m, t)
        return m

    def grammar_same(self, data):
        if isinstance(data, str):
            data = data.encode('utf-8')
        try:
            m = [(e['lineno'], e['principal'], e['namespaces'], e['valid_before'], e['blob']) for e in self.v.ow_signers(data)]
        except self.v.OwnerRefusal as e:
            m = (e.code, str(e).split(': ')[1])
        try:
            t = [(e.lineno, e.principal, e.namespaces, e.valid_before, e.key.blob) for e in O.parse_signers(data)]
        except O.OwnerSigError as e:
            t = (e.code, str(e).split(': ')[1])
        self.assertEqual(m, t, data[:300])
        return m

    # -- the fixed vectors
    @H.needs_owner_tools
    def test_every_vector_gives_its_outcome_in_both(self):
        """Every vector of tests/fixtures/owner-sig in its own namespace (git, release file, grant): the recorded outcome."""
        self.assertEqual(len(OVEC['vectors']), 33)
        for v in OVEC['vectors']:
            with self.subTest(v['name']):
                self.assertEqual(self.same(v['armored'], v['namespace']), v['expect'])

    @H.needs_owner_tools
    def test_every_vector_as_a_bootstrap_signature(self):
        """In namespace git, as the bootstrap reads it: only the git vectors with touch and PIN, and the software one, pass."""
        for v in OVEC['vectors']:
            with self.subTest(v['name']):
                got = self.same(v['armored'], 'git')
                if v['namespace'] != 'git':
                    self.assertEqual(got, 'sig-namespace')
                else:
                    self.assertEqual(got, v['expect'])

    @H.needs_owner_tools
    def test_mismatches(self):
        g, f = OVEC['vectors'][0], next(v for v in OVEC['vectors'] if v['name'] == 'ed-owner-git')
        self.assertEqual(g['name'], 'ske-owner-git-05')
        cases = [
            ('sig-principal', dict(principal='other@test.invalid')),
            ('sig-application', dict(application='ssh:other')),
            ('sig-application', dict(application='')),
            ('sig-invalid', dict(message=OMSG + b'x')),
            ('sig-key', dict(data=osigners([oline('skp-owner')]))),
            ('sig-namespace', dict(data=osigners([oline('ske-owner', ns='qargi-release-file/1')]))),
            ('sig-expired', dict(data=osigners([oline('ske-owner', extra=',valid-before="20261212"')]))),
            ('accept', dict(data=osigners([oline('ske-owner', extra=',valid-before="20261213"')]))),
            ('accept', dict(data=osigners([oline('ske-owner', extra=',valid-before="20261212"')]),
                            now=ONOW.replace(day=11, hour=23, minute=59, second=59))),
        ]
        for code, kv in cases:
            with self.subTest(code=code, kv=sorted(kv)):
                self.assertEqual(self.same(g['armored'], 'git', **kv), code)
        self.assertEqual(self.same(f['armored'], 'git', application=''), 'accept')    # a software key has no application

    # -- the wire, mutated
    def test_truncations_and_trailing_bytes(self):
        for name in ('ske-owner-git-05', 'skp-owner-file-05-r33-s33', 'skp-owner-file-05-s-short', 'ed-owner-git'):
            blob = oblob(next(v for v in OVEC['vectors'] if v['name'] == name)['armored'])
            with self.subTest(name):
                self.assertNotIsInstance(self.parse_same(oarmor(blob)), str)
                for n in range(len(blob)):
                    self.assertIsInstance(self.parse_same(oarmor(blob[:n])), str)
                for tail in (b'\0', b'\0\0\0\0'):
                    self.assertEqual(self.parse_same(oarmor(blob + tail)), 'sig-malformed')

    def test_every_byte_changed(self):
        """Each byte of three signatures replaced by two other values: the same code or the same fields from both readers."""
        for name in ('ske-owner-git-05', 'skp-owner-file-05-r-short', 'ed-owner-git'):
            blob = oblob(next(v for v in OVEC['vectors'] if v['name'] == name)['armored'])
            with self.subTest(name):
                for i in range(len(blob)):
                    for x in (0xff, 0x80):
                        self.parse_same(oarmor(blob[:i] + bytes([blob[i] ^ x]) + blob[i + 1:]))

    def test_inner_signatures(self):
        """The signature string of an sk-ecdsa vector rebuilt: kinds, algorithm and key type, mpints, flags and counter."""
        v = next(v for v in OVEC['vectors'] if v['name'] == 'skp-owner-git-05')
        blob = oblob(v['armored'])
        r = self.v.OwWire(blob[6:], 'x')
        r.u32()
        key, ns, res, h, sig = (r.string(9999) for _ in range(5))
        s = self.v.OwWire(sig, 'x')
        alg, data, flags, counter = s.name(), s.string(9999), s.take(1), s.take(4)
        d = self.v.OwWire(data, 'x')
        rr, ss = d.string(99), d.string(99)

        def st(b):
            return len(b).to_bytes(4, 'big') + b

        def build(alg=alg.encode(), data=data, tail=flags + counter, key=key):
            return oarmor(b'SSHSIG\0\0\0\1' + st(key) + st(ns) + st(res) + st(h) + st(st(alg) + st(data) + tail))
        cases = [
            ('sig-kind', build(alg=b'webauthn-sk-ecdsa-sha2-nistp256@openssh.com')),
            ('sig-kind', build(alg=b'sk-ecdsa-sha2-nistp256-cert-v01@openssh.com')),
            ('sig-kind', build(alg=b'ecdsa-sha2-nistp256')),
            ('sig-mismatch', build(alg=b'sk-ssh-ed25519@openssh.com')),
            ('sig-kind', build(key=st(b'sk-ecdsa-sha2-nistp256-cert-v01@openssh.com') + key[38:])),
            ('sig-malformed', build(tail=flags)),
            ('sig-malformed', build(tail=flags + counter + b'\0')),
            ('sig-malformed', build(data=st(rr) + st(ss) + st(b'\1'))),
            ('sig-malformed', build(data=st(b'\0' + rr) + st(ss))),
            ('sig-malformed', build(data=st(b'\0' * 33) + st(ss))),
            ('sig-malformed', build(data=st(rr))),
            ('sig-malformed', build(data=st(b'\xff' * 32) + st(ss))),
        ]
        for code, armored in cases:
            with self.subTest(code=code):
                self.assertEqual(self.parse_same(armored), code)

    def test_the_armour(self):
        a = OVEC['vectors'][0]['armored']
        for text in (a.replace('\n', '\r\n'), a.replace('SSH SIGNATURE', 'PGP SIGNATURE'), a[:-30] + '\n' + a[-29:],
                     a.replace('-----END SSH SIGNATURE-----\n', ''), 'x', '', a.replace('A', 'é', 1), a + 'x\n',
                     '\n'.join(a.split('\n')[:1] + [''.join(a.split('\n')[1:-2])] + a.split('\n')[-2:])):
            with self.subTest(text=text[:50]):
                self.assertIsInstance(self.parse_same(text), str)

    # -- the signers file
    def test_the_grammar_matrix(self):
        pub = OKEYS['ske-owner']['public']
        good = oline('ske-owner')
        texts = ['', '# nothing\n\n', good, good + '\n' + good, good + '\r\n', good + '\x00', good.encode() + b' \xc3\xa9',
                 'x' * 5000, b'#' * 65537, '%s namespaces="git" %s' % (OPRINCIPAL, O.SK_ED), '%s %s' % (OPRINCIPAL, pub),
                 '\t%s\tnamespaces="git"\t%s  a comment' % (OPRINCIPAL, pub),
                 '\n'.join([oline('ske-owner', ns='git'), oline('ske-owner', ns='qargi-release-file/1')]),
                 '\n'.join([oline('ske-owner'), oline('ske-owner', principal='other@test.invalid')]),
                 oline('ed-owner', ns='qargi-grant/1'), oline('ed-owner', ns='git,qargi-grant/1'), '\n'.join(oline(k) for k in OKEYS)]
        for p in ('*', 'owner*', 'own?r@test.invalid', '!owner@test.invalid', 'a,b', '-owner', 'oé', 'x' * 129):
            texts.append('%s namespaces="git" %s' % (p, pub))
        for ns in ('*', 'qargi-*', '!git', 'gi?', 'Git', 'git,git', '', 'file', 'qargi-release-file/2', 'git,', ',git', 'a b',
                   'check-record/1', 'git,qargi-grant/1'):
            texts.append('%s namespaces="%s" %s' % (OPRINCIPAL, ns, pub))
        for opts in ('cert-authority', 'cert-authority,namespaces="git"', 'namespaces="git",cert-authority',
                     'namespaces="git",valid-after="20200101"', 'namespaces="git",verify-required', 'namespaces="git",no-touch-required',
                     'namespaces="git",foo="x"', 'Namespaces="git"', 'namespaces=git', 'namespaces', 'namespaces="git",namespaces="git"',
                     'namespaces="git",valid-before="20991231",valid-before="20991231"', 'valid-before="20991231"', 'namespaces="git",,',
                     'namespaces="git"x', 'namespaces="g\\"it"', 'namespaces="git";valid-before="20991231"',
                     'valid-before="20991231",namespaces="git"', 'namespaces="git" valid-before="20991231"',
                     'namespaces="git" cert-authority', 'namespaces="git", valid-before="20991231"'):
            texts.append('%s %s %s' % (OPRINCIPAL, opts, pub))
        for d in ('20270230', '20271301', '20270000', '2027010', '202701011', '2027-01-01', '19691231', '19700101', '20280229',
                  'abcdefgh', '99991231'):
            texts.append('%s namespaces="git",valid-before="%s" %s' % (OPRINCIPAL, d, pub))
        ske, ed = pub.split()[1], OKEYS['ed-owner']['public'].split()[1]
        for t, b in (('sk-ssh-ed25519-cert-v01@openssh.com', ske), (O.WEBAUTHN, ske), ('ssh-rsa', ske), ('ecdsa-sha2-nistp256', ske),
                     (O.SK_EC, ske), (O.SK_ED, ed), (O.SK_ED, ske[:-4]), (O.SK_ED, ske + 'AAAA'), (O.SK_ED, '!!!!'),
                     (O.SK_ED, ske[:-1] + ('B' if ske[-1] == 'A' else 'A'))):
            texts.append('%s namespaces="git" %s %s' % (OPRINCIPAL, t, b))
        accepted = 0
        for text in texts:
            with self.subTest(text=str(text)[:80]):
                accepted += isinstance(self.grammar_same(text), list)
        self.assertGreaterEqual(accepted, 5)

    def test_every_character_of_a_line_removed(self):
        good = oline('skp-owner', extra=',valid-before="20991231"')
        for i in range(len(good)):
            self.grammar_same(good[:i] + good[i + 1:])

    def test_distinct_keys(self):
        """An owner key that is a key of the trust set's allowed_signers, also the same Ed25519 key under the other type."""
        ed = OKEYS['ed-owner']['public']
        raw = base64.b64decode(OKEYS['ske-owner']['public'].split()[1])[34:66]
        as_ed = base64.b64encode(b'\0\0\0\x0bssh-ed25519\0\0\0\x20' + raw).decode()
        for allowed, code in ((b'a namespaces="check-record/1" ' + ed.encode() + b'\n', 'signers-not-distinct'),
                              (('a namespaces="check-record/1" ssh-ed25519 %s\n' % as_ed).encode(), 'signers-not-distinct'),
                              (('a namespaces="check-record/1" ssh-ed25519 %s\n' % self.v_pub(A)).encode(), 'accept')):
            with self.subTest(code=code):
                got = self.mine(OVEC['vectors'][0]['armored'], 'git', allowed=allowed)[0]
                self.assertEqual(got, code)
                try:
                    O.check_distinct(O.parse_signers(osigners()), [allowed.decode()])
                    theirs = 'accept'
                except O.OwnerSigError as e:
                    theirs = e.code
                self.assertEqual(theirs, code)

    def v_pub(self, principal):
        with open(os.path.join(KEYS, {A: 'k-good', B: 'k-other'}[principal] + '.pub')) as f:
            return f.read().split()[1]

    # -- the forge


class OwnerBootstrap(unittest.TestCase):
    """bootstrap --policy qargi-owner end to end: commits signed by the forge's credentials and by keys/owner."""

    def setUp(self):
        self.w = World(self)
        self.repo = self.w.repo
        self.signers = os.path.join(self.w.tmp, 'owner.signers')

    def write_signers(self, *lines):
        with open(self.signers, 'w') as f:
            f.write(''.join(line + '\n' for line in lines))

    def sk_line(self, kind, app='ssh:qargi-owner', principal=OWNER, opts='namespaces="git"'):
        return '%s %s %s' % (principal, opts, forge('pub', kind, app).decode().strip())

    @staticmethod
    def owner_line():
        """The line of keys/owner.signers: keys/owner (software ssh-ed25519) for namespace git."""
        with open(os.path.join(KEYS, 'owner.signers')) as f:
            return f.read().strip()

    def commit(self, repo=None, kind=None, flags='0x05', app='ssh:qargi-owner', signer=OWNER, files=None, parents=None):
        """A commit on R0 adding the three valid trust files (or FILES, on PARENTS), signed by the forge's credential KIND, or by
        SIGNER's ssh key."""
        repo = repo or self.repo
        if files is None:
            files = {'tracked.txt': b'tracked\n'}
            files.update({'.check-record/' + k: v for k, v in trust_files(self.w.keys).items()})
        head = b'tree %s\n' % repo.tree(files).encode()
        for p in parents or [repo.r0]:
            head += b'parent %s\n' % p.encode()
        head += b'author T <t@example.invalid> %s\ncommitter T <t@example.invalid> %s\n' % (DATE.encode(), DATE.encode())
        body = b'\nAdd the trust set\n'
        if kind:
            sig = forge('sign', kind, app, 'git', flags, '3', data=head + body)
        else:
            sig = self.w.keys.sign(signer, head + body, ns='git')
        lines = sig.rstrip(b'\n').split(b'\n')
        name = b'gpgsig' if repo.fmt == 'sha1' else b'gpgsig-sha256'
        obj = head + name + b' ' + b'\n '.join(lines) + b'\n' + body
        return git(repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=obj)

    def boot(self, c, repo=None, policy=True, principal=OWNER, application='ssh:qargi-owner'):
        args = ['bootstrap', '--repo', (repo or self.repo).path, '--commit', c, '--target', first_parent(repo or self.repo, c), '--owner-signers', self.signers]
        if policy:
            args += ['--policy', 'qargi-owner', '--principal', principal, '--application', application]
        rc, out, err = self.w.verify(*args)
        return rc, out + err

    def test_three_types_accepted(self):
        self.write_signers(self.sk_line('sk-ed25519'), self.sk_line('sk-ecdsa'),
                           self.owner_line())
        for kind, want in (('sk-ed25519', 'type=sk-ssh-ed25519@openssh.com'), ('sk-ecdsa', 'type=sk-ecdsa-sha2-nistp256@openssh.com'),
                           (None, 'type=ssh-ed25519')):
            with self.subTest(kind=kind):
                rc, out = self.boot(self.commit(kind=kind))
                self.assertEqual(rc, 0, out)
                self.assertIn('bootstrap accepted signer=%s policy=qargi-owner %s ' % (OWNER, want), out)
                self.assertIn('(software key: no touch or PIN)' if kind is None else 'flags=0x05', out)

    def test_sha256_repository(self):
        repo = Repo(self.w.tmp, self.w.keys, 'sha256')
        self.write_signers(self.sk_line('sk-ecdsa'))
        rc, out = self.boot(self.commit(repo, kind='sk-ecdsa'), repo)
        self.assertEqual(rc, 0, out)
        rc, out = self.boot(self.commit(repo, kind='sk-ecdsa', flags='0x01'), repo)
        self.assertEqual(rc, 1, out)
        self.assertIn('item 3: policy qargi-owner: sig-flags: ', out)

    def test_refusals_and_the_default_mode(self):
        """Commits the spec's mode accepts and the policy refuses; the policy accepts nothing the spec's mode refuses."""
        ec, ed = self.sk_line('sk-ecdsa'), self.sk_line('sk-ed25519')
        for lines, kind, flags, app, code in (([ec], 'sk-ecdsa', '0x01', 'ssh:qargi-owner', 'sig-flags'),
                                              ([ec], 'sk-ecdsa', '0x04', 'ssh:qargi-owner', 'sig-flags'),
                                              ([self.sk_line('sk-ed25519', principal='someone-else')], 'sk-ed25519', '0x05',
                                               'ssh:qargi-owner', 'sig-principal'),
                                              ([ec, self.sk_line('sk-ed25519', app='ssh:qargi-grant')], 'sk-ed25519', '0x05',
                                               'ssh:qargi-grant', 'sig-application'),
                                              ([ec, ed.replace('"git"', '"git",valid-before="20200101"')], 'sk-ed25519', '0x05',
                                               'ssh:qargi-owner', 'sig-expired')):
            with self.subTest(kind=kind, flags=flags, app=app, code=code):
                self.write_signers(*lines)
                c = self.commit(kind=kind, flags=flags, app=app)
                rc, out = self.boot(c)
                self.assertEqual(rc, 1, out)
                self.assertIn('bootstrap rejected: item 3: policy qargi-owner: %s: ' % code, out)
                rc, out = self.boot(c, policy=False)
                self.assertEqual(rc, 0 if code != 'sig-expired' else 1, out)
        self.write_signers(ec)
        c = self.commit(kind='sk-ecdsa')
        self.assertEqual(self.boot(c)[0], 0)
        self.assertEqual(self.boot(c, principal='someone-else')[0], 1)
        self.assertEqual(self.boot(c, application='ssh:qargi-grant')[0], 1)

    def test_items_1_and_2_hold_under_the_policy(self):
        self.write_signers(self.sk_line('sk-ed25519'))
        files = {'tracked.txt': b'changed\n'}
        files.update({'.check-record/' + k: v for k, v in trust_files(self.w.keys).items()})
        rc, out = self.boot(self.commit(kind='sk-ed25519', files=files))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 2', out)
        rc, out = self.boot(self.commit(kind='sk-ed25519', parents=[self.repo.r0, self.repo.b0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 1', out)
        rc, out = self.boot(self.commit(kind='sk-ed25519', files=self.repo.b0_files, parents=[self.repo.b0]))
        self.assertEqual(rc, 1, out)
        self.assertIn('item 1', out)

    def test_usage(self):
        self.write_signers(self.owner_line())
        c = self.commit()
        base = ['bootstrap', '--repo', self.repo.path, '--target', self.repo.r0, '--owner-signers', self.signers]
        pol = ['--policy', 'qargi-owner', '--principal', OWNER, '--application', 'ssh:qargi-owner']
        self.assertEqual(self.w.verify(*base, '--commit', c, *pol)[0], 0)
        for extra in (['--commit', c, '--policy', 'other', '--principal', OWNER, '--application', 'a'],
                      ['--commit', c, '--principal', OWNER], ['--commit', c, '--application', 'a'],
                      ['--commit', c, '--policy', 'qargi-owner', '--principal', OWNER],
                      ['--commit', c, '--policy', 'qargi-owner', '--application', 'a'],
                      ['--commit', c, '--policy', 'qargi-owner', '--principal', 'own*', '--application', 'a'],
                      ['--commit', c, '--policy', 'qargi-owner', '--principal', OWNER, '--application', 'é'],
                      ['--commit', c[:12]] + pol, ['--commit', 'HEAD'] + pol,
                      ['--commit', c, '--owner-signers', os.path.join(self.w.tmp, 'absent')] + pol):
            with self.subTest(extra=extra):
                rc, out, err = self.w.verify(*base, *extra)
                self.assertEqual(rc, 2, out + err)
                self.assertNotIn('bootstrap ', out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
