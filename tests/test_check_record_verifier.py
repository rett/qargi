#!/usr/bin/env python3
"""tests/conformance/check-record/verify-record.py, the reference verifier of check-record/2, and digest.py: the golden records, every
form that the statement document refuses (sections 2 to 4), and the verdicts, the audit, the decision of a CI and the bootstrap rule
of the ledger document (sections 9.5, 10 and 11). The records are built here from the texts, never by qargi. Offline; skipped without
git or ssh-keygen. `bootstrap --policy qargi-owner` is compared with lib/owner_sig.py, which this test imports and the verifier does not.
Run: python3 tests/test_check_record_verifier.py"""
import hermetic  # first: scrubs the caller's environment
import base64, contextlib, copy, datetime, fcntl, glob, hashlib, importlib.util, io, json, os, random, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock
import owner_sig_harness as H

HERE = os.path.dirname(os.path.abspath(__file__))
SUITE = os.path.join(HERE, 'conformance', 'check-record')
VERIFY = os.path.join(SUITE, 'verify-record.py')
DIGEST = os.path.join(SUITE, 'digest.py')
SKFORGE = os.path.join(SUITE, 'skforge.py')
KEYS = os.path.join(SUITE, 'keys')
GOLDEN = os.path.join(SUITE, 'golden', 'check-record-2')
A = 'qargi-00000000000000a1'
B = 'qargi-00000000000000b2'
OWNER = 'check-record-test-owner'
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
DEFAULT_SHA = 'aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac'
DEFAULT = {'id': 'default', 'sha256': DEFAULT_SHA}
NONE = {'id': 'none', 'sha256': NONE_SHA}
DATE = '1767225600 +0000'
AUTO = object()
TYPE = 'https://qargi.rettware.com/check-record/v2'
PAYLOAD_TYPE = 'application/vnd.in-toto+json'
ED25519_L = 2 ** 252 + 27742317777372353535851937790883648493


def setUpModule():
    for tool in ('ssh-keygen', 'git'):
        if not shutil.which(tool):
            raise unittest.SkipTest('%s is not installed: the verifier tests need it' % tool)


