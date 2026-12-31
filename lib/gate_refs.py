#!/usr/bin/env python3
"""The record refs of check-record/2 (spec sections 9.3 and 9.4): fetch, push and the known records of a tree.
The one push is COMMIT:refs/check-record/2/<tree>, a fast-forward: record refs only, never a branch, a tag, a force or a delete.
A failed push changes neither word nor exit code of `run`; `merge` refuses then. A record that the remote holds with other bytes is never replaced."""
import hashlib, os, re, signal, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import check_record as C

REF_PREFIX = 'refs/check-record/2/'
OLD_REF_PREFIX = 'refs/check-record/1/'  # of version 1: fetched to look for its records, never pushed
FETCH_PREFIX = 'refs/check-record/fetch/'
MAX_ATTEMPTS = 5
TIMEOUT = 120
IDENT = ('check-record', 'check-record@invalid')
CONFIG = ['-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false', '-c', 'gc.auto=0', '-c', 'maintenance.auto=false',
          '-c', 'fetch.prune=false', '-c', 'fetch.pruneTags=false', '-c', 'fetch.recurseSubmodules=false',
          '-c', 'fetch.writeCommitGraph=false', '-c', 'push.followTags=false', '-c', 'push.gpgSign=false',
          '-c', 'push.recurseSubmodules=no', '-c', 'commit.gpgSign=false']
PUSH_OPTIONS = ('--porcelain', '--no-verify', '--no-follow-tags', '--no-signed', '--recurse-submodules=no')
OID_RE = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')
NONFF_RE = re.compile(r'\[rejected\] \((non-fast-forward|fetch first)\)|\[remote rejected\] \(incorrect old value provided\)')
# another push holds the lock: the ref still names the fetched tip, and git calls a new ref one that already exists
BUSY_RE = re.compile(r'\[remote rejected\] \((reference already exists|failed to update ref|cannot lock ref)\b')
NO_REF_RE = re.compile(r"couldn't find remote ref")
BUSY_WAIT = 0.25  # seconds, doubled each time: 3.75 s in all over five rounds
_pause = time.sleep


class RefError(Exception):
    pass


class MirrorError(Exception):
    pass


class ForbiddenPush(Exception):
    """A push argv outside the owner's ruling: a later edit cannot slip a force or a branch in."""


def ref_name(tree):
    if not isinstance(tree, str) or not OID_RE.fullmatch(tree):
        raise ValueError('a record ref needs a tree oid, not %r' % (tree,))
    return REF_PREFIX + tree


def old_ref_name(tree):
    return OLD_REF_PREFIX + ref_name(tree)[len(REF_PREFIX):]


def check_remote(remote):
    if (not isinstance(remote, str) or not remote or len(remote) > 4096 or CTRL_RE.search(remote) is not None
            or remote.startswith('-')):
        raise C.UsageError('the remote %r is not a remote name, URL or path' % (remote,))
    return remote


def _push_guard(args):
    rest = list(args[1:])
    opts = []
    while rest and rest[0] != '--':
        opts.append(rest.pop(0))
    if [o for o in opts if o not in PUSH_OPTIONS]:
        raise ForbiddenPush('push option(s) outside the ruling: %s' % ' '.join(o for o in opts if o not in PUSH_OPTIONS))
    if len(rest) != 3:
        raise ForbiddenPush('a push names one remote and one refspec after --')
    src, sep, dst = rest[2].partition(':')
    if not sep or not OID_RE.fullmatch(src) or src.strip('0') == '' or not dst.startswith(REF_PREFIX) \
            or not OID_RE.fullmatch(dst[len(REF_PREFIX):]):
        raise ForbiddenPush('the refspec %r is not COMMIT:refs/check-record/2/<tree> (no +, no delete, no other ref)' % rest[2])
    check_remote(rest[1])


def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['LC_ALL'] = 'C'
    return env


