#!/usr/bin/env python3
"""qargi gate: the reference implementation of check-record/2, the exact-tree gate. "Spec" with a
number is a section of docs/reference/check-record/ledger-and-ci.md.
A gate runs the declared steps of a checks file on one exact tree, in a private clone and a sandbox, and writes a signed record of the result;
the first failed step stops the run and a fail is final. bin/qargi execs this module (no wrapper process stays between the caller and the gate,
so a signal or a kill reaches the gate itself).

The command line of spec section 13, which the conformance suite (tests/conformance/check-record) drives, and one verb of qargi's own:
  run         --repo DIR --commit REV --checks FILE [--pin FILE]... [--ledger DIR] [--key FILE] [--trust DIR] [--env ID] [--sandbox ID]
              [--profiles DIR] [--remote REMOTE] [--private-root DIR]
  check       --repo DIR --commit REV --checks FILE [--pin FILE]... [--ledger DIR] [--trust DIR] [--env ID] [--private-root DIR]
  merge       --repo DIR --into BRANCH --from BRANCH --checks FILE [--pin FILE]... [the options of run] -- MERGER...
  gc-subjects --repo DIR [--ledger DIR]
  key         [--key FILE]   prints the resolved key path, its principal and its allowed_signers line of the namespace check-record/2
There is no force, skip, retry, keep-going or override option (spec 1, R4): an unknown option is a usage error.

Exit 0 pass (merged for merge), 1 any other verdict (fail, busy, none, invalid, refused, error, mismatch), 2 a usage or configuration error
with nothing written and no status line; a gate stopped by SIGTERM, SIGINT or SIGHUP exits 128 + the signal, with no status line but one
printed before (it holds); a later run makes a pending record an interrupted fail. On exit 0 or 1 the last line of standard output is
`check-record/2 WORD tree=... base=... digest=... env=...` (`check-record/2 gc-subjects removed=N kept=M` for gc-subjects).

Defaults of qargi (spec 5, 6.4, 9.1, 10.1): the ledger is --ledger, else GATE_LEDGER, else $QARGI_STATE/check-records; the key is --key, else
CHECK_RECORD_KEY, else $QARGI_CONF/credentials/marshal_ed25519 (the marshal's key); the profiles directory is --profiles, else
CHECK_RECORD_PROFILES, else $QARGI_CONF/check-record/profiles; the trust set is --trust, else CHECK_RECORD_TRUST, else the base commit's
.check-record/; the private root is --private-root, else CHECK_RECORD_TMP, else TMPDIR, else /tmp. runner.host is qargi's instance id
(lib/instance_id.py) and runner.tool is qargi-gate/VERSION.

The pieces: lib/check_record.py (the checks file, the digest, records, the ledger and its locks, the trust set, verification and the
verdict), lib/gate_sandbox.py (profiles, the bwrap view, the runner of a step and the checks of a run before its first step) and, for
--remote, lib/gate_refs.py (the record refs of spec 9.3 and the known records of the tree chain, 9.4), reached through remote_fetch and
remote_push only: the fetch is step 5 (before the verdict, so every record of the run names the latest known record of the tree in
treePrev), the push is step 15 (after the run's last record, a fast-forward of refs/check-record/2/<tree>
only, never a branch, a tag or a force; its outcome is reported on stderr and never changes the status line or the exit code). The
merge verb is lib/gate_merge.py (spec 12), which runs its gate phase through Gate below.

The order of a run is spec 6.1, steps 1 to 15 (Gate.configure for 1 to 3, Gate.execute for 4 to 15). Each git command on the private
clone runs with every GIT_* variable removed, GIT_CONFIG_GLOBAL=/dev/null, GIT_CONFIG_NOSYSTEM=1, GIT_ATTR_NOSYSTEM=1 and the -c settings of CLONE_CONFIG; each
on the real repository with every GIT_* variable removed and core.hooksPath=/dev/null. Every git command of the gate, of
lib/check_record.py and of lib/gate_refs.py also has --no-replace-objects (git passes it on to the git processes it starts): a replace ref
never makes git read another object for a commit, so the key, the subject and the trust set are those of the objects as stored. A
repository with a graft file that is not empty (which changes the parents git reads, replace objects off or on) is refused with exit 2
by every verb, as `feature finish` refuses it. A fresh clone is checked as spec 6.5 says, never by the exit status of git
checkout (0 even for a blob it could not read). bwrap is started from this process's main thread (no thread is ever
made), since its --die-with-parent follows the thread that started it. No step timeout (spec 14).

Switches (tests only): QARGI_GATE_TEST_NO_OVERLAY=1 makes the overlay probe of lib/gate_sandbox.py fail, so a profile with an overlay bind
is refused with exit 2 (no other bind is used in its place); QARGI_BWRAP names the bwrap to run."""
import contextlib, errno, hashlib, os, re, signal, stat, subprocess, sys, time  # noqa: E401

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import check_record as CR  # noqa: E402
import gate_refs as GR  # noqa: E402
import gate_sandbox as GS  # noqa: E402

TOOL = 'qargi-gate'
SUBJECT_PREFIX = 'refs/check-record/subject/'
CLONE_SUBJECT = 'refs/check-record/subject'
FETCH_BASE = 'fetch the base (git fetch --unshallow, or --deepen=1)'
REAL_CONFIG = ['-c', 'core.hooksPath=/dev/null']
CLONE_CONFIG = ['-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false',
                '-c', 'core.excludesFile=/dev/null', '-c', 'core.attributesFile=/dev/null', '-c', 'advice.detachedHead=false']

# The options of each verb (spec 13). Every option takes one value; --pin may be given more than once, every other option once.
OPTS = {
    "run": ("--repo", "--commit", "--checks", "--pin", "--ledger", "--key", "--trust", "--env", "--sandbox", "--profiles", "--remote",
            "--private-root"),
    "check": ("--repo", "--commit", "--checks", "--pin", "--ledger", "--trust", "--env", "--private-root"),
    "merge": ("--repo", "--into", "--from", "--checks", "--pin", "--ledger", "--key", "--trust", "--env", "--sandbox", "--profiles",
              "--remote", "--private-root", "--message-file"),
    "gc-subjects": ("--repo", "--ledger"),
    "key": ("--key",),
}
REQUIRED = {"run": ("--repo", "--commit", "--checks"), "check": ("--repo", "--commit", "--checks"),
            "merge": ("--repo", "--into", "--from", "--checks"), "gc-subjects": ("--repo",), "key": ()}
REPEATABLE = ("--pin",)
USAGE = ("usage: qargi gate run --repo DIR --commit REV --checks FILE [--pin FILE]... [--ledger DIR] [--key FILE] [--trust DIR] [--env ID]\n"
         "                      [--sandbox ID] [--profiles DIR] [--remote REMOTE] [--private-root DIR]\n"
         "       qargi gate check --repo DIR --commit REV --checks FILE [--pin FILE]... [--ledger DIR] [--trust DIR] [--env ID] [--private-root DIR]\n"
         "       qargi gate merge --repo DIR --into BRANCH --from BRANCH --checks FILE [--message-file FILE] [options of run] -- MERGER...\n"
         "       qargi gate gc-subjects --repo DIR [--ledger DIR]\n"
         "       qargi gate key [--key FILE]")


class Usage(Exception):
    """Exit 2: the call or its configuration is invalid; nothing is written and no status line is printed."""


class PathRefused(Usage):
    """The call itself is right, only a PATH is not: the refusal says what to change and does not print the usage."""

    def __init__(self, fault, remedy):
        super().__init__('the PATH entry %s: the tree under test could supply the shell or a tool; %s' % (fault, remedy))


CALLER_PATH = 'start the gate with a PATH without it (leave the virtual environment, or `env PATH=... qargi gate ...`)'


class Stop(Exception):
    """The end of a verb with a status word (exit 0 for pass and merged, else 1)."""

    def __init__(self, word, key=None, why=None):
        Exception.__init__(self, word)
        self.word, self.key, self.why = word, key, why


