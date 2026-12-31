#!/usr/bin/env python3
"""lib/check_record.py, the library of the check-record/1 gate: the checks file and its refusals (spec 4), the private copies and the
digest (5, with its worked example), the profile hashes the conformance harness asserts, the record builders and every consistency
rule (8), the ledger chain, HEAD and its one repair, the bounded append lock (9.1, 9.2), the tree chain (9.4), the trust set (10.3),
the verdict in table order (11.1, 11.2), the any-digest refusal (11.3), the mirror verdict and CI acceptance with forks and late
roots (11.4), the audit (11.5) and the ending record of gc-subjects (13.1).

Records written by the library are checked by the reference verifier (tests/conformance/check-record/verify-record.py, run as a
program, never imported), and records built here by hand, from the spec's field table and signed with ssh-keygen directly, are
checked by both: each verdict of the library must be the verifier's. Signed with the suite's test-only keys. Offline; skips when
ssh-keygen or git is not installed.
Run: python3 tests/test_check_record.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, shutil, stat, subprocess, sys, tempfile, threading, unittest  # noqa: E401
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
import check_record as C  # noqa: E402
import marshal_sign as MS  # noqa: E402

SUITE = os.path.join(HERE, 'conformance', 'check-record')
VERIFY = os.path.join(SUITE, 'verify-record.py')
KEYS = os.path.join(SUITE, 'keys')
A = 'qargi-00000000000000a1'
B = 'qargi-00000000000000b2'
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
DEFAULT_SHA = 'aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac'
BUILD_SHA = '24a3a036f40cea409ca9b8ce1ddba58e15a205555a601772fb181381109fe036'
FIX_SHA = '569d11e4ea606c12f78748ccbcaf9352c45a6117594cdbc477d2d0b42c8674a3'
WORKED_CHECKS = b'# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n'
WORKED_PIN = b'#!/bin/sh\nexec make test\n'
WORKED_DIGEST = '06615fd79b78743f733b9cacb358ddf0b4740562cfba7776a8408cfd85ad9dfb'
FIX_NAMES = ['FIX_CACHE', 'FIX_GID', 'FIX_GONE', 'FIX_HARNESS_PID', 'FIX_HOME', 'FIX_KEY', 'FIX_LEDGER', 'FIX_PORT', 'FIX_PROFILES',
             'FIX_REPO', 'FIX_SECRET', 'FIX_SOCK', 'FIX_T1', 'FIX_T2', 'FIX_T3', 'FIX_UID']
DATE = '1767225600 +0000'
STARTED = '2026-01-01T00:00:00Z'
ENDED = '2026-01-01T00:00:05Z'


def setUpModule():
    for tool in ('ssh-keygen', 'git'):
        if not shutil.which(tool):
            raise unittest.SkipTest('%s is not installed: the check-record tests need it' % tool)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canon(obj):
    """Spec 7, written again here: the hand-built records do not go through the library's canonical form."""
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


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


def write(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)
    if mode is not None:
        os.chmod(path, mode)
    return path


def verifier(*args):
    p = subprocess.run([sys.executable, VERIFY] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tool_env(),
                       timeout=300)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def put(obj, path, value):
    """A copy of OBJ with VALUE at PATH, a list of keys and indexes."""
    new = json.loads(json.dumps(obj))
    at = new
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value
    return new


def wrong_types(obj):
    """(path, copy) for each value of a record, at any depth, with each value of another kind in its place."""
    def paths(v, at):
        for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
            yield at + [k], x
            yield from paths(x, at + [k])
    for path, old in paths(obj, []):
        for value in (-7, 'x', True, [], {}, [[]], {'x': {}}):
            if type(value) is not type(old) or value != old and not isinstance(old, str):
                yield path, put(obj, path, value)


class World:
    """One repository and two keys. R0 has no trust set; B0 = R0 plus the trust set (signers SIGNERS, profiles none and default,
    envs none and abc123def456); S1 = B0 plus a file; B1 = B0 plus another file; S2 has tree(S1) on B1. One ledger per principal."""

    def __init__(self, tc, signers=(A,), fmt='sha1', checks=b'a true\n'):
        self.tc = tc
        self.tmp = tempfile.mkdtemp(prefix='crt.')
        tc.addCleanup(C.remove_private, self.tmp)
        kd = os.path.join(self.tmp, 'keys')
        os.makedirs(kd)
        self.keyfile = {}
        for principal, name in ((A, 'k-good'), (B, 'k-other')):
            for ext in ('', '.pub'):
                shutil.copy(os.path.join(KEYS, name + ext), os.path.join(kd, name + ext))
            os.chmod(os.path.join(kd, name), 0o600)
            self.keyfile[principal] = os.path.join(kd, name)
        self.signer = {p: C.Signer(f) for p, f in self.keyfile.items()}
        self.fmt = fmt
        self.repo = os.path.join(self.tmp, 'repo')
        subprocess.run(['git', 'init', '-q', '--object-format=' + fmt, self.repo], check=True, env=tool_env(), timeout=60)
        self.trust_files = {
            'allowed_signers': ''.join('%s\n' % self.signer[p].signers_line() for p in signers).encode(),
            'sandbox_profiles': ('# id sha256\nnone %s\ndefault %s\n' % (NONE_SHA, DEFAULT_SHA)).encode(),
            'envs': b'none\nabc123def456\n'}
        base = {'tracked.txt': b'tracked\n'}
        self.r0 = self.commit(base, [], 'R0')
        self.b0_files = dict(base, **{'.check-record/' + k: v for k, v in self.trust_files.items()})
        self.b0 = self.commit(self.b0_files, [self.r0], 'B0')
        self.s1 = self.commit(dict(self.b0_files, **{'a.txt': b'a\n'}), [self.b0], 'S1')
        self.b1 = self.commit(dict(self.b0_files, **{'b.txt': b'b\n'}), [self.b0], 'B1')
        self.s2 = self.commit(dict(self.b0_files, **{'a.txt': b'a\n'}), [self.b1], 'S2')
        self.git = C.GitRepo(self.repo)
        self.ledger = {A: C.Ledger(os.path.join(self.tmp, 'LA')), B: C.Ledger(os.path.join(self.tmp, 'LB'))}
        self.proot = os.path.join(self.tmp, 'private')
        os.makedirs(self.proot)
        self.private = self.checks(checks)
        self.n = 0

    def checks(self, data, pins=()):
        """A Private for checks DATA and pins [(name, bytes)]."""
        self.n_checks = getattr(self, 'n_checks', 0) + 1
        d = os.path.join(self.tmp, 'checks-%d' % self.n_checks)
        paths = [write(os.path.join(d, 'pins', n), b) for n, b in pins]
        pv = C.make_private(self.proot, write(os.path.join(d, 'checks'), data), paths)
        return pv

    def files(self, files):
        idx = os.path.join(self.tmp, 'index')
        if os.path.exists(idx):
            os.unlink(idx)
        for path, data in sorted(files.items()):
            mode = '100644'
            if isinstance(data, tuple):
                mode, data = data
            oid = git(self.repo, 'hash-object', '-w', '--stdin', data=data)
            git(self.repo, 'update-index', '--add', '--cacheinfo', '%s,%s,%s' % (mode, oid, path), GIT_INDEX_FILE=idx)
        return git(self.repo, 'write-tree', GIT_INDEX_FILE=idx)

    def commit(self, files, parents, msg, tree=None):
        args = ['commit-tree', tree or self.files(files), '-m', msg]
        for p in parents:
            args += ['-p', p]
        return git(self.repo, *args)

    def tree_of(self, rev):
        return git(self.repo, 'rev-parse', rev + '^{tree}')

    def key(self, commit=None, env='none', private=None):
        _, tree, parents = self.git.subject(commit or self.s1)
        return C.Key(tree, parents[0] if parents else None, (private or self.private).digest, env)

    def trust(self, rev=None):
        t = self.git.trust(rev or self.b0)
        self.tc.addCleanup(t.close)
        return t

    # -- runs written by the library
    def run(self, final='pass', commit=None, principal=A, sandbox=('default', DEFAULT_SHA), env='none', private=None, known=(),
            seq=0, prev=None, log=b'log of the run\n', run_id=None):
        """A pending record at SEQ written by the library and, unless FINAL is 'pending', its ending record: pass, fail, aborted
        or interrupted. -> (key, [(relpath, data, sha)])."""
        pv = private or self.private
        commit = commit or self.s1
        fmt, tree, parents = self.git.subject(commit)
        key = C.Key(tree, parents[0] if parents else None, pv.digest, env)
        ledger = self.ledger[principal]
        self.n += 1
        run_id = run_id or '%032x' % self.n
        runner = C.runner_object('test-host-1', sandbox[0], sandbox[1], C.SHELLS[0], principal, 'qargi-gate/0.0.0')
        pend = C.pending_record(seq, prev, run_id, key, C.subject_object(commit, parents, fmt), pv.checks_object(),
                                pv.checks.steps, runner, STARTED)
        lk = C.try_key_lock(ledger.keydir(key))
        self.tc.assertIsNotNone(lk)
        try:
            out = [ledger.append(key, pend, self.signer[principal], known)]
            if final == 'pending':
                return key, out
            pend_sha = out[0][2]
            if final in ('pass', 'fail') and log is not None:
                write(ledger.log_path(key, seq), log)
            logf = {'sha256': sha(log), 'bytes': len(log)} if log is not None else None
            steps = pv.checks.steps
            if final == 'pass':
                rec = C.final_record(pend, pend_sha, 'pass', [C.step_entry(n, c, 'pass', 0, 1) for n, c in steps], ENDED, logf)
            elif final == 'fail':
                entries = [C.step_entry(n, c, 'fail', 1, 1, 'exit') if i == 0 else C.step_entry(n, c) for i, (n, c) in enumerate(steps)]
                rec = C.final_record(pend, pend_sha, 'fail', entries, ENDED, logf, failed_step=steps[0][0], reason='exit')
            elif final == 'aborted':
                rec = C.aborted_record(pend, pend_sha, ENDED)
            elif final == 'interrupted':
                rec = C.interrupted_record(pend, pend_sha, ENDED, host='test-host-2')
            else:
                raise AssertionError(final)
            out.append(ledger.append(key, rec, self.signer[principal], known))
        finally:
            os.close(lk)
        return key, out

    # -- verdicts of both verifiers
    def mine(self, key, principal=A, lock=None, **kw):
        return C.verify_key(self.ledger[principal], key, self.trust(key.base or self.b0), objects=self.git.subject,
                            require_objects=True, lock=lock, **kw)

    def theirs(self, key, principal=A, no_lock=False):
        args = ['key', self.ledger[principal].keydir(key), '--repo', self.repo, '--require-objects']
        if key.base is None:
            args += ['--trust-rev', self.b0]
        if no_lock:
            args.append('--no-lock')
        rc, out, err = verifier(*args)
        lines = out.strip().splitlines()
        self.tc.assertTrue(lines and lines[-1].startswith('verdict '), out + err)
        return lines[-1].split()[1]

    def both(self, key, expect, principal=A, lock=None):
        mine = self.mine(key, principal, lock=lock)
        self.tc.assertEqual(mine.verdict, expect, '\n'.join(mine.lines()))
        self.tc.assertEqual(self.theirs(key, principal, no_lock=(lock == 'free')), expect)
        return mine

    def audits(self, principal=A):
        broken, n = C.audit(self.ledger[principal].root)
        rc, out, _ = verifier('audit', self.ledger[principal].root)
        self.tc.assertEqual(rc == 0, not broken, out + '\n'.join(broken))
        return broken, n

    # -- hand-built records, signed with ssh-keygen directly
    def sign(self, principal, data, ns='check-record/1'):
        d = tempfile.mkdtemp(dir=self.tmp)
        msg = write(os.path.join(d, 'm'), data)
        p = subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', ns, '-f', self.keyfile[principal], msg], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=tool_env(), timeout=60)
        self.tc.assertEqual(p.returncode, 0, p.stderr.decode())
        with open(msg + '.sig', 'rb') as f:
            return f.read()

    def put(self, key, name, obj=None, raw=None, principal=A, signer=None, ns='check-record/1', sig=True):
        """Write OBJ (or the bytes RAW) as NAME in KEY's directory of PRINCIPAL's ledger, signed by SIGNER."""
        data = raw if raw is not None else canon(obj)
        d = self.ledger[principal].keydir(key)
        write(os.path.join(d, name), data)
        if sig:
            write(os.path.join(d, name + '.sig'), self.sign(signer or principal, data, ns))
        return sha(data)

    def load(self, key, name, principal=A):
        with open(os.path.join(self.ledger[principal].keydir(key), name), 'rb') as f:
            return f.read()

    # -- record refs (built here with git plumbing; the library writes no ref)
    def mirror_files(self, principal, key):
        """{mirror path: bytes} of the records and signatures of KEY in PRINCIPAL's ledger (spec 9.3)."""
        d = self.ledger[principal].keydir(key)
        out = {}
        for name in sorted(os.listdir(d)):
            if C.REC_NAME_RE.fullmatch(name) or C.SIG_NAME_RE.fullmatch(name):
                with open(os.path.join(d, name), 'rb') as f:
                    out['/'.join([key.base or 'root', key.digest, key.env, principal, name])] = f.read()
        return out

    def push(self, tree, *snapshots):
        """Commits each snapshot {path: bytes} in turn on refs/check-record/1/<tree> (first parent the one before)."""
        ref = 'refs/check-record/1/%s' % tree
        tip = self.git.commit(ref)
        for files in snapshots:
            c = self.commit(files, [tip] if tip else [], 'check-record/1 %s' % tree)
            git(self.repo, 'update-ref', ref, c)
            tip = c
        return tip

    def ci_both(self, commit, digest, env='none', accepted=True, verdict=None, target=None, says=(), checks=None):
        target = target or self.git.subject(commit)[2][0]
        res, tree, base = self.git.ci(commit, digest, env, target, checks=checks)
        rc, out, err = verifier('ci', '--repo', self.repo, '--commit', commit, *(['--checks', checks.checks_path] if checks else ['--digest', digest]),
                                '--env', env, '--target', target, '--require-objects')
        last = out.strip().splitlines()[-1] if out.strip() else ''
        self.tc.assertEqual(res.accepted, accepted, '\n'.join(res.reasons + res.notes))
        self.tc.assertEqual(rc, 0 if accepted else 1, out + err)
        if verdict is not None:
            self.tc.assertEqual(res.verdict, verdict, '\n'.join(res.reasons + res.notes))
            self.tc.assertIn('verdict=%s ' % verdict, last)
        for text in says:
            self.tc.assertIn(text, '\n'.join(res.reasons))
            self.tc.assertIn(text, out)
        return res