def _git(repo, args, data=None, timeout=TIMEOUT):
    """-> (returncode, stdout bytes, stderr text); 124 after a timeout, which kills the process group."""
    args = list(args)
    if args and args[0] == 'push':
        _push_guard(args)
    try:
        p = subprocess.Popen(['git', '-C', repo, '--no-replace-objects'] + CONFIG + args,
                             stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), start_new_session=True)
    except OSError as e:
        return 127, b'', 'cannot run git: %s' % e
    try:
        out, err = p.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            p.communicate(timeout=5)
        except subprocess.TimeoutExpired:  # a helper that left the process group still holds a pipe: do not wait for it
            pass
        return 124, b'', 'git %s timed out after %g s' % (args[0], timeout)
    return p.returncode, out, err.decode('utf-8', 'replace')


def _tail(err):
    lines = [ln.strip() for ln in err.splitlines() if ln.strip()]
    return '; '.join(lines[-3:]) if lines else 'no message'


def _stderr(msg):
    sys.stderr.write('check-record: %s\n' % msg)
    sys.stderr.flush()


def _rev(repo, rev):
    rc, out, _ = _git(repo, ['rev-parse', '--verify', '--quiet', '--end-of-options', rev])
    return out.decode().strip() if rc == 0 and out.strip() else None


def _drop_ref(repo, ref, oid):
    """Compare-and-swap against OID; a failure leaves a ref that every check ignores."""
    if oid:
        _git(repo, ['update-ref', '-d', ref, oid])


def _on_server(repo, remote, refs, timeout):
    """-> {ref: oid} of those of REFS that the server has, from one question. The names are compared whole: ls-remote also gives a ref whose name only
    ends in the one asked for."""
    rc, out, err = _git(repo, ['ls-remote', '--', remote] + refs, timeout=timeout)
    if rc != 0:
        raise RefError('cannot fetch %s from %s: %s' % (' and '.join(refs), remote, _tail(err)))
    return {name: oid for oid, _, name in (ln.partition('\t') for ln in out.decode('utf-8', 'replace').splitlines()) if name in refs}