class Terminated(BaseException):
    """The gate was asked to stop (SIGTERM, SIGINT, SIGHUP)."""

    def __init__(self, signum):
        BaseException.__init__(self, signum)
        self.signum = signum


def say(msg):
    sys.stderr.write('qargi gate: %s\n' % msg)
    sys.stderr.flush()


def status(word, key=None):
    sys.stdout.write(CR.status_line(word, key) + '\n')
    sys.stdout.flush()


# ---- signals --------------------------------------------------------------------------------------------------------------------------

class Signals:
    """SIGTERM, SIGINT and SIGHUP raise Terminated in the main thread, except inside held(), which defers them to its end (a record, HEAD
    or a ref is never left half written by the gate's own hand). Once one has raised it, the later ones are ignored: they would cut off the
    clean-up and change the exit status."""

    def __init__(self):
        self.depth, self.got, self.stopping = 0, None, False

    def install(self):
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, self._handler)

    def _handler(self, signum, frame):
        if self.stopping:
            return
        if self.depth:
            self.got = self.got or signum
            return
        self.stopping = True
        raise Terminated(signum)

    @contextlib.contextmanager
    def held(self):
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
            if not self.depth and self.got:
                got, self.got, self.stopping = self.got, None, True
                raise Terminated(got)


SIGNALS = Signals()


def kill_children():
    """SIGKILL every child of this process, and under the profile `none` every process of a step's session (a step's leader is our child
    and the leader of its session). bwrap dies with its parent anyway (--die-with-parent); this does not wait for that."""
    me = str(os.getpid())
    for n in os.listdir('/proc'):
        if not n.isdigit():
            continue
        try:
            with open('/proc/%s/stat' % n) as f:
                st = f.read()
        except OSError:
            continue
        rest = st[st.rfind(')') + 2:].split()
        if len(rest) > 3 and rest[1] == me:
            pid = int(n)
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if rest[3] == n:                       # a session leader: a step under none
                GS.kill_session(pid)


# ---- git ------------------------------------------------------------------------------------------------------------------------------

def git(cwd, *args, clone=False, data=None):
    """git with an argument list, every GIT_* variable removed and --no-replace-objects (the objects as stored); on the private
    clone also no global or system configuration or attributes and the -c settings of spec 6.2, on the real repository core.hooksPath=/dev/null.
    -> (exit status, stdout bytes, stderr text)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['LC_ALL'] = 'C'
    if clone:
        env['GIT_CONFIG_GLOBAL'] = '/dev/null'
        env['GIT_CONFIG_NOSYSTEM'] = '1'
        env['GIT_ATTR_NOSYSTEM'] = '1'
    argv = ['git', '-C', cwd, '--no-replace-objects'] + (CLONE_CONFIG if clone else REAL_CONFIG) + list(args)
    try:
        p = subprocess.run(argv, input=data, stdin=None if data is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env)
    except OSError as e:
        return 127, b'', 'git cannot be started: %s' % (e.strerror or e)
    return p.returncode, p.stdout, p.stderr.decode('utf-8', 'replace').strip()


def git_ok(cwd, *args, clone=False):
    rc, out, err = git(cwd, *args, clone=clone)
    if rc != 0:
        raise OSError('git %s: %s' % (' '.join(args[:2]), err or 'exit status %d' % rc))
    return out


class Repo:
    """The real repository named by --repo (spec 2): its working tree (None when bare), its main working tree (main_top, None when the
    repository is bare), every entry of `git worktree list` (worktrees, the main one first), its common git directory, its object directory, and a read-only GitRepo of lib/check_record.py over it. Usage
    (exit 2, nothing written) for a repository with a graft file that is not empty: a graft changes the parents git reads for a commit
    even with replace objects off, so the base and the trust set it would give are not the stored commit's."""

    def __init__(self, path):
        if not path or not os.path.isdir(path):
            raise Usage('--repo %s is not a directory' % path)
        self.path = os.path.abspath(path)
        rc, out, err = git(self.path, 'rev-parse', '--path-format=absolute', '--git-common-dir', '--is-bare-repository')
        if rc != 0:
            raise Usage('--repo %s is not a git repository: %s' % (path, err))
        lines = out.decode('utf-8', 'surrogateescape').splitlines()
        self.common = os.path.normpath(lines[0])
        self.bare = lines[1:2] == ['true']
        self.top = None
        if not self.bare:
            rc, out, err = git(self.path, 'rev-parse', '--path-format=absolute', '--show-toplevel')
            if rc == 0 and out.strip():
                self.top = os.path.normpath(out.decode('utf-8', 'surrogateescape').strip())
        rc, out, err = git(self.path, 'rev-parse', '--path-format=absolute', '--git-path', 'objects')
        self.objects = os.path.normpath(out.decode('utf-8', 'surrogateescape').strip()) if rc == 0 and out.strip() \
            else os.path.join(self.common, 'objects')
        self.main_top, self.worktrees = self._worktrees()
        self.source = self.top or self.common        # what the private clone is made from
        self.gr = CR.GitRepo(self.path)
        try:
            graft = self.gr.graft_file()
        except CR.UsageError as e:
            raise Usage(str(e))
        if graft:
            raise Usage('%s has a graft file that is not empty (%s): a graft changes the parents git reads for a commit, so this '
                        'repository cannot be gated; remove the graft file (git replace --convert-graft-file turns it into replace '
                        'refs, which the gate does not follow)' % (path, graft))

    def _worktrees(self):
        """(the main working tree, every directory of the list), from `git worktree list --porcelain -z`. The first is the main
        one, None when it is bare. Usage when they cannot be listed: a step's view must hide each, wherever it lies."""
        rc, out, err = git(self.path, 'worktree', 'list', '--porcelain', '-z')
        first = out.split(b'\0\0', 1)[0].split(b'\0') if rc == 0 else []
        if not first or not first[0].startswith(b'worktree ') or len(first[0]) <= len(b'worktree '):
            why = (err or 'exit status %d' % rc) if rc else 'no main worktree in the list'
            raise Usage('the worktrees of %s cannot be listed: %s' % (self.path, why))
        paths = [os.path.normpath(os.fsdecode(f[len(b'worktree '):])) for f in out.split(b'\0') if f.startswith(b'worktree /')]
        return None if b'bare' in first[1:] else paths[0], paths

    def refuse_path(self, value, private_root, overlays=(), remedy=CALLER_PATH):
        """PathRefused when an entry of VALUE, a PATH, lets the tree or a step name a program (gate_sandbox.path_fault)."""
        places = [self.top, self.common, *self.worktrees], [os.path.join(private_root, CR.PRIVATE_PREFIX)]
        fault = GS.path_fault(value, *places)
        if fault:
            raise PathRefused(fault, remedy)
        fault = GS.path_fault(value, *places, overlays)
        if fault:
            raise PathRefused(fault, 'bind only the part of the cache that holds no programs')

    def commit(self, rev):
        c = self.gr.commit(rev) if rev and not rev.startswith('-') else None
        if c is None:
            raise Usage('%s is not a commit of %s' % (rev, self.path))
        return c

    def subject(self, commit):
        s = self.gr.subject(commit)
        if s is None or not s[1]:
            raise Usage('cannot read the commit %s' % commit)
        return s

    def ref(self, name):
        rc, out, _ = git(self.path, 'rev-parse', '--verify', '--quiet', '--end-of-options', name)
        return out.decode().strip() if rc == 0 else None

    def create_ref(self, name, oid):
        """Create NAME at OID, refusing a ref that exists (a compare-and-swap against the zero oid)."""
        rc, _, err = git(self.path, 'update-ref', '--no-deref', '-m', 'check-record/2 gate', name, oid, '0' * len(oid))
        if rc != 0:
            raise OSError('cannot create %s: %s' % (name, err or 'exit status %d' % rc))

    def delete_ref(self, name, oid):
        """Delete NAME with a compare-and-swap against OID -> None, or why it was not deleted."""
        rc, _, err = git(self.path, 'update-ref', '--no-deref', '-d', name, oid)
        return None if rc == 0 else (err or 'exit status %d' % rc)


