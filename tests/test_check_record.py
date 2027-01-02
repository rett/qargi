#!/usr/bin/env python3
"""lib/check_record.py, the library of the check-record/2 gate. Its verdicts must be those of the reference verifier, which runs as a program
and is never imported. Skips when ssh-keygen or git is not installed.
Run: python3 tests/test_check_record.py"""
import hermetic  # first: scrubs the caller's environment
import base64, collections, copy, hashlib, json, os, random, shutil, stat, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
import check_record as C
import marshal_sign as MS

SUITE = os.path.join(HERE, 'conformance', 'check-record')
VERIFY = os.path.join(SUITE, 'verify-record.py')
KEYS = os.path.join(SUITE, 'keys')
GOLDEN = os.path.join(SUITE, 'golden', 'check-record-2')
A = 'qargi-00000000000000a1'
B = 'qargi-00000000000000b2'
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
DEFAULT_SHA = 'aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac'
BUILD_SHA = '24a3a036f40cea409ca9b8ce1ddba58e15a205555a601772fb181381109fe036'
FIX_SHA = '569d11e4ea606c12f78748ccbcaf9352c45a6117594cdbc477d2d0b42c8674a3'
WORKED_CHECKS = b'# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n'
WORKED_PIN = b'#!/bin/sh\nexec make test\n'
WORKED_DIGEST = '11c6e27d3ea35e4eedeeac73f8a1c1ba9143a0fde7a0f225b1758182713acb6d'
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
    """Written again here: the hand-built records do not go through the library's canonical form."""
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


# Written again here, like canon: the way from the names of the library to a file and back.
TOP = {'ledger_seq': 'ledgerSeq', 'ledger_prev': 'ledgerPrev', 'tree_prev': 'treePrev', 'run_id': 'runId', 'failed_step': 'failedStep',
       'started': 'startedAt', 'ended': 'endedAt'}
SUB = {'checks_digest': 'checksDigest', 'file_sha256': 'fileSha256', 'ignored_paths': 'ignoredPaths'}


def names(obj, table):
    return {table.get(k, k): v for k, v in obj.items()} if isinstance(obj, dict) else obj


def with_type():
    with open(os.path.join(GOLDEN, 'predicate-type')) as f:
        return f.read().strip()


def statement(obj):
    pred = names({k: v for k, v in obj.items() if k != 'subject'}, TOP)
    s = obj['subject'] if isinstance(obj['subject'], dict) else {'commit': obj['subject'], 'parents': obj['subject']}
    pred.update(key=names(obj['key'], SUB), checks=names(obj['checks'], SUB))
    pred.update({'parents': s['parents']} if 'parents' in s else {})
    return {'_type': 'https://in-toto.io/Statement/v1', 'subject': [{'digest': {'gitCommit': s['commit']} if 'commit' in s else {}}], 'predicateType': with_type(),
            'predicate': pred}


def payload(data):
    return base64.b64decode(json.loads(data)['payload'])


def flat(data):
    st = json.loads(payload(data))
    pred, commit = st['predicate'], st['subject'][0]['digest']['gitCommit']
    back = {v: k for t in (TOP, SUB) for k, v in t.items()}
    obj = names({k: v for k, v in pred.items() if k != 'parents'}, back)
    obj.update(key=names(pred['key'], back), checks=names(pred['checks'], back),
               subject={'commit': commit, 'parents': pred['parents'], 'object_format': 'sha1' if len(commit) == 40 else 'sha256'})
    return obj


def hsh(data):
    return sha(payload(data))


def pae(body):
    return b'DSSEv1 28 application/vnd.in-toto+json %d ' % len(body) + body


def sealed(body, sig):
    return (b'{"payload":"' + base64.b64encode(body) + b'","payloadType":"application/vnd.in-toto+json","signatures":[{"keyid":"","sig":"'
            + base64.b64encode(sig) + b'"}]}')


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
    new = json.loads(json.dumps(obj))
    at = new
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value
    return new


def wrong_types(obj):
    def paths(v, at):
        for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
            yield at + [k], x
            yield from paths(x, at + [k])
    for path, old in paths(obj, []):
        for value in (-7, 'x', True, [], {}, [[]], {'x': {}}):
            if type(value) is not type(old) or value != old and not isinstance(old, str):
                yield path, put(obj, path, value)


class World:
    """Commits: R0 has no trust set; B0 = R0 plus the trust set; S1 and B1 are B0 plus a file each; S2 has tree(S1) on B1."""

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

    def run(self, final='pass', commit=None, principal=A, sandbox=('default', DEFAULT_SHA), env='none', private=None, known=(),
            seq=0, prev=None, log=b'log of the run\n', run_id=None):
        """-> (key, [(relpath, data, sha)]): a pending record at SEQ and, unless FINAL is 'pending', its ending record."""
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

    def sign(self, principal, data, ns='check-record/2'):
        """The signature of the bytes DATA, as ssh-keygen writes it."""
        d = tempfile.mkdtemp(dir=self.tmp)
        msg = write(os.path.join(d, 'm'), data)
        p = subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', ns, '-f', self.keyfile[principal], msg], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=tool_env(), timeout=60)
        self.tc.assertEqual(p.returncode, 0, p.stderr.decode())
        with open(msg + '.sig', 'rb') as f:
            return f.read()

    def put(self, key, name, obj=None, raw=None, principal=A, signer=None, ns='check-record/2', file=None):
        """-> the hash of the record. raw: the statement, when it is not the one of OBJ; file: the whole file."""
        body = raw if raw is not None else b'' if obj is None else canon(statement(obj))
        write(os.path.join(self.ledger[principal].keydir(key), name),
              file if file is not None else sealed(body, self.sign(signer or principal, pae(body), ns)))
        return sha(body)

    def load(self, key, name, principal=A):
        with open(os.path.join(self.ledger[principal].keydir(key), name), 'rb') as f:
            return f.read()

    def mirror_files(self, principal, key):
        d = self.ledger[principal].keydir(key)
        out = {}
        for name in sorted(os.listdir(d)):
            if C.REC_NAME_RE.fullmatch(name):
                with open(os.path.join(d, name), 'rb') as f:
                    out['/'.join([key.base or 'root', key.digest, key.env, principal, name])] = f.read()
        return out

    def push(self, tree, *snapshots):
        """Commits each snapshot {path: bytes} in turn on the record ref of TREE; built with git plumbing, as the library writes no ref."""
        ref = 'refs/check-record/2/%s' % tree
        tip = self.git.commit(ref)
        for files in snapshots:
            c = self.commit(files, [tip] if tip else [], 'check-record/2 %s' % tree)
            git(self.repo, 'update-ref', ref, c)
            tip = c
        return tip

    def ci_both(self, commit, digest, env='none', accepted=True, verdict=None, target=None, says=(), checks=None):
        """The library and the reference verifier decide the same on the refs of the repository; SAYS is in the reasons of the library."""
        target = target or self.git.subject(commit)[2][0]
        tips = [git(self.repo, 'for-each-ref', '--format=%(objectname)', 'refs/check-record/%d/%s' % (v, self.tree_of(commit))) or None for v in (2, 1)]
        res, tree, base = self.git.ci(commit, digest, env, target, tip=tips[0], old_tip=tips[1], checks=checks)
        rc, out, err = verifier('ci', '--repo', self.repo, '--commit', commit, *(['--checks', checks.checks_path] if checks else ['--digest', digest]),
                                '--env', env, '--target', target, '--require-objects', '--record-ref', tips[0] or 'none', '--old-record-ref', tips[1] or 'none')
        last = out.strip().splitlines()[-1] if out.strip() else ''
        self.tc.assertEqual(res.accepted, accepted, '\n'.join(res.reasons + res.notes))
        self.tc.assertEqual(rc, 0 if accepted else 1, out + err)
        if verdict is not None:
            self.tc.assertEqual(res.verdict, verdict, '\n'.join(res.reasons + res.notes))
            self.tc.assertIn('verdict=%s ' % verdict, last)
        for text in says:
            self.tc.assertIn(text, '\n'.join(res.reasons))
        return res


class Vectors(unittest.TestCase):
    def test_worked_digest(self):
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
                         b'"schema":"check-record/2"}')

    def test_profile_hashes(self):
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
        for bad in (b'{"a":1.5}', b'{"a":-1}', b'{"a":NaN}', b'{"a":1,"a":2}', '{"a":"é"}'.encode()):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                C.strict_load(bad)

    def test_small_helpers(self):
        self.assertRegex(C.new_run_id(), r'^[0-9a-f]{32}$')
        self.assertNotEqual(C.new_run_id(), C.new_run_id())
        self.assertEqual(C.stamp(0), '1970-01-01T00:00:00Z')
        k = C.Key('a' * 40, None, 'b' * 64, 'none')
        self.assertEqual(C.status_line('pass', k), 'check-record/2 pass tree=%s base=root digest=%s env=none' % ('a' * 40, 'b' * 64))
        self.assertEqual(C.status_line('refused'), 'check-record/2 refused tree=- base=- digest=- env=-')
        self.assertEqual(C.key_relpath(k), os.path.join('a' * 40, 'root', 'b' * 64, 'none'))
        for bad in (('a' * 39, None, 'b' * 64, 'none'), ('a' * 40, 'c' * 64, 'b' * 64, 'none'), ('a' * 40, None, 'B' * 64, 'none'),
                    ('a' * 40, None, 'b' * 64, '..'), ('a' * 40, None, 'b' * 64, '.'), ('a' * 40, None, 'b' * 64, 'a/b'),
                    ('a' * 40, None, 'b' * 64, 'x' * 65)):
            with self.subTest(bad=bad), self.assertRaises(C.UsageError):
                C.check_key(bad)
        self.assertTrue(C.covering(['build/'])('build/x'))
        self.assertTrue(C.covering(['build'])('build'))
        self.assertFalse(C.covering(['build/'])('buildx'))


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
        self.assertEqual(C.parse_checks(b'a true'), C.Checks([('a', 'true')], []))  # C23
        self.assertEqual(C.parse_checks(b'#x\na true\n'), C.Checks([('a', 'true')], []))  # C24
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
        with self.assertRaises(C.UsageError):  # C01
            C.read_checks_file(os.path.join(t, 'nofile'))
        with self.assertRaises(C.UsageError):  # C03
            C.read_checks_file(t)
        fifo = os.path.join(t, 'fifo')
        os.mkfifo(fifo)
        got = []
        reader = threading.Thread(target=lambda: got.append(self._refused(fifo)), daemon=True)
        reader.start()
        reader.join(60)  # C04: refused, never a blocking open
        self.assertEqual(got, [True])
        with self.assertRaises(C.UsageError):  # C05
            C.read_checks_file(write(os.path.join(t, 'empty'), b''))
        with self.assertRaises(C.UsageError):  # C13
            C.read_checks_file(write(os.path.join(t, 'big'), b'#' * 65537))
        good = write(os.path.join(t, 'good'), b'a true\n')
        link = os.path.join(t, 'link')
        os.symlink(good, link)
        self.assertEqual(C.read_checks_file(link), b'a true\n')
        if os.getuid() != 0:  # C02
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
        # C25, D08
        write(self.checks, b'a sleep 2\nb false\n')
        write(p1, b'exit 1\n')
        with open(pv.checks_path, 'rb') as f:
            self.assertEqual(f.read(), b'a sleep 2\nb true\n')
        self.assertEqual(pv.file_sha256, C.sha256(b'a sleep 2\nb true\n'))
        self.assertEqual(pv.checks.steps, [('a', 'sleep 2'), ('b', 'true')])
        self.assertEqual(pv.checks_object(), {'file_sha256': pv.file_sha256, 'ignored_paths': [],
                                              'pins': [{'name': 'a.sh', 'sha256': C.sha256(b'y\n')},
                                                       {'name': 'b.sh', 'sha256': C.sha256(b'x\n')}]})
        # D02
        pv2 = C.make_private(self.root, self.checks, [p2, p1])
        self.addCleanup(C.remove_private, pv2.dir)
        write(p1, b'x\n')
        pv3 = C.make_private(self.root, self.checks, [p2, p1])
        pv4 = C.make_private(self.root, self.checks, [p1, p2])
        self.assertEqual(pv3.digest, pv4.digest)
        C.remove_private(pv.dir)
        self.assertFalse(os.path.exists(pv.dir))

    def test_digest_inputs(self):
        """D03, D04"""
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
        C.check_private_root(os.path.join(self.t, 'Lx'), forbidden)  # a sibling whose name starts like the ledger's is not inside