class _Tips:
    """The refs of version 2 and 1 of one tree, fetched together into private refs that drop() removes. tip and old: an oid, or None when the server does
    not have the ref. tip is a commit; old can be anything, and whoever looks into it has to refuse what is no commit."""

    def __init__(self, repo, remote, tree, timeout):
        self.repo, self.priv = repo, {}
        check_remote(remote)
        refs = [ref_name(tree), old_ref_name(tree)]
        for again in (True, False):
            found = _on_server(repo, remote, refs, timeout)
            there = [r for r in refs if r in found]
            if not there:
                break
            priv = {r: '%s%s/%s' % (FETCH_PREFIX, tree, C.new_run_id()) for r in there}
            rc, _, err = _git(repo, ['fetch', '--quiet', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules', '--refmap=', '--', remote]
                              + ['%s:%s' % x for x in priv.items()], timeout=timeout)
            if rc == 0:
                self.priv = {r: (p, _rev(repo, p)) for r, p in priv.items()}
                break
            for p in priv.values():
                _drop_ref(repo, p, _rev(repo, p))
            if not (again and NO_REF_RE.search(err)):  # with it, a ref went away between the question and the fetch
                raise RefError('cannot fetch %s from %s: %s' % (' and '.join(there), remote, _tail(err)))
        try:
            for r, (p, oid) in self.priv.items():
                if oid is None:
                    raise RefError('the fetch of %s from %s left no private ref' % (r, remote))
            self.tip, self.old = (self.priv.get(r, (None, None))[1] for r in refs)
            if self.tip is not None:
                rc, out, _ = _git(repo, ['cat-file', '-t', self.tip])
                if rc != 0 or out.strip() != b'commit':
                    raise RefError('%s on %s is not a commit (%s)' % (refs[0], remote, out.decode(errors='replace').strip() or 'unreadable'))
        except RefError:
            self.drop()
            raise

    def drop(self):
        for p, oid in self.priv.values():
            _drop_ref(self.repo, p, oid)
        self.priv = {}


class Fetched:
    """.tip None: the remote has no such ref. .old_tip: what the ref of version 1 names there, or None. .files: {mirror path: bytes, or None for an entry
    that is no regular file}. .records: the bytes of its record files."""

    def __init__(self, tree, remote, tip, files, old_tip=None):
        self.tree, self.remote, self.tip, self.files, self.old_tip = tree, remote, tip, files, old_tip
        self.mirror = C.Mirror(files)
        self.records = self.mirror.files


def _read_tree_files(repo, tip):
    try:
        return C.GitRepo(repo).tree_files(tip)
    except (C.UsageError, ValueError, IndexError, KeyError) as e:
        raise RefError('cannot read the tree of %s: %s' % (tip, e))


def fetch(repo, remote, tree, timeout=TIMEOUT):
    tips = _Tips(repo, remote, tree, timeout)
    try:
        return Fetched(tree, remote, tips.tip, _read_tree_files(repo, tips.tip) if tips.tip else {}, tips.old)
    finally:
        tips.drop()


def known_records(ledger, tree, fetched=None):
    ref_name(tree)
    return ledger.tree_records(tree) + (list(fetched.records) if fetched is not None else [])


def tree_prev(ledger, tree, fetched=None):
    return C.latest_known(tree, known_records(ledger, tree, fetched))


def _read_regular(path, limit):
    """None for a link or anything else that is no regular file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise MirrorError('cannot read %s: %s' % (path, e))
    try:
        st = os.fstat(fd)
        if not (st.st_mode & 0o170000 == 0o100000):
            return None
        if st.st_size > limit:
            raise MirrorError('%s is larger than %d bytes' % (path, limit))
        chunks, n = [], 0
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            chunks.append(b)
            n += len(b)
            if n > limit:
                raise MirrorError('%s is larger than %d bytes' % (path, limit))
        return b''.join(chunks)
    finally:
        os.close(fd)


def _signer(data, path):
    try:
        return C.read_record(data).obj['runner']['signer']
    except ValueError as e:
        raise MirrorError('%s is not readable: %s' % (path, e))


def ledger_mirror(ledger, tree):
    ref_name(tree)
    out = {}
    try:
        found = ledger.walk(tree)
    except OSError as e:
        raise MirrorError('cannot list the records of %s: %s' % (tree, e))
    for f in found:
        data = _read_regular(f.path, C.MAX_RECORD)
        if data is None:
            continue
        out['/'.join((f.base, f.digest, f.env, _signer(data, f.path), f.name))] = data
    return out


def _object_format(repo):
    rc, out, _ = _git(repo, ['rev-parse', '--show-object-format'])
    return out.decode().strip() if rc == 0 and out.strip() else 'sha1'


def _blob_oid(fmt, data):
    return hashlib.new('sha256' if fmt == 'sha256' else 'sha1', b'blob %d\0' % len(data) + data).hexdigest()


def _ls_tree(repo, rev, recursive=False):
    rc, out, err = _git(repo, ['ls-tree', '-z', '--full-tree'] + (['-r', '-t'] if recursive else []) + [rev])
    if rc != 0:
        raise RefError('cannot list the tree of %s: %s' % (rev, _tail(err)))
    items = {}
    for entry in out.split(b'\0'):
        if entry:
            meta, path = entry.split(b'\t', 1)
            mode, typ, oid = meta.split(b' ')
            items[path] = (mode, typ, oid)
    return items


def _plan(fetched_items, files, fmt):
    adds, conflicts = {}, []
    for path in sorted(files):
        data = files[path]
        oid = _blob_oid(fmt, data).encode()
        bpath = path.encode('ascii')
        parts = bpath.split(b'/')
        blocked = any(fetched_items.get(b'/'.join(parts[:i]), (b'', b'tree'))[1] != b'tree' for i in range(1, len(parts)))
        have = fetched_items.get(bpath)
        if blocked or (have is not None and (have[1] != b'blob' or have[2] != oid)):
            conflicts.append(path)
        elif have is None:
            adds[path] = (oid, data)
    return adds, conflicts


def _write_tree(repo, tree, adds):
    entries = {}
    if tree is not None:
        entries = {name: v for name, v in _ls_tree(repo, tree).items()}
    sub = {}
    for parts, oid in adds.items():
        if len(parts) == 1:
            entries[parts[0]] = (b'100644', b'blob', oid)
        else:
            sub.setdefault(parts[0], {})[parts[1:]] = oid
    for name, below in sub.items():
        cur = entries.get(name)
        entries[name] = (b'040000', b'tree', _write_tree(repo, cur[2].decode() if cur else None, below).encode())
    data = b''.join(b'%s %s %s\t%s\0' % (m, t, o, n) for n, (m, t, o) in sorted(entries.items()))
    rc, out, err = _git(repo, ['mktree', '-z'], data=data)
    if rc != 0:
        raise RefError('cannot write a tree: %s' % _tail(err))
    return out.decode().strip()


def _union_commit(repo, tree, tip, files):
    fmt = _object_format(repo)
    fetched_items = _ls_tree(repo, tip, recursive=True) if tip else {}
    adds, conflicts = _plan(fetched_items, files, fmt)
    if conflicts:
        return 'conflict', conflicts
    if not adds:
        return 'same', None
    blobs = {}
    for path, (oid, data) in adds.items():
        rc, out, err = _git(repo, ['hash-object', '-w', '--stdin'], data=data)
        if rc != 0 or out.strip() != oid:
            raise RefError('cannot write the blob of %s: %s' % (path, _tail(err) if rc else 'its oid differs'))
        blobs[tuple(path.encode('ascii').split(b'/'))] = oid
    rc, out, err = _git(repo, ['rev-parse', '--verify', '--quiet', tip + '^{tree}']) if tip else (0, b'', '')
    if tip and rc != 0:
        raise RefError('cannot read the tree of %s: %s' % (tip, _tail(err)))
    new_tree = _write_tree(repo, out.decode().strip() if tip else None, blobs)
    ident = ['-c', 'user.name=%s' % IDENT[0], '-c', 'user.email=%s' % IDENT[1], '-c', 'author.name=%s' % IDENT[0],
             '-c', 'author.email=%s' % IDENT[1], '-c', 'committer.name=%s' % IDENT[0], '-c', 'committer.email=%s' % IDENT[1]]
    args = ident + ['commit-tree', '--no-gpg-sign', '-m', 'check-record/2 %s' % tree] + (['-p', tip] if tip else []) + [new_tree]
    rc, out, err = _git(repo, args)
    if rc != 0:
        raise RefError('cannot write the commit: %s' % _tail(err))
    return 'commit', out.decode().strip()


def _push(repo, remote, commit, tree, timeout):
    """-> ('ok' | 'non-ff' | 'busy' | 'rejected' | 'error', detail). non-ff: another push was faster; busy: one holds the lock of the ref."""
    ref = ref_name(tree)
    rc, out, err = _git(repo, ['push'] + list(PUSH_OPTIONS) + ['--', remote, '%s:%s' % (commit, ref)], timeout=timeout)
    for line in out.decode('utf-8', 'replace').splitlines():
        parts = line.split('\t')
        if len(parts) < 3 or not parts[1].endswith(':' + ref):
            continue
        flag, summary = parts[0], parts[2]
        if flag in (' ', '*', '=') and rc == 0:
            return 'ok', summary
        if flag == '!' and NONFF_RE.search(summary):
            return 'non-ff', summary
        if flag == '!' and BUSY_RE.search(summary):
            return 'busy', '%s %s' % (summary, _tail(err))
        if flag == '!':
            return 'rejected', '%s %s' % (summary, _tail(err))
        return 'error', '%s %s' % (summary, _tail(err))
    return 'error', _tail(err) if err.strip() else 'git push exited %d' % rc


def _keep_local(repo, tree, commit):
    ref = ref_name(tree)
    cur = _rev(repo, ref)
    if cur == commit:
        return True
    if cur is not None and _git(repo, ['merge-base', '--is-ancestor', cur, commit])[0] != 0:
        return False
    return _git(repo, ['update-ref', '-m', 'check-record/2 push', ref, commit, cur or ''])[0] == 0


class PushResult:
    def __init__(self, status, attempts=0, commit=None, conflicts=(), detail=''):
        self.status, self.attempts, self.commit, self.conflicts, self.detail = status, attempts, commit, list(conflicts), detail

    @property
    def ok(self):
        return self.status in ('pushed', 'up-to-date')

    def __repr__(self):
        return 'PushResult(%s, attempts=%d, commit=%s, conflicts=%r, detail=%r)' % (self.status, self.attempts, self.commit,
                                                                                   self.conflicts, self.detail)


def push_records(repo, remote, ledger, tree, report=None, attempts=MAX_ATTEMPTS, timeout=TIMEOUT, keep_local=True, judge=None):
    """-> PushResult; never raises for a remote, ref or ledger problem. judge(tip or None, the tip of the ref of version 1 or None, COMMIT, {mirror path:
    bytes added}) is asked before each push, again after a lost race: a text from it stops the call with nothing pushed (`held`)."""
    report = report or _stderr
    try:
        ref = ref_name(tree)
        check_remote(remote)
    except (ValueError, C.UsageError) as e:
        report('push not made: %s' % e)
        return PushResult('failed', detail=str(e))
    limit = max(1, min(int(attempts), MAX_ATTEMPTS))
    n, last = 0, ''
    while n < limit:
        n += 1
        tips = tip = None
        try:
            try:
                tips = _Tips(repo, remote, tree, timeout)
                tip = tips.tip
                files = ledger_mirror(ledger, tree)
                what, val = _union_commit(repo, tree, tip, files)
            except (RefError, MirrorError, C.UsageError) as e:
                report('%s not pushed to %s: %s' % (ref, remote, e))
                return PushResult('failed', n, tip, detail=str(e))
            if what == 'conflict':
                for path in val:
                    report('%s on %s holds other bytes at %s than this ledger: not pushed (a record never changes, so this is '
                           'tampering or a broken ledger)' % (ref, remote, path))
                return PushResult('conflict', n, tip, val, 'other bytes at %d path(s) of the remote mirror' % len(val))
            if what == 'same':
                return PushResult('up-to-date', n, tip, detail='the remote holds every record of this ledger')
            commit = val
            if judge:
                try:
                    there = _read_tree_files(repo, tip) if tip else {}
                except RefError as e:
                    report('%s not pushed to %s: %s' % (ref, remote, e))
                    return PushResult('failed', n, tip, detail=str(e))
                why = judge(tip, tips.old, commit, {p: data for p, data in files.items() if p not in there})
                if why:
                    return PushResult('held', n, tip, detail=why)
            outcome, detail = _push(repo, remote, commit, tree, timeout)
            if outcome == 'ok':
                if keep_local and not _keep_local(repo, tree, commit):
                    report('%s pushed to %s, but the local %s was not moved to %s' % (ref, remote, ref, commit))
                return PushResult('pushed', n, commit, detail=detail)
            if outcome == 'rejected':
                try:
                    if _on_server(repo, remote, [ref], timeout).get(ref) != tip:  # the remote's compare-and-swap lost a race: the ref moved after the fetch
                        outcome = 'non-ff'
                except RefError:
                    pass
            if outcome == 'busy' and n < limit:
                _pause(BUSY_WAIT * 2 ** (n - 1))
            if outcome not in ('non-ff', 'busy'):
                report('%s not pushed to %s: %s' % (ref, remote, detail))
                return PushResult('failed', n, tip, detail=detail)
            last = detail
        finally:
            if tips:
                tips.drop()
    detail = 'refused %d times: another writer kept moving it, or its lock stays held (%s)' % (n, last)
    report('%s not pushed to %s: %s' % (ref, remote, detail))
    return PushResult('failed', n, None, detail=detail)