# ---- record refs (lib/gate_refs.py) ----------------------------------------------------------------------------------------------------

class RemoteError(Exception):
    """The record ref could not be fetched (spec 6.1 step 5): an infrastructure error, reported as error with nothing written."""


def remote_fetch(repo, remote, tree):
    """Spec 6.1 step 5 and 9.4: fetch refs/check-record/2/<tree> of REMOTE, and the ref of version 1, into private refs of the real repository
    -> gate_refs.Fetched. Every record of the run passes its .records, those of every principal there, to Ledger.append as `known`. RemoteError
    when the fetch fails for any reason but a missing ref."""
    try:
        return GR.fetch(repo.path, remote, tree)
    except (GR.RefError, CR.UsageError, ValueError) as e:
        raise RemoteError(str(e) or e.__class__.__name__)


def remote_push(repo, remote, ledger, tree, report=None, judge=None, need=()):
    """Spec 9.3: push this ledger's records of TREE (ledger: a CR.Ledger, or its root directory) to REMOTE as a fast-forward of
    refs/check-record/2/<tree>, and no other ref -> gate_refs.PushResult. Never raises: a failed fetch, a conflict, a rejection or an
    error of the push is reported through report (default: say) and returned, and the records stand in the ledger. judge, need:
    as gate_refs.push_records takes them; what the judge holds back is not reported."""
    report = report or say
    if not isinstance(ledger, CR.Ledger):
        ledger = CR.Ledger(ledger)
    try:
        return GR.push_records(repo.path, remote, ledger, tree, report=report, judge=judge, need=need)
    except Exception as e:                 # push_records reports its own failures; anything else is a defect, and still not the verb's result
        report('refs/check-record/2/%s not pushed to %s: %s: %s' % (tree, remote, e.__class__.__name__, e))
        return GR.PushResult('failed', detail=str(e))


def refuse_old(ledger_root, tree, base, env, repo=None, fetched=None):
    """Spec 9.5 -> why a record of version 1 in the ledger, or in the history of its ref in FETCHED, stands against (TREE, BASE, any digest, ENV), or
    None. OSError or check_record.UsageError when the look cannot be completed: then nothing may go on as if there were none."""
    found = CR.old_records(ledger_root, tree, base, env)
    if found:
        return CR.old_record_why(ascii(found[0])[1:-1], 'the ledger')
    if fetched is not None and fetched.old_tip is not None:
        ref = '%s of %s' % (GR.old_ref_name(tree), fetched.remote)
        found = repo.gr.old_records(fetched.old_tip, base, env)
        if found:
            return CR.old_record_why(ascii(found[0])[1:-1], ref)
    return None


OLD_UNKNOWN = 'whether there is a record of version 1 for this tree, base and env cannot be told: %s. Nothing is run, recorded, pushed or landed'


def shows_fail(new):
    """Is one of the records NEW ({mirror path: bytes}) a fail, or a pending record with no later record of its run, which CI counts as one?"""
    for p in new:
        d, name = p.rsplit('/', 1)
        if name.endswith('.fail.json') or name.endswith('.pending.json') and \
                not any('%s/%04d.%s.json' % (d, int(name[:4]) + 1, r) in new for r in CR.RESULTS):
            return True
    return False


def ends_run(new, mirror, base, env):
    """Is one of the records NEW the missing end of a run whose pending record is the last of its chain in MIRROR, under (BASE, any digest, ENV)?"""
    for p in new:
        b, d, e, principal, name = p.split('/')
        if name.endswith('.json') and (b, e) == (base or 'root', env):
            there, n = mirror.keys.get((b, d, e), {}).get(principal, {}), int(name[:4])
            if '%04d.pending.json' % (n - 1) in there and not any('%04d.%s.json' % (n, r) in there for r in CR.RESULTS):
                return True
    return False


def held(new):
    n = sum(p.endswith('.json') for p in new)
    return '%d record%s of this ledger held back' % (n, '' if n == 1 else 's')


def listed(new):
    return ''.join('\n  ' + p for p in sorted(new) if p.endswith('.json'))


# ---- the clean check and the snapshot (spec 6.5, 6.6) -----------------------------------------------------------------------------------

def refuse_gitlinks(repo, tree):
    """Usage (exit 2, nothing written) when TREE holds a gitlink (mode 160000, a submodule). The clean check after a step runs git status
    in the private clone with the gate's own rights, outside the sandbox; for a gitlink in the index git status goes into the nested
    repository at that path and runs git there with that repository's configuration, and the step can write that repository (the clone's
    working tree is writable to it). A tree with no gitlink gives an index with none (the clone's .git, index included, is read-only to
    a step), so git status never runs git in a nested repository: an untracked one is only listed. Refusing the tree, rather than
    checking for a nested git directory before git status runs (which a race could defeat) or running the post-step commands in the
    step's view (another sandbox per step, and the gate's checks would then depend on what the step could change), is the rule that
    needs no inspection of what a step left."""
    try:
        links = repo.gr.gitlinks(tree)
    except CR.UsageError as e:
        raise Usage('the tree %s cannot be listed: %s' % (tree, e))
    if links:
        shown = ', '.join(links[:5]) + (', ...' if len(links) > 5 else '')
        raise Usage('the tree %s holds %d gitlink(s) (submodules: %s): the gate refuses such a tree, since its check after each step '
                    'would run git in a nested repository that the step can write' % (tree, len(links), shown))


def _printable(b):
    return all(0x20 <= c <= 0x7e for c in b)


def _entry(clone, rel):
    """One ignored entry -> ('file'|'symlink', sha256) or ('special', None)."""
    full = os.path.join(clone, os.fsdecode(rel))
    st = os.lstat(full)
    if stat.S_ISLNK(st.st_mode):
        return 'symlink', CR.sha256(os.fsencode(os.readlink(full)))
    if stat.S_ISREG(st.st_mode):
        return 'file', _file_sha(full)
    return 'special', None


def _file_sha(path):
    """The sha256 of a regular file's content, opened without following a link and without blocking on a FIFO put in its place."""
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError('%s is not a regular file' % path)
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _expand(clone, rel):
    """The files and symlinks under an ignored directory REL (bytes, ending in /), and every other entry that is not a directory; empty
    directories are not listed. -> [rel bytes]."""
    out, todo = [], [rel.rstrip(b'/')]
    while todo:
        d = todo.pop()
        full = os.path.join(clone, os.fsdecode(d))
        for name in sorted(os.listdir(os.fsencode(full))):
            r = d + b'/' + name
            st = os.lstat(os.path.join(clone, os.fsdecode(r)))
            if stat.S_ISDIR(st.st_mode):
                todo.append(r)
            else:
                out.append(r)
    return out


class Clean:
    """The result of a clean check: reason None, worktree-changed, ignored-outside or ignored-special; listing the representable ignored
    files and symlinks (the record's `ignored`); count every ignored entry found."""

    def __init__(self, reason, listing, count):
        self.reason, self.listing, self.count = reason, listing, count