# ======================================================================================================== vectors and canonical form

class Vectors(unittest.TestCase):
    def test_worked_digest(self):
        """Spec 5's worked example, from the bytes and from private copies."""
        self.assertEqual(C.sha256(WORKED_CHECKS), '1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667')
        self.assertEqual(C.sha256(WORKED_PIN), '4ce958798e7a2b471a52ec3041c1e854f38ea0a17a9ee864d9ae1fef0e767347')
        self.assertEqual(C.checks_digest(C.sha256(WORKED_CHECKS), [('run-tests.sh', C.sha256(WORKED_PIN))]), WORKED_DIGEST)
        w = World(self)
        pv = w.checks(WORKED_CHECKS, [('run-tests.sh', WORKED_PIN)])
        self.assertEqual(pv.digest, WORKED_DIGEST)
        self.assertEqual(pv.checks.ignored, ['build/'])
        self.assertEqual(pv.checks.steps, [('build', 'make build'), ('test', '"$GATE_PINS/run-tests.sh"')])

    def test_digest_bytes(self):
        self.assertEqual(C.digest_bytes(C.sha256(WORKED_CHECKS), []),
                         b'{"file_sha256":"1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667","pins":[],'
                         b'"schema":"check-record/1"}')

    def test_profile_hashes(self):
        """The profile hashes the conformance harness asserts: none, default, the build example of spec 6.4 and the fix profile."""
        self.assertEqual(C.profile_sha256(C.NONE_PROFILE), NONE_SHA)
        self.assertEqual(C.NONE_SHA, NONE_SHA)
        self.assertEqual(C.profile_sha256(C.DEFAULT_PROFILE), DEFAULT_SHA)
        self.assertEqual(C.DEFAULT_SHA, DEFAULT_SHA)
        build = {'binds': [{'mode': 'ro', 'path': '/opt/toolchain'}, {'mode': 'overlay', 'path': '/var/cache/build'}],
                 'env': {'pass': ['TZ'], 'set': [{'name': 'LANG', 'value': 'C.UTF-8'}]}, 'id': 'build', 'network': 'loopback',
                 'schema': 'check-record-sandbox/1', 'unshare': ['ipc', 'net', 'pid']}
        self.assertEqual(C.profile_sha256(build), BUILD_SHA)
        fix = dict(C.DEFAULT_PROFILE, id='fix', env={'pass': FIX_NAMES, 'set': []})
        self.assertEqual(C.profile_sha256(fix), FIX_SHA)
        self.assertEqual(C.canonical(C.NONE_PROFILE),
                         b'{"binds":[],"env":{"pass":[],"set":[]},"id":"none","network":"host","schema":"check-record-sandbox/1",'
                         b'"unshare":[]}')

    def test_canonical(self):
        self.assertIs(C.canonical, MS.canonical_json)
        self.assertTrue(C.is_canonical(b'{"a":1,"b":[null,"x"]}'))
        for bad in (b'{"b":1,"a":2}', b'{"a": 1}', b'{"a":1}\n', b'{"a":1.0}', b'{"a":1,"a":1}', b'{"a":-0}', '{"a":"é"}'.encode(),
                    b'{"a":"\\u0041"}', b'[1e2]'):
            with self.subTest(bad=bad):
                self.assertFalse(C.is_canonical(bad))
        for bad in (b'{"a":1.5}', b'{"a":NaN}', b'{"a":1,"a":2}', '{"a":"é"}'.encode()):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                C.strict_load(bad)

    def test_small_helpers(self):
        self.assertRegex(C.new_run_id(), r'^[0-9a-f]{32}$')
        self.assertNotEqual(C.new_run_id(), C.new_run_id())
        self.assertEqual(C.stamp(0), '1970-01-01T00:00:00Z')
        k = C.Key('a' * 40, None, 'b' * 64, 'none')
        self.assertEqual(C.status_line('pass', k), 'check-record/1 pass tree=%s base=root digest=%s env=none' % ('a' * 40, 'b' * 64))
        self.assertEqual(C.status_line('refused'), 'check-record/1 refused tree=- base=- digest=- env=-')
        self.assertEqual(C.key_relpath(k), os.path.join('a' * 40, 'root', 'b' * 64, 'none'))
        for bad in (('a' * 39, None, 'b' * 64, 'none'), ('a' * 40, 'c' * 64, 'b' * 64, 'none'), ('a' * 40, None, 'B' * 64, 'none'),
                    ('a' * 40, None, 'b' * 64, '..'), ('a' * 40, None, 'b' * 64, '.'), ('a' * 40, None, 'b' * 64, 'a/b'),
                    ('a' * 40, None, 'b' * 64, 'x' * 65)):
            with self.subTest(bad=bad), self.assertRaises(C.UsageError):
                C.check_key(bad)
        self.assertTrue(C.covered('build/x', ['build/']))
        self.assertTrue(C.covered('build', ['build']))
        self.assertFalse(C.covered('buildx', ['build/']))


# ======================================================================================================== the checks file (spec 4)

class ChecksFile(unittest.TestCase):
    REFUSED = {
        'C05 empty': b'',
        'C06 comment-only': b'# a\n# b\n',
        'C07 blank-only': b'\n\n',
        'C08 ignored-only': b'!ignored build/\n',
        'C09 tab': b'a\ttrue\n',
        'C10 CR': b'a true\r\n',
        'C11 non-ASCII': b'a echo \xc3\xa9\n',
        'C12 NUL': b'a true\0\n',
        'C13 too large': b'#' + b'x' * 65535 + b'\na true\n',
        'C14 no command': b'a\n',
        'C14 name and a space': b'a \n',
        'C15 two spaces': b'a  true\n',
        'C16 leading space': b' a true\n',
        'C17 spaces-only line': b'a true\n   \n',
        'C18 bad name': b'a/b true\n',
        'C19 name of 65': b'x' * 65 + b' true\n',
        'C20 duplicate names': b'a true\na true\n',
        'C21 unknown directive': b'!keep build/\na true\n',
        'C21 timeout reserved': b'!timeout 5\na true\n',
        'C22 absolute': b'!ignored /abs/\na true\n',
        'C22 dot-dot': b'!ignored a/../b\na true\n',
        'C22 dot-slash': b'!ignored ./b\na true\n',
        'C22 dot': b'!ignored .\na true\n',
        'C22 double slash': b'!ignored b//c\na true\n',
        'C22 glob': b'!ignored b*\na true\n',
        'C22 question': b'!ignored b?\na true\n',
        'C22 bracket': b'!ignored b[\na true\n',
        'C22 backslash': b'!ignored b\\c\na true\n',
        'C22 no path': b'!ignored \na true\n',
        'C22 two words': b'!ignored a b\na true\n',
        'C22 no space': b'!ignored\na true\n',
        'DEL byte': b'a true\x7f\n',
    }

    def test_refusals(self):
        for name, data in self.REFUSED.items():
            with self.subTest(name), self.assertRaises(C.UsageError):
                C.parse_checks(data)

    def test_accepted(self):
        self.assertEqual(C.parse_checks(b'a true'), C.Checks([('a', 'true')], []))                       # C23
        self.assertEqual(C.parse_checks(b'#x\na true\n'), C.Checks([('a', 'true')], []))                 # C24
        self.assertEqual(C.parse_checks(b'x' * 64 + b' true\n').steps, [('x' * 64, 'true')])
        self.assertEqual(C.parse_checks(b'a  \n'.replace(b'  ', b' x  y ')).steps, [('a', 'x  y ')])
        c = C.parse_checks(b'\n!ignored build/\na make\n\n# c\n!ignored out\nb.c-_1 test "$X" | cat\n')
        self.assertEqual(c.steps, [('a', 'make'), ('b.c-_1', 'test "$X" | cat')])
        self.assertEqual(c.ignored, ['build/', 'out'])
        big = b'a true\n' + b'#' * (65536 - 8) + b'\n'
        self.assertEqual(len(big), 65536)
        self.assertEqual(C.parse_checks(big).steps, [('a', 'true')])

    @staticmethod
    def _refused(path):
        try:
            C.read_checks_file(path)
        except C.UsageError:
            return True
        return False

    def test_file_refusals(self):
        t = tempfile.mkdtemp()
        self.addCleanup(C.remove_private, t)
        with self.assertRaises(C.UsageError):                     # C01
            C.read_checks_file(os.path.join(t, 'nofile'))
        with self.assertRaises(C.UsageError):                     # C03
            C.read_checks_file(t)
        fifo = os.path.join(t, 'fifo')
        os.mkfifo(fifo)
        got = []
        reader = threading.Thread(target=lambda: got.append(self._refused(fifo)), daemon=True)
        reader.start()
        reader.join(60)                                           # C04: refused, never a blocking open
        self.assertEqual(got, [True])
        with self.assertRaises(C.UsageError):                     # C05
            C.read_checks_file(write(os.path.join(t, 'empty'), b''))
        with self.assertRaises(C.UsageError):                     # C13
            C.read_checks_file(write(os.path.join(t, 'big'), b'#' * 65537))
        good = write(os.path.join(t, 'good'), b'a true\n')
        link = os.path.join(t, 'link')
        os.symlink(good, link)
        self.assertEqual(C.read_checks_file(link), b'a true\n')   # a symlink to a regular file is read
        if os.getuid() != 0:                                      # C02
            write(os.path.join(t, 'noread'), b'a true\n', 0o000)
            with self.assertRaises(C.UsageError):
                C.read_checks_file(os.path.join(t, 'noread'))


class PrivateCopies(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(C.remove_private, self.t)
        self.root = os.path.join(self.t, 'root')
        os.makedirs(self.root)
        self.checks = write(os.path.join(self.t, 'checks'), b'a sleep 2\nb true\n')

    def test_copies(self):
        p1 = write(os.path.join(self.t, 'x', 'b.sh'), b'x\n')
        p2 = write(os.path.join(self.t, 'y', 'a.sh'), b'y\n')
        pv = C.make_private(self.root, self.checks, [p1, p2])
        self.addCleanup(C.remove_private, pv.dir)
        self.assertEqual(stat.S_IMODE(os.stat(pv.dir).st_mode), 0o700)
        self.assertEqual(os.path.dirname(pv.dir), self.root)
        self.assertEqual(pv.pins, [('a.sh', C.sha256(b'y\n')), ('b.sh', C.sha256(b'x\n'))])
        for n in ('a.sh', 'b.sh'):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(pv.pins_dir, n)).st_mode), 0o444)
        self.assertFalse(os.access(pv.pins_dir, os.W_OK) and os.getuid() != 0)
        # C25, D08: the copies are what counts; a later change of the originals changes nothing
        write(self.checks, b'a sleep 2\nb false\n')
        write(p1, b'exit 1\n')
        with open(pv.checks_path, 'rb') as f:
            self.assertEqual(f.read(), b'a sleep 2\nb true\n')
        self.assertEqual(pv.file_sha256, C.sha256(b'a sleep 2\nb true\n'))
        self.assertEqual(pv.checks.steps, [('a', 'sleep 2'), ('b', 'true')])
        self.assertEqual(pv.checks_object(), {'file_sha256': pv.file_sha256, 'ignored_paths': [],
                                              'pins': [{'name': 'a.sh', 'sha256': C.sha256(b'y\n')},
                                                       {'name': 'b.sh', 'sha256': C.sha256(b'x\n')}]})
        # D02: the order of the pins does not matter
        pv2 = C.make_private(self.root, self.checks, [p2, p1])
        self.addCleanup(C.remove_private, pv2.dir)
        write(p1, b'x\n')
        pv3 = C.make_private(self.root, self.checks, [p2, p1])
        pv4 = C.make_private(self.root, self.checks, [p1, p2])
        self.assertEqual(pv3.digest, pv4.digest)
        C.remove_private(pv.dir)
        self.assertFalse(os.path.exists(pv.dir))

    def test_digest_inputs(self):
        """D03: a pin is not its name in the file; D04: an !ignored line is in the digest."""
        h = C.sha256(b'pin\n')
        a = C.make_private(self.root, write(os.path.join(self.t, 'c1'), ('ok true\npin c1 %s\n' % h).encode()))
        b = C.make_private(self.root, write(os.path.join(self.t, 'c2'), b'ok true\n'), [write(os.path.join(self.t, 'p', 'c1'), b'pin\n')])
        self.assertNotEqual(a.digest, b.digest)
        c = C.make_private(self.root, write(os.path.join(self.t, 'c3'), b'a true\n'))
        d = C.make_private(self.root, write(os.path.join(self.t, 'c4'), b'!ignored build/\na true\n'))
        self.assertNotEqual(c.digest, d.digest)

    def test_refusals_leave_nothing(self):
        d = os.path.join(self.t, 'dir')
        os.makedirs(d)
        cases = {
            'D05 pin missing': (self.checks, [os.path.join(self.t, 'nofile')]),
            'D06 duplicate pin name': (self.checks, [write(os.path.join(self.t, 'x', 't.sh'), b'1'), write(os.path.join(self.t, 'y', 't.sh'), b'2')]),
            'D07 pin is a directory': (self.checks, [d + '/']),
            'D07 pin is a directory by name': (self.checks, [d]),
            'bad pin name': (self.checks, [write(os.path.join(self.t, 'bad name'), b'1')]),
            'C01 checks missing': (os.path.join(self.t, 'nofile'), []),
            'C20 invalid checks': (write(os.path.join(self.t, 'dup'), b'a true\na true\n'), []),
        }
        for name, (checks, pins) in cases.items():
            with self.subTest(name), self.assertRaises(C.UsageError):
                C.make_private(self.root, checks, pins)
            self.assertEqual(os.listdir(self.root), [], name)

    def test_private_root(self):
        self.assertEqual(C.private_root('/x', {'CHECK_RECORD_TMP': '/y', 'TMPDIR': '/z'}), '/x')
        self.assertEqual(C.private_root(None, {'CHECK_RECORD_TMP': '/y', 'TMPDIR': '/z'}), '/y')
        self.assertEqual(C.private_root(None, {'TMPDIR': '/z'}), '/z')
        self.assertEqual(C.private_root(None, {}), '/tmp')   # hermetic: allow tmp (the spec's last default, compared as a string)
        ledger = os.path.join(self.t, 'L')
        repo = os.path.join(self.t, 'repo')
        os.makedirs(os.path.join(ledger, 'in'))
        os.makedirs(os.path.join(repo, 'sub'))
        os.symlink(os.path.join(ledger, 'in'), os.path.join(self.t, 'sneaky'))
        forbidden = (ledger, repo, None)
        for bad in (os.path.join(self.t, 'missing'), self.checks, ledger, os.path.join(ledger, 'in'), os.path.join(repo, 'sub'),
                    os.path.join(self.t, 'sneaky')):
            with self.subTest(bad=bad), self.assertRaises(C.UsageError):
                C.check_private_root(bad, forbidden)
        self.assertEqual(C.check_private_root(self.root, forbidden), os.path.realpath(self.root))
        os.makedirs(os.path.join(self.t, 'Lx'))
        C.check_private_root(os.path.join(self.t, 'Lx'), forbidden)   # a sibling whose name starts like the ledger's is not inside