class IgnoredPaths(unittest.TestCase):
    def test_covered_is_the_declared_path_or_below_it(self):
        def by_each(entry, declared):
            return any(entry == d.rstrip('/') or entry.startswith(d.rstrip('/') + '/') for d in declared)
        rnd, seen = random.Random(1), collections.Counter()
        for _ in range(20000):
            entry, *declared = (''.join(rnd.choice('ab/') for _ in range(rnd.randrange(8))) for _ in range(rnd.randrange(1, 6)))
            want = by_each(entry, declared)
            seen[want] += 1
            self.assertIs(C.covering(declared)(entry), want, (entry, declared))
        self.assertGreater(min(seen[True], seen[False]), 1000)

    def test_a_statement_with_many_paths_is_read_soon(self):
        """Many entries below many declared paths, and one entry with very many ancestors."""
        body, sig = C.open_envelope(golden('pass', '0001.pass.json'))
        st = json.loads(body)
        p = st['predicate']
        for declared, paths in ((['a'] * 80000 + ['z'], ['z/%05d' % i for i in range(4000)]), (['z'], ['z' + '/a' * 400000])):
            p['checks']['ignoredPaths'], p['ignored'] = declared, [{'path': x, 'type': 'file', 'sha256': '0' * 64} for x in paths]
            data = C.envelope(canon(st), sig)
            with self.subTest(paths=len(paths)):
                t0 = time.process_time()
                self.assertEqual(len(C.read_record(data).obj['ignored']), len(paths))
                self.assertLess(time.process_time() - t0, 20)


class Records(unittest.TestCase):
    def setUp(self):
        self.key = C.Key('1' * 40, '2' * 40, C.checks_digest('3' * 64, []), 'none')
        self.subject = C.subject_object('4' * 40, ['2' * 40], 'sha1')
        self.checks = C.checks_object('3' * 64, [], ['build/'])
        self.runner = C.runner_object('host-1', 'default', DEFAULT_SHA, C.SHELLS[0], A, 'qargi-gate/0.3.13')
        self.pend = self.fill(C.pending_record(0, None, 'a' * 32, self.key, self.subject, self.checks, [('a', 'true'), ('b', 'x')],
                                               self.runner, STARTED), 0)
        self.psha = sha(canon(statement(self.pend)))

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
        self.assertEqual(g['pass']['ignored'][0]['path'], 'build/a')
        self.assertEqual(g['pass']['prev'], self.psha)
        self.assertEqual(g['pass']['seq'], 1)
        self.assertEqual(g['interrupted']['runner']['host'], 'host-2')
        self.assertEqual(g['interrupted']['run_id'], self.pend['run_id'])
        for name in ('pass', 'fail', 'aborted', 'interrupted'):
            self.assertEqual(C.chain_problems(g[name], self.pend), [], name)
        self.assertEqual(self.pend['steps'][0], {'name': 'a', 'command': 'true', 'result': 'not-run', 'exit': None, 'seconds': None,
                                                 'reason': None})

    def test_rules(self):
        """Every rule of spec 8."""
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
            'interrupted with ignored': m('interrupted', setk(['ignored'], [{'path': 'build/a', 'type': 'file', 'sha256': '0' * 64}])),
            'exit above 255': m('fail', setk(['steps', 1, 'exit'], 256)),
            'exit below 0': m('fail', setk(['steps', 1, 'exit'], -1)),
            'seq above 0 without prev': m('pass', setk(['prev'], None)),
            'pending seq 2 without tree_prev': m('pending', lambda o: o.update(seq=2, prev='0' * 64, tree_prev=None)),
            'pending seq 0 with prev': m('pending', setk(['prev'], '0' * 64)),
            'seq 0 not pending': m('pass', setk(['seq'], 0)),
        }
        for name, obj in cases.items():
            with self.subTest(name):
                self.assertNotEqual(C.record_problems(obj), [])
        p = self.good()['pass']
        self.assertIn('treePrev names the record itself', C.record_problems(dict(p, tree_prev='f' * 64), 'f' * 64))
        self.assertEqual(C.record_problems([1]), ['a record is a JSON object'])

    def test_chain_rules(self):
        g = self.good()
        other = dict(self.pend, runner=dict(self.runner, sandbox={'id': 'none', 'sha256': NONE_SHA}))
        self.assertTrue(C.chain_problems(g['pass'], other))  # V26
        self.assertTrue(C.chain_problems(g['pass'], dict(self.pend, run_id='b' * 32)))
        self.assertTrue(C.chain_problems(g['pass'], dict(self.pend, runner=dict(self.runner, signer=B))))
        self.assertTrue(C.chain_problems(g['pass'], g['aborted']))
        self.assertTrue(C.chain_problems(dict(self.pend, seq=2), g['pass']))  # V25
        self.assertEqual(C.chain_problems(dict(self.pend, seq=2), g['aborted']), [])
        self.assertEqual(C.chain_problems(g['pass'], dict(self.pend, runner=dict(self.runner, host='h', tool='t/1'))), [])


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
            t.require_env('0123456789ab')  # T03
        with self.assertRaises(C.TrustError):
            t.require_profile('default', '0' * 64)  # T02
        only_a = C.Trust(dict(self.w.trust_files, allowed_signers=self.w.signer[A].signers_line().encode() + b'\n'))
        self.addCleanup(only_a.close)
        with self.assertRaises(C.TrustError):
            only_a.require_signer(self.w.signer[B])  # S08
        self.assertTrue(issubclass(C.TrustError, C.UsageError))

    def test_size(self):
        """From a directory and from a commit alike."""
        f = self.w.trust_files
        for name in C.TRUST_FILES:
            for over in (0, 1):
                pad = b'#' + b'x' * (1048576 + over - len(f[name]) - 2) + b'\n'
                files = dict(f, **{name: f[name] + pad})
                with self.subTest(name, size=len(files[name])):
                    d = os.path.join(self.w.tmp, '%s-%d' % (name, over))
                    for n, data in files.items():
                        write(os.path.join(d, n), data)
                    rev = self.w.commit({'.check-record/' + n: data for n, data in files.items()}, [], name)
                    for read in (lambda: C.Trust.from_dir(d), lambda: self.w.git.trust(rev)):
                        if over:
                            with self.assertRaisesRegex(C.TrustError, name + ' is larger than 1048576 bytes'):
                                read()
                        else:
                            read().close()

    def test_a_link_in_a_trust_directory_is_refused(self):
        for name in C.TRUST_FILES:
            d = os.path.join(self.w.tmp, 'link-' + name)
            for n, data in self.w.trust_files.items():
                write(os.path.join(d, n + '.real' * (n == name)), data)
            os.symlink(name + '.real', os.path.join(d, name))
            with self.subTest(name), self.assertRaisesRegex(C.TrustError, name + ' is a symbolic link'):
                C.Trust.from_dir(d)
        os.symlink(self.w.tmp, os.path.join(self.w.tmp, 'whole'))
        for n, data in self.w.trust_files.items():
            write(os.path.join(self.w.tmp, 'plain', n), data)
        C.Trust.from_dir(os.path.join(self.w.tmp, 'whole', 'plain')).close()

    def test_a_commit_that_git_shows_as_another(self):
        """The reference verifier refuses each of these as the target and as the commit too."""
        blob = {n: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for n, d in self.w.trust_files.items()}
        plain = [(b'100644', n, blob[n]) for n in sorted(blob)]

        def tree(entries):
            return git(self.w.repo, 'hash-object', '-t', 'tree', '-w', '--stdin', '--literally',
                       data=b''.join(m + b' ' + n.encode() + b'\0' + bytes.fromhex(o) for m, n, o in entries))
        twice, x = ' has the name %s twice', (b'100644', 'x', blob['envs'])
        cases = [('plain', [(b'40000', '.check-record', tree(plain))], None), ('040000', [(b'040000', '.check-record', tree(plain))], None),
                 ('100755', [(b'40000', '.check-record', tree([(b'100755',) + e[1:] for e in plain]))], None),
                 ('40755', [(b'40755', '.check-record', tree(plain))], 'is not a directory'),
                 ('the directory twice', [(b'40000', '.check-record', tree(plain))] * 2, twice % "'.check-record'"),
                 ('another name twice', [(b'40000', '.check-record', tree(plain)), x, x], twice % "'x'"), ('no set, a name twice', [x, x], twice % "'x'")]
        for i, (_, name, oid) in enumerate(plain):
            for mode in (b'100664', b'100600', b'0100644', b'120000'):
                cases.append(('%s %s' % (name, mode), [(b'40000', '.check-record', tree(plain[:i] + [(mode, name, oid)] + plain[i + 1:]))], 'is not a regular file'))
            cases.append((name + ' twice', [(b'40000', '.check-record', tree(plain[:i + 1] + plain[i:]))], twice % ("'%s'" % name)))
        for what, root, why in cases:
            rev = git(self.w.repo, 'commit-tree', tree(root), '-p', self.w.b0, '-m', what)
            on = git(self.w.repo, 'commit-tree', self.w.tree_of(self.w.s1), '-p', rev, '-m', 'on ' + what)
            with self.subTest(what):
                if why is None:
                    self.w.git.trust(rev).close()
                    self.assertIsNone(self.w.git.broken_trust(rev))
                else:
                    with self.assertRaises(C.TrustError) as e:
                        self.w.git.trust(rev)
                    self.assertIn(why, str(e.exception))
                    self.assertIn(why, self.w.git.broken_trust(rev))
                for commit, target, item in ((on, rev, 'item 1: '), (rev, self.w.b0, 'item 11: ')):
                    rc, out, err = verifier('ci', '--repo', self.w.repo, '--commit', commit, '--target', target, '--digest', '0' * 64, '--env', 'none',
                                            '--require-objects', '--record-ref', 'none', '--old-record-ref', 'none')
                    self.assertEqual((rc, item in out + err), (1, why is not None), out + err)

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
            'signer other namespace': dict(f, allowed_signers=line_a.replace('check-record/2', 'qargi-marshal').encode() + b'\n'),
            'signer of version 1': dict(f, allowed_signers=line_a.replace('check-record/2', 'check-record/1').encode() + b'\n'),
            'one key, two principals': dict(f, allowed_signers=(line_a + '\n' + line_a.replace(A, B)).encode() + b'\n'),
            'one key, two principals, turned': dict(f, allowed_signers=(line_a.replace(A, B) + '\n' + line_a).encode() + b'\n'),
            'signer not ed25519 blob': dict(f, allowed_signers=('%s namespaces="check-record/2" ssh-ed25519 AAAA\n' % A).encode()),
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
        self.assertEqual(len(t.profiles), 2)  # one id on several lines, one per machine layout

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
            self.w.git.trust(self.w.r0)
        with self.assertRaises(C.TrustError):
            self.w.git.trust('0' * 40)
        sym = self.w.commit(dict(self.w.b0_files, **{'.check-record/envs': ('120000', b'../tracked.txt')}), [self.w.b0], 'L')
        with self.assertRaises(C.TrustError):
            self.w.git.trust(sym)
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
        with self.assertRaises(C.UsageError):  # S06
            C.Signer(os.path.join(self.w.tmp, 'nokey'))
        os.chmod(self.w.keyfile[A], 0o644)
        with self.assertRaises(C.UsageError):  # S07
            C.Signer(self.w.keyfile[A])
        os.chmod(self.w.keyfile[A], 0o600)
        link = os.path.join(self.w.tmp, 'keylink')
        os.symlink(self.w.keyfile[A], link)
        with self.assertRaises(C.UsageError):  # S09
            C.Signer(link)
        # S04, V13: the namespace binds the signature to the record type
        data = b'{"a":1}'
        armored = s.sign(data)
        with C.Trust(self.w.trust_files) as t:
            self.assertIsNone(t.verify_sig(A, armored, data))
            self.assertIsNotNone(t.verify_sig(A, armored, data + b' '))
            self.assertIsNotNone(t.verify_sig(B, armored, data))
            self.assertIsNotNone(t.verify_sig(A, MS.sign(C.pae(data), self.w.keyfile[A], MS.NS).encode(), data))
            self.assertIsNotNone(t.verify_sig(A, armored + b'x', data))
            self.assertIsNotNone(t.verify_sig(A, b'x' * 2049, data))
            self.assertIsNotNone(t.verify_sig(A, self.w.sign(A, data), data))  # over the bare statement
            self.assertIsNone(t.verify_sig(A, self.w.sign(A, pae(data)), data))
        ok, _ = MS.verify(data, armored, os.path.join(self.w.tmp, 'nosigners'), A, MS.NS)
        self.assertFalse(ok)