def clean_check(clone, commit, tree, declared):
    """Spec 6.5 on the private clone. Raises OSError when a check cannot be completed."""
    out = git_ok(clone, 'rev-parse', 'HEAD', 'HEAD^{tree}', clone=True).decode().split()
    if out != [commit, tree]:
        return Clean('worktree-changed', [], 0)
    raw = git_ok(clone, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--ignored=matching', clone=True)
    ignored = []
    for item in raw.split(b'\0'):
        if not item:
            continue
        if item[:3] != b'!! ':
            return Clean('worktree-changed', [], 0)
        ignored.append(item[3:])
    for item in git_ok(clone, 'ls-files', '-v', '-z', clone=True).split(b'\0'):
        if item and (item[:1].islower() or item[:1] == b'S'):
            return Clean('worktree-changed', [], 0)
    entries = []
    for rel in ignored:
        if rel.endswith(b'/'):
            entries += _expand(clone, rel)
        else:
            entries.append(rel)
    listing, outside, special = [], False, False
    covered = CR.covering(declared)
    for rel in sorted(set(entries)):
        text = rel.decode('ascii', 'replace')
        if not covered(text):
            outside = True
        if not _printable(rel):
            special = True
            continue
        kind, sha = _entry(clone, rel)
        if kind == 'special':
            special = True
            continue
        listing.append({'path': text, 'type': kind, 'sha256': sha})
    reason = 'ignored-outside' if outside else 'ignored-special' if special else None
    return Clean(reason, listing, len(set(entries)))


def _snap_files(gitdir):
    lines = []

    def one(rel):
        full = os.path.join(gitdir, rel)
        st = os.lstat(full)
        if stat.S_ISLNK(st.st_mode):
            lines.append('link %s %s' % (rel, CR.sha256(os.fsencode(os.readlink(full)))))
        elif stat.S_ISREG(st.st_mode):
            lines.append('file %s %s' % (rel, _file_sha(full)))
        elif stat.S_ISDIR(st.st_mode):
            for name in sorted(os.listdir(full)):
                one(os.path.join(rel, name))
        else:
            lines.append('other %s %o' % (rel, stat.S_IFMT(st.st_mode)))

    for rel in ('config', 'info', 'hooks', os.path.join('objects', 'info')):
        if os.path.lexists(os.path.join(gitdir, rel)):
            one(rel)
    return lines


def snapshot(clone):
    """Spec 6.6: the sorted lines of the clone's config, info/, hooks/ and objects/info/ (regular files by content, symlinks by their
    target text) and of every ref. Raises OSError when it cannot be taken."""
    lines = _snap_files(os.path.join(clone, '.git'))
    refs = git_ok(clone, 'for-each-ref', '--format=%(refname) %(objectname)', clone=True).decode('utf-8', 'surrogateescape')
    lines += ['ref ' + r for r in refs.splitlines() if r]
    return sorted(lines)


# ---- one run of a key (spec 6.1) ---------------------------------------------------------------------------------------------------------

def private_clone(source, clone, commit):
    """CLONE, a new clone of the repository at SOURCE that shares its objects, with COMMIT checked out detached. It has none of the caller's git
    configuration, and its hooks do not run. Raises OSError. Also the clone of a task check (lib/task_check.py)."""
    rc, _, err = git(os.path.dirname(clone), 'clone', '-q', '--shared', '--no-checkout', source, clone, clone=True)
    if rc != 0:
        raise OSError('the private clone cannot be made: %s' % (err or 'exit status %d' % rc))
    git_ok(clone, 'update-ref', CLONE_SUBJECT, commit, clone=True)
    rc, _, err = git(clone, 'checkout', '-q', '--detach', commit, clone=True)
    if rc != 0:
        raise OSError('the subject cannot be checked out in the private clone: %s' % (err or 'exit status %d' % rc))


def _version():
    try:
        with open(os.path.join(os.path.dirname(HERE), 'VERSION')) as f:
            v = f.read().strip()
    except OSError:
        v = ''
    return v if re.fullmatch(r'[\x21-\x7e]+', v or '') else 'unknown'


def _instance_id():
    import instance_id as II
    import paths as PA
    try:
        i = II.ensure(PA.state())
    except (II.InstanceInvalid, II.InstanceMoved, OSError) as e:
        raise Usage('runner.host is qargi\'s instance id, which cannot be read: %s' % e)
    if not i or not re.fullmatch(r'[\x21-\x7e]+', i):
        raise Usage('runner.host is qargi\'s instance id, and there is none')
    return i


def default_ledger():
    import paths as PA
    return os.environ.get('GATE_LEDGER') or os.path.join(PA.state(), 'check-records')


def default_key():
    import paths as PA
    return os.path.join(PA.conf(), 'credentials', 'marshal_' + 'ed25519')


def default_profiles():
    import paths as PA
    return os.environ.get('CHECK_RECORD_PROFILES') or os.path.join(PA.conf(), 'check-record', 'profiles')


class Gate:
    """One run of one key (spec 6.1): `run`, and the gate phase of `merge` (lib/gate_merge.py). configure(commit) makes the private copies
    and checks the configuration (steps 1 to 3; Usage is exit 2 with nothing written); execute() does steps 4 to 15 and returns the status
    word; close() removes what configure made when execute did not run. configure(base=O, tree=T) checks the same configuration with no
    subject commit, O as the trusted revision: merge's step 1 (spec 12), before its merge commit exists; such a gate is closed, never
    executed. The refs merge keeps beside the run's subject ref (its preview ref) are never touched here."""

    def __init__(self, o, verb='run'):
        self.o, self.verb = o, verb
        self.priv = None
        self.lock = None
        self.log_fd = None
        self.subject_ref = None
        self.pending_written = False
        self.push = None               # of the records, after the last one: None, 'begun' or 'done' (its failure is reported then)
        self.last_written = None      # the result of the final, aborted or interrupted record that this run wrote
        self.guard = None      # of merge: called under the lock of the key, after the fetch -> why this run must not go on, or None
        self.judge = None      # of merge: what a push asks after _judge's own rules
        self.other = None      # the commit for whose sake _judge held the records back

    # -- steps 1 to 3 -------------------------------------------------------------------------------------------------------------------

    def configure(self, commit=None, base=None, tree=None):
        """Steps 1 to 3 on the subject COMMIT (default: --commit), whose first parent is the base and the trusted revision; or, given
        BASE and TREE and no commit, on the key (TREE, BASE) with BASE as the trusted revision and no subject (commit, fmt and parents
        None). A subject whose tree holds a gitlink is refused (refuse_gitlinks). Raises Usage, check_record.UsageError or gate_sandbox.Refused
        (exit 2); call close() then."""
        o = self.o
        self.repo = Repo(o['--repo'])
        if commit is None and base is not None:
            self.commit = self.fmt = self.parents = None
            self.tree, self.base = tree, base
        else:
            self.commit = commit or self.repo.commit(o['--commit'])
            self.fmt, self.tree, self.parents = self.repo.subject(self.commit)
            self.base = self.parents[0] if self.parents else None
            refuse_gitlinks(self.repo, self.tree)
            why = self.repo.gr.broken_trust(self.commit)
            if why:
                raise Usage('%s has a .check-record entry and no valid trust set (%s): CI accepts no commit on it. A commit that puts a valid '
                            'set in place is gated with --trust DIR, where DIR holds that set (docs/flow/gate.md)' % (self.commit, why))
        self.ledger_root = os.path.abspath(o.get('--ledger') or default_ledger())
        root = CR.private_root(o.get('--private-root'))
        self.private_root = root = CR.check_private_root(root, [self.ledger_root, self.repo.top, self.repo.common, *self.repo.worktrees])
        self.repo.refuse_path(os.environ.get('PATH'), root)
        self.priv = CR.make_private(root, o['--checks'], o.get('--pin', []))
        # spec 6.1 step 3: the configuration
        self.keyfile = CR.key_path(o.get('--key'), default=default_key())
        self.signer = CR.Signer(self.keyfile)
        self.signer.probe()
        d = CR.trust_dir(o.get('--trust'))
        if d:
            self.trust = CR.Trust.from_dir(d)
        elif self.base is None:
            raise Usage('%s is a root commit: its trust set needs --trust DIR (or CHECK_RECORD_TRUST)' % self.commit)
        else:
            if self.repo.gr.commit(self.base) is None:
                raise Usage('the base %s, which holds the trust set, is not in the repository: %s' % (self.base, FETCH_BASE))
            self.trust = self.repo.gr.trust(self.base)
        self.trust.require_signer(self.signer)
        self.env = o.get('--env') or 'none'
        self.key = CR.check_key(CR.Key(self.tree, self.base, self.priv.digest, self.env))
        self.trust.require_env(self.env)
        self.profiles_dir = os.path.abspath(o.get('--profiles') or default_profiles())
        self.profile, _, self.profile_sha = GS.load_profile(o.get('--sandbox') or 'default', self.profiles_dir)
        self.trust.require_profile(self.profile['id'], self.profile_sha)
        path = next((e['value'] for e in self.profile['env']['set'] if e['name'] == 'PATH'), os.environ.get('PATH'))
        self.repo.refuse_path(path, root, GS.overlay_binds(self.profile), 'take it out of the PATH in env.set of the profile %s' % self.profile['id'])
        self.xdg = os.environ.get('XDG_RUNTIME_DIR') or None
        self.protected = GS.protected_paths(key_file=self.keyfile, ledger=self.ledger_root, profiles_dir=self.profiles_dir,
                                            private_dir=self.priv.dir, repo_worktree=self.repo.top, worktrees=self.repo.worktrees,
                                            common_git_dir=self.repo.common, xdg_runtime_dir=self.xdg, state_dirs=GS.qargi_state_dirs())
        GS.check_bind_paths(self.profile, os.environ.get('HOME'), self.protected, self.xdg or '')
        GS.check_binds_exist(self.profile)
        GS.refuse_root(self.profile)
        GS.check_available(self.profile, self.priv.dir, home=os.environ.get('HOME'), xdg_runtime_dir=self.xdg or '')
        self.remote = o.get('--remote')
        if self.remote is not None:
            GR.check_remote(self.remote)         # a remote name, URL or path; anything else is a usage error (exit 2)
            if d and self.base is not None:
                self._listed_at_base()
        self.host, self.tool = _instance_id(), '%s/%s' % (TOOL, _version())
        self.shell_argv, self.shell = GS.shell(path)
        self.ledger = CR.Ledger(self.ledger_root)
        self.keydir = self.ledger.keydir(self.key)

    def _listed_at_base(self):
        """With --remote and a trust set of the caller's: Usage when the base has a valid set of its own that lacks the signer, the env or the
        profile. CI judges by that one, and a record that it cannot verify blocks the tree on the remote. A base with no valid set is no
        reason to stop a run: CI accepts nothing on it, and this is the way a set is repaired. A merge would run every check to be refused."""
        if self.repo.gr.commit(self.base) is None:       # as in a shallow clone; gr.trust raises the same error for it as for a set that is not valid
            raise Usage('with --remote and a trust set of your own, the base %s has to be in the repository, since CI reads its trust set: %s'
                        % (self.base, FETCH_BASE))
        try:
            at_base = self.repo.gr.trust(self.base)
        except CR.TrustError as e:
            if self.verb == 'merge':
                raise Usage('with --remote, the target %s has to hold a valid trust set (%s), whatever --trust or CHECK_RECORD_TRUST says: CI reads '
                            'that set and would refuse the merge. Repair the set first' % (self.base, e))
            return
        try:
            at_base.require_signer(self.signer)
            at_base.require_env(self.env)
            at_base.require_profile(self.profile['id'], self.profile_sha)
        except CR.TrustError as e:
            raise Usage('with --remote, the trust set of the base %s has to list the signer, the env and the profile too, whatever --trust or '
                        'CHECK_RECORD_TRUST says: CI reads that set, and records that it cannot verify block the tree. %s' % (self.base, e))
        finally:
            at_base.close()

    # -- steps 4 to 15 ------------------------------------------------------------------------------------------------------------------

    def execute(self):
        """-> the status word. Never raises but Terminated."""
        try:
            word = self._execute()
        except Stop as s:
            if s.why:
                say(s.why)
            word = s.word
        except Exception as e:             # a defect of the gate: no record is made up for it; a pending record left counts as a fail
            say('internal error: %s: %s%s' % (e.__class__.__name__, e, '; the pending record stays and counts as a fail once this '
                                              'run is over' if self.pending_written else ''))
            word = 'error'
        self._finish()
        # step 15: the push, after the run's last record (final, interrupted fail or aborted) or for an earlier fail; its outcome never changes the word. A merge
        # pushes its pass itself, since the landing depends on that push.
        if self.remote is not None and self.pushable and not (self.verb == 'merge' and word == 'pass'):
            res = self.push_records()
            if res.status == 'held':
                say(res.detail)
            elif not res.ok:
                say('the records of %s were not pushed to %s (%s); they stand in the ledger' % (self.tree, self.remote, res.status))
        return word

    pushable = False
    have = frozenset()  # the records of the key that this run saw or wrote

    def _append(self, obj):
        rel, data, sha = self.ledger.append(self.key, obj, self.signer, known=self.known)
        self.have.add(rel)
        return data, sha

    def push_records(self):
        self.push = 'begun'
        res = remote_push(self.repo, self.remote, self.ledger, self.tree, judge=self._judge, need=self.have)
        self.push = 'done'
        return res

    def _judge(self, tip, old, joined, new):
        """The judge of push_records. A fail or an unfinished run goes out before anything that can raise is asked. So does the end of a run that is
        open on the ref: until it is there CI accepts nothing under (tree, base, env), so no record beside it can spoil anything. Else the records
        stay when the ref names another commit there by now, unless this is a run on a merge commit that contains it and CI accepts it with them."""
        self.other = None
        if tip is None or shows_fail(new):
            return None
        ref = 'the record ref refs/check-record/2/%s of %s' % (self.tree, self.remote)
        mirror = self.repo.gr.mirror(tip)
        if ends_run(new, mirror, self.base, self.env):
            return None
        others = sorted(set(CR.mirror_subject_commits(mirror, self.base, self.env, ref, skip=True)) - {self.commit})
        if others and self._ci_judges():
            ci = self.repo.gr.ci(self.commit, self.key.digest, self.env, self.base, tip=joined, old_tip=old)[0]
            part = all(self.contains(c) for c in others)
            if not ci.evidence and not (part and ci.accepted and self.verb == 'run'):
                self.other = others[0]
                return '%s: %s names the commit %s by now, and records of %s beside it %s%s' % (
                    held(new), ref, others[0], self.commit, 'would make CI refuse it alone until the merge commit is on the server'
                    if part and self.verb == 'merge' else 'could only make CI refuse both', listed(new))
        return self.judge and self.judge(tip, old, joined, new)

    def contains(self, commit):
        """Is COMMIT in this repository and an ancestor of the subject? CI has it with the subject then."""
        return self.repo.gr.commit(commit) is not None and (
            commit in self.parents or git(self.repo.path, 'merge-base', '--is-ancestor', commit, self.commit)[0] == 0)

    def _ci_judges(self):
        """Does the base hold a valid trust set? Without one CI accepts nothing on it, so no push can spoil anything."""
        if self.base is None:
            return False
        try:
            self.repo.gr.trust(self.base).close()
        except CR.TrustError:
            return False
        return True

    def _look(self, then=None):
        """Before the first record of a run: Stop for a directory of the ledger that cannot be listed or is a link, since `treePrev` could not name a record
        there and no push could take it along. -> what THEN gives, or None."""
        top = os.path.join(self.ledger.base, self.key.tree)
        try:
            if os.path.islink(top):  # the look for the chain's last record does not enter it, so a final record could be refused
                raise OSError(errno.ELOOP, 'a link in the place of a directory of records', top)
            self.ledger.walk(self.key.tree)
            return then and then()
        except OSError as e:
            raise Stop('error', self.key, 'the records of the ledger cannot be looked at: %s. Nothing is run, recorded or pushed. Make the directory readable, '
                                           'or put the directory itself in the place of the link' % e)

    def _other_commit(self):
        """Why a run with --remote must write no record: one of another commit under (tree, base, env) is in the record ref or in the
        ledger, or None. A commit that the subject contains is no reason, as the one of a branch in its merge commit. A record that cannot be read
        is none either: this run neither makes it worse nor can repair it."""
        key = self.key
        ref = 'the record ref refs/check-record/2/%s of %s' % (self.tree, self.remote)
        for where, found in ((ref, CR.mirror_subject_commits(self.fetched.mirror, key.base, key.env, ref, skip=True)),
                             ('the ledger', CR.subject_commits(self.ledger, key.tree, key.base, key.env, skip=True))):
            others = sorted(c for c in set(found) - {self.commit} if not self.contains(c))
            if others:
                return '%s has a record of the commit %s, not of %s, for the same tree, base and env (checks digest %s). CI looks for the commit of ' \
                       'every record, so a record of %s could make it refuse both. Nothing is run, recorded or pushed. Go on with %s, or make a ' \
                       'commit with another tree or on another base. How to check a commit before it lands, and the other ways on, are in ' \
                       'docs/flow/gate.md, "When the source is up to date and was gated itself"%s' \
                       % (where, others[0], self.commit, min(found[others[0]]), self.commit, others[0], '' if self.repo.gr.commit(others[0]) else
                          '. This repository does not have %s: when it is part of %s, fetch it and call again' % (others[0], self.commit))
        return None

    def _execute(self):
        key = self.key
        # step 4: the key directory and the per-key lock
        try:
            self.lock = CR.try_key_lock(self.keydir)
        except (OSError, CR.LedgerError) as e:
            link = CR.dead_link(self.ledger.root, self.keydir)
            if link:
                raise Stop('error', key, 'the ledger cannot be used: %s is a link to nothing. Nothing is run, recorded or pushed. Put the directory itself, '
                                         'with what it holds, in the place of the link' % link)
            raise Stop('error', key, 'cannot make the key directory or its lock: %s' % e)
        if self.lock is None:
            raise Stop('busy', key, 'another run holds the lock of this key')
        # step 5: the record ref, fetched before the verdict; its records are known to every record of this run (spec 9.4)
        self.fetched, self.known = None, []
        if self.remote is not None:
            try:
                self.fetched = remote_fetch(self.repo, self.remote, self.tree)
            except RemoteError as e:
                raise Stop('error', key, 'cannot fetch refs/check-record/2/%s from %s: %s' % (self.tree, self.remote, e))
            self.known = self.fetched.records
            for look, has in ((self.repo.gr.record_merges, 'a commit with more than one parent in its history (%s)'),
                              (self.repo.gr.record_modes, 'an entry in its history with a file mode that git does not write (%s)')):
                try:
                    found = look(self.fetched.tip) if self.fetched.tip else []
                except CR.UsageError:          # a history that is cut is CI's to refuse
                    continue
                if found:
                    say('refs/check-record/2/%s of %s has %s: no pass of this tree is accepted by CI while the ref is there'
                        % (self.tree, self.remote, has % found[0]))
        # step 6: records of version 1
        try:
            why = refuse_old(self.ledger_root, self.tree, self.base, self.env, self.repo, self.fetched)
        except (OSError, CR.UsageError) as e:
            raise Stop('error', key, OLD_UNKNOWN % e)
        if why:
            raise Stop('refused', key, why + '. Nothing is run, recorded, pushed or landed')
        why = self.guard and self.guard()
        if why:
            raise Stop('refused', key, why)
        # step 7: the verdict of the key
        res = CR.verify_key(self.ledger, key, self.trust, objects=self.repo.gr.subject, checks=self.priv, lock='free')
        self.have = {os.path.join(CR.key_relpath(key), r.name) for r in res.records}
        if res.verdict == 'pass':
            raise Stop('pass', key)
        if res.verdict == 'invalid':
            raise Stop('invalid', key, 'the key directory %s holds a record that is not valid: %s' % (self.keydir, '; '.join(
                line for line in res.lines() if not line.startswith('ok '))[:2000]))
        if res.verdict == 'fail':
            if any(r.valid and r.result == 'fail' for r in res.records):
                # the push of the run that wrote it can have failed, and no later run of the key writes a record
                self.pushable = self.fetched is not None and any(r.sha not in self.fetched.mirror.records for r in res.records)
                raise Stop('fail', key, 'this key has a fail record: a fail is final; a change to the tree (or another base) is needed')
            return self._interrupted(res.last)
        if res.verdict != 'none':
            raise Stop('error', key, 'unexpected verdict %s' % res.verdict)
        why = self._look(self._other_commit if self.remote is not None and self.guard is None else None)
        if why:
            raise Stop('refused', key, why)
        last = max(res.records, key=lambda r: r.seq) if res.records else None
        seq, prev = (0, None) if last is None else (last.seq + 1, last.sha)
        self.before = {r.name for r in res.records}
        # step 8: the run's subject ref in the real repository
        self.run_id = CR.new_run_id()
        ref = SUBJECT_PREFIX + self.run_id
        try:
            with SIGNALS.held():
                self.repo.create_ref(ref, self.commit)
                self.subject_ref = ref
        except OSError as e:
            raise Stop('error', key, str(e))
        # step 9: the pending record
        steps = self.priv.checks.steps
        runner = CR.runner_object(self.host, self.profile['id'], self.profile_sha, self.shell, self.signer.principal, self.tool)
        pending = CR.pending_record(seq, prev, self.run_id, key, CR.subject_object(self.commit, self.parents, self.fmt),
                                    self.priv.checks_object(), steps, runner, CR.stamp())
        try:
            with SIGNALS.held():
                data, sha = self._append(pending)
                self.pending_written = True
                self.pushable = True
        except CR.LockTimeout as e:
            raise Stop('error', key, 'the pending record cannot be written: %s' % e)
        except CR.LedgerError as e:
            raise Stop('invalid', key, 'the ledger refuses the pending record: %s' % e)
        except Exception as e:
            raise Stop('error', key, 'the pending record cannot be written or signed: %s' % e)
        self.pending, self.pending_sha = CR.read_record(data).obj, sha
        self.pending_name = '%04d.pending.json' % seq
        # step 10: the log, the private clone, its clean check and the first snapshot. No step has run: any error here (an OSError,
        # a Refused or ValueError of the view, a defect) is an aborted run, which is no verdict, never a pending record left to count
        # as a fail (spec 6.9). A signal (Terminated) is not an error: it leaves the pending record, as everywhere else.
        try:
            self.log_path = self.ledger.log_path(key, seq)
            try:
                self.log_fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            except OSError as e:
                return self._aborted('the log %s cannot be opened: %s' % (self.log_path, e.strerror or e))
            self._make_clone()
        except OSError as e:
            return self._aborted(str(e))
        except Exception as e:
            return self._aborted('%s: %s' % (e.__class__.__name__, e))
        # step 11: the steps
        return self._steps()

    def _note(self, text):
        if self.log_fd is not None:
            try:
                os.write(self.log_fd, ('gate: %s\n' % text).encode('ascii', 'replace'))
            except OSError:   # the log takes no more: a full disk
                try:
                    say(text.encode('ascii', 'replace').decode())
                except OSError:   # standard error takes no more either; the run still has its result to record
                    pass

    def _make_clone(self):
        d = self.priv.dir
        self.clone = os.path.join(d, 'clone')
        self.home, self.tmp = os.path.join(d, 'home'), os.path.join(d, 'tmp')
        private_clone(self.repo.source, self.clone, self.commit)
        self.declared = self.priv.checks.ignored
        c = clean_check(self.clone, self.commit, self.tree, self.declared)
        if c.reason or c.count:
            raise OSError('the fresh private clone is not clean (%s): the checkout did not give the subject\'s tree'
                          % (c.reason or 'it holds ignored files'))
        self.snap0 = snapshot(self.clone)
        for p in (self.home, self.tmp):
            os.mkdir(p, 0o700)
        self.view = GS.View(self.clone, self.home, self.tmp, self.priv.pins_dir, objects=GS.object_dirs(self.repo.objects),
                            protected=self.protected, overlays=GS.prepare_overlays(self.profile, d),
                            home=os.environ.get('HOME'), xdg_runtime_dir=self.xdg)

    def _steps(self):
        key = self.key
        entries, listing = [], []
        failed, reason = None, None
        names = [n for n, _ in self.priv.checks.steps]
        for name, command in self.priv.checks.steps:
            gate_vars = {'GATE_COMMIT': self.commit, 'GATE_TREE': self.tree, 'GATE_BASE': self.base or 'root',
                         'GATE_FROM': self.parents[1] if len(self.parents) > 1 else '', 'GATE_PINS': self.priv.pins_dir,
                         'GATE_ENV': self.env, 'GATE_STEP': name}
            t0 = time.monotonic()
            reasons = set()
            code = None
            try:
                env = GS.step_env(self.profile, os.environ, self.home, self.tmp, gate_vars)
                res = GS.run_step(self.profile, self.view, self.shell_argv + [command], env, self.log_fd)
            except (OSError, ValueError) as e:
                res = {'reason': 'no-containment', 'exit': None, 'left': False, 'detail': 'the step cannot be started: %s' % e}
            secs = int(round(time.monotonic() - t0))
            if res.get('detail'):
                self._note('step %s: %s' % (name, res['detail']))
            if res['reason'] == 'no-containment':
                reasons.add('no-containment')
            else:
                code = res['exit']
                if res['reason']:
                    reasons.add(res['reason'])
                # the containment check was run_step's; now the clean check and the snapshot, after every executed step
                try:
                    c = clean_check(self.clone, self.commit, self.tree, self.declared)
                    listing = c.listing
                    if c.reason:
                        reasons.add(c.reason)
                except (OSError, ValueError, UnicodeError) as e:
                    self._note('step %s: the clean check could not be completed: %s' % (name, e))
                    listing = []
                    reasons.add('error')
                try:
                    if snapshot(self.clone) != self.snap0:
                        reasons.add('repo-changed')
                except (OSError, ValueError, UnicodeError) as e:
                    self._note('step %s: the snapshot could not be taken: %s' % (name, e))
                    try:
                        if _snap_files(os.path.join(self.clone, '.git')) != [x for x in self.snap0 if not x.startswith('ref ')]:
                            reasons.add('repo-changed')
                    except (OSError, ValueError, UnicodeError):
                        pass
                    reasons.add('error')
            reason = next((r for r in CR.STEP_REASONS if r in reasons), None)
            if reason is None:
                entries.append(CR.step_entry(name, command, 'pass', 0, secs, None))
                continue
            entries.append(CR.step_entry(name, command, 'fail', code if reason != 'no-containment' else None,
                                         secs, reason))
            failed = name
            break
        entries += [CR.step_entry(n, c) for n, c in self.priv.checks.steps[len(entries):]]
        assert [e['name'] for e in entries] == names
        return self._final('fail' if failed else 'pass', entries, listing, failed, reason)

    def _log_field(self):
        if self.log_fd is not None:
            try:
                os.fsync(self.log_fd)
            except OSError:
                pass
            os.close(self.log_fd)
            self.log_fd = None
        try:
            with open(self.log_path, 'rb') as f:
                data = f.read()
        except OSError:
            return None
        return {'sha256': CR.sha256(data), 'bytes': len(data)}

    def _appeared(self):
        """Step 12: the record names of the key directory other than the ones read at step 7 and this run's pending record."""
        try:
            now = {n for n in os.listdir(self.keydir) if CR.REC_NAME_RE.fullmatch(n)}
        except OSError:
            return {'(the key directory cannot be read)'}
        return now - self.before - {self.pending_name}

    def _final(self, result, entries, listing, failed, reason):
        key = self.key
        if result == 'fail':
            try:
                say('step %s failed (%s)' % (failed, reason))  # now: a ledger that takes no record would leave no word of it
            except OSError:   # the record comes first
                pass
        log = self._log_field()
        other = self._appeared()
        if other:
            say('a record appeared in the key directory during the run (%s): no final record of this run is written%s'
                % (', '.join(sorted(other)), '' if result == 'pass' else ' but its fail, where its seq is free'))
            if result == 'pass':
                return self._verdict_now()
            nxt = self.pending['seq'] + 1
            if any(os.path.lexists(os.path.join(self.keydir, '%04d.%s.json' % (nxt, r))) for r in CR.RESULTS):
                return self._verdict_now()
        obj = CR.final_record(self.pending, self.pending_sha, result, entries, CR.stamp(), log, ignored=listing, failed_step=failed,
                              reason=reason)
        try:
            with SIGNALS.held():
                self._append(obj)
                self.last_written = result
        except CR.LedgerError as e:
            raise Stop('invalid', key, 'the ledger refuses the %s record: %s (the pending record stays and counts as a fail)' % (result, e))
        except Exception as e:
            raise Stop('error', key, 'the %s record cannot be written or signed: %s (the pending record stays and counts as a fail once '
                                     'this run is over)' % (result, e))
        if other:
            return self._verdict_now()
        if result == 'fail':
            say('a fail is final; a change to the tree (or another base) is needed')
        return result

    def _verdict_now(self):
        res = CR.verify_key(self.ledger, self.key, self.trust, objects=self.repo.gr.subject, checks=self.priv, lock='free')
        word = res.verdict
        if word in ('pass', 'none', 'busy'):     # cannot be pass: this run's pending record is unfinished (spec 6.1 step 12)
            word = 'fail'
        return word

    def _aborted(self, why):
        """Spec 6.9: an infrastructure error after the pending record and before the first step: an aborted record, then `error`."""
        self._note(why)
        say('infrastructure error before the first step: %s' % why)
        log = self._log_field() if self.log_fd is not None else None
        obj = CR.aborted_record(self.pending, self.pending_sha, CR.stamp(), log)
        try:
            with SIGNALS.held():
                self._append(obj)
                self.last_written = 'aborted'
        except Exception as e:
            say('the aborted record cannot be written: %s (the pending record stays and counts as a fail once this run is over)' % e)
        return 'error'

    def _interrupted(self, pending_rec):
        """Spec 6.8: the dead pending record of an earlier run gets its interrupted fail; the run then exits 1 with fail."""
        if pending_rec.obj['runner']['signer'] != self.signer.principal:
            raise Stop('fail', self.key, 'the key holds a dead pending record of %s: it counts as a fail; its interrupted fail is that '
                                         'signer\'s to write' % pending_rec.obj['runner']['signer'])
        self._look()  # a fail that the push cannot take along would be final and stay off the remote
        obj = CR.interrupted_record(pending_rec.obj, pending_rec.sha, CR.stamp(), host=self.host, tool=self.tool)
        try:
            with SIGNALS.held():
                self._append(obj)
                self.last_written = 'fail'
                self.pushable = True
        except CR.LedgerError as e:
            raise Stop('invalid', self.key, 'the ledger refuses the interrupted fail: %s' % e)
        except Exception as e:
            raise Stop('fail', self.key, 'the dead pending record counts as a fail; its interrupted fail cannot be written: %s' % e)
        say('the key held the pending record of a run that died (run %s): its interrupted fail is written; a fail is final'
            % pending_rec.obj['run_id'])
        return 'fail'

    # -- step 14 and the end of a run ----------------------------------------------------------------------------------------------------

    def _finish(self):
        """Step 14: the run's subject ref deleted (compare-and-swap), the private directory removed, the lock released."""
        if self.log_fd is not None:
            try:
                os.close(self.log_fd)
            except OSError:
                pass
            self.log_fd = None
        if self.subject_ref:
            with SIGNALS.held():
                why = self.repo.delete_ref(self.subject_ref, self.commit)
            if why:
                say('the subject ref %s was not deleted: %s' % (self.subject_ref, why))
            self.subject_ref = None
        self.close()

    def close(self):
        if self.priv is not None:
            GS.remove_tree(self.priv.dir)
            CR.remove_private(self.priv.dir)
            self.priv = None
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None

    def abandon(self):
        """After Terminated: every step process killed, the private directory removed; a pending record that is the last of the run stays (a
        later run writes its interrupted fail) and so does the subject ref that keeps its subject (gc-subjects removes it then). Any other
        subject ref is deleted."""
        kill_children()
        if self.subject_ref and (self.last_written or not self.pending_written):
            self.repo.delete_ref(self.subject_ref, self.commit)
        if self.log_fd is not None:
            try:
                os.close(self.log_fd)
            except OSError:
                pass
            self.log_fd = None
        self.close()


# ---- the verbs -----------------------------------------------------------------------------------------------------------------------

def parse(argv):
    """-> (verb, {option: value, --pin: [values]}, the words after --). Usage on any error."""
    if not argv:
        raise Usage('no verb')
    verb, rest = argv[0], argv[1:]
    if verb not in OPTS:
        raise Usage('unknown verb %r' % verb)
    o, tail, i = {}, [], 0
    while i < len(rest):
        a = rest[i]
        if a == '--':
            if verb != 'merge':
                raise Usage('%s takes no command after --' % verb)
            tail = rest[i + 1:]
            break
        if a not in OPTS[verb]:
            raise Usage('unknown option %r for %s' % (a, verb) if a.startswith('-') else 'unexpected argument %r' % a)
        if i + 1 >= len(rest) or rest[i + 1] == '--' or rest[i + 1].startswith('--'):
            raise Usage('%s needs a value' % a)
        v = rest[i + 1]
        if a in REPEATABLE:
            o.setdefault(a, []).append(v)
        elif a in o:
            raise Usage('%s is given twice' % a)
        else:
            o[a] = v
        i += 2
    for r in REQUIRED[verb]:
        if r not in o:
            raise Usage('%s needs %s' % (verb, r))
    if verb == 'merge':
        if '{expect-tree}' in tail:
            raise Usage('{expect-tree} is gone: the merger builds no merge any more, it moves the target from {expect-base} to {expect-commit}, the tested commit')
        for want in ('{expect-commit}', '{expect-base}'):
            if want not in tail:
                raise Usage('the merger command after -- must hold the argument %s' % want)
    return verb, o, tail


def name_others(repo, ledger, key, commit):
    """After a pass: a line for each other commit that a record of the same tree, base and env names. The word stays."""
    try:
        others = sorted(set(CR.subject_commits(ledger, key.tree, key.base, key.env)) - {commit})
    except (OSError, ValueError) as e:
        return say('the commits that the records of this tree name cannot be read: %s' % e)
    for c in others:
        if repo.gr.commit(c) is not None and git(repo.path, 'merge-base', '--is-ancestor', c, commit)[0] == 0:
            say('a record of this tree, base and env names the commit %s, which is part of %s: CI has to have both, so its clone must not be cut above %s'
                % (c, commit, c))
            continue
        say('a record of this tree, base and env names the commit %s, not %s: CI accepts neither of them unless it finds %s' % (c, commit, c))


def unpushed(g):
    """What a run that a signal stopped says of the push of its last record, with --remote."""
    if g.remote is None or g.push == 'done':
        return ''
    return '. The records of this tree %s to %s: %s' % (
        'may not have been pushed' if g.push else 'were not pushed', g.remote, 'the same call again pushes them' if g.last_written != 'pass' else
        'the next run --remote that writes a record of this tree pushes them, for example a passing one with another checks file')


def verb_run(o):
    SIGNALS.install()
    g, printed = Gate(o), False
    try:
        try:
            g.configure()
        except (Usage, CR.UsageError, GS.Refused):
            g.close()
            raise
        word = g.execute()
        if word == 'pass':
            name_others(g.repo, g.ledger, g.key, g.commit)
        with SIGNALS.held():
            status(word, g.key)
            printed = True
    except Terminated as t:
        g.abandon()
        say('stopped by signal %d: %s' % (t.signum, 'the status line was printed before, and it holds' if printed
                                          else 'the %s record is written, and a later run of the key goes by it%s' % (g.last_written, unpushed(g)) if g.last_written
                                          else 'the pending record stays, and a later run of the key writes its interrupted fail' if g.pending_written
                                          else 'nothing new was recorded, and the fail of this key stands%s' % unpushed(g) if g.pushable
                                          else 'nothing was recorded'))
        return 128 + t.signum
    return 0 if word == 'pass' else 1


def verb_check(o):
    repo = Repo(o['--repo'])
    commit = repo.commit(o['--commit'])
    _, tree, parents = repo.subject(commit)
    base = parents[0] if parents else None
    ledger_root = os.path.abspath(o.get('--ledger') or default_ledger())
    root = CR.check_private_root(CR.private_root(o.get('--private-root')), [ledger_root, repo.top, repo.common, *repo.worktrees])
    repo.refuse_path(os.environ.get('PATH'), root)
    priv = CR.make_private(root, o['--checks'], o.get('--pin', []))
    try:
        d = CR.trust_dir(o.get('--trust'))
        if d:
            trust = CR.Trust.from_dir(d)
        elif base is None:
            raise Usage('%s is a root commit: its trust set needs --trust DIR (or CHECK_RECORD_TRUST)' % commit)
        else:
            trust = repo.gr.trust(base)
        env = o.get('--env') or 'none'
        key = CR.check_key(CR.Key(tree, base, priv.digest, env))
        trust.require_env(env)
        try:
            word, why = 'refused', refuse_old(ledger_root, tree, base, env)
        except OSError as e:
            word, why = 'error', OLD_UNKNOWN % e
        if why:
            say(why)
            status(word, key)
            return 1
        try:
            res = CR.verify_key(CR.Ledger(ledger_root), key, trust, objects=repo.gr.subject, checks=priv)
        except OSError as e:
            say('the records of the key cannot be read: %s' % e)
            status('error', key)
            return 1
    finally:
        CR.remove_private(priv.dir)
    if res.verdict == 'invalid':
        for line in res.lines():
            if not line.startswith('ok ') and not line.startswith('verdict '):
                say(line)
    if res.verdict == 'pass':
        name_others(repo, CR.Ledger(ledger_root), key, commit)
    status(res.verdict, key)
    return 0 if res.verdict == 'pass' else 1


def verb_gc(o):
    repo = Repo(o['--repo'])
    ledger_root = os.path.abspath(o.get('--ledger') or default_ledger())
    rc, out, err = git(repo.path, 'for-each-ref', '--format=%(refname)%00%(objectname)%00%(objecttype)', SUBJECT_PREFIX)
    if rc != 0:
        raise Usage('cannot list the subject refs of %s: %s' % (repo.path, err))
    removed = kept = 0
    failed = False
    for line in out.decode('utf-8', 'surrogateescape').splitlines():
        if not line:
            continue
        ref, oid, typ = (line.split('\0') + ['', ''])[:3]
        run_id = ref[len(SUBJECT_PREFIX):]
        if not CR.RUN_ID_RE.fullmatch(run_id) or typ != 'commit':
            kept += 1
            print('kept %s: %s' % (ref, 'its name is not a run id' if typ == 'commit' else 'it does not point at a commit'))
            continue
        tree = repo.subject(oid)[1]
        ending = CR.ending_record(ledger_root, tree, run_id, oid)
        if ending is None:
            kept += 1
            print('kept %s: the run has no ending record' % ref)
            continue
        why = repo.delete_ref(ref, oid)
        if why is None:
            removed += 1
            print('removed %s (ending record %s)' % (ref, ending))
        elif repo.ref(ref) != oid:
            kept += 1
            print('kept %s: it moved' % ref)
        else:
            failed = True
            kept += 1
            say('cannot delete %s: %s' % (ref, why))
    print('check-record/2 gc-subjects removed=%d kept=%d' % (removed, kept))
    return 1 if failed else 0


def verb_key(o):
    path = CR.key_path(o.get('--key'), default=default_key())
    signer = CR.Signer(path)
    print('key %s' % signer.keyfile)
    print('principal %s' % signer.principal)
    print(signer.signers_line())
    return 0


def verb_merge(o, merger):
    import gate_merge
    SIGNALS.install()
    return gate_merge.merge(sys.modules[__name__], o, merger)


def main(argv):
    try:
        verb, o, tail = parse(list(argv))
        CR.predicate_type()  # without it no record is readable, and every ledger would look broken
        fault = GS.path_fault(os.environ.get('PATH'))        # before the first git or ssh-keygen, which are looked up there too
        if fault:
            raise PathRefused(fault, CALLER_PATH)
        if verb == 'run':
            return verb_run(o)
        if verb == 'check':
            return verb_check(o)
        if verb == 'gc-subjects':
            return verb_gc(o)
        if verb == 'key':
            return verb_key(o)
        return verb_merge(o, tail)
    except Terminated as t:            # outside the part of a verb that cleans up: nothing is made yet, or everything is done
        return 128 + t.signum
    except (Usage, CR.UsageError, GS.Refused) as e:
        say(str(e))
        if not isinstance(e, PathRefused):
            sys.stderr.write(USAGE + '\n')
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