# ======================================================================================================== records (spec 8)

class Records(unittest.TestCase):
    def setUp(self):
        self.key = C.Key('1' * 40, '2' * 40, C.checks_digest('3' * 64, []), 'none')
        self.subject = C.subject_object('4' * 40, ['2' * 40], 'sha1')
        self.checks = C.checks_object('3' * 64, [], ['build/'])
        self.runner = C.runner_object('host-1', 'default', DEFAULT_SHA, C.SHELLS[0], A, 'qargi-gate/0.3.13')
        self.pend = self.fill(C.pending_record(0, None, 'a' * 32, self.key, self.subject, self.checks, [('a', 'true'), ('b', 'x')],
                                               self.runner, STARTED), 0)
        self.psha = C.sha256(C.canonical(self.pend))

    def fill(self, obj, ls=1, tp='5' * 64):
        obj = dict(obj)
        obj.update(ledger_seq=ls, ledger_prev=None if ls == 0 else '6' * 64, tree_prev=tp)
        return obj

    def good(self):
        steps = [C.step_entry('a', 'true', 'pass', 0, 1), C.step_entry('b', 'x', 'fail', 2, 0, 'exit')]
        return {
            'pending': self.pend,
            'pass': self.fill(C.final_record(self.pend, self.psha, 'pass', [C.step_entry('a', 'true', 'pass', 0, 1),
                                                                           C.step_entry('b', 'x', 'pass', 0, 3)], ENDED,
                                             {'sha256': '7' * 64, 'bytes': 9},
                                             ignored=[{'path': 'build/z', 'type': 'file', 'sha256': '8' * 64},
                                                      {'path': 'build/a', 'type': 'symlink', 'sha256': '9' * 64}])),
            'fail': self.fill(C.final_record(self.pend, self.psha, 'fail', steps, ENDED, {'sha256': '7' * 64, 'bytes': 9},
                                             failed_step='b', reason='exit')),
            'aborted': self.fill(C.aborted_record(self.pend, self.psha, ENDED)),
            'interrupted': self.fill(C.interrupted_record(self.pend, self.psha, ENDED, host='host-2', tool='qargi-gate/0.3.14')),
        }

    def test_builders_are_valid(self):
        g = self.good()
        for name, obj in g.items():
            with self.subTest(name):
                self.assertEqual(C.record_problems(obj), [])
                self.assertEqual(set(obj), C.FIELDS)
        self.assertEqual(g['pass']['ignored'][0]['path'], 'build/a')    # sorted by path
        self.assertEqual(g['pass']['prev'], self.psha)
        self.assertEqual(g['pass']['seq'], 1)
        self.assertEqual(g['interrupted']['runner']['host'], 'host-2')
        self.assertEqual(g['interrupted']['run_id'], self.pend['run_id'])
        for name in ('pass', 'fail', 'aborted', 'interrupted'):
            self.assertEqual(C.chain_problems(g[name], self.pend), [], name)
        self.assertEqual(self.pend['steps'][0], {'name': 'a', 'command': 'true', 'result': 'not-run', 'exit': None, 'seconds': None,
                                                 'reason': None})

    def test_rules(self):
        """Every rule of spec 8 and the self-consistency the reference verifier requires: a record that breaks one is invalid."""
        def m(base, f):
            obj = json.loads(json.dumps(self.good()[base]))
            f(obj)
            return obj

        def setk(path, value):
            def f(o):
                cur = o
                for p in path[:-1]:
                    cur = cur[p]
                cur[path[-1]] = value
            return f
        cases = {
            'extra field': m('pass', lambda o: o.update(note='x')),
            'missing field': m('pass', lambda o: o.pop('log')),
            'schema': m('pass', setk(['schema'], 'check-record/2')),
            'env ..': m('pass', setk(['key', 'env'], '..')),
            'seq too high': m('pass', setk(['seq'], 10000)),
            'seq bool': m('pass', setk(['seq'], True)),
            'prev not hex': m('pass', setk(['prev'], 'x')),
            'ledger_seq 0 with prev (V28)': m('pass', setk(['ledger_seq'], 0)),
            'ledger_prev without seq': m('pending', setk(['ledger_prev'], '6' * 64)),
            'run_id': m('pass', setk(['run_id'], 'A' * 32)),
            'result': m('pass', setk(['result'], 'passed')),
            'subject format': m('pass', setk(['subject', 'object_format'], 'md5')),
            'subject parents': m('pass', setk(['subject', 'parents'], ['2' * 64])),
            'base not first parent': m('pass', setk(['subject', 'parents'], ['3' * 40])),
            'tree width': m('pass', setk(['key', 'tree'], '1' * 64)),
            'digest not of checks': m('pass', setk(['checks', 'file_sha256'], '0' * 64)),
            'pins unsorted': m('pass', setk(['checks', 'pins'], [{'name': 'b', 'sha256': '0' * 64}, {'name': 'a', 'sha256': '0' * 64}])),
            'ignored_paths bad': m('pass', setk(['checks', 'ignored_paths'], ['/abs'])),
            'env': m('pass', setk(['key', 'env'], 'a b')),
            'steps empty': m('pass', setk(['steps'], [])),
            'step name': m('pass', setk(['steps', 0, 'name'], 'a/b')),
            'step names repeat': m('pass', setk(['steps', 1, 'name'], 'a')),
            'pass step exit': m('pass', setk(['steps', 0, 'exit'], 1)),
            'pass step no seconds': m('pass', setk(['steps', 0, 'seconds'], None)),
            'pass step reason': m('pass', setk(['steps', 0, 'reason'], 'exit')),
            'pass with failed step (V17)': m('pass', lambda o: o['steps'][1].update(result='fail', exit=1, reason='exit')),
            'pass with reason': m('pass', setk(['reason'], 'exit')),
            'pass without log': m('pass', setk(['log'], None)),
            'pass without ended': m('pass', setk(['ended'], None)),
            'pass without tree_prev': m('pass', setk(['tree_prev'], None)),
            'pass ignored outside': m('pass', lambda o: o['ignored'].append({'path': 'src/x', 'type': 'file', 'sha256': '0' * 64})),
            'ignored unsorted': m('pass', lambda o: o['ignored'].reverse()),
            'ignored type': m('pass', setk(['ignored', 0, 'type'], 'dir')),
            'shell': m('pass', setk(['runner', 'shell'], 'bash -c')),
            'tool': m('pass', setk(['runner', 'tool'], 'qargi-gate')),
            'host': m('pass', setk(['runner', 'host'], 'a host')),
            'signer': m('pass', setk(['runner', 'signer'], '-x')),
            'sandbox id': m('pass', setk(['runner', 'sandbox', 'id'], '')),
            'started': m('pass', setk(['started'], '2026-02-30T00:00:00Z')),
            'ended form': m('pass', setk(['ended'], '2026-01-01 00:00:05')),
            'log form': m('pass', setk(['log', 'bytes'], -1)),
            'fail wrong failed_step': m('fail', setk(['failed_step'], 'a')),
            'fail reason differs': m('fail', setk(['reason'], 'left-processes')),
            'fail no failed step': m('fail', lambda o: o['steps'][1].update(result='pass', exit=0, reason=None)),
            'fail by exit 0': m('fail', setk(['steps', 1, 'exit'], 0)),
            'fail step not-run before': m('fail', lambda o: o['steps'][0].update(result='not-run', exit=None, seconds=None)),
            'fail without log': m('fail', setk(['log'], None)),
            'fail reason unknown': m('fail', lambda o: (o.update(reason='timeout'), o['steps'][1].update(reason='timeout'))),
            'interrupted with log': m('interrupted', setk(['log'], {'sha256': '0' * 64, 'bytes': 0})),
            'interrupted with failed_step': m('interrupted', setk(['failed_step'], 'a')),
            'aborted reason': m('aborted', setk(['reason'], 'interrupted')),
            'aborted step run': m('aborted', lambda o: o['steps'][0].update(result='pass', exit=0, seconds=1)),
            'aborted ignored': m('aborted', setk(['ignored'], [{'path': 'build/a', 'type': 'file', 'sha256': '0' * 64}])),
            'pending step run': m('pending', lambda o: o['steps'][0].update(result='pass', exit=0, seconds=1)),
            'pending not-run with exit': m('pending', setk(['steps', 0, 'exit'], 0)),
            'pending ended': m('pending', setk(['ended'], ENDED)),
            'pending seq 0 with prev': m('pending', setk(['prev'], '0' * 64)),
            'seq 0 not pending': m('pass', setk(['seq'], 0)),
        }
        for name, obj in cases.items():
            with self.subTest(name):
                self.assertNotEqual(C.record_problems(obj), [])
        p = self.good()['pass']
        self.assertIn('tree_prev names the record itself', C.record_problems(dict(p, tree_prev='f' * 64), 'f' * 64))
        self.assertEqual(C.record_problems([1]), ['a record is a JSON object'])

    def test_chain_rules(self):
        g = self.good()
        other = dict(self.pend, runner=dict(self.runner, sandbox={'id': 'none', 'sha256': NONE_SHA}))
        self.assertTrue(C.chain_problems(g['pass'], other))                      # V26
        self.assertTrue(C.chain_problems(g['pass'], dict(self.pend, run_id='b' * 32)))
        self.assertTrue(C.chain_problems(g['pass'], dict(self.pend, runner=dict(self.runner, signer=B))))
        self.assertTrue(C.chain_problems(g['pass'], g['aborted']))               # a pass follows a pending record
        self.assertTrue(C.chain_problems(dict(self.pend, seq=2), g['pass']))     # V25: a pending record follows an aborted one
        self.assertEqual(C.chain_problems(dict(self.pend, seq=2), g['aborted']), [])
        self.assertEqual(C.chain_problems(g['pass'], dict(self.pend, runner=dict(self.runner, host='h', tool='t/1'))), [])


# ======================================================================================================== trust set (spec 10.3)