SKFORGE = os.path.join(SUITE, 'skforge.py')
SK_TYPES = (('sk-ed25519', 'sk-ssh-ed25519@openssh.com'), ('sk-ecdsa', 'sk-ecdsa-sha2-nistp256@openssh.com'))
SK_APP = 'ssh:test-only'


def forge_pub(kind):
    """The conformance forger's test-only sk public key as a signers line takes it: TYPE-NAME BASE64."""
    return subprocess.run([sys.executable, '-I', SKFORGE, 'pub', kind, SK_APP], stdout=subprocess.PIPE, check=True, timeout=60).stdout.decode().strip()


def forge_sig(kind, ns, flags, data):
    """Made by the forger, not by the code under test; FLAGS is what the key reports."""
    return subprocess.run([sys.executable, '-I', SKFORGE, 'sign', kind, SK_APP, ns, str(flags), '9'], input=data, stdout=subprocess.PIPE, check=True,
                          timeout=60).stdout


def write_sk_keyfile(directory, kind, publine, principal):
    """An OpenSSH private key file of an sk key (no device can use it), and KEY.pub beside it: TYPE BASE64 PRINCIPAL."""
    import owner_sig_harness as H
    os.makedirs(directory, exist_ok=True)
    path = H.sk_stub(directory, 'k', {'type': dict(SK_TYPES)[kind], 'public': publine, 'application': SK_APP})
    write(path + '.pub', ('%s %s\n' % (publine, principal)).encode())
    return path


class SecurityKeys(unittest.TestCase):
    """OpenSSH accepts a signature of an sk key, so the gate itself must refuse one: its runner signs without a person."""

    def setUp(self):
        self.w = World(self, signers=(A,))
        self.sk = {k: forge_pub(k) for k, _ in SK_TYPES}

    def test_a_trust_set_lists_no_sk_signer(self):
        f = self.w.trust_files
        line_a = self.w.signer[A].signers_line()
        for kind, name in SK_TYPES:
            for options in ('', ',verify-required', ',no-touch-required', ',valid-before="20991231"'):
                bad = '%s namespaces="check-record/2"%s %s\n' % (B, options, self.sk[kind])
                for label, text in (('alone', bad), ('beside a good line', line_a + '\n' + bad), ('before a good line', bad + line_a + '\n'),
                                    ('with a comment', bad.rstrip('\n') + ' comment\n')):
                    with self.subTest(kind=kind, options=options, where=label), self.assertRaises(C.TrustError):
                        C.Trust(dict(f, allowed_signers=text.encode()))
        for other in ('ssh-rsa', 'ecdsa-sha2-nistp256', 'ssh-ed25519-cert-v01@openssh.com', 'sk-ssh-ed25519-cert-v01@openssh.com',
                      'webauthn-sk-ecdsa-sha2-nistp256@openssh.com'):
            with self.subTest(other=other), self.assertRaises(C.TrustError):
                C.Trust(dict(f, allowed_signers=('%s namespaces="check-record/2" %s AAAAAAAA\n' % (B, other)).encode()))
        self.assertEqual(C.Trust(f).signers[A], {line_a.split()[-1]})

    def test_a_trust_set_on_disk_with_an_sk_signer_is_refused(self):
        d = os.path.join(self.w.tmp, 'trust-sk')
        for k, v in dict(self.w.trust_files, allowed_signers=('%s namespaces="check-record/2" %s\n' % (B, self.sk['sk-ed25519'])).encode()).items():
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
        """The .pub is only what the file beside the key says; the key file itself is read for its type."""
        for kind, name in SK_TYPES:
            path = write_sk_keyfile(os.path.join(self.w.tmp, 'lie', kind), kind, self.sk[kind], A)
            shutil.copy(self.w.keyfile[A] + '.pub', path + '.pub')
            s = C.Signer(path)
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
                sig = forge_sig(kind, 'check-record/2', flags, pae(data))
                self.assertIsNotNone(t.verify_sig(A, sig, data), (kind, flags))
        # the file is edited after the parse, so the parser never saw the sk key
        path = t.signers_file()
        with open(path, 'ab') as f:
            for kind, name in SK_TYPES:
                f.write(('%s namespaces="check-record/2" %s\n' % (A, self.sk[kind])).encode())
        for kind, name in SK_TYPES:
            sig = forge_sig(kind, 'check-record/2', 0x05, pae(data))
            ctl = os.path.join(self.w.tmp, 'ctl.sig')
            write(ctl, sig)
            r = subprocess.run(['ssh-keygen', '-Y', 'verify', '-n', 'check-record/2', '-I', A, '-f', path, '-s', ctl], input=pae(data), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=tool_env(), timeout=60)
            self.assertEqual(r.returncode, 0, ('the control: OpenSSH accepts the forged signature', kind, r.stderr))
            why = t.verify_sig(A, sig, data)
            self.assertIsNotNone(why, kind)
            self.assertIn('not an ssh-ed25519 one (%s)' % name, why)
        self.assertIsNone(t.verify_sig(A, self.w.signer[A].sign(data), data))

    def test_a_record_signed_by_a_security_key_is_invalid(self):
        w = self.w
        key, out = w.run('pass')
        name = '0001.pass.json'
        body = payload(w.load(key, name))
        w.put(key, name, file=sealed(body, forge_sig('sk-ed25519', 'check-record/2', 0x05, pae(body))))
        w.both(key, 'invalid')
        res = w.mine(key)
        self.assertTrue(any('signature' in line or 'principal' in line for line in res.lines()), res.lines())


