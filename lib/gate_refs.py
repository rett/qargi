#!/usr/bin/env python3
"""check-record/1 record refs: the fetch, the push and the tree chain's known records of spec sections 9.3 and 9.4.

The owner's standing ruling, which nothing here relaxes: the gate may push signed check records under refs/check-record/1/* at any
time, without asking; record refs only, never a branch or a tag, and never a force. So the one push this module makes is
`COMMIT:refs/check-record/1/<tree>`, a fast-forward: never a `+` refspec, --force, --force-with-lease, --mirror, --all, --tags or a
delete. The git runner refuses any other push argv before git starts (ForbiddenPush), so a later edit cannot slip one in.

Every git command runs in the real repository with `-c core.hooksPath=/dev/null` and with every GIT_* variable of the caller's
environment removed (spec 6.2), with --no-replace-objects (a replace ref never stands in for a stored object; git passes the setting on
to the git processes it starts), with LC_ALL=C, no terminal (a new session, stdin closed: a credential prompt fails instead of
waiting), a timeout that kills the whole process group, and no tag, submodule, FETCH_HEAD, remote-tracking ref or automatic gc
side effect. The user's git configuration stays in force for the remote (its URL, its credentials). The refs this module writes in
the real repository all lie under refs/check-record/, which every check of qargi's ignores (spec 6.2): a private fetch ref
refs/check-record/fetch/<tree>/<32 hex>, deleted again with a compare-and-swap before the call returns, and, after a successful
push, the local record ref refs/check-record/1/<tree> at the pushed commit (spec 9.3 MAY; moved only forward).

API (lib/check_record.py is imported as C; its errors and the Ledger are used as they are)

  REF_PREFIX = 'refs/check-record/1/', MAX_ATTEMPTS = 5, TIMEOUT = 120 (seconds per git call)
  ref_name(tree) -> 'refs/check-record/1/<tree>'      ValueError unless tree is an oid (40 or 64 lowercase hex)
  check_remote(remote) -> remote                       C.UsageError (exit 2) for a remote that is empty, longer than 4096
                                                       characters, holds a control character or starts with '-'; a name or a
                                                       URL or a path, as --remote REMOTE gives it
  RefError(Exception)                                  the fetch failed for a reason other than a ref that does not exist (the
                                                       remote cannot be reached, the ref is not a commit, its tree cannot be
                                                       read): run's step 5 reports `error`, exit 1, with nothing written
  ForbiddenPush(Exception)                             a push argv outside the ruling; never raised by this module's own calls

  fetch(repo, remote, tree, timeout=TIMEOUT) -> Fetched
      Spec 6.1 step 5 and 9.4: fetch refs/check-record/1/<tree> from REMOTE into a private ref of the real repository, read the
      tree of the fetched commit, and drop the private ref. A ref the remote does not have is no error (tip None, no records).
  Fetched                                              .tree .remote .tip (commit oid or None) .files {mirror path: bytes, or None
                                                       for an entry that is not a regular blob} .mirror (C.Mirror of .files)
                                                       .records [bytes]: the records in the mirror layout, from every principal,
                                                       which is what C.Ledger.append takes as `known`

  known_records(ledger, tree, fetched=None) -> [bytes]
      Spec 9.4's known records: those of LEDGER/check-record-1/<tree>/ under every key, then those of the last fetched mirror.
  tree_prev(ledger, tree, fetched=None) -> sha256 or None
      The tree_prev a record of `tree` written now would get: C.latest_known over known_records. C.Ledger.append computes the same
      value itself under the append lock (pass fetched.records as `known`); this is for messages and checks.

  ledger_mirror(ledger, tree) -> {mirror path: bytes}
      The ledger's records of `tree` in the layout of spec 9.3: <base or root>/<digest>/<env>/<principal>/NNNN.RESULT.json and its
      .sig, byte for byte, where <principal> is the record's runner.signer. Only record files and the signature beside a present
      record: never a log, a lock, HEAD, a dotfile or a lone .sig (an interrupted write, whose record does not exist yet). A link or a
      directory whose name is outside the layout is skipped. MirrorError when a record cannot be read or names no valid signer.
  MirrorError(Exception)

  push_records(repo, remote, ledger, tree, report=None, attempts=MAX_ATTEMPTS, timeout=TIMEOUT, keep_local=True, judge=None)
      -> PushResult
      Spec 9.3's push, at most `attempts` (and never more than 5) times in all:
        1. fetch the remote ref, if it exists, into a private ref (as fetch does);
        2. build the union of the fetched commit's tree and ledger_mirror(ledger, tree). A path the fetched tree holds with other
           bytes, or a path that runs through a file of the fetched tree, is a conflict: nothing is pushed, each path is reported
           (records never change, so this is tampering or a broken ledger), and the call ends;
        3. when the union adds nothing, nothing is committed or pushed (`up-to-date`); otherwise commit it with the fetched commit
           as its only parent, or no parent when the ref is new, and the message `check-record/1 <tree>`;
        4. push COMMIT:refs/check-record/1/<tree>, a fast-forward, without force;
        5. on a non-fast-forward rejection (another writer moved the ref after the fetch), start again from 1. That is git's own
           refusal (non-fast-forward, fetch first), the remote's refusal of an incorrect old value (a concurrent push won the
           remote's compare-and-swap after both passed its hooks), or any other refusal of the remote while the ref no longer names
           the fetched tip. The remote's refusal because another push holds the lock of the ref is tried again too, after a short
           wait: the ref does not show that push yet. Any other refusal, a pre-receive hook's included, ends the call.
      Never raises for a failed fetch, conflict, rejection or remote error: each is reported through report(message) (default:
      one line on stderr) and returned, since a failed push does not change the verb's result, status line or exit code, and the
      records stand in the ledger. A remote that check_remote refuses or a tree that is not an oid is reported and `failed` too.
      judge(fetched tip or None, COMMIT, {mirror path: bytes} that COMMIT adds) is asked before each push: a text from it stops
      the call with nothing pushed (`held`, the text in .detail, not reported).
      With keep_local, a pushed commit also moves the local refs/check-record/1/<tree> forward (never backward).
  PushResult                                           .status: 'pushed', 'up-to-date', 'held', 'conflict' or 'failed';
                                                       .ok (pushed or up-to-date) .commit (the pushed or current remote tip, or
                                                       None) .attempts (fetch-and-push rounds made) .conflicts [mirror path]
                                                       .detail (one line)

Use: `f = fetch(repo, remote, key.tree)` under the per-key lock before the verdict is read (RefError: `error`, exit 1, nothing
written), every record through `ledger.append(key, obj, signer, known=f.records)`, and `push_records` after the last one, whose outcome
never changes the exit code of a run."""
import hashlib, os, re, signal, subprocess, sys, time  # noqa: E401

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import check_record as C  # noqa: E402