class TrustSet(unittest.TestCase):
    def setUp(self):
        self.w = World(self, signers=(A, B))

    def test_parse(self):
        t = C.Trust(self.w.trust_files)
        self.addCleanup(t.close)
        self.assertEqual(t.envs, {'none', 'abc123def456'})
        self.assertEqual(t.profiles, {('none', NONE_SHA), ('default', DEFAULT_SHA)})
        t.require_env('none')
        t.require_profile('default', DEFAULT_SHA)
        t.require_signer(self.w.signer[A])
        with self.assertRaises(C.TrustError):
            t.require_env('0123456789ab')                                    # T03
        with self.assertRaises(C.TrustError):
            t.require_profile('default', '0' * 64)                           # T02
        only_a = C.Trust(dict(self.w.trust_files, allowed_signers=self.w.signer[A].signers_line().encode() + b'\n'))
        self.addCleanup(only_a.close)
        with self.assertRaises(C.TrustError):
            only_a.require_signer(self.w.signer[B])                         # S08
        self.assertTrue(issubclass(C.TrustError, C.UsageError))

    def test_invalid(self):
        f = self.w.trust_files
        line_a = self.w.signer[A].signers_line()
        bad = {
            'T04 envs missing': dict(f, envs=None),
            'T05 profiles missing': dict(f, sandbox_profiles=None),
            'signers missing': dict(f, allowed_signers=None),
            'T06 63 hex': dict(f, sandbox_profiles=b'default ' + b'a' * 63 + b'\n'),
            'T07 none wrong sha': dict(f, sandbox_profiles=b'none ' + DEFAULT_SHA.encode() + b'\n'),
            'repeated line': dict(f, envs=b'none\nnone\n'),
            'env form': dict(f, envs=b'no ne\n'),
            'env .': dict(f, envs=b'none\n.\n'),
            'env ..': dict(f, envs=b'none\n..\n'),
            'CR': dict(f, envs=b'none\r\n'),
            'non-ASCII': dict(f, envs='né\n'.encode()),
            'signer with a comment': dict(f, allowed_signers=(line_a + ' comment\n').encode()),
            'signer other namespace': dict(f, allowed_signers=line_a.replace('check-record/1', 'qargi-marshal').encode() + b'\n'),
            'signer not ed25519 blob': dict(f, allowed_signers=('%s namespaces="check-record/1" ssh-ed25519 AAAA\n' % A).encode()),
            'signer bad principal': dict(f, allowed_signers=line_a.replace(A, '-x').encode() + b'\n'),
            'no signer': dict(f, allowed_signers=b'# nobody\n'),
            'no env': dict(f, envs=b''),
            'only none': dict(f, sandbox_profiles=b'none ' + NONE_SHA.encode() + b'\n'),
            'profile id': dict(f, sandbox_profiles=b'a/b ' + DEFAULT_SHA.encode() + b'\n'),
        }
        for name, files in bad.items():
            with self.subTest(name), self.assertRaises(C.TrustError):
                C.Trust(files)
        t = C.Trust(dict(f, sandbox_profiles=b'# c\n\ndefault ' + DEFAULT_SHA.encode() + b'\ndefault ' + b'b' * 64 + b'\n'))
        self.assertEqual(len(t.profiles), 2)   # one id on several lines, one per machine layout

    def test_from_dir_and_rev(self):
        d = os.path.join(self.w.tmp, 'trust')
        for k, v in self.w.trust_files.items():
            write(os.path.join(d, k), v)
        with C.Trust.from_dir(d) as t:
            self.assertEqual(t.envs, {'none', 'abc123def456'})
        os.unlink(os.path.join(d, 'envs'))
        with self.assertRaises(C.TrustError):
            C.Trust.from_dir(d)
        os.makedirs(os.path.join(d, 'envs'))
        with self.assertRaises(C.TrustError):
            C.Trust.from_dir(d)
        self.assertEqual(self.w.trust(self.w.b0).envs, {'none', 'abc123def456'})
        with self.assertRaises(C.TrustError):
            self.w.git.trust(self.w.r0)                                          # no trust set
        with self.assertRaises(C.TrustError):
            self.w.git.trust('0' * 40)                                           # not a commit
        sym = self.w.commit(dict(self.w.b0_files, **{'.check-record/envs': ('120000', b'../tracked.txt')}), [self.w.b0], 'L')
        with self.assertRaises(C.TrustError):
            self.w.git.trust(sym)                                                # a link is refused
        self.assertEqual(C.trust_dir(None, {'CHECK_RECORD_TRUST': '/t'}), '/t')
        self.assertIsNone(C.trust_dir(None, {}))

    def test_signer(self):
        s = self.w.signer[A]
        self.assertEqual(s.principal, A)
        s.probe()
        self.assertEqual(C.key_path(None, {'CHECK_RECORD_KEY': '/k'}), '/k')
        self.assertEqual(C.key_path('/a', {'CHECK_RECORD_KEY': '/k'}), '/a')
        self.assertEqual(C.key_path(None, {}, default='/d'), '/d')
        with self.assertRaises(C.UsageError):
            C.key_path(None, {})
        with self.assertRaises(C.UsageError):                                    # S06
            C.Signer(os.path.join(self.w.tmp, 'nokey'))
        os.chmod(self.w.keyfile[A], 0o644)
        with self.assertRaises(C.UsageError):                                    # S07
            C.Signer(self.w.keyfile[A])
        os.chmod(self.w.keyfile[A], 0o600)
        link = os.path.join(self.w.tmp, 'keylink')
        os.symlink(self.w.keyfile[A], link)
        with self.assertRaises(C.UsageError):                                    # S09
            C.Signer(link)
        # S04 and V13: the namespace binds the signature to the record type
        data = b'{"a":1}'
        armored = s.sign(data).encode()
        with C.Trust(self.w.trust_files) as t:
            self.assertIsNone(t.verify_sig(A, armored, data))
            self.assertIsNotNone(t.verify_sig(A, armored, data + b' '))
            self.assertIsNotNone(t.verify_sig(B, armored, data))
            self.assertIsNotNone(t.verify_sig(A, MS.sign(data, self.w.keyfile[A], MS.NS).encode(), data))
            self.assertIsNotNone(t.verify_sig(A, armored + b'x', data))
            self.assertIsNotNone(t.verify_sig(A, b'x' * 2049, data))
        ok, _ = MS.verify(data, armored, os.path.join(self.w.tmp, 'nosigners'), A, MS.NS)
        self.assertFalse(ok)


SKFORGE = os.path.join(SUITE, 'skforge.py')
SK_TYPES = (('sk-ed25519', 'sk-ssh-ed25519@openssh.com'), ('sk-ecdsa', 'sk-ecdsa-sha2-nistp256@openssh.com'))
SK_APP = 'ssh:test-only'


def forge_pub(kind):
    """The conformance forger's test-only sk public key as a signers line takes it: TYPE-NAME BASE64."""
    return subprocess.run([sys.executable, '-I', SKFORGE, 'pub', kind, SK_APP], stdout=subprocess.PIPE, check=True, timeout=60).stdout.decode().strip()


def forge_sig(kind, ns, flags, data):
    """The armored SSH signature a security key of that kind makes over DATA when it reports FLAGS (made by the forger, not by the code under test)."""
    return subprocess.run([sys.executable, '-I', SKFORGE, 'sign', kind, SK_APP, ns, str(flags), '9'], input=data, stdout=subprocess.PIPE, check=True,
                          timeout=60).stdout


def write_sk_keyfile(directory, kind, publine, principal):
    """An OpenSSH private key file of an sk key, as ssh-keygen -t ed25519-sk writes one (the harness of the owner-signature tests makes it, no device can
    use it), and KEY.pub beside it: TYPE BASE64 PRINCIPAL."""
    import owner_sig_harness as H  # Only this fixture needs the harness's system key tool probe.
    os.makedirs(directory, exist_ok=True)
    path = H.sk_stub(directory, 'k', {'type': dict(SK_TYPES)[kind], 'public': publine, 'application': SK_APP})
    write(path + '.pub', ('%s %s\n' % (publine, principal)).encode())
    return path


class SecurityKeys(unittest.TestCase):
    """The gate's runner signs on every record, so its key is a software ssh-ed25519 key and nothing else: a trust set lists no security key (sk-ssh-ed25519 or
    sk-ecdsa-sha2-nistp256), the signing key is not one, and a signature that names one is never a good signature of a record, also when OpenSSH accepts it
    and a trust set (here a hand-made file the parser never saw) lists the key. The sk keys are the conformance suite's test-only ones."""

    def setUp(self):
        self.w = World(self, signers=(A,))
        self.sk = {k: forge_pub(k) for k, _ in SK_TYPES}

    def test_a_trust_set_lists_no_sk_signer(self):
        f = self.w.trust_files
        line_a = self.w.signer[A].signers_line()
        for kind, name in SK_TYPES:
            for options in ('', ',verify-required', ',no-touch-required', ',valid-before="20991231"'):
                bad = '%s namespaces="check-record/1"%s %s\n' % (B, options, self.sk[kind])
                for label, text in (('alone', bad), ('beside a good line', line_a + '\n' + bad), ('before a good line', bad + line_a + '\n'),
                                    ('with a comment', bad.rstrip('\n') + ' comment\n')):
                    with self.subTest(kind=kind, options=options, where=label), self.assertRaises(C.TrustError):
                        C.Trust(dict(f, allowed_signers=text.encode()))
        for other in ('ssh-rsa', 'ecdsa-sha2-nistp256', 'ssh-ed25519-cert-v01@openssh.com', 'sk-ssh-ed25519-cert-v01@openssh.com',
                      'webauthn-sk-ecdsa-sha2-nistp256@openssh.com'):
            with self.subTest(other=other), self.assertRaises(C.TrustError):
                C.Trust(dict(f, allowed_signers=('%s namespaces="check-record/1" %s AAAAAAAA\n' % (B, other)).encode()))
        self.assertEqual(C.Trust(f).signers[A], {line_a.split()[-1]})                      # the good set still loads

    def test_a_trust_set_on_disk_with_an_sk_signer_is_refused(self):
        d = os.path.join(self.w.tmp, 'trust-sk')
        for k, v in dict(self.w.trust_files, allowed_signers=('%s namespaces="check-record/1" %s\n' % (B, self.sk['sk-ed25519'])).encode()).items():
            write(os.path.join(d, k), v)
        with self.assertRaises(C.TrustError):
            C.Trust.from_dir(d)

    def test_the_signing_key_is_no_sk_key(self):
        for kind, name in SK_TYPES:
            path = write_sk_keyfile(os.path.join(self.w.tmp, 'sk', kind), kind, self.sk[kind], B)
            with self.subTest(kind), self.assertRaises(C.UsageError) as c:
                C.Signer(path)
            self.assertIn('ssh-ed25519 KEY PRINCIPAL', str(c.exception))

    def test_an_sk_private_key_under_a_pub_that_says_ed25519_never_signs(self):
        """The .pub is only what the file beside the key says: the key file itself is read for its type, and the key tool is not started for an sk key."""
        for kind, name in SK_TYPES:
            path = write_sk_keyfile(os.path.join(self.w.tmp, 'lie', kind), kind, self.sk[kind], A)
            shutil.copy(self.w.keyfile[A] + '.pub', path + '.pub')
            s = C.Signer(path)                                                            # the claim of the .pub is a good ed25519 public key
            with self.subTest(kind):
                with self.assertRaises(MS.SignError) as c:
                    s.sign(b'{"a":1}')
                self.assertIn(name, str(c.exception))
                with self.assertRaises(C.UsageError):
                    s.probe()

    def test_a_signature_of_a_security_key_is_no_signature_of_a_record(self):
        data = b'{"a":1}'
        t = C.Trust(self.w.trust_files)
        self.addCleanup(t.close)
        for kind, name in SK_TYPES:
            for flags in (0x01, 0x05):
                sig = forge_sig(kind, 'check-record/1', flags, data)
                self.assertIsNotNone(t.verify_sig(A, sig, data), (kind, flags))              # no listed key made it
        # a trust set that lists the sk key without the parser having seen it (the file read by the key tool is edited after the parse)
        path = t.signers_file()
        with open(path, 'ab') as f:
            for kind, name in SK_TYPES:
                f.write(('%s namespaces="check-record/1" %s\n' % (A, self.sk[kind])).encode())
        for kind, name in SK_TYPES:
            sig = forge_sig(kind, 'check-record/1', 0x05, data)
            ctl = os.path.join(self.w.tmp, 'ctl.sig')
            write(ctl, sig)
            r = subprocess.run(['ssh-keygen', '-Y', 'verify', '-n', 'check-record/1', '-I', A, '-f', path, '-s', ctl], input=data, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=tool_env(), timeout=60)
            self.assertEqual(r.returncode, 0, ('the control: OpenSSH accepts the forged signature', kind, r.stderr))
            why = t.verify_sig(A, sig, data)
            self.assertIsNotNone(why, kind)
            self.assertIn('not an ssh-ed25519 one (%s)' % name, why)
        self.assertIsNone(t.verify_sig(A, self.w.signer[A].sign(data).encode(), data))        # the software key of the same trust set still verifies

    def test_a_record_signed_by_a_security_key_is_invalid(self):
        w = self.w
        key, out = w.run('pass')
        name = '0001.pass.json'
        data = w.load(key, name)
        write(os.path.join(w.ledger[A].keydir(key), name + '.sig'), forge_sig('sk-ed25519', 'check-record/1', 0x05, data))
        w.both(key, 'invalid')                                                               # the library's verdict is the reference verifier's
        res = w.mine(key)
        self.assertTrue(any('signature' in line or 'principal' in line for line in res.lines()), res.lines())


class StoredObjects(unittest.TestCase):
    """GitRepo reads the objects as stored: a replace ref (of a commit, a tree or a blob) is never followed, whatever the caller's
    GIT_NO_REPLACE_OBJECTS says, and a graft file that is not empty is found and refused by ci."""

    def setUp(self):
        self.w = World(self)

    def test_a_replace_ref_is_not_followed(self):
        w = self.w
        stored = w.git.subject(w.s1)
        self.assertEqual(stored[1:], (w.tree_of(w.s1), [w.b0]))
        other = w.commit({'other.txt': b'other\n'}, [], 'X')                       # another tree, no parent
        git(w.repo, 'replace', w.s1, other)
        self.assertEqual(git(w.repo, 'rev-parse', w.s1 + '^{tree}'), w.tree_of(other))   # plain git follows it
        for caller in ({}, {'GIT_NO_REPLACE_OBJECTS': ''}, {'GIT_REPLACE_REF_BASE': 'refs/replace/'}):
            with self.subTest(caller=caller), mock.patch.dict(os.environ, caller):
                self.assertEqual(w.git.subject(w.s1), stored)
        # the trusted revision: its commit replaced by one without a trust set, then the envs blob replaced by other bytes
        envs = git(w.repo, 'rev-parse', w.b0 + ':.check-record/envs')
        git(w.repo, 'replace', w.b0, w.r0)
        git(w.repo, 'replace', envs, git(w.repo, 'hash-object', '-w', '--stdin', data=b'other\n'))
        self.assertEqual(w.trust(w.b0).envs, {'none', 'abc123def456'})
        self.assertIn('a.txt', w.git.tree_files(w.s1))

    def test_a_graft_file(self):
        w = self.w
        gf = os.path.join(w.repo, '.git', 'info', 'grafts')
        self.assertIsNone(w.git.graft_file())                                       # none there
        write(gf, b'')
        self.assertIsNone(w.git.graft_file())                                       # an empty one grafts nothing
        write(gf, ('%s %s\n' % (w.s1, w.b1)).encode())
        self.assertEqual(w.git.graft_file(), gf)
        with self.assertRaises(C.UsageError) as c:
            w.git.ci(w.s1, w.private.digest, 'none', w.b0)
        self.assertIn('graft file', str(c.exception))
        os.unlink(gf)
        os.makedirs(gf)
        self.assertEqual(w.git.graft_file(), gf)                                    # not a regular file: refused as well
        os.rmdir(gf)
        with mock.patch.dict(os.environ, {'GIT_GRAFT_FILE': os.path.join(w.tmp, 'g')}):
            write(os.path.join(w.tmp, 'g'), ('%s\n' % w.s1).encode())
            self.assertIsNone(w.git.graft_file())                                   # the caller's GIT_GRAFT_FILE never reaches git

    def test_gitlinks(self):
        w = self.w
        self.assertEqual(w.git.gitlinks(w.s1), [])
        sub = w.commit({}, [w.s1], 'G', tree=self._tree_with_links())
        self.assertEqual(w.git.gitlinks(sub), ['a/sub', 'z'])
        self.assertEqual(w.git.gitlinks(w.tree_of(sub)), ['a/sub', 'z'])           # a tree oid as well

    def _tree_with_links(self):
        w = self.w
        idx = os.path.join(w.tmp, 'links.idx')
        git(w.repo, 'read-tree', w.s1, GIT_INDEX_FILE=idx)
        for path in ('a/sub', 'z'):
            git(w.repo, 'update-index', '--add', '--cacheinfo', '160000,%s,%s' % (w.b0, path), GIT_INDEX_FILE=idx)
        return git(w.repo, 'write-tree', GIT_INDEX_FILE=idx)


# ======================================================================================================== the ledger (spec 9)

