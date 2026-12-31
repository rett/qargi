#!/usr/bin/env python3
"""check-record/1, the library of the exact-tree gate: the checks file (spec section 4), the private copies and the checks digest (5),
canonical JSON (7), the record and its consistency rules (8), the ledger and its chain (9.1, 9.2), the tree chain (9.4), the trust set
(10.3), verification and the verdict of a key (11.1, 11.2), the any-digest refusal (11.3), the mirror verdict and CI acceptance (11.4),
the ledger audit (11.5) and the ending record that gc-subjects looks for (13.1).

The text of the spec is not published: docs/flow/gate.md, the conformance suite and its ERRATA.md describe the rules. Where it leaves a choice to the verifier, this library reads
it as the reference verifier (tests/conformance/check-record/verify-record.py) does: a record must also agree with its own definitions
(its digest is the spec 5 digest of its checks, key.base is the subject's first parent, runner.shell is one of the two strings of 4.3,
each step's fields match its result, a pass lists no ignored entry outside the declared paths); a mirror path outside the layout of 9.3
rejects CI; a record whose signer differs from its mirror principal directory is invalid; CI
always checks the subject commits as present. It is never more lenient than that verifier.

Signing goes through marshal_sign.sign and marshal_sign.verify under the namespace check-record/1 (marshal_sign.CHECK_RECORD_NS, whose
payload cap is 1 MiB); canonical JSON is marshal_sign.canonical_json. Standard library, plus git (GitRepo reads objects and trees, it
never writes a ref) and the OpenSSH key tool (through marshal_sign). No command line, no step is run and no ref is written here: the gate
(run, check, merge, gc-subjects) and the record refs build on this module.

Errors
  UsageError                  the spec's exit 2: the call or its configuration is invalid, nothing is written
  TrustError(UsageError)      a trust set file that is missing or invalid, or an id or key it does not list
  LedgerError                 the ledger refuses an append (HEAD names no record, a record name is taken): `invalid`, exit 1
  LockTimeout(LedgerError)    the append lock was not taken within its bound (60 s at most)
  marshal_sign.SignError      a record could not be signed (raised by Signer.sign and Ledger.append)

The checks file and the digest (spec 4, 5)
  parse_checks(data) -> Checks(steps=[(name, command)], ignored=[path])
                              every refusal of 4.1 and 4.2 that the bytes decide is a UsageError
  read_checks_file(path) -> bytes            missing, unreadable, not a regular file after symlinks, empty or over 65536 bytes: UsageError;
                                             a FIFO is refused without being opened for a blocking read
  private_root(arg, environ) -> path         --private-root, else CHECK_RECORD_TMP, else TMPDIR, else /tmp
  check_private_root(root, forbidden)        UsageError unless root is an existing directory that is not, and is not inside, any of the
                                             forbidden directories (the ledger, the working tree, the common git directory)
  make_private(root, checks_path, pin_paths) -> Private
                                             spec 5 steps 1 to 5: a new directory of mode 0700 in root, the checks copy, the pins copied to
                                             pins/NAME and made read-only; the copies are then read, validated and hashed, never the originals.
                                             .dir .checks_path .pins_dir .data .checks .file_sha256 .pins [(name, sha256)] .digest;
                                             .checks_object() is the record's `checks`. On a refusal the directory is removed again.
  remove_private(path)                       removes a private directory, read-only parts included
  checks_digest(file_sha256, pins) -> hex64  and digest_bytes(...) -> the canonical bytes it is the sha256 of
  covered(entry, declared) -> bool           spec 6.5 item 4

Canonical JSON (spec 7)
  canonical(obj) -> bytes                    marshal_sign.canonical_json
  strict_load(data) -> obj                   ASCII, no repeated key, integers only (ValueError)
  is_canonical(data) -> bool

Records (spec 8)
  Key(tree, base, digest, env)               base is None for a root commit; check_key(key) refuses a malformed one (UsageError);
                                             key_relpath(key) is <tree>/<base or root>/<digest>/<env>
  subject_object(commit, parents, object_format), runner_object(host, sandbox_id, sandbox_sha256, shell, signer, tool),
  step_entry(name, command, result='not-run', exit=None, seconds=None, reason=None)
  pending_record(seq, prev, run_id, key, subject, checks, steps, runner, started)
                                             steps are [(name, command)] (every one not-run); prev is None for seq 0, else the sha256 of
                                             the aborted record it follows
  final_record(pending, pending_sha, result, steps, ended, log, ignored=(), failed_step=None, reason=None)
                                             a pass or a fail chained to `pending`; steps are step_entry dicts in file order
  aborted_record(pending, pending_sha, ended, log=None)
  interrupted_record(pending, pending_sha, ended, host=None, tool=None)   the fail a later run writes for a dead pending record
                                             Each builder leaves ledger_seq, ledger_prev and tree_prev for Ledger.append to fill in.
  record_problems(obj, sha=None) -> [why]    the fields, types and rules of one record (section 8, and the self-consistency above)
  stamp(t=None) -> YYYY-MM-DDTHH:MM:SSZ, new_run_id() -> 32 hex, SHELLS, NONE_SHA, DEFAULT_SHA, NONE_PROFILE, DEFAULT_PROFILE,
  profile_sha256(obj)

The key and the signers (spec 10.1, 10.3)
  key_path(arg, environ, default=None)       --key, else CHECK_RECORD_KEY, else default; UsageError when none
  Signer(keyfile)                            the key checked (a regular file, not a symlink, no group or other bits, KEY.pub an
                                             ssh-ed25519 key whose comment is the principal) -> .principal .pubkey .sign(data) .probe()
  trust_dir(arg, environ) -> path or None    --trust, else CHECK_RECORD_TRUST
  Trust(files) / Trust.from_dir(d) / GitRepo.trust(rev)
                                             the three files of the trust set parsed (TrustError when one is missing or invalid);
                                             .envs .profiles {(id, sha256)} .signer_lines; require_env(env), require_profile(id, sha256),
                                             require_signer(signer) raise TrustError; verify_sig(principal, sig, data) -> None or why.
                                             Use it as a context manager, or call close(): it keeps the signers file in a private directory.

The ledger (spec 9.1, 9.2, 9.4)
  Ledger(root)                               root holds check-record-1/; .base .keydir(key) .log_path(key, seq) .head()
  Ledger.walk(tree=None) -> [LedgerFile(tree, base, digest, env, name, path)]
                                             the record files named NNNN.RESULT.json in the key directories of the layout (of one tree when
                                             given), in path order; only real directories named as the layout names them are entered, and
                                             nothing is read (the record refs build their mirror on it)
  Ledger.append(key, obj, signer, known=(), lock_timeout=60) -> (relpath, data, sha256)
                                             under the append lock (bounded wait): reads HEAD (with the one repair of 9.2), fills in
                                             ledger_seq, ledger_prev and tree_prev (the latest tip of the local records of the tree and of
                                             `known`, the record bytes of the last fetched mirror), checks the record and its chain, signs it,
                                             writes the .sig and then the .json (temporary name starting with '.', fsync, rename; a record is
                                             never overwritten), then replaces HEAD. The caller holds the per-key lock.
  try_key_lock(keydir) -> fd or None         the per-key lock of 6.7 (created; None when it is held: busy); release with os.close
  lock_held(keydir) -> bool                  tested without waiting and without creating the lock file
  tree_tips(records), latest_known(tree, records) -> sha256 or None     spec 9.4 over record bytes

Verification (spec 11)
  Ctx(trust, key, objects=None, require_objects=False, checks=None, lock='free', principal=None, keydir=None, late=None)
                                             objects(commit) -> None or (object_format, tree, parents) (GitRepo.subject); checks is a
                                             Private or (file_sha256, pins, steps, ignored_paths) for item 10; lock is 'held' or 'free'
  verify_keydir(entries, ctx) -> KeyResult   items 1 to 10 for every record, the chain, then the verdict of 11.2 in table order;
                                             .records [Rec(name, seq, result, valid, problems, obj, sha, data)] .unexpected .repeated .verdict
                                             .last .well_formed() .pending_of(rec)
  disk_entries(keydir) -> {name: Entry}      and mirror entries through Mirror
  verify_key(ledger, key, trust, objects=None, require_objects=False, checks=None, lock=None) -> KeyResult
                                             the verdict `check` reports; an env the trust set does not list is a TrustError (exit 2)
  any_digest(ledger, tree, base, env, trust, objects=None, lock=None) -> (word, digest) or (None, None)
                                             spec 11.3 over every checks digest of (tree, base, env): fail, else invalid, else busy
  audit(ledger_root) -> (broken [why], records)                       spec 11.5
  Mirror(files)                              files {path: bytes, or None for an entry that is not a regular blob}; .keys .records .stray
  first_root(history, load=None) -> sha256 or None                    history: the record files {path: token} of each commit of the
                                             record ref's first-parent history, oldest first; load(token) -> bytes (default: token is bytes)
  late_check(mirror, first) -> fn(sha) -> why or None
  mirror_key_verdict(mirror, tree, (base, digest, env), trust, objects, late=None, checks=None) -> (word, {principal: KeyResult})
  ci_accept(tree, parents, target, trust, digest, env, mirror, first, objects, *, broken, merges, checks=None) -> CiResult
                                             spec 11.4 items 1 to 8; trust is a Trust or the TrustError of the trusted revision; mirror is
                                             None when there is no record ref; the subject commits must be present
  ending_record(ledger_root, tree, run_id, commit) -> relpath or None  spec 13.1 step 2
  status_line(word, key=None) -> the last line of a verb (spec 13)

Git (read only)
  GitRepo(path)                              every call with -c core.hooksPath=/dev/null, no GIT_* variable of the caller (spec 6.2)
                                             and --no-replace-objects (the objects as stored: no replace ref is followed);
                                             .object_format() .commit(rev) .subject(commit) .trust(rev) .tree_files(rev)
                                             .first_root(rev) .mirror(rev) .ci(commit, digest, env, target, ref=None, checks=None)
                                             .graft_file() (a graft file that is not empty, which ci refuses)
                                             .gitlinks(rev) (the submodule entries of a tree, which the gate refuses)"""
import base64, binascii, collections, datetime, errno, fcntl, hashlib, json, os, re, secrets, shutil, stat, subprocess, sys, tempfile, time  # noqa: E401

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import marshal_sign as MS  # noqa: E402

SCHEMA = 'check-record/1'
NS = MS.CHECK_RECORD_NS
MAX_CHECKS = 65536
MAX_RECORD = 1048576
MAX_SIG = 2048
MAX_LOCK_WAIT = 60
TRUST_FILES = ('allowed_signers', 'sandbox_profiles', 'envs')
TRUST_NEEDS = {'allowed_signers': 'signer', 'sandbox_profiles': 'profile other than none', 'envs': 'env'}
PRIVATE_PREFIX = 'check-record.'
RESULTS = ('pending', 'pass', 'fail', 'aborted')
STEP_REASONS = ('no-containment', 'exit', 'left-processes', 'worktree-changed', 'ignored-outside', 'ignored-special', 'repo-changed',
                'error')
RECORD_REASONS = STEP_REASONS + ('interrupted', 'infrastructure')
SHELLS = ('bash -e -o pipefail -c', 'sh -e -c')
WORDS = ('pass', 'fail', 'busy', 'none', 'invalid', 'refused', 'error', 'merged', 'mismatch')
FIELDS = frozenset(('schema', 'seq', 'prev', 'ledger_seq', 'ledger_prev', 'tree_prev', 'run_id', 'result', 'key', 'subject', 'checks',
                    'steps', 'failed_step', 'reason', 'ignored', 'runner', 'started', 'ended', 'log'))
STEP_FIELDS = frozenset(('name', 'command', 'result', 'exit', 'seconds', 'reason'))

NONE_PROFILE = {'binds': [], 'env': {'pass': [], 'set': []}, 'id': 'none', 'network': 'host', 'schema': 'check-record-sandbox/1',
                'unshare': []}
DEFAULT_PROFILE = {'binds': [], 'env': {'pass': [], 'set': []}, 'id': 'default', 'network': 'loopback',
                   'schema': 'check-record-sandbox/1', 'unshare': ['ipc', 'net', 'pid']}
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
DEFAULT_SHA = 'aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac'