REF_PREFIX = 'refs/check-record/1/'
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
# another push holds the lock of the ref and has not moved it yet: the ref still names the fetched tip, and git calls a new ref one
# that already exists
BUSY_RE = re.compile(r'\[remote rejected\] \((reference already exists|failed to update ref|cannot lock ref)\b')
NO_REF_RE = re.compile(r"couldn't find remote ref")
BUSY_WAIT = 0.25   # seconds before the next round after such a refusal, doubled each time (3.75 s in all over the five rounds)
_pause = time.sleep


class RefError(Exception):
    """The record ref could not be fetched (other than a ref that does not exist): an infrastructure error."""


class MirrorError(Exception):
    """The ledger's records of a tree cannot be laid out as a mirror (a record that cannot be read, or names no valid signer)."""


class ForbiddenPush(Exception):
    """A push argv outside the owner's ruling: only COMMIT:refs/check-record/1/<tree>, a fast-forward, never a force or a delete."""


def ref_name(tree):
    if not isinstance(tree, str) or not OID_RE.fullmatch(tree):
        raise ValueError('a record ref needs a tree oid, not %r' % (tree,))
    return REF_PREFIX + tree


def check_remote(remote):
    if (not isinstance(remote, str) or not remote or len(remote) > 4096 or CTRL_RE.search(remote) is not None
            or remote.startswith('-')):
        raise C.UsageError('the remote %r is not a remote name, URL or path' % (remote,))
    return remote


def _push_guard(args):
    """Refuse any push argv but `push PUSH_OPTIONS -- REMOTE OID:refs/check-record/1/<oid>` (ForbiddenPush)."""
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
        raise ForbiddenPush('the refspec %r is not COMMIT:refs/check-record/1/<tree> (no +, no delete, no other ref)' % rest[2])
    check_remote(rest[1])


def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['LC_ALL'] = 'C'
    return env


def _git(repo, args, data=None, timeout=TIMEOUT):
    """git -C repo CONFIG ARGS -> (returncode, stdout bytes, stderr text). The environment has no GIT_* variable; no terminal; a
    timeout kills the process group and returns 124. Every push argv passes _push_guard first."""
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
        except subprocess.TimeoutExpired:   # a helper that left the process group still holds a pipe: do not wait for it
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
    """Delete a private ref with a compare-and-swap against oid; a failure leaves a ref every check ignores."""
    if oid:
        _git(repo, ['update-ref', '-d', ref, oid])