class KeyLock(unittest.TestCase):
    def test_directory_disappears_during_creation_or_before_append_open(self):
        with tempfile.TemporaryDirectory() as root:
            ledger = C.Ledger(root)
            keydir = os.path.join(ledger.base, 'entry')
            for take, path, operation in ((lambda: C.try_key_lock(keydir), os.path.join(keydir, 'lock'), 'makedirs'),
                                          (ledger.append_lock, os.path.join(ledger.base, 'append.lock'), 'makedirs'),
                                          (ledger.append_lock, os.path.join(ledger.base, 'append.lock'), 'open')):
                with self.subTest(path=path, operation=operation):
                    real = getattr(os, operation)

                    def disappear_once(*args, **kwargs):
                        if attempt.call_count == 1:
                            raise FileNotFoundError
                        return real(*args, **kwargs)

                    with mock.patch.object(C.os, operation, side_effect=disappear_once) as attempt:
                        fd = take()
                    try:
                        self.assertTrue(os.path.samefile(fd, path))
                    finally:
                        os.close(fd)

    def test_append_directory_disappearance_obeys_the_deadline(self):
        with tempfile.TemporaryDirectory() as root:
            for operation in ('makedirs', 'open'):
                with self.subTest(operation=operation), mock.patch.object(C.os, operation, side_effect=FileNotFoundError) as attempt:
                    with self.assertRaises(C.LockTimeout):
                        C.Ledger(root).append_lock(0)
                    self.assertEqual(attempt.call_count, 1)

    def test_directory_removed_before_open_is_recreated(self):
        with tempfile.TemporaryDirectory() as root:
            directory = os.path.join(root, 'entry')
            real_open = os.open

            def remove_once(path, flags, mode):
                if opened.call_count == 1:
                    os.rmdir(directory)
                return real_open(path, flags, mode)

            with mock.patch.object(C.os, 'open', side_effect=remove_once) as opened:
                fd = C.try_key_lock(directory)
            try:
                self.assertEqual(opened.call_count, 2)
                self.assertTrue(os.path.samefile(fd, os.path.join(directory, 'lock')))
                self.assertIsNone(C.try_key_lock(directory))
            finally:
                os.close(fd)

    def test_repeated_disappearance_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'lock')
            with mock.patch.object(C.os, 'open', side_effect=FileNotFoundError) as opened:
                with self.assertRaises(C.LedgerError) as error:
                    C.try_key_lock(directory)
            self.assertEqual(opened.call_count, C.LOCK_REOPENS)
            self.assertEqual(str(error.exception), 'could not acquire the lock %s after %d attempts (directory disappeared or lock file changed)'
                             % (path, C.LOCK_REOPENS))