HEX64_RE = re.compile(r'[0-9a-f]{64}')
OID_RE = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
RUN_ID_RE = re.compile(r'[0-9a-f]{32}')
ENV_RE = re.compile(r'(?!\.\.?\Z)[A-Za-z0-9._-]{1,64}')   # not `.` or `..`: an env id is a directory name
PROFILE_ID_RE = re.compile(r'[A-Za-z0-9._-]{1,64}')
PIN_NAME_RE = re.compile(r'[A-Za-z0-9._-]{1,128}')
STEP_NAME_RE = re.compile(r'[A-Za-z0-9._-]{1,64}')
COMMAND_RE = re.compile(r'[\x21-\x7e][\x20-\x7e]*')
IGNORED_PATH_RE = re.compile(r'[\x21-\x7e]+')
PRINCIPAL_RE = MS.PRINCIPAL_RE
TOOL_RE = re.compile(r'[\x21-\x2e\x30-\x7e]+/[\x21-\x7e]+')
HOST_RE = re.compile(r'[\x21-\x7e]+')
STAMP_RE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
IGNORED_ENTRY_RE = re.compile(r'[\x20-\x7e]+')
REC_NAME_RE = re.compile(r'([0-9]{4})\.(pending|pass|fail|aborted)\.json')
SIG_NAME_RE = re.compile(r'[0-9]{4}\.(?:pending|pass|fail|aborted)\.json\.sig')
SIG_ARMOR_RE = re.compile(rb'-----BEGIN SSH SIGNATURE-----\n(?:[A-Za-z0-9+/=]+\n)+-----END SSH SIGNATURE-----\n?')
HEAD_RE = re.compile(r'(0|[1-9][0-9]*) ([0-9a-f]{64}) (\S+)\n')
SIGNER_LINE_RE = re.compile(r'(\S+) namespaces="check-record/1" ssh-ed25519 ([A-Za-z0-9+/=]+)')
PROFILE_LINE_RE = re.compile(r'(\S+) (\S+)')
ED25519_PREFIX = b'\0\0\0\x0bssh-ed25519\0\0\0\x20'


class UsageError(Exception):
    """The spec's exit 2: the call or its configuration is invalid; nothing is written."""


class TrustError(UsageError):
    """A trust set file that is missing or invalid, or an id or a key the trust set does not list."""


class LedgerError(Exception):
    """The ledger refuses an append: HEAD is broken, or the record's name is taken."""


class LockTimeout(LedgerError):
    """The append lock was not taken within its bound."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _is_int(v):
    return type(v) is int


def _is_str(v):
    return type(v) is str


def _match(rx, v):
    return _is_str(v) and rx.fullmatch(v) is not None


def is_hex64(v):
    return _match(HEX64_RE, v)


def is_oid(v, width=None):
    return _match(OID_RE, v) and (width is None or len(v) == width)


# ---- canonical JSON (spec 7) ---------------------------------------------------------------------------------------------------------

canonical = MS.canonical_json


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError('the key %r is repeated' % k)
        out[k] = v
    return out


def _no_float(s):
    raise ValueError('%s is not an integer' % s)


def strict_load(data):
    """The parse of a file that should be canonical JSON: ASCII only, no repeated key, integers only. ValueError otherwise."""
    try:
        text = bytes(data).decode('ascii')
    except UnicodeDecodeError:
        raise ValueError('a byte outside ASCII')
    return json.loads(text, object_pairs_hook=_no_dups, parse_float=_no_float, parse_constant=_no_float)


def is_canonical(data):
    """Are `data` the canonical JSON of their own parse?"""
    try:
        return canonical(strict_load(data)) == bytes(data)
    except (ValueError, RecursionError):
        return False


def profile_sha256(obj):
    """The sha256 of a sandbox profile's canonical bytes (spec 6.4): the value runner.sandbox and the trusted allowlist carry."""
    return sha256(canonical(obj))


def stamp(t=None):
    """A UTC time as the records write it: YYYY-MM-DDTHH:MM:SSZ."""
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() if t is None else t))


def _stamp_ok(v):
    if not _match(STAMP_RE, v):
        return False
    try:
        datetime.datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ')
    except ValueError:
        return False
    return True


def new_run_id():
    """32 lowercase hex characters drawn at random (spec 6.2)."""
    return secrets.token_hex(16)


# ---- the checks file (spec 4) --------------------------------------------------------------------------------------------------------

Checks = collections.namedtuple('Checks', 'steps ignored')


def ignored_path_ok(p):
    """The path of an `!ignored` line (spec 4.2)."""
    return (_match(IGNORED_PATH_RE, p) and not p.startswith('/') and '..' not in p and '//' not in p
            and not any(c in p for c in '*?[\\') and p != '.' and not p.startswith('./'))


def parse_checks(data):
    """The steps and the declared paths of a checks file -> Checks([(name, command)], [path]). Every refusal of spec 4.1 and 4.2 that
    the bytes decide raises UsageError (empty, over 65536 bytes, a byte outside LF and 0x20-0x7E, no step, a line no rule matches,
    a repeated step name)."""
    data = bytes(data)
    if not data:
        raise UsageError('the checks file is empty')
    if len(data) > MAX_CHECKS:
        raise UsageError('the checks file is larger than %d bytes' % MAX_CHECKS)
    for i, b in enumerate(data):
        if b != 0x0a and not 0x20 <= b <= 0x7e:
            raise UsageError('the checks file holds the byte 0x%02x on line %d: only LF and printable ASCII are allowed'
                             % (b, data.count(b'\n', 0, i) + 1))
    lines = data.decode('ascii').split('\n')
    if data.endswith(b'\n'):
        lines.pop()
    steps, ignored, seen = [], [], set()
    for n, line in enumerate(lines, 1):
        if line == '' or line.startswith('#'):
            continue
        if line.startswith(' '):
            raise UsageError('line %d of the checks file starts with a space' % n)
        if line.startswith('!'):
            if line.startswith('!ignored ') and ignored_path_ok(line[len('!ignored '):]):
                ignored.append(line[len('!ignored '):])
                continue
            raise UsageError('line %d of the checks file is not `!ignored PATH` with a valid path (other directives are reserved)' % n)
        name, sep, command = line.partition(' ')
        if not sep or not STEP_NAME_RE.fullmatch(name) or not COMMAND_RE.fullmatch(command):
            raise UsageError('line %d of the checks file is not `NAME COMMAND`' % n)
        if name in seen:
            raise UsageError('the step name %s is repeated on line %d' % (name, n))
        seen.add(name)
        steps.append((name, command))
    if not steps:
        raise UsageError('the checks file holds no step')
    return Checks(steps, ignored)


def _open_regular(path, what):
    """A read-only descriptor of a regular file (symlinks followed), checked before and after the open; a FIFO or a device is refused
    without a blocking open. UsageError otherwise."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise UsageError('the %s %s does not exist' % (what, path))
    except OSError as e:
        raise UsageError('cannot read the %s %s: %s' % (what, path, e.strerror))
    if not stat.S_ISREG(st.st_mode):
        raise UsageError('the %s %s is not a regular file' % (what, path))
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as e:
        raise UsageError('cannot read the %s %s: %s' % (what, path, e.strerror))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise UsageError('the %s %s is not a regular file' % (what, path))
    return fd


def _read_fd(fd, limit=None):
    chunks, n = [], 0
    while True:
        b = os.read(fd, 1 << 20)
        if not b:
            break
        chunks.append(b)
        n += len(b)
        if limit is not None and n > limit:
            break
    return b''.join(chunks)


def read_checks_file(path):
    """The bytes of a checks file, refused (UsageError) when it is missing, unreadable, not a regular file after symlinks, empty or
    larger than 65536 bytes (spec 4.1)."""
    fd = _open_regular(path, 'checks file')
    try:
        data = _read_fd(fd, MAX_CHECKS)
    except OSError as e:
        raise UsageError('cannot read the checks file %s: %s' % (path, e.strerror))
    finally:
        os.close(fd)
    if not data:
        raise UsageError('the checks file is empty')
    if len(data) > MAX_CHECKS:
        raise UsageError('the checks file is larger than %d bytes' % MAX_CHECKS)
    return data


def digest_bytes(file_sha256, pins):
    """The canonical bytes the checks digest is the sha256 of (spec 5); pins are (name, sha256) pairs, in any order."""
    plist = sorted(({'name': n, 'sha256': s} for n, s in pins), key=lambda p: p['name'].encode('ascii'))
    return canonical({'file_sha256': file_sha256, 'pins': plist, 'schema': SCHEMA})


def checks_digest(file_sha256, pins):
    return sha256(digest_bytes(file_sha256, pins))


def covered(entry, declared):
    """Is an ignored entry covered by a declared path (spec 6.5 item 4)?"""
    for d in declared:
        d = d.rstrip('/')
        if entry == d or entry.startswith(d + '/'):
            return True
    return False


def private_root(arg=None, environ=None):
    """The private root (spec 5 step 1): --private-root, else CHECK_RECORD_TMP, else TMPDIR, else /tmp."""
    env = os.environ if environ is None else environ
    return arg or env.get('CHECK_RECORD_TMP') or env.get('TMPDIR') or '/tmp'


def _inside(child, parent):
    return child == parent or child.startswith(parent.rstrip('/') + '/')


def check_private_root(root, forbidden=()):
    """UsageError unless `root` is an existing directory that is not, and does not lie inside, a forbidden directory (the ledger,
    every working tree of the real repository and its common git directory), each compared with symlinks resolved."""
    if not root or not os.path.isdir(root):
        raise UsageError('the private root %s is not an existing directory' % root)
    real = os.path.realpath(root)
    for f in forbidden:
        if f and _inside(real, os.path.realpath(f)):
            raise UsageError('the private root %s lies inside %s' % (root, f))
    return real


class Private:
    """The private copies of one run (spec 5); see make_private."""

    def __init__(self, d, checks_path, pins_dir, data, checks, pins):
        self.dir, self.checks_path, self.pins_dir, self.data, self.checks = d, checks_path, pins_dir, data, checks
        self.file_sha256 = sha256(data)
        self.pins = sorted(pins, key=lambda p: p[0].encode('ascii'))
        self.digest = checks_digest(self.file_sha256, self.pins)

    def checks_object(self):
        """The record's `checks` field."""
        return checks_object(self.file_sha256, self.pins, self.checks.ignored)

    def as_item10(self):
        return (self.file_sha256, self.pins, self.checks.steps, self.checks.ignored)


def checks_object(file_sha256, pins, ignored_paths):
    return {'file_sha256': file_sha256,
            'pins': [{'name': n, 'sha256': s} for n, s in sorted(pins, key=lambda p: p[0].encode('ascii'))],
            'ignored_paths': list(ignored_paths)}


def remove_private(path):
    """Remove a private directory, its read-only parts included."""
    if not path or not os.path.lexists(path):
        return
    for dirpath, dirnames, _ in os.walk(path):
        for d in dirnames:
            p = os.path.join(dirpath, d)
            if not os.path.islink(p):
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    shutil.rmtree(path, ignore_errors=True)


def make_private(root, checks_path, pin_paths=()):
    """Spec 5 steps 1 to 5: a new private directory (mode 0700) in `root` (checked by the caller with check_private_root) holding the
    copy of the checks file and the pins under pins/NAME, read-only. The copies are then read, validated and hashed; the originals are
    read once, to copy them. -> Private. UsageError on any refusal of spec 4 or 5 (the directory is removed again)."""
    names = []
    for p in pin_paths:
        name = os.path.basename(p)
        if not PIN_NAME_RE.fullmatch(name):
            raise UsageError('the pin %s has no valid name ([A-Za-z0-9._-]{1,128})' % p)
        if name in names:
            raise UsageError('two pins are named %s' % name)
        names.append(name)
    d = tempfile.mkdtemp(prefix=PRIVATE_PREFIX, dir=root)
    try:
        os.chmod(d, 0o700)
        copy = os.path.join(d, 'checks')
        _write_new(copy, read_checks_file(checks_path), 0o400)
        data = read_checks_file(copy)
        checks = parse_checks(data)
        pins_dir = os.path.join(d, 'pins')
        os.mkdir(pins_dir, 0o700)
        pins = []
        for p, name in zip(pin_paths, names):
            dst = os.path.join(pins_dir, name)
            fd = _open_regular(p, 'pin')
            try:
                with open(dst, 'xb') as out:
                    while True:
                        b = os.read(fd, 1 << 20)
                        if not b:
                            break
                        out.write(b)
            except OSError as e:
                raise UsageError('cannot copy the pin %s: %s' % (p, e.strerror))
            finally:
                os.close(fd)
            os.chmod(dst, 0o444)
            h = hashlib.sha256()
            with open(dst, 'rb') as f:
                for b in iter(lambda: f.read(1 << 20), b''):
                    h.update(b)
            pins.append((name, h.hexdigest()))
        os.chmod(pins_dir, 0o555)
        return Private(d, copy, pins_dir, data, checks, pins)
    except BaseException:
        remove_private(d)
        raise