class StoredObjects(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_a_replace_ref_is_not_followed(self):
        w = self.w
        stored = w.git.subject(w.s1)
        self.assertEqual(stored[1:], (w.tree_of(w.s1), [w.b0]))
        other = w.commit({'other.txt': b'other\n'}, [], 'X')
        git(w.repo, 'replace', w.s1, other)
        self.assertEqual(git(w.repo, 'rev-parse', w.s1 + '^{tree}'), w.tree_of(other))  # plain git follows it
        for caller in ({}, {'GIT_NO_REPLACE_OBJECTS': ''}, {'GIT_REPLACE_REF_BASE': 'refs/replace/'}):
            with self.subTest(caller=caller), mock.patch.dict(os.environ, caller):
                self.assertEqual(w.git.subject(w.s1), stored)
        envs = git(w.repo, 'rev-parse', w.b0 + ':.check-record/envs')
        git(w.repo, 'replace', w.b0, w.r0)
        git(w.repo, 'replace', envs, git(w.repo, 'hash-object', '-w', '--stdin', data=b'other\n'))
        self.assertEqual(w.trust(w.b0).envs, {'none', 'abc123def456'})
        self.assertIn('a.txt', w.git.tree_files(w.s1))

    def test_a_graft_file(self):
        w = self.w
        gf = os.path.join(w.repo, '.git', 'info', 'grafts')
        self.assertIsNone(w.git.graft_file())
        write(gf, b'')
        self.assertIsNone(w.git.graft_file())
        write(gf, ('%s %s\n' % (w.s1, w.b1)).encode())
        self.assertEqual(w.git.graft_file(), gf)
        with self.assertRaises(C.UsageError) as c:
            w.git.ci(w.s1, w.private.digest, 'none', w.b0, tip=None, old_tip=None)
        self.assertIn('graft file', str(c.exception))
        os.unlink(gf)
        os.makedirs(gf)
        self.assertEqual(w.git.graft_file(), gf)
        os.rmdir(gf)
        with mock.patch.dict(os.environ, {'GIT_GRAFT_FILE': os.path.join(w.tmp, 'g')}):
            write(os.path.join(w.tmp, 'g'), ('%s\n' % w.s1).encode())
            self.assertIsNone(w.git.graft_file())

    def test_gitlinks(self):
        w = self.w
        self.assertEqual(w.git.gitlinks(w.s1), [])
        sub = w.commit({}, [w.s1], 'G', tree=self._tree_with_links())
        self.assertEqual(w.git.gitlinks(sub), ['a/sub', 'z'])
        self.assertEqual(w.git.gitlinks(w.tree_of(sub)), ['a/sub', 'z'])

    def _tree_with_links(self):
        w = self.w
        idx = os.path.join(w.tmp, 'links.idx')
        git(w.repo, 'read-tree', w.s1, GIT_INDEX_FILE=idx)
        for path in ('a/sub', 'z'):
            git(w.repo, 'update-index', '--add', '--cacheinfo', '160000,%s,%s' % (w.b0, path), GIT_INDEX_FILE=idx)
        return git(w.repo, 'write-tree', GIT_INDEX_FILE=idx)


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
        """N01, K01, S03, S05, T10"""
        key, out = self.w.run('pass')
        (r0, d0, s0), (r1, d1, s1) = out
        p, f = flat(d0), flat(d1)
        self.assertEqual(r0, os.path.join(key.tree, self.w.b0, key.digest, 'none', '0000.pending.json'))
        self.assertEqual((p['ledger_seq'], p['ledger_prev'], p['tree_prev'], p['seq'], p['prev']), (0, None, None, 0, None))
        self.assertEqual((f['ledger_seq'], f['ledger_prev'], f['tree_prev'], f['seq'], f['prev']), (1, s0, s0, 1, s0))
        self.assertEqual(f['run_id'], p['run_id'])
        self.assertEqual(p['runner']['sandbox'], {'id': 'default', 'sha256': DEFAULT_SHA})
        self.assertEqual(f['runner']['signer'], A)
        self.assertEqual(self.head(), '1 %s %s\n' % (s1, r1))
        kd = self.L.keydir(key)
        self.assertEqual(sorted(os.listdir(kd)), ['0000.log', '0000.pending.json', '0001.pass.json', 'lock'])
        self.assertEqual([canon(json.loads(payload(d))) for d in (d0, d1)], [payload(d) for d in (d0, d1)])
        self.assertEqual((s0, s1), (hsh(d0), hsh(d1)))
        self.assertFalse(d1.endswith(b'\n'))
        self.assertTrue(f['steps'][0]['result'] == 'pass' and f['log']['sha256'] == C.sha256(b'log of the run\n'))  # S13
        self.w.both(key, 'pass')
        self.assertEqual(self.w.audits(), ([], 2))

    def test_n02_across_keys_and_known(self):
        """N02 (the ledger chain and the tree chain across keys), O03 (a record of the fetched mirror is known)"""
        k1, out1 = self.w.run('pass')
        k2, out2 = self.w.run('pass', commit=self.w.s2)
        self.assertEqual(k1.tree, k2.tree)
        self.assertNotEqual(k1, k2)
        p2 = flat(out2[0][1])
        self.assertEqual((p2['ledger_seq'], p2['ledger_prev'], p2['tree_prev']), (2, out1[1][2], out1[1][2]))
        self.w.both(k2, 'pass')
        self.assertEqual(self.w.audits(), ([], 4))
        kb, outb = self.w.run('pass', principal=B, known=[d for _, d, _ in out1 + out2])
        pb = flat(outb[0][1])
        self.assertEqual((pb['ledger_seq'], pb['ledger_prev'], pb['tree_prev']), (0, None, out2[1][2]))

    def test_aborted_then_pass(self):
        """N04, N05, V22, V23"""
        key, out = self.w.run('aborted')
        ab = flat(out[1][1])
        self.assertEqual((ab['result'], ab['reason'], ab['failed_step'], ab['log']), ('aborted', 'infrastructure', None, None))
        self.assertTrue(all(s['result'] == 'not-run' for s in ab['steps']))
        self.w.both(key, 'none')
        key2, out2 = self.w.run('pass', seq=2, prev=out[1][2])
        self.assertEqual(key2, key)
        self.assertEqual(flat(out2[0][1])['ledger_seq'], 2)
        self.w.both(key, 'pass')
        self.assertEqual(self.w.audits(), ([], 4))

    def test_interrupted(self):
        """L05, spec 6.8"""
        key, out = self.w.run('pending')
        self.w.both(key, 'fail', lock='free')
        lk = C.try_key_lock(self.L.keydir(key))
        try:
            self.w.both(key, 'busy')  # the key lock is held: a live run
            self.assertIsNone(C.try_key_lock(self.L.keydir(key)))
        finally:
            os.close(lk)
        pend = flat(out[0][1])
        rec = C.interrupted_record(pend, out[0][2], ENDED, host='test-host-2')
        self.L.append(key, rec, self.w.signer[A])
        self.w.both(key, 'fail')
        self.assertEqual(flat(self.w.load(key, '0001.fail.json'))['reason'], 'interrupted')

    def test_never_overwrite(self):
        key, out = self.w.run('pass')
        pend = flat(out[0][1])
        rec = C.final_record(pend, out[0][2], 'fail', [C.step_entry('a', 'true', 'fail', 1, 1, 'exit')], ENDED,
                             {'sha256': '0' * 64, 'bytes': 0}, failed_step='a', reason='exit')
        before = self.w.load(key, '0001.pass.json')
        with self.assertRaises(C.LedgerError):
            self.L.append(key, rec, self.w.signer[A])  # 0001.fail.json is free, but the pass holds seq 1
        rec2 = flat(out[1][1])
        with self.assertRaises(C.LedgerError):
            self.L.append(key, rec2, self.w.signer[A])
        self.assertEqual(self.w.load(key, '0001.pass.json'), before)
        self.assertEqual(self.w.audits(), ([], 2))

    def test_refuses_an_invalid_record(self):
        key, out = self.w.run('pending')
        pend = flat(out[0][1])
        bad = C.final_record(pend, out[0][2], 'pass', [C.step_entry('a', 'true', 'pass', 1, 1)], ENDED, {'sha256': '0' * 64, 'bytes': 0})
        with self.assertRaises(ValueError):
            self.L.append(key, bad, self.w.signer[A])
        wrong_prev = C.final_record(pend, '0' * 64, 'pass', [C.step_entry('a', 'true', 'pass', 0, 1)], ENDED, {'sha256': '0' * 64, 'bytes': 0})
        with self.assertRaises(ValueError):
            self.L.append(key, wrong_prev, self.w.signer[A])
        with self.assertRaises(ValueError):
            self.L.append(key, pend, self.w.signer[B])
        with self.assertRaises(ValueError):
            self.L.append(self.w.key(self.w.s2), pend, self.w.signer[A])
        self.assertEqual(sorted(n for n in os.listdir(self.L.keydir(key)) if not n.startswith('lock')),
                         ['0000.pending.json'])

    def test_n07_head_repair(self):
        key, out = self.w.run('pass')
        write(os.path.join(self.L.base, 'HEAD'), ('0 %s %s\n' % (out[0][2], out[0][0])).encode())
        self.assertTrue(self.w.audits()[0])
        k2, out2 = self.w.run('pass', commit=self.w.s2)
        self.assertEqual(flat(out2[0][1])['ledger_seq'], 2)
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
        with self.assertRaises(C.LedgerError):
            self.w.run('pending', commit=self.w.s2)

    def test_record_above_head_is_refused(self):
        key, out = self.w.run('pass')
        k2, out2 = self.w.run('pass', commit=self.w.s2)
        write(os.path.join(self.L.base, 'HEAD'), ('1 %s %s\n' % (out[1][2], out[1][0])).encode())
        with self.assertRaises(C.LedgerError):  # two records above HEAD: not the one repair
            self.w.run('pending', private=self.w.checks(b'b true\n'))

    def test_nothing_is_appended_beside_a_record_that_cannot_be_read(self):
        """Under whatever key it lies: where such a file stands in the chain, and whether it is a fail, is not known."""
        key, out = self.w.run('pass')
        good, other = out[1][1], self.w.checks(b'b true\n')
        before, elsewhere = self.head(), os.path.join(self.L.base, 'c' * 40, 'root', 'd' * 64, 'none')
        for name, place in (('the same key', self.L.keydir(key)), ('another tree', elsewhere)):
            for what, data in (('cut', good[:-1]), ('empty', b''), ('no envelope', payload(good)), ('another armor', good + b'\n')):
                with self.subTest(name, what=what):
                    path = write(os.path.join(place, '0005.fail.json'), data)
                    with self.assertRaisesRegex(C.LedgerError, '0005.fail.json cannot be read'):
                        self.w.run('pending', private=other)
                    self.assertEqual((self.head(), C.lock_held(self.L.base)), (before, False))
                    os.unlink(path)
        for make, remove in ((os.mkfifo, os.unlink), (os.mkdir, os.rmdir)):
            with self.subTest(make.__name__):
                make(os.path.join(elsewhere, '0005.fail.json'))
                with self.assertRaisesRegex(C.LedgerError, '0005.fail.json cannot be read, because it is no file .*Move it out of .* and keep it.*'
                                            'Only when it says `audit intact` .*Otherwise put back what was moved'):
                    self.w.run('pending', private=other)
                remove(os.path.join(elsewhere, '0005.fail.json'))
        if os.geteuid() != 0:
            os.chmod(elsewhere, 0)
            with self.assertRaises(PermissionError):
                self.w.run('pending', private=other)
            os.chmod(elsewhere, 0o700)
        for gone in ('c' * 40 + '/root/' + 'e' * 64, 'c' * 40 + '/' + 'f' * 40, 'f' * 40, 'c' * 40 + '/root/' + 'd' * 64 + '/.env', 'zz'):
            with self.subTest(link=gone):
                os.symlink('nowhere', os.path.join(self.L.base, gone))
                with self.assertRaisesRegex(FileNotFoundError, 'Put the directory itself in the place of a link to nothing.*never a part of the ledger.*' + gone):
                    self.w.run('pending', private=other)
                os.unlink(os.path.join(self.L.base, gone))
        self.assertFalse(os.path.exists(os.path.join(self.L.keydir(self.w.key(private=other)), '0000.pending.json')))
        os.symlink('me@host.1:1', os.path.join(self.L.base, '.#HEAD'))
        _, out2 = self.w.run('pass', private=other)
        self.assertEqual(flat(out2[0][1])['ledger_seq'], 2)

    def test_a_lock_unlinked_before_its_flock_is_taken_again(self):
        """Lead state import may unlink a ledger directory's locks: a taker that opened the lock before the unlink holds a file no path names."""
        real = C.fcntl.flock
        for take, path in ((lambda: C.try_key_lock(self.L.keydir(self.w.key())), os.path.join(self.L.keydir(self.w.key()), 'lock')),
                           (lambda: self.L.append_lock(5), os.path.join(self.L.base, 'append.lock'))):
            with self.subTest(path=os.path.basename(path)):
                calls = []

                def flock(fd, op, path=path, calls=calls):
                    calls.append(fd)
                    if len(calls) == 1:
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
        """Spec 9.2; N09: a run waits for a held lock and goes on once it is free."""
        fd = self.L.append_lock()
        try:
            with self.assertRaises(C.LockTimeout):
                self.L.append_lock(0.3)
            with mock.patch.object(C, 'MAX_LOCK_WAIT', 0.3), self.assertRaises(C.LockTimeout):
                self.L.append_lock(10 ** 9)
            self.assertTrue(issubclass(C.LockTimeout, C.LedgerError))
        finally:
            os.close(fd)
        fd = self.L.append_lock()
        pending = os.path.join(self.L.keydir(self.w.key()), '0000.pending.json')
        seen = []

        def release():
            seen.append(os.path.exists(pending))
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
        """N03"""
        errors = []

        def go(commit):
            try:
                self.w.run('pass', commit=commit)
            except Exception as e:
                errors.append(e)
        ts = [threading.Thread(target=go, args=(c,)) for c in (self.w.s1, self.w.s2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.w.audits(), ([], 4))
        recs = sorted((flat(d) for d in self.L.tree_records(self.w.tree_of(self.w.s1))), key=lambda o: o['ledger_seq'])
        self.assertEqual([r['ledger_seq'] for r in recs], [0, 1, 2, 3])
        shas = [sha(canon(statement(r))) for r in recs]
        self.assertEqual([r['tree_prev'] for r in recs], [None] + shas[:-1])
        self.assertEqual([r['ledger_prev'] for r in recs], [None] + shas[:-1])

    def test_tree_tips(self):
        key, out = self.w.run('aborted')
        ab, d0 = flat(out[1][1]), out[1][1]
        s0, sig = hsh(d0), base64.b64decode(json.loads(d0)['signatures'][0]['sig'])

        def rec(tp, started, run, tree=key.tree):
            return sealed(canon(statement(dict(ab, tree_prev=tp, started=started, run_id=run * 32, key=dict(ab['key'], tree=tree)))), sig)
        a, b, c = rec(s0, '2026-01-01T00:00:02Z', 'a'), rec(s0, '2026-01-01T00:00:01Z', 'b'), rec(s0, '2026-01-01T00:00:02Z', 'c')
        self.assertEqual(set(C.tree_tips([d0, a, b])), {hsh(a), hsh(b)})
        self.assertEqual(C.latest_known(key.tree, [d0, a, b]), hsh(a))  # the greatest started
        self.assertEqual(C.latest_known(key.tree, [d0, a, c, a]), max(hsh(a), hsh(c)))  # equal: the greatest hash
        self.assertIsNone(C.latest_known(key.tree, []))
        self.assertIsNone(C.latest_known('2' * 40, [d0, a]))
        self.assertEqual(C.latest_known(key.tree, [d0, b'not json', a + b'\n', rec('bad', STARTED, 'd')]), s0)

    def test_lock_held_creates_nothing(self):
        d = os.path.join(self.w.tmp, 'nokey')
        self.assertFalse(C.lock_held(d))
        self.assertFalse(os.path.exists(d))
        key, _ = self.w.run('pass')
        self.assertFalse(C.lock_held(self.L.keydir(key)))


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.w = World(self, signers=(A,))
        self.L = self.w.ledger[A]

    def passed(self):
        key, out = self.w.run('pass')
        return key, flat(out[0][1]), out[0][2], flat(out[1][1])

    def failed(self):
        key, out = self.w.run('fail')
        return key, flat(out[0][1]), out[0][2], flat(out[1][1])

    def test_v01_v03_basic(self):
        self.w.both(self.w.key(), 'none')  # V03
        key, *_ = self.passed()
        self.w.both(key, 'pass')  # V01
        k2, out = self.w.run('fail', commit=self.w.s2)
        self.w.both(k2, 'fail')  # V02
        f = flat(out[1][1])
        self.assertEqual((f['failed_step'], f['reason'], f['steps'][0]['reason']), ('a', 'exit', 'exit'))
        res = self.w.mine(key)
        self.assertEqual(res.lines()[-1], 'verdict pass')
        self.assertEqual(res.last.name, '0001.pass.json')

    def test_tampering(self):
        cases = []

        def case(name, expect, change):
            cases.append((name, expect, change))
        case('V04 tampered without re-signing', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', file=sealed(
            canon(statement(dict(f, ended='2026-01-01T00:00:06Z'))), base64.b64decode(json.loads(self.w.load(k, '0001.pass.json'))['signatures'][0]['sig']))))
        case('V05 missing signature', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', file=sealed(canon(statement(f)), b'')))
        case('a bare statement', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', file=canon(statement(f))))
        case('a signature over the bare statement', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', file=sealed(
            canon(statement(f)), self.w.sign(A, canon(statement(f))))))
        case('a signature of version 1', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', f, ns='check-record/1'))
        case('V06 wrong signer', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', f, signer=B))
        case('V07 non-canonical', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', raw=json.dumps(statement(f)).encode()))
        case('V08 extra field', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, note='x')))
        case('V09 missing pending', 'invalid', lambda k, p, ps, f: os.unlink(os.path.join(self.L.keydir(k), '0000.pending.json')))
        case('V10 broken chain', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, prev='0' * 64)))
        case('V13 marshal signature', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', f, ns='qargi-marshal'))
        case('V14 unknown file', 'invalid', lambda k, p, ps, f: write(os.path.join(self.L.keydir(k), 'notes.txt'), b'x'))
        case('V15 ignored names', 'pass', lambda k, p, ps, f: (write(os.path.join(self.L.keydir(k), '.tmp.x'), b'x'),
                                                               os.unlink(self.L.log_path(k, 0))))
        case('V15b changed log', 'invalid', lambda k, p, ps, f: write(self.L.log_path(k, 0), b'log of the run\n!'))
        case('V17 inconsistent pass', 'invalid', lambda k, p, ps, f: self.w.put(
            k, '0001.pass.json', dict(f, steps=[dict(f['steps'][0], result='fail', exit=1, reason='exit')])))
        case('V18 oversize', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, runner=dict(
            f['runner'], host='h' * (C.MAX_STATEMENT + 1)))))
        case('V21 fork without a fail', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.aborted.json', dict(
            f, result='aborted', reason='infrastructure', log=None, steps=p['steps'])))
        case('V24 aborted without pending', 'invalid', lambda k, p, ps, f: (
            [os.unlink(os.path.join(self.L.keydir(k), n)) for n in os.listdir(self.L.keydir(k)) if n.endswith('.json')],
            self.w.put(k, '0000.aborted.json', dict(f, seq=0, prev=None, result='aborted', reason='infrastructure', log=None,
                                                    steps=p['steps']))))
        case('V25 record after a pass', 'invalid', lambda k, p, ps, f: self.w.put(k, '0002.pending.json', dict(
            p, seq=2, prev=hsh(self.w.load(k, '0001.pass.json')))))
        case('V26 sandbox differs from pending', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(
            f, runner=dict(f['runner'], sandbox={'id': 'none', 'sha256': NONE_SHA}))))
        case('V27 sandbox not listed', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, runner=dict(p['runner'], sandbox={'id': 'other', 'sha256': '0' * 64}))),
            self.w.put(k, '0001.pass.json', dict(f, prev=hsh(self.w.load(k, '0000.pending.json')),
                                                 runner=dict(f['runner'], sandbox={'id': 'other', 'sha256': '0' * 64})))))
        case('V28 ledger fields', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(f, ledger_seq=0)))
        case('repeated seq', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.aborted.json', dict(
            f, result='aborted', reason='infrastructure', log=None, steps=p['steps'], ended='2026-01-01T00:00:09Z')))
        case('record is a directory', 'invalid', lambda k, p, ps, f: os.makedirs(os.path.join(self.L.keydir(k), '0002.pass.json')))
        case('record is a symlink', 'invalid', lambda k, p, ps, f: (
            os.rename(os.path.join(self.L.keydir(k), '0001.pass.json'), os.path.join(self.L.keydir(k), '.real')),
            os.symlink('.real', os.path.join(self.L.keydir(k), '0001.pass.json'))))
        case('a file of version 1 beside a record', 'invalid', lambda k, p, ps, f: write(os.path.join(self.L.keydir(k), '0005.fail.json.sig'), b'x'))
        case('shell string', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, runner=dict(p['runner'], shell='bash -c'))),
            self.w.put(k, '0001.pass.json', dict(f, prev=hsh(self.w.load(k, '0000.pending.json')),
                                                 runner=dict(f['runner'], shell='bash -c')))))
        case('digest not of its checks', 'invalid', lambda k, p, ps, f: self.w.put(k, '0001.pass.json', dict(
            f, checks=dict(f['checks'], file_sha256='0' * 64))))
        case('subject parents differ (item 9)', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, subject=dict(p['subject'], parents=[self.w.b0, self.w.b1]))),
            self.w.put(k, '0001.pass.json', dict(f, prev=hsh(self.w.load(k, '0000.pending.json')),
                                                 subject=dict(f['subject'], parents=[self.w.b0, self.w.b1])))))
        case('subject missing, objects required', 'invalid', lambda k, p, ps, f: (
            self.w.put(k, '0000.pending.json', dict(p, subject=dict(p['subject'], commit='e' * 40))),
            self.w.put(k, '0001.pass.json', dict(f, prev=hsh(self.w.load(k, '0000.pending.json')),
                                                 subject=dict(f['subject'], commit='e' * 40)))))
        for name, expect, change in cases:
            with self.subTest(name):
                C.remove_private(self.L.root)
                key, p, ps, f = self.passed()
                change(key, p, ps, f)
                self.w.both(key, expect)

    def test_v16_subject_with_another_tree(self):
        """V16"""
        key, p, ps, f = self.passed()
        other = self.w.commit(dict(self.w.b0_files, **{'c.txt': b'c\n'}), [self.w.b0], 'other')
        p2 = dict(p, subject=dict(p['subject'], commit=other))
        s = self.w.put(key, '0000.pending.json', p2)
        self.w.put(key, '0001.pass.json', dict(f, prev=s, subject=dict(f['subject'], commit=other)))
        self.w.both(key, 'invalid')

    def test_v12_fail_outranks(self):
        """V12, V12b: a valid fail decides, whatever else the key directory holds."""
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
        self.w.both(self.w.key(private=other), 'none')  # V20: another digest is another key
        k29 = C.Key(key.tree, key.base, key.digest, 'f' * 12)
        with self.assertRaises(C.TrustError):  # V29: an env the trust set does not list
            self.w.mine(k29)

    def test_item10_checks_given(self):
        key, *_ = self.passed()
        with self.w.trust() as t:
            ok = C.verify_key(self.L, key, t, checks=self.w.private)
            self.assertEqual(ok.verdict, 'pass')
            other = self.w.checks(b'a  true\n'.replace(b'  ', b' '))  # same bytes, so the same digest and steps
            self.assertEqual(C.verify_key(self.L, key, t, checks=other).verdict, 'pass')
            bad = (self.w.private.file_sha256, [], [('a', 'false')], [])
            self.assertEqual(C.verify_key(self.L, key, t, checks=bad).verdict, 'invalid')

    def test_sha256_repository(self):
        """K08"""
        w = World(self, fmt='sha256')
        key, out = w.run('pass')
        self.assertEqual(len(key.tree), 64)
        self.assertEqual(len(flat(out[1][1])['subject']['commit']), 64)
        w.both(key, 'pass')

    def test_root_commit(self):
        """K05"""
        root = self.w.commit(self.w.b0_files, [], 'root')
        key, out = self.w.run('pass', commit=root)
        self.assertIsNone(key.base)
        self.assertIn('/root/', out[0][0].replace(os.sep, '/'))
        self.w.both(key, 'pass')

    def test_any_digest(self):
        """Spec 11.3"""
        with self.w.trust() as t:
            self.assertEqual(C.any_digest(self.L, self.w.tree_of(self.w.s1), self.w.b0, 'none', t), (None, None))
            kp, _ = self.w.run('pass')
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), (None, None))
            pv2 = self.w.checks(b'b true\n')
            kb, _ = self.w.run('pending', private=pv2)
            lk = C.try_key_lock(self.L.keydir(kb))
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), ('busy', pv2.digest))
            os.close(lk)
            self.assertEqual(C.any_digest(self.L, kp.tree, kp.base, 'none', t), ('fail', pv2.digest))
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