def load_verifier():
    spec = importlib.util.spec_from_file_location('verify_record', VERIFY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


V = load_verifier()


def verify(*args):
    """(exit code, stdout, stderr) of the verifier's main, in this process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = V.main(list(args))
    return rc, out.getvalue(), err.getvalue()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(file_bytes, pins=()):
    """The checks digest, written again here so the test does not trust the verifier's own."""
    pin_list = sorted(({'name': n, 'sha256': sha(b)} for n, b in pins), key=lambda p: p['name'])
    return sha(canonical({'file_sha256': sha(file_bytes), 'pins': pin_list, 'schema': 'check-record/2'}))


def pae(statement):
    return b'DSSEv1 28 application/vnd.in-toto+json %d ' % len(statement) + statement


def envelope(statement, sig):
    return ('{"payload":"%s","payloadType":"%s","signatures":[{"keyid":"","sig":"%s"}]}'
            % (base64.b64encode(statement).decode(), PAYLOAD_TYPE, base64.b64encode(sig).decode())).encode()


def open_envelope(data):
    """(statement bytes, armored signature)."""
    e = json.loads(data)
    return base64.b64decode(e['payload']), base64.b64decode(e['signatures'][0]['sig'])


def armor(blob, width=70):
    t = base64.b64encode(blob).decode()
    return ('-----BEGIN SSH SIGNATURE-----\n%s\n-----END SSH SIGNATURE-----\n'
            % '\n'.join(t[i:i + width] for i in range(0, len(t), width))).encode()


def dearmor(sig):
    return base64.b64decode(b''.join(sig.strip().split(b'\n')[1:-1]))


def ssh(data):
    return len(data).to_bytes(4, 'big') + data


def sshsig(key, inner, ns=b'check-record/2', reserved=b'', alg=b'sha512', version=1, tail=b''):
    return b'SSHSIG' + version.to_bytes(4, 'big') + ssh(key) + ssh(ns) + ssh(reserved) + ssh(alg) + ssh(inner) + tail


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

    def sign(self, principal, data, ns='check-record/2'):
        """The armored signature of DATA as it is given."""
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

    def record(self, principal, statement):
        return envelope(statement, self.sign(principal, pae(statement)))


def trust_files(keys, signers=(A,), profiles=(('none', NONE_SHA), ('default', DEFAULT_SHA)), envs=('none', 'abc123def456'), version=2):
    return {
        'allowed_signers': ''.join('%s namespaces="check-record/%d" ssh-ed25519 %s\n' % (p, version, keys.pub(p)) for p in signers).encode(),
        'sandbox_profiles': ('# id sha256\n' + ''.join('%s %s\n' % x for x in profiles)).encode(),
        'envs': ''.join('%s\n' % e for e in envs).encode(),
    }


def below_trust(files):
    return {'.check-record/' + k: v for k, v in files.items()}


class Repo:
    """A repository with fixed dates: R0 (no trust set), B0 (R0 plus the trust set), S1 (a child of B0)."""

    def __init__(self, tmp, keys, fmt='sha1', signers=(A,)):
        self.path = os.path.join(tmp, 'r-' + fmt)
        self.fmt = fmt
        subprocess.run(['git', 'init', '-q', '--object-format=' + fmt, self.path], check=True, env=tool_env(), timeout=60)
        self.r0 = self.commit({'tracked.txt': b'tracked\n'}, [], 'R0')
        self.b0_files = {'tracked.txt': b'tracked\n', **below_trust(trust_files(keys, signers))}
        self.b0 = self.commit(self.b0_files, [self.r0], 'B0')
        self.s1 = self.commit(dict(self.b0_files, **{'a.txt': b'a\n'}), [self.b0], 'S1')

    def blob(self, data):
        return git(self.path, 'hash-object', '-w', '--stdin', data=data)

    def raw_tree(self, entries):
        """The tree of [(mode, name, oid)] in this order, whatever git thinks of it."""
        data = b''.join(('%s %s\0' % (m, n)).encode() + bytes.fromhex(o) for m, n, o in entries)
        return git(self.path, 'hash-object', '-t', 'tree', '-w', '--literally', '--stdin', data=data)

    def tree(self, files):
        """The tree of {path: bytes, or (mode, object id)}."""
        dirs, entries = {}, []
        for path, data in files.items():
            top, _, rest = path.partition('/')
            if rest:
                dirs.setdefault(top, {})[rest] = data
            else:
                entries.append(('100644', top, self.blob(data)) if isinstance(data, bytes) else (data[0], top, data[1]))
        entries += [('40000', d, self.tree(f)) for d, f in dirs.items()]
        return self.raw_tree(sorted(entries, key=lambda e: e[1] + '/' * (e[0] == '40000')))

    def commit(self, files, parents, msg):
        return self.commit_tree(self.tree(files), parents, msg)

    def commit_tree(self, tree, parents, msg):
        head = 'tree %s\n%sauthor T <t@example.invalid> %s\ncommitter T <t@example.invalid> %s\n\n%s\n' % (
            tree, ''.join('parent %s\n' % p for p in parents), DATE, DATE, msg)
        return git(self.path, 'hash-object', '-t', 'commit', '-w', '--literally', '--stdin', data=head.encode())

    def tree_of(self, rev):
        return git(self.path, 'rev-parse', rev + '^{tree}')

    def parents_of(self, commit):
        return git(self.path, 'rev-list', '--parents', '-n', '1', commit).split()[1:]

    def ref(self, name, oid=None):
        """Sets a ref (OID ''  deletes it), or gives its id or `none`."""
        if oid is None:
            return git(self.path, 'for-each-ref', '--format=%(objectname)', name) or 'none'
        git(self.path, 'update-ref', *([name, oid] if oid else ['-d', name]))


def statement(key, commit, parents, seq, result, run_id, sandbox=DEFAULT, signer=A, checks=b'a true\n', steps=(('a', 'true'),)):
    """A statement that keeps every rule of section 3, but for the links, which the ledger fills in."""
    ended = {'pending': None}.get(result, '2026-01-01T00:00:05Z')
    p = {'result': 'fail' if result == 'interrupted' else result,
         'key': {'tree': key[0], 'base': key[1], 'checksDigest': key[2], 'env': key[3]},
         'parents': list(parents), 'checks': {'fileSha256': sha(checks), 'pins': [], 'ignoredPaths': []},
         'steps': [{'name': n, 'command': c, 'result': 'not-run', 'exit': None, 'seconds': None, 'reason': None} for n, c in steps],
         'failedStep': None, 'reason': None, 'ignored': [],
         'runner': {'host': 'test-host-1', 'sandbox': dict(sandbox), 'shell': 'bash -e -o pipefail -c', 'signer': signer, 'tool': 'test-builder/1'},
         'runId': run_id, 'seq': seq, 'prev': None, 'ledgerSeq': AUTO, 'ledgerPrev': None, 'treePrev': AUTO,
         'startedAt': '2026-01-01T00:00:00Z', 'endedAt': ended, 'log': None}
    if result in ('pass', 'fail'):
        p['log'] = {'sha256': sha(LOG), 'bytes': len(LOG)}
    if result == 'pass':
        for s in p['steps']:
            s.update(result='pass', exit=0, seconds=1)
    elif result == 'fail':
        p['steps'][0].update(result='fail', exit=1, seconds=1, reason='exit')
        p.update(failedStep=p['steps'][0]['name'], reason='exit')
    elif result == 'interrupted':
        p['reason'] = 'interrupted'
    elif result == 'aborted':
        p['reason'] = 'infrastructure'
    return {'_type': 'https://in-toto.io/Statement/v1', 'subject': [{'digest': {'gitCommit': commit}}], 'predicateType': TYPE, 'predicate': p}


LOG = b'log of the run\n'


class Ledger:
    """A ledger laid out as section 9 says, by one principal, with its chain, HEAD and tree chain."""

    def __init__(self, root, keys, principal=A):
        self.root = os.path.join(root, 'check-record-2')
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

    def add(self, key, st, name, signer=None):
        """Writes the statement ST (its links filled in unless set) as NAME in KEY's directory; the hash of the record."""
        p = st['predicate']
        if p['ledgerSeq'] is AUTO:
            p.update(ledgerSeq=self.lseq + 1, ledgerPrev=self.lsha)
        if p['treePrev'] is AUTO:
            p['treePrev'] = self.tree_last.get(key[0])
        body = canonical(st)
        d = self.keydir(key)
        os.makedirs(d, exist_ok=True)
        self.files[(key, name)] = self.keys.record(signer or self.principal, body)
        with open(os.path.join(d, name), 'wb') as f:
            f.write(self.files[(key, name)])
        self.lseq, self.lsha = p['ledgerSeq'], sha(body)
        self.tree_last[key[0]] = self.lsha
        with open(os.path.join(self.root, 'HEAD'), 'w') as f:
            f.write('%d %s %s\n' % (self.lseq, self.lsha, os.path.relpath(os.path.join(d, name), self.root)))
        return self.lsha


class World:
    """One repository, the key of S1 under checks `a true\\n`, and helpers that write the records of whole runs."""
    CHECKS = b'a true\n'

    def __init__(self, tc, fmt='sha1', signers=(A,)):
        self.tc = tc
        self.tmp = tempfile.mkdtemp(prefix='crv.')
        tc.addCleanup(shutil.rmtree, self.tmp, True)
        self.keys = Keys(self.tmp)
        self.repo = Repo(self.tmp, self.keys, fmt, signers)
        self.trust = self.trust_dir('trust', trust_files(self.keys, (A, B)))
        self.checks_file = self.file('checks', self.CHECKS)
        self.ledger_dir = os.path.join(self.tmp, 'L')
        self.ledger = Ledger(self.ledger_dir, self.keys, A)

    def file(self, name, data):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def trust_dir(self, name, files):
        for k, v in files.items():
            self.file(os.path.join(name, k), v)
        return os.path.join(self.tmp, name)

    def key(self, commit=None, dig=None, env='none'):
        commit = commit or self.repo.s1
        parents = self.repo.parents_of(commit)
        return (self.repo.tree_of(commit), parents[0] if parents else None, dig or digest(self.CHECKS), env)

    def run(self, final='pass', key=None, commit=None, ledger=None, seq=0, prev=None, sandbox=DEFAULT, edit=None, checks=None, parents=None):
        """Writes a pending record at SEQ and, unless FINAL is `pending`, its ending record (`pass`, `fail`, `aborted` or
        `interrupted`), which EDIT(predicate) may change before. Returns [(name, hash)]."""
        ledger, commit, checks = ledger or self.ledger, commit or self.repo.s1, checks or self.CHECKS
        key = key or self.key(commit, digest(checks))
        parents = self.repo.parents_of(commit) if parents is None else parents
        out, run_id = [], '%032x' % (len(ledger.files) + 1 + 7919 * seq)
        for n, result in enumerate(['pending'] if final == 'pending' else ['pending', final]):
            st = statement(key, commit, parents, seq + n, result, run_id, sandbox, ledger.principal, checks)
            st['predicate']['prev'] = out[0][1] if n else prev
            if n and edit:
                edit(st['predicate'])
            name = '%04d.%s.json' % (seq + n, st['predicate']['result'])
            out.append((name, ledger.add(key, st, name)))
        if final in ('pass', 'fail'):
            with open(os.path.join(ledger.keydir(key), '%04d.log' % seq), 'wb') as f:
                f.write(LOG)
        return out

    def key_mode(self, key=None, *extra):
        return verify('key', self.ledger.keydir(key or self.key()), '--repo', self.repo.path, *extra)

    def verdict(self, key=None, *extra):
        rc, out, err = self.key_mode(key, *extra)
        lines = out.strip().splitlines()
        self.tc.assertTrue(lines and lines[-1].startswith('verdict '), out + err)
        return lines[-1].split()[1], rc, out


class Golden(unittest.TestCase):
    """The six records of tests/conformance/check-record/golden/check-record-2, put into the layout of a ledger."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='crv-golden.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trust = os.path.join(self.tmp, 'trust')
        os.makedirs(self.trust)
        shutil.copy(os.path.join(GOLDEN, 'allowed_signers'), self.trust)
        for name, text in (('sandbox_profiles', 'default %s\n' % DEFAULT_SHA), ('envs', 'none\nlinux-x64\n')):
            with open(os.path.join(self.trust, name), 'w') as f:
                f.write(text)
        self.ledger, self.dirs, last = os.path.join(self.tmp, 'L'), {}, (-1,)
        for path in sorted(glob.glob(os.path.join(GOLDEN, '*', '*.json'))):
            with open(path, 'rb') as f:
                body = open_envelope(f.read())[0]
            p = json.loads(body)['predicate']
            k = p['key']
            rel = os.path.join(k['tree'], k['base'], k['checksDigest'], k['env'])
            d = self.dirs[os.path.basename(os.path.dirname(path))] = os.path.join(self.ledger, 'check-record-2', rel)
            os.makedirs(d, exist_ok=True)
            shutil.copy(path, d)
            last = max(last, (p['ledgerSeq'], sha(body), os.path.join(rel, os.path.basename(path))))
        with open(os.path.join(self.ledger, 'check-record-2', 'HEAD'), 'w') as f:
            f.write('%d %s %s\n' % last)

    def test_the_six_records(self):
        with open(os.path.join(GOLDEN, 'predicate-type')) as f:
            self.assertEqual(f.read().strip(), V.TYPE)
        seen = 0
        for name, word in (('pass', 'pass'), ('fail', 'fail')):
            rc, out, err = verify('key', self.dirs[name], '--trust', self.trust, '--expect', word)
            self.assertEqual(rc, 0, out + err)
            self.assertNotIn('invalid', out)
            seen += out.count('ok 0')
        self.assertEqual(seen, 6)
        self.assertEqual(verify('audit', self.ledger), (0, 'audit intact 6\n', ''))

    def test_with_their_checks_files(self):
        """The checks file and the pin of the statement document, section 3.2: the steps, the commands and the paths of the records."""
        files = {'a': b'a true\n', 'b': b'# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n',
                 'run-tests.sh': b'#!/bin/sh\nexec make test\n'}
        for name, data in files.items():
            with open(os.path.join(self.tmp, name), 'wb') as f:
                f.write(data)
        a, b, pin = (os.path.join(self.tmp, n) for n in files)
        for args, word in (([self.dirs['pass'], '--checks', a], 'pass'), ([self.dirs['fail'], '--checks', b, '--pin', pin], 'fail'),
                           ([self.dirs['pass'], '--checks', b], 'invalid'), ([self.dirs['fail'], '--checks', b], 'invalid')):
            rc, out, err = verify('key', *args, '--trust', self.trust, '--expect', word)
            self.assertEqual(rc, 0, out + err)

    def test_the_program_itself(self):
        """As a program, from a directory that is not the checkout: the same words, and no output without a decision."""
        def run(*args, **env):
            p = subprocess.run([sys.executable, '-I', VERIFY] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.tmp,
                               env=dict(tool_env(), **env), timeout=120)
            return p.returncode, p.stdout.decode(), p.stderr.decode()
        rc, out, err = run('key', self.dirs['pass'], '--trust', self.trust)
        self.assertEqual((rc, out.splitlines()[-1], err), (0, 'verdict pass', ''))
        for tool in ('git', 'ssh-keygen'):
            with open(os.path.join(self.tmp, tool), 'w') as f:
                f.write('#!/bin/sh\ntouch %s\n' % os.path.join(self.tmp, 'ran'))
            os.chmod(os.path.join(self.tmp, tool), 0o755)
        rc, out, err = run('key', self.dirs['pass'], '--trust', self.trust, PATH=':.')
        self.assertEqual((rc, out), (2, ''))
        self.assertIn('ssh-keygen is not installed', err)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'ran')), 'a program of the current directory ran')

    def test_an_error_of_the_program_is_no_decision(self):
        real, V.judge = V.judge, lambda *a: {}['x']
        self.addCleanup(setattr, V, 'judge', real)
        rc, out, err = verify('key', self.dirs['pass'], '--trust', self.trust)
        self.assertEqual((rc, out), (2, ''))
        self.assertIn('nothing was decided', err)


TREE, BASE, OTHER, COMMIT = 'd' * 40, 'b' * 40, 'a' * 40, 'c' * 40
CHECKS2 = b'!ignored out/\n!ignored cache\na true\nb true\nc true\n'


class Form(unittest.TestCase):
    """Statement document, sections 2 to 4. A record is one bytes object here; no signature is verified for its form."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(GOLDEN, 'pass', '0001.pass.json'), 'rb') as f:
            cls.golden = f.read()
        cls.body, cls.sig = open_envelope(cls.golden)

    def make(self, result='pass'):
        key = (TREE, BASE, digest(CHECKS2, [('p1', b'1'), ('p2', b'2')]), 'linux-x64')
        st = statement(key, COMMIT, [BASE, OTHER], 0 if result == 'pending' else 1, result, '1' * 32, checks=CHECKS2,
                       steps=(('a', 'true'), ('b', 'true'), ('c', 'true')))
        p = st['predicate']
        p['checks'].update(pins=[{'name': 'p1', 'sha256': sha(b'1')}, {'name': 'p2', 'sha256': sha(b'2')}], ignoredPaths=['out/', 'cache'])
        p.update(ledgerSeq=5, ledgerPrev='5' * 64, treePrev='6' * 64, prev=None if result == 'pending' else '7' * 64)
        if result == 'pass':
            p['ignored'] = [{'path': 'cache/x', 'type': 'symlink', 'sha256': '8' * 64}, {'path': 'out', 'type': 'file', 'sha256': '9' * 64}]
        if result == 'fail':
            p['steps'][0], p['steps'][1] = dict(p['steps'][1], name='a', result='pass', exit=0, seconds=0), dict(p['steps'][0], name='b')
            p['failedStep'] = 'b'
        return st

    def readable(self, data):
        return V.Rec(data)

    def refused(self, data, why):
        with self.assertRaises(V.NotReadable) as e:
            V.Rec(data)
        self.assertIn(why, str(e.exception))

    def edited(self, result, edit):
        st = self.make(result)
        edit(st)
        return envelope(canonical(st), self.sig)

    def test_the_file(self):
        self.assertEqual(self.readable(self.golden).sha, sha(self.body))
        text = self.golden.decode()
        e = json.loads(text)
        payload, sig = e['payload'], e['signatures'][0]['sig']
        one = '{"keyid":"","sig":"%s"}' % sig
        for name, data in {
                'a newline at the end': text + '\n', 'whitespace': text.replace('":"', '": "', 1), 'whitespace before': ' ' + text,
                'another field': text[:-1] + ',"x":""}', 'a field missing': text.replace('"payloadType":"%s",' % PAYLOAD_TYPE, ''),
                'another order': '{"payloadType":"%s","payload":"%s","signatures":[%s]}' % (PAYLOAD_TYPE, payload, one),
                'two signatures': text.replace(one, one + ',' + one), 'no signature': text.replace(one, ''),
                'another field in the signature': text.replace(one, one[:-1] + ',"cert":""}'),
                'no keyid': text.replace('"keyid":"",', ''), 'a keyid': text.replace('"keyid":""', '"keyid":"%s"' % A),
                'another payload type': text.replace('in-toto', 'other'), 'a payload type in upper case': text.replace('in-toto', 'In-Toto'),
                'an escape': text.replace('"payload"', '"p\\u0061yload"'), 'an empty payload': text.replace(payload, ''),
                'a byte beyond ASCII': text.replace('payload"', 'payl\u00f6d"'), 'empty': '', 'a byte order mark': '\ufeff' + text,
                'the statement itself': self.body.decode(), 'cut': text[:-1], 'twice': text + text}.items():
            with self.subTest(name):
                self.refused(data.encode(), 'not one envelope')

    def test_the_base64(self):
        """The URL-safe alphabet, no padding, unused bits that are not zero, line breaks: each in the payload and in the signature."""
        body = canonical(self.make())
        while len(body) % 3 != 1 or not set(base64.b64encode(body)) & set(b'+/'):
            body += b'~~~>'     # only the base64 is looked at
        b64, sig = base64.b64encode(body).decode(), base64.b64encode(self.sig).decode()

        def put(payload, sig):
            return ('{"payload":"%s","payloadType":"%s","signatures":[{"keyid":"","sig":"%s"}]}' % (payload, PAYLOAD_TYPE, sig)).encode()
        self.assertTrue(b64.endswith('=='))
        self.assertTrue(sig.endswith('=='))
        for form, change in {'URL-safe': lambda t: t.translate(str.maketrans('+/', '-_')) if set(t) & set('+/') else '-' + t[1:],
                             'no padding': lambda t: t.rstrip('='), 'half of the padding': lambda t: t[:-1], 'more padding': lambda t: t + '=',
                             'unused bits': lambda t: t[:-3] + chr(ord(t[-3]) + 1) + '==', 'a line break': lambda t: t[:76] + '\n' + t[76:],
                             'an escaped line break': lambda t: t[:76] + '\\n' + t[76:], 'a space': lambda t: t + ' ',
                             'padding inside': lambda t: t[:4] + '=' + t[5:]}.items():
            for data in (put(change(b64), sig), put(b64, change(sig))):
                with self.subTest(form):
                    with self.assertRaises(V.NotReadable) as e:
                        V.Rec(data)
                    self.assertRegex(str(e.exception), 'not one envelope|not base64 in its one spelling')

    def test_the_sizes(self):
        def sized(n):
            st = self.make()
            st['predicate']['runner']['host'] = 'h' * (n - len(canonical(st)) + len(st['predicate']['runner']['host']))
            self.assertEqual(len(canonical(st)), n)
            return envelope(canonical(st), self.sig)
        largest = sized(1048576)
        self.assertEqual(len(largest), 1398616)
        self.readable(largest)
        self.refused(sized(1048577), 'the statement is larger')
        self.refused(sized(1048579), 'the file is larger')

    def test_the_canonical_form(self):
        st = self.make()
        good = canonical(st)
        self.readable(envelope(good, self.sig))
        for name, data in {
                'a newline at the end': good + b'\n', 'whitespace': json.dumps(st, sort_keys=True).encode(),
                'another order': json.dumps(st, separators=(',', ':')).encode(), 'a key twice': b'{"_type":"x",' + good[1:],
                'a key twice, deep': good.replace(b'"env":', b'"env":"x","env":'), 'an escaped letter': good.replace(b'"linux', b'"\\u006cinux'),
                'an escaped slash': good.replace(b'test-builder/1', b'test-builder\\/1'), 'a byte beyond ASCII': good.replace(b'linux', b'lin\xc3\xbcx'),
                'an escape beyond ASCII': good.replace(b'linux', b'lin\\u00fcx'), 'a tab': good.replace(b'"true"', b'"tr\\tue"', 1),
                'an escaped newline': good.replace(b'"true"', b'"true\\n"', 1), 'DEL': good.replace(b'"true"', b'"tr\x7fue"', 1),
                'a raw NUL': good.replace(b'"true"', b'"tr\0ue"', 1), 'NaN': good.replace(b'"seconds":1', b'"seconds":NaN', 1),
                'cut': good[:-1], 'two values': good + good, 'nested deep': b'[' * 100000, 'empty object': b'{}', 'a list': b'[]', 'a number': b'1'}.items():
            with self.subTest(name), self.assertRaises(V.NotReadable):
                V.Rec(envelope(data, self.sig))

    def test_why_a_text_is_not_canonical(self):
        """The comparison with the canonical text refuses these too; python's own writer would write some of them the same way again."""
        good = canonical(self.make())
        for data, why in ((b'{"_type":"x",' + good[1:], 'a key stands twice'), (good.replace(b'"true"', b'"tr\\u007fue"', 1), 'not printable ASCII'),
                          (good.replace(b'"true"', b'"tr\\nue"', 1), 'not printable ASCII'), (good.replace(b'"true"', b'"tr\x7fue"', 1), 'not printable ASCII')):
            with self.subTest(why), self.assertRaisesRegex(V.NotReadable, why):
                V.Rec(envelope(data, self.sig))

    def test_the_two_escapes(self):
        """A quote and a backslash are escaped, also when a letter that would make another escape follows."""
        def command(st):
            st['predicate']['steps'][0]['command'] = 'printf "a\\n\\\\t\\"'
        self.assertEqual(self.readable(self.edited('pass', command)).p['steps'][0]['command'], 'printf "a\\n\\\\t\\"')

    def test_the_integers(self):
        """M5."""
        good = canonical(self.make())
        self.assertEqual(good.count(b'"seconds":1,') + good.count(b'"seconds":1}'), 3)

        def seconds(text):
            return envelope(good.replace(b'"seconds":1', b'"seconds":' + text, 1), self.sig)
        self.readable(seconds(b'9007199254740991'))
        self.readable(seconds(b'0'))
        for text in (b'9007199254740992', b'-1', b'-0', b'1.0', b'1e0', b'1E0', b'01', b'+1', b'0x1', b'true', b'"1"', b'[]', b'1' * 5000):
            with self.subTest(text[:20]), self.assertRaises(V.NotReadable):
                V.Rec(seconds(text))

    def cases(self, result, table):
        """TABLE: [(name, edit of the predicate, words of the refusal)]."""
        self.readable(self.edited(result, lambda st: None))
        for name, edit, why in table:
            with self.subTest(name):
                self.refused(self.edited(result, lambda st: edit(st['predicate'])), why)

    def test_the_four_fields(self):
        def deep(*path, value):
            def edit(st):
                at = st
                for k in path[:-1]:
                    at = at[k]
                at[path[-1]] = value
            return edit
        for name, edit, why in (
                ('another field', deep('x', value=None), 'exactly the four fields'), ('a field missing', lambda st: st.pop('_type'), 'exactly the four fields'),
                ('_type', deep('_type', value='https://in-toto.io/Statement/v0.1'), '_type is not'),
                ('version 1', deep('predicateType', value='https://qargi.rettware.com/check-record/v1'), 'predicateType is not'),
                ('no subject', deep('subject', value=[]), 'subject is not'),
                ('two subjects', lambda st: st['subject'].append(st['subject'][0]), 'subject is not'),
                ('a subject with a name', deep('subject', 0, 'name', value='x'), 'subject is not'),
                ('a second digest', deep('subject', 0, 'digest', 'gitTree', value=TREE), 'subject is not'),
                ('sha1 as the name of the digest', deep('subject', 0, 'digest', value={'sha1': COMMIT}), 'subject is not'),
                ('an id in upper case', deep('subject', 0, 'digest', 'gitCommit', value='C' * 40), 'subject is not'),
                ('an id of 41', deep('subject', 0, 'digest', 'gitCommit', value='c' * 41), 'subject is not'),
                ('an id and a newline', deep('subject', 0, 'digest', 'gitCommit', value='c' * 39 + ' '), 'subject is not'),
                ('a predicate that is a list', deep('predicate', value=[]), 'predicate is not an object')):
            with self.subTest(name):
                self.refused(self.edited('pass', edit), why)

    def test_every_field_is_there_with_its_type(self):
        """Every value of a pass and of a fail, replaced by one of another kind or taken away: refused, and never another error."""
        def paths(x, at=()):
            for k, y in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
                yield at + (k,)
                yield from paths(y, at + (k,))
        for result in ('pass', 'fail'):
            good = self.make(result)
            for path in paths(good):
                for value in (None, True, 'x y', [], {}, [[]], 77777, AUTO):
                    st = copy.deepcopy(good)
                    at = st
                    for k in path[:-1]:
                        at = at[k]
                    if value is AUTO:
                        del at[path[-1]]
                    elif at[path[-1]] == value or path[-1] in ('seconds', 'bytes', 'ledgerSeq') and value == 77777 \
                            or path[-1] == 'command' and value == 'x y' or path[-1] == 'path' and result == 'fail' and value == 'x y':
                        continue
                    else:
                        at[path[-1]] = value
                    # a shorter list, and these two values, can still be good
                    where = ('', '') + path
                    gone = value is AUTO and (where[-2] in ('ignored', 'ignoredPaths') or where[-2:] in (('parents', 1), ('steps', 0), ('steps', 2))
                                              or where[-2] == 'steps' and result == 'pass')
                    allowed = gone or where[-1] in ('ignored', 'ignoredPaths') and value == [] or result == 'fail' and where[-3:] == ('steps', 1, 'seconds')
                    try:
                        V.Rec(envelope(canonical(st), self.sig))
                    except V.NotReadable:
                        continue
                    self.assertTrue(allowed, (result, path, value))

    def test_the_key_the_parents_and_the_checks(self):
        def pins(p):
            p['checks']['pins'].reverse()

        def twice(p):
            p['checks']['pins'][1]['name'] = 'p1'

        def root(p):
            p['parents'] = []

        self.cases('pass', [
            ('another field', lambda p: p.update(x=None), 'a field too many or too few: '), ('a field missing', lambda p: p.pop('log'), 'too few'),
            ('a result that does not exist', lambda p: p.update(result='ok'), 'result is not one of'),
            ('a tree of another length', lambda p: p['key'].update(tree='d' * 64), 'key is not'),
            ('a base of another length', lambda p: p['key'].update(base='b' * 64), 'key is not'),
            ('a parent of another length', lambda p: p.update(parents=[BASE, 'a' * 64]), 'parents is not a list'),
            ('a digest in upper case', lambda p: p['key'].update(checksDigest='A' * 64), 'key is not'),
            ('an env `.`', lambda p: p['key'].update(env='.'), 'key is not'), ('an env `..`', lambda p: p['key'].update(env='..'), 'key is not'),
            ('an env of 65', lambda p: p['key'].update(env='e' * 65), 'key is not'), ('an env with a slash', lambda p: p['key'].update(env='a/b'), 'key is not'),
            ('a base that is the second parent', lambda p: p['key'].update(base=OTHER), 'key.base is not the first'),
            ('no base, and parents', lambda p: p['key'].update(base=None), 'key.base is not the first'), ('a base, and no parents', root, 'key.base is not the first'),
            ('another checks file', lambda p: p['checks'].update(fileSha256='0' * 64), 'not the digest of checks'),
            ('another digest', lambda p: p['key'].update(checksDigest='0' * 64), 'not the digest of checks'),
            ('the digest of version 1', lambda p: p['key'].update(checksDigest=sha(canonical(
                {'file_sha256': p['checks']['fileSha256'], 'pins': p['checks']['pins'], 'schema': 'check-record/1'}))), 'not the digest of checks'),
            ('pins out of order', pins, 'checks.pins is not sorted'), ('a pin twice', twice, 'checks.pins is not sorted'),
            ('a pin name with a slash', lambda p: p['checks']['pins'][0].update(name='a/b'), 'checks.pins is not a list'),
            ('a pin name of 129', lambda p: p['checks']['pins'][0].update(name='a' * 129), 'checks.pins is not a list'),
        ] + [('the ignored path %r' % x, lambda p, x=x: p['checks']['ignoredPaths'].append(x), 'no checks file can declare')
             for x in ('', '.', '/a', './a', 'a/../b', 'a..b', 'a//b', 'a*', 'a?', 'a[b', 'a\\b', 'a b', '/')])
        for good in ('...'[:1] + 'a', 'a]', 'out/', 'a/./b'):   # `out/` stands there twice then
            self.readable(self.edited('pass', lambda st: st['predicate']['checks']['ignoredPaths'].append(good)))

        def no_parent(st):
            st['predicate'].update(parents=[])
            st['predicate']['key']['base'] = None
        self.readable(self.edited('pass', no_parent))

    def test_the_steps(self):
        def step(n, **kv):
            return lambda p: p['steps'][n].update(kv)
        self.cases('pass', [
            ('no step', lambda p: p.update(steps=[]), 'not a list of one or more'), ('a name twice', step(1, name='a'), 'two steps have the same name'),
            ('a name of 65', step(0, name='a' * 65), 'name or the command'), ('a name with a space', step(0, name='a b'), 'name or the command'),
            ('an empty command', step(0, command=''), 'name or the command'), ('a command that starts with a space', step(0, command=' true'), 'name or the command'),
            ('a pass with exit 1', step(0, exit=1), 'the step a passed, and'), ('a pass without exit', step(0, exit=None), 'the step a passed, and'),
            ('a pass without seconds', step(0, seconds=None), 'the step a passed, and'), ('a pass with a reason', step(0, reason='exit'), 'the step a passed, and'),
            ('a step that did not run', step(2, result='not-run', exit=None, seconds=None), 'a step of a pass did not pass'),
            ('a step that failed', step(2, result='fail', exit=1, reason='exit'), 'a step of a pass did not pass')])
        self.cases('fail', [
            ('exit 256', step(1, exit=256), 'exit or seconds'), ('a fail by exit 0', step(1, exit=0), 'failed by its exit status'),
            ('a fail by exit null', step(1, exit=None), 'failed by its exit status'), ('a fail without a reason', step(1, reason=None), 'without a reason'),
            ('a reason that does not exist', step(1, reason='timeout'), 'without a reason'), ('the reason of a run', step(1, reason='interrupted'), 'without a reason'),
            ('not run, with exit', step(2, exit=0), 'the step c did not run'), ('not run, with seconds', step(2, seconds=0), 'the step c did not run'),
            ('not run, with a reason', step(2, reason='error'), 'the step c did not run'),
            ('a result that does not exist', step(2, result='skipped'), 'the result of the step c')])
        for kv in (dict(exit=255), dict(reason='left-processes', exit=0), dict(reason='no-containment', exit=None, seconds=None), dict(reason='error', exit=3)):
            def edit(st):
                st['predicate']['steps'][1].update(kv)
                st['predicate']['reason'] = st['predicate']['steps'][1]['reason']
            self.readable(self.edited('fail', edit))

    def test_ignored_and_the_runner(self):
        def runner(**kv):
            return lambda p: p['runner'].update(kv)

        def entry(**kv):
            return lambda p: p['ignored'][0].update(kv)
        self.cases('pass', [
            ('out of order', lambda p: p['ignored'].reverse(), 'ignored is not sorted'), ('a path twice', lambda p: p['ignored'].insert(0, p['ignored'][0]), 'ignored is not sorted'),
            ('an empty path', entry(path=''), 'ignored is not a list'), ('a directory', entry(type='dir'), 'ignored is not a list'),
            ('a path outside', entry(path='a'), 'outside every declared path'), ('a path that only starts like one', entry(path='cachex'), 'outside every declared path'),
            ('a host with a space', runner(host='a b'), 'runner.host'), ('no host', runner(host=''), 'runner.host'),
            ('a profile id with a slash', runner(sandbox={'id': 'a/b', 'sha256': DEFAULT_SHA}), 'runner.sandbox'),
            ('a profile with another field', runner(sandbox=dict(DEFAULT, x=1)), 'runner.sandbox'),
            ('another shell', runner(shell='bash -c'), 'runner.shell'), ('a signer with a star', runner(signer='*'), 'runner.signer'),
            ('a signer of 129', runner(signer='a' * 129), 'runner.signer'), ('a signer that starts with a dash', runner(signer='-a'), 'runner.signer'),
            ('a tool without a version', runner(tool='x'), 'runner.tool'), ('an empty version', runner(tool='x/'), 'runner.tool'),
            ('no name of a tool', runner(tool='/1'), 'runner.tool'), ('a tool with a space', runner(tool='a b/1'), 'runner.tool')])
        for good in (runner(shell='sh -e -c'), runner(signer='a' * 128), entry(path='cache')):
            self.readable(self.edited('pass', lambda st: good(st['predicate'])))
        self.readable(self.edited('fail', lambda st: st['predicate'].update(ignored=[{'path': 'any where', 'type': 'file', 'sha256': '9' * 64}])))

    def test_the_links_and_the_times(self):
        self.cases('pass', [
            ('a runId of 31', lambda p: p.update(runId='1' * 31), 'runId'), ('a runId in upper case', lambda p: p.update(runId='A' * 32), 'runId'),
            ('seq 10000', lambda p: p.update(seq=10000), 'seq is not'), ('no prev', lambda p: p.update(prev=None), 'prev has to be null'),
            ('no treePrev above seq 0', lambda p: p.update(treePrev=None), 'treePrev is null'),
            ('a short prev', lambda p: p.update(prev='7' * 63), 'neither null nor a sha256'),
            ('ledgerSeq 0 with ledgerPrev', lambda p: p.update(ledgerSeq=0), 'ledgerPrev has to be null'),
            ('ledgerSeq 5 without ledgerPrev', lambda p: p.update(ledgerPrev=None), 'ledgerPrev has to be null'),
            ('a log without its size', lambda p: p.update(log={'sha256': '1' * 64}), 'log is neither')]
            + [('the time %s' % t, lambda p, t=t, f=f: p.update({f: t}), 'not a real time') for f in ('startedAt', 'endedAt') for t in (
                '2026-02-29T00:00:00Z', '2026-13-01T00:00:00Z', '0000-01-01T00:00:00Z', '2026-01-01T24:00:00Z', '2026-01-01T00:00:60Z',
                '2026-01-01T00:00:00', '2026-01-01 00:00:00Z', '2026-01-01T00:00:00+00:00', '2026-1-01T00:00:00Z', '')])
        for t in ('0001-01-01T00:00:00Z', '9999-12-31T23:59:59Z', '2028-02-29T00:00:00Z'):
            self.readable(self.edited('pass', lambda st: st['predicate'].update(startedAt=t)))
        self.cases('pending', [('a prev in seq 0', lambda p: p.update(prev='7' * 64), 'prev has to be null'),
                               ('seq 2 without treePrev', lambda p: p.update(seq=2, prev='7' * 64, treePrev=None), 'treePrev is null')])
        self.readable(self.edited('pending', lambda st: st['predicate'].update(treePrev=None, ledgerSeq=0, ledgerPrev=None)))
        self.readable(self.edited('pending', lambda st: st['predicate'].update(seq=2, prev='7' * 64)))
        for result in ('pass', 'fail', 'aborted'):
            self.refused(self.edited(result, lambda st: st['predicate'].update(seq=0, prev=None)), 'seq 0 is not pending')

    def test_tree_prev_is_not_the_record_itself(self):
        """No statement can hold its own hash, so the rule is asked with one that is given."""
        st = self.make()
        V.check_statement(st, '0' * 64)
        with self.assertRaises(V.NotReadable) as e:
            V.check_statement(st, '6' * 64)
        self.assertIn('names the record itself', str(e.exception))

    def test_the_table_by_result(self):
        entry = [{'path': 'out/x', 'type': 'file', 'sha256': '9' * 64}]
        log = {'sha256': '1' * 64, 'bytes': 0}
        ended = '2026-01-01T00:00:05Z'

        def ran(p):
            p['steps'][0].update(result='pass', exit=0, seconds=0)

        def skipped(p):
            p['steps'][0].update(result='not-run', exit=None, seconds=None)

        def later(p):
            p['steps'][2].update(result='pass', exit=0, seconds=0)

        def two(p):
            p['steps'][2].update(result='fail', exit=1, seconds=0, reason='exit')
        idle = [('a step that ran', ran, 'a step has a result'), ('ignored files', lambda p: p.update(ignored=entry), 'ignored files are listed'),
                ('a failedStep', lambda p: p.update(failedStep='a'), 'failedStep is not null')]
        self.cases('pending', idle + [
            ('a reason', lambda p: p.update(reason='infrastructure'), 'reason is not null'), ('an end', lambda p: p.update(endedAt=ended), 'endedAt has to be null'),
            ('a log', lambda p: p.update(log=log), 'log has to be null')])
        self.cases('aborted', idle + [
            ('no reason', lambda p: p.update(reason=None), 'reason is not infrastructure'), ('another reason', lambda p: p.update(reason='interrupted'), 'reason is not infrastructure'),
            ('no end', lambda p: p.update(endedAt=None), 'endedAt has to be null')])
        self.readable(self.edited('aborted', lambda st: st['predicate'].update(log=log)))
        self.cases('interrupted', idle + [
            ('a log', lambda p: p.update(log=log), 'log has to be null'), ('no end', lambda p: p.update(endedAt=None), 'endedAt has to be null'),
            ('another reason', lambda p: p.update(reason='infrastructure'), 'the steps of a fail')])
        self.cases('pass', [
            ('a failedStep', lambda p: p.update(failedStep='a'), 'failedStep is not null'), ('a reason', lambda p: p.update(reason='exit'), 'reason is not null'),
            ('no end', lambda p: p.update(endedAt=None), 'endedAt has to be null'), ('no log', lambda p: p.update(log=None), 'log has to be null')])
        self.cases('fail', [
            ('no failed step', lambda p: p['steps'][1].update(result='not-run', exit=None, seconds=None, reason=None), 'the steps of a fail'),
            ('a step before it did not run', skipped, 'the steps of a fail'), ('a step after it ran', later, 'the steps of a fail'), ('two failed steps', two, 'the steps of a fail'),
            ('another failedStep', lambda p: p.update(failedStep='a'), 'failedStep is not b'), ('no failedStep', lambda p: p.update(failedStep=None), 'failedStep is not b'),
            ('another reason', lambda p: p.update(reason='error'), 'reason is not exit'), ('no reason', lambda p: p.update(reason=None), 'reason is not exit'),
            ('no end', lambda p: p.update(endedAt=None), 'endedAt has to be null'), ('no log', lambda p: p.update(log=None), 'log has to be null')])

    def test_the_form_of_the_signature(self):
        blob = dearmor(self.sig)
        key, inner = blob[14:65], blob[101:184]
        self.assertEqual(sshsig(key, inner), blob)
        self.assertEqual(armor(blob), self.sig)
        number = int.from_bytes(inner[-32:], 'little')
        pub = forge('pub', 'sk-ed25519', 'ssh:').split()[1]
        text = self.sig.decode()
        for name, sig in {
                'lines of 76': armor(blob, 76), 'one line': armor(blob, 999), 'text after it': self.sig + b'x\n', 'text before it': b'x\n' + self.sig,
                'no newline at the end': self.sig[:-1], 'two newlines at the end': self.sig + b'\n', 'CRLF': self.sig.replace(b'\n', b'\r\n'),
                'an empty line': self.sig.replace(b'\n', b'\n\n', 1), 'another label': text.replace('SSH', 'PGP').encode(),
                'same length, a space': self.sig[:100] + b' ' + self.sig[101:], 'same length, another line break': self.sig[:99] + self.sig[100:101] + b'\n' + self.sig[101:],
                'a label in lower case': text.replace('BEGIN SSH', 'BEGIN ssh').encode(), 'nothing': b'x', 'the blob without armor': blob,
                'a reserved string': armor(sshsig(key, inner, reserved=b'x')), 'sha256': armor(sshsig(key, inner, alg=b'sha256')),
                'version 2': armor(sshsig(key, inner, version=2)), 'another magic': armor(b'SSHSIX' + blob[6:]), 'bytes after the blob': armor(blob + b'\0'),
                'a cut blob': armor(blob[:-1]), 'the namespace of version 1': armor(sshsig(key, inner, ns=b'check-record/1')),
                'a longer namespace': armor(sshsig(key, inner, ns=b'check-record/20')), 'the namespace git': armor(sshsig(key, inner, ns=b'git')),
                'another key type of the same length': armor(sshsig(key.replace(b'ed25519', b'ed25518'), inner)),
                'another algorithm of the same length': armor(sshsig(key, inner.replace(b'ed25519', b'ed25518'))),
                'a string length that lies': armor(blob[:13] + b'\x34' + blob[14:]),
                'S and the group order': armor(blob[:-32] + (number + ED25519_L).to_bytes(32, 'little')),
                'S is the group order': armor(blob[:-32] + ED25519_L.to_bytes(32, 'little')),
                'a hardware key': forge('sign', 'sk-ed25519', 'ssh:', 'check-record/2', '0x05', '1', data=pae(self.body)),
                'a hardware key, ecdsa': forge('sign', 'sk-ecdsa', 'ssh:', 'check-record/2', '0x05', '1', data=pae(self.body)),
                'the blob of a hardware key': armor(sshsig(base64.b64decode(pub), inner)),
                'a certificate': armor(sshsig(ssh(b'ssh-ed25519-cert-v01@openssh.com') + ssh(b'n' * 32) + key[15:], inner))}.items():
            with self.subTest(name):
                self.refused(envelope(self.body, sig), 'the signature')
        self.readable(envelope(self.body, armor(blob[:-32] + (ED25519_L - 1).to_bytes(32, 'little'))))

    def test_the_worked_digest(self):
        """Statement document, section 3.2; in the verifier, in digest.py and here."""
        f = b'# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n'
        pin = b'#!/bin/sh\nexec make test\n'
        want = '11c6e27d3ea35e4eedeeac73f8a1c1ba9143a0fde7a0f225b1758182713acb6d'
        self.assertEqual(sha(f), '1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667')
        self.assertEqual(V.checks_digest(sha(f), [('run-tests.sh', sha(pin))]), want)
        self.assertEqual(digest(f, [('run-tests.sh', pin)]), want)
        with tempfile.TemporaryDirectory(prefix='crv-digest.') as d:
            paths = []
            for name, data in (('checks', f), ('run-tests.sh', pin), ('b', b'b'), ('no good', b'')):
                paths.append(os.path.join(d, name))
                with open(paths[-1], 'wb') as h:
                    h.write(data)
            os.mkfifo(os.path.join(d, 'fifo'))

            def run(*args):
                p = subprocess.run([sys.executable, '-I', DIGEST] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                return p.returncode, p.stdout.decode()
            self.assertEqual(run(paths[0], '--pin', paths[1]), (0, want + '\n'))
            self.assertEqual(run('--bytes', paths[0]), (0, '{"file_sha256":"%s","pins":[],"schema":"check-record/2"}' % sha(f)))
            self.assertEqual(run(paths[0], '--pin', paths[2], '--pin', paths[1]), (0, digest(f, [('b', b'b'), ('run-tests.sh', pin)]) + '\n'))
            self.assertEqual(run('--sha256', paths[1]), (0, sha(pin) + '\n'))
            for bad in ([], ['--sha256'], ['--pin'], [paths[0], paths[1]], [paths[0], '--x'], [os.path.join(d, 'absent')], ['--sha256', os.path.join(d, 'absent')],
                        [paths[0], '--pin', paths[3]], [paths[0], '--pin', paths[1], '--pin', paths[1]], [os.path.join(d, 'fifo')]):
                with self.subTest(bad=bad):
                    self.assertEqual(run(*bad), (2, ''))

    def test_independent_of_lib(self):
        """The verifier cross-checks qargi, so it must not import qargi's code."""
        for path, words in ((VERIFY, ('check_record.', 'marshal_sign', 'skforge')), (DIGEST, ('check_record', 'verify-record')),
                            (SKFORGE, ('import verify', 'spec_from_file_location'))):
            with open(path) as f:
                src = f.read()
            for word in words + ('sys.path', "'lib'", '"lib"', '/lib/', 'import owner_sig'):
                self.assertNotIn(word, src)

    def test_keys(self):
        """The committed test keys: ed25519, no passphrase, with the principals the fixtures plan names."""
        for name, principal in (('k-good', A), ('k-other', B), ('owner', OWNER)):
            with open(os.path.join(KEYS, name + '.pub')) as f:
                kind, _, comment = f.read().split()
            self.assertEqual((kind, comment), ('ssh-ed25519', principal))
        with open(os.path.join(KEYS, 'README.md')) as f:
            self.assertIn('TEST ONLY', f.read())


class Coverage(unittest.TestCase):
    """Which ignored files a declared path covers (ledger document, 6.4)."""

    def test_the_definition(self):
        rng = random.Random(1)
        seen = set()
        for _ in range(20000):
            def path():
                return ''.join(rng.choice('ab/') for _ in range(rng.randint(0, 7)))
            declared, x = [path() for _ in range(rng.randint(0, 4))], path()
            names = [d[:-1] if d.endswith('/') else d for d in declared]
            want = any(x == d or x.startswith(d + '/') for d in names)
            seen.add(want)
            self.assertEqual(V.coverage(declared)(x), want, (declared, x))
        self.assertEqual(seen, {True, False})

    def test_the_cost(self):
        """The most that one statement can hold: many paths of each kind, and one path with 400,000 parts, beside one declared path
        of its length and beside declared paths of 600 lengths."""
        start = time.process_time()
        covered = V.coverage(['a'] * 80000 + ['z'])
        self.assertTrue(all(covered('z/%05d' % n) for n in range(4000)))
        deep = 'a/' * 399999 + 'a'
        for declared in (['b' * len(deep)], ['b' * n for n in range(1, 601)]):
            self.assertFalse(V.coverage(declared)(deep))
        self.assertTrue(V.coverage([deep[:-2]])(deep))
        self.assertLess(time.process_time() - start, 5)


class TrustSet(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.run('pass')

    def judged(self, **over):
        """The exit code and the messages of key mode with these trust files."""
        files = dict(trust_files(self.w.keys), **over)
        d = self.w.trust_dir(tempfile.mkdtemp(dir=self.w.tmp), {k: v for k, v in files.items() if v is not None})
        rc, out, err = verify('key', self.w.ledger.keydir(self.w.key()), '--trust', d, '--expect', 'pass')
        self.assertEqual(out == '', rc == 2, out + err)
        return rc, err

    def refused(self, why, **over):
        rc, err = self.judged(**over)
        self.assertEqual(rc, 2, err)
        self.assertIn('no valid trust set', err)
        self.assertIn(why, err)

    def test_the_forms_that_are_good(self):
        good = trust_files(self.w.keys)
        line = good['allowed_signers']
        two = line + line.replace(A.encode(), B.encode()).replace(self.w.keys.pub(A).encode(), self.w.keys.pub(B).encode())
        for over in ({}, {'allowed_signers': b'# c\n\n' + line[:-1]}, {'allowed_signers': two}, {'envs': b'none\n...\n.a\na..\n'},
                     {'allowed_signers': line + line.replace(self.w.keys.pub(A).encode(), self.w.keys.pub(B).encode())},
                     {'sandbox_profiles': b'default ' + b'0' * 64 + b'\ndefault ' + DEFAULT_SHA.encode() + b'\n'}):
            self.assertEqual(self.judged(**over), (0, ''), over)

    def test_one_key_under_two_principals(self):
        """M4, in both orders; ssh-keygen itself takes such a file."""
        line = trust_files(self.w.keys)['allowed_signers']
        other = line.replace(A.encode(), b'someone')
        for text in (line + other, other + line):
            self.refused('one key stands on two lines', allowed_signers=text)

    def test_the_signers(self):
        line, key = trust_files(self.w.keys)['allowed_signers'].decode(), self.w.keys.pub(A)
        long_key = base64.b64encode(base64.b64decode(key) + b'\0').decode()
        for name, text in {
                'version 1': line.replace('check-record/2', 'check-record/1'), 'both versions': line.replace('check-record/2', 'check-record/1,check-record/2'),
                'no namespaces': line.replace(' namespaces="check-record/2"', ''), 'another option': line.replace('" ssh', '",cert-authority ssh'),
                'a comment after the key': line[:-1] + ' me\n', 'two spaces': line.replace(' ssh', '  ssh'), 'a space at the end': line[:-1] + ' \n',
                'a space in front': ' ' + line, 'a tab': line.replace(' ssh', '\tssh'), 'CRLF': line[:-1] + '\r\n', 'a line of a space': line + ' \n',
                'a pattern': line.replace(A, '*'), 'two names': line.replace(A, A + ',' + B), 'a name of 129': line.replace(A, 'a' * 129),
                'the line twice': line + line, 'another type': line.replace('ssh-ed25519', 'ssh-rsa'), 'a longer key': line.replace(key, long_key),
                'no key': line.replace(' ' + key, ''), 'another key type in the key': line.replace(key, base64.b64encode(b'\0' + base64.b64decode(key)[1:-1] + b'\0\0').decode()),
                'the hardware key type in the key': line.replace(key, forge('pub', 'sk-ed25519', 'ssh:').decode().split()[1]),
                'unpadded': line.replace(key, base64.b64encode(base64.b64decode(key)).decode()[:-1]), 'a byte beyond ASCII': line + '# \u00e9\n'}.items():
            with self.subTest(name):
                self.refused('.check-record/allowed_signers', allowed_signers=text.encode())
        self.refused('lists no signer', allowed_signers=b'# nobody\n')

    def test_the_profiles_and_the_envs(self):
        d = DEFAULT_SHA.encode()
        for text in (b'none ' + d + b'\n', b'default ' + d[1:] + b'\n', b'default ' + d.upper() + b'\n', b'de/fault ' + d + b'\n', b'default  ' + d + b'\n',
                     b'default ' + d + b'\ndefault ' + d + b'\n', b'default\n', b'default ' + d + b' x\n'):
            with self.subTest(text):
                self.refused('.check-record/sandbox_profiles', sandbox_profiles=text + (b'other ' + d + b'\n'))
        self.refused('no profile other than none', sandbox_profiles=b'none ' + NONE_SHA.encode() + b'\n')
        for text in (b'none\nnone\n', b'no ne\n', b'none\r\n', b'none\n.\n', b'none\n..\n', b'none\n' + b'a' * 65 + b'\n', b'none\na/b\n', b'none\n\x00\n'):
            with self.subTest(text):
                self.refused('.check-record/envs', envs=text)
        self.refused('lists no env', envs=b'\n')

    def test_a_file_that_is_missing_or_not_ordinary(self):
        for name in V.TRUST_FILES:
            self.refused('has no .check-record/' + name, **{name: None})
            self.refused('is larger than', **{name: b'#' * 1048577})
        d = self.w.trust_dir('linked', trust_files(self.w.keys))
        os.rename(os.path.join(d, 'envs'), os.path.join(d, 'envs2'))
        os.symlink('envs2', os.path.join(d, 'envs'))
        self.assertEqual(verify('key', self.w.ledger.keydir(self.w.key()), '--trust', d)[0], 2)

    def test_the_base_decides(self):
        """The trust set is read from the base, never from the commit, and its files there are ordinary ones."""
        w = self.w
        s3 = w.repo.commit(dict(w.repo.b0_files, **below_trust(trust_files(w.keys, (A, B)))), [w.repo.s1], 'S3 adds a signer')
        w.run('pass', commit=s3, ledger=Ledger(w.ledger_dir, w.keys, B))
        word, rc, out = w.verdict(w.key(s3))
        self.assertEqual((word, rc), ('invalid', 1), out)
        self.assertIn('is not listed for ' + B, out)
        self.assertEqual(verify('key', w.ledger.keydir(w.key(s3)), '--trust', w.trust, '--expect', 'pass')[0], 0)
        for mode in ('120000', '160000', '40000'):
            files = dict(w.repo.b0_files)
            oid = w.repo.tree({'x': b''}) if mode == '40000' else w.repo.s1 if mode == '160000' else w.repo.blob(files['.check-record/envs'])
            files['.check-record/envs'] = (mode, oid)
            base = w.repo.commit(files, [w.repo.r0], 'a base with mode ' + mode)
            rc, out, err = w.key_mode(None, '--trust-rev', base)
            self.assertEqual((rc, out), (2, ''))
            self.assertIn('is not an ordinary file', err)
        whole = w.repo.commit(dict(w.repo.b0_files, **{'.check-record/envs': ('100755', w.repo.blob(b'none\n'))}), [w.repo.r0], 'an executable file')
        self.assertEqual(w.key_mode(None, '--trust-rev', whole, '--expect', 'pass')[0], 0)


class Verdicts(unittest.TestCase):
    """Each row of the ledger document, section 11.2."""

    def setUp(self):
        self.w = World(self)

    def test_pass(self):
        self.w.run('pass')
        word, rc, out = self.w.verdict(None, '--require-objects', '--checks', self.w.checks_file)
        self.assertEqual((word, rc), ('pass', 0), out)
        self.assertEqual(out, 'ok 0000.pending.json\nok 0001.pass.json\nverdict pass\n')
        k = self.w.key()
        named = ['--ledger', self.w.ledger_dir, '--tree', k[0], '--base', k[1], '--digest', k[2], '--env', k[3], '--repo', self.w.repo.path]
        self.assertEqual(verify('key', *named)[1], out)

    def test_fail(self):
        self.w.run('fail')
        self.assertEqual(self.w.verdict()[:2], ('fail', 0))

    def test_none(self):
        self.assertEqual(self.w.verdict(), ('none', 0, 'verdict none\n'))
        self.assertFalse(os.path.exists(self.w.ledger.keydir(self.w.key())), 'the verifier created the key directory')

    def test_aborted(self):
        """Aborted is none, and a new run may follow it."""
        recs = self.w.run('aborted')
        self.assertEqual(self.w.verdict()[:2], ('none', 0))
        self.w.run('pass', seq=2, prev=recs[1][1])
        self.assertEqual(self.w.verdict()[:2], ('pass', 0))

    def test_a_pending_record(self):
        """Dead with a free lock, busy with a held one, dead again where the lock cannot be tested."""
        self.w.run('pending')
        self.assertEqual(self.w.verdict()[:2], ('fail', 0))
        lock = os.path.join(self.w.ledger.keydir(self.w.key()), 'lock')
        self.assertFalse(os.path.exists(lock), 'the verifier created the lock file')
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.w.verdict()[:2], ('busy', 0))
        self.assertEqual(self.w.verdict(None, '--no-lock')[:2], ('fail', 0))
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertEqual(self.w.verdict()[:2], ('fail', 0))

    def test_interrupted(self):
        """The dead run may have left a log, which its interrupted fail does not name."""
        self.w.run('interrupted')
        with open(os.path.join(self.w.ledger.keydir(self.w.key()), '0000.log'), 'wb') as f:
            f.write(b'cut off')
        word, rc, out = self.w.verdict()
        self.assertEqual((word, rc), ('fail', 0), out)

    def test_a_valid_fail_decides(self):
        recs = self.w.run('pass')
        key, d = self.w.key(), self.w.ledger.keydir(self.w.key())
        with open(os.path.join(d, '0000.pending.json'), 'rb') as f:
            run_id = json.loads(open_envelope(f.read())[0])['predicate']['runId']
        fail = statement(key, self.w.repo.s1, [self.w.repo.b0], 1, 'fail', run_id)
        fail['predicate']['prev'] = recs[0][1]
        self.w.ledger.add(key, fail, '0001.fail.json')
        word, rc, out = self.w.verdict()
        self.assertEqual((word, rc), ('fail', 1), out)
        self.assertIn('repeated seq 0001', out)
        with open(os.path.join(d, 'notes.txt'), 'w') as f:
            f.write('x')
        self.assertEqual(self.w.verdict()[0], 'fail')

    def test_names_that_are_ignored(self):
        """Dotfiles, the lock and logs are passed over, and a missing log is no fault."""
        self.w.run('pass')
        d = self.w.ledger.keydir(self.w.key())
        os.unlink(os.path.join(d, '0000.log'))
        for n in ('.tmp.x', 'lock', '0007.log'):
            with open(os.path.join(d, n), 'w') as f:
                f.write('x')
        self.assertEqual(self.w.verdict()[:2], ('pass', 0))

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

    def test_a_root_commit(self):
        key = self.w.key(self.w.repo.r0)
        self.assertIsNone(key[1])
        self.w.run('pass', key=key, commit=self.w.repo.r0)
        rc, out, err = self.w.key_mode(key)
        self.assertEqual((rc, out), (2, ''), err)
        self.assertEqual(self.w.key_mode(key, '--trust', self.w.trust, '--expect', 'pass')[0], 0)


class Invalid(unittest.TestCase):
    """Ledger document, 11.1: each way a readable or unreadable record is not valid."""

    def setUp(self):
        self.w = World(self)
        self.recs = self.w.run('pass')
        self.key = self.w.key()
        self.dir = self.w.ledger.keydir(self.key)
        self.pass_path = os.path.join(self.dir, '0001.pass.json')

    def parts(self, name='0001.pass.json'):
        with open(os.path.join(self.dir, name), 'rb') as f:
            return open_envelope(f.read())

    def put(self, data, name='0001.pass.json'):
        with open(os.path.join(self.dir, name), 'wb') as f:
            f.write(data)

    def resign(self, edit, name='0001.pass.json', signer=A):
        st = json.loads(self.parts(name)[0])
        edit(st)
        self.put(self.w.keys.record(signer, canonical(st)), name)

    def assertInvalid(self, why, *extra):
        word, rc, out = self.w.verdict(None, *extra)
        self.assertEqual((word, rc), ('invalid', 1), out)
        self.assertIn(why, out)

    def test_the_signature(self):
        """Another statement, the bare statement, another key, a key listed for somebody else, and an R that is not the signature's."""
        body, sig = self.parts()
        changed = body.replace(b'"seconds":1', b'"seconds":2')
        blob = dearmor(sig)
        for name, data, why in (
                ('another statement', envelope(changed, sig), 'does not verify'),
                ('the bare statement', envelope(body, self.w.keys.sign(A, body)), 'does not verify'),
                ('another R', envelope(body, armor(blob[:120] + bytes([blob[120] ^ 1]) + blob[121:])), 'does not verify'),
                ('a key that is not listed', self.w.keys.record(B, body), 'is not listed for ' + A)):
            with self.subTest(name):
                self.put(data)
                self.assertInvalid(why)
        self.resign(lambda st: st['predicate']['runner'].update(signer=B))
        self.assertInvalid('is not listed for ' + B)
        both = ['--trust', self.w.trust]
        self.assertInvalid('is not listed for ' + B, *both)
        self.put(self.w.keys.record(B, body))
        self.assertInvalid('is not listed for ' + A, *both)

    def test_a_tool_that_does_not_work_gives_no_verdict(self):
        real, V.TIMEOUT = V.TIMEOUT, 0
        self.addCleanup(setattr, V, 'TIMEOUT', real)
        rc, out, err = verify('key', self.dir, '--trust', self.w.trust)
        self.assertEqual((rc, out), (2, ''))
        self.assertIn('could not be run', err)

    def test_a_tool_that_is_killed_gives_no_verdict(self):
        tool = self.w.file('bin/ssh-keygen', b'#!/bin/sh\nkill -9 $$\n')
        os.chmod(tool, 0o755)
        with mock.patch.dict(os.environ, PATH=os.path.dirname(tool) + os.pathsep + os.environ['PATH']):
            rc, out, err = verify('key', self.dir, '--trust', self.w.trust)
        self.assertEqual((rc, out), (2, ''))
        self.assertIn('was ended by signal 9', err)

    def test_files_that_are_no_record(self):
        """A record of version 1 with its .sig, a link, a FIFO, a directory: not read, or read as not valid, without waiting."""
        body, sig = self.parts()
        self.put(b'{"schema":"check-record/1"}')
        self.assertInvalid('not one envelope')
        good = self.w.keys.record(A, body)
        self.put(good)
        self.put(sig, '0001.pass.json.sig')
        self.assertInvalid('unexpected 0001.pass.json.sig')
        os.unlink(self.pass_path + '.sig')
        os.unlink(self.pass_path)
        self.put(good, '.moved')
        for make, why in ((lambda: os.symlink('.moved', self.pass_path), 'cannot be read'), (lambda: os.mkfifo(self.pass_path), 'not a regular file'),
                          (lambda: os.mkdir(self.pass_path), 'cannot be read')):
            make()
            self.assertInvalid(why)
            (os.rmdir if os.path.isdir(self.pass_path) else os.unlink)(self.pass_path)

    def test_the_name(self):
        shutil.copy(self.pass_path, os.path.join(self.dir, '0002.pass.json'))
        self.assertInvalid('its seq or result is not that of its name')
        os.unlink(os.path.join(self.dir, '0002.pass.json'))
        os.rename(self.pass_path, os.path.join(self.dir, '0001.aborted.json'))
        self.assertInvalid('its seq or result is not that of its name')

    def test_the_key_directory(self):
        for other in ((self.key[0], self.w.repo.r0) + self.key[2:], self.key[:3] + ('abc123def456',), self.key[:2] + ('0' * 64, 'none')):
            d = self.w.ledger.keydir(other)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copytree(self.dir, d)
            rc, out, err = verify('key', d, '--trust', self.w.trust)
            self.assertEqual(rc, 1, out + err)
            self.assertIn('its key is not that of its directory', out)

    def test_the_chain(self):
        def pending(**kv):
            return lambda st: st['predicate'].update(kv)
        for name, edit in {'runId': pending(runId='9' * 32), 'checks': lambda st: st['predicate']['checks']['ignoredPaths'].append('x'),
                           'runner.sandbox': lambda st: st['predicate']['runner'].update(sandbox=dict(NONE)),
                           'subject': lambda st: st['subject'][0]['digest'].update(gitCommit=self.w.repo.commit(
                               dict(self.w.repo.b0_files, **{'a.txt': b'a\n'}), [self.w.repo.b0], 'the same tree and parent'))}.items():
            with self.subTest(name):
                before = self.parts()[0]
                self.resign(edit)
                self.assertInvalid('%s is not that of the pending record' % name)
                self.put(self.w.keys.record(A, before))
        self.resign(pending(prev='0' * 64))
        self.assertInvalid('prev names no valid record')
        os.unlink(os.path.join(self.dir, '0000.pending.json'))
        self.assertInvalid('prev names no valid record')

    def test_the_order_of_the_parents(self):
        """Three parents, the last two exchanged: against the commit, and along the chain where the commit is not there."""
        repo = self.w.repo
        said, other = [repo.b0, repo.r0, repo.s1], [repo.b0, repo.s1, repo.r0]
        merge = repo.commit(dict(repo.b0_files, **{'a.txt': b'a\n'}), said, 'three parents')
        for commit, final, why in ((merge, said, None), (merge, other, 'the parents of its commit are not parents'), ('f' * 40, said, None),
                                   ('f' * 40, other, 'parents is not that of the pending record')):
            with self.subTest((commit, final)):
                w = World(self)
                w.repo.commit(dict(repo.b0_files, **{'a.txt': b'a\n'}), said, 'three parents')
                w.run('pass', commit=commit, key=w.key(), parents=said, edit=lambda p: p.update(parents=final))
                word, _, out = w.verdict()
                self.assertEqual(word, 'invalid' if why else 'pass', out)
                if why:
                    self.assertIn(why, out)

    def test_the_signer_of_a_run(self):
        """Two listed signers cannot share a run."""
        def edit(st):
            st['predicate']['runner']['signer'] = B
        self.resign(edit, signer=B)
        self.assertInvalid('runner.signer is not that of the pending record', '--trust', self.w.trust)

    def test_what_may_follow_what(self):
        p = statement(self.key, self.w.repo.s1, [self.w.repo.b0], 2, 'pending', '9' * 32)
        p['predicate']['prev'] = self.recs[1][1]
        self.w.ledger.add(self.key, p, '0002.pending.json')
        self.assertInvalid('a pending record follows a pass one')
        w = World(self)
        recs = w.run('aborted')
        last = statement(w.key(), w.repo.s1, [w.repo.b0], 2, 'pass', '%032x' % 1)
        last['predicate']['prev'] = recs[1][1]
        w.ledger.add(w.key(), last, '0002.pass.json')
        self.assertIn('a pass record follows a aborted one', w.verdict()[2])

    def test_two_records_of_one_seq(self):
        st = statement(self.key, self.w.repo.s1, [self.w.repo.b0], 1, 'aborted', json.loads(self.parts()[0])['predicate']['runId'])
        st['predicate']['prev'] = self.recs[0][1]
        self.w.ledger.add(self.key, st, '0001.aborted.json')
        self.assertInvalid('repeated seq 0001')

    def test_not_listed(self):
        w = World(self)
        w.run('pass', sandbox={'id': 'default', 'sha256': '3' * 64})
        word, rc, out = w.verdict()
        self.assertEqual((word, rc), ('invalid', 1))
        self.assertIn('its sandbox profile default with this sha256 is not listed', out)
        key = w.key(env='other')
        w.run('pass', key=key)
        word, rc, out = w.verdict(key)
        self.assertEqual((word, rc), ('invalid', 1))
        self.assertIn('its env other is not listed', out)

    def test_the_objects(self):
        repo = self.w.repo
        other = repo.commit(dict(repo.b0_files, **{'b.txt': b'b\n'}), [repo.b0], 'another tree')
        merge = repo.commit(dict(repo.b0_files, **{'a.txt': b'a\n'}), [repo.b0, repo.r0], 'two parents')
        for commit, why in ((other, 'the tree of its commit is not key.tree'), (merge, 'the parents of its commit are not parents'),
                            (repo.blob(b'x'), 'is not a commit')):
            for name in ('0000.pending.json', '0001.pass.json'):
                self.resign(lambda st: st['subject'][0]['digest'].update(gitCommit=commit), name)
            self.assertInvalid(why)

    def test_a_commit_that_is_not_there(self):
        ghost = 'f' * 40
        w = World(self)
        w.run('pass', commit=ghost, key=w.key(), parents=[w.repo.b0])
        self.assertEqual(w.verdict()[0], 'pass')
        word, rc, out = w.verdict(None, '--require-objects')
        self.assertEqual((word, rc), ('invalid', 1))
        self.assertIn('its commit %s is not in the repository' % ghost, out)

    def test_ids_of_another_format(self):
        w = World(self, fmt='sha256')
        rc, out, err = verify('key', self.dir, '--trust', self.w.trust, '--repo', w.repo.path)
        self.assertEqual(rc, 1, out + err)
        self.assertIn('not of the format sha256', out)

    def test_the_log(self):
        for data in (LOG + b'x', b'X' + LOG[1:]):
            with open(os.path.join(self.dir, '0000.log'), 'wb') as f:
                f.write(data)
            self.assertInvalid('the log beside it is not the one')
        os.unlink(os.path.join(self.dir, '0000.log'))
        os.mkfifo(os.path.join(self.dir, '0000.log'))
        self.assertInvalid('the log beside it is not the one')

    def test_a_name_that_is_no_record(self):
        self.put(b'x', 'notes\n.txt')
        self.assertInvalid('unexpected notes\\n.txt')

    def test_the_checks_file(self):
        """The digest covers the file; the steps, the commands and the paths that the record tells are compared too."""
        other = self.w.file('checks2', b'a true\n# b\n')
        self.assertInvalid('its checks digest is not that of the checks file', '--checks', other)
        self.resign(lambda st: st['predicate']['steps'][0].update(command='false'))
        self.assertInvalid('its steps, commands or ignored paths', '--checks', self.w.checks_file)
        self.assertEqual(self.w.verdict()[0], 'pass')


class Usage(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_bad_calls(self):
        k = self.w.ledger.keydir(self.w.key())
        for args in ([], ['frob'], ['key'], ['key', '/nonexistent/x'], ['key', k], ['key', k, '--trust', self.w.trust, '--expect', 'good'], ['audit'],
                     ['audit', self.w.checks_file], ['key', '--force'], ['key', k, '--trust', self.w.trust, '--trust', self.w.trust],
                     ['key', k, '--trust', self.w.trust, '--env', 'other'], ['key', k, '--trust', self.w.trust, '--pin', self.w.checks_file],
                     ['key', k, '--trust', self.w.trust, '--require-objects'], ['key', k, '--trust', self.w.trust, '--repo', self.w.tmp],
                     ['key', k, '--repo', self.w.repo.path, '--trust-rev', 'nowhere'], ['key', k, '--repo', self.w.repo.path, '--trust-rev', self.w.repo.r0]):
            with self.subTest(args=args):
                rc, out, err = verify(*args)
                self.assertEqual((rc, out), (2, ''), err)
                self.assertTrue(err.startswith('verify-record.py: '))

    def test_what_a_bad_call_is_told(self):
        w, k = self.w, self.w.ledger.keydir(self.w.key())
        root = '/'.join((w.key()[0], 'root', w.key()[2], 'none'))
        boot = ['bootstrap', '--repo', w.repo.path, '--commit', w.repo.s1, '--target', w.repo.b0, '--owner-signers']
        owner = os.path.join(KEYS, 'owner.signers')
        for args, why in (([], 'give a mode'), (['key', '/a/b/c/d', '--trust', w.trust], 'is not a key directory'),
                          (['key', k], 'give --trust DIR, or --repo'), (['key', '/x/' + root, '--repo', w.repo.path], 'a key without a base'),
                          (['key', k, '--trust', w.trust, '--checks', '/dev/null'], 'is not a regular file'),
                          (['key', k, '--trust', w.trust, '--checks', w.checks_file, '--pin', '/dev/null'], 'the pin /dev/null is not a regular file'),
                          (['key', k, '--trust', w.trust, '--repo', w.tmp], 'is not a git repository that can be read'),
                          (['audit', w.checks_file], 'is not a directory'), (boot + ['/dev/null'], 'is not a regular file'),
                          (boot + [w.file('large', b'#' * 1048577)], 'is larger than 1048576'),
                          (boot + [owner, '--policy', 'qargi-owner', '--principal', OWNER], 'needs --principal and --application'),
                          (boot + [owner, '--policy', 'qargi-owner', '--application', 'ssh:x'], 'needs --principal and --application')):
            with self.subTest(args=args):
                rc, out, err = verify(*args)
                self.assertEqual((rc, out), (2, ''), err)
                self.assertIn(why, err)

    def test_a_checks_file_that_is_refused(self):
        k = self.w.ledger.keydir(self.w.key())
        for text in (b'', b'# only\n', b'a true\n b true\n', b'a\n', b'a \n', b'a  true\n', b'a true\na true\n', b'a true\n!ignored /x\n', b'a true\n!ignored\n', b'a true\n!other x\n',
                     b'a\ttrue\n', b'a true\r\n', b'a \xc3\xa9\n', b'a true\n \n', b'a ' + b'x' * 65535):
            with self.subTest(text[:30]):
                rc, out, err = verify('key', k, '--trust', self.w.trust, '--checks', self.w.file('bad', text))
                self.assertEqual((rc, out), (2, ''), err)
                self.assertIn('is refused', err)
        good = self.w.file('good', b'a true\n!ignored a/\n\n# c\nb  true'.replace(b'b  ', b'b '))
        for pins in ([self.w.tmp], [good, good], [self.w.file('a b', b'')], [os.path.join(self.w.tmp, 'absent')]):
            args = [x for p in pins for x in ('--pin', p)]
            self.assertEqual(verify('key', k, '--trust', self.w.trust, '--checks', good, *args)[:2], (2, ''))
        self.assertEqual(verify('key', k, '--trust', self.w.trust, '--checks', good, '--pin', good)[0], 0)
        self.assertEqual(verify('key', k, '--trust', self.w.trust, '--checks', self.w.tmp)[:2], (2, ''))


class Audit(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.s2 = self.w.repo.commit(dict(self.w.repo.b0_files, **{'a.txt': b'a\n'}), [self.w.repo.r0], 'S2 other base')
        self.head = os.path.join(self.w.ledger.root, 'HEAD')

    def audit(self, why=None):
        rc, out, err = verify('audit', self.w.ledger_dir)
        self.assertEqual(err, '')
        self.assertEqual(rc, 1 if why else 0, out)
        self.assertIn('broken: ' + why if why else 'audit intact', out)
        return out

    def set_head(self, text):
        with open(self.head, 'w') as f:
            f.write(text)

    def test_intact(self):
        for path in (self.w.ledger_dir, os.path.join(self.w.tmp, 'x', 'y')):
            rc, out, err = verify('audit', path)
            self.assertEqual((rc, out), (2, ''))
            self.assertIn('%s is not a directory' % path, err)
        os.mkdir(self.w.ledger_dir)
        self.assertEqual(self.audit(), 'audit intact 0\n')
        self.w.run('pass')
        self.w.run('aborted', commit=self.s2)
        self.assertEqual(self.audit(), 'audit intact 4\n')

    def test_deleted_records(self):
        recs = self.w.run('pass')
        self.w.run('pass', commit=self.s2)
        os.unlink(os.path.join(self.w.ledger.keydir(self.w.key()), recs[1][0]))
        self.assertIn('ledgerPrev names no record of the ledgerSeq 1', self.audit('no record has a ledgerSeq from 1 to 1'))
        shutil.rmtree(self.w.ledger.keydir(self.w.key(self.s2)))
        self.audit('HEAD does not name the last record')
        shutil.rmtree(os.path.join(self.w.ledger.root, self.w.key()[0]))
        self.audit('HEAD does not name the last record')

    def test_the_head(self):
        recs = self.w.run('pass')
        with open(self.head) as f:
            good = f.read()
        n, h, path = good.split()
        for text in ('0 %s %s\n' % (recs[0][1], path.replace(*[r[0] for r in recs[::-1]])), '%s %s %s\n' % (n, '5' * 64, path), good.replace('.pass.', '.fail.'),
                     good[:-1], good + good, '0' + good, '', good.replace(' ', '  ')):
            self.set_head(text)
            self.audit('HEAD ')
        os.unlink(self.head)
        self.audit('HEAD is missing')
        os.mkfifo(self.head)
        self.audit('HEAD is not one line')

    def test_two_records_with_one_ledger_seq(self):
        recs = self.w.run('pass')
        self.w.ledger.lseq, self.w.ledger.lsha = 0, recs[0][1]
        self.w.run('pending', commit=self.s2)
        self.audit('the ledgerSeq 1 stands in ')

    def test_a_link_that_is_not_the_one_before(self):
        self.w.run('pass', edit=lambda p: p.update(ledgerSeq=1, ledgerPrev='4' * 64))
        self.audit(os.path.relpath(self.w.ledger.keydir(self.w.key()), self.w.ledger.root))

    def test_a_record_that_is_not_readable(self):
        self.w.run('pass')
        with open(os.path.join(self.w.ledger.keydir(self.w.key()), '0002.pending.json'), 'w') as f:
            f.write('{}')
        self.assertIn('is not a record: ', self.audit(self.w.key()[0]))

    def test_a_ledger_over_the_limit(self):
        for env in ('none', 'abc123def456'):
            self.w.run('aborted', key=self.w.key(env=env))
        with mock.patch.object(V, 'MAX_PATHS', 3):
            rc, out, err = verify('audit', self.w.ledger_dir)
        self.assertEqual((rc, out), (2, ''))
        self.assertIn('more than 3 records', err)

    def test_a_gap_as_wide_as_the_integers(self):
        """The gap is told as a range; counting it would not end."""
        self.w.run('pass', edit=lambda p: p.update(ledgerSeq=9007199254740991, ledgerPrev='4' * 64))
        self.audit('no record has a ledgerSeq from 1 to 9007199254740990')


FALSE_TRUE = b'a false\nb true\n'
REF2, REF1 = 'refs/check-record/2/', 'refs/check-record/1/'


class CIBase(unittest.TestCase):
    """A commit C = S1 for a target at B0, whose trust set lists both signers."""
    SIGNERS = (A, B)

    def setUp(self):
        self.use(World(self, signers=self.SIGNERS))

    def use(self, world, commit=None):
        self.w, self.repo, self.la = world, world.repo, world.ledger
        self.c = commit or self.repo.s1
        self.tree = self.repo.tree_of(self.c)
        self.lb = Ledger(os.path.join(world.tmp, 'L2'), world.keys, B)
        self.files, self.tip = {}, None

    def key(self, checks=World.CHECKS, env='none'):
        return self.w.key(self.c, digest(checks), env)

    def push(self, *ledgers, drop=(), parents=None):
        """A commit on the record ref: the mirror and these ledgers' records of the tree together, without DROP."""
        for led in ledgers:
            for (key, name), data in led.files.items():
                if key[0] == self.tree:
                    self.files['%s/%s/%s/%s/%s' % (key[1] or 'root', key[2], key[3], led.principal, name)] = data
        self.files = {p: d for p, d in self.files.items() if p not in drop and p.rsplit('/', 1)[-1] not in drop}
        self.tip = self.repo.commit(self.files, ([self.tip] if self.tip else []) if parents is None else parents, 'check-record/2 ' + self.tree)
        self.repo.ref(REF2 + self.tree, self.tip)
        return self.tip

    def fetch(self, *ledgers):
        """What `run --remote` learns: the latest known record of the tree (section 9.4)."""
        known = {}
        for data in self.files.values():
            body = open_envelope(data)[0]
            known[sha(body)] = json.loads(body)['predicate']
        named = {p['treePrev'] for p in known.values()}
        for led in ledgers:
            led.know(self.tree, max((p['startedAt'], s) for s, p in known.items() if s not in named)[1])

    def args(self, **over):
        """The arguments of ci as a caller gives them that asked the server, with OVER in their place (None leaves one out)."""
        a = {'--repo': self.repo.path, '--commit': self.c, '--target': self.repo.b0, '--env': 'none', '--digest': digest(World.CHECKS),
             '--record-ref': self.repo.ref(REF2 + self.tree), '--old-record-ref': self.repo.ref(REF1 + self.tree)}
        a.update({'--' + k.replace('_', '-'): v for k, v in over.items()})
        return ['ci', '--require-objects'] + [x for k, v in a.items() if v is not None for x in (k, v)]

    def accepted(self, **over):
        rc, out, err = verify(*self.args(**over))
        self.assertEqual((rc, err), (0, ''), out)
        self.assertRegex(out.splitlines()[-1], '^ci accepted verdict=pass tree=%s ' % self.tree)
        return out

    def rejected(self, *whys, word=None, **over):
        rc, out, err = verify(*self.args(**over))
        self.assertEqual((rc, err), (1, ''), out)
        self.assertRegex(out.splitlines()[-1], '^ci rejected verdict=%s ' % (word or '[a-z]+'))
        for why in whys:
            self.assertIn(why, out)
        return out

    def undecided(self, why, **over):
        rc, out, err = verify(*self.args(**over))
        self.assertEqual((rc, out), (2, ''), err)
        self.assertIn(why, err)

    def old(self, *trees, parents=()):
        """Commits on refs/check-record/1/<tree>, one on the other: {path: bytes} each."""
        tip = list(parents)
        for files in trees:
            tip = [self.repo.commit(files, tip, 'check-record/1 ' + self.tree)]
        self.repo.ref(REF1 + self.tree, tip[0])
        return tip[0]

    def old_path(self, base=None, env='none', result='fail'):
        return '%s/%s/%s/%s/0001.%s.json' % (base or self.repo.b0, '1' * 64, env, A, result)


class CI(CIBase):
    """Ledger document, 11.4: the items, one after the other."""

    def test_accepted(self):
        self.w.run('pass')
        self.push(self.la)
        out = self.accepted()
        self.assertEqual(out, 'ci accepted verdict=pass tree=%s base=%s digest=%s env=none\n' % (self.tree, self.repo.b0, digest(World.CHECKS)))
        self.accepted(digest=None, checks=self.w.checks_file)

    def test_accepted_sha256(self):
        self.use(World(self, 'sha256', (A, B)))
        self.w.run('pass')
        self.push(self.la)
        self.accepted()

    def test_the_commit_of_a_record(self):
        """A record of a commit with the same key counts when the commit is there, and does not when it is not."""
        merge = self.repo.commit(dict(self.repo.b0_files, **{'a.txt': b'a\n'}), [self.repo.b0, self.repo.s1], 'an up-to-date merge')
        self.w.run('pass')
        self.push(self.la)
        self.accepted(commit=merge)
        self.use(World(self, signers=(A, B)))
        self.w.run('pass', commit='f' * 40, key=self.key(), parents=[self.repo.b0])
        self.push(self.la)
        self.rejected('item 4', 'is not in the repository', word='invalid')

    def test_item1_no_trust_set(self):
        c = self.repo.commit({'tracked.txt': b'tracked\n', 'a.txt': b'a\n'}, [self.repo.r0], 'C on R0')
        self.tree = self.repo.tree_of(c)
        self.rejected('item 1', 'only the bootstrap rule', 'has no .check-record entry', commit=c, target=self.repo.r0)

    def test_item1_a_trust_set_that_is_a_file(self):
        base = self.repo.commit({'tracked.txt': b'tracked\n', '.check-record': b'x'}, [self.repo.r0], 'a file')
        c = self.repo.commit({'tracked.txt': b'tracked\n', '.check-record': b'x', 'a.txt': b'a\n'}, [base], 'C')
        self.tree = self.repo.tree_of(c)
        self.rejected('item 1', 'is not a directory', commit=c, target=base)

    def test_item1_a_trust_set_of_version_1(self):
        """M7: with a set of version 1 at the target neither the records nor a bootstrap are accepted."""
        old = self.repo.commit(dict(self.repo.b0_files, **below_trust(trust_files(self.w.keys, (A, B), version=1))), [self.repo.r0], 'version 1')
        c = self.repo.commit(dict(self.repo.b0_files, **{'a.txt': b'a\n'}), [old], 'C on version 1')
        self.use(self.w, c)
        self.w.run('pass', commit=c)
        self.push(self.la)
        self.rejected('item 1', 'allowed_signers', target=old)

    def test_item2_the_target(self):
        self.w.run('pass')
        self.push(self.la)
        self.rejected('item 2', target=self.repo.s1)
        self.rejected('item 2', target=self.repo.r0)
        root = self.repo.commit(dict(self.repo.b0_files, **{'a.txt': b'a\n'}), [], 'a root commit')
        self.rejected('item 2: the first parent of the commit, root', commit=root)
        x = self.repo.commit(dict(self.repo.b0_files, **{'x.txt': b'never gated\n'}), [self.repo.r0], 'X, not on the branch')
        self.use(self.w, self.repo.commit(dict(self.repo.b0_files, **{'y.txt': b'y\n'}), [x, self.repo.b0], 'the target is the second parent'))
        self.w.run('pass', commit=self.c)
        self.push(self.la)
        self.rejected('item 2: the first parent of the commit, ' + x)
        self.accepted(target=x)

    def test_a_signer_that_the_push_brings(self):
        """C2 is gated by a key that its parent C1 adds: the server's head decides, not the parent."""
        self.use(World(self))
        c1 = self.repo.commit(dict(self.repo.b0_files, **below_trust(trust_files(self.w.keys, (A, B)))), [self.repo.b0], 'C1')
        c2 = self.repo.commit(dict(self.repo.b0_files, **{'a.txt': b'a\n'}, **below_trust(trust_files(self.w.keys, (A, B)))), [c1], 'C2')
        self.use(self.w, c2)
        self.w.run('pass', commit=c2, ledger=self.lb)
        self.push(self.lb)
        self.rejected('item 2')
        self.accepted(target=c1)

    def test_item3_the_env(self):
        self.w.run('pass', key=self.key(env='other'))
        self.push(self.la)
        self.rejected('item 3', env='other')

    def test_item4_no_records(self):
        self.rejected('item 4: there is no record ref', word='none')
        self.w.run('pass', key=self.key(env='abc123def456'))
        self.push(self.la)
        self.rejected('item 4', word='none')

    def test_item4_fail_and_dead_run(self):
        self.w.run('fail')
        self.push(self.la)
        self.rejected('item 4', word='fail')
        self.use(World(self, signers=(A, B)))
        self.w.run('pending')
        self.push(self.la)
        self.rejected('item 4', word='fail')

    def test_item4_a_fail_of_another_signer(self):
        self.w.run('pass')
        self.push(self.la)
        self.fetch(self.lb)
        self.accepted()
        self.w.run('fail', ledger=self.lb)
        self.push(self.lb)
        self.rejected('item 4', word='fail')

    def test_item4_a_signer_that_is_not_listed(self):
        self.use(World(self))
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb)
        self.rejected('item 4', 'is not listed for ' + B, word='invalid')

    def test_item5_without_a_sandbox(self):
        self.w.run('pass', sandbox=NONE)
        self.push(self.la)
        self.rejected('item 5', word='pass')
        self.fetch(self.lb)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb)
        self.accepted()

    def test_item6_another_digest(self):
        for final in ('fail', 'pending'):
            with self.subTest(final):
                self.use(World(self, signers=(A, B)))
                self.w.run(final, checks=b'a false\n')
                self.w.run('pass')
                self.push(self.la)
                self.rejected('item 6', word='pass')
        self.w.run('pass', key=self.key(env='abc123def456'))
        self.push(self.la)
        self.accepted(env='abc123def456')

    def test_item7_a_record_that_is_named_and_missing(self):
        """Also when the record that names it lies under another key, and when it was never verified."""
        self.w.run('fail', checks=b'a false\n')
        self.push(self.la)
        self.fetch(self.lb)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb, drop=('0001.fail.json',))
        self.rejected('item 7')
        self.use(World(self, signers=(A, B)))
        self.w.run('pass')
        self.push(self.la)
        self.lb.know(self.tree, '7' * 64)
        self.w.run('pass', key=self.key(env='abc123def456'), ledger=self.lb)
        self.push(self.lb)
        self.rejected('item 7', '7' * 64, word='pass')

    def test_item8_a_late_root(self):
        """The first root is that of the oldest commit; a pass of the same or of another key that came later is late."""
        for checks in (FALSE_TRUE, World.CHECKS):
            with self.subTest(checks):
                self.use(World(self, signers=(A, B)))
                self.w.run('pass', checks=checks)
                self.push(self.la)
                self.w.run('pass', ledger=self.lb)
                self.push(self.lb)
                self.rejected('item 4', 'ends at a late root', word='invalid')

    def test_item8_a_late_pass_under_another_digest(self):
        self.w.run('pass')
        self.push(self.la)
        self.w.run('pass', ledger=self.lb, checks=FALSE_TRUE)
        self.push(self.lb)
        self.rejected('item 6', word='pass')

    def test_item8_no_first_root(self):
        """Two roots in the first commit, no root there, a file that is not readable alone there, one with the all-zero id beside the
        root, and the same pass alone in it."""
        self.w.run('pass')
        self.w.run('pass', ledger=self.lb, checks=FALSE_TRUE)
        self.push(self.la, self.lb)
        self.rejected('item 8: the record ref has no first root', word='invalid')
        good = {p: d for p, d in self.files.items() if A in p}
        path = next(p for p in good if 'pending' in p)
        for first in ({p: d for p, d in good.items() if p != path}, {path: b'{}'}, {path: ('160000', self.repo.s1)},
                      dict(good, **{path.replace('0000.pending', '0007.fail'): ('100644', '0' * 40)})):
            with self.subTest(sorted(first)):
                self.files, self.tip = first, None
                self.push()
                self.files = dict(good)
                self.push()
                self.rejected('item 8: the record ref has no first root', word='invalid')
        self.files, self.tip = {'README': b'x'}, None
        self.push()
        self.files = dict(good)
        self.push()
        self.accepted()

    def test_item8_a_fail_of_a_late_root(self):
        self.w.run('pass', checks=FALSE_TRUE)
        self.push(self.la)
        self.w.run('fail', ledger=self.lb)
        self.push(self.lb)
        self.rejected('item 4', word='fail')

    def test_forks(self):
        """Two passes that name the same latest record are both good; a fail on one branch of the fork stops the commit."""
        self.w.run('pass', checks=FALSE_TRUE)
        self.push(self.la)
        self.fetch(self.la, self.lb)
        self.w.run('pass')
        self.w.run('pass', ledger=self.lb)
        self.push(self.la, self.lb)
        self.accepted()
        self.w.run('fail', ledger=self.lb, checks=b'c true\n')
        self.push(self.lb)
        self.rejected('item 6', word='pass')

    def test_item9_where_a_file_belongs(self):
        self.w.run('pass')
        self.push(self.la)
        good, tip = dict(self.files), self.tip
        path = next(p for p in good if 'pass' in p)
        base, dig, env, who, name = path.split('/')
        moved = {'another base': (self.repo.r0, dig, env, who, name), 'no base': ('root', dig, env, who, name), 'another digest': (base, '0' * 64, env, who, name),
                 'another env': (base, dig, 'abc123def456', who, name), 'another signer': (base, dig, env, B, name),
                 'another seq': (base, dig, env, who, '0003.pass.json'), 'another result': (base, dig, env, who, '0001.fail.json')}
        for what, place in moved.items():
            with self.subTest(what):
                self.files, self.tip = dict(good, **{'/'.join(place): good[path]}), tip
                self.push()
                self.rejected('item 9', 'it says the ')
        self.files, self.tip = {p.replace('/%s/' % A, '/%s/' % B): d for p, d in good.items()}, tip
        self.push()
        self.rejected('item 9', 'its signer %s is not that of its directory' % A, word='invalid')
        here = '/'.join((base, dig, env, who))
        blob = self.repo.blob(good[path])
        for what, (where, data) in {
                'a file at the top': ('README', b'x'), 'a log': (here + '/0000.log', b'x'), 'the lock': (here + '/lock', b''), 'a dotfile': (here + '/.x', b''),
                'a .sig': (path + '.sig', b'x'), 'a file that is too deep': (here + '/x/0001.pass.json', good[path]), 'a newline': (here + '/\nci accepted', b'x'),
                'a file that is not readable': (here + '/0002.pending.json', b'{}'), 'a record of version 1': (here + '/0002.fail.json', b'{"schema":"check-record/1"}'),
                'a link': (here + '/0002.pass.json', ('120000', blob)), 'a submodule': (here + '/0002.pass.json', ('160000', self.repo.s1)),
                'a mode': (here + '/0002.pass.json', ('100664', blob)), 'an env `..`': ('/'.join((base, dig, '...'[:2], who, name)), good[path]),
                'the all-zero id': (here + '/0002.pass.json', ('100644', '0' * 40)), 'a directory with it': ('x', ('40000', '0' * 40)),
                'a directory with it in the place of a file': (here + '/0002.pass.json', ('40000', '0' * 40)),
                'a blob that is missing': (here + '/0002.pass.json', ('100644', 'e' * 40))}.items():
            with self.subTest(what):
                self.files, self.tip = dict(good, **{where: data}), tip
                self.push()
                out = self.rejected('item 9')
                self.assertEqual(out.count('\nci '), 1, out)
                if what in ('a link', 'a mode'):
                    self.assertIn('it is not an ordinary file', out)
        self.files, self.tip = dict(good, **{path: ('100755', blob)}), tip
        self.push()
        self.accepted()
        self.files.update({'x%d' % n: b'' for n in range(9)})
        self.push()
        self.rejected('item 9: 4 more files')

    def test_item9_a_fail_that_was_moved_out_of_sight(self):
        """B's pass names A's fail. The fail lies under another base, where item 6 does not look."""
        self.w.run('fail', checks=b'a false\n')
        self.push(self.la)
        self.fetch(self.lb)
        self.w.run('pass', ledger=self.lb)
        self.push(self.lb)
        self.files = {p.replace(self.repo.b0, self.repo.r0) if '/%s/' % A in p else p: d for p, d in self.files.items()}
        self.push()
        out = self.rejected('item 9', word='pass')
        self.assertNotIn('item 6', out)
        self.assertNotIn('item 7', out)

    def test_a_mirror_that_is_malformed(self):
        """A tree that has one name twice (git shows both), and one whose directory is not there."""
        self.w.run('pass')
        self.push(self.la)
        top = git(self.repo.path, 'ls-tree', self.tip).split()
        for entries in ([('40000', top[3], top[2]), ('40000', top[3], self.repo.tree({}))], [('40000', top[3], top[2]), ('40000', 'x', 'e' * 40)],
                        [('40000', top[3] + '/' + digest(World.CHECKS), top[2])]):
            self.repo.ref(REF2 + self.tree, self.repo.commit_tree(self.repo.raw_tree(entries), [self.tip], 'malformed'))
            self.rejected('item 9')

    def test_an_all_zero_directory_in_the_history(self):
        """What the commit that held it had added cannot be known: no first root, at any depth."""
        self.w.run('pass')
        for path in ('x', 'a/b/c/d/e/f'):
            with self.subTest(path):
                self.files, self.tip = {path: ('40000', '0' * 40)}, None
                self.push()
                self.files = {}
                self.push(self.la)
                self.rejected('item 8: the record ref has no first root')

    def test_an_entry_with_another_mode_in_the_history(self):
        """git reads on below a directory 40755, so a record there came first."""
        self.w.run('pass')
        tree = self.repo.tree({'0000.pending.json': b'x'})
        for path, entry in (('x', ('40755', tree)), ('x', ('40700', tree)), ('a/b/c/d/e/f', ('100664', self.repo.blob(b'x'))), ('x', ('40755', '0' * 40))):
            with self.subTest((path, entry)):
                self.files, self.tip = {path: entry}, None
                self.push()
                self.files = {}
                self.push(self.la)
                self.rejected('item 8: the record ref has no first root', 'with the mode ' + entry[0])

    def test_an_entry_with_another_mode_in_the_commit(self):
        """An old project can hold 100664, which git reads as 100644: that is no matter of the records."""
        x = self.repo.blob(b'x')
        base = self.repo.commit(dict(self.repo.b0_files, **{'old.sh': ('100664', x)}), [self.repo.r0], 'an old mode')
        self.use(self.w, self.repo.commit(dict(self.repo.b0_files, **{'old.sh': ('100664', x), 'd': ('40755', self.repo.tree({'x': b'x'}))}), [base], 'C'))
        self.w.run('pass', commit=self.c)
        self.push(self.la)
        self.accepted(target=base)

    def test_item10_a_merge_in_the_record_ref(self):
        self.w.run('pass')
        first = self.push(self.la)
        other = self.repo.commit(self.files, [], 'another history')
        self.push(parents=[first, other])
        self.rejected('item 10', word='pass')
        self.push(parents=[self.tip])
        self.rejected('item 10', word='pass')

    def test_item11_the_trust_set_of_the_commit(self):
        for change, ok in (({'.check-record/envs': b'none\nnone\n'}, False), ({'.check-record': b'a file'}, False), ({}, True), (None, True),
                           (below_trust(trust_files(self.w.keys, (A, B), version=1)), False)):
            with self.subTest(change and sorted(change)):
                files = {'tracked.txt': b'tracked\n', 'a.txt': b'c\n'}
                if change is not None and '.check-record' not in change:
                    files = dict(self.repo.b0_files, **files)
                c = self.repo.commit(dict(files, **change or {}), [self.repo.b0], 'C')
                self.use(self.w, c)
                self.la = Ledger(tempfile.mkdtemp(dir=self.w.tmp), self.w.keys, A)
                self.w.run('pass', commit=c, ledger=self.la)
                self.push(self.la)
                self.accepted() if ok else self.rejected('item 11', word='pass')

    def test_the_steps_behind_the_digest(self):
        """A listed signer tells other steps under the digest that is required: seen with the file, not with the digest alone."""
        real = statement

        def lying(*args, **kv):
            st = real(*args, **kv)
            st['predicate']['steps'][0]['command'] = 'false'
            return st
        globals()['statement'] = lying
        self.addCleanup(globals().__setitem__, 'statement', real)
        self.w.run('pass')
        self.push(self.la)
        self.accepted()
        self.rejected('its steps, commands or ignored paths', word='invalid', digest=None, checks=self.w.checks_file)

    def test_the_audit_warns(self):
        """The records of one principal that do not follow each other give a warning and no refusal."""
        self.w.run('aborted', key=self.key(env='abc123def456'), edit=lambda p: p.update(ledgerSeq=1, ledgerPrev='4' * 64))
        self.w.run('pass')
        self.push(self.la)
        self.assertIn('audit: %s: the record of the ledgerSeq 1 does not name the one before it' % A, self.accepted())

    def test_what_is_over_a_limit_is_not_accepted(self):
        self.w.run('pass')
        self.push(self.la)
        for name, value, why in (('MAX_PATHS', 1, 'more than 1 paths'), ('MAX_FILE', 100, 'larger than 100'),
                                 ('MAX_OBJECTS', 3, 'more to read than the 3 objects'), ('MAX_BYTES', 500, 'or 500 bytes')):
            real = getattr(V, name)
            setattr(V, name, value)
            self.addCleanup(setattr, V, name, real)
            out = self.rejected(why)
            if name == 'MAX_FILE':
                self.assertRegex(out, 'the blob [0-9a-f]{40} is larger than 100 bytes')   # said before its bytes are read
            setattr(V, name, real)
        self.accepted()


class Refs(CIBase):
    """M2, N1 and N3: the ids of the two refs, and their whole histories."""

    def setUp(self):
        super().setUp()
        self.w.run('pass')
        self.push(self.la)

    def test_what_is_missing(self):
        for name in ('target', 'env', 'record_ref', 'old_record_ref', 'digest'):
            for value in (None, ''):
                self.undecided('--%s' % name.replace('_', '-'), **{name: value})
        args = self.args()
        args.remove('--require-objects')
        self.assertEqual(verify(*args)[:2], (2, ''))
        for name in ('--record-ref', '--old-record-ref', '--target', '--env'):
            rc, out, err = verify(*self.args(), name, 'none')
            self.assertEqual((rc, out), (2, ''))
            self.assertIn('is given twice', err)
        self.undecided('not both', checks=self.w.checks_file)
        self.undecided('is not a commit', target='e' * 40)
        self.undecided('is not a commit', commit='e' * 40)

    def test_names_for_the_two_commits(self):
        """A tag that somebody pushes wins over the branch of its name, so the verifier takes ids only."""
        self.accepted()
        for option, oid in (('target', self.repo.b0), ('commit', self.c)):
            self.repo.ref('refs/heads/x', oid)
            tag = git(self.repo.path, 'hash-object', '-t', 'tag', '-w', '--stdin',
                      data=('object %s\ntype commit\ntag x\ntagger T <t@example.invalid> %s\n\nx\n' % (oid, DATE)).encode())
            for bad in ('x', 'refs/heads/x', oid[:39], oid.upper(), oid + '^0', oid + '0' * 24, tag):
                with self.subTest((option, bad)):
                    self.undecided('--%s takes the full object id' % option, **{option: bad})
        for bad in ('0' * 63, 'A' * 64, '0' * 65):
            self.undecided('--digest is not 64', digest=bad)
        for bad in ('..', 'a/b', 'a' * 65):
            self.undecided('--env is not an env id', env=bad)

    def test_the_record_ref(self):
        """The id of the server against the ref that is there: not fetched, older, newer, `none` while it is there, no id."""
        older = self.tip
        self.w.run('pass', key=self.key(env='abc123def456'))
        newer = self.push(self.la)
        name = REF2 + self.tree
        self.undecided('at ' + newer, record_ref=older)
        self.repo.ref(name, older)
        self.undecided('at ' + older, record_ref=newer)
        self.undecided('says none', record_ref='none')
        self.repo.ref(name, '')
        self.undecided('is not there', record_ref=newer)
        for bad in ('0' * 40, older[:39], older.upper(), older + '0' * 24, 'None', name, ' ' + older):
            self.undecided('takes the full object id', record_ref=bad)
        self.repo.ref(name, newer)
        self.accepted()

    def test_the_ref_of_version_1(self):
        older = self.old({'README': b'x'})
        newer = self.old({'README': b'x'}, {self.old_path(): b'x'})
        name = REF1 + self.tree
        self.undecided('at ' + newer, old_record_ref=older)
        self.undecided('says none', old_record_ref='none')
        self.repo.ref(name, older)
        self.undecided('at ' + older, old_record_ref=newer)
        self.accepted()
        self.repo.ref(name, '')
        self.undecided('is not there', old_record_ref=newer)
        self.undecided('takes the full object id', old_record_ref=newer[:12])
        self.accepted()

    def test_a_name_that_only_ends_in_the_one_asked_for(self):
        """N1: refs/heads/refs/check-record/1/<tree> is another ref, for both."""
        bad = self.repo.commit({self.old_path(): b'x'}, [], 'x')
        for prefix in ('refs/heads/', 'refs/tags/', 'refs/'):
            self.repo.ref(prefix + REF1 + self.tree, bad)
            self.repo.ref(prefix + REF2 + self.tree, bad)
        self.accepted()
        self.repo.ref(REF2 + self.tree, '')
        self.rejected('item 4: there is no record ref', word='none')
        self.undecided('is not there', record_ref=bad)

    def test_a_ref_that_git_cannot_read(self):
        path = os.path.join(self.repo.path, '.git', REF1 + self.tree)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for text in ('not an id\n', 'ref: refs/heads/nowhere\n', ''):
            with self.subTest(text):
                with open(path, 'w') as f:
                    f.write(text)
                self.undecided(REF1 + self.tree, old_record_ref='none')

    def cut(self, ref):
        """A repository with everything but the history of REF, which is fetched with --depth 1."""
        path = os.path.join(tempfile.mkdtemp(dir=self.w.tmp), 'shallow')
        subprocess.run(['git', 'init', '-q', path], check=True, env=tool_env(), timeout=60)
        for name, oid in (('c', self.c), ('t', self.repo.b0)):
            self.repo.ref('refs/heads/' + name, oid)
        whole = REF1 if ref == REF2 else REF2
        git(path, 'fetch', '-q', 'file://' + self.repo.path, 'refs/heads/*:refs/remotes/o/*', *(['%s*:%s*' % (whole, whole)]))
        git(path, 'fetch', '-q', '--depth', '1', 'file://' + self.repo.path, '%s*:%s*' % (ref, ref))
        return path

    def test_a_history_that_is_cut(self):
        self.w.run('pass', key=self.key(env='abc123def456'))
        self.push(self.la)
        self.old({'README': b'x'}, {'README': b'y'})
        self.accepted()
        for ref in (REF2, REF1):
            with self.subTest(ref):
                self.undecided('is cut at', repo=self.cut(ref))

    def test_a_second_parent_that_is_cut(self):
        ghost = 'e' * 40
        self.push(parents=[self.tip, ghost])
        self.undecided('is cut at ' + ghost)
        self.repo.ref(REF2 + self.tree, first := self.repo.commit(self.files, [], 'whole'))
        self.accepted()
        self.repo.ref(REF1 + self.tree, self.repo.commit({}, [first, ghost], 'cut'))
        self.undecided('is cut at ' + ghost)

    def test_a_ref_that_is_no_commit(self):
        """The server has it, so it is fetched as it is, and the commit is rejected."""
        good = self.tip
        tag = git(self.repo.path, 'hash-object', '-t', 'tag', '-w', '--stdin',
                  data=('object %s\ntype commit\ntag x\ntagger T <t@example.invalid> %s\n\nx\n' % (good, DATE)).encode())
        for oid in (tag, self.repo.blob(b'x'), self.repo.tree({}), self.repo.commit_tree(self.repo.s1, [], 'its tree is a commit')):
            with self.subTest(oid):
                self.repo.ref(REF2 + self.tree, oid)
                self.rejected('item ')
                self.repo.ref(REF2 + self.tree, good)
                self.repo.ref(REF1 + self.tree, oid)
                self.rejected('item 12', word='pass')
                self.repo.ref(REF1 + self.tree, '')

    def test_a_record_that_comes_after_the_decision(self):
        """N3: nothing fetched, the same decision; fetched with the old id, none; fetched with the new id, rejected."""
        before = self.args()
        first = verify(*before)
        self.assertEqual(first[0], 0)
        self.fetch(self.lb)
        self.w.run('fail', ledger=self.lb)
        old = self.tip
        new = self.push(self.lb)
        self.repo.ref(REF2 + self.tree, old)
        self.assertEqual(verify(*before), first)
        self.repo.ref(REF2 + self.tree, new)
        self.assertEqual(verify(*before)[:2], (2, ''))
        self.rejected('item 4', word='fail')


class OldRecords(CIBase):
    """Section 9.5 and item 12: a pass of this version beside a record of version 1."""

    def setUp(self):
        super().setUp()
        self.w.run('pass')
        self.push(self.la)

    def test_an_old_record_stops_the_commit(self):
        """M1: whatever its result and bytes, and also when a commit on top took it away; also a version 1 pass."""
        for name, trees in {'a fail': [{self.old_path(): b'x'}], 'a pass': [{self.old_path(result='pass'): b''}],
                            'a commit on top without it': [{self.old_path(): b'x'}, {}], 'far down': [{}, {self.old_path(): b'x'}, {'a': b''}, {'b': b''}],
                            'any file there': [{'%s/x/none/y' % self.repo.b0: b''}], 'deeper': [{'%s/x/none/y/z/0/1' % self.repo.b0: b''}],
                            'a link': [{'%s/x/none/y' % self.repo.b0: ('120000', self.repo.blob(b'x'))}]}.items():
            with self.subTest(name):
                self.old(*trees)
                out = self.rejected('item 12', 'change the content of the commit', word='pass')
                self.assertIn(self.repo.b0 + '/', out)

    def test_a_fail_under_the_second_parent(self):
        """M1."""
        side = self.old({self.old_path(): b'x'})
        main = self.old({'README': b''})
        self.old({'README': b''}, parents=[main, side])
        self.rejected('item 12', side, word='pass')

    def test_what_does_not_stop_it(self):
        """Another base, another env, a file that is not below the env, an empty directory."""
        empty = self.repo.tree({})
        self.old({self.old_path(base=self.repo.r0): b'x', self.old_path(env='abc123def456'): b'x', self.repo.b0 + '/x/y': b'',
                  self.repo.b0 + '/z/none': b'a file', self.repo.b0 + '/e/none': ('40000', empty), 'root/x/none/y': b''})
        self.accepted()

    def test_trees_that_cannot_be_read(self):
        for path, entry in ((self.repo.b0 + '/x', ('40000', 'e' * 40)), (self.repo.b0 + '/x/none', ('40000', '0' * 40)), ('elsewhere', ('40000', 'e' * 40)),
                            (self.repo.b0, ('40000', self.repo.blob(b'x')))):
            with self.subTest(path):
                self.old({path: entry}, {})
                self.rejected('item 12', 'cannot be read whole', word='pass')

    def test_directories_with_another_mode(self):
        """git takes 40755 and 40700 for directories and lists what is below; 040000 is a directory for the verifier too."""
        names = [self.repo.b0, '1' * 64, 'none', A]
        for at in range(4):
            for mode in ('40755', '40700', '040000'):
                with self.subTest((at, mode)):
                    tree = self.repo.tree({'0001.fail.json': b'x'})
                    for n in (3, 2, 1, 0):
                        tree = self.repo.raw_tree([(mode if n == at else '40000', names[n], tree)])
                    old = self.repo.commit_tree(tree, [], 'old')
                    self.repo.ref(REF1 + self.tree, self.repo.commit_tree(self.repo.tree({}), [old], 'on top'))
                    self.rejected('item 12', 'has a record of version 1' if mode == '040000' else 'with the mode ' + mode, word='pass')
        self.old({'elsewhere': ('100664', self.repo.blob(b'x'))})
        self.rejected('item 12', 'with the mode 100664', word='pass')

    def test_a_bomb_of_trees(self):
        """Each level names the one below ten times: 10^30 paths, thirty trees."""
        tree = self.repo.tree({'0': b''})
        for _ in range(30):
            tree = self.repo.raw_tree([('40000', str(n), tree) for n in range(10)])
        self.repo.ref(REF1 + self.tree, self.repo.commit_tree(tree, [], 'bomb'))
        self.accepted()
        self.repo.ref(REF1 + self.tree, '')
        self.repo.ref(REF2 + self.tree, self.repo.commit_tree(tree, [self.tip], 'bomb'))
        self.rejected('item 9')


class Hostile(CIBase):
    """Nothing in the examined repository but its stored objects and refs has a say."""

    def setUp(self):
        super().setUp()
        self.w.run('pass')
        self.push(self.la)

    def test_its_configuration_runs_nothing(self):
        good = self.tip
        self.w.run('pass', commit='e' * 40, key=self.key(FALSE_TRUE), parents=[self.repo.b0], checks=FALSE_TRUE)
        bad = self.push(self.la)
        self.repo.ref(REF2 + self.tree, good)
        ran = os.path.join(self.w.tmp, 'ran')
        script = self.w.file('script', b'#!/bin/sh\ntouch %s\nexit 1\n' % ran.encode())
        os.chmod(script, 0o755)
        hooks = os.path.join(self.w.tmp, 'hooks')
        os.mkdir(hooks)
        for name in ('post-checkout', 'reference-transaction', 'post-index-change', 'pre-auto-gc'):
            shutil.copy(script, hooks)
            os.rename(os.path.join(hooks, 'script'), os.path.join(hooks, name))
        for k, v in {'core.hooksPath': hooks, 'core.fsmonitor': script, 'core.pager': script, 'pager.for-each-ref': script, 'core.sshCommand': script,
                     'core.gitProxy': script, 'core.alternateRefsCommand': script, 'core.editor': script, 'credential.helper': script, 'diff.external': script,
                     'alias.cat-file': '!' + script, 'alias.rev-parse': '!' + script, 'filter.x.smudge': script, 'gpg.ssh.program': script, 'gc.auto': '1',
                     'remote.o.url': 'ext::' + script, 'remote.o.promisor': 'true', 'remote.o.partialCloneFilter': 'blob:none', 'remote.o.uploadpack': script,
                     'protocol.ext.allow': 'always', 'core.repositoryFormatVersion': '1', 'extensions.partialClone': 'o'}.items():
            git(self.repo.path, 'config', k, v)
        self.accepted(record_ref=good, old_record_ref='none')
        with open(os.path.join(self.repo.path, '.git', REF2 + self.tree), 'w') as f:
            f.write(bad + '\n')
        self.rejected('item 6', record_ref=bad, old_record_ref='none')
        self.undecided('is not a commit', target='e' * 40)
        self.assertFalse(os.path.exists(ran))
        with contextlib.suppress(AssertionError):
            git(self.repo.path, 'cat-file', '-t', 'e' * 40, GIT_ALLOW_PROTOCOL='ext')
        self.assertTrue(os.path.exists(ran), 'the setup is not hostile: plain git runs nothing')

    def test_the_environment_of_the_caller(self):
        for k, v in {'GIT_DIR': '/nonexistent', 'GIT_OBJECT_DIRECTORY': '/nonexistent', 'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.x',
                     'GIT_CONFIG_VALUE_0': 'y', 'GIT_REPLACE_REF_BASE': 'refs/heads', 'GIT_TRACE': '1', 'SSH_AUTH_SOCK': '/nonexistent'}.items():
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k)
        self.repo.ref = lambda name: self.tip if name.startswith(REF2) else 'none'
        self.accepted()

    def test_objects_as_they_are_stored(self):
        """A replacement ref that shows S1 for a commit without records changes nothing; a graft file that is not empty is exit 2."""
        x = self.repo.commit(dict(self.repo.b0_files, **{'a.txt': b'not gated\n'}), [self.repo.b0], 'X')
        git(self.repo.path, 'replace', x, self.repo.s1)
        self.undecided('is not there', commit=x)
        self.rejected('item 4: there is no record ref', commit=x, record_ref='none')
        more = self.repo.commit(dict(self.repo.b0_files, **below_trust(trust_files(self.w.keys))), [self.repo.r0], 'fewer signers')
        git(self.repo.path, 'replace', self.repo.b0, more)
        self.accepted()
        grafts = os.path.join(self.repo.path, '.git', 'info', 'grafts')
        os.makedirs(os.path.dirname(grafts), exist_ok=True)
        open(grafts, 'w').close()
        self.accepted()
        with open(grafts, 'w') as f:
            f.write('%s\n' % self.repo.s1)
        self.undecided('graft file')
        self.assertEqual(self.w.key_mode()[:2], (2, ''))
        self.assertEqual(verify('bootstrap', '--repo', self.repo.path, '--commit', self.c, '--target', self.repo.b0, '--owner-signers',
                                os.path.join(KEYS, 'owner.signers'))[:2], (2, ''))
        os.unlink(grafts)
        os.symlink('/dev/null', grafts)
        self.undecided('graft file')

    def test_an_object_whose_bytes_are_not_its_own(self):
        """A loose object of another content under the id of the trust file."""
        def loose(oid):
            return os.path.join(self.repo.path, '.git', 'objects', oid[:2], oid[2:])
        oid = git(self.repo.path, 'rev-parse', self.repo.b0 + ':.check-record/envs')
        os.chmod(loose(oid), 0o644)
        shutil.copy(loose(self.repo.blob(b'none\nother\n')), loose(oid))
        self.undecided('are not its own')

    def test_commits_and_trees_that_are_malformed(self):
        """Objects that git stores when it is told to; their bytes have the right id."""
        def raw(kind, data):
            return git(self.repo.path, 'hash-object', '-t', kind, '-w', '--literally', '--stdin', data=data)
        tree, entry = self.repo.tree_of(self.tip), bytes.fromhex(self.repo.blob(b'x'))
        good = b'tree %s\n' % tree.encode()
        rest = b'author T <t@example.invalid> 1 +0000\ncommitter T <t@example.invalid> 1 +0000\n'
        for data in (b'', b'x' + good + rest, good[:-2] + b'\n' + rest, good.upper() + rest, good + b'parent x\n' + rest,
                     good + rest + b'parent %s\n' % self.tip.encode(), good + good + rest, good + rest + good):
            with self.subTest(data[:60]):
                self.loose_ref(REF1 + self.tree, raw('commit', data + b'\nx\n'))
                self.rejected('item 12', 'is malformed', word='pass')
        for data in (b'100644 a', b'100644 a\0' + entry[:-1], b'100644a\0' + entry, b'100648 a\0' + entry, b'0100644 a\0' + entry, b'100644 \0' + entry,
                     b'100644 .\0' + entry, b'100644 ..\0' + entry, b'100644 a/b\0' + entry):
            with self.subTest(data[:12]):
                self.loose_ref(REF1 + self.tree, self.repo.commit_tree(raw('tree', data), [], 'malformed'))
                self.rejected('item 12', 'is malformed', word='pass')

    def loose_ref(self, name, oid):
        path = os.path.join(self.repo.path, '.git', name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(oid + '\n')

    def test_a_git_that_fails(self):
        """Each question to git, answered by a failure: no decision."""
        real = shutil.which('git')
        for pattern, why in (('*--show-object-format*', 'the object format of'), ('*init*', 'cannot make a repository to read with'),
                             ('*--git-path*', 'cannot find'), ('*cat-file*', 'git cat-file ended'), ('*for-each-ref*', 'cannot read the ref')):
            script = self.w.file('bin/git', ('#!/bin/sh\ncase "$*" in %s) exit 1;; esac\nexec %s "$@"\n' % (pattern, real)).encode())
            os.chmod(script, 0o755)
            args = self.args()
            with self.subTest(pattern), mock.patch.dict(os.environ, PATH=os.path.dirname(script) + os.pathsep + os.environ['PATH']):
                rc, out, err = verify(*args)
                self.assertEqual((rc, out), (2, ''), err)
                self.assertIn(why, err)

    def test_a_worktree_and_borrowed_objects(self):
        """A linked worktree, and a clone that borrows the objects of another repository."""
        work, clone = os.path.join(self.w.tmp, 'work'), os.path.join(self.w.tmp, 'clone')
        git(self.repo.path, 'worktree', 'add', '-q', '--detach', work, self.c)
        ids = dict(record_ref=self.tip, old_record_ref='none')
        self.accepted(repo=work, **ids)
        git(self.w.tmp, 'clone', '-q', '--shared', '--no-checkout', self.repo.path, clone)
        git(clone, 'update-ref', REF2 + self.tree, self.tip)
        self.accepted(repo=clone, **ids)


class Bootstrap(unittest.TestCase):
    """Section 10.4: C adds the three trust files on R0 and carries the owner's commit signature."""

    def setUp(self):
        self.w = World(self)
        self.repo = self.w.repo
        self.owner_signers = os.path.join(KEYS, 'owner.signers')

    def signed(self, files, parents, signer=OWNER, repo=None, ns='git', tree=None, header=None, times=1, kind=None, flags='0x05'):
        """A commit signed the way git signs one: an SSH signature of the object without its signature header, in that header."""
        repo = repo or self.repo
        head = b'tree %s\n' % (tree or repo.tree(files)).encode() + b''.join(b'parent %s\n' % p.encode() for p in parents)
        head += b'author T <t@example.invalid> %s\ncommitter T <t@example.invalid> %s\n' % (DATE.encode(), DATE.encode())
        body = b'\nAdd the trust set\n'
        if kind:
            sig = forge('sign', kind, 'ssh:qargi-owner', ns, flags, '3', data=head + body)
        elif signer:
            sig = self.w.keys.sign(signer, head + body, ns=ns)
        if kind or signer:
            name = header or (b'gpgsig' if repo.fmt == 'sha1' else b'gpgsig-sha256')
            head += (name + b' ' + sig.rstrip(b'\n').replace(b'\n', b'\n ') + b'\n') * times
        return git(repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=head + body)

    def trust_added(self, **over):
        return {'tracked.txt': b'tracked\n', **below_trust(dict(trust_files(self.w.keys), **over))}

    def boot(self, c, repo=None, target=None):
        repo = repo or self.repo
        rc, out, err = verify('bootstrap', '--repo', repo.path, '--commit', c, '--target', target or first_parent(repo, c), '--owner-signers', self.owner_signers)
        self.assertEqual(err, '')
        return rc, out

    def refused(self, why, c, **kv):
        rc, out = self.boot(c, **kv)
        self.assertEqual(rc, 1, out)
        self.assertIn('bootstrap rejected: ' + why, out)

    def test_accepted(self):
        """Without any record ref, and with stale ones (N2); in a sha256 repository too."""
        c = self.signed(self.trust_added(), [self.repo.r0])
        self.assertEqual(self.boot(c), (0, 'bootstrap accepted signer=%s\n' % OWNER))
        self.repo.ref(REF1 + self.repo.tree_of(c), self.repo.s1)
        self.assertEqual(self.boot(c)[0], 0)
        repo = Repo(self.w.tmp, self.w.keys, 'sha256')
        self.assertEqual(self.boot(self.signed(self.trust_added(), [repo.r0], repo=repo), repo)[0], 0)

    def test_the_change_from_version_1(self):
        """M7: refused on a set of version 1, accepted after its removal, and the same on a second branch."""
        for branch in ('one', 'two'):
            old = self.repo.commit(dict(self.trust_added(**trust_files(self.w.keys, version=1)), branch=branch.encode()), [self.repo.r0], 'version 1')
            self.refused('item 1: the parent already has', self.signed(dict(self.trust_added(), branch=branch.encode()), [old]))
            plain = self.repo.commit({'tracked.txt': b'tracked\n', 'branch': branch.encode()}, [old], 'without a trust set')
            self.assertEqual(self.boot(self.signed(dict(self.trust_added(), branch=branch.encode()), [plain]))[0], 0)
            self.refused('item 2', self.signed(dict(self.trust_added(**trust_files(self.w.keys, version=1)), branch=branch.encode()), [plain]))

    def test_the_signature(self):
        files, on = self.trust_added(), [self.repo.r0]
        self.refused('item 3: the commit does not carry exactly one', self.signed(files, on, signer=None))
        self.refused('item 3: the commit does not carry exactly one', self.signed(files, on, times=2))
        self.refused('item 3: the commit does not carry exactly one', self.signed(files, on, header=b'gpgsig-sha256'))
        self.refused('item 3: the commit signature does not verify', self.signed(files, on, signer=A))
        self.refused('item 3: the commit signature does not verify', self.signed(files, on, ns='file'))
        c = self.signed(files, on)
        raw = subprocess.run(['git', '-C', self.repo.path, 'cat-file', 'commit', c], stdout=subprocess.PIPE, check=True, env=tool_env(), timeout=60).stdout
        for old, new in ((b'Add the', b'Add a'), (b'-----BEGIN', b'----BEGIN'), (b'gpgsig -----BEGIN SSH SIGNATURE-----', b'gpgsig nothing')):
            c2 = git(self.repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=raw.replace(old, new))
            self.refused('item 3', c2)
        c2 = git(self.repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=raw.replace(b'U1NIU0lHAAAAAQ', b'U1NIU0lHAAAAAg'))
        self.refused('item 3: the commit signature is not SSHSIG version 1', c2)

    def test_the_touch_of_a_hardware_key(self):
        """M8. ssh-keygen says Good to each of these signatures."""
        self.owner_signers = self.w.file('hw.signers', ''.join('%s namespaces="git" %s\n' % (OWNER, forge('pub', k, 'ssh:qargi-owner').decode().strip())
                                                                for k in ('sk-ed25519', 'sk-ecdsa')).encode())
        for kind in ('sk-ed25519', 'sk-ecdsa'):
            for flags, ok in (('0x00', False), ('0x04', False), ('0x01', True), ('0x05', True)):
                with self.subTest(kind=kind, flags=flags):
                    c = self.signed(self.trust_added(), [self.repo.r0], kind=kind, flags=flags)
                    if ok:
                        self.assertEqual(self.boot(c)[0], 0)
                    else:
                        self.refused('item 3: the signature of the hardware key does not show touch', c)

    def test_the_target(self):
        r = self.repo
        r1 = r.commit({'tracked.txt': b'tracked\n', 'evil.txt': b'evil\n'}, [r.r0], 'not gated')
        r2 = r.commit({'tracked.txt': b'tracked\n', 'evil.txt': b'evil\n', 'b': b'b\n'}, [r1], 'moved on')
        c = self.signed(dict(self.trust_added(), **{'evil.txt': b'evil\n'}), [r1])
        for target in (r.r0, r2, c):
            self.refused("item 1: the commit's one parent %s is not the target %s" % (r1, target), c, target=target)
        self.assertEqual(self.boot(c, target=r1)[0], 0)
        r.ref('refs/heads/r1', r1)
        r.ref('refs/heads/c', c)
        rc, out, err = verify('bootstrap', '--repo', r.path, '--commit', 'refs/heads/c', '--target', r1, '--owner-signers', self.owner_signers)
        self.assertEqual((rc, out), (2, ''), err)
        self.assertIn('--commit takes the full object id', err)
        for extra, says in (([], '--target is missing'), (['--target', ''], '--target is missing'), (['--target', 'nowhere'], 'takes the full object id'),
                            (['--target', 'refs/heads/r1'], '--target takes the full object id'), (['--target', r1[:39]], 'takes the full object id')):
            rc, out, err = verify('bootstrap', '--repo', r.path, '--commit', c, '--owner-signers', self.owner_signers, *extra)
            self.assertEqual((rc, out), (2, ''), err)
            self.assertIn(says, err)

    def test_the_parents(self):
        self.refused('item 1: the commit has 2 parents', self.signed(self.trust_added(), [self.repo.r0, self.repo.b0]))
        self.refused('item 1: the commit has 0 parents', self.signed(self.trust_added(), []), target=self.repo.r0)
        self.refused('item 1: the parent already has', self.signed(dict(self.repo.b0_files, **{'.check-record/envs': b'none\nx\n'}), [self.repo.b0]))

    def test_other_changes(self):
        """Whatever else differs: a file changed, added, removed or of another mode, an empty directory, a fourth or a missing trust file."""
        plain = self.trust_added()
        blob = self.repo.blob(b'tracked\n')
        without = {k: v for k, v in plain.items() if not k.endswith('envs')}
        for name, files in {'changed': dict(plain, **{'tracked.txt': b'changed\n'}), 'added': dict(plain, x=b''), 'removed': {k: v for k, v in plain.items() if k != 'tracked.txt'},
                            'a mode': dict(plain, **{'tracked.txt': ('100755', blob)}), 'an old mode': dict(plain, **{'tracked.txt': ('100664', blob)}),
                            'a fourth file': dict(plain, **{'.check-record/x': b''}), 'two files': without, 'a link': dict(without, **{'.check-record/envs': ('120000', blob)}),
                            'an empty directory': dict(plain, x=('40000', self.repo.tree({}))), 'a submodule': dict(plain, x=('160000', self.repo.s1)),
                            'the all-zero id': dict(plain, x=('40000', '0' * 40)), 'nothing': {'tracked.txt': b'tracked\n'}}.items():
            with self.subTest(name):
                self.refused('item 2', self.signed(files, [self.repo.r0]))
        self.refused('item 2: .check-record/envs repeats', self.signed(self.trust_added(envs=b'none\nnone\n'), [self.repo.r0]))
        line = trust_files(self.w.keys)['allowed_signers']
        self.refused('item 2: .check-record/allowed_signers: one key', self.signed(self.trust_added(allowed_signers=line + line.replace(b'a1', b'a2', 1)), [self.repo.r0]))

    def test_a_submodule_that_is_to_be_ignored(self):
        """Neither the .gitmodules of the work tree nor the configuration hides an added submodule."""
        gm = {'tracked.txt': b'tracked\n', '.gitmodules': b'[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n'}
        r1 = self.repo.commit(gm, [self.repo.r0], 'R1')
        git(self.repo.path, 'checkout', '-q', '--detach', r1)
        git(self.repo.path, 'config', 'diff.ignoreSubmodules', 'all')
        self.assertEqual(self.boot(self.signed(dict(self.trust_added(), **gm), [r1]))[0], 0)
        self.refused("item 2: the commit does not differ", self.signed(dict(self.trust_added(), sub=('160000', self.repo.s1), **gm), [r1]))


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


sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
import owner_sig as O  # the test compares the verifier with it; the verifier never imports it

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
        self.v = V
        self.tmp = tempfile.mkdtemp(prefix='crv-owner.')
        self.addCleanup(shutil.rmtree, self.tmp, True)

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
                   'check-record/2', 'git,qargi-grant/1'):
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
        for allowed, code in ((b'a namespaces="check-record/2" ' + ed.encode() + b'\n', 'signers-not-distinct'),
                              (('a namespaces="check-record/2" ssh-ed25519 %s\n' % as_ed).encode(), 'signers-not-distinct'),
                              (('a namespaces="check-record/2" ssh-ed25519 %s\n' % self.v_pub(A)).encode(), 'accept')):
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
            files = {'tracked.txt': b'tracked\n', **below_trust(trust_files(self.w.keys))}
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
        rc, out, err = verify(*args)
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
        """Commits that the mode without --policy accepts and the policy refuses. Without touch, both refuse."""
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
                self.assertEqual(rc, 1 if code == 'sig-expired' or flags == '0x04' else 0, out)
        self.write_signers(ec)
        c = self.commit(kind='sk-ecdsa')
        self.assertEqual(self.boot(c)[0], 0)
        self.assertEqual(self.boot(c, principal='someone-else')[0], 1)
        self.assertEqual(self.boot(c, application='ssh:qargi-grant')[0], 1)

    def test_items_1_and_2_hold_under_the_policy(self):
        self.write_signers(self.sk_line('sk-ed25519'))
        files = {'tracked.txt': b'changed\n', **below_trust(trust_files(self.w.keys))}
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
        self.assertEqual(verify(*base, '--commit', c, *pol)[0], 0)
        for extra in (['--commit', c, '--policy', 'other', '--principal', OWNER, '--application', 'a'],
                      ['--commit', c, '--principal', OWNER], ['--commit', c, '--application', 'a'],
                      ['--commit', c, '--policy', 'qargi-owner', '--principal', OWNER],
                      ['--commit', c, '--policy', 'qargi-owner', '--application', 'a'],
                      ['--commit', c, '--policy', 'qargi-owner', '--principal', 'own*', '--application', 'a'],
                      ['--commit', c, '--policy', 'qargi-owner', '--principal', OWNER, '--application', 'é'],
                      ['--commit', c[:12]] + pol, ['--commit', 'HEAD'] + pol,
                      ['--commit', c, '--owner-signers', os.path.join(self.w.tmp, 'absent')] + pol):
            with self.subTest(extra=extra):
                rc, out, err = verify(*base, *extra)
                self.assertEqual(rc, 2, out + err)
                self.assertNotIn('bootstrap ', out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