def _write_new(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    os.chmod(path, mode)


# ---- the key and the record (spec 3, 8) ----------------------------------------------------------------------------------------------

Key = collections.namedtuple('Key', 'tree base digest env')


def check_key(key):
    """A Key whose parts are well formed; UsageError otherwise."""
    try:
        tree, base, digest, env = key
    except (TypeError, ValueError):
        raise UsageError('a key is (tree, base, checks digest, env)')
    if not is_oid(tree) or not (base is None or is_oid(base, len(tree))) or not is_hex64(digest):
        raise UsageError('the key %r is not (oid, oid or none, hex64, env)' % (tuple(key),))
    if not _match(ENV_RE, env):
        raise UsageError('%r is not an env id' % (env,))
    return Key(tree, base, digest, env)


def key_relpath(key):
    key = check_key(key)
    return os.path.join(key.tree, key.base or 'root', key.digest, key.env)


def subject_object(commit, parents, object_format):
    return {'commit': commit, 'parents': list(parents), 'object_format': object_format}


def runner_object(host, sandbox_id, sandbox_sha256, shell, signer, tool):
    return {'host': host, 'sandbox': {'id': sandbox_id, 'sha256': sandbox_sha256}, 'shell': shell, 'signer': signer, 'tool': tool}


def step_entry(name, command, result='not-run', exit=None, seconds=None, reason=None):
    return {'name': name, 'command': command, 'result': result, 'exit': exit, 'seconds': seconds, 'reason': reason}


def _key_object(key):
    return {'tree': key.tree, 'base': key.base, 'checks_digest': key.digest, 'env': key.env}


def key_of(obj):
    k = obj['key']
    return Key(k['tree'], k['base'], k['checks_digest'], k['env'])


def pending_record(seq, prev, run_id, key, subject, checks, steps, runner, started):
    """A pending record (seq 0 with prev None, or the pending record that follows an aborted one)."""
    key = check_key(key)
    return {'schema': SCHEMA, 'seq': seq, 'prev': prev, 'ledger_seq': None, 'ledger_prev': None, 'tree_prev': None,
            'run_id': run_id, 'result': 'pending', 'key': _key_object(key), 'subject': _copy(subject), 'checks': _copy(checks),
            'steps': [step_entry(n, c) for n, c in steps], 'failed_step': None, 'reason': None, 'ignored': [],
            'runner': _copy(runner), 'started': started, 'ended': None, 'log': None}


def _copy(obj):
    return json.loads(json.dumps(obj))


def _after(pending, pending_sha, result):
    obj = _copy(pending)
    obj.update(seq=pending['seq'] + 1, prev=pending_sha, result=result, ledger_seq=None, ledger_prev=None, tree_prev=None)
    return obj


def final_record(pending, pending_sha, result, steps, ended, log, ignored=(), failed_step=None, reason=None):
    """The pass or fail record of a run, chained to its pending record. steps: step_entry dicts in file order; log: {sha256, bytes}."""
    if result not in ('pass', 'fail'):
        raise ValueError('a final record is a pass or a fail')
    obj = _after(pending, pending_sha, result)
    obj.update(steps=[dict(s) for s in steps], failed_step=failed_step, reason=reason, ended=ended, log=log,
               ignored=sorted((dict(e) for e in ignored), key=lambda e: e['path'].encode('ascii')))
    return obj


def aborted_record(pending, pending_sha, ended, log=None):
    """The aborted record of an infrastructure error before the first step (spec 6.9)."""
    obj = _after(pending, pending_sha, 'aborted')
    obj.update(reason='infrastructure', ended=ended, log=log)
    return obj


def interrupted_record(pending, pending_sha, ended, host=None, tool=None):
    """The fail a later run writes for a dead pending record (spec 6.8): the dead run's run_id, sandbox and signer, every step
    not-run, no log. host and tool may name the run that writes it."""
    obj = _after(pending, pending_sha, 'fail')
    obj.update(reason='interrupted', ended=ended, log=None)
    if host is not None:
        obj['runner']['host'] = host
    if tool is not None:
        obj['runner']['tool'] = tool
    return obj


def _exact(obj, keys):
    return isinstance(obj, dict) and set(obj) == set(keys)


def record_problems(rec, sha=None):
    """The problems of one record on its own (spec 8 and the self-consistency of the reference verifier) -> [why]; [] when there is
    none. `sha` is the sha256 of the record's bytes, when known (a tree_prev never names its own record). The chain is checked with
    the key directory."""
    p = []
    if not _exact(rec, FIELDS):
        if not isinstance(rec, dict):
            return ['a record is a JSON object']
        return ['the fields are not those of spec 8 (extra %s, missing %s)' % (sorted(set(rec) - FIELDS), sorted(FIELDS - set(rec)))]
    if rec['schema'] != SCHEMA:
        p.append('schema is not %s' % SCHEMA)
    if not _is_int(rec['seq']) or not 0 <= rec['seq'] <= 9999:
        p.append('seq is not an integer from 0 to 9999')
    for f in ('prev', 'ledger_prev', 'tree_prev'):
        if rec[f] is not None and not is_hex64(rec[f]):
            p.append('%s is neither null nor a hex64' % f)
    if not _is_int(rec['ledger_seq']) or rec['ledger_seq'] < 0:
        p.append('ledger_seq is not an integer of 0 or more')
    elif (rec['ledger_seq'] == 0) != (rec['ledger_prev'] is None):
        p.append('ledger_seq is 0 exactly when ledger_prev is null, and here it is not')
    if not _match(RUN_ID_RE, rec['run_id']):
        p.append('run_id is not 32 lowercase hex')
    result = rec['result']
    if result not in RESULTS:
        return p + ['result is not one of %s' % ', '.join(RESULTS)]

    subject, width = rec['subject'], None
    if not _exact(subject, ('commit', 'parents', 'object_format')) or subject['object_format'] not in ('sha1', 'sha256'):
        p.append('subject is not {commit, parents, object_format}')
        subject = None
    else:
        width = 40 if subject['object_format'] == 'sha1' else 64
        if not is_oid(subject['commit'], width):
            p.append('subject.commit is not an oid of its object format')
        if not isinstance(subject['parents'], list) or not all(is_oid(x, width) for x in subject['parents']):
            p.append('subject.parents is not a list of oids of its object format')
            subject = None

    key = rec['key']
    if not _exact(key, ('tree', 'base', 'checks_digest', 'env')):
        p.append('key is not {tree, base, checks_digest, env}')
        key = None
    else:
        if not is_oid(key['tree'], width):
            p.append('key.tree is not an oid of the object format')
        if key['base'] is not None and not is_oid(key['base'], width):
            p.append('key.base is neither null nor an oid of the object format')
        if not is_hex64(key['checks_digest']):
            p.append('key.checks_digest is not a hex64')
        if not _match(ENV_RE, key['env']):
            p.append('key.env is not an env id')
        if subject is not None and key['base'] != (subject['parents'][0] if subject['parents'] else None):
            p.append('key.base is not the first parent of the subject (spec 3)')

    checks, declared = rec['checks'], []
    if not _exact(checks, ('file_sha256', 'pins', 'ignored_paths')):
        p.append('checks is not {file_sha256, pins, ignored_paths}')
    else:
        if not is_hex64(checks['file_sha256']):
            p.append('checks.file_sha256 is not a hex64')
        pins = checks['pins']
        if not isinstance(pins, list) or not all(_exact(x, ('name', 'sha256')) and _match(PIN_NAME_RE, x['name'])
                                                 and is_hex64(x['sha256']) for x in pins):
            p.append('checks.pins is not a list of {name, sha256}')
        else:
            names = [x['name'].encode('ascii') for x in pins]
            if names != sorted(set(names)):
                p.append('checks.pins is not sorted by name, or repeats a name')
            elif key is not None and is_hex64(checks['file_sha256']) and is_hex64(key['checks_digest']):
                if checks_digest(checks['file_sha256'], [(x['name'], x['sha256']) for x in pins]) != key['checks_digest']:
                    p.append('key.checks_digest is not the spec 5 digest of checks.file_sha256 and checks.pins')
        if not isinstance(checks['ignored_paths'], list) or not all(ignored_path_ok(x) for x in checks['ignored_paths']):
            p.append('checks.ignored_paths is not a list of declared paths (spec 4.2)')
        else:
            declared = checks['ignored_paths']

    steps = rec['steps']
    if (not isinstance(steps, list) or not steps
            or not all(_exact(s, STEP_FIELDS) and _match(STEP_NAME_RE, s['name']) and _match(COMMAND_RE, s['command'])
                       and s['result'] in ('pass', 'fail', 'not-run') and (s['exit'] is None or _is_int(s['exit']))
                       and (s['seconds'] is None or (_is_int(s['seconds']) and s['seconds'] >= 0))
                       and (s['reason'] is None or s['reason'] in STEP_REASONS) for s in steps)):
        p.append('steps is not a non-empty list of {name, command, result, exit, seconds, reason}')
        steps = None
    elif len({s['name'] for s in steps}) != len(steps):
        p.append('two steps have the same name')
    if steps is not None:
        for s in steps:
            if s['result'] == 'not-run' and (s['exit'], s['seconds'], s['reason']) != (None, None, None):
                p.append('step %s is not-run but has an exit, seconds or a reason' % s['name'])
            if s['result'] == 'pass' and (s['exit'] != 0 or s['reason'] is not None or s['seconds'] is None):
                p.append('step %s is pass but its exit is not 0, it has a reason, or it has no seconds' % s['name'])
            if s['result'] == 'fail':
                if s['reason'] is None:
                    p.append('step %s is fail with no reason' % s['name'])
                elif s['reason'] == 'exit' and (s['exit'] is None or s['exit'] == 0):
                    p.append('step %s failed by its exit status, which is %s' % (s['name'], s['exit']))

    if rec['failed_step'] is not None and not _is_str(rec['failed_step']):
        p.append('failed_step is neither null nor a string')
    if rec['reason'] is not None and rec['reason'] not in RECORD_REASONS:
        p.append('reason is not a reason of spec 6.3, interrupted or infrastructure')

    ignored = rec['ignored']
    if (not isinstance(ignored, list)
            or not all(_exact(e, ('path', 'type', 'sha256')) and _match(IGNORED_ENTRY_RE, e['path'])
                       and e['type'] in ('file', 'symlink') and is_hex64(e['sha256']) for e in ignored)):
        p.append('ignored is not a list of {path, type, sha256}')
        ignored = None
    elif [e['path'].encode('ascii') for e in ignored] != sorted({e['path'].encode('ascii') for e in ignored}):
        p.append('ignored is not sorted by path, or repeats a path')

    runner = rec['runner']
    if not _exact(runner, ('host', 'sandbox', 'shell', 'signer', 'tool')):
        p.append('runner is not {host, sandbox, shell, signer, tool}')
    else:
        if not _match(HOST_RE, runner['host']):
            p.append('runner.host is not an opaque id')
        sb = runner['sandbox']
        if not _exact(sb, ('id', 'sha256')) or not _match(PROFILE_ID_RE, sb['id']) or not is_hex64(sb['sha256']):
            p.append('runner.sandbox is not {id, sha256}')
        if runner['shell'] not in SHELLS:
            p.append('runner.shell is not one of the strings of spec 4.3')
        if not _match(PRINCIPAL_RE, runner['signer']):
            p.append('runner.signer is not a principal')
        if not _match(TOOL_RE, runner['tool']):
            p.append('runner.tool is not NAME/VERSION')
    if not _stamp_ok(rec['started']):
        p.append('started is not YYYY-MM-DDTHH:MM:SSZ')
    if rec['ended'] is not None and not _stamp_ok(rec['ended']):
        p.append('ended is neither null nor YYYY-MM-DDTHH:MM:SSZ')
    log = rec['log']
    if log is not None and (not _exact(log, ('sha256', 'bytes')) or not is_hex64(log['sha256'])
                            or not _is_int(log['bytes']) or log['bytes'] < 0):
        p.append('log is neither null nor {sha256, bytes}')
    if sha is not None and rec['tree_prev'] == sha:
        p.append('tree_prev names the record itself')

    all_not_run = steps is not None and all(s['result'] == 'not-run' for s in steps)
    if result == 'pending':
        if rec['seq'] == 0 and rec['prev'] is not None:
            p.append('a record of seq 0 has a prev')
        if not all_not_run:
            p.append('a pending record has a step that is not not-run')
        if rec['failed_step'] is not None or rec['reason'] is not None:
            p.append('a pending record has a failed_step or a reason')
        if ignored != []:
            p.append('a pending record has ignored entries')
        if rec['ended'] is not None or log is not None:
            p.append('a pending record has ended or log set')
    else:
        if rec['seq'] == 0:
            p.append('a record of seq 0 is not pending')
        if rec['tree_prev'] is None:
            p.append('a %s record has no tree_prev' % result)
        if rec['ended'] is None:
            p.append('a %s record has no ended' % result)
    if result == 'pass':
        if steps is None or not all(s['result'] == 'pass' and s['exit'] == 0 for s in steps):
            p.append('a pass record has a step that is not pass with exit 0')
        if rec['failed_step'] is not None or rec['reason'] is not None:
            p.append('a pass record has a failed_step or a reason')
        if log is None:
            p.append('a pass record has no log')
        if ignored and not all(covered(e['path'], declared) for e in ignored):
            p.append('a pass record lists an ignored entry outside every declared path')
    elif result == 'fail':
        if rec['reason'] == 'interrupted':
            if rec['failed_step'] is not None or not all_not_run:
                p.append('an interrupted fail has a failed_step or a step that is not not-run')
            if log is not None:
                p.append('an interrupted fail has a log')
        else:
            if rec['reason'] not in STEP_REASONS:
                p.append('a fail record has no step reason')
            if log is None:
                p.append('a fail record that is not interrupted has no log')
            if steps is not None:
                results = [s['result'] for s in steps]
                if 'fail' not in results:
                    p.append('a fail record has no failed step')
                else:
                    i = results.index('fail')
                    if steps[i]['name'] != rec['failed_step']:
                        p.append('failed_step does not name the first failed step')
                    if results[:i] != ['pass'] * i or results[i + 1:] != ['not-run'] * (len(results) - i - 1):
                        p.append('the steps before the failed one are not all pass, or those after it not all not-run')
                    if steps[i]['reason'] != rec['reason']:
                        p.append("the failed step's reason is not the record's reason")
    elif result == 'aborted':
        if rec['reason'] != 'infrastructure' or rec['failed_step'] is not None:
            p.append('an aborted record has a reason other than infrastructure, or a failed_step')
        if not all_not_run:
            p.append('an aborted record has a step that is not not-run')
        if ignored != []:
            p.append('an aborted record has ignored entries')
    return p


def chain_problems(rec, before):
    """The rules between a record of seq > 0 and the valid record `before` that its prev names (spec 8: chain shape and the fields
    a final or aborted record shares with its pending record) -> [why]."""
    p = []
    if rec['result'] == 'pending':
        if before['result'] != 'aborted':
            p.append('a pending record of seq %d follows a %s record, not an aborted one' % (rec['seq'], before['result']))
        return p
    if before['result'] != 'pending':
        p.append('a %s record follows a %s record, not a pending one' % (rec['result'], before['result']))
    for f in ('key', 'subject', 'checks', 'run_id'):
        if rec[f] != before[f]:
            p.append('%s differs from the pending record it follows' % f)
    for f in ('sandbox', 'signer'):
        if rec['runner'][f] != before['runner'][f]:
            p.append('runner.%s differs from the pending record it follows' % f)
    return p


# ---- the signing key (spec 10.1) -----------------------------------------------------------------------------------------------------

def key_path(arg=None, environ=None, default=None):
    """The signing key: --key, else CHECK_RECORD_KEY, else `default` (qargi's marshal key); UsageError when there is none."""
    env = os.environ if environ is None else environ
    p = arg or env.get('CHECK_RECORD_KEY') or default
    if not p:
        raise UsageError('no signing key: give --key FILE or CHECK_RECORD_KEY')
    return p


class Signer:
    """The signing key of spec 10.1: an ed25519 OpenSSH private key in a regular file that is not a symlink, with no group or other
    permission bits, and KEY.pub beside it, whose comment is the principal. UsageError when it is not usable."""

    def __init__(self, keyfile):
        self.keyfile = os.path.abspath(keyfile)
        try:
            st = os.lstat(self.keyfile)
        except OSError as e:
            raise UsageError('cannot use the key %s: %s' % (keyfile, e.strerror))
        if not stat.S_ISREG(st.st_mode):
            raise UsageError('the key %s is not a regular file (a symlink is refused)' % keyfile)
        if st.st_mode & 0o077:
            raise UsageError('the key %s has group or other permission bits (mode %o)' % (keyfile, stat.S_IMODE(st.st_mode)))
        try:
            with open(self.keyfile + '.pub', 'rb') as f:
                parts = f.read(16385).decode('ascii').split()
        except (OSError, UnicodeDecodeError) as e:
            raise UsageError('cannot read the public key %s.pub: %s' % (keyfile, e))
        if len(parts) != 3 or parts[0] != 'ssh-ed25519' or not _ed25519_ok(parts[1]):
            raise UsageError('%s.pub is not `ssh-ed25519 KEY PRINCIPAL`' % keyfile)
        if not PRINCIPAL_RE.fullmatch(parts[2]):
            raise UsageError('the comment of %s.pub, %r, is not a principal' % (keyfile, parts[2]))
        self.pubkey, self.principal = parts[1], parts[2]

    def sign(self, data):
        """The armored signature of `data` in the namespace check-record/1 (marshal_sign.SignError when it cannot sign)."""
        return MS.sign(bytes(data), self.keyfile, NS)

    def probe(self):
        """Sign a few bytes, so that a key that cannot sign (a passphrase, a broken file) is found before anything is written."""
        try:
            self.sign(b'check-record/1 probe\n')
        except MS.SignError as e:
            raise UsageError('the key %s cannot sign: %s' % (self.keyfile, e))

    def signers_line(self):
        return '%s namespaces="%s" ssh-ed25519 %s' % (self.principal, NS, self.pubkey)


def _ed25519_ok(b64):
    try:
        blob = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        return False
    return len(blob) == 51 and blob[:19] == ED25519_PREFIX


# ---- the trust set (spec 10.3) -------------------------------------------------------------------------------------------------------

def trust_dir(arg=None, environ=None):
    """--trust, else CHECK_RECORD_TRUST, else None (the trust set is then read from the trusted revision)."""
    env = os.environ if environ is None else environ
    return arg or env.get('CHECK_RECORD_TRUST') or None


def _trust_lines(name, data):
    if any(b != 0x0a and not 0x20 <= b <= 0x7e for b in data):
        raise TrustError('.check-record/%s holds a byte outside printable ASCII and LF' % name)
    seen = set()
    for line in data.decode('ascii').split('\n'):
        if line == '' or line.startswith('#'):
            continue
        if line in seen:
            raise TrustError('.check-record/%s repeats the line %r' % (name, line))
        seen.add(line)
        yield line


class Trust:
    """The trust set of spec 10.3, from {name: bytes or None} of its three files. TrustError when a file is missing or invalid, or when the set
    lists no signer, no env or no profile but none: under such a set no commit could be gated for CI, nor another set put in its place."""

    def __init__(self, files):
        for name in TRUST_FILES:
            if files.get(name) is None:
                raise TrustError('the trust set has no .check-record/%s' % name)
        self.signer_lines, self.signers = [], {}
        for line in _trust_lines('allowed_signers', files['allowed_signers']):
            m = SIGNER_LINE_RE.fullmatch(line)
            if not m or not PRINCIPAL_RE.fullmatch(m.group(1)):
                raise TrustError('.check-record/allowed_signers: %r is not `PRINCIPAL namespaces="check-record/1" ssh-ed25519 KEY`'
                                 % line)
            if not _ed25519_ok(m.group(2)):
                raise TrustError('.check-record/allowed_signers: the key of %s is not an ssh-ed25519 public key' % m.group(1))
            self.signer_lines.append(line)
            self.signers.setdefault(m.group(1), set()).add(m.group(2))
        self.profiles = set()
        for line in _trust_lines('sandbox_profiles', files['sandbox_profiles']):
            m = PROFILE_LINE_RE.fullmatch(line)
            if not m or not PROFILE_ID_RE.fullmatch(m.group(1)) or not HEX64_RE.fullmatch(m.group(2)):
                raise TrustError('.check-record/sandbox_profiles: %r is not `ID SHA256`' % line)
            if m.group(1) == 'none' and m.group(2) != NONE_SHA:
                raise TrustError('.check-record/sandbox_profiles lists none with a sha256 that is not the built-in one')
            self.profiles.add((m.group(1), m.group(2)))
        self.envs = set()
        for line in _trust_lines('envs', files['envs']):
            if not ENV_RE.fullmatch(line):
                raise TrustError('.check-record/envs: %r is not an env id' % line)
            self.envs.add(line)
        for name, listed in (('allowed_signers', self.signers), ('sandbox_profiles', {i for i, _ in self.profiles} - {'none'}), ('envs', self.envs)):
            if not listed:
                raise TrustError('.check-record/%s lists no %s' % (name, TRUST_NEEDS[name]))
        self._dir = None

    @classmethod
    def from_dir(cls, d):
        """The trust set of an override directory (--trust DIR): the three files under the same names, regular files."""
        files = {}
        for name in TRUST_FILES:
            p = os.path.join(d, name)
            try:
                st = os.stat(p)
            except FileNotFoundError:
                files[name] = None
                continue
            except OSError as e:
                raise TrustError('cannot read %s: %s' % (p, e.strerror))
            if not stat.S_ISREG(st.st_mode):
                raise TrustError('%s is not a regular file' % p)
            try:
                with open(p, 'rb') as f:
                    files[name] = f.read(MS.MAX_FILE + 1)
            except OSError as e:
                raise TrustError('cannot read %s: %s' % (p, e.strerror))
            if len(files[name]) > MS.MAX_FILE:
                raise TrustError('%s is larger than %d bytes' % (p, MS.MAX_FILE))
        return cls(files)

    def require_env(self, env):
        if env not in self.envs:
            raise TrustError('the env id %s is not listed in the trusted .check-record/envs' % env)

    def require_profile(self, profile_id, sha):
        if (profile_id, sha) not in self.profiles:
            raise TrustError('the sandbox profile %s %s is not listed in the trusted .check-record/sandbox_profiles' % (profile_id, sha))

    def require_signer(self, signer):
        if signer.pubkey not in self.signers.get(signer.principal, ()):
            raise TrustError('the key of %s is not listed for it in the trusted .check-record/allowed_signers' % signer.principal)

    def signers_file(self):
        """The trusted allowed signers as a file the key tool reads, in a private directory this object removes on close()."""
        if self._dir is None:
            self._dir = tempfile.mkdtemp(prefix='check-record-trust.')
            os.chmod(self._dir, 0o700)
            with open(os.path.join(self._dir, 'allowed_signers'), 'wb') as f:
                f.write(''.join(line + '\n' for line in self.signer_lines).encode('ascii'))
        return os.path.join(self._dir, 'allowed_signers')

    def verify_sig(self, principal, sig, data):
        """None when `sig` (one armored SSH SIGNATURE block of at most 2048 bytes) is a signature of `data` by `principal` under
        the trusted allowed signers, in the namespace check-record/1 (spec 10.2); else why not."""
        sig = bytes(sig)
        if len(sig) > MAX_SIG:
            return 'the signature is larger than %d bytes' % MAX_SIG
        if not SIG_ARMOR_RE.fullmatch(sig):
            return 'the signature is not one armored SSH SIGNATURE block'
        ok, why = MS.verify(bytes(data), sig, self.signers_file(), principal, NS)
        return None if ok else why

    def close(self):
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


# ---- verification of a key directory (spec 11.1, 11.2) -------------------------------------------------------------------------------

class Entry:
    """One name of a key directory: `regular` says whether it is a regular file; read() gives its bytes (at most 1 MiB + 1)."""

    def __init__(self, name, regular, reader):
        self.name, self.regular, self._reader = name, regular, reader

    def read(self):
        return self._reader()


def disk_entries(keydir):
    """{name: Entry} of a key directory on disk; {} when it does not exist."""
    out = {}
    try:
        names = os.listdir(keydir)
    except (FileNotFoundError, NotADirectoryError):
        return out
    for name in names:
        path = os.path.join(keydir, name)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            continue

        def reader(path=path):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                return _read_fd(fd, MAX_RECORD)
            finally:
                os.close(fd)
        out[name] = Entry(name, stat.S_ISREG(st.st_mode), reader)
    return out


def lock_held(keydir):
    """Does another open file hold KEYDIR/lock? Tested without waiting and without creating the file (spec 11.2)."""
    try:
        fd = os.open(os.path.join(keydir, 'lock'), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as e:
        return e.errno in (errno.EWOULDBLOCK, errno.EAGAIN)
    finally:
        os.close(fd)
    return False


LOCK_REOPENS = 100     # attempts to take a key lock when the directory disappears or the path changes


def _locked_is_path(fd, path):
    """True when the path still names the file the descriptor holds (device and inode): a lock file unlinked, or replaced, after it was opened
    and before its flock was taken (lead state import empties a ledger directory that holds locks only) locks nothing anyone else sees."""
    try:
        st, have = os.lstat(path), os.fstat(fd)
    except OSError:
        return False
    return (st.st_dev, st.st_ino) == (have.st_dev, have.st_ino)


def _open_lock(path):
    """An import can remove a parent during directory creation or before open. Let the caller bound the retries."""
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        return os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileNotFoundError:
        return None


def try_key_lock(keydir):
    """The per-key lock of spec 6.7: an exclusive non-blocking flock on KEYDIR/lock (the directory and the file are created) -> the
    descriptor that holds it (os.close releases it; the system releases it when the holder dies), or None when it is held. A flock taken
    on a file the path no longer names is released and the lock taken again (_locked_is_path)."""
    path = os.path.join(keydir, 'lock')
    for _ in range(LOCK_REOPENS):
        fd = _open_lock(path)
        if fd is None:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                return None
            raise
        if _locked_is_path(fd, path):
            return fd
        os.close(fd)
    raise LedgerError('could not acquire the lock %s after %d attempts (directory disappeared or lock file changed)' % (path, LOCK_REOPENS))


def log_problem(keydir, name, log):
    """None when the log file NAME of KEYDIR is absent or equals LOG ({sha256, bytes}), else why not (spec 11.1)."""
    try:
        fd = os.open(os.path.join(keydir, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as e:
        return 'cannot read %s: %s' % (name, e.strerror)
    h, n = hashlib.sha256(), 0
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return '%s is not a regular file' % name
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            h.update(b)
            n += len(b)
    finally:
        os.close(fd)
    if h.hexdigest() != log['sha256'] or n != log['bytes']:
        return '%s does not match the log field' % name
    return None


class Ctx:
    """How one key directory is verified. trust: the Trust; key: the Key asked about; objects: commit -> None or (object_format,
    tree, parents) for item 9, or None; require_objects: a missing subject commit is invalid; checks: a Private, or (file_sha256,
    [(name, sha256)], [(step, command)], [ignored path]), for item 10, or None; lock: 'held' or 'free'; principal: the mirror
    principal directory, or None for a ledger; keydir: the directory whose logs are checked, or None; late: late_check's, or None."""

    def __init__(self, trust, key, objects=None, require_objects=False, checks=None, lock='free', principal=None, keydir=None,
                 late=None):
        self.trust, self.key, self.objects, self.require_objects = trust, Key(*key), objects, require_objects
        self.checks = checks.as_item10() if isinstance(checks, Private) else checks
        self.lock, self.principal, self.keydir, self.late = lock, principal, keydir, late
        self.subjects = {}


class Rec:
    def __init__(self, name, seq, result):
        self.name, self.seq, self.result = name, seq, result
        self.data = self.obj = self.sha = None
        self.problems = []
        self.valid = None


class KeyResult:
    def __init__(self):
        self.records = []      # [Rec], by name
        self.unexpected = []   # names that are neither ignored nor a record nor a record's signature
        self.repeated = []     # seq values that more than one record holds
        self.verdict = None
        self.last = None       # the record with the highest seq

    def well_formed(self):
        return not self.unexpected and not self.repeated and all(r.valid for r in self.records)

    def pending_of(self, rec):
        """The valid record that `rec` follows, or None."""
        for r in self.records:
            if r.seq == rec.seq - 1 and r.valid and r.sha == rec.obj['prev']:
                return r
        return None

    def lines(self):
        """`ok NAME` / `invalid NAME: why` per record, `unexpected NAME`, `repeated seq NNNN`, then `verdict WORD`."""
        out = ['ok %s' % r.name if r.valid else 'invalid %s: %s' % (r.name, '; '.join(r.problems)) for r in self.records]
        out += ['unexpected %s' % n for n in self.unexpected] + ['repeated seq %04d' % s for s in self.repeated]
        return out + ['verdict %s' % self.verdict]


def _subject_problems(ctx, subject, key):
    commit = subject['commit']
    if commit not in ctx.subjects:
        p, found = [], ctx.objects(commit)
        if found is None:
            if ctx.require_objects:
                p.append('the subject commit %s is not in the repository' % commit)
        else:
            fmt, tree, parents = found
            if fmt != subject['object_format']:
                p.append('subject.object_format is not the object format of the repository')
            if tree != key.tree:
                p.append("the subject commit's tree is not key.tree")
            if list(parents) != subject['parents']:
                p.append("the subject commit's parents are not subject.parents")
            if (parents[0] if parents else None) != key.base:
                p.append("the subject commit's first parent is not key.base")
        ctx.subjects[commit] = p
    return ctx.subjects[commit]


def _standalone(entries, rec, ctx):
    """Items 1 to 6 and 8 to 10 of spec 11.1 for one record file."""
    e = entries[rec.name]
    if not e.regular:
        return ['not a regular file']
    try:
        data = e.read()
    except OSError as ex:
        return ['cannot be read (%s)' % ex.strerror]
    if len(data) > MAX_RECORD:
        return ['larger than %d bytes' % MAX_RECORD]
    rec.data, rec.sha = data, sha256(data)
    try:
        obj = strict_load(data)
        if canonical(obj) != data:
            return ['not the canonical JSON of its own parse']
    except (ValueError, RecursionError) as ex:
        return ['not canonical JSON (%s)' % ex]
    rec.obj = obj
    p = record_problems(obj, rec.sha)
    if p:
        return p
    if obj['seq'] != rec.seq or obj['result'] != rec.result:
        p.append('seq or result differs from the file name')
    key = key_of(obj)
    if key != ctx.key:
        p.append('the key %s is not the key of the directory %s' % ('/'.join(str(x) for x in key), '/'.join(str(x) for x in ctx.key)))
    if ctx.principal is not None and obj['runner']['signer'] != ctx.principal:
        p.append('runner.signer %s is not the principal directory %s' % (obj['runner']['signer'], ctx.principal))
    sb = obj['runner']['sandbox']
    if (sb['id'], sb['sha256']) not in ctx.trust.profiles:
        p.append('runner.sandbox %s %s is not listed in the trusted sandbox_profiles' % (sb['id'], sb['sha256']))
    if obj['key']['env'] not in ctx.trust.envs:
        p.append('key.env %s is not listed in the trusted envs' % obj['key']['env'])
    if ctx.objects is not None:
        p += _subject_problems(ctx, obj['subject'], key)
    if ctx.checks is not None:
        file_sha, pins, steps, ignored_paths = ctx.checks
        pins = sorted((tuple(x) for x in pins), key=lambda x: x[0].encode('ascii'))
        if obj['checks']['file_sha256'] != file_sha or [(x['name'], x['sha256']) for x in obj['checks']['pins']] != pins:
            p.append('checks differ from the checks file and pins given')
        if obj['key']['checks_digest'] != checks_digest(file_sha, pins):
            p.append('key.checks_digest is not the digest of the checks file and pins given')
        if [(s['name'], s['command']) for s in obj['steps']] != [tuple(s) for s in steps] \
                or obj['checks']['ignored_paths'] != list(ignored_paths):
            p.append('steps or ignored_paths differ from the checks file given')
    sig = entries.get(rec.name + '.sig')
    if sig is None:
        p.append('no .sig')
    elif not sig.regular:
        p.append('the .sig is not a regular file')
    else:
        try:
            why = ctx.trust.verify_sig(obj['runner']['signer'], sig.read()[:MAX_SIG + 1], data)
        except OSError as ex:
            why = 'the .sig cannot be read (%s)' % ex.strerror
        if why:
            p.append(why)
    return p


def verify_keydir(entries, ctx):
    """Spec 11.1 for every record of a key directory ({name: Entry}), then its verdict (11.2) -> KeyResult."""
    res = KeyResult()
    for name in sorted(entries):
        if name == 'lock' or name.endswith('.log') or name.startswith('.'):
            continue
        m = REC_NAME_RE.fullmatch(name)
        if m:
            res.records.append(Rec(name, int(m.group(1)), m.group(2)))
        elif not SIG_NAME_RE.fullmatch(name):
            res.unexpected.append(name)
    for rec in res.records:
        rec.problems = _standalone(entries, rec, ctx)
    by_seq = {}
    for rec in res.records:
        by_seq.setdefault(rec.seq, []).append(rec)
    res.repeated = sorted(s for s, rs in by_seq.items() if len(rs) > 1)
    for seq in sorted(by_seq):   # item 7: a record is valid only when the record it follows is
        for rec in by_seq[seq]:
            if rec.problems:
                rec.valid = False
                continue
            obj = rec.obj
            if seq == 0:
                if obj['prev'] is not None:
                    rec.problems.append('seq 0 has a prev')
            elif obj['prev'] is None:
                rec.problems.append('seq %d has no prev' % seq)
            else:
                before = [r for r in by_seq.get(seq - 1, []) if r.valid and r.sha == obj['prev']]
                if not before:
                    rec.problems.append('prev names no valid record of seq %d' % (seq - 1))
                else:
                    rec.problems += chain_problems(obj, before[0].obj)
            if seq > 0 and ctx.keydir is not None and obj['log'] is not None:
                why = log_problem(ctx.keydir, '%04d.log' % (seq - 1), obj['log'])
                if why:
                    rec.problems.append(why)
            if not rec.problems and rec.result == 'pass' and ctx.late is not None:
                why = ctx.late(rec.sha)
                if why:
                    rec.problems.append(why)
            rec.valid = not rec.problems
    res.verdict = verdict(res, ctx)
    return res


def verdict(res, ctx):
    """Spec 11.2: the first row that holds."""
    if any(r.valid and r.result == 'fail' for r in res.records):
        return 'fail'
    if not res.well_formed():
        return 'invalid'
    if not res.records:
        return 'none'
    res.last = max(res.records, key=lambda r: r.seq)
    if res.last.result == 'pending':
        return 'busy' if ctx.lock == 'held' else 'fail'
    if res.last.result == 'pass':
        return 'pass'
    return 'none'   # an aborted record ends the chain


def verify_key(ledger, key, trust, objects=None, require_objects=False, checks=None, lock=None):
    """The verdict of one key of a ledger (what `check` reports) -> KeyResult. lock None tests the key lock (busy); a run that holds
    the lock itself passes 'free'. An env id the trust set does not list is a TrustError (exit 2, spec 10.3)."""
    key = check_key(key)
    trust.require_env(key.env)
    keydir = ledger.keydir(key)
    if lock is None:
        lock = 'held' if lock_held(keydir) else 'free'
    ctx = Ctx(trust, key, objects=objects, require_objects=require_objects, checks=checks, lock=lock, keydir=keydir)
    return verify_keydir(disk_entries(keydir), ctx)


def _digests(ledger, tree, base, env):
    """The checks digests of (tree, base, env) that have a key directory in the ledger, sorted."""
    parent = os.path.join(ledger.base, tree, base or 'root')
    try:
        return sorted(d for d in os.listdir(parent) if HEX64_RE.fullmatch(d) and os.path.isdir(os.path.join(parent, d, env)))
    except (FileNotFoundError, NotADirectoryError):
        return []


def _subject_of(entry, where, todo):
    """The subject commit that a record names. ValueError says WHERE the record is and what is TO DO."""
    try:
        commit = strict_load(entry.read())['subject']['commit']
    except (KeyError, TypeError):
        commit = None
    except (ValueError, RecursionError) as e:
        raise ValueError('%s cannot be read (%s): %s' % (where, ascii(str(e))[1:-1], todo)) from e      # it can quote the file
    if not is_oid(commit):
        raise ValueError('%s names no subject commit: %s' % (where, todo))
    return commit


def subject_commits(ledger, tree, base, env, skip=False):
    """{subject commit: checks digests} of every record of (tree, base, env), whatever its digest and its result. It checks no
    signature. ValueError or OSError for a record that cannot be read; with SKIP it is left out."""
    out = {}
    for d in _digests(ledger, tree, base, env):
        keydir = ledger.keydir(Key(tree, base, d, env))
        for name, entry in sorted(disk_entries(keydir).items()):
            if REC_NAME_RE.fullmatch(name):
                try:
                    commit = _subject_of(entry, 'the record %s of the ledger' % os.path.join(keydir, name),
                                         'a person has to look at the file, the gate never changes or removes a record')
                except (OSError, ValueError):
                    if skip:
                        continue
                    raise
                out.setdefault(commit, set()).add(d)
    return out


def mirror_subject_commits(mirror, base, env, where, skip=False):
    """subject_commits of a Mirror; WHERE names its record ref in the ValueError."""
    out = {}
    for (b, d, e), principals in sorted(mirror.keys.items()):
        for principal, entries in sorted(principals.items()) if (b, e) == (base or 'root', env) else ():
            for name in sorted(filter(REC_NAME_RE.fullmatch, entries)):
                try:
                    commit = _subject_of(entries[name], 'the file %s of %s' % ('/'.join((b, d, e, principal, name)), where),
                                         'CI refuses the tree while it is there, so a person has to take it out (Stated limits in docs/flow/gate.md)')
                except ValueError:
                    if skip:
                        continue
                    raise
                out.setdefault(commit, set()).add(d)
    return out


def any_digest(ledger, tree, base, env, trust, objects=None, lock=None):
    """Spec 11.3: the verdicts of every checks digest of (tree, base, env) in the ledger -> ('fail', digest) when any is fail, else
    ('invalid', digest), else ('busy', digest), else (None, None). The digest named is the one that decided."""
    found = {}
    for d in _digests(ledger, tree, base, env):
        r = verify_key(ledger, Key(tree, base, d, env), trust, objects=objects, lock=lock)
        found.setdefault(r.verdict, d)
    for w in ('fail', 'invalid', 'busy'):
        if w in found:
            return w, found[w]
    return None, None


# ---- the ledger (spec 9.1, 9.2, 9.4) -------------------------------------------------------------------------------------------------

def _fsync_dir(d):
    try:
        fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _temp_write(d, prefix, data):
    """A new file `.PREFIX.*` in d holding data, synced -> its path."""
    fd, tmp = tempfile.mkstemp(prefix='.' + prefix + '.', dir=d)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return tmp


def _place_new(tmp, path):
    """Rename tmp to path, never over an existing file (a record is never overwritten). LedgerError when path exists."""
    try:
        os.link(tmp, path)
    except FileExistsError:
        os.unlink(tmp)
        raise LedgerError('%s exists: a record is never overwritten' % path)
    except OSError as e:
        if e.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.EXDEV, errno.EMLINK):
            os.unlink(tmp)
            raise
        if os.path.lexists(path):     # no hard links here: both locks are held, so no conforming writer races this check
            os.unlink(tmp)
            raise LedgerError('%s exists: a record is never overwritten' % path)
        os.rename(tmp, path)
        return
    os.unlink(tmp)


def _record_files(base, depth=4):
    """(relpath, path) of every record file `depth` directories below base: under <tree>/<base>/<digest>/<env>/ of a ledger's
    check-record-1/ (4), or under <base>/<digest>/<env>/ of the directory of one tree (3)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        rel = os.path.relpath(dirpath, base)
        level = 0 if rel == '.' else rel.count(os.sep) + 1
        dirnames.sort()
        if level != depth:
            continue
        dirnames[:] = []
        for name in sorted(filenames):
            if REC_NAME_RE.fullmatch(name):
                out.append((os.path.join(rel, name), os.path.join(dirpath, name)))
    return out


def _read_record_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        return _read_fd(fd, MAX_RECORD)
    finally:
        os.close(fd)


def _ledger_fields(data):
    """(ledger_seq, ledger_prev) of record bytes; ValueError when they cannot be read."""
    obj = strict_load(data)
    ls, lp = obj['ledger_seq'], obj['ledger_prev']
    if not _is_int(ls) or ls < 0 or (lp is not None and not is_hex64(lp)):
        raise ValueError('ledger_seq or ledger_prev is malformed')
    return ls, lp


def tree_tips(records):
    """Spec 9.4: the tips of a set of known records (bytes) -> {sha256: obj}: the records no other known record names in tree_prev.
    Bytes that are not a record with a readable tree_prev and started are left out."""
    known = {}
    for data in records:
        try:
            obj = strict_load(data)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict) or not _stamp_ok(obj.get('started')):
            continue
        tp = obj.get('tree_prev')
        if tp is not None and not is_hex64(tp):
            continue
        known[sha256(bytes(data))] = obj
    named = {o['tree_prev'] for o in known.values() if o['tree_prev'] is not None}
    return {s: o for s, o in known.items() if s not in named}


def latest_known(tree, records):
    """Spec 9.4: the tree_prev of a new record of `tree`: the tip with the greatest `started`, between equal values the one whose
    sha256 is greatest; None when no record of the tree is known. Records of another tree are left out."""
    mine = []
    for data in records:
        try:
            obj = strict_load(data)
            if obj['key']['tree'] != tree:
                continue
        except (ValueError, RecursionError, KeyError, TypeError):
            continue
        mine.append(data)
    tips = tree_tips(mine)
    if not tips:
        return None
    return max(tips, key=lambda s: (tips[s]['started'], s))


LedgerFile = collections.namedtuple('LedgerFile', 'tree base digest env name path')


def _layout_dirs(d, ok):
    """The entries of directory d that are directories, not links, and whose names `ok` accepts, sorted by name; [] when d is absent."""
    try:
        with os.scandir(d) as it:
            entries = sorted(it, key=lambda e: e.name)
    except FileNotFoundError:
        return []
    return [e for e in entries if e.is_dir(follow_symlinks=False) and ok(e.name)]


class Ledger:
    """The ledger of spec 9: ROOT/check-record-1/<tree>/<base or root>/<digest>/<env>/, with HEAD and append.lock."""

    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.base = os.path.join(self.root, 'check-record-1')

    def keydir(self, key):
        return os.path.join(self.base, key_relpath(key))

    def log_path(self, key, seq):
        """The log of the run that pending record `seq` started."""
        return os.path.join(self.keydir(key), '%04d.log' % seq)

    def walk(self, tree=None):
        """The record files of the layout of spec 9.1, in path order -> [LedgerFile(tree, base, digest, env, name, path)]: every name
        NNNN.RESULT.json in a key directory <tree>/<base or root>/<digest>/<env>/ of check-record-1/, of `tree` only when it is given
        (ValueError unless it is an oid). Only real directories whose names fit the layout are entered: a link, or a directory named
        outside the layout, is skipped, and so is every other file name (a log, the lock, HEAD, a dotfile, a .sig). The files are named,
        not read: one that is not a regular file is the reader's to refuse. OSError when a directory cannot be listed."""
        if tree is not None and not _match(OID_RE, tree):
            raise ValueError('%r is not a tree id' % (tree,))
        trees = [tree] if tree is not None else [e.name for e in _layout_dirs(self.base, lambda n: OID_RE.fullmatch(n) is not None)]
        out = []
        for t in trees:
            for b in _layout_dirs(os.path.join(self.base, t), lambda n: n == 'root' or OID_RE.fullmatch(n) is not None):
                for d in _layout_dirs(b.path, lambda n: HEX64_RE.fullmatch(n) is not None):
                    for e in _layout_dirs(d.path, lambda n: ENV_RE.fullmatch(n) is not None):
                        out += [LedgerFile(t, b.name, d.name, e.name, name, os.path.join(e.path, name))
                                for name in sorted(os.listdir(e.path)) if REC_NAME_RE.fullmatch(name)]
        return out

    def tree_records(self, tree):
        """The bytes of every record of `tree` in this ledger, under every key."""
        out = []
        for _, path in _record_files(os.path.join(self.base, tree), 3):
            try:
                out.append(_read_record_file(path))
            except OSError:
                continue
        return out

    def head(self):
        """(ledger_seq, sha256, relpath) of HEAD, or None when it is absent. LedgerError when it is malformed."""
        try:
            with open(os.path.join(self.base, 'HEAD'), 'rb') as f:
                raw = f.read(4096)
        except FileNotFoundError:
            return None
        try:
            m = HEAD_RE.fullmatch(raw.decode('ascii'))
        except UnicodeDecodeError:
            m = None
        if not m or not _safe_relpath(m.group(3)):
            raise LedgerError('HEAD is not `LEDGER_SEQ SHA256 PATH`')
        return int(m.group(1)), m.group(2), m.group(3)

    def _write_head(self, seq, sha, relpath):
        tmp = _temp_write(self.base, 'HEAD', ('%d %s %s\n' % (seq, sha, relpath)).encode('ascii'))
        os.replace(tmp, os.path.join(self.base, 'HEAD'))
        _fsync_dir(self.base)

    def _chain_head(self):
        """Steps 1 and 2 of spec 9.2, under the append lock -> (ledger_seq, sha256) of the last record, or (None, None) for an empty
        ledger. LedgerError (`invalid`) when HEAD names no present record or is absent while records exist. The one repair: a
        record written after HEAD's (a write interrupted between its rename and the update of HEAD) moves HEAD to it first. Any
        other record above HEAD is refused as well."""
        recs = []
        for rel, path in _record_files(self.base):
            try:
                data = _read_record_file(path)
                ls, lp = _ledger_fields(data)
            except (OSError, ValueError, RecursionError, KeyError, TypeError):
                ls = lp = data = None
            recs.append((rel, ls, lp, sha256(data) if data is not None else None))
        head = self.head()
        if head is None:
            if recs:
                raise LedgerError('HEAD is absent while the ledger holds records')
            return None, None
        hseq, hsha, hrel = head
        if not any(r[0] == os.path.normpath(hrel) and r[1] == hseq and r[3] == hsha for r in recs):
            raise LedgerError('HEAD names %s with ledger_seq %d and sha256 %s, and no such record is present' % (hrel, hseq, hsha))
        nxt = [r for r in recs if r[1] == hseq + 1 and r[2] == hsha]
        if len(nxt) == 1:
            hseq, hsha, hrel = nxt[0][1], nxt[0][3], nxt[0][0]
            self._write_head(hseq, hsha, hrel)
        if any(r[1] is not None and r[1] > hseq for r in recs):
            raise LedgerError('the ledger holds a record above HEAD (ledger_seq %d) that the one repair does not cover' % hseq)
        return hseq, hsha

    def append_lock(self, timeout=MAX_LOCK_WAIT):
        """The ledger-wide append lock (spec 9.2), taken within `timeout` seconds (at most 60) -> a descriptor; LockTimeout."""
        timeout = min(float(timeout), MAX_LOCK_WAIT)
        path = os.path.join(self.base, 'append.lock')
        deadline = time.monotonic() + timeout
        fd = None
        while True:
            if fd is None:
                fd = _open_lock(path)
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as e:
                    if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                        os.close(fd)
                        raise
                else:
                    if _locked_is_path(fd, path):
                        return fd
                    os.close(fd)
                    fd = None
            if time.monotonic() >= deadline:
                if fd is not None:
                    os.close(fd)
                raise LockTimeout('the append lock of %s was not free within %g s' % (self.base, timeout))
            time.sleep(0.05)

    def append(self, key, obj, signer, known=(), lock_timeout=MAX_LOCK_WAIT):
        """Write one record (spec 9.2): under the append lock, fill in ledger_seq, ledger_prev and tree_prev, check the record and
        its chain, sign it with `signer` (a Signer: its principal must be runner.signer), put the .sig and then the .json in place
        and move HEAD to it. known: the bytes of the records of the last fetched mirror of the tree (spec 9.4). The caller holds the
        per-key lock. -> (relpath, data, sha256). LedgerError, LockTimeout, marshal_sign.SignError, ValueError (a record that
        would not be valid)."""
        key = check_key(key)
        if key_of(obj) != key:
            raise ValueError('the record is not of the key %s' % (tuple(key),))
        if obj['runner']['signer'] != signer.principal:
            raise ValueError('runner.signer %s is not the principal of the key %s' % (obj['runner']['signer'], signer.principal))
        keydir = self.keydir(key)
        name = '%04d.%s.json' % (obj['seq'], obj['result'])
        path = os.path.join(keydir, name)
        relpath = os.path.join(key_relpath(key), name)
        os.makedirs(keydir, mode=0o700, exist_ok=True)
        lk = self.append_lock(lock_timeout)
        try:
            lseq, lsha = self._chain_head()
            obj = dict(obj)
            obj['ledger_seq'] = 0 if lseq is None else lseq + 1
            obj['ledger_prev'] = lsha
            obj['tree_prev'] = latest_known(key.tree, self.tree_records(key.tree) + [bytes(b) for b in known])
            data = canonical(obj)
            sha = sha256(data)
            if len(data) > MAX_RECORD:
                raise ValueError('the record is larger than %d bytes' % MAX_RECORD)
            problems = record_problems(obj, sha)
            if not problems:
                problems = self._chain_check(keydir, obj)
            if problems:
                raise ValueError('the record would not be valid: %s' % '; '.join(problems))
            for result in RESULTS:   # the seq is free only when no record of any result holds it
                taken = os.path.join(keydir, '%04d.%s.json' % (obj['seq'], result))
                if os.path.lexists(taken):
                    raise LedgerError('%s exists: the seq %04d is taken, and a record is never overwritten'
                                      % (os.path.basename(taken), obj['seq']))
            sig = signer.sign(data).encode('ascii')
            tmp = _temp_write(keydir, name + '.sig', sig)
            os.replace(tmp, path + '.sig')   # only a lone .sig of an interrupted write can be here; the record does not exist
            _place_new(_temp_write(keydir, name, data), path)
            _fsync_dir(keydir)
            self._write_head(obj['ledger_seq'], sha, relpath)
        finally:
            os.close(lk)
        return relpath, data, sha

    def _chain_check(self, keydir, obj):
        if obj['seq'] == 0:
            return [] if obj['prev'] is None else ['seq 0 has a prev']
        prev_path = None
        for result in RESULTS:
            p = os.path.join(keydir, '%04d.%s.json' % (obj['seq'] - 1, result))
            if os.path.lexists(p):
                prev_path = p
        if prev_path is None:
            return ['no record of seq %d to follow' % (obj['seq'] - 1)]
        data = _read_record_file(prev_path)
        if sha256(data) != obj['prev']:
            return ['prev is not the sha256 of the record of seq %d' % (obj['seq'] - 1)]
        return chain_problems(obj, strict_load(data))


def _safe_relpath(rel):
    parts = rel.split('/')
    return (len(parts) == 5 and OID_RE.fullmatch(parts[0]) is not None and (parts[1] == 'root' or OID_RE.fullmatch(parts[1]))
            and HEX64_RE.fullmatch(parts[2]) is not None and ENV_RE.fullmatch(parts[3]) is not None
            and REC_NAME_RE.fullmatch(parts[4]) is not None)


# ---- the ledger audit (spec 11.5) ----------------------------------------------------------------------------------------------------

def audit(ledger_root):
    """The ledger chain of the ledger at ledger_root (the directory holding check-record-1/) -> ([why] of every break, the number of
    records). Every ledger_seq is unique and they run from 0 to HEAD's with no gap; every ledger_prev names the record one lower;
    HEAD names the record with the highest ledger_seq, with its sha256."""
    base = os.path.join(ledger_root, 'check-record-1')
    if not os.path.isdir(base):
        return [], 0
    broken, recs = [], []
    for rel, path in _record_files(base):
        try:
            data = _read_record_file(path)
            ls, lp = _ledger_fields(data)
        except (OSError, ValueError, RecursionError, KeyError, TypeError) as e:
            broken.append('%s: its ledger_seq and ledger_prev cannot be read (%s)' % (rel, e))
            continue
        recs.append((ls, lp, sha256(data), rel))
    by_seq = {}
    for r in recs:
        by_seq.setdefault(r[0], []).append(r)
    for ls in sorted(by_seq):
        if len(by_seq[ls]) > 1:
            broken.append('ledger_seq %d is held by %s' % (ls, ', '.join(r[3] for r in by_seq[ls])))
    top = max(by_seq) if by_seq else None
    if top is not None:
        gaps = [n for n in range(top + 1) if n not in by_seq]
        if gaps:
            broken.append('no record has ledger_seq %s' % ', '.join(str(n) for n in gaps[:10]))
    for ls, lp, _, rel in recs:
        if ls == 0:
            if lp is not None:
                broken.append('%s: ledger_seq 0 with a ledger_prev' % rel)
        elif lp is None or not any(r[2] == lp for r in by_seq.get(ls - 1, [])):
            broken.append('%s: ledger_prev names no record of ledger_seq %d' % (rel, ls - 1))
    try:
        with open(os.path.join(base, 'HEAD'), 'rb') as f:
            head = f.read(4096).decode('ascii')
    except FileNotFoundError:
        head = None
    except (OSError, UnicodeDecodeError) as e:
        head = ''
        broken.append('HEAD cannot be read (%s)' % e)
    if head is None:
        if recs:
            broken.append('HEAD is absent while the ledger holds records')
    elif head != '' or recs:
        m = HEAD_RE.fullmatch(head)
        if not m:
            broken.append('HEAD is not `LEDGER_SEQ SHA256 PATH`')
        elif not recs:
            broken.append('HEAD names %s, but the ledger holds no record' % m.group(3))
        else:
            hs, hsha, hrel = int(m.group(1)), m.group(2), os.path.normpath(m.group(3))
            if hs != top or not any(r[2] == hsha and r[3] == hrel for r in by_seq.get(top, [])):
                broken.append('HEAD (%d %s) is not the record with the highest ledger_seq (%d)' % (hs, m.group(3), top))
    return broken, len(recs)


# ---- the mirror and CI acceptance (spec 11.4) ----------------------------------------------------------------------------------------

class Mirror:
    """The tree of a record ref commit (spec 9.3), from {path: bytes, or None for an entry that is not a regular blob}:
    .keys {(base, digest, env): {principal: {name: Entry}}}, .records {sha256: bytes} and .stray, the paths outside the layout."""

    def __init__(self, files):
        self.keys, self.records, self.stray = {}, {}, []
        for path in sorted(files):
            data = files[path]
            parts = path.split('/')
            if (data is None or len(parts) != 5 or not (parts[0] == 'root' or OID_RE.fullmatch(parts[0]))
                    or not HEX64_RE.fullmatch(parts[1]) or not ENV_RE.fullmatch(parts[2]) or not PRINCIPAL_RE.fullmatch(parts[3])):
                self.stray.append(path)
                continue
            base, digest, env, principal, name = parts
            data = bytes(data)
            self.keys.setdefault((base, digest, env), {}).setdefault(principal, {})[name] = Entry(name, True, lambda d=data: d)
            if REC_NAME_RE.fullmatch(name):
                self.records[sha256(data)] = data


PLACE = ('the tree', 'the base', 'the checks digest', 'the env', 'the signer', 'the seq', 'the result')


def _misplaced_record(data, place):
    """Why the bytes DATA are no record of PLACE (the values of PLACE's names, the base as `root` or an oid), or None."""
    if len(data) > MAX_RECORD:
        return 'it is larger than %d bytes' % MAX_RECORD
    try:
        obj = strict_load(data)
        if canonical(obj) != data:
            return 'it is not the canonical JSON of its own parse'
    except (ValueError, RecursionError) as e:
        return 'it is not canonical JSON (%s)' % e
    problems = record_problems(obj, sha256(data))
    if problems:
        return '; '.join(problems)
    key = obj['key']
    says = (key['tree'], key['base'] or 'root', key['checks_digest'], key['env'], obj['runner']['signer'], obj['seq'], obj['result'])
    wrong = ['%s %s, not %s' % (what, a, b) for what, a, b in zip(PLACE, says, place) if a != b]
    return 'it says ' + ', '.join(wrong) if wrong else None


def misplaced(mirror, tree):
    """[(path, why)] of the files of the mirror of TREE that do not belong where they lie (ERRATA.md E4). No signature is looked at:
    tree_prev fixes the bytes of a record, so one that was moved out of sight still says where it belongs."""
    out = []
    for (base, digest, env), principals in sorted(mirror.keys.items()):
        for principal, entries in sorted(principals.items()):
            for name in sorted(entries):
                m = REC_NAME_RE.fullmatch(name)
                if m:
                    why = _misplaced_record(entries[name].read(), (tree, base, digest, env, principal, int(m.group(1)), m.group(2)))
                elif not SIG_NAME_RE.fullmatch(name):
                    why = 'its name is not that of a record or of a signature'
                else:
                    why = None if name[:-len('.sig')] in entries else 'the record it signs is not beside it'
                if why:
                    out.append(('/'.join((base, digest, env, principal, name)), why))
    return out


def _tree_prev(data):
    try:
        tp = strict_load(data)['tree_prev']
        return tp if tp is None or is_hex64(tp) else 'bad'
    except (ValueError, RecursionError, KeyError, TypeError):
        return 'bad'


def first_root(history, load=None):
    """Spec 11.4 item 8: the first root of a record ref -> its sha256, or None when there is none. history: for each commit of the
    ref's first-parent history, oldest first, {path: token} of its record files, the token None for a blob that cannot exist;
    load(token) -> bytes (default: the token is the bytes). The first commit that adds any record decides:
    the one root it adds, or no first root when it adds none, several or a None."""
    load = load or (lambda t: t)
    prev = set()
    for files in history:
        cur = set(files.items())
        added = cur - prev
        if added:
            if any(token is None for _, token in added):
                return None
            roots = []
            for _, token in added:
                data = load(token)
                if _tree_prev(data) is None:
                    roots.append(sha256(data))
            return roots[0] if len(roots) == 1 else None
        prev = cur
    return None


def late_check(mirror, first):
    """sha256 -> why, for a pass whose tree_prev chain (followed until a root) does not end at the first root."""
    def late(sha):
        seen, cur = set(), sha
        while True:
            if cur in seen:
                return 'its tree_prev chain loops'
            seen.add(cur)
            data = mirror.records.get(cur)
            if data is None:
                return 'its tree_prev chain names a record that is not in the mirror'
            tp = _tree_prev(data)
            if tp == 'bad':
                return 'its tree_prev chain passes an unreadable record'
            if tp is None:
                return None if cur == first else 'it descends from a late root (spec 11.4 item 8)'
            cur = tp
    return late


def mirror_key_verdict(mirror, tree, mkey, trust, objects, late=None, require_objects=True, checks=None):
    """Spec 11.4: the mirror verdict of one key path (base or 'root', digest, env) -> (word, {principal: KeyResult}): fail if any
    principal's verdict is fail, else invalid, else pass, else none. No lock: an unfinished pending record is a dead run."""
    base, digest, env = mkey
    key = Key(tree, None if base == 'root' else base, digest, env)
    results = {}
    for principal, entries in sorted(mirror.keys.get(tuple(mkey), {}).items()):
        ctx = Ctx(trust, key, objects=objects, require_objects=require_objects, checks=checks, lock='free', principal=principal, late=late)
        results[principal] = verify_keydir(entries, ctx)
    words = {r.verdict for r in results.values()}
    for w in ('fail', 'invalid', 'pass'):
        if w in words:
            return w, results
    return 'none', results


def principal_audit(mirror):
    """The audit CI SHOULD run per principal over the records it fetched: two records of one principal with one ledger_seq, or a
    record whose ledger_prev is not the one record of the same principal one lower. Warnings only: records of other trees live under
    other refs, so gaps are expected."""
    warn, by = [], {}
    for sha, data in mirror.records.items():
        try:
            obj = strict_load(data)
            ls, signer = obj['ledger_seq'], obj['runner']['signer']
            if _is_int(ls) and _match(PRINCIPAL_RE, signer):   # misplaced() rejects the others
                by.setdefault(signer, {}).setdefault(ls, []).append((obj['ledger_prev'], sha))
        except (ValueError, RecursionError, KeyError, TypeError):
            continue
    for principal, seqs in sorted(by.items()):
        for ls, rs in sorted(seqs.items()):
            if len(rs) > 1:
                warn.append('%s: %d records with ledger_seq %d' % (principal, len(rs), ls))
            below = seqs.get(ls - 1)
            for lp, _ in rs:
                if below and len(below) == 1 and lp != below[0][1]:
                    warn.append('%s: the record of ledger_seq %d does not name the one of %d' % (principal, ls, ls - 1))
    return warn


class CiResult:
    """.evidence: a reason is a fail, or a record that is missing from the ref: what a pusher must not keep to itself."""

    def __init__(self, verdict, reasons, notes=(), warnings=(), evidence=False):
        self.verdict, self.reasons, self.notes, self.warnings = verdict, list(reasons), list(notes), list(warnings)
        self.evidence = evidence
        self.accepted = not self.reasons

    def lines(self, tree, base, digest, env):
        out = ['reject: %s' % r for r in self.reasons]
        return out + ['ci %s verdict=%s tree=%s base=%s digest=%s env=%s' % ('accepted' if self.accepted else 'rejected', self.verdict,
                                                                             tree, base or 'root', digest, env)]


def ci_accept(tree, parents, target, trust, digest, env, mirror, first, objects, *, broken, merges, checks=None):
    """Spec 11.4 items 1 to 8 for a commit of tree `tree` and parents `parents`: target is the trusted revision, trust its Trust or the
    TrustError it gave, mirror the Mirror of the record ref or None, first its first root (first_root), objects the subject lookup (the
    subjects must be present), broken and merges what GitRepo.broken_trust and record_merges say, checks as Ctx takes it:
    the digest covers the bytes of the file, not the steps a record names. -> CiResult."""
    if objects is None:
        raise UsageError('CI checks the subject commits: it needs the objects (spec 11.4)')
    reasons, notes = [], []
    first_parent = parents[0] if parents else None
    base = first_parent or 'root'
    if target is None:
        return CiResult('none', ['there is no trusted revision, and CI uses no override (spec 10.3)'])
    if broken:
        reasons.append("the commit's own tree has a .check-record entry and no valid trust set (%s): no commit on it could be gated" % broken)
    if not isinstance(trust, Trust):
        return CiResult('none', reasons + ['item 1: the trusted revision %s holds no valid trust set (%s); only the bootstrap rule can accept'
                                 % (target, trust)])
    if first_parent != target:
        reasons.append("item 2: the commit's first parent %s is not the target %s" % (first_parent, target))
    if env not in trust.envs:
        reasons.append('item 3: the env %s is not in the trusted envs' % env)
    if mirror is None:
        return CiResult('none', reasons + ['item 4: there is no record ref for the tree %s' % tree])
    if mirror.stray:   # a path is the pusher's data: ascii() keeps a newline in it from starting a line of the output
        reasons.append('the mirror holds paths outside the layout of spec 9.3, or that are no ordinary file: %s' % ', '.join(ascii(p) for p in mirror.stray[:5]))
    astray = misplaced(mirror, tree)
    reasons += ['the mirror file %s does not belong at its place: %s' % (ascii(p), why) for p, why in astray[:5]]
    if len(astray) > 5:
        reasons.append('%d more mirror files do not belong at their place' % (len(astray) - 5))
    if merges:
        reasons.append('the history of the record ref holds a commit with more than one parent: %s' % ', '.join(merges[:5]))
    if mirror.records and first is None:
        reasons.append('item 8: the record ref has no first root, so no pass of it counts: the first commit of its history that adds a '
                       'record adds no root, several, or an entry that cannot be read, or a commit of the history holds a directory '
                       'with the all-zero id')
    late = late_check(mirror, first)
    word, results = mirror_key_verdict(mirror, tree, (base, digest, env), trust, objects, late, checks=checks)
    for principal, res in sorted(results.items()):
        for r in res.records:
            if not r.valid:
                notes.append('%s/%s: %s' % (principal, r.name, '; '.join(r.problems)))
    evidence = word == 'fail'
    if word != 'pass':
        reasons.append('item 4: the mirror verdict of the key is %s' % word)
    else:
        deciding = []
        for principal, res in sorted(results.items()):   # item 5: one principal's pass and its own pending record
            if res.verdict != 'pass':
                continue
            pend = res.pending_of(res.last)
            if res.last.obj['runner']['sandbox']['id'] != 'none' and pend is not None \
                    and pend.obj['runner']['sandbox']['id'] != 'none':
                deciding.append(principal)
        if not deciding:
            reasons.append('item 5: no principal has a deciding pass and pending record under a sandbox profile other than none')
    for (b, d, e) in sorted(mirror.keys):   # item 6, the any-digest refusal on the mirror
        if b == base and e == env and d != digest:
            w, _ = mirror_key_verdict(mirror, tree, (b, d, e), trust, objects, late)
            if w in ('fail', 'invalid'):
                evidence = evidence or w == 'fail'
                reasons.append('item 6: the checks digest %s of the same tree, base and env has the mirror verdict %s' % (d, w))
    for sha, data in sorted(mirror.records.items()):   # item 7, tree chain presence
        tp = _tree_prev(data)
        if tp not in (None, 'bad') and tp not in mirror.records:
            evidence = True
            reasons.append('item 7: the record %s names in tree_prev the record %s, which is not in the mirror' % (sha, tp))
    return CiResult(word, reasons, notes, principal_audit(mirror), evidence)


# ---- gc-subjects (spec 13.1) ---------------------------------------------------------------------------------------------------------

def ending_record(ledger_root, tree, run_id, commit):
    """Spec 13.1 step 2: the relpath of a record of `tree`, under any key, whose run_id is run_id, whose subject.commit is commit and
    whose result is pass, fail or aborted, and whose bytes are canonical JSON with the fields of spec 8; None when there is none."""
    if not _match(OID_RE, tree) or not _match(RUN_ID_RE, run_id):
        return None
    base = os.path.join(ledger_root, 'check-record-1')
    for rel, path in _record_files(os.path.join(base, tree), 3):
        if REC_NAME_RE.fullmatch(os.path.basename(rel)).group(2) == 'pending':
            continue
        try:
            data = _read_record_file(path)
            obj = strict_load(data)
            if canonical(obj) != data or record_problems(obj, sha256(data)):
                continue
        except (OSError, ValueError, RecursionError):
            continue
        if obj['run_id'] == run_id and obj['subject']['commit'] == commit and obj['result'] in ('pass', 'fail', 'aborted') \
                and obj['key']['tree'] == tree:
            return os.path.join(tree, rel)
    return None


def status_line(word, key=None):
    """The last line of run, check and merge (spec 13); the key fields read `-` before a key is known."""
    if key is None:
        return 'check-record/1 %s tree=- base=- digest=- env=-' % word
    return 'check-record/1 %s tree=%s base=%s digest=%s env=%s' % (word, key[0], key[1] or 'root', key[2], key[3])


# ---- git, read only ------------------------------------------------------------------------------------------------------------------

class GitRepo:
    """Read-only access to a repository's objects: every call has -c core.hooksPath=/dev/null and runs with every GIT_* variable
    removed (spec 6.2), with an argument list and a timeout. Every call has --no-replace-objects (whatever the caller's environment
    held, as GIT_NO_REPLACE_OBJECTS is one of the variables removed): a replace ref refs/replace/C never makes git read another
    commit, tree or blob for C, and a key, a subject, a trust set and a mirror are always read from the objects as stored. A graft
    file changes the parents git reads for a commit whatever that setting says; graft_file() finds one, and the gate (lib/gate.py)
    and ci() refuse a repository that has one."""

    TIMEOUT = 60

    def __init__(self, path):
        self.path = path
        self._fmt = None

    def run(self, *args, data=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env['LC_ALL'] = 'C'
        try:
            p = subprocess.run(['git', '-C', self.path, '--no-replace-objects', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false']
                               + list(args),
                               input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=self.TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, b'', str(e).encode()
        return p.returncode, p.stdout, p.stderr

    def graft_file(self):
        """The repository's graft file (git rev-parse --git-path info/grafts: the common git directory's, as no GIT_GRAFT_FILE reaches
        git) when it is there and is not an empty regular file, else None. UsageError when its place cannot be read."""
        rc, out, err = self.run('rev-parse', '--path-format=absolute', '--git-path', 'info/grafts')
        path = out.decode('utf-8', 'surrogateescape').strip()
        if rc != 0 or not path:
            raise UsageError('where the graft file of %s is cannot be read: %s' % (self.path, err.decode(errors='replace').strip()
                                                                                    or 'exit status %d' % rc))
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return None
        except OSError:
            return path
        return None if stat.S_ISREG(st.st_mode) and st.st_size == 0 else path

    def gitlinks(self, rev):
        """The paths of the gitlinks (mode 160000: a submodule's commit) in the whole tree of REV (a commit or a tree), in tree order.
        UsageError when the tree cannot be listed."""
        return [path for mode, typ, oid, path in self._ls_tree(rev) if mode == '160000']

    def object_format(self):
        if self._fmt is None:
            rc, out, _ = self.run('rev-parse', '--show-object-format')
            self._fmt = out.decode().strip() if rc == 0 and out.strip() else 'sha1'
        return self._fmt

    def commit(self, rev):
        """The commit oid REV names, or None."""
        rc, out, _ = self.run('rev-parse', '--verify', '--quiet', '--end-of-options', rev + '^{commit}')
        return out.decode().strip() if rc == 0 else None

    def subject(self, commit):
        """(object_format, tree, parents) of a commit object, or None when there is no such commit (the `objects` of Ctx)."""
        if not _match(OID_RE, commit):
            return None
        rc, out, _ = self.run('cat-file', 'commit', commit)
        if rc != 0:
            return None
        head = out.split(b'\n\n', 1)[0].decode('utf-8', 'replace').split('\n')
        tree = next((ln[5:] for ln in head if ln.startswith('tree ')), None)
        parents = [ln[7:] for ln in head if ln.startswith('parent ')]
        return self.object_format(), tree, parents

    def _ls_tree(self, rev, *paths, recursive=True):
        args = ['ls-tree'] + (['-r'] if recursive else []) + ['-z', '--full-tree', rev] + (['--'] + list(paths) if paths else [])
        rc, out, err = self.run(*args)
        if rc != 0:
            raise UsageError('cannot list the tree of %s: %s' % (rev, err.decode(errors='replace').strip()))
        items = []
        for entry in out.split(b'\0'):
            if entry:
                meta, path = entry.split(b'\t', 1)
                mode, typ, oid = meta.decode().split(' ')
                items.append((mode, typ, oid, path.decode('utf-8', 'surrogateescape')))
        return items

    def _record_tree(self, rev):
        """_ls_tree of the whole tree of a commit of a record ref. git lists nothing at all when a directory has the all-zero id; here
        such a directory is an entry of type tree."""
        try:
            return self._ls_tree(rev)
        except UsageError:
            items, todo = [], [(rev, '')]
            while todo:
                oid, at = todo.pop()
                for mode, typ, o, path in self._ls_tree(oid, recursive=False):
                    if typ == 'tree' and o.strip('0'):
                        todo.append((o, at + path + '/'))
                    else:
                        items.append((mode, typ, o, at + path))
            return items

    def _blobs(self, oids):
        """{oid: bytes} through one `git cat-file --batch`."""
        oids = sorted(set(oids))
        if not oids:
            return {}
        rc, out, err = self.run('cat-file', '--batch', data=''.join(o + '\n' for o in oids).encode())
        if rc != 0:
            raise UsageError('cannot read blobs: %s' % err.decode(errors='replace').strip())
        res, i = {}, 0
        for o in oids:
            nl = out.index(b'\n', i)
            hdr = out[i:nl].decode().split(' ')
            if len(hdr) != 3 or hdr[1] != 'blob':
                raise UsageError('cannot read the blob %s' % o)
            n = int(hdr[2])
            res[o] = out[nl + 1:nl + 1 + n]
            i = nl + 1 + n + 1
        return res

    def trust(self, rev):
        """The trust set of REV's tree (spec 10.3); a link or a non-blob entry is refused. TrustError."""
        if self.commit(rev) is None:
            raise TrustError('the trusted revision %s is not a commit' % rev)
        files = {name: None for name in TRUST_FILES}
        items = self._ls_tree(rev, *['.check-record/' + n for n in TRUST_FILES])
        for mode, typ, oid, path in items:
            if typ != 'blob' or mode not in ('100644', '100755'):
                raise TrustError('%s:%s is not a regular file' % (rev, path))
        blobs = self._blobs(oid for _, _, oid, _ in items)
        for _, _, oid, path in items:
            files[path.split('/', 1)[1]] = blobs[oid]
        return Trust(files)

    def tree_files(self, rev):
        """{path: bytes, or None for an entry that is not a regular blob or has the all-zero id, which names no object} of REV's whole tree."""
        items = [(path, oid if typ == 'blob' and mode in ('100644', '100755') and oid.strip('0') else None)
                 for mode, typ, oid, path in self._record_tree(rev)]
        blobs = self._blobs(oid for _, oid in items if oid)
        return {path: blobs[oid] if oid else None for path, oid in items}

    def mirror(self, rev):
        return Mirror(self.tree_files(rev))

    def broken_trust(self, rev):
        """Why REV has a .check-record entry and no valid trust set, or None."""
        if not self._ls_tree(rev, '.check-record', recursive=False):
            return None
        try:
            self.trust(rev).close()
        except TrustError as e:
            return str(e)
        return None

    def record_history(self, rev):
        """The first-parent history of the record ref REV, oldest first; UsageError when it is not whole."""
        rc, out, err = self.run('rev-list', '--first-parent', '--reverse', rev)
        if rc != 0:
            raise UsageError('cannot read the history of %s: %s' % (rev, err.decode(errors='replace').strip()))
        commits = out.decode().split()
        if commits and self.subject(commits[0])[2]:
            raise UsageError('the history of %s is incomplete (a shallow fetch): its oldest commit names a parent' % rev)
        return commits

    def record_merges(self, rev):
        """The commits of the record ref REV with more than one parent; with none, the first-parent history is the whole one."""
        return [c for c in self.record_history(rev) if len(self.subject(c)[2]) > 1]

    def first_root(self, rev):
        """The first root of the record ref REV (spec 11.4 item 8), from its whole first-parent history."""
        trees = [self._record_tree(c) for c in self.record_history(rev)]
        if any(typ == 'tree' for items in trees for _, typ, _, _ in items):   # what such a commit added cannot be known
            return None
        history = [{path: oid if oid.strip('0') else None for mode, typ, oid, path in items
                    if typ == 'blob' and len(path.split('/')) == 5 and REC_NAME_RE.fullmatch(path.rsplit('/', 1)[1])} for items in trees]
        cache = {}

        def load(oid):
            if oid not in cache:
                cache.update(self._blobs([oid]))
            return cache[oid]
        return first_root(history, load)

    def ci(self, commit, digest, env, target, ref=None, checks=None):
        """CI acceptance (spec 11.4) of COMMIT against the record ref (default refs/check-record/1/<tree>) as this repository holds
        it -> (CiResult, tree, base). The trust set is read from target, the head of the target branch before the push or, for a pull request,
        the present head of its target branch, never from the commit's own parent: a push of two commits could then bring its own signer."""
        if not target:
            raise UsageError('CI needs the target: the trust set is read there, not from the parent of the commit it judges')
        g = self.graft_file()
        if g:
            raise UsageError('%s has a graft file that is not empty (%s): a graft changes the parents git reads for a commit, so no '
                             'commit of it is accepted' % (self.path, g))
        c = self.commit(commit)
        if c is None:
            raise UsageError('%s is not a commit' % commit)
        if not is_hex64(digest) or not _match(ENV_RE, env):
            raise UsageError('a CI key needs a hex64 digest and an env id')
        _, tree, parents = self.subject(c)
        first_parent = parents[0] if parents else None
        tgt = self.commit(target)
        if tgt is None:
            raise UsageError('the target %s is not a commit' % target)
        try:
            trust = self.trust(tgt)
        except TrustError as e:
            trust = e
        tip = self.commit(ref or 'refs/check-record/1/%s' % tree)
        mirror = self.mirror(tip) if tip else None
        first = self.first_root(tip) if tip else None
        try:
            return ci_accept(tree, parents, tgt, trust, digest, env, mirror, first, self.subject, broken=self.broken_trust(c),
                             merges=self.record_merges(tip) if tip else [], checks=checks), tree, first_parent
        finally:
            if isinstance(trust, Trust):
                trust.close()