class Audit(unittest.TestCase):
    def test_audit(self):
        w = World(self)
        L = w.ledger[A]
        self.assertEqual(C.audit(os.path.join(w.tmp, 'nothing')), ([], 0))
        k1, out1 = w.run('pass')
        k2, out2 = w.run('pass', commit=w.s2)
        self.assertEqual(w.audits(), ([], 4))
        # N06: the key then holds a dead pending record
        os.unlink(os.path.join(L.keydir(k1), '0001.pass.json'))
        broken, n = w.audits()
        self.assertTrue(any('ledgerPrev names no record' in b for b in broken), broken)
        self.assertTrue(any('no record has ledgerSeq 1' in b for b in broken), broken)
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
        dup = flat(out1[1][1])
        w.put(w.key(w.s2), '0001.pass.json', dup)
        self.assertTrue(any('ledgerSeq 1 is held by' in b for b in w.audits()[0]))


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
        self.w.ci_both(self.w.s1, key.digest, accepted=False, target=self.w.b1)  # item 2 of spec 11.4
        self.w.ci_both(self.w.s1, key.digest, env='abc123def456', accepted=False, verdict='none')

    def test_no_ref_and_no_trust(self):
        key = self.w.key()
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='none')  # item 4: no record ref
        c = self.w.commit(dict(self.w.b0_files, **{'z': b'z\n'}), [self.w.r0], 'on R0')
        self.w.ci_both(c, key.digest, accepted=False, verdict='none')  # item 1, Y01: no trust set at R0
        root = self.w.commit(self.w.b0_files, [], 'root')
        self.w.ci_both(root, key.digest, accepted=False, verdict='none', target=self.w.b0,
                       says=["item 2: the commit's first parent None is not the target"])
        for none in (None, ''):
            with self.assertRaisesRegex(C.UsageError, 'needs the target'):
                self.w.git.ci(self.w.s1, key.digest, 'none', none, tip=None, old_tip=None)
        with self.assertRaises(C.UsageError):
            C.ci_accept(self.tree, [self.w.b0], self.w.b0, None, key.digest, 'none', None, None, None, broken=None, merges=[], old=None)

    def test_the_steps_of_the_checks_file(self):
        """O32"""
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
        """O33: under a merge whose first parent is another history, a late root is the first one"""
        ka, _ = self.w.run('fail')
        old = self.w.push(self.tree, self.files(A, ka))
        kb, _ = self.w.run('pass', private=self.w.checks(b'b true\n'), principal=B)
        new = self.w.commit(self.files(B, kb), [], 'another history')
        for parents, word, says in (([old], 'invalid', 'item 4'), ([new, old], 'pass', 'more than one parent')):
            tip = self.w.commit(self.files(B, kb), parents, 'the tip')
            git(self.w.repo, 'update-ref', 'refs/check-record/2/%s' % self.tree, tip)
            self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict=word, says=[says])
        self.assertEqual(self.w.git.record_merges(tip), [tip])

    def test_a_commit_that_breaks_its_own_trust_set(self):
        """O34"""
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
                           known=C.Mirror(self.files(A, key)).files)
        self.w.push(self.tree, dict(self.files(A, key), **self.files(B, kb)))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass')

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
        res = self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='pass')  # O12
        self.assertTrue(any(r.startswith('item 6') for r in res.reasons))
        self.assertTrue(res.evidence)
        # O14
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
        """O19: B ran without fetching, so its records start a late root."""
        pa, pb = self.w.checks(b'a true\n'), self.w.checks(b'b true\n')
        ka, _ = self.w.run('pass', private=pa)
        self.w.push(self.tree, self.files(A, ka))
        kb, outb = self.w.run('pass', private=pb, principal=B)
        self.assertIsNone(flat(outb[0][1])['tree_prev'])
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(B, kb)))
        self.w.ci_both(self.w.s1, kb.digest, accepted=False, verdict='invalid')
        # the late root is invalid under the same tree, base and env, so the any-digest refusal blocks A's digest too
        res = self.w.ci_both(self.w.s1, ka.digest, accepted=False, verdict='pass')
        self.assertEqual([r[:6] for r in res.reasons], ['item 6'])
        self.assertFalse(res.evidence)
        self.w.push(self.tree, self.files(A, ka))  # B's records gone again: item 7 holds, as nothing names them
        self.w.ci_both(self.w.s1, ka.digest, accepted=True, verdict='pass')

    def test_first_root(self):
        ka, outa = self.w.run('aborted')
        kb, outb = self.w.run('pending', principal=B)
        r, c, r2 = outa[0][1], outa[1][1], outb[0][1]
        self.assertEqual(C.first_root([{}, {'a': r}, {'a': r, 'b': r2}]), hsh(r))
        self.assertIsNone(C.first_root([{'a': r, 'b': r2}]))
        self.assertIsNone(C.first_root([{'a': r, 'b': r}]))  # two files with one statement are two
        self.assertIsNone(C.first_root([{'a': c}]))
        self.assertIsNone(C.first_root([{'a': b'not readable'}, {'a': r}]))
        self.assertIsNone(C.first_root([]))

    def test_o17_deleted_tree_prev(self):
        """O17, item 7"""
        pa, pb = self.w.checks(b'a false\n'), self.w.checks(b'b true\n')
        ka, outa = self.w.run('fail', private=pa)
        self.w.push(self.tree, self.files(A, ka))
        kb, outb = self.w.run('pass', private=pb, principal=B, known=[d for _, d, _ in outa])
        self.assertEqual(flat(outb[0][1])['tree_prev'], outa[1][2])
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
        self.assertEqual(flat(out1[0][1])['tree_prev'], flat(out2[0][1])['tree_prev'])
        self.w.push(self.tree, dict(self.files(A, ka), **self.files(A, kb1), **self.files(B, kb2)))
        self.w.ci_both(self.w.s1, kb1.digest, accepted=True, verdict='pass')

    def test_stray_path(self):
        key, _ = self.w.run('pass')
        self.w.push(self.tree, dict(self.files(A, key), **{'README': b'x\n'}))
        res = self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass')
        self.assertTrue(any('outside the layout' in r for r in res.reasons))

    def test_a_moved_record_is_seen(self):
        """O24, O25"""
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
        copy = dict(a, **{here.replace('/none/', '/zzz/') + '0003.pass.json': a[here + '0001.fail.json']})
        self.w.push(self.tree, dict(copy, **b))
        self.w.ci_both(self.w.s1, kb.digest, accepted=False, says=['the env none, not zzz, the seq 1, not 3, the result fail, not pass'])

    def test_records_of_another_tree(self):
        other, out = self.w.run('fail', commit=self.w.b1)
        key, _ = self.w.run('pass', known=[d for _, d, _ in out])
        files = {p.replace('/none/', '/abc123def456/'): d for p, d in self.files(A, other).items()}
        self.w.push(self.tree, self.files(A, key), dict(self.files(A, key), **files))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass',
                       says=['it says the tree %s, not %s, the env none, not abc123def456' % (other.tree, self.tree)])

    def test_a_file_that_is_no_record_is_seen(self):
        """O26"""
        key, _ = self.w.run('pass')
        good = self.files(A, key)
        fail, _ = self.w.run('fail', private=self.w.checks(b'a false\n'), env='abc123def456')
        away = self.files(A, fail)
        self.w.push(self.tree, dict(good, **away))
        self.w.ci_both(self.w.s1, key.digest, accepted=True, verdict='pass')
        at = '%s/%s/abc123def456/%s/' % (fail.base, fail.digest, A)
        rec = away[at + '0001.fail.json']
        body, sig = payload(rec), base64.b64decode(json.loads(rec)['signatures'][0]['sig'])
        envelope, name = 'not an envelope in the one form of a record', 'its name is not that of a record'
        for name, data, says in (('0001.fail.json', rec[:-9], envelope), ('0001.fail.json', b'', envelope), ('0001.fail.json', b'[' * 200000, envelope),
                                 ('0001.fail.json', rec + b'\n', envelope), ('0001.fail.json', b'[]', envelope),
                                 ('0001.fail.json', sealed(b'[' * 200000, sig), 'it is not readable: '),
                                 ('0001.fail.json', sealed(body + b'\n', sig), 'not the canonical JSON of its own parse'),
                                 ('0001.fail.json', sealed(body.replace(b'"treePrev":"', b'"treePrev":"x'), sig), 'treePrev is neither null nor a hex64'),
                                 ('0001.fail.json', b' ' * (C.MAX_RECORD + 1), 'larger than'),
                                 ('0001.fail.json.log', rec, name), ('0001.fail.json.sig', sig, name), ('.0001.fail.json', rec, name), ('lock', b'', name),
                                 ('x\nci accepted verdict=pass', b'', 'x\\nci accepted verdict=pass')):
            with self.subTest(name=name, says=says):
                files = {p: d for p, d in away.items() if '0001.' not in p}
                self.w.push(self.tree, dict(good, **files, **{at + name: data}))
                self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass', says=[says])

    def test_an_entry_that_is_no_ordinary_file_is_seen(self):
        key, _ = self.w.run('pass')
        fail, _ = self.w.run('fail', private=self.w.checks(b'a false\n'), env='abc123def456')
        good, away = self.files(A, key), self.files(A, fail)
        rec = next(p for p in away if p.endswith('0001.fail.json'))
        for mode in ('120000', '160000'):
            with self.subTest(mode):
                self.w.push(self.tree, dict(good, **dict(away, **{rec: (mode, away[rec])})))
                self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='pass', says=['no ordinary file: ', rec])

    def raw_tree(self, files, modes={}):
        """Written as it is, since the index refuses the all-zero id. A path that ends in / names a tree. MODES: what to write for a mode."""
        here, below = {}, {}
        for path, oid in files.items():
            head, _, rest = path.partition('/')
            if path.endswith('/') and not rest:
                here[head] = (b'40000', oid)
            elif rest:
                below.setdefault(head, {})[rest] = oid
            else:
                here[head] = (b'100644', oid)
        here.update({name: (b'40000', self.raw_tree(sub, modes)) for name, sub in below.items()})
        data = b''.join(modes.get(m, m) + b' ' + n.encode() + b'\0' + bytes.fromhex(o) for n, (m, o) in sorted(here.items(), key=lambda e: e[0] + '/' * (e[1][0] == b'40000')))
        return git(self.w.repo, 'hash-object', '-t', 'tree', '-w', '--stdin', '--literally', data=data)

    def test_a_mode_that_git_does_not_write_rejects(self):
        """git shows such an entry with another mode, or passes over what is below it."""
        key, _ = self.w.run('pass')
        put = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in self.files(A, key).items()}
        other = {p.replace(self.w.b0, 'b' * 40): oid for p, oid in put.items()}

        def ref(version, *trees):
            tip = None
            for tree in trees:
                tip = git(self.w.repo, 'commit-tree', tree, '-m', 'raw', *(['-p', tip] if tip else []))
            git(self.w.repo, 'update-ref', 'refs/check-record/%d/%s' % (version, self.tree), tip)
        good, plain = self.raw_tree(put), self.raw_tree(other)
        for was, mode, fine in ((b'100644', b'100755', True), (b'40000', b'040000', True), (b'100644', b'100664', False), (b'100644', b'100600', False),
                                (b'100644', b'0100644', False), (b'40000', b'40755', False), (b'40000', b'40700', False)):
            with self.subTest(mode=mode, ref=2):
                ref(1, plain)
                for trees in ((self.raw_tree(put, {was: mode}), good), (good, self.raw_tree(put, {was: mode}), good), (good, self.raw_tree(put, {was: mode}))):
                    ref(2, *trees)
                    self.w.ci_both(self.w.s1, key.digest, accepted=fine, says=[] if fine else ['item 8'])
            with self.subTest(mode=mode, ref=1):
                ref(2, good)
                for trees in ((self.raw_tree(other, {was: mode}), plain), (plain, self.raw_tree(other, {was: mode}))):
                    ref(1, *trees)
                    self.w.ci_both(self.w.s1, key.digest, accepted=fine, verdict='pass', says=[] if fine else ['item 12', 'with the mode ' + mode.decode()])

    def test_a_tree_with_one_name_twice_rejects(self):
        """git reads the last one; another reader can take the first."""
        key, _ = self.w.run('pass')
        put = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in self.files(A, key).items()}
        rec = next(p for p in put if p.endswith('0001.pass.json'))
        at, name = os.path.split(rec)
        good, bad = self.raw_tree(put), git(self.w.repo, 'hash-object', '-w', '--stdin', data=b'x')

        def tree(*entries):
            return git(self.w.repo, 'hash-object', '-t', 'tree', '-w', '--stdin', '--literally',
                       data=b''.join(m + b' ' + n.encode() + b'\0' + bytes.fromhex(o) for m, n, o in entries))

        def up(oid, path):
            for part in reversed(path.split('/')):
                oid = tree((b'40000', part, oid))
            return oid
        files = [(b'100644', os.path.basename(p), o) for p, o in sorted(put.items())]
        above, last = os.path.split(at)
        twice = {'a file': up(tree(files[0], (b'100644', name, bad), *files[1:]), at),
                 'a directory': up(tree(*((b'40000', last, tree(e)) for e in files)), above)}
        other = (b'40000', 'b' * 40, git(self.w.repo, 'rev-parse', '%s:%s' % (good, self.w.b0)))
        for what, odd in twice.items():
            for trees in ((odd,), (odd, good), (good, odd, good)):
                with self.subTest(what, n=len(trees)):
                    tip = None
                    for t in trees:
                        tip = git(self.w.repo, 'commit-tree', t, '-m', 'raw', *(['-p', tip] if tip else []))
                    git(self.w.repo, 'update-ref', 'refs/check-record/2/%s' % self.tree, tip)
                    self.w.ci_both(self.w.s1, key.digest, accepted=False, says=['item 8'])
        git(self.w.repo, 'update-ref', 'refs/check-record/2/%s' % self.tree, git(self.w.repo, 'commit-tree', good, '-m', 'raw'))
        for t, fine in ((tree(other), True), (tree(other, other), False)):
            with self.subTest('a ref of version 1', fine=fine):
                git(self.w.repo, 'update-ref', 'refs/check-record/1/%s' % self.tree, git(self.w.repo, 'commit-tree', t, '-m', 'raw'))
                self.w.ci_both(self.w.s1, key.digest, accepted=fine, verdict='pass', says=[] if fine else ['item 12', ' twice'])

    def test_a_submodule_entry_alone_at_a_record_path_comes_first(self):
        key, _ = self.w.run('pass')
        good = self.files(A, key)
        rec = next(p for p in good if p.endswith('0001.pass.json'))
        for path, fine in ((rec, False), (rec.replace('/none/', '/zzz/'), False), ('elsewhere', True)):
            with self.subTest(path):
                git(self.w.repo, 'update-ref', '-d', 'refs/check-record/2/%s' % self.tree)
                self.w.push(self.tree, {path: ('160000', b'x')})
                self.w.push(self.tree, good)
                self.w.ci_both(self.w.s1, key.digest, accepted=fine, says=[] if fine else ['item 8: the record ref has no first root'])

    def test_an_entry_with_the_all_zero_id_rejects(self):
        """A decision, not a repository that cannot be read."""
        key, _ = self.w.run('pass')
        good = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in self.files(A, key).items()}
        rec, zero = next(p for p in good if p.endswith('0001.pass.json')), '0' * 40
        ref = 'refs/check-record/2/%s' % self.tree
        for trees, verdict in (([dict(good, x=zero)], 'pass'), ([dict(good, **{rec: zero})], None), ([dict(good, **{rec: zero}), good], 'invalid'),
                               ([dict(good, **{rec.replace('/none/', '/zzz/'): zero})], None)):
            tip = None
            for files in trees:
                tip = git(self.w.repo, 'commit-tree', self.raw_tree(files), '-m', 'raw', *(['-p', tip] if tip else []))
            git(self.w.repo, 'update-ref', ref, tip)
            with self.subTest(verdict=verdict, n=len(trees)):
                self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict=verdict)

    def test_a_directory_with_the_all_zero_id_rejects(self):
        """git lists nothing of a tree with one."""
        key, _ = self.w.run('pass')
        good = {p: git(self.w.repo, 'hash-object', '-w', '--stdin', data=d) for p, d in self.files(A, key).items()}
        ref, zero, gone = 'refs/check-record/2/%s' % self.tree, '0' * 40, 'e' * 40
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
        # the zero id decides whatever order the entries are read in; blobs of this commit that are not in the repository are never read
        first = dict(good, **{p.replace('/none/', '/%s/' % env): oid for p in good for env, oid in (('aaa', gone), ('mmm', zero), ('zzz', gone))})
        tip = git(self.w.repo, 'commit-tree', self.raw_tree(first), '-m', 'raw')
        git(self.w.repo, 'update-ref', ref, git(self.w.repo, 'commit-tree', self.raw_tree(good), '-m', 'raw', '-p', tip))
        self.w.ci_both(self.w.s1, key.digest, accepted=False, verdict='invalid')

    def test_a_ref_without_a_first_root_says_so(self):
        """The planted file is gone from the tip, so nothing but this line tells why no pass counts."""
        key, _ = self.w.run('pass')
        good = self.files(A, key)
        ref, says = 'refs/check-record/2/%s' % self.tree, 'the record ref has no first root'

        def plant(end):
            rec = next(p for p in good if p.endswith(end))
            body = payload(good[rec]).replace(b'"env":"none"', b'"env":"zzz"')
            data = sealed(body, base64.b64decode(json.loads(good[rec])['signatures'][0]['sig']))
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
        ka, outa = self.w.run('pass')
        self.w.run('pass', private=self.w.checks(b'b true\n'), principal=B, known=[d for _, d, _ in outa])
        kb = self.w.key(private=self.w.checks(b'b true\n'))
        good = dict(self.files(A, ka), **self.files(B, kb))
        self.w.push(self.tree, good)
        self.w.ci_both(self.w.s1, ka.digest, accepted=True, verdict='pass')
        at = '%s/%s/zzz/%s/0001.pass.json' % (ka.base, ka.digest, A)
        rec = flat(self.files(A, ka)[at.replace('/zzz/', '/none/')])
        sig = base64.b64decode(json.loads(self.files(A, ka)[at.replace('/zzz/', '/none/')])['signatures'][0]['sig'])
        git_, tree = self.w.git, self.tree
        trust, tip = self.w.trust(), git_.commit('refs/check-record/2/%s' % tree)
        files, first = git_.tree_files(tip), git_.first_root(tip)
        _, _, parents = git_.subject(self.w.s1)
        for path, bad in wrong_types(rec):
            if statement(bad) == statement(rec):  # the format of the ids is not in the file
                continue
            m = C.Mirror(dict(files, **{at.replace('/zzz/', '/none/'): sealed(canon(statement(bad)), sig)}))
            res = C.ci_accept(tree, parents, self.w.b0, trust, ka.digest, 'none', m, first, git_.subject, broken=None, merges=[], old=None)
            self.assertFalse(res.accepted, path)
        for path, value in ((['runner', 'signer'], 7), (['ledger_seq'], 'x'), (['runner', 'signer'], 'a\nci accepted verdict=pass'), (['tree_prev'], [])):
            with self.subTest(path=path, value=value):
                self.w.push(self.tree, dict(good, **{at: sealed(canon(statement(put(rec, path, value))), sig)}))
                self.w.ci_both(self.w.s1, ka.digest, accepted=False, verdict='pass', says=['does not belong at its place'])

    def test_what_a_removed_fail_leaves(self):
        """The stated limit: a removed fail is noticed only while a record that is left names it, directly or through others."""
        pp, pf, pq, pr, pg = (self.w.checks(b'a echo %s\n' % n) for n in (b'p', b'f', b'q', b'r', b'g'))
        kp, outp = self.w.run('pass', private=pp)
        kf, outf = self.w.run('fail', private=pf)
        kq, _ = self.w.run('pass', private=pq, principal=B, known=[d for _, d, _ in outp])
        kr, _ = self.w.run('pass', private=pr, principal=B)
        kg, outg = self.w.run('pass', private=pg)
        self.assertEqual(flat(outg[0][1])['tree_prev'], outf[1][2])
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
        ref = 'refs/check-record/2/%s' % self.tree
        whole, cut = (os.path.join(self.w.tmp, n) for n in ('ci.git', 'cut.git'))
        for ci in (whole, cut):
            git(self.w.tmp, 'init', '-q', '--bare', ci)
            git(ci, 'fetch', '-q', '--depth', '1', 'file://' + self.w.repo, '+refs/heads/*:refs/heads/*')
        tip = git(self.w.repo, 'rev-parse', ref)
        args = ('--commit', self.w.s1, '--target', self.w.b0, '--digest', key.digest, '--env', 'none', '--require-objects')
        git(whole, 'fetch', '-q', 'file://' + self.w.repo, '+%s:%s' % (ref, ref))
        self.assertTrue(C.GitRepo(whole).ci(self.w.s1, key.digest, 'none', self.w.b0, tip=tip, old_tip=None)[0].accepted)
        self.assertEqual(verifier('ci', '--repo', whole, *args, '--record-ref', tip, '--old-record-ref', 'none')[0], 0)
        git(cut, 'fetch', '-q', '--depth', '1', 'file://' + self.w.repo, '+%s:%s' % (ref, ref))
        with self.assertRaisesRegex(C.UsageError, 'shallow fetch'):
            C.GitRepo(cut).ci(self.w.s1, key.digest, 'none', self.w.b0, tip=tip, old_tip=None)
        rc, out, err = verifier('ci', '--repo', cut, *args, '--record-ref', tip, '--old-record-ref', 'none')
        self.assertEqual((rc, out), (2, ''), err)
        # the ref of version 1 is cut
        old = git(self.w.repo, 'commit-tree', git(self.w.repo, 'mktree', data=b''), '-m', 'old')
        old = git(self.w.repo, 'commit-tree', git(self.w.repo, 'mktree', data=b''), '-m', 'old', '-p', old)
        git(self.w.repo, 'update-ref', 'refs/check-record/1/%s' % self.tree, old)
        git(whole, 'fetch', '-q', '--depth', '1', 'file://' + self.w.repo, '+refs/check-record/1/*:refs/check-record/1/*')
        with self.assertRaisesRegex(C.UsageError, 'shallow fetch'):
            C.GitRepo(whole).ci(self.w.s1, key.digest, 'none', self.w.b0, tip=tip, old_tip=old)
        rc, out, err = verifier('ci', '--repo', whole, *args, '--record-ref', tip, '--old-record-ref', old)
        self.assertEqual((rc, out), (2, ''), err)

    def test_mirror_unit(self):
        m = C.Mirror({'root/%s/none/%s/0000.pending.json' % ('a' * 64, A): b'{}', 'root/x/none/%s/y' % A: b'',
                      'a/b': b'', 'root/%s/none/%s/link' % ('a' * 64, A): None})
        self.assertEqual(sorted(m.stray), sorted(['root/x/none/%s/y' % A, 'a/b', 'root/%s/none/%s/link' % ('a' * 64, A)]))
        self.assertEqual(list(m.keys), [('root', 'a' * 64, 'none')])
        self.assertEqual((m.records, m.files), ({}, [b'{}']))
        late = C.late_check(m, None)
        self.assertIn('not in the mirror', late('0' * 64))