class LedgerChain(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.L = self.w.ledger[A]

    def head(self):
        with open(os.path.join(self.L.base, 'HEAD')) as f:
            return f.read()

    def test_n01_fields_and_layout(self):
        """N01, K01, S03, S05, T10: the chain fields, the layout, HEAD, the signature beside each record; the verifier agrees."""
        key, out = self.w.run('pass')
        (r0, d0, s0), (r1, d1, s1) = out
        p, f = json.loads(d0), json.loads(d1)
        self.assertEqual(r0, os.path.join(key.tree, self.w.b0, key.digest, 'none', '0000.pending.json'))
        self.assertEqual((p['ledger_seq'], p['ledger_prev'], p['tree_prev'], p['seq'], p['prev']), (0, None, None, 0, None))
        self.assertEqual((f['ledger_seq'], f['ledger_prev'], f['tree_prev'], f['seq'], f['prev']), (1, s0, s0, 1, s0))
        self.assertEqual(f['run_id'], p['run_id'])
        self.assertEqual(p['runner']['sandbox'], {'id': 'default', 'sha256': DEFAULT_SHA})
        self.assertEqual(f['runner']['signer'], A)
        self.assertEqual(self.head(), '1 %s %s\n' % (s1, r1))
        kd = self.L.keydir(key)
        self.assertEqual(sorted(os.listdir(kd)), ['0000.log', '0000.pending.json', '0000.pending.json.sig', '0001.pass.json',
                                                  '0001.pass.json.sig', 'lock'])
        self.assertTrue(C.is_canonical(d0) and C.is_canonical(d1))
        self.assertFalse(d1.endswith(b'\n'))
        self.assertTrue(f['steps'][0]['result'] == 'pass' and f['log']['sha256'] == C.sha256(b'log of the run\n'))   # S13
        self.w.both(key, 'pass')
        self.assertEqual(self.w.audits(), ([], 2))

    def test_n02_across_keys_and_known(self):
        """N02: the ledger chain and the tree chain run across keys; O03: a record of the fetched mirror is known."""
        k1, out1 = self.w.run('pass')
        k2, out2 = self.w.run('pass', commit=self.w.s2)
        self.assertEqual(k1.tree, k2.tree)
        self.assertNotEqual(k1, k2)
        p2 = json.loads(out2[0][1])
        self.assertEqual((p2['ledger_seq'], p2['ledger_prev'], p2['tree_prev']), (2, out1[1][2], out1[1][2]))
        self.w.both(k2, 'pass')
        self.assertEqual(self.w.audits(), ([], 4))
        # B's ledger knows nothing of the tree, but its last fetch held A's records
        kb, outb = self.w.run('pass', principal=B, known=[d for _, d, _ in out1 + out2])
        pb = json.loads(outb[0][1])
        self.assertEqual((pb['ledger_seq'], pb['ledger_prev'], pb['tree_prev']), (0, None, out2[1][2]))

    def test_aborted_then_pass(self):
        """N04, N05, V22, V23: an aborted record ends a chain with no verdict; a later pending record follows it."""
        key, out = self.w.run('aborted')
        ab = json.loads(out[1][1])
        self.assertEqual((ab['result'], ab['reason'], ab['failed_step'], ab['log']), ('aborted', 'infrastructure', None, None))
        self.assertTrue(all(s['result'] == 'not-run' for s in ab['steps']))
        self.w.both(key, 'none')
        key2, out2 = self.w.run('pass', seq=2, prev=out[1][2])
        self.assertEqual(key2, key)
        self.assertEqual(json.loads(out2[0][1])['ledger_seq'], 2)
        self.w.both(key, 'pass')
        self.assertEqual(self.w.audits(), ([], 4))

    def test_interrupted(self):
        """L05, 6.8: a dead pending record is a fail; the interrupted fail chained to it is a fail too."""
        key, out = self.w.run('pending')
        self.w.both(key, 'fail', lock='free')
        lk = C.try_key_lock(self.L.keydir(key))
        try:
            self.w.both(key, 'busy')                       # the key lock is held: a live run
            self.assertIsNone(C.try_key_lock(self.L.keydir(key)))
        finally:
            os.close(lk)
        pend = json.loads(out[0][1])
        rec = C.interrupted_record(pend, out[0][2], ENDED, host='test-host-2')
        self.L.append(key, rec, self.w.signer[A])
        self.w.both(key, 'fail')
        self.assertEqual(json.loads(self.w.load(key, '0001.fail.json'))['reason'], 'interrupted')

    def test_never_overwrite(self):
        key, out = self.w.run('pass')
        pend = json.loads(out[0][1])
        rec = C.final_record(pend, out[0][2], 'fail', [C.step_entry('a', 'true', 'fail', 1, 1, 'exit')], ENDED,
                             {'sha256': '0' * 64, 'bytes': 0}, failed_step='a', reason='exit')
        before = self.w.load(key, '0001.pass.json')
        with self.assertRaises(C.LedgerError):
            self.L.append(key, rec, self.w.signer[A])      # 0001.fail.json is free, but the pass holds seq 1
        rec2 = json.loads(out[1][1])
        with self.assertRaises(C.LedgerError):
            self.L.append(key, rec2, self.w.signer[A])     # 0001.pass.json exists
        self.assertEqual(self.w.load(key, '0001.pass.json'), before)
        self.assertEqual(self.w.audits(), ([], 2))

    def test_refuses_an_invalid_record(self):
        key, out = self.w.run('pending')
        pend = json.loads(out[0][1])
        bad = C.final_record(pend, out[0][2], 'pass', [C.step_entry('a', 'true', 'pass', 1, 1)], ENDED, {'sha256': '0' * 64, 'bytes': 0})
        with self.assertRaises(ValueError):
            self.L.append(key, bad, self.w.signer[A])
        wrong_prev = C.final_record(pend, '0' * 64, 'pass', [C.step_entry('a', 'true', 'pass', 0, 1)], ENDED, {'sha256': '0' * 64, 'bytes': 0})
        with self.assertRaises(ValueError):
            self.L.append(key, wrong_prev, self.w.signer[A])
        with self.assertRaises(ValueError):
            self.L.append(key, pend, self.w.signer[B])     # runner.signer is not the key's principal
        with self.assertRaises(ValueError):
            self.L.append(self.w.key(self.w.s2), pend, self.w.signer[A])
        self.assertEqual(sorted(n for n in os.listdir(self.L.keydir(key)) if not n.startswith('lock')),
                         ['0000.pending.json', '0000.pending.json.sig'])

    def test_lone_sig_is_replaced(self):
        """A write interrupted after its .sig: the .sig alone is ignored by readers, and the next write of that name replaces it."""
        key, out = self.w.run('pending')
        write(os.path.join(self.L.keydir(key), '0001.pass.json.sig'), b'stale\n')
        self.w.both(key, 'fail', lock='free')     # the lone .sig is no unexpected name
        pend = json.loads(out[0][1])
        write(self.L.log_path(key, 0), b'x')
        self.L.append(key, C.final_record(pend, out[0][2], 'pass', [C.step_entry('a', 'true', 'pass', 0, 1)], ENDED,
                                          {'sha256': C.sha256(b'x'), 'bytes': 1}), self.w.signer[A])
        self.w.both(key, 'pass')

    def test_n07_head_repair(self):
        key, out = self.w.run('pass')
        write(os.path.join(self.L.base, 'HEAD'), ('0 %s %s\n' % (out[0][2], out[0][0])).encode())
        self.assertTrue(self.w.audits()[0])
        k2, out2 = self.w.run('pass', commit=self.w.s2)
        self.assertEqual(json.loads(out2[0][1])['ledger_seq'], 2)
        self.assertEqual(self.head(), '3 %s %s\n' % (out2[1][2], out2[1][0]))
        self.assertEqual(self.w.audits(), ([], 4))

    def test_n08_tampered_head(self):
        key, out = self.w.run('pass')
        for head in ('1 %s %s\n' % ('0' * 64, out[1][0]), '2 %s %s\n' % (out[1][2], out[1][0]), 'garbage\n',
                     '1 %s ../../x\n' % out[1][2]):
            write(os.path.join(self.L.base, 'HEAD'), head.encode())
            with self.subTest(head=head), self.assertRaises(C.LedgerError):
                self.w.run('pending', commit=self.w.s2)
            self.assertFalse(os.path.exists(self.L.keydir(self.w.key(self.w.s2)) + '/0000.pending.json'))
        os.unlink(os.path.join(self.L.base, 'HEAD'))
        with self.assertRaises(C.LedgerError):              # absent while records exist
            self.w.run('pending', commit=self.w.s2)

    def test_record_above_head_is_refused(self):
        key, out = self.w.run('pass')
        k2, out2 = self.w.run('pass', commit=self.w.s2)
        write(os.path.join(self.L.base, 'HEAD'), ('1 %s %s\n' % (out[1][2], out[1][0])).encode())
        with self.assertRaises(C.LedgerError):              # two records above HEAD: not the one repair
            self.w.run('pending', private=self.w.checks(b'b true\n'))

    def test_a_lock_unlinked_before_its_flock_is_taken_again(self):
        """N6: lead state import may unlink a ledger directory's locks (it holds them, a gate run does not yet); a taker that opened the lock
        before the unlink and took its flock after holds a file no path names: it sees that (device and inode) and opens the path again, so the
        descriptor it returns is the lock file the path names."""
        real = C.fcntl.flock
        for take, path in ((lambda: C.try_key_lock(self.L.keydir(self.w.key())), os.path.join(self.L.keydir(self.w.key()), 'lock')),
                           (lambda: self.L.append_lock(5), os.path.join(self.L.base, 'append.lock'))):
            with self.subTest(path=os.path.basename(path)):
                calls = []

                def flock(fd, op, path=path, calls=calls):
                    calls.append(fd)
                    if len(calls) == 1:                 # between the open and the flock: the import unlinks the lock it held
                        os.unlink(path)
                    return real(fd, op)
                with mock.patch.object(C.fcntl, 'flock', flock):
                    fd = take()
                try:
                    self.assertEqual(len(calls), 2, 'the lock was taken again once')
                    st, have = os.stat(path), os.fstat(fd)
                    self.assertEqual((st.st_dev, st.st_ino), (have.st_dev, have.st_ino), 'the descriptor is the file the path names')
                    if path.endswith('/lock'):
                        self.assertIsNone(C.try_key_lock(os.path.dirname(path)), 'and it is held')
                finally:
                    os.close(fd)

    def test_append_lock_bounded(self):
        """9.2: the wait is bounded (60 s at most); N09: a run waits for a held lock and goes on once it is free."""
        fd = self.L.append_lock()
        try:
            with self.assertRaises(C.LockTimeout):
                self.L.append_lock(0.3)
            with mock.patch.object(C, 'MAX_LOCK_WAIT', 0.3), self.assertRaises(C.LockTimeout):
                self.L.append_lock(10 ** 9)                  # never longer than the bound
            self.assertTrue(issubclass(C.LockTimeout, C.LedgerError))
        finally:
            os.close(fd)
        fd = self.L.append_lock()
        pending = os.path.join(self.L.keydir(self.w.key()), '0000.pending.json')
        seen = []

        def release():
            seen.append(os.path.exists(pending))   # no record while the lock is held
            os.close(fd)
        timer = threading.Timer(1.0, release)
        timer.start()
        try:
            self.w.run('pass')
        finally:
            timer.join()
        self.assertEqual(seen, [False])
        self.assertEqual(self.w.audits(), ([], 2))

    def test_n03_concurrent_keys(self):
        """N03: two runs on different keys at once still make one chain, with no gap and no fork."""
        errors = []

        def go(commit):
            try:
                self.w.run('pass', commit=commit)
            except Exception as e:   # noqa: BLE001
                errors.append(e)
        ts = [threading.Thread(target=go, args=(c,)) for c in (self.w.s1, self.w.s2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.w.audits(), ([], 4))
        recs = sorted((json.loads(d) for d in self.L.tree_records(self.w.tree_of(self.w.s1))), key=lambda o: o['ledger_seq'])
        self.assertEqual([r['ledger_seq'] for r in recs], [0, 1, 2, 3])
        shas = [C.sha256(C.canonical(r)) for r in recs]
        self.assertEqual([r['tree_prev'] for r in recs], [None] + shas[:-1])
        self.assertEqual([r['ledger_prev'] for r in recs], [None] + shas[:-1])

    def test_tree_tips(self):
        def rec(name, tp, started, tree='1' * 40):
            return canon({'name': name, 'tree_prev': tp, 'started': started, 'key': {'tree': tree}})
        r0 = rec('r0', None, '2026-01-01T00:00:00Z')
        s0 = C.sha256(r0)
        a = rec('a', s0, '2026-01-01T00:00:02Z')
        b = rec('b', s0, '2026-01-01T00:00:01Z')
        self.assertEqual(set(C.tree_tips([r0, a, b])), {C.sha256(a), C.sha256(b)})       # a fork: two tips
        self.assertEqual(C.latest_known('1' * 40, [r0, a, b]), C.sha256(a))              # the greatest started
        c = rec('c', s0, '2026-01-01T00:00:02Z')
        self.assertEqual(C.latest_known('1' * 40, [r0, a, c, a]), max(C.sha256(a), C.sha256(c)))   # equal: the greatest sha256
        self.assertIsNone(C.latest_known('1' * 40, []))
        self.assertIsNone(C.latest_known('2' * 40, [r0, a]))                             # another tree
        self.assertEqual(C.latest_known('1' * 40, [r0, b'not json', rec('x', 'bad', STARTED)]), s0)

    def test_lock_held_creates_nothing(self):
        d = os.path.join(self.w.tmp, 'nokey')
        self.assertFalse(C.lock_held(d))
        self.assertFalse(os.path.exists(d))
        key, _ = self.w.run('pass')
        self.assertFalse(C.lock_held(self.L.keydir(key)))


# ======================================================================================================== verdicts (spec 11.1, 11.2)

class Verdicts(unittest.TestCase):
    """Group V: the library's verdict is the reference verifier's, on records it wrote and on records built here by hand."""

    def setUp(self):
        self.w = World(self, signers=(A,))
        self.L = self.w.ledger[A]

    def passed(self):
        key, out = self.w.run('pass')
        return key, json.loads(out[0][1]), out[0][2], json.loads(out[1][1])

    def failed(self):
        key, out = self.w.run('fail')
        return key, json.loads(out[0][1]), out[0][2], json.loads(out[1][1])

    def test_v01_v03_basic(self):
        self.w.both(self.w.key(), 'none')                    # V03
        key, *_ = self.passed()
        self.w.both(key, 'pass')                             # V01
        k2, out = self.w.run('fail', commit=self.w.s2)
        self.w.both(k2, 'fail')                              # V02
        f = json.loads(out[1][1])
        self.assertEqual((f['failed_step'], f['reason'], f['steps'][0]['reason']), ('a', 'exit', 'exit'))
        res = self.w.mine(key)
        self.assertEqual(res.lines()[-1], 'verdict pass')
        self.assertEqual(res.last.name, '0001.pass.json')

    def test_tampering(self):
        cases = []

        def case(name, expect, change):
            cases.append((name, expect, change))
        case('V04 tampered without re-signing', 'invalid', lambda k, p, ps, f: write(
            os.path.join(self.L.keydir(k), '0001.pass.json'), canon(dict(f, ended='2026-01-01T00:00:06Z'))))
        case('V05 missing signature', 'invalid', lambda k, p, ps, f: os.unlink(os.path.join(self.L.keydir(k), '0001.pass.json.sig')))
        case('V06 wrong signer', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', f, signer=B))
        case('V07 non-canonical', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', raw=json.dumps(f).encode()))
        case('V08 extra field', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, note='x')))
        case('V09 missing pending', 'invalid', lambda k, p, ps, f: [os.unlink(os.path.join(self.L.keydir(k), n))
                                                                    for n in ('0000.pending.json', '0000.pending.json.sig')])
        case('V10 broken chain', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, prev='0' * 64)))
        case('V13 marshal signature', 'invalid', lambda k, p, ps, f: write(
            os.path.join(self.L.keydir(k), '0001.pass.json.sig'), self.w.sign(A, self.w.load(k, '0001.pass.json'), 'qargi-marshal')))
        case('V14 unknown file', 'invalid', lambda k, p, ps, f: write(os.path.join(self.L.keydir(k), 'notes.txt'), b'x'))
        case('V15 ignored names', 'pass', lambda k, p, ps, f: (write(os.path.join(self.L.keydir(k), '.tmp.x'), b'x'),
                                                               os.unlink(self.L.log_path(k, 0))))
        case('V15b changed log', 'invalid', lambda k, p, ps, f: write(self.L.log_path(k, 0), b'log of the run\n!'))
        case('V17 inconsistent pass', 'invalid', lambda k, p, ps, f: self.w.put(
            k, '0001.pass.json', dict(f, steps=[dict(f['steps'][0], result='fail', exit=1, reason='exit')])))
        case('V18 oversize', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, runner=dict(
            f['runner'], host='h' * (C.MAX_RECORD + 1)))))
        case('V21 fork without a fail', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.aborted.json', dict(
            f, result='aborted', reason='infrastructure', log=None, steps=p['steps'])))
        case('V24 aborted without pending', 'invalid', lambda k, p, ps, f: (
            [os.unlink(os.path.join(self.L.keydir(k), n)) for n in os.listdir(self.L.keydir(k)) if n.endswith(('.json', '.sig'))],
            self.w.put(k, '0000.aborted.json', dict(f, seq=0, prev=None, result='aborted', reason='infrastructure', log=None,
                                                    steps=p['steps']))))
        case('V25 record after a pass', 'invalid', lambda k, p, ps, f: self.w.put(k, '0002.pending.json', dict(
            p, seq=2, prev=C.sha256(self.w.load(k, '0001.pass.json')))))
        case('V26 sandbox differs from pending', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(
            f, runner=dict(f['runner'], sandbox={'id': 'none', 'sha256': NONE_SHA}))))
        case('V27 sandbox not listed', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, runner=dict(p['runner'], sandbox={'id': 'other', 'sha256': '0' * 64}))),
            self.w.put(k, '0001.pass.json', dict(f, prev=C.sha256(self.w.load(k, '0000.pending.json')),
                                                 runner=dict(f['runner'], sandbox={'id': 'other', 'sha256': '0' * 64})))))
        case('V28 ledger fields', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, ledger_seq=0)))
        case('repeated seq', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.aborted.json', dict(
            f, result='aborted', reason='infrastructure', log=None, steps=p['steps'], ended='2026-01-01T00:00:09Z'), sig=False))
        case('record is a directory', 'invalid', lambda k, p, ps, f: os.makedirs(os.path.join(self.L.keydir(k), '0002.pass.json')))
        case('record is a symlink', 'invalid', lambda k, p, ps, f: (
            os.rename(os.path.join(self.L.keydir(k), '0001.pass.json'), os.path.join(self.L.keydir(k), '.real')),
            os.symlink('.real', os.path.join(self.L.keydir(k), '0001.pass.json'))))
        case('lone signature', 'pass', lambda k, p, ps, f: write(os.path.join(self.L.keydir(k), '0005.fail.json.sig'), b'x'))
        case('shell string', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, runner=dict(p['runner'], shell='bash -c'))),
            self.w.put(k, '0001.pass.json', dict(f, prev=C.sha256(self.w.load(k, '0000.pending.json')),
                                                 runner=dict(f['runner'], shell='bash -c')))))
        case('digest not of its checks', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(
            f, checks=dict(f['checks'], file_sha256='0' * 64))))
        case('subject parents differ (item 9)', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, subject=dict(p['subject'], parents=[self.w.b0, self.w.b1]))),
            self.w.put(k, '0001.pass.json', dict(f, prev=C.sha256(self.w.load(k, '0000.pending.json')),
                                                 subject=dict(f['subject'], parents=[self.w.b0, self.w.b1])))))
        case('subject missing, objects required', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, subject=dict(p['subject'], commit='e' * 40))),
            self.w.put(k, '0001.pass.json', dict(f, prev=C.sha256(self.w.load(k, '0000.pending.json')),
                                                 subject=dict(f['subject'], commit='e' * 40)))))
        for name, expect, change in cases:
            with self.subTest(name):
                C.remove_private(self.L.root)
                key, p, ps, f = self.passed()
                change(key, p, ps, f)
                self.w.both(key, expect)

    def test_v16_subject_with_another_tree(self):
        """V16: a re-signed pass whose subject commit has another tree."""
        key, p, ps, f = self.passed()
        other = self.w.commit(dict(self.w.b0_files, **{'c.txt': b'c\n'}), [self.w.b0], 'other')
        p2 = dict(p, subject=dict(p['subject'], commit=other))
        s = self.w.put(key, '0000.pending.json', p2)
        self.w.put(key, '0001.pass.json', dict(f, prev=s, subject=dict(f['subject'], commit=other)))
        self.w.both(key, 'invalid')

    def test_v12_fail_outranks(self):
        """V12, V12b: a valid fail decides, whatever else the key directory holds, a pass and an unexpected name included."""
        key, p, ps, f = self.passed()
        fail = dict(f, result='fail', failed_step='a', reason='exit', steps=[dict(f['steps'][0], result='fail', exit=1, reason='exit')])
        self.w.put(key, '0001.fail.json', fail)
        self.w.both(key, 'fail')
        write(os.path.join(self.L.keydir(key), 'notes.txt'), b'x')
        self.w.both(key, 'fail')

    def test_v11_wrong_key_directory(self):
        key, *_ = self.passed()
        k2 = self.w.key(self.w.s2)
        os.makedirs(os.path.dirname(self.L.keydir(k2)), exist_ok=True)
        os.rename(self.L.keydir(key), self.L.keydir(k2))
        self.w.both(k2, 'invalid')

    def test_v20_v29(self):
        key, *_ = self.passed()
        other = self.w.checks(b'a true\nb true\n')
        self.w.both(self.w.key(private=other), 'none')        # V20: another digest is another key
        k29 = C.Key(key.tree, key.base, key.digest, 'f' * 12)
        with self.assertRaises(C.TrustError):                 # V29: an env the trust set does not list
            self.w.mine(k29)

    def test_item10_checks_given(self):
        key, *_ = self.passed()
        with self.w.trust() as t:
            ok = C.verify_key(self.L, key, t, checks=self.w.private)
            self.assertEqual(ok.verdict, 'pass')
            other = self.w.checks(b'a  true\n'.replace(b'  ', b' '))   # same bytes, so the same digest and steps
            self.assertEqual(C.verify_key(self.L, key, t, checks=other).verdict, 'pass')
            bad = (self.w.private.file_sha256, [], [('a', 'false')], [])
            self.assertEqual(C.verify_key(self.L, key, t, checks=bad).verdict, 'invalid')

    def test_sha256_repository(self):
        """K08: a sha256 repository: oids of 64 hex; the verifier agrees."""
        w = World(self, fmt='sha256')
        key, out = w.run('pass')
        self.assertEqual(len(key.tree), 64)
        self.assertEqual(json.loads(out[1][1])['subject']['object_format'], 'sha256')
        w.both(key, 'pass')

    def test_root_commit(self):
        """K05: a root commit; the trust set comes from an override (here: B0's)."""
        root = self.w.commit(self.w.b0_files, [], 'root')
        key, out = self.w.run('pass', commit=root)
        self.assertIsNone(key.base)
        self.assertIn('/root/', out[0][0].replace(os.sep, '/'))
        self.w.both(key, 'pass')

    def test_any_digest(self):
        """11.3: a fail under any checks digest of (tree, base, env) refuses; then invalid; then busy; per env."""
        with self.w.trust() as t:
            self.assertEqual(C.any_digest(self.L, self.w.tree_of(self.w.s1), self.w.b0, 'none', t), (None, None))
            kp, _ = self.w.run('pass')
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), (None, None))
            pv2 = self.w.checks(b'b true\n')
            kb, _ = self.w.run('pending', private=pv2)
            lk = C.try_key_lock(self.L.keydir(kb))
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), ('busy', pv2.digest))
            os.close(lk)
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), ('fail', pv2.digest))   # a dead run
            pv3 = self.w.checks(b'c true\n')
            k3, _ = self.w.run('pass', private=pv3)
            write(os.path.join(self.L.keydir(k3), 'junk'), b'x')
            pv4 = self.w.checks(b'd true\n')
            k4, _ = self.w.run('fail', private=pv4, env='abc123def456')
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'abc123def456', t), ('fail', pv4.digest))
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t)[0], 'fail')
            C.remove_private(self.L.keydir(kb))
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), ('invalid', pv3.digest))
            self.assertEqual(C.any_digest(self.L, kp.tree, self.w.b1, 'none', t), (None, None))


# ======================================================================================================== audit (spec 11.5)

class Audit(unittest.TestCase):
    def test_audit(self):
        w = World(self)
        L = w.ledger[A]
        self.assertEqual(C.audit(os.path.join(w.tmp, 'nothing')), ([], 0))
        k1, out1 = w.run('pass')
        k2, out2 = w.run('pass', commit=w.s2)
        self.assertEqual(w.audits(), ([], 4))
        # N06: a deleted pair is visible; the key then holds a dead pending record
        for n in ('0001.pass.json', '0001.pass.json.sig'):
            os.unlink(os.path.join(L.keydir(k1), n))
        broken, n = w.audits()
        self.assertTrue(any('ledger_prev names no record' in b for b in broken), broken)
        self.assertTrue(any('no record has ledger_seq 1' in b for b in broken), broken)
        w.both(k1, 'fail')

    def test_head_and_duplicates(self):
        w = World(self)
        L = w.ledger[A]
        k1, out1 = w.run('pass')
        write(os.path.join(L.base, 'HEAD'), ('1 %s %s\n' % ('0' * 64, out1[1][0])).encode())
        self.assertTrue(w.audits()[0])
        os.unlink(os.path.join(L.base, 'HEAD'))
        self.assertTrue(any('HEAD is absent' in b for b in w.audits()[0]))
        write(os.path.join(L.base, 'HEAD'), ('1 %s %s\n' % (out1[1][2], out1[1][0])).encode())
        self.assertEqual(w.audits(), ([], 2))
        dup = json.loads(out1[1][1])
        write(os.path.join(L.keydir(w.key(w.s2)), '0000.pending.json'), canon(dict(dup, seq=0)))
        self.assertTrue(any('ledger_seq 1 is held by' in b for b in w.audits()[0]))