# ---- the fetch (spec 6.1 step 5, 9.3 step 1, 9.4) ------------------------------------------------------------------------------------

def _fetch_tip(repo, remote, tree, timeout):
    """Fetch refs/check-record/1/<tree> into a new private ref -> (private ref, commit oid), or (None, None) when the remote has
    no such ref. RefError otherwise. The caller drops the private ref."""
    ref = ref_name(tree)
    check_remote(remote)
    priv = '%s%s/%s' % (FETCH_PREFIX, tree, C.new_run_id())
    for again in (True, False):
        rc, _, err = _git(repo, ['fetch', '--quiet', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules', '--refmap=',
                                 '--', remote, '%s:%s' % (ref, priv)], timeout=timeout)
        if rc == 0:
            break
        lrc, out, lerr = _git(repo, ['ls-remote', '--', remote, ref], timeout=timeout)
        if lrc != 0:
            raise RefError('cannot fetch %s from %s: %s' % (ref, remote, _tail(lerr or err)))
        if not any(ln.split('\t', 1)[-1] == ref for ln in out.decode('utf-8', 'replace').splitlines()):
            return None, None
        if not (again and NO_REF_RE.search(err)):   # with it, another push made the ref between the two questions
            raise RefError('cannot fetch %s from %s: %s' % (ref, remote, _tail(err)))
    tip = _rev(repo, priv)
    if tip is None:
        raise RefError('the fetch of %s from %s left no private ref' % (ref, remote))
    rc, out, _ = _git(repo, ['cat-file', '-t', tip])
    if rc != 0 or out.strip() != b'commit':
        _drop_ref(repo, priv, tip)
        raise RefError('%s on %s is not a commit (%s)' % (ref, remote, out.decode(errors='replace').strip() or 'unreadable'))
    return priv, tip


class Fetched:
    """The record ref of one tree as the last fetch found it."""

    def __init__(self, tree, remote, tip, files):
        self.tree, self.remote, self.tip, self.files = tree, remote, tip, files
        self.mirror = C.Mirror(files)
        self.records = list(self.mirror.records.values())


def _read_tree_files(repo, tip):
    try:
        return C.GitRepo(repo).tree_files(tip)
    except (C.UsageError, ValueError, IndexError, KeyError) as e:
        raise RefError('cannot read the tree of %s: %s' % (tip, e))


def fetch(repo, remote, tree, timeout=TIMEOUT):
    """Spec 6.1 step 5: the record ref of `tree` from REMOTE -> Fetched (tip None when the remote has no such ref). RefError."""
    priv, tip = _fetch_tip(repo, remote, tree, timeout)
    if tip is None:
        return Fetched(tree, remote, None, {})
    try:
        return Fetched(tree, remote, tip, _read_tree_files(repo, tip))
    finally:
        _drop_ref(repo, priv, tip)


def known_records(ledger, tree, fetched=None):
    """Spec 9.4: the bytes of the records of `tree` in the local ledger, under every key, and in the last fetched mirror."""
    ref_name(tree)
    return ledger.tree_records(tree) + (list(fetched.records) if fetched is not None else [])


def tree_prev(ledger, tree, fetched=None):
    """The sha256 of the latest known record of `tree` (spec 9.4), or None when no record of it is known."""
    return C.latest_known(tree, known_records(ledger, tree, fetched))


# ---- the ledger's mirror (spec 9.3) --------------------------------------------------------------------------------------------------

def _read_regular(path, limit):
    """The bytes of a regular file (no link followed), or None when it is not one."""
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
        signer = C.strict_load(data)['runner']['signer']
    except (ValueError, RecursionError, KeyError, TypeError) as e:
        raise MirrorError('%s: its runner.signer cannot be read (%s)' % (path, e))
    if not isinstance(signer, str) or not C.PRINCIPAL_RE.fullmatch(signer):
        raise MirrorError('%s: runner.signer %r is not a principal' % (path, signer))
    return signer


def ledger_mirror(ledger, tree):
    """The ledger's records of `tree` as mirror files {<base>/<digest>/<env>/<principal>/<name>: bytes} (spec 9.3), read from the
    record files C.Ledger.walk names. MirrorError, also when a directory of the ledger cannot be listed."""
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
        sig = _read_regular(f.path + '.sig', C.MAX_SIG)   # read after its record: a .sig is in place before its .json
        prefix = '/'.join((f.base, f.digest, f.env, _signer(data, f.path)))
        out[prefix + '/' + f.name] = data
        if sig is not None:
            out[prefix + '/' + f.name + '.sig'] = sig
    return out