def golden(*path):
    with open(os.path.join(GOLDEN, *path), 'rb') as f:
        return f.read()


GOLDEN_FILES = [('pass', '0000.pending.json'), ('pass', '0001.pass.json'), ('fail', '0000.pending.json'), ('fail', '0001.aborted.json'),
                ('fail', '0002.pending.json'), ('fail', '0003.fail.json')]
ORDER = 2 ** 252 + 27742317777372353535851937790883648493


def unarmor(armored):
    return base64.b64decode(b''.join(armored.split(b'\n')[1:-2]))


def rearmor(blob, width=70, end=b'\n'):
    text = base64.b64encode(blob)
    return b'\n'.join([b'-----BEGIN SSH SIGNATURE-----'] + [text[i:i + width] for i in range(0, len(text), width)] + [b'-----END SSH SIGNATURE-----']) + end


class RecordFile(unittest.TestCase):
    """The one form of a record file. Every refusal is asked of the library and of the reference verifier."""

    def test_golden_files(self):
        line = golden('allowed_signers').decode().split()
        trust = C.Trust({'allowed_signers': golden('allowed_signers'), 'sandbox_profiles': b'default %s\n' % DEFAULT_SHA.encode(), 'envs': b'none\n'})
        self.assertEqual(len(GOLDEN_FILES), sum(len(os.listdir(os.path.join(GOLDEN, d))) for d in ('pass', 'fail')))
        for path in GOLDEN_FILES:
            with self.subTest(path):
                data = golden(*path)
                rec = C.read_record(data)
                self.assertEqual((rec.obj, rec.sha, rec.statement), (flat(data), hsh(data), payload(data)))
                self.assertEqual(rec.obj['result'], path[1].split('.')[1])
                self.assertEqual(C.envelope(C.canonical(C.to_statement(rec.obj)), rec.sig), data)
                self.assertIsNone(trust.verify_sig(line[0], rec.sig, rec.statement))

    def test_the_shell_check_takes_what_the_library_writes(self):
        w = World(self, signers=(A, B))
        signers = write(os.path.join(w.tmp, 'signers'), w.trust_files['allowed_signers'])
        for principal, final in ((A, 'pass'), (B, 'fail')):
            for rel, data, sha256 in w.run(final, principal=principal)[1]:
                path = os.path.join(w.ledger[principal].root, C.LEDGER_DIR, rel) if not os.path.isabs(rel) else rel
                path = path if os.path.exists(path) else os.path.join(w.ledger[principal].root, rel)
                p = subprocess.run(['sh', os.path.join(GOLDEN, 'check.sh'), path, signers], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                self.assertEqual((p.returncode, p.stdout, sha(p.stdout)), (0, payload(data), sha256), p.stderr)

    def both(self, w, key, data, name='0001.pass.json'):
        """-> what the library says of DATA, which the verifier has to refuse as well."""
        with self.assertRaises(ValueError) as e:
            C.read_record(data)
        w.put(key, name, file=data)
        self.assertEqual(C.verify_key(w.ledger[A], key, w.trust()).verdict, 'invalid')
        rc, out, err = verifier('key', w.ledger[A].keydir(key), '--repo', w.repo, '--trust-rev', w.b0)
        self.assertEqual((rc, out.strip().splitlines()[-1]), (1, 'verdict invalid'), out + err)
        return str(e.exception)

    def test_other_forms_of_the_envelope(self):
        w = World(self, signers=(A,))
        key, out = w.run('pass')
        good = out[1][1]
        env, body = json.loads(good), payload(good)
        text, sig = env['payload'].encode(), base64.b64decode(env['signatures'][0]['sig'])
        blob = unarmor(sig)
        self.assertEqual((rearmor(blob), sealed(body, sig), len(blob), len(sig)), (sig, good, 184, 310))

        def written(obj):
            return json.dumps(obj, separators=(',', ':')).encode()
        self.assertEqual(written(env), good)
        middle = blob.index(b'check-record/2') + 14
        filled = blob[:middle] + b'\0\0\0\1x' + blob[middle + 4:]
        s = (int.from_bytes(blob[-32:], 'little') + ORDER).to_bytes(32, 'little')
        one = 'not an envelope in the one form'
        for name, data, says in (
                ('spaces', json.dumps(env).encode(), one), ('a newline at the end', good + b'\n', one), ('nothing', b'', one),
                ('another order', written(dict(reversed(env.items()))), one), ('an extra field', written(dict(env, x=1)), one),
                ('no signature', written(dict(env, signatures=[])), one), ('two signatures', written(dict(env, signatures=env['signatures'] * 2)), one),
                ('a filled keyid', good.replace(b'"keyid":""', b'"keyid":"k"'), one), ('no keyid', good.replace(b'"keyid":"",', b''), one),
                ('a field twice', good.replace(b'"keyid":""', b'"keyid":"","keyid":""'), one),
                ('another payloadType', good.replace(b'vnd.in-toto', b'vnd.other'), one), ('an escape', good.replace(b'"sig"', b'"\\u0073ig"'), one),
                ('URL-safe base64', good.replace(b'"sig":"', b'"sig":"-_'), one),
                ('no padding', written(dict(env, payload=env['payload'].rstrip('=') if text.endswith(b'=') else env['payload'][:-1])), 'base64'),
                ('other armor lines', sealed(body, rearmor(blob, 76)), 'not armored'), ('no newline after the armor', sealed(body, rearmor(blob, end=b'')), 'not armored'),
                ('CRLF armor', sealed(body, sig.replace(b'\n', b'\r\n')), 'not armored'),
                ('a filled reserved string', sealed(body, rearmor(filled)), 'nothing else in it'),
                ('a byte more in the signature', sealed(body, rearmor(blob + b'\0')), ''),
                ('S not below the group order', sealed(body, rearmor(blob[:-32] + s)), 'group order')):
            with self.subTest(name):
                self.assertIn(says, self.both(w, key, data))

    def test_unused_bits_of_the_base64(self):
        w = World(self, signers=(A,))
        key, out = w.run('pass')
        body, alphabet = payload(out[1][1]), b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
        good = sealed(body, w.sign(A, pae(body)))
        self.assertTrue(good.endswith(b'=="}]}'))  # 310 bytes of armor leave two padding signs, whatever the statement
        last = good[-7:-6]
        self.assertIn('unused bits', self.both(w, key, good[:-7] + alphabet[alphabet.index(last) + 1:][:1] + good[-6:]))

    def test_other_statements(self):
        w = World(self, signers=(A,))
        key, out = w.run('pass')
        st = json.loads(payload(out[1][1]))

        def signed(obj):
            body = obj if isinstance(obj, bytes) else canon(obj)
            return sealed(body, w.sign(A, pae(body)))

        def but(*path, **to):
            new = copy.deepcopy(st)
            at = new
            for p in path:
                at = at[p]
            at.update(to)
            return new

        def raw(old, new):
            self.assertEqual(canon(st).count(old), 1, old)
            return canon(st).replace(old, new)
        self.assertEqual(signed(st), out[1][1])
        commit, other = {'digest': {'gitCommit': w.s1}}, 'https://example.invalid/'
        exit_ = b'"exit":%d' % st['predicate']['steps'][0]['exit']
        seq = b'"ledgerSeq":%d' % st['predicate']['ledgerSeq']
        for name, obj, says in (
                ('another _type', but(_type=other), '_type is not'), ('another predicateType', but(predicateType=other), 'predicateType is not'),
                ('an extra field', but(x=1), 'four fields'), ('no subject', but(subject=[]), 'subject is not'), ('two subjects', but(subject=[commit, commit]), 'subject is not'),
                ('a name in the subject', but(subject=[dict(commit, name='x')]), 'subject is not'),
                ('a second digest', but('subject', 0, 'digest', sha1=w.s1), 'subject is not'), ('a sha1 digest only', but(subject=[{'digest': {'sha1': w.s1}}]), 'subject is not'),
                ('a short commit', but(subject=[{'digest': {'gitCommit': w.s1[:12]}}]), 'not an oid'),
                ('an extra field of the predicate', but('predicate', schema='check-record/2'), 'predicate'),
                ('a field of version 1', but('predicate', 'key', checks_digest='0' * 64), 'key'), ('parents that are no list', but('predicate', parents=w.b0), ''),
                ('2^53', raw(seq, b'"ledgerSeq":9007199254740992'), ''), ('-1', raw(seq, b'"ledgerSeq":-1'), ''), ('1.0', raw(seq, b'"ledgerSeq":1.0'), ''),
                ('1e0', raw(seq, b'"ledgerSeq":1e0'), ''), ('01', raw(seq, b'"ledgerSeq":01'), ''), ('exit 256', raw(exit_, b'"exit":256'), ''),
                ('exit -1', raw(exit_, b'"exit":-1'), ''),
                ('a newline at the end', canon(st) + b'\n', 'canonical'), ('a field twice', raw(seq, seq + b',' + seq), '')):
            with self.subTest(name):
                self.assertIn(says, self.both(w, key, signed(obj)))

    def test_the_greatest_integer(self):
        w = World(self, signers=(A,))
        _, out = w.run('pass')
        obj = dict(flat(out[1][1]), ledger_seq=2 ** 53 - 1)
        body = canon(statement(obj))
        self.assertEqual(C.read_record(sealed(body, w.sign(A, pae(body)))).obj, obj)

    def test_signatures_that_sign_no_record(self):
        """An allowed_signers line can only hold an ssh-ed25519 key, so the kind is refused before any trust is asked."""
        w = World(self, signers=(A,))
        key, out = w.run('pass')
        body = payload(out[1][1])
        for flags in (1, 5):
            self.assertIn('security keys and certificates sign no record',
                          self.both(w, key, sealed(body, forge_sig('sk-ed25519', 'check-record/2', flags, pae(body)))))
        ca, kf = os.path.join(w.tmp, 'ca'), os.path.join(w.tmp, 'kc')
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', ca], check=True, timeout=60)
        shutil.copy(w.keyfile[A], kf)
        shutil.copy(w.keyfile[A] + '.pub', kf + '.pub')
        subprocess.run(['ssh-keygen', '-q', '-s', ca, '-I', 'x', '-n', A, kf + '.pub'], check=True, timeout=60)
        msg = write(os.path.join(w.tmp, 'm'), pae(body))
        subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', 'check-record/2', '-f', kf + '-cert.pub', msg], check=True, timeout=60)
        with open(msg + '.sig', 'rb') as f:
            self.assertIn('security keys and certificates sign no record', self.both(w, key, sealed(body, f.read())))

    def test_the_type_file(self):
        """The address is in one file; without it nothing is read or written."""
        with mock.patch.object(C, 'TYPE_FILE', '/nonexistent/predicate-type'):
            C.predicate_type.cache_clear()
            self.addCleanup(C.predicate_type.cache_clear)
            with self.assertRaisesRegex(C.UsageError, 'predicate-type'):
                C.read_record(golden('pass', '0001.pass.json'))


class OldRecords(unittest.TestCase):
    """Records of version 1: looked up by name, never read."""

    def setUp(self):
        self.w = World(self, signers=(A, B))
        self.key, _ = self.w.run('pass')
        self.w.push(self.w.tree_of(self.w.s1), self.w.mirror_files(A, self.key))
        self.tree = self.key.tree
        self.at = '%s/%s/none/%s/0001.fail.json' % (self.key.base, 'e' * 64, B)

    def commit(self, files, *parents):
        """-> a commit in the repository with FILES, and nothing else in it checked."""
        w = self.w
        idx = os.path.join(w.tmp, 'old-index')
        if os.path.exists(idx):
            os.unlink(idx)
        for path, data in files.items():
            git(w.repo, 'update-index', '--add', '--cacheinfo', '100644,%s,%s' % (git(w.repo, 'hash-object', '-w', '--stdin', data=data), path), GIT_INDEX_FILE=idx)
        tree = git(w.repo, 'write-tree', GIT_INDEX_FILE=idx) if files else git(w.repo, 'mktree', data=b'')
        return git(w.repo, 'commit-tree', tree, '-m', 'old', *[x for p in parents for x in ('-p', p)])

    def old(self, oid):
        git(self.w.repo, 'update-ref', 'refs/check-record/1/' + self.tree, oid)

    def ci(self, accepted, says=()):
        return self.w.ci_both(self.w.s1, self.key.digest, accepted=accepted, verdict='pass', says=says)

    def test_ci(self):
        self.ci(True)
        first = self.commit({self.at: b'{}'})
        plain = self.commit({'x': b''})
        base = self.key.base
        for name, tip, accepted in (
                ('there', first, False), ('taken away on top', self.commit({}, first), False),
                ('only under a second parent', self.commit({}, plain, first), False),
                ('a pass', self.commit({self.at.replace('fail', 'pass'): b'{}'}), False), ('another file below', self.commit({base + '/x/none/y/z': b''}), False),
                ('no record at all', plain, True), ('another base', self.commit({self.at.replace(base, 'b' * 40): b'{}'}), True),
                ('another env', self.commit({self.at.replace('/none/', '/e2e/'): b'{}'}), True)):
            with self.subTest(name):
                self.old(tip)
                self.ci(accepted, ['item 12'] if not accepted else [])

    def test_a_ref_that_cannot_be_read(self):
        """No decision, or a rejection, but never an acceptance."""
        w = self.w
        blob = git(w.repo, 'hash-object', '-w', '--stdin', data=b'x')
        tree = git(w.repo, 'mktree', data=b'')
        tip = git(w.repo, 'rev-parse', 'refs/check-record/2/' + self.tree)
        for oid in (blob, tree, '0' * 39 + '1'):
            with self.subTest(oid):
                try:
                    self.assertFalse(w.git.ci(w.s1, self.key.digest, 'none', w.b0, tip=tip, old_tip=oid)[0].accepted)
                except C.UsageError:
                    pass
                rc, out, err = verifier('ci', '--repo', w.repo, '--commit', w.s1, '--digest', self.key.digest, '--env', 'none', '--target', w.b0,
                                        '--require-objects', '--record-ref', tip, '--old-record-ref', oid)
                self.assertIn(rc, (1, 2), out + err)

    def test_the_decision_is_for_the_given_ids(self):
        """What is on the server, or in the local refs, does not count beside the ids that are handed in."""
        w = self.w
        tip = git(w.repo, 'rev-parse', 'refs/check-record/2/' + self.tree)
        old = self.commit({self.at: b'{}'})
        self.old(old)
        git(w.repo, 'update-ref', 'refs/check-record/2/' + self.tree, self.commit({'x': b''}))
        self.assertTrue(w.git.ci(w.s1, self.key.digest, 'none', w.b0, tip=tip, old_tip=None)[0].accepted)
        self.assertFalse(w.git.ci(w.s1, self.key.digest, 'none', w.b0, tip=tip, old_tip=old)[0].accepted)
        self.assertFalse(w.git.ci(w.s1, self.key.digest, 'none', w.b0, tip=None, old_tip=None)[0].accepted)

    def test_a_target_with_a_trust_set_of_version_1(self):
        """M7: nothing is accepted on it, with a pass that the set of version 2 would take included."""
        w = self.w
        old = dict(w.b0_files, **{'.check-record/allowed_signers': w.trust_files['allowed_signers'].replace(b'check-record/2', b'check-record/1')})
        b = w.commit(old, [w.r0], 'a set of version 1')
        with self.assertRaisesRegex(C.TrustError, 'allowed_signers'):
            w.git.trust(b)
        s = w.commit(dict(old, **{'.check-record/allowed_signers': w.trust_files['allowed_signers'], 'a.txt': b'a\n'}), [b], 'on it')
        key, _ = w.run('pass', commit=s)
        w.push(key.tree, w.mirror_files(A, key))
        res = w.ci_both(s, key.digest, accepted=False, says=['item 1'])
        self.assertEqual(res.verdict, 'none')

    def test_the_ledger(self):
        root = self.w.ledger[A].root
        self.assertEqual(C.old_records(root, self.tree, self.key.base, 'none'), [])
        for tree, base, env, name, there in ((self.tree, self.key.base, 'none', '0001.fail.json', True), (self.tree, self.key.base, 'none', '0000.pending.json', True),
                                             (self.tree, 'root', 'none', '0001.fail.json', False), (self.tree, self.key.base, 'e2e', '0001.fail.json', False),
                                             ('c' * 40, self.key.base, 'none', '0001.fail.json', False), (self.tree, self.key.base, 'none', 'lock', False)):
            with self.subTest((tree, base, env, name)):
                path = write(os.path.join(root, 'check-record-1', tree, base, 'e' * 64, env, name), b'not read')
                self.assertEqual(C.old_records(root, self.tree, self.key.base, 'none'), [path] if there else [])
                os.unlink(path)
        write(os.path.join(root, 'check-record-1', self.tree, 'root', 'e' * 64, 'none', '0001.fail.json'), b'')
        self.assertEqual(len(C.old_records(root, self.tree, None, 'none')), 1)

    def test_a_ledger_that_cannot_be_listed(self):
        root = self.w.ledger[A].root
        path = write(os.path.join(root, 'check-record-1', self.tree, self.key.base, 'e' * 64, 'none', '0000.pending.json'), b'')
        env = os.path.dirname(path)
        for d in (env, os.path.dirname(os.path.dirname(env)), os.path.join(root, 'check-record-1')):
            with self.subTest(d):
                os.rename(d, d + '.away')
                os.symlink(d + '.gone', d)
                with self.assertRaises(OSError):
                    C.old_records(root, self.tree, self.key.base, 'none')
                os.unlink(d)
                os.mkdir(d, 0)
                if os.geteuid() != 0:
                    with self.assertRaises(OSError):
                        C.old_records(root, self.tree, self.key.base, 'none')
                os.rmdir(d)
                os.rename(d + '.away', d)
                self.assertEqual(C.old_records(root, self.tree, self.key.base, 'none'), [path])


class GcSubjects(unittest.TestCase):
    def test_ending_record(self):
        w = World(self)
        L = w.ledger[A]
        tree = w.tree_of(w.s1)
        k, out = w.run('pending', run_id='a' * 32)
        self.assertIsNone(C.ending_record(L.root, tree, 'a' * 32, w.s1))  # Q03: only a pending record
        pend = flat(out[0][1])
        L.append(k, C.interrupted_record(pend, out[0][2], ENDED), w.signer[A])
        self.assertEqual(C.ending_record(L.root, tree, 'a' * 32, w.s1),  # Q01
                         os.path.join(tree, w.b0, k.digest, 'none', '0001.fail.json'))
        self.assertIsNone(C.ending_record(L.root, tree, 'a' * 32, w.s2))  # Q05: another commit
        self.assertIsNone(C.ending_record(L.root, tree, 'b' * 32, w.s1))  # Q06: no record of that run
        self.assertIsNone(C.ending_record(L.root, tree, 'xyz', w.s1))  # Q07: not a run id
        k2, out2 = w.run('aborted', commit=w.s2, run_id='c' * 32)
        self.assertIsNotNone(C.ending_record(L.root, tree, 'c' * 32, w.s2))  # Q04: an aborted record ends its run
        ab = os.path.join(L.keydir(k2), '0001.aborted.json')
        os.chmod(ab, 0o600)
        write(ab, w.load(k2, '0001.aborted.json') + b'\n')  # not canonical: does not count
        self.assertIsNone(C.ending_record(L.root, tree, 'c' * 32, w.s2))


if __name__ == '__main__':
    unittest.main()