# ======================================================================================================== mirror and CI (spec 11.4)

class CiAcceptance(unittest.TestCase):
    def setUp(self):
        self.w = World(self, signers=(A, B))
        self.tree = self.w.tree_of(self.w.s1)

    def files(self, principal, key):
        return self.w.mirror_files(principal, key)

    def test_o08_accepts_a_sandboxed_pass(self):
        key, _ = self.w.run('pass')
        self.w.push(self.tree, self.files(A, key))
        res = self.w.ci_both(self.w.s1, key.digest, accepted=True, verdict='pass')
        self.assertEqual(res.reasons, [])
        self.w.ci_both(self.w.s1, key.digest, accepted=False, target=self.w.b1)      # item 2: another target
        self.w.ci_both(self.w.s1, key.digest, env='abc123def456', accepted=False, verdict='none')

    def test_no_ref_and_no_trust(self):
        key = self.w.key()
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='none')        # item 4: no record ref
        c = self.w.commit(dict(self.w.b0_files, **{'z': b'z\n'}), [self.w.r0], 'on R0')
        self.w.ci_both(c, key.digest, accepted=False, verdict='none')                # item 1: no trust set at R0 (Y01)
        root = self.w.commit(self.w.b0_files, [], 'root')
        self.w.ci_both(root, key.digest, accepted=False, verdict='none', target=self.w.b0,
                       says=["item 2: the commit's first parent None is not the target"])
        for none in (None, ''):
            with self.assertRaisesRegex(C.UsageError, 'needs the target'):
                self.w.git.ci(self.w.s1, key.digest, 'none', none)
        with self.assertRaises(C.UsageError):
            C.ci_accept(self.tree, [self.w.b0], self.w.b0, None, key.digest, 'none', None, None, None, broken=None, merges=[])

    def test_the_steps_of_the_checks_file(self):
        """O32: the digest covers the bytes of the file; what steps a record names is compared with the file when CI has it."""
        true = self.w.checks(b'a true\nb true\n')
        for steps, ignored in (([('a', 'true'), ('b', 'true')], []), ([('a', 'true'), ('b', 'echo')], []), ([('a', 'true')], []),
                               ([('a', 'true'), ('c', 'true')], []), ([('a', 'true'), ('b', 'true')], ['build/'])):
            with self.subTest(steps=steps, ignored=ignored):
                w = World(self)
                false = w.checks(b'a true\nb true\n')
                false.checks = false.checks._replace(steps=steps, ignored=ignored)
                key, _ = w.run('pass', private=false)
                w.push(w.tree_of(w.s1), w.mirror_files(A, key))
                w.ci_both(w.s1, key.digest, accepted=True, verdict='pass')
                same = (steps, ignored) == (true.checks.steps, true.checks.ignored)
                w.ci_both(w.s1, key.digest, accepted=same, verdict='pass' if same else 'invalid', checks=true)

    def test_a_merge_in_the_record_ref(self):
        """O33: under a merge whose first parent is another history, a late root is the first one."""
        ka, _ = self.w.run('fail')
        old = self.w.push(self.tree, self.files(A, ka))
        kb, _ = self.w.run('pass', private=self.w.checks(b'b true\n'), principal=B)
        new = self.w.commit(self.files(B, kb), [], 'another history')
        for parents, word, says in (([old], 'invalid', 'item 4'), ([new, old], 'pass', 'more than one parent')):
            tip = self.w.commit(self.files(B, kb), parents, 'the tip')
            git(self.w.repo, 'update-ref', 'refs/check-record/1/%s' % self.tree, tip)
            self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict=word, says=[says])
        self.assertEqual(self.w.git.record_merges(tip), [tip])

    def test_a_commit_that_breaks_its_own_trust_set(self):
        """O34; a commit with another valid set, or with no entry at all, is judged as before."""
        for name, change, says in (('a file that does not parse', {'.check-record/envs': b'none\nnone\n'}, 'no valid trust set'),
                                   ('a file missing', {'.check-record/envs': None}, 'no valid trust set'),
                                   ('a link', {'.check-record/envs': ('120000', b'../a.txt')}, 'no valid trust set'),
                                   ('only another entry', {'.check-record/' + n: None for n in C.TRUST_FILES} | {'.check-record/x': b'x'}, 'no valid trust set'),
                                   ('another valid set', {'.check-record/envs': b'none\n'}, None),
                                   ('no entry', {'.check-record/' + n: None for n in C.TRUST_FILES}, None)):
            with self.subTest(name):
                files = {k: v for k, v in dict(self.w.b0_files, **change).items() if v is not None}
                c = self.w.commit(files, [self.w.b0], name)
                key, _ = self.w.run('pass', commit=c)
                self.w.push(self.w.tree_of(c), self.files(A, key))
                self.w.ci_both(c, key.digest, accepted=says is None, verdict='pass', says=[says] if says else [])

    def test_o10_never_none(self):
        key, _ = self.w.run('pass', sandbox=('none', NONE_SHA))
        self.w.push(self.tree, self.files(A, key))
        res = self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass')
        self.assertTrue(any(r.startswith('item 5') for r in res.reasons))
        kb, _ = self.w.run('pass', principal=B, sandbox=('none', NONE_SHA),
                           known=list(C.Mirror(self.files(A, key)).records.values()))
        self.w.push(self.tree, dict(self.files(A, key), **self.files(B, kb)))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass')         # no principal qualifies

    def test_o09_other_signer_fail(self):
        key, outa = self.w.run('pass')
        kb, _ = self.w.run('fail', principal=B, known=[d for _, d, _ in outa])
        self.w.push(self.tree, dict(self.files(A, key), **self.files(B, kb)))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='fail')

    def test_o11_principal_directory(self):
        key, _ = self.w.run('pass')
        moved = {p.replace('/%s/' % A, '/%s/' % B): d for p, d in self.files(A, key).items()}
        self.w.push(self.tree, moved)
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='invalid')

    def test_o12_o14_any_digest(self):
        pa, pb = self.w.checks(b'a false\n'), self.w.checks(b'b true\n')
        ka, outa = self.w.run('fail', private=pa)
        kb, outb = self.w.run('pass', private=pb)
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(A, kb)))
        res = self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='pass')   # O12
        self.assertTrue(any(r.startswith('item 6') for r in res.reasons))
        self.assertTrue(res.evidence)
        # O14: the fail under env none does not refuse env abc123def456
        kc, _ = self.w.run('pass', private=pb, env='abc123def456')
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(A, kb), **self.files(A, kc)))
        self.w.ci_both(self.w.s1, kc.digest, env='abc123def456', accepted=True, verdict='pass')

    def test_o13_unfinished_pending(self):
        pa, pb = self.w.checks(b'a sleep 1\n'), self.w.checks(b'b true\n')
        ka, _ = self.w.run('pending', private=pa)
        kb, _ = self.w.run('pass', private=pb)
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(A, kb)))
        self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='pass')

    def test_o19_late_root(self):
        """O19: B ran without fetching, so its records start a late root; CI refuses its pass."""
        pa, pb = self.w.checks(b'a true\n'), self.w.checks(b'b true\n')
        ka, _ = self.w.run('pass', private=pa)
        self.w.push(self.tree, self.files(A, ka))
        kb, outb = self.w.run('pass', private=pb, principal=B)
        self.assertIsNone(json.loads(outb[0][1])['tree_prev'])
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(B, kb)))
        self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='invalid')
        # A's pass descends from the first root, but B's late root is invalid under the same tree, base and env: the any-digest
        # refusal blocks A's digest too (spec 14, "honest late roots are refused for good")
        res = self.w.ci_both(self.w.s1, ka.digest, accepted=False, verdict='pass')
        self.assertEqual([r[:6] for r in res.reasons], ['item 6'])
        self.assertFalse(res.evidence)
        self.w.push(self.tree, self.files(A, ka))                                      # B's records gone again: item 7 holds,
        self.w.ci_both(self.w.s1, ka.digest, accepted=True, verdict='pass')          # nothing names them

    def test_first_root(self):
        r = canon({'tree_prev': None, 'n': 1})
        r2 = canon({'tree_prev': None, 'n': 2})
        c = canon({'tree_prev': C.sha256(r), 'n': 3})
        self.assertEqual(C.first_root([{}, {'x/a': r}, {'x/a': r, 'y/b': r2}]), C.sha256(r))
        self.assertIsNone(C.first_root([{'x/a': r, 'y/b': r2}]))               # two roots in the first commit that adds records
        self.assertIsNone(C.first_root([{'x/c': c}]))
        self.assertIsNone(C.first_root([]))

    def test_o17_deleted_tree_prev(self):
        """O17: a record whose tree_prev names a record that is not in the mirror rejects CI (item 7)."""
        pa, pb = self.w.checks(b'a false\n'), self.w.checks(b'b true\n')
        ka, outa = self.w.run('fail', private=pa)
        self.w.push(self.tree, self.files(A, ka))
        kb, outb = self.w.run('pass', private=pb, principal=B, known=[d for _, d, _ in outa])
        self.assertEqual(json.loads(outb[0][1])['tree_prev'], outa[1][2])
        only_pending = {p: d for p, d in self.files(A, ka).items() if '0001.fail' not in p}
        self.w.push(self.tree, dict(only_pending, **self.files(B, kb)))
        res = self.w.ci_both(self.w.s1, kb.digest, accepted=False)
        self.assertTrue(any(r.startswith('item 7') for r in res.reasons), res.reasons)
        self.assertTrue(res.evidence)

    def test_o21_fork_accepted(self):
        pa, pb = self.w.checks(b'a true\n'), self.w.checks(b'b true\n')
        ka, outa = self.w.run('pass', private=pa)
        self.w.push(self.tree, self.files(A, ka))
        fetched = [d for _, d, _ in outa]
        kb1, out1 = self.w.run('pass', private=pb, known=fetched)
        kb2, out2 = self.w.run('pass', private=pb, principal=B, known=fetched)
        self.assertEqual(json.loads(out1[0][1])['tree_prev'], json.loads(out2[0][1])['tree_prev'])   # a fork
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(A, kb1), **self.files(B, kb2)))
        self.w.ci_both(self.w.s1, kb1.digest, accepted=True, verdict='pass')

    def test_stray_path(self):
        key, _ = self.w.run('pass')
        self.w.push(self.tree, dict(self.files(A, key), **{'README': b'x\n'}))
        res = self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass')
        self.assertTrue(any('outside the layout' in r for r in res.reasons))

    def test_a_moved_record_is_seen(self):
        """O24, O25: a file of the mirror that says another place than its own rejects, whatever place that is, and with its .sig
        beside it or not."""
        pa, pb = self.w.checks(b'a false\n'), self.w.checks(b'b true\n')
        ka, outa = self.w.run('fail', private=pa)
        kb, _ = self.w.run('pass', private=pb, principal=B, known=[d for _, d, _ in outa])
        a, b = self.files(A, ka), self.files(B, kb)
        here = '%s/%s/none/%s/' % (ka.base, ka.digest, A)
        for there, says in (('%s/%s/zzz/%s/' % (ka.base, ka.digest, A), 'it says the env none, not zzz'),
                            ('root/%s/none/%s/' % (ka.digest, A), 'it says the base %s, not root' % ka.base),
                            ('%s/%s/none/%s/' % (self.w.b1, ka.digest, A), 'it says the base %s, not %s' % (ka.base, self.w.b1)),
                            ('%s/%s/zzz/%s/' % (ka.base, 'c' * 64, A), 'it says the checks digest %s, not %s, the env none' % (ka.digest, 'c' * 64)),
                            ('%s/%s/zzz/nobody/' % (ka.base, ka.digest), 'it says the env none, not zzz, the signer %s, not nobody' % A)):
            with self.subTest(there):
                moved = {p.replace(here, there): d for p, d in a.items()}
                self.w.push(self.tree, dict(moved, **b))
                self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='pass', says=[there, says])
                self.w.push(self.tree, dict({p: d for p, d in moved.items() if not p.endswith('.sig')}, **b))
                self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='pass', says=[there, says])
        copy = dict(a, **{here.replace('/none/', '/zzz/') + '0003.pass.json': a[here + '0001.fail.json']})
        self.w.push(self.tree, dict(copy, **b))                                         # a second copy beside the record itself
        self.w.ci_both(self.w.s1, kb.digest, accepted=False, says=['the env none, not zzz, the seq 1, not 3, the result fail, not pass'])

    def test_records_of_another_tree(self):
        """The records of tree(B1), whole and signed, in the ref of tree(S1)."""
        other, out = self.w.run('fail', commit=self.w.b1)
        key, _ = self.w.run('pass', known=[d for _, d, _ in out])
        files = {p.replace('/none/', '/abc123def456/'): d for p, d in self.files(A, other).items()}
        self.w.push(self.tree, self.files(A, key), dict(self.files(A, key), **files))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass',
                       says=['it says the tree %s, not %s, the env none, not abc123def456' % (other.tree, self.tree)])

    def test_a_file_that_is_no_record_is_seen(self):
        """O26: under a place the verdicts do not read, a record cut short, changed or renamed rejects; so does any other name."""
        key, _ = self.w.run('pass')
        good = self.files(A, key)
        fail, _ = self.w.run('fail', private=self.w.checks(b'a false\n'), env='abc123def456')
        away = self.files(A, fail)
        self.w.push(self.tree, dict(good, **away))
        self.w.ci_both(self.w.s1, key.digest, accepted=True, verdict='pass')          # a fail of another env, whole and in its place
        at = '%s/%s/abc123def456/%s/' % (fail.base, fail.digest, A)
        rec = away[at + '0001.fail.json']
        for name, data, says in (('0001.fail.json', rec[:-9], 'it is not canonical JSON'),
                                 ('0001.fail.json', b'', 'it is not canonical JSON'),
                                 ('0001.fail.json', b'[' * 200000, 'it is not canonical JSON'),
                                 ('0001.fail.json', rec + b'\n', 'it is not the canonical JSON of its own parse'),
                                 ('0001.fail.json', b'[]', 'does not belong at its place'),
                                 ('0001.fail.json', rec.replace(b'"tree_prev":"', b'"tree_prev":"x'), 'tree_prev is neither null nor a hex64'),
                                 ('0001.fail.json', b' ' * (C.MAX_RECORD + 1), 'it is larger than'),
                                 ('0001.fail.json.log', rec, 'its name is not that of a record or of a signature'),
                                 ('.0001.fail.json', rec, 'its name is not that of a record or of a signature'),
                                 ('lock', b'', 'its name is not that of a record or of a signature'),
                                 ('x\nci accepted verdict=pass', b'', 'x\\nci accepted verdict=pass')):
            with self.subTest(name=name, says=says):
                files = {p: d for p, d in away.items() if '0001.' not in p}
                self.w.push(self.tree, dict(good, **files, **{at + name: data}))
                self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass', says=[says])

    def test_a_signature_without_its_record_is_seen(self):
        """O30: also under a place the verdicts do not read."""
        key, _ = self.w.run('pass')
        fail, _ = self.w.run('fail', private=self.w.checks(b'a false\n'), env='abc123def456')
        good, away = self.files(A, key), self.files(A, fail)
        sig = next(p for p in away if p.endswith('0001.fail.json.sig'))
        self.w.push(self.tree, dict(good, **{sig: away[sig]}))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass', says=[sig, 'the record it signs is not beside it'])

    def test_an_entry_that_is_no_ordinary_file_is_seen(self):
        key, _ = self.w.run('pass')
        fail, _ = self.w.run('fail', private=self.w.checks(b'a false\n'), env='abc123def456')
        good, away = self.files(A, key), self.files(A, fail)
        rec = next(p for p in away if p.endswith('0001.fail.json'))
        for mode in ('120000', '160000'):
            with self.subTest(mode):
                self.w.push(self.tree, dict(good, **dict(away, **{rec: (mode, away[rec])})))
                self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass', says=['no ordinary file: ', rec])

    def raw_tree(self, files):
        """The tree of {path: blob oid}, written as it is: the index refuses the all-zero id. A path that ends in / names a tree."""
        here, below = {}, {}
        for path, oid in files.items():
            head, _, rest = path.partition('/')
            if path.endswith('/') and not rest:
                here[head] = (b'40000', oid)
            elif rest:
                below.setdefault(head, {})[rest] = oid
            else:
                here[head] = (b'100644', oid)
        here.update({name: (b'40000', self.raw_tree(sub)) for name, sub in below.items()})
        data = b''.join(m + b' ' + n.encode() + b'\0' + bytes.fromhex(o) for n, (m, o) in sorted(here.items(), key=lambda e: e[0] + '/' * (e[1][0] == b'40000')))
        return git(self.w.repo, 'hash-object', '-t', 'tree', '-w', '--stdin', '--literally', data=data)

    def test_an_entry_with_the_all_zero_id_rejects(self):
        """With a decision, not as a repository that cannot be read; also in the history, where item 8 reads it."""
        key, _ = self.w.run('pass')
        good = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in self.files(A, key).items()}
        rec, zero = next(p for p in good if p.endswith('0001.pass.json')), '0' * 40
        ref = 'refs/check-record/1/%s' % self.tree
        for trees, verdict in (([dict(good, x=zero)], 'pass'), ([dict(good, **{rec: zero})], None), ([dict(good, **{rec: zero}), good], 'invalid'),
                               ([dict(good, **{rec.replace('/none/', '/zzz/'): zero})], None)):
            tip = None
            for files in trees:
                tip = git(self.w.repo, 'commit-tree', self.raw_tree(files), '-m', 'raw', *(['-p', tip] if tip else []))
            git(self.w.repo, 'update-ref', ref, tip)
            with self.subTest(verdict=verdict, n=len(trees)):
                self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict=verdict)

    def test_a_directory_with_the_all_zero_id_rejects(self):
        """git lists nothing of a tree with one. In any commit of the history it leaves the first root unknown."""
        key, _ = self.w.run('pass')
        good = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in self.files(A, key).items()}
        ref, zero, gone = 'refs/check-record/1/%s' % self.tree, '0' * 40, 'e' * 40
        at = next(p for p in good if p.endswith('0001.pass.json'))
        for name, trees in (('a stray one', [dict(good, **{'x/': zero})]), ('one below others', [dict(good, **{'x/y/z/': zero})]),
                            ('at the place of a record', [dict({p: o for p, o in good.items() if p != at}, **{at + '/': zero})]),
                            ('first in the history', [dict(good, **{'x/': zero}), good]), ('later in the history', [good, dict(good, **{'x/': zero}), good])):
            tip = None
            for files in trees:
                tip = git(self.w.repo, 'commit-tree', self.raw_tree(files), '-m', 'raw', *(['-p', tip] if tip else []))
            git(self.w.repo, 'update-ref', ref, tip)
            with self.subTest(name):
                self.w.ci_both(self.w.s1, key.digest, accepted=False, says=['the record ref has no first root'])
        # The zero id decides whatever order the entries are read in; blobs of this commit that are not in the repository are never read.
        first = dict(good, **{p.replace('/none/', '/%s/' % env): oid for p in good for env, oid in (('aaa', gone), ('mmm', zero), ('zzz', gone))})
        tip = git(self.w.repo, 'commit-tree', self.raw_tree(first), '-m', 'raw')
        git(self.w.repo, 'update-ref', ref, git(self.w.repo, 'commit-tree', self.raw_tree(good), '-m', 'raw', '-p', tip))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='invalid')

    def test_a_ref_without_a_first_root_says_so(self):
        """The planted file is gone from the tip, so nothing but this line tells why no pass counts."""
        key, _ = self.w.run('pass')
        good = self.files(A, key)
        ref, says = 'refs/check-record/1/%s' % self.tree, 'the record ref has no first root'

        def plant(end):
            rec = next(p for p in good if p.endswith(end))
            data = good[rec].replace(b'"env":"none"', b'"env":"zzz"')
            self.assertNotEqual(data, good[rec])
            return {rec.replace('/none/', '/zzz/'): data}
        root, later = plant('.pending.json'), plant('.pass.json')
        for name, trees, accepted, told in (('a second root', [dict(good, **root), good], False, True), ('no root', [later, good], False, True),
                                            ('the only root', [root, good], False, False), ('beside the root', [dict(good, **later), good], True, False),
                                            ('after the root', [good, dict(good, **root), good], True, False), ('pushed again', [good], True, False)):
            tip = None
            for files in trees:
                oids = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in files.items()}
                tip = git(self.w.repo, 'commit-tree', self.raw_tree(oids), '-m', 'raw', *(['-p', tip] if tip else []))
            git(self.w.repo, 'update-ref', ref, tip)
            with self.subTest(name):
                res = self.w.ci_both(self.w.s1, key.digest, accepted=accepted, says=[says] if told else [])
                self.assertEqual(any(says in r for r in res.reasons), told)

    def test_a_field_of_the_wrong_type_rejects(self):
        """A decision and no traceback, whatever field of a record it is, beside whole records of both principals."""
        ka, outa = self.w.run('pass')
        self.w.run('pass', private=self.w.checks(b'b true\n'), principal=B, known=[d for _, d, _ in outa])
        kb = self.w.key(private=self.w.checks(b'b true\n'))
        good = dict(self.files(A, ka), **self.files(B, kb))
        self.w.push(self.tree, good)
        self.w.ci_both(self.w.s1, ka.digest, accepted=True, verdict='pass')
        at = '%s/%s/zzz/%s/0001.pass.json' % (ka.base, ka.digest, A)
        rec = json.loads(self.files(A, ka)[at.replace('/zzz/', '/none/')])
        git_, tree = self.w.git, self.tree
        trust, tip = self.w.trust(), git_.commit('refs/check-record/1/%s' % tree)
        files, first = git_.tree_files(tip), git_.first_root(tip)
        _, _, parents = git_.subject(self.w.s1)
        for path, bad in wrong_types(rec):
            m = C.Mirror(dict(files, **{at.replace('/zzz/', '/none/'): canon(bad)}))
            res = C.ci_accept(tree, parents, self.w.b0, trust, ka.digest, 'none', m, first, git_.subject, broken=None, merges=[])
            self.assertFalse(res.accepted, path)
        for path, value in ((['runner', 'signer'], 7), (['ledger_seq'], 'x'), (['runner', 'signer'], 'a\nci accepted verdict=pass'), (['tree_prev'], [])):
            with self.subTest(path=path, value=value):
                self.w.push(self.tree, dict(good, **{at: canon(put(rec, path, value))}))
                self.w.ci_both(self.w.s1, ka.digest, accepted=False, verdict='pass', says=['does not belong at its place'])

    def test_what_a_removed_fail_leaves(self):
        """The stated limit: a fail is missed only while a record that is left names it, directly or through others."""
        pp, pf, pq, pr, pg = (self.w.checks(b'a echo %s\n' % n) for n in (b'p', b'f', b'q', b'r', b'g'))
        kp, outp = self.w.run('pass', private=pp)
        kf, outf = self.w.run('fail', private=pf)
        kq, _ = self.w.run('pass', private=pq, principal=B, known=[d for _, d, _ in outp])
        kr, _ = self.w.run('pass', private=pr, principal=B)                                   # later than the fail, on the other branch
        kg, outg = self.w.run('pass', private=pg)
        self.assertEqual(json.loads(outg[0][1])['tree_prev'], outf[1][2])
        p, f, q, r, g = self.files(A, kp), self.files(A, kf), self.files(B, kq), self.files(B, kr), self.files(A, kg)
        self.w.push(self.tree, p, dict(p, **f, **q, **r, **g))
        self.w.ci_both(self.w.s1, kq.digest, accepted=False, verdict='pass', says=['item 6'])
        self.w.push(self.tree, dict(p, **q, **r, **g))
        self.w.ci_both(self.w.s1, kq.digest, accepted=False, verdict='pass', says=['item 7'])
        self.w.push(self.tree, dict(p, **q, **r))
        self.w.ci_both(self.w.s1, kq.digest, accepted=True, verdict='pass')

    def test_a_cut_history_of_the_record_ref(self):
        """O31: item 8 needs the whole history; a shallow subject alone changes nothing."""
        key, _ = self.w.run('pass')
        self.w.push(self.tree, self.files(A, key), self.files(A, key))
        for r, c in (('s1', self.w.s1), ('b0', self.w.b0)):
            git(self.w.repo, 'update-ref', 'refs/heads/' + r, c)
        ref, ci = 'refs/check-record/1/%s' % self.tree, os.path.join(self.w.tmp, 'ci.git')
        git(self.w.tmp, 'init', '-q', '--bare', ci)
        git(ci, 'fetch', '-q', '--depth', '1', 'file://' + self.w.repo, '+refs/heads/*:refs/heads/*')
        args = ('ci', '--repo', ci, '--commit', self.w.s1, '--target', self.w.b0, '--digest', key.digest, '--require-objects')
        git(ci, 'fetch', '-q', 'file://' + self.w.repo, '+%s:%s' % (ref, ref))
        self.assertTrue(C.GitRepo(ci).ci(self.w.s1, key.digest, 'none', self.w.b0)[0].accepted)
        self.assertEqual(verifier(*args)[0], 0)
        git(ci, 'update-ref', '-d', ref)
        git(ci, 'fetch', '-q', '--depth', '1', 'file://' + self.w.repo, '+%s:%s' % (ref, ref))
        with self.assertRaisesRegex(C.UsageError, 'shallow fetch'):
            C.GitRepo(ci).ci(self.w.s1, key.digest, 'none', self.w.b0)
        rc, out, err = verifier(*args)
        self.assertEqual((rc, out), (2, ''), err)

    def test_mirror_unit(self):
        m = C.Mirror({'root/%s/none/%s/0000.pending.json' % ('a' * 64, A): b'{}', 'root/x/none/%s/y' % A: b'',
                      'a/b': b'', 'root/%s/none/%s/link' % ('a' * 64, A): None})
        self.assertEqual(sorted(m.stray), sorted(['root/x/none/%s/y' % A, 'a/b', 'root/%s/none/%s/link' % ('a' * 64, A)]))
        self.assertEqual(list(m.keys), [('root', 'a' * 64, 'none')])
        self.assertEqual(list(m.records), [C.sha256(b'{}')])
        late = C.late_check(m, None)
        self.assertIn('not in the mirror', late('0' * 64))


