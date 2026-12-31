#!/usr/bin/env python3
"""lib/gate_refs.py, the record refs of the check-record/1 gate (spec 9.3, 9.4): the fetch of refs/check-record/1/<tree> into a private
ref, the known records and tree_prev, the union tree <base>/<digest>/<env>/<principal>/..., a byte conflict reported and never pushed,
the commit whose only parent is the fetched tip, the fast-forward push (never a +, --force or a delete), at most 5 attempts, and every
git call without the caller's GIT_* variables.

The remote is a local bare repository with a pre-receive hook that logs every update, rejects every push while a flag file exists, and
rejects anything but a fast-forward of refs/check-record/1/<oid>; a racing writer (a second principal with its own repository and
ledger) moves the ref between a fetch and its push, injected at the push, and in a threaded test pushes at the same time. Every git
argv the module runs is recorded, and each test ends by checking that no push was other than COMMIT:refs/check-record/1/<tree>.
Records are written with lib/check_record.py and the suite's test-only keys. Offline; skips when ssh-keygen or git is not installed.
Run: python3 tests/test_gate_refs.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import os, shutil, subprocess, sys, tempfile, threading, unittest  # noqa: E401
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
import check_record as C  # noqa: E402
import gate_refs as G  # noqa: E402

KEYS = os.path.join(HERE, 'conformance', 'check-record', 'keys')
A = 'qargi-00000000000000a1'
B = 'qargi-00000000000000b2'
DATE = '1767225600 +0000'
HOOK = r'''#!/bin/sh
# test remote: log every update; reject all while the flag file exists; reject anything but a fast-forward of a record ref
while read -r old new ref; do
  printf '%s %s %s\n' "$old" "$new" "$ref" >> "$LOG"
  if [ -e "$FLAG" ]; then echo "test hook: every push is rejected" >&2; exit 1; fi
  case "$ref" in refs/check-record/1/*) ;; *) echo "test hook: not a record ref: $ref" >&2; exit 1 ;; esac
  case "$new" in *[!0]*) ;; *) echo "test hook: a delete" >&2; exit 1 ;; esac
  case "$old" in
    *[!0]*) git merge-base --is-ancestor "$old" "$new" || { echo "test hook: not a fast-forward" >&2; exit 1; } ;;
  esac
done
exit 0
'''


def setUpModule():
    for tool in ('ssh-keygen', 'git'):
        if not shutil.which(tool):
            raise unittest.SkipTest('%s is not installed: the record ref tests need it' % tool)


def tool_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='T', GIT_AUTHOR_EMAIL='t@example.invalid',
               GIT_COMMITTER_NAME='T', GIT_COMMITTER_EMAIL='t@example.invalid', GIT_AUTHOR_DATE=DATE, GIT_COMMITTER_DATE=DATE)
    env.update(extra)
    return env


def git(repo, *args, data=None, raw=False, **extra):
    p = subprocess.run(['git', '-C', repo] + list(args), input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=tool_env(**extra), timeout=60)
    if p.returncode != 0:
        raise AssertionError('git %s: %s' % (' '.join(args), p.stderr.decode()))
    return p.stdout if raw else p.stdout.decode().strip()


def git_rc(repo, *args):
    return subprocess.run(['git', '-C', repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tool_env(),
                          timeout=60).returncode


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)
    return path


class World:
    """Repository `repo` (A's) with R0, B0 (R0 plus the trust set: signers A and B, profiles none and default, env none) and
    S1 (B0 plus a file); branches main (B0) and topic (S1), tag t0. `rem` is its bare clone with the test hook; `repo_b` is B's
    clone. One ledger per principal. Every git argv of gate_refs is recorded in .calls as (repo, argv)."""

    def __init__(self, tc, fmt='sha1'):
        self.tc = tc
        self.tmp = tempfile.mkdtemp(prefix='grt.')
        tc.addCleanup(C.remove_private, self.tmp)
        kd = os.path.join(self.tmp, 'keys')
        os.makedirs(kd)
        self.signer = {}
        for principal, name in ((A, 'k-good'), (B, 'k-other')):
            for ext in ('', '.pub'):
                shutil.copy(os.path.join(KEYS, name + ext), os.path.join(kd, name + ext))
            os.chmod(os.path.join(kd, name), 0o600)
            self.signer[principal] = C.Signer(os.path.join(kd, name))
        self.fmt = fmt
        self.repo = os.path.join(self.tmp, 'repo')
        subprocess.run(['git', 'init', '-q', '--object-format=' + fmt, self.repo], check=True, env=tool_env(), timeout=60)
        trust = {'allowed_signers': ''.join('%s\n' % self.signer[p].signers_line() for p in (A, B)).encode(),
                 'sandbox_profiles': ('none %s\ndefault %s\n' % (C.NONE_SHA, C.DEFAULT_SHA)).encode(),
                 'envs': b'none\n'}
        base = {'tracked.txt': b'tracked\n'}
        self.r0 = self.commit(base, [], 'R0')
        b0_files = dict(base, **{'.check-record/' + k: v for k, v in trust.items()})
        self.b0 = self.commit(b0_files, [self.r0], 'B0')
        self.s1 = self.commit(dict(b0_files, **{'a.txt': b'a\n'}), [self.b0], 'S1')
        self.tree = git(self.repo, 'rev-parse', self.s1 + '^{tree}')
        self.ref = 'refs/check-record/1/' + self.tree
        git(self.repo, 'update-ref', 'refs/heads/main', self.b0)
        git(self.repo, 'update-ref', 'refs/heads/topic', self.s1)
        git(self.repo, 'update-ref', 'refs/tags/t0', self.b0)
        self.rem = os.path.join(self.tmp, 'rem.git')
        git(self.tmp, 'clone', '-q', '--bare', self.repo, self.rem)
        self.log = os.path.join(self.tmp, 'hook.log')
        self.flag = os.path.join(self.tmp, 'reject')
        hook = write(os.path.join(self.rem, 'hooks', 'pre-receive'),
                     HOOK.replace('"$LOG"', "'%s'" % self.log).replace('"$FLAG"', "'%s'" % self.flag).encode())
        os.chmod(hook, 0o755)
        self.repo_b = os.path.join(self.tmp, 'repo-b')
        git(self.tmp, 'clone', '-q', '--bare', self.repo, self.repo_b)
        self.ledger = {A: C.Ledger(os.path.join(self.tmp, 'LA')), B: C.Ledger(os.path.join(self.tmp, 'LB'))}
        self.home = {A: self.repo, B: self.repo_b}
        self.proot = os.path.join(self.tmp, 'private')
        os.makedirs(self.proot)
        self.n = 0
        self.calls = []
        self.before_push = None
        real = G._git

        def recorder(repo, args, data=None, timeout=G.TIMEOUT):
            self.calls.append((repo, list(args)))
            if args and args[0] == 'push' and self.before_push is not None and repo == self.repo:
                self.before_push()
            return real(repo, args, data=data, timeout=timeout)
        patcher = mock.patch.object(G, '_git', side_effect=recorder)
        patcher.start()
        tc.addCleanup(patcher.stop)
        tc.addCleanup(self.check_pushes)

    # -- the repository
    def files(self, files):
        idx = os.path.join(self.tmp, 'index')
        if os.path.exists(idx):
            os.unlink(idx)
        for path, data in sorted(files.items()):
            oid = git(self.repo, 'hash-object', '-w', '--stdin', data=data)
            git(self.repo, 'update-index', '--add', '--cacheinfo', '100644,%s,%s' % (oid, path), GIT_INDEX_FILE=idx)
        return git(self.repo, 'write-tree', GIT_INDEX_FILE=idx)

    def commit(self, files, parents, msg, repo=None, tree=None):
        args = ['commit-tree', tree or self.files(files), '-m', msg]
        for p in parents:
            args += ['-p', p]
        return git(repo or self.repo, *args)

    # -- records written by the library
    def run(self, principal=A, final='pass', variant=0, started='2026-01-01T00:00:00Z', known=()):
        """A run of S1 by PRINCIPAL with checks variant VARIANT (each its own digest): a pending record and, unless FINAL is
        'pending', a pass or a fail. -> (key, [(relpath, data, sha)])."""
        d = os.path.join(self.tmp, 'checks-%d' % len(os.listdir(self.proot)))
        pv = C.make_private(self.proot, write(os.path.join(d, 'checks'), b'a true\n' + b'# %d\n' % variant), [])
        key = C.Key(self.tree, self.b0, pv.digest, 'none')
        ledger = self.ledger[principal]
        self.n += 1
        runner = C.runner_object('test-host-1', 'default', C.DEFAULT_SHA, C.SHELLS[0], principal, 'qargi-gate/0.0.0')
        subject = C.subject_object(self.s1, [self.b0], self.fmt)
        pend = C.pending_record(0, None, '%032x' % self.n, key, subject, pv.checks_object(), pv.checks.steps, runner, started)
        lk = C.try_key_lock(ledger.keydir(key))
        self.tc.assertIsNotNone(lk)
        try:
            out = [ledger.append(key, pend, self.signer[principal], known)]
            if final != 'pending':
                log = b'log\n'
                write(ledger.log_path(key, 0), log)
                logf = {'sha256': C.sha256(log), 'bytes': len(log)}
                steps = pv.checks.steps
                if final == 'pass':
                    rec = C.final_record(pend, out[0][2], 'pass', [C.step_entry(n, c, 'pass', 0, 1) for n, c in steps], started, logf)
                else:
                    entries = [C.step_entry(n, c, 'fail', 1, 1, 'exit') for n, c in steps]
                    rec = C.final_record(pend, out[0][2], 'fail', entries, started, logf, failed_step=steps[0][0], reason='exit')
                out.append(ledger.append(key, rec, self.signer[principal], known))
        finally:
            os.close(lk)
        return key, out

    def push(self, principal=A, **kw):
        msgs = []
        res = G.push_records(self.home[principal], self.rem, self.ledger[principal], self.tree, report=msgs.append, **kw)
        return res, msgs

    # -- what the remote holds
    def remote_tip(self, repo=None):
        rc = subprocess.run(['git', '-C', repo or self.rem, 'rev-parse', '--verify', '--quiet', self.ref], stdout=subprocess.PIPE,
                            env=tool_env(), timeout=60)
        return rc.stdout.decode().strip() or None

    def tree_files(self, rev, repo=None):
        repo = repo or self.rem
        out = {}
        for entry in git(repo, 'ls-tree', '-r', '-z', rev, raw=True).split(b'\0'):
            if entry:
                meta, path = entry.split(b'\t', 1)
                out[path.decode()] = git(repo, 'cat-file', 'blob', meta.split()[2].decode(), raw=True)
        return out

    def parents(self, commit, repo=None):
        return git(repo or self.rem, 'rev-list', '--parents', '-n', '1', commit).split()[1:]

    def refs(self, repo):
        return git(repo, 'for-each-ref', '--format=%(refname) %(objectname)').splitlines()

    def ledger_files(self, principal=A):
        """{mirror path: bytes} of every record and signature of the principal's ledger, built here from the directory walk."""
        out = {}
        base = os.path.join(self.ledger[principal].base, self.tree)
        for dirpath, _, names in os.walk(base):
            for name in names:
                if C.REC_NAME_RE.fullmatch(name) or C.SIG_NAME_RE.fullmatch(name):
                    rel = os.path.relpath(dirpath, base).split(os.sep)
                    with open(os.path.join(dirpath, name), 'rb') as f:
                        out['/'.join(rel + [principal, name])] = f.read()
        return out

    def hook_log(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [ln.split() for ln in f.read().splitlines()]

    def plant(self, files, parents=()):
        """A commit holding FILES {path: bytes} made in the remote and set as its record ref directly (no push, no hook)."""
        idx = os.path.join(self.tmp, 'plant-index')
        if os.path.exists(idx):
            os.unlink(idx)
        for path, data in sorted(files.items()):
            oid = git(self.rem, 'hash-object', '-w', '--stdin', data=data)
            git(self.rem, 'update-index', '--add', '--cacheinfo', '100644,%s,%s' % (oid, path), GIT_INDEX_FILE=idx)
        tree = git(self.rem, 'write-tree', GIT_INDEX_FILE=idx)
        c = self.commit(None, list(parents), 'planted', repo=self.rem, tree=tree)
        git(self.rem, 'update-ref', self.ref, c)
        return c

    def pushes(self):
        return [args for _, args in self.calls if args and args[0] == 'push']

    def check_pushes(self):
        """The ruling, after every test: each push the module ran is `push OPTIONS -- REMOTE OID:refs/check-record/1/<tree>`."""
        for args in self.pushes():
            self.tc.assertEqual(args[1:1 + len(G.PUSH_OPTIONS)], list(G.PUSH_OPTIONS))
            self.tc.assertEqual(args[1 + len(G.PUSH_OPTIONS)], '--')
            refspec = args[-1]
            self.tc.assertRegex(refspec, r'^[0-9a-f]{40,64}:refs/check-record/1/[0-9a-f]{40,64}$')
            for a in args:
                self.tc.assertFalse(a.startswith('+') or a.startswith('--force') or a in ('-f', '--delete', '-d', '--mirror', '--all',
                                                                                          '--tags', '--prune'), args)
        for line in self.hook_log():
            self.tc.assertTrue(line[2].startswith('refs/check-record/1/'), line)
            self.tc.assertNotEqual(line[1].strip('0'), '', line)


# ================================================================================================================ names and the guard

class Names(unittest.TestCase):
    def test_ref_name(self):
        self.assertEqual(G.ref_name('a' * 40), 'refs/check-record/1/' + 'a' * 40)
        self.assertEqual(G.ref_name('b' * 64), 'refs/check-record/1/' + 'b' * 64)
        for bad in ('', 'a' * 39, 'A' * 40, 'a' * 41, '../' + 'a' * 40, None, 'a' * 40 + '\n'):
            with self.assertRaises(ValueError):
                G.ref_name(bad)

    def test_check_remote(self):
        for good in ('origin', '/srv/rem.git', 'https://example.invalid/r.git', 'git@example.invalid:r.git', '../rem.git'):
            self.assertEqual(G.check_remote(good), good)
        for bad in ('', '-uhoh', '--upload-pack=touch x', 'a\nb', 'a\x00b', None, 'x' * 4097):
            with self.assertRaises(C.UsageError):
                G.check_remote(bad)

    def test_push_guard(self):
        """Only `push OPTIONS -- REMOTE OID:refs/check-record/1/<oid>` passes; the guard runs before git starts."""
        oid, tree = 'c' * 40, 'd' * 40
        good = ['push'] + list(G.PUSH_OPTIONS) + ['--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)]
        G._push_guard(good)
        bad = [
            ['push', '--force', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '-f', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '--force-with-lease', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '--mirror', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '--all', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '--tags', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '--delete', '--', 'rem', 'refs/check-record/1/%s' % tree],
            ['push', '--', 'rem', '+%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', '--', 'rem', ':refs/check-record/1/%s' % tree],
            ['push', '--', 'rem', '%s:refs/check-record/1/%s' % ('0' * 40, tree)],
            ['push', '--', 'rem', '%s:refs/heads/main' % oid],
            ['push', '--', 'rem', '%s:refs/tags/t0' % oid],
            ['push', '--', 'rem', '%s:refs/check-record/subject/%s' % (oid, tree)],
            ['push', '--', 'rem', '%s:refs/check-record/1/%s' % (oid, tree), '%s:refs/heads/main' % oid],
            ['push', '--', 'rem'],
            ['push', '--', '-oops', '%s:refs/check-record/1/%s' % (oid, tree)],
            ['push', 'rem', '%s:refs/check-record/1/%s' % (oid, tree)],
        ]
        for argv in bad:
            with self.assertRaises((G.ForbiddenPush, C.UsageError), msg=argv):
                G._push_guard(argv)
        with mock.patch.object(subprocess, 'Popen') as popen:
            with self.assertRaises(G.ForbiddenPush):
                G._git('/nonexistent', bad[0])
            popen.assert_not_called()


# ============================================================================================================================ the fetch

class Fetch(unittest.TestCase):
    def test_absent_ref(self):
        """A remote without the record ref is no error: no tip, no records, and no private ref is left."""
        w = World(self)
        before = w.refs(w.repo)
        f = G.fetch(w.repo, w.rem, w.tree)
        self.assertIsNone(f.tip)
        self.assertEqual(f.records, [])
        self.assertEqual(w.refs(w.repo), before)

    def test_unreachable(self):
        """A remote that cannot be reached is RefError (run's step 5: error, nothing written), and nothing is left behind."""
        w = World(self)
        before = w.refs(w.repo)
        with self.assertRaises(G.RefError):
            G.fetch(w.repo, os.path.join(w.tmp, 'nonexistent.git'), w.tree)
        self.assertEqual(w.refs(w.repo), before)

    def test_option_injection(self):
        w = World(self)
        with self.assertRaises(C.UsageError):
            G.fetch(w.repo, '--upload-pack=touch /nonexistent/x', w.tree)
        self.assertEqual(w.calls, [])

    def test_not_a_commit(self):
        """A record ref that names a blob is RefError for the fetch and `failed` for a push, which leaves the remote alone."""
        w = World(self)
        w.run()
        blob = git(w.rem, 'hash-object', '-w', '--stdin', data=b'not a commit\n')
        git(w.rem, 'update-ref', w.ref, blob)
        with self.assertRaises(G.RefError):
            G.fetch(w.repo, w.rem, w.tree)
        res, msgs = w.push()
        self.assertEqual(res.status, 'failed', res)
        self.assertTrue(msgs)
        self.assertEqual(w.remote_tip(), blob)
        self.assertEqual(w.pushes(), [])
        self.assertFalse([r for r in w.refs(w.repo) if r.startswith('refs/check-record/fetch/')])

    def test_known_records_and_tree_prev(self):
        """Spec 9.4 (fixtures O03, O15): the known records are the local ledger's of the tree and the fetched mirror's, from every
        principal; tree_prev is the latest tip, and Ledger.append with known=fetched.records writes the same value."""
        w = World(self)
        _, a_recs = w.run(A, variant=1, started='2026-01-01T00:00:00Z')
        _, b_recs = w.run(B, variant=2, started='2026-01-02T00:00:00Z')
        self.assertEqual(w.push(B)[0].status, 'pushed')
        f = G.fetch(w.repo, w.rem, w.tree)
        self.assertEqual(f.tip, w.remote_tip())
        self.assertEqual(sorted(f.records), sorted(d for _, d, _ in b_recs))
        self.assertEqual(sorted(G.known_records(w.ledger[A], w.tree, f)), sorted([d for _, d, _ in a_recs + b_recs]))
        self.assertEqual(G.tree_prev(w.ledger[A], w.tree, f), b_recs[1][2])
        self.assertEqual(G.tree_prev(w.ledger[A], w.tree), a_recs[1][2], 'without the fetch only the local chain is known')
        self.assertIsNone(G.tree_prev(C.Ledger(os.path.join(w.tmp, 'empty')), w.tree))
        _, a2 = w.run(A, variant=3, started='2026-01-03T00:00:00Z', known=f.records)
        self.assertEqual(C.strict_load(a2[0][1])['tree_prev'], b_recs[1][2])
        self.assertFalse([r for r in w.refs(w.repo) if r.startswith('refs/check-record/fetch/')])


# ============================================================================================================================= the push

class Push(unittest.TestCase):
    def test_new_ref(self):
        """Fixtures O01, O02: a new ref gets a root commit `check-record/1 <tree>` whose tree is exactly the records and signatures
        under <base>/<digest>/<env>/<principal>/, byte-equal to the ledger: no log, lock or HEAD. No other remote or local ref moves
        but the local record ref (spec 9.3 MAY), and no private ref is left."""
        w = World(self)
        key, recs = w.run()
        rem_before, local_before = w.refs(w.rem), w.refs(w.repo)
        res, msgs = w.push()
        self.assertEqual((res.status, res.attempts, msgs), ('pushed', 1, []), res)
        tip = w.remote_tip()
        self.assertEqual(res.commit, tip)
        self.assertEqual(w.parents(tip), [])
        self.assertEqual(git(w.rem, 'log', '-1', '--format=%B', tip), 'check-record/1 %s' % w.tree)
        files = w.tree_files(tip)
        prefix = '%s/%s/none/%s/' % (w.b0, key.digest, A)
        self.assertEqual(sorted(files), [prefix + n for n in ('0000.pending.json', '0000.pending.json.sig', '0001.pass.json',
                                                              '0001.pass.json.sig')])
        self.assertEqual(files, w.ledger_files(A))
        self.assertEqual(files[prefix + '0001.pass.json'], recs[1][1])
        self.assertEqual(sorted(w.refs(w.rem)), sorted(rem_before + ['%s %s' % (w.ref, tip)]))
        self.assertEqual(sorted(w.refs(w.repo)), sorted(local_before + ['%s %s' % (w.ref, tip)]))
        self.assertEqual(w.hook_log(), [['0' * 40, tip, w.ref]])

    def test_fast_forward_on_other_signer(self):
        """Fixture O03: the new commit's only parent is the fetched tip; the other principal's files stay byte for byte."""
        w = World(self)
        w.run(B, variant=2)
        self.assertEqual(w.push(B)[0].status, 'pushed')
        tip_b = w.remote_tip()
        b_files = w.tree_files(tip_b)
        w.run(A, variant=1)
        res, _ = w.push(A)
        self.assertEqual(res.status, 'pushed', res)
        tip = w.remote_tip()
        self.assertEqual(w.parents(tip), [tip_b])
        files = w.tree_files(tip)
        self.assertEqual(files, dict(b_files, **w.ledger_files(A)))
        self.assertEqual(len([p for p in files if '/%s/' % A in p]), 4)
        self.assertEqual(len([p for p in files if '/%s/' % B in p]), 4)

    def test_later_records_and_up_to_date(self):
        """A later push adds only the new records on top of the last one; with nothing new nothing is committed or pushed."""
        w = World(self)
        w.run(A, final='pending')
        self.assertEqual(w.push()[0].status, 'pushed')
        first = w.remote_tip()
        self.assertEqual(len(w.tree_files(first)), 2)
        w.run(A, variant=5)
        res, _ = w.push()
        self.assertEqual(res.status, 'pushed')
        self.assertEqual(w.parents(w.remote_tip()), [first])
        self.assertEqual(w.tree_files(w.remote_tip()), w.ledger_files(A))
        n = len(w.pushes())
        tip = w.remote_tip()
        res, msgs = w.push()
        self.assertEqual((res.status, res.commit, msgs), ('up-to-date', tip, []))
        self.assertEqual(len(w.pushes()), n)
        self.assertEqual(w.remote_tip(), tip)

    def test_nothing_to_push(self):
        w = World(self)
        res, msgs = w.push()
        self.assertEqual((res.status, res.commit, msgs), ('up-to-date', None, []))
        self.assertIsNone(w.remote_tip())
        self.assertEqual(w.pushes(), [])

    def test_union_keeps_foreign_entries(self):
        """The union changes only the directories on the new paths: every other entry of the fetched tree keeps its oid and mode."""
        w = World(self)
        planted = w.plant({'README': b'not a record\n', 'stray/x.txt': b'x\n'})
        empty = git(w.rem, 'mktree', data=b'')
        old_tree = git(w.rem, 'rev-parse', planted + '^{tree}')
        listing = git(w.rem, 'ls-tree', '-z', old_tree, raw=True) + b'040000 tree %s\tempty\0' % empty.encode()
        with_empty = git(w.rem, 'mktree', '-z', data=listing)
        c = w.commit(None, [planted], 'planted 2', repo=w.rem, tree=with_empty)
        git(w.rem, 'update-ref', w.ref, c)
        w.run()
        res, _ = w.push()
        self.assertEqual(res.status, 'pushed', res)
        self.assertEqual(w.parents(res.commit), [c])
        new = dict(ln.split('\t', 1)[::-1] for ln in git(w.rem, 'ls-tree', res.commit).splitlines())
        old = dict(ln.split('\t', 1)[::-1] for ln in git(w.rem, 'ls-tree', c).splitlines())
        for name in ('README', 'stray', 'empty'):
            self.assertEqual(new[name], old[name])
        self.assertEqual(set(new) - set(old), {w.b0})

    def test_judge_holds_a_push(self):
        """The judge is asked with the fetched tip, the commit to be pushed and what that commit adds; its text stops the push."""
        w = World(self)
        w.run()
        asked = []
        res, msgs = w.push(judge=lambda *a: asked.append(a) or 'why')
        self.assertEqual((res.status, res.ok, res.detail, msgs), ('held', False, 'why', []))
        self.assertIsNone(w.remote_tip())
        self.assertEqual((asked[0][0], asked[0][2]), (None, w.ledger_files(A)))
        self.assertEqual(w.tree_files(asked[0][1], w.home[A]), w.ledger_files(A))
        self.assertEqual(w.push()[0].status, 'pushed')
        tip, before = w.remote_tip(), w.ledger_files(A)
        w.run(variant=1)
        res, _ = w.push(judge=lambda *a: asked.append(a))
        self.assertEqual(res.status, 'pushed')
        new = {p: d for p, d in w.ledger_files(A).items() if p not in before}
        self.assertEqual(asked[1], (tip, w.remote_tip(), new))

    def test_conflict_is_never_pushed(self):
        """Fixture O04: the remote holds other bytes at the path of this ledger's 0001.pass.json: nothing is pushed, the remote and
        the ledger are unchanged, and the path is reported."""
        w = World(self)
        key, recs = w.run()
        path = '%s/%s/none/%s/0001.pass.json' % (w.b0, key.digest, A)
        planted = w.plant({path: recs[1][1] + b' '})
        before = w.ledger_files(A)
        res, msgs = w.push()
        self.assertEqual(res.status, 'conflict', res)
        self.assertEqual(res.conflicts, [path])
        self.assertEqual(len(msgs), 1)
        self.assertIn(path, msgs[0])
        self.assertEqual(w.remote_tip(), planted)
        self.assertEqual(w.pushes(), [])
        self.assertEqual(w.hook_log(), [])
        self.assertEqual(w.ledger_files(A), before)

    def test_conflict_through_a_file(self):
        """A path that runs through a file of the fetched tree is a conflict too: the file stays, nothing is pushed."""
        w = World(self)
        w.run()
        planted = w.plant({w.b0: b'a file where the base directory goes\n'})
        res, msgs = w.push()
        self.assertEqual(res.status, 'conflict', res)
        self.assertEqual(len(res.conflicts), 4)
        self.assertEqual(len(msgs), 4)
        self.assertEqual(w.remote_tip(), planted)
        self.assertEqual(w.pushes(), [])

    def test_equal_bytes_are_no_conflict(self):
        """A record the remote already holds byte for byte is no conflict: only the missing files are added."""
        w = World(self)
        key, recs = w.run()
        prefix = '%s/%s/none/%s/' % (w.b0, key.digest, A)
        planted = w.plant({prefix + '0000.pending.json': recs[0][1]})
        res, _ = w.push()
        self.assertEqual(res.status, 'pushed', res)
        self.assertEqual(w.parents(res.commit), [planted])
        self.assertEqual(w.tree_files(res.commit), w.ledger_files(A))

    def test_rejecting_hook(self):
        """Fixture O05: a remote whose pre-receive hook rejects every push: one attempt (no retry), reported, `failed`; the remote
        and the ledger are unchanged and no private ref is left."""
        w = World(self)
        w.run()
        before = w.ledger_files(A)
        local_before = w.refs(w.repo)
        write(w.flag, b'')
        res, msgs = w.push()
        self.assertEqual((res.status, res.attempts), ('failed', 1), res)
        self.assertEqual(len(msgs), 1)
        self.assertIn('declined', msgs[0])
        self.assertIsNone(w.remote_tip())
        self.assertEqual(len(w.hook_log()), 1)
        self.assertEqual(len(w.pushes()), 1)
        self.assertEqual(w.ledger_files(A), before)
        self.assertEqual(w.refs(w.repo), local_before)

    def test_unreachable_remote(self):
        w = World(self)
        w.run()
        msgs = []
        res = G.push_records(w.repo, os.path.join(w.tmp, 'nonexistent.git'), w.ledger[A], w.tree, report=msgs.append)
        self.assertEqual((res.status, res.attempts), ('failed', 1))
        self.assertEqual(len(msgs), 1)
        self.assertEqual(w.pushes(), [])

    def test_bad_remote_or_tree(self):
        """A refused remote or a tree that is not an oid is reported and `failed`; no git runs."""
        w = World(self)
        msgs = []
        self.assertEqual(G.push_records(w.repo, '-uhoh', w.ledger[A], w.tree, report=msgs.append).status, 'failed')
        self.assertEqual(G.push_records(w.repo, w.rem, w.ledger[A], 'HEAD', report=msgs.append).status, 'failed')
        self.assertEqual(len(msgs), 2)
        self.assertEqual(w.calls, [])

    def test_keep_local_only_forward(self):
        """The local record ref moves only forward: a local ref that is not an ancestor of the pushed commit stays, with a note."""
        w = World(self)
        other = w.commit({'x': b'x\n'}, [], 'unrelated')
        git(w.repo, 'update-ref', w.ref, other)
        w.run()
        res, msgs = w.push()
        self.assertEqual(res.status, 'pushed')
        self.assertEqual(git(w.repo, 'rev-parse', w.ref), other)
        self.assertEqual(len(msgs), 1)
        self.assertIn('not moved', msgs[0])
        w2 = World(self)
        w2.run()
        res2, _ = w2.push(keep_local=False)
        self.assertEqual(res2.status, 'pushed')
        self.assertNotIn(w2.ref, ' '.join(w2.refs(w2.repo)))


class Race(unittest.TestCase):
    def test_racing_writer_retry(self):
        """Spec 9.3 step 5: another writer moves the ref between A's fetch and A's push; A is rejected as not a fast-forward, fetches
        again and pushes on top of the other writer's commit, keeping both principals' files."""
        w = World(self)
        w.run(A, variant=1)
        w.run(B, variant=2)
        raced = []

        def racer():
            if not raced:
                raced.append(w.push(B)[0])
        w.before_push = racer
        res, msgs = w.push(A)
        self.assertEqual(raced[0].status, 'pushed')
        self.assertEqual((res.status, res.attempts, msgs), ('pushed', 2, []), res)
        self.assertEqual(w.parents(res.commit), [raced[0].commit])
        self.assertEqual(w.tree_files(res.commit), dict(w.ledger_files(A), **w.ledger_files(B)))
        self.assertEqual([ln[2] for ln in w.hook_log()], [w.ref, w.ref])

    def after_failed_fetch(self, w, act):
        """Run ACT once, when A's first fetch has found no ref and before the module asks the remote whether it has one."""
        real, done = G._git, []

        def git_then(repo, args, data=None, timeout=G.TIMEOUT):
            res = real(repo, args, data=data, timeout=timeout)
            if args[0] == 'fetch' and repo == w.repo and res[0] != 0 and not done:
                done.append(res[2])
                act()
            return res
        patcher = mock.patch.object(G, '_git', side_effect=git_then)
        patcher.start()
        self.addCleanup(patcher.stop)
        return done

    def test_ref_made_after_the_fetch(self):
        """Another writer makes the ref after A's fetch found none: A fetches it and pushes on top of it, in its first round."""
        w = World(self)
        w.run(A, variant=1)
        w.run(B, variant=2)
        raced = []
        done = self.after_failed_fetch(w, lambda: raced.append(w.push(B)[0]))
        res, msgs = w.push(A)
        self.assertEqual((len(done), raced[0].status), (1, 'pushed'))
        self.assertEqual((res.status, res.attempts, msgs), ('pushed', 1, []), res)
        self.assertEqual(w.parents(res.commit), [raced[0].commit])
        self.assertEqual(w.tree_files(res.commit), dict(w.ledger_files(A), **w.ledger_files(B)))

    def test_ref_made_after_the_first_fetch_of_a_run(self):
        """The same window in the fetch a run starts with: it returns the other writer's records, and no error."""
        w = World(self)
        _, recs = w.run(B)
        done = self.after_failed_fetch(w, lambda: w.push(B))
        f = G.fetch(w.repo, w.rem, w.tree)
        self.assertEqual(len(done), 1)
        self.assertEqual((f.tip, sorted(f.records)), (w.remote_tip(), sorted(r[1] for r in recs)))

    def test_ref_that_no_fetch_gets(self):
        """A ref the remote lists and no fetch finds is an error after the second fetch; any other failed fetch is not repeated."""
        for err, fetches in (("fatal: couldn't find remote ref X", 2), ('fatal: early EOF', 1)):
            w = World(self)
            w.run(B)
            self.assertEqual(w.push(B)[0].status, 'pushed')
            real, seen = G._git, []

            def no_fetch(repo, args, data=None, timeout=G.TIMEOUT):
                if args[0] != 'fetch':
                    return real(repo, args, data=data, timeout=timeout)
                seen.append(args)
                return 128, b'', err
            with mock.patch.object(G, '_git', side_effect=no_fetch), self.assertRaisesRegex(G.RefError, err):
                G.fetch(w.repo, w.rem, w.tree)
            self.assertEqual(len(seen), fetches, err)

    def lock(self, w):
        """The lock another push holds on the record ref of the remote, which it has not moved yet."""
        path = os.path.join(w.rem, w.ref + '.lock')
        write(path, b'')
        return path

    def test_ref_locked_by_another_push(self):
        """The remote refuses a push while another one holds the lock of the ref: the ref is still absent, or names the fetched tip, so
        nothing shows that push yet. A waits and pushes again, for a new ref and for one that exists."""
        w = World(self)
        for variant in (1, 2):
            w.run(A, variant=variant)
            path = self.lock(w)
            waits = []

            def released(seconds):
                waits.append(seconds)
                os.unlink(path)
            with mock.patch.object(G, '_pause', released):
                res, msgs = w.push(A)
            self.assertEqual((res.status, res.attempts, msgs, waits), ('pushed', 2, [], [G.BUSY_WAIT]), res)
            self.assertEqual(w.tree_files(w.remote_tip()), w.ledger_files(A))

    def test_lock_that_stays(self):
        """A lock that nobody releases ends the call after five rounds, reported once, with the records in the ledger."""
        w = World(self)
        w.run(A)
        before = w.ledger_files(A)
        self.lock(w)
        waits = []
        with mock.patch.object(G, '_pause', waits.append):
            res, msgs = w.push(A)
        self.assertEqual((res.status, res.attempts, len(msgs)), ('failed', 5, 1), res)
        self.assertEqual(waits, [G.BUSY_WAIT * k for k in (1, 2, 4, 8)])
        self.assertIn('refused 5 times', msgs[0])
        self.assertIsNone(w.remote_tip())
        self.assertEqual(w.ledger_files(A), before)

    def test_at_most_five_attempts(self):
        """A writer that wins every race: A stops after 5 fetch-and-push rounds in all, reports it, and its records stand. An
        `attempts` above 5 is cut to 5."""
        w = World(self)
        w.run(A, variant=1)
        state = {'n': 0}

        def racer():
            state['n'] += 1
            w.run(B, variant=100 + state['n'])
            self.assertEqual(w.push(B)[0].status, 'pushed')
        w.before_push = racer
        before = w.ledger_files(A)
        res, msgs = w.push(A, attempts=99)
        self.assertEqual((res.status, res.attempts), ('failed', 5), res)
        self.assertEqual(state['n'], 5)
        a_pushes = [args for repo, args in w.calls if args[0] == 'push' and repo == w.repo]
        a_fetches = [args for repo, args in w.calls if args[0] == 'fetch' and repo == w.repo]
        self.assertEqual((len(a_pushes), len(a_fetches)), (5, 5))
        self.assertEqual(len(msgs), 1)
        self.assertIn('5 times', msgs[0])
        self.assertFalse([p for p in w.tree_files(w.remote_tip()) if '/%s/' % A in p])
        self.assertEqual(w.ledger_files(A), before)
        w.before_push = None
        res, _ = w.push(A, attempts=1)
        self.assertEqual(res.status, 'pushed')

    def test_concurrent_writers(self):
        """Two principals push at the same time, round after round: both always land (after git's non-fast-forward refusal, the
        remote's lost compare-and-swap when both pushes passed the hook, or a lock the other push held), the history is linear and every update the
        remote saw was a fast-forward of the one record ref."""
        w = World(self)
        results = {A: [], B: []}
        for rnd in range(3):
            w.run(A, variant=10 + rnd)
            w.run(B, variant=20 + rnd)
            gate = threading.Barrier(2)

            def go(principal):
                gate.wait()
                results[principal].append(w.push(principal)[0])
            threads = [threading.Thread(target=go, args=(p,)) for p in (A, B)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(120)
        for p in (A, B):
            self.assertEqual([r.status for r in results[p]], ['pushed'] * 3, results[p])
            self.assertTrue(all(r.attempts <= 3 for r in results[p]), results[p])      # one round lost to the lock, one to the moved ref
        tip = w.remote_tip()
        self.assertEqual(w.tree_files(tip), dict(w.ledger_files(A), **w.ledger_files(B)))
        for line in git(w.rem, 'rev-list', '--parents', tip).splitlines():
            self.assertLessEqual(len(line.split()), 2, line)
        self.assertEqual(git(w.rem, 'rev-list', '--count', tip), '6', 'one commit per landed push')
        landed = {ln.split()[0] for ln in git(w.rem, 'rev-list', '--parents', tip).splitlines()}
        self.assertLessEqual(landed, {ln[1] for ln in w.hook_log()}, 'every landed commit passed the hook')


# ======================================================================================================================== the ledger side

class LedgerMirror(unittest.TestCase):
    def test_only_records_and_their_signatures(self):
        """Logs, locks, HEAD, dotfiles, a lone .sig (an interrupted write) and names outside the layout are never pushed."""
        w = World(self)
        key, _ = w.run()
        kd = w.ledger[A].keydir(key)
        write(os.path.join(kd, '0002.pending.json.sig'), b'a lone signature\n')
        write(os.path.join(kd, '.0002.pending.json.tmp'), b'temporary\n')
        write(os.path.join(kd, 'notes.txt'), b'not a record\n')
        write(os.path.join(w.ledger[A].base, w.tree, 'not-a-base', key.digest, 'none', '0000.pending.json'), b'{}')
        os.symlink(kd, os.path.join(os.path.dirname(kd), 'linked'))
        files = G.ledger_mirror(w.ledger[A], w.tree)
        prefix = '%s/%s/none/%s/' % (w.b0, key.digest, A)
        self.assertEqual(sorted(files), [prefix + n for n in ('0000.pending.json', '0000.pending.json.sig', '0001.pass.json',
                                                              '0001.pass.json.sig')])
        self.assertEqual(G.ledger_mirror(w.ledger[A], 'e' * 40), {})

    def test_unreadable_signer(self):
        """A record whose runner.signer cannot be read cannot be placed: MirrorError, and push_records reports `failed`."""
        w = World(self)
        key, _ = w.run()
        write(os.path.join(w.ledger[A].keydir(key), '0002.pending.json'), b'{"runner":{"signer":"../x"}}')
        with self.assertRaises(G.MirrorError):
            G.ledger_mirror(w.ledger[A], w.tree)
        res, msgs = w.push()
        self.assertEqual(res.status, 'failed')
        self.assertIn('signer', msgs[0])
        self.assertIsNone(w.remote_tip())


# ============================================================================================================== the environment and CI

class Environment(unittest.TestCase):
    def test_git_variables_dropped(self):
        """Every git call runs without the caller's GIT_* variables: a GIT_DIR, GIT_NAMESPACE or GIT_INDEX_FILE that would send git
        elsewhere changes nothing, and no GIT_* variable reaches a git process."""
        w = World(self)
        w.run()
        envs = []
        real_popen = subprocess.Popen

        def spy(argv, *a, **kw):
            if argv and argv[0] == 'git':
                envs.append(kw.get('env'))
            return real_popen(argv, *a, **kw)
        bad = {'GIT_DIR': os.path.join(w.tmp, 'nonexistent'), 'GIT_WORK_TREE': os.path.join(w.tmp, 'nonexistent'),
               'GIT_INDEX_FILE': os.path.join(w.tmp, 'nonexistent', 'index'), 'GIT_NAMESPACE': 'elsewhere',
               'GIT_OBJECT_DIRECTORY': os.path.join(w.tmp, 'nonexistent'), 'GIT_CONFIG_PARAMETERS': "'core.hookspath'='/bin'"}
        with mock.patch.dict(os.environ, bad), mock.patch.object(subprocess, 'Popen', side_effect=spy):
            f = G.fetch(w.repo, w.rem, w.tree)
            res, _ = w.push()
        self.assertIsNone(f.tip)
        self.assertEqual(res.status, 'pushed', res)
        self.assertTrue(w.remote_tip())
        self.assertTrue(envs)
        for env in envs:
            self.assertIsNotNone(env)
            self.assertEqual([k for k in env if k.startswith('GIT_')], [])
        self.assertEqual(git(w.rem, 'for-each-ref', '--format=%(refname)', 'refs/namespaces'), '')

    def test_sha256_repository(self):
        """The round trip in a sha256 repository: 64-hex oids for the tree, the ref and the mirror's base directory."""
        w = World(self, fmt='sha256')
        self.assertEqual(len(w.tree), 64)
        key, _ = w.run()
        res, _ = w.push()
        self.assertEqual(res.status, 'pushed', res)
        self.assertEqual(len(res.commit), 64)
        self.assertEqual(w.tree_files(res.commit), w.ledger_files(A))
        f = G.fetch(w.repo, w.rem, w.tree)
        self.assertEqual(f.tip, res.commit)
        self.assertEqual(len(f.records), 2)

    def test_ci_accepts_what_was_pushed(self):
        """Fixtures O08 and O15 through the library's CI acceptance on the remote: A's sandboxed pass is accepted; B fetches first,
        so B's pending record names A's pass in tree_prev, and B's pass under another digest is accepted with the chain intact."""
        w = World(self)
        key_a, a_recs = w.run(A, variant=1)
        self.assertEqual(w.push(A)[0].status, 'pushed')
        res, tree, base = C.GitRepo(w.rem).ci(w.s1, key_a.digest, 'none', w.b0)
        self.assertTrue(res.accepted, res.reasons + res.notes)
        f = G.fetch(w.repo_b, w.rem, w.tree)
        key_b, b_recs = w.run(B, variant=2, started='2026-01-02T00:00:00Z', known=f.records)
        self.assertEqual(C.strict_load(b_recs[0][1])['tree_prev'], a_recs[1][2])
        self.assertEqual(w.push(B)[0].status, 'pushed')
        res, _, _ = C.GitRepo(w.rem).ci(w.s1, key_b.digest, 'none', w.b0)
        self.assertTrue(res.accepted, res.reasons + res.notes)
        res, _, _ = C.GitRepo(w.repo_b).ci(w.s1, key_b.digest, 'none', w.b0)
        self.assertTrue(res.accepted, 'the local record ref of B is the pushed commit: %s' % (res.reasons + res.notes))


if __name__ == '__main__':
    unittest.main()