# ---- the union tree and the commit (spec 9.3 steps 2 and 3) ---------------------------------------------------------------------------

def _object_format(repo):
    rc, out, _ = _git(repo, ['rev-parse', '--show-object-format'])
    return out.decode().strip() if rc == 0 and out.strip() else 'sha1'


def _blob_oid(fmt, data):
    return hashlib.new('sha256' if fmt == 'sha256' else 'sha1', b'blob %d\0' % len(data) + data).hexdigest()


def _ls_tree(repo, rev, recursive=False):
    """{path (bytes): (mode, type, oid) (bytes)} of a tree; with recursive, every entry below it, trees included."""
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
    """-> (additions {path: (oid, bytes)}, conflicts [path]): the files the union adds to the fetched tree, and those it cannot."""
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
    """The tree `tree` (an oid, or None for an empty one) with the blobs adds {(part, ...): oid} added -> the new tree's oid."""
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
    """Steps 2 and 3 -> ('conflict', [path]) | ('same', None) | ('commit', oid). RefError when git fails."""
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
    args = ident + ['commit-tree', '--no-gpg-sign', '-m', 'check-record/1 %s' % tree] + (['-p', tip] if tip else []) + [new_tree]
    rc, out, err = _git(repo, args)
    if rc != 0:
        raise RefError('cannot write the commit: %s' % _tail(err))
    return 'commit', out.decode().strip()


# ---- the push (spec 9.3 steps 4 and 5) ---------------------------------------------------------------------------------------------

def _push(repo, remote, commit, tree, timeout):
    """Push COMMIT:refs/check-record/1/<tree>, a fast-forward -> ('ok' | 'non-ff' | 'busy' | 'rejected' | 'error', detail): non-ff is git's
    own refusal of a push that is not a fast-forward of the remote ref, or the remote's when the ref no longer held the old value
    (a concurrent push won its compare-and-swap); busy is the remote's refusal while another push holds the lock of the ref;
    rejected is any other refusal of the remote."""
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


def _remote_value(repo, remote, tree, timeout):
    """The oid the remote's record ref names now -> (True, oid or None), or (False, None) when the remote cannot be asked."""
    ref = ref_name(tree)
    rc, out, _ = _git(repo, ['ls-remote', '--', remote, ref], timeout=timeout)
    if rc != 0:
        return False, None
    for ln in out.decode('utf-8', 'replace').splitlines():
        oid, _, name = ln.partition('\t')
        if name == ref:
            return True, oid
    return True, None


def _keep_local(repo, tree, commit):
    """Move the local refs/check-record/1/<tree> to COMMIT when it is absent or an ancestor of it (spec 9.3 MAY)."""
    ref = ref_name(tree)
    cur = _rev(repo, ref)
    if cur == commit:
        return True
    if cur is not None and _git(repo, ['merge-base', '--is-ancestor', cur, commit])[0] != 0:
        return False
    return _git(repo, ['update-ref', '-m', 'check-record/1 push', ref, commit, cur or ''])[0] == 0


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
    """Spec 9.3: push the ledger's records of `tree` to REMOTE's refs/check-record/1/<tree> as a fast-forward -> PushResult. Never
    raises for a remote, ref or ledger problem: it is reported (report(message), default stderr) and returned."""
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
        priv = tip = None
        try:
            try:
                priv, tip = _fetch_tip(repo, remote, tree, timeout)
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
                why = judge(tip, commit, {p: data for p, data in files.items() if p not in there})
                if why:
                    return PushResult('held', n, tip, detail=why)
            outcome, detail = _push(repo, remote, commit, tree, timeout)
            if outcome == 'ok':
                if keep_local and not _keep_local(repo, tree, commit):
                    report('%s pushed to %s, but the local %s was not moved to %s' % (ref, remote, ref, commit))
                return PushResult('pushed', n, commit, detail=detail)
            if outcome == 'rejected':
                asked, now = _remote_value(repo, remote, tree, timeout)
                if asked and now != tip:   # the remote's compare-and-swap lost a race: the ref moved after the fetch
                    outcome = 'non-ff'
            if outcome == 'busy' and n < limit:
                _pause(BUSY_WAIT * 2 ** (n - 1))
            if outcome not in ('non-ff', 'busy'):
                report('%s not pushed to %s: %s' % (ref, remote, detail))
                return PushResult('failed', n, tip, detail=detail)
            last = detail
        finally:
            if priv:
                _drop_ref(repo, priv, tip)
    detail = 'refused %d times: another writer kept moving it, or its lock stays held (%s)' % (n, last)
    report('%s not pushed to %s: %s' % (ref, remote, detail))
    return PushResult('failed', n, None, detail=detail)