# ======================================================================================================== gc-subjects (spec 13.1)

class GcSubjects(unittest.TestCase):
    def test_ending_record(self):
        w = World(self)
        L = w.ledger[A]
        tree = w.tree_of(w.s1)
        k, out = w.run('pending', run_id='a' * 32)
        self.assertIsNone(C.ending_record(L.root, tree, 'a' * 32, w.s1))                # Q03: only a pending record
        pend = json.loads(out[0][1])
        L.append(k, C.interrupted_record(pend, out[0][2], ENDED), w.signer[A])
        self.assertEqual(C.ending_record(L.root, tree, 'a' * 32, w.s1),                 # Q01
                         os.path.join(tree, w.b0, k.digest, 'none', '0001.fail.json'))
        self.assertIsNone(C.ending_record(L.root, tree, 'a' * 32, w.s2))                # Q05: another commit
        self.assertIsNone(C.ending_record(L.root, tree, 'b' * 32, w.s1))                # Q06: no record of that run
        self.assertIsNone(C.ending_record(L.root, tree, 'xyz', w.s1))                   # Q07: not a run id
        k2, out2 = w.run('aborted', commit=w.s2, run_id='c' * 32)
        self.assertIsNotNone(C.ending_record(L.root, tree, 'c' * 32, w.s2))             # Q04: an aborted record ends its run
        ab = os.path.join(L.keydir(k2), '0001.aborted.json')
        os.chmod(ab, 0o600)
        write(ab, json.dumps(json.loads(out2[1][1])).encode())                           # not canonical: does not count
        self.assertIsNone(C.ending_record(L.root, tree, 'c' * 32, w.s2))


if __name__ == '__main__':
    unittest.main()
