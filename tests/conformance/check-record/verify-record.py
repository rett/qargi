#!/usr/bin/env python3
"""The reference verifier of check-record/1: an independent reading of the frozen spec, used by the conformance suite to check
every record an implementation writes. It imports nothing of qargi (it must not cross-check qargi with qargi's own code): the
standard library, plus ssh-keygen and git, each run with an argument list and a timeout.

Usage:
  verify-record.py key   [KEYDIR] [--ledger L --tree T --base B|root --digest D --env E] (--trust DIR | --repo R [--trust-rev REV])
                         [--repo R] [--require-objects] [--checks FILE [--pin FILE]...] [--no-lock] [--expect WORD]
  verify-record.py audit LEDGER
  verify-record.py ci    --repo R --commit C --target T --require-objects [--ref REF] (--digest D | --checks FILE [--pin FILE]...)
                         [--env E]
  verify-record.py bootstrap --repo R --commit C --target T --owner-signers FILE
                         [--policy qargi-owner --principal P --application A [--pins PINS]]

key (spec 11.1, 11.2): verifies every record file of one key directory and prints its verdict. KEYDIR is
LEDGER/check-record-1/<tree>/<base or root>/<digest>/<env>; with --ledger and the four key values it is built from them. The trust
set is read from --trust DIR, or else from the key's base commit in --repo (--trust-rev REV names another revision). --repo also
gives the objects (item 9): a subject commit that is not in the repository is not checked unless --require-objects is given.
--checks and --pin give the checks file and the pins (item 10). The key lock is tested without waiting and without creating it;
--no-lock treats the lock as free, as CI does. Output: one line per record (`ok NAME` or `invalid NAME: why`), one line per
unexpected name, then `verdict WORD`. Exit 0 when the directory holds no invalid record, unexpected name or repeated seq
(whatever the verdict), 1 otherwise; with --expect WORD, exit 0 only when the verdict is WORD. Exit 2: usage, or a trust set
that is missing or invalid.

Every mode reads --repo without replacement objects; a graft file that is not empty is exit 2.

audit (spec 11.5): checks the ledger chain of LEDGER (the directory that holds check-record-1/). Prints `audit intact N` or one
`broken: why` line per problem and `audit broken N`. Exit 0 intact, 1 broken, 2 usage.

ci (spec 11.4, items 1 to 8): decides whether CI accepts commit C. The trust set is read from --target, the head of the target
branch before the push or, for a pull request, the present head of its target branch (never an override). The decision holds for C on that
target alone: the branch moves from T to exactly C, or it is void. The record ref (--ref, default
refs/check-record/1/<tree of C>) is read from --repo with its first-parent history, which item 8 (late roots) needs. --env (default none) comes from
the project, not from trying the listed ones. Prints `reject: why` lines, then `ci accepted|rejected
verdict=WORD tree=... base=... digest=... env=...` where WORD is the key's mirror verdict. Exit 0 accepted, 1 rejected, 2 usage.
--target and --require-objects are required, and what is refused beyond items 1 to 8 is in ERRATA.md E4. With --digest a trusted signer's
record is taken at its word for the steps that ran.

bootstrap (spec 10.4): decides whether commit C lands under the owner-signed bootstrap rule. FILE is the owner signers file
(an ssh allowed signers file, held outside the repository); C's signature must be an SSH signature (namespace git) of one of
its keys, and C's one parent must be --target (ERRATA.md E4). Prints `bootstrap accepted` or `bootstrap rejected: why`. Exit 0 accepted, 1 rejected, 2 usage.

bootstrap --policy qargi-owner (ERRATA.md E2; not part of the spec, which the mode without --policy reads unchanged): items 1 and 2
as above, and item 3 under qargi's owner rules. The commit is named by its full object id; its bytes are hashed again (bytes that
are not the object C are exit 2). The signature must be by one fixed
principal P (no loop over the principals the file lists), in namespace git, from a key of one of three types: sk-ssh-ed25519@openssh.com
or sk-ecdsa-sha2-nistp256@openssh.com with the application A and the flags touch and PIN (flags & 0x05 == 0x05), or a software
ssh-ed25519 key (no flags; the accepted line says `software key: no touch or PIN`). FILE must hold only lines of the grammar of
E2, and none of its keys may be a key of the commit's allowed_signers. The
signature is parsed whole (every length bounded, every level consumed) before ssh-keygen verifies the same bytes at the current
time. A refusal is `bootstrap rejected: item 3: policy qargi-owner: CODE: why` (CODE as in qargi's owner_sig.py); acceptance is
`bootstrap accepted signer=P policy=qargi-owner type=T key=SHA256:... flags=0xNN|none signers=sha256:... (what the flags say)`.

bootstrap --policy qargi-owner --pins PINS (rev 3 D9): PINS lists commits the owner has pinned, one full commit id per line in the
repository's object format (40 hex digits for sha1, 64 for sha256, lower case); blank lines are ignored. An abbreviated id, an id of the
other object format, a pattern or any other text in PINS is exit 2, and so is --pins without --policy. Items 1 and 2 apply as above.
Item 3 is met when C (its id computed again from its bytes) is listed in PINS: the
signature is then not checked, and acceptance is `bootstrap accepted pinned=C policy=qargi-owner pins=sha256:...` (the sha256 of
PINS). A commit that is not listed is decided by its signature, as without --pins; a pin of another commit changes nothing for it.

Where the spec leaves a choice to the verifier, this one is strict: a record must also be consistent with its own definitions
(the digest of its checks, its base and the subject's first parent, the shell string, the ignored entries of a pass under the
declared paths), and a mirror that holds anything outside the layout of spec 9.3 is rejected."""
import argparse
import base64
import datetime
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

SCHEMA = 'check-record/1'
NAMESPACE = 'check-record/1'
MAX_RECORD = 1048576
MAX_SIG = 2048
TIMEOUT = 60
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
TRUST_FILES = ('allowed_signers', 'sandbox_profiles', 'envs')

HEX64 = re.compile(r'[0-9a-f]{64}\Z')
OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
RUN_ID = re.compile(r'[0-9a-f]{32}\Z')
ENV = re.compile(r'(?!\.\.?\Z)[A-Za-z0-9._-]{1,64}\Z')   # not `.` or `..`: an env id is a directory name
PROFILE_ID = re.compile(r'[A-Za-z0-9._-]{1,64}\Z')
PIN_NAME = re.compile(r'[A-Za-z0-9._-]{1,128}\Z')
STEP_NAME = re.compile(r'[A-Za-z0-9._-]{1,64}\Z')
COMMAND = re.compile(r'[\x21-\x7e][\x20-\x7e]*\Z')
PRINCIPAL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}\Z')
TOOL = re.compile(r'[\x21-\x2e\x30-\x7e]+/[\x21-\x7e]+\Z')
HOST = re.compile(r'[\x21-\x7e]+\Z')
STAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z')
REC_NAME = re.compile(r'([0-9]{4})\.(pending|pass|fail|aborted)\.json\Z')
SIG_NAME = re.compile(r'[0-9]{4}\.(?:pending|pass|fail|aborted)\.json\.sig\Z')
SIG_ARMOR = re.compile(rb'-----BEGIN SSH SIGNATURE-----\n(?:[A-Za-z0-9+/=]+\n)+-----END SSH SIGNATURE-----\n?\Z')
HEAD_LINE = re.compile(r'(0|[1-9][0-9]*) ([0-9a-f]{64}) (\S+)\n\Z')
SIGNER_LINE = re.compile(r'(\S+) namespaces="check-record/1" ssh-ed25519 ([A-Za-z0-9+/=]+)\Z')
PROFILE_LINE = re.compile(r'(\S+) (\S+)\Z')

FIELDS = {'schema', 'seq', 'prev', 'ledger_seq', 'ledger_prev', 'tree_prev', 'run_id', 'result', 'key', 'subject', 'checks',
          'steps', 'failed_step', 'reason', 'ignored', 'runner', 'started', 'ended', 'log'}
RESULTS = ('pending', 'pass', 'fail', 'aborted')
STEP_REASONS = ('no-containment', 'exit', 'left-processes', 'worktree-changed', 'ignored-outside', 'ignored-special',
                'repo-changed', 'error')
SHELLS = ('bash -e -o pipefail -c', 'sh -e -c')


class Usage(Exception):
    """A call or a configuration this verifier cannot work with: exit 2."""


class TrustError(Usage):
    """A trust set that is missing or invalid at the trusted revision."""


# ---------------------------------------------------------------------------------------------------------------- canonical JSON

def canonical(obj):
    """Spec 7: keys sorted, `,` and `:` with no whitespace, ASCII only, integers only, no trailing newline."""
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError('repeated key %r' % k)
        out[k] = v
    return out


def _no_float(s):
    raise ValueError('a number that is not an integer: %s' % s)


def strict_load(data):
    """The parse of a canonical JSON file: ASCII, no repeated key, integers only. Raises ValueError."""
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise ValueError('a byte outside ASCII')
    try:
        return json.loads(text, object_pairs_hook=_no_dups, parse_float=_no_float, parse_constant=_no_float)
    except RecursionError:
        raise ValueError('nested too deep')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def is_int(v):
    return type(v) is int


def is_str(v):
    return type(v) is str


def is_hex64(v):
    return is_str(v) and HEX64.match(v) is not None


def is_oid(v, width=None):
    return is_str(v) and OID.match(v) is not None and (width is None or len(v) == width)


def checks_digest(file_sha, pins):
    """Spec 5: the sha256 of the canonical bytes of {file_sha256, pins (sorted by name), schema}."""
    pins = sorted(({'name': n, 'sha256': s} for n, s in pins), key=lambda p: p['name'].encode())
    return sha256(canonical({'file_sha256': file_sha, 'pins': pins, 'schema': SCHEMA}))


def ignored_path_ok(p):
    """Spec 4.2: the path of an `!ignored` line."""
    return (is_str(p) and re.match(r'[\x21-\x7e]+\Z', p) is not None and not p.startswith('/') and '..' not in p
            and '//' not in p and not any(c in p for c in '*?[\\') and p != '.' and not p.startswith('./'))


def covered(entry, declared):
    """Spec 6.5 item 4."""
    for d in declared:
        d = d.rstrip('/')
        if entry == d or entry.startswith(d + '/'):
            return True
    return False


# ---------------------------------------------------------------------------------------------------------------- tools

def _env():
    """The environment of every tool call: no GIT_* variable, no agent socket, no user or system git configuration."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k not in ('SSH_AUTH_SOCK', 'SSH_AGENT_PID')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', LC_ALL='C')
    return env


def run(argv, data=None):
    try:
        p = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, b'', str(e).encode()
    return p.returncode, p.stdout, p.stderr


class Git:
    """Read-only access to a repository's objects as they are stored (ERRATA.md E4): replacement objects are off in every call, and
    a repository whose graft file is not empty is a Usage error, since a graft changes the parents git reads whatever that option says."""

    def __init__(self, repo):
        if not shutil.which('git'):
            raise Usage('git is not installed')
        self.repo = repo
        self.blobs = {}
        rc, out, err = self.run('rev-parse', '--git-dir')
        if rc != 0:
            raise Usage('%s is not a git repository: %s' % (repo, err.decode(errors='replace').strip()))
        rc, out, _ = self.run('rev-parse', '--show-object-format')
        self.format = out.decode().strip() if rc == 0 and out.strip() else 'sha1'
        rc, out, err = self.run('rev-parse', '--path-format=absolute', '--git-path', 'info/grafts')
        grafts = os.fsdecode(out).rstrip('\n')
        if rc != 0 or not grafts:
            raise Usage('cannot find the graft file of %s: %s' % (repo, err.decode(errors='replace').strip()))
        try:
            st = os.lstat(grafts)
        except FileNotFoundError:
            return
        except OSError as e:
            raise Usage('cannot read the graft file %s: %s' % (grafts, e.strerror))
        if not stat.S_ISREG(st.st_mode) or st.st_size:
            raise Usage("%s has a graft file that is not empty (%s): the history it shows is not the objects' own" % (repo, grafts))

    def run(self, *args, data=None):
        return run(['git', '--no-replace-objects', '-C', self.repo, '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false'] + list(args), data)

    def commit(self, rev):
        """The commit oid REV names, or None."""
        rc, out, _ = self.run('rev-parse', '--verify', '--quiet', '--end-of-options', rev + '^{commit}')
        return out.decode().strip() if rc == 0 else None

    def has_commit(self, oid):
        rc, out, _ = self.run('cat-file', '-t', oid)
        return rc == 0 and out.strip() == b'commit'

    def raw_commit(self, oid):
        rc, out, _ = self.run('cat-file', 'commit', oid)
        if rc != 0:
            raise Usage('cannot read commit %s' % oid)
        return out

    def tree_of(self, oid):
        rc, out, _ = self.run('rev-parse', '--verify', '--quiet', oid + '^{tree}')
        return out.decode().strip() if rc == 0 else None

    def parents(self, oid):
        """The parents of a commit, in order, from its object."""
        head = self.raw_commit(oid).split(b'\n\n', 1)[0]
        return [line[7:].decode() for line in head.split(b'\n') if line.startswith(b'parent ')]

    def ls_tree(self, rev, *paths, recursive=True):
        """[(mode, type, oid, path)] of REV's tree (under PATHS)."""
        args = ['ls-tree', '-z', '--full-tree'] + (['-r'] if recursive else []) + [rev]
        if paths:
            args += ['--'] + list(paths)
        rc, out, err = self.run(*args)
        if rc != 0:
            raise Usage('cannot list the tree of %s: %s' % (rev, err.decode(errors='replace').strip()))
        items = []
        for rec in out.split(b'\0'):
            if not rec:
                continue
            meta, path = rec.split(b'\t', 1)
            mode, typ, oid = meta.decode().split(' ')
            items.append((mode, typ, oid, path.decode('utf-8', errors='surrogateescape')))
        return items

    def record_tree(self, rev):
        """ls_tree of a commit of a record ref; a directory with the all-zero id, at which git lists nothing, is an entry of type tree."""
        try:
            return self.ls_tree(rev)
        except Usage:
            items, todo = [], [(rev, '')]
            while todo:
                oid, at = todo.pop()
                for mode, typ, o, path in self.ls_tree(oid, recursive=False):
                    if typ == 'tree' and o.strip('0'):
                        todo.append((o, at + path + '/'))
                    else:
                        items.append((mode, typ, o, at + path))
            return items

    def blob(self, oid):
        if oid not in self.blobs:
            rc, out, err = self.run('cat-file', 'blob', oid)
            if rc != 0:
                raise Usage('cannot read blob %s: %s' % (oid, err.decode(errors='replace').strip()))
            self.blobs[oid] = out
        return self.blobs[oid]

    def first_parent_history(self, rev):
        """The first-parent history of REV, oldest first; Usage when it cannot be read whole."""
        rc, out, err = self.run('rev-list', '--first-parent', '--reverse', rev)
        if rc != 0:
            raise Usage('cannot read the history of %s: %s' % (rev, err.decode(errors='replace').strip()))
        commits = out.decode().split()
        if commits and self.parents(commits[0]):
            raise Usage('the history of %s is incomplete (a shallow fetch): its oldest commit names a parent' % rev)
        return commits

    def broken_trust(self, rev, workdir):
        """Why REV has a .check-record entry and no valid trust set, or None."""
        if not self.ls_tree(rev, '.check-record', recursive=False):
            return None
        try:
            Trust.from_rev(self, rev, workdir)
        except TrustError as e:
            return str(e)
        return None


class Signers:
    """The trusted allowed signers, as a file ssh-keygen reads, and the signature checks of spec 10.2."""

    def __init__(self, data, workdir):
        self.path = os.path.join(workdir, 'allowed_signers.%d' % id(self))
        with open(self.path, 'wb') as f:
            f.write(data)
        self.workdir = workdir
        self.count = 0

    def check(self, principal, sig, message, namespace=NAMESPACE, exact=True):
        """None when SIG is a valid signature of MESSAGE by PRINCIPAL in NAMESPACE, else why not. EXACT: find-principals must
        print exactly PRINCIPAL (spec 10.2); otherwise PRINCIPAL must be among the principals it prints."""
        if len(sig) > MAX_SIG:
            return 'the signature is larger than %d bytes' % MAX_SIG
        if not SIG_ARMOR.match(sig):
            return 'the signature is not one armored SSH SIGNATURE block'
        if not shutil.which('ssh-keygen'):
            return 'ssh-keygen is not installed'
        self.count += 1
        sp = os.path.join(self.workdir, 'sig.%d' % self.count)
        with open(sp, 'wb') as f:
            f.write(sig)
        try:
            rc, out, _ = run(['ssh-keygen', '-Y', 'find-principals', '-f', self.path, '-s', sp])
            found = out.decode(errors='replace').splitlines()
            if rc != 0 or (found != [principal] if exact else principal not in found):
                return 'find-principals gives %s, not the signer %s' % (found or 'nothing', principal)
            rc, out, err = run(['ssh-keygen', '-Y', 'verify', '-n', namespace, '-I', principal, '-f', self.path, '-s', sp], message)
            if rc != 0:
                return 'the signature does not verify for %s in namespace %s' % (principal, namespace)
        finally:
            os.unlink(sp)
        return None


# ---------------------------------------------------------------------------------------------------------------- trust set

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


def parse_signers(data):
    out = []
    for line in _trust_lines('allowed_signers', data):
        m = SIGNER_LINE.match(line)
        if not m or not PRINCIPAL.match(m.group(1)):
            raise TrustError('.check-record/allowed_signers: %r is not `PRINCIPAL namespaces="check-record/1" ssh-ed25519 KEY`' % line)
        try:
            blob = base64.b64decode(m.group(2), validate=True)
        except ValueError:
            blob = b''
        if blob[:15] != b'\0\0\0\x0bssh-ed25519' or blob[15:19] != b'\0\0\0\x20' or len(blob) != 51:
            raise TrustError('.check-record/allowed_signers: the key of %r is not an ssh-ed25519 public key' % m.group(1))
        out.append(line)
    return out


def parse_profiles(data):
    out = set()
    for line in _trust_lines('sandbox_profiles', data):
        m = PROFILE_LINE.match(line)
        if not m or not PROFILE_ID.match(m.group(1)) or not HEX64.match(m.group(2)):
            raise TrustError('.check-record/sandbox_profiles: %r is not `ID SHA256`' % line)
        if m.group(1) == 'none' and m.group(2) != NONE_SHA:
            raise TrustError('.check-record/sandbox_profiles: `none` is listed with a sha256 that is not the built-in one')
        out.add((m.group(1), m.group(2)))
    return out


def parse_envs(data):
    out = set()
    for line in _trust_lines('envs', data):
        if not ENV.match(line):
            raise TrustError('.check-record/envs: %r is not an env id' % line)
        out.add(line)
    return out


class Trust:
    def __init__(self, files, workdir):
        """FILES: {name: bytes or None} for the three files of spec 10.3. ERRATA.md E4 condition 13 says what each has to list."""
        for name in TRUST_FILES:
            if files.get(name) is None:
                raise TrustError('the trust set has no .check-record/%s' % name)
        signer_lines = parse_signers(files['allowed_signers'])
        self.profiles = parse_profiles(files['sandbox_profiles'])
        self.envs = parse_envs(files['envs'])
        if not signer_lines:
            raise TrustError('.check-record/allowed_signers lists no signer')
        if all(name == 'none' for name, _ in self.profiles):
            raise TrustError('.check-record/sandbox_profiles lists no profile other than none')
        if not self.envs:
            raise TrustError('.check-record/envs lists no env')
        self.signers = Signers(('\n'.join(signer_lines) + '\n').encode(), workdir)

    @classmethod
    def from_dir(cls, d, workdir):
        files = {}
        for name in TRUST_FILES:
            p = os.path.join(d, name)
            try:
                st = os.stat(p)
                if not stat.S_ISREG(st.st_mode):
                    raise TrustError('%s is not a regular file' % p)
                with open(p, 'rb') as f:
                    files[name] = f.read()
            except FileNotFoundError:
                files[name] = None
            except OSError as e:
                raise TrustError('cannot read %s: %s' % (p, e.strerror))
        return cls(files, workdir)

    @classmethod
    def from_rev(cls, git, rev, workdir):
        files = read_trust_files(git, rev)
        return cls(files, workdir)


def read_trust_files(git, rev):
    """{name: bytes or None} of REV's .check-record/ (a link or a non-blob entry is refused)."""
    if git.commit(rev) is None:
        raise TrustError('the trusted revision %s is not a commit' % rev)
    files = {name: None for name in TRUST_FILES}
    for mode, typ, oid, path in git.ls_tree(rev, *['.check-record/' + n for n in TRUST_FILES]):
        name = path.split('/', 1)[1]
        if typ != 'blob' or mode not in ('100644', '100755'):
            raise TrustError('%s:%s is not a regular file' % (rev, path))
        files[name] = git.blob(oid)
    return files


# ---------------------------------------------------------------------------------------------------------------- one record

def _exact(obj, keys):
    return isinstance(obj, dict) and set(obj) == set(keys)


def _stamp_ok(v):
    if not is_str(v) or not STAMP.match(v):
        return False
    try:
        datetime.datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ')
    except ValueError:
        return False
    return True


def record_problems(rec, sha):
    """Spec 8: the fields, their types and the rules that hold within one record (the chain is checked with the directory)."""
    p = []
    if not _exact(rec, FIELDS):
        extra = sorted(set(rec) - FIELDS) if isinstance(rec, dict) else []
        missing = sorted(FIELDS - set(rec)) if isinstance(rec, dict) else sorted(FIELDS)
        return ['the fields are not those of spec 8 (extra %s, missing %s)' % (extra, missing)]
    if rec['schema'] != SCHEMA:
        p.append('schema is not %s' % SCHEMA)
    if not is_int(rec['seq']) or not 0 <= rec['seq'] <= 9999:
        p.append('seq is not an integer from 0 to 9999')
    for f in ('prev', 'ledger_prev', 'tree_prev'):
        if rec[f] is not None and not is_hex64(rec[f]):
            p.append('%s is neither null nor a hex64' % f)
    if not is_int(rec['ledger_seq']) or rec['ledger_seq'] < 0:
        p.append('ledger_seq is not an integer of 0 or more')
    elif (rec['ledger_seq'] == 0) != (rec['ledger_prev'] is None):
        p.append('ledger_seq is 0 but ledger_prev is set, or the reverse')
    if not is_str(rec['run_id']) or not RUN_ID.match(rec['run_id']):
        p.append('run_id is not 32 lowercase hex')
    result = rec['result']
    if result not in RESULTS:
        return p + ['result is not one of %s' % ', '.join(RESULTS)]

    subject = rec['subject']
    width = None
    if not _exact(subject, ('commit', 'parents', 'object_format')) or subject['object_format'] not in ('sha1', 'sha256'):
        p.append('subject is not {commit, parents, object_format}')
        subject = None
    else:
        width = 40 if subject['object_format'] == 'sha1' else 64
        if not is_oid(subject['commit'], width):
            p.append('subject.commit is not an oid of the object format')
        if not isinstance(subject['parents'], list) or not all(is_oid(x, width) for x in subject['parents']):
            p.append('subject.parents is not a list of oids of the object format')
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
        if not is_str(key['env']) or not ENV.match(key['env']):
            p.append('key.env is not an env id')
        if subject is not None:
            first = subject['parents'][0] if subject['parents'] else None
            if key['base'] != first:
                p.append('key.base is not the first parent of the subject (spec 3)')

    checks = rec['checks']
    declared = []
    if not _exact(checks, ('file_sha256', 'pins', 'ignored_paths')):
        p.append('checks is not {file_sha256, pins, ignored_paths}')
    else:
        if not is_hex64(checks['file_sha256']):
            p.append('checks.file_sha256 is not a hex64')
        pins = checks['pins']
        if (not isinstance(pins, list) or not all(_exact(x, ('name', 'sha256')) and is_str(x['name'])
                                                  and PIN_NAME.match(x['name']) and is_hex64(x['sha256']) for x in pins)):
            p.append('checks.pins is not a list of {name, sha256}')
        else:
            names = [x['name'].encode() for x in pins]
            if names != sorted(set(names)):
                p.append('checks.pins is not sorted by name, or repeats a name')
            elif key is not None and is_hex64(checks['file_sha256']) and is_hex64(key['checks_digest']):
                if checks_digest(checks['file_sha256'], [(x['name'], x['sha256']) for x in pins]) != key['checks_digest']:
                    p.append('key.checks_digest is not the digest of checks.file_sha256 and checks.pins (spec 5)')
        if not isinstance(checks['ignored_paths'], list) or not all(ignored_path_ok(x) for x in checks['ignored_paths']):
            p.append('checks.ignored_paths is not a list of declared paths (spec 4.2)')
        else:
            declared = checks['ignored_paths']

    steps = rec['steps']
    step_keys = ('name', 'command', 'result', 'exit', 'seconds', 'reason')
    if (not isinstance(steps, list) or not steps
            or not all(_exact(s, step_keys) and is_str(s['name']) and STEP_NAME.match(s['name']) and is_str(s['command'])
                       and COMMAND.match(s['command']) and s['result'] in ('pass', 'fail', 'not-run')
                       and (s['exit'] is None or is_int(s['exit'])) and (s['seconds'] is None or (is_int(s['seconds']) and s['seconds'] >= 0))
                       and (s['reason'] is None or s['reason'] in STEP_REASONS) for s in steps)):
        p.append('steps is not a non-empty list of {name, command, result, exit, seconds, reason}')
        steps = None
    elif len({s['name'] for s in steps}) != len(steps):
        p.append('two steps have the same name')
    if steps is not None:
        for s in steps:
            if s['result'] == 'not-run' and (s['exit'], s['seconds'], s['reason']) != (None, None, None):
                p.append('step %s is not-run but has an exit, seconds or reason' % s['name'])
            if s['result'] == 'pass' and (s['exit'] != 0 or s['reason'] is not None or s['seconds'] is None):
                p.append('step %s is pass but its exit is not 0, it has a reason, or it has no seconds' % s['name'])
            if s['result'] == 'fail':
                if s['reason'] is None:
                    p.append('step %s is fail with no reason' % s['name'])
                elif s['reason'] == 'exit' and (s['exit'] is None or s['exit'] == 0):
                    p.append('step %s failed by exit with exit status %s' % (s['name'], s['exit']))

    if rec['failed_step'] is not None and not is_str(rec['failed_step']):
        p.append('failed_step is neither null nor a string')
    if rec['reason'] is not None and rec['reason'] not in STEP_REASONS + ('interrupted', 'infrastructure'):
        p.append('reason is not a reason of spec 6.3, interrupted or infrastructure')

    ignored = rec['ignored']
    if (not isinstance(ignored, list)
            or not all(_exact(e, ('path', 'type', 'sha256')) and is_str(e['path']) and re.match(r'[\x20-\x7e]+\Z', e['path'])
                       and e['type'] in ('file', 'symlink') and is_hex64(e['sha256']) for e in ignored)):
        p.append('ignored is not a list of {path, type, sha256}')
        ignored = None
    elif [e['path'].encode() for e in ignored] != sorted({e['path'].encode() for e in ignored}):
        p.append('ignored is not sorted by path, or repeats a path')

    runner = rec['runner']
    if not _exact(runner, ('host', 'sandbox', 'shell', 'signer', 'tool')):
        p.append('runner is not {host, sandbox, shell, signer, tool}')
    else:
        if not is_str(runner['host']) or not HOST.match(runner['host']):
            p.append('runner.host is not an opaque id')
        sb = runner['sandbox']
        if not _exact(sb, ('id', 'sha256')) or not is_str(sb['id']) or not PROFILE_ID.match(sb['id']) or not is_hex64(sb['sha256']):
            p.append('runner.sandbox is not {id, sha256}')
        if runner['shell'] not in SHELLS:
            p.append('runner.shell is neither %s' % ' nor '.join(repr(s) for s in SHELLS))
        if not is_str(runner['signer']) or not PRINCIPAL.match(runner['signer']):
            p.append('runner.signer is not a principal')
        if not is_str(runner['tool']) or not TOOL.match(runner['tool']):
            p.append('runner.tool is not NAME/VERSION')
    if not _stamp_ok(rec['started']):
        p.append('started is not YYYY-MM-DDTHH:MM:SSZ')
    if rec['ended'] is not None and not _stamp_ok(rec['ended']):
        p.append('ended is neither null nor YYYY-MM-DDTHH:MM:SSZ')
    log = rec['log']
    if log is not None and (not _exact(log, ('sha256', 'bytes')) or not is_hex64(log['sha256'])
                            or not is_int(log['bytes']) or log['bytes'] < 0):
        p.append('log is neither null nor {sha256, bytes}')
    if rec['tree_prev'] is not None and rec['tree_prev'] == sha:
        p.append('tree_prev names the record itself')

    # the rules of each result
    def all_not_run():
        return steps is not None and all(s['result'] == 'not-run' for s in steps)
    if result == 'pending':
        if rec['seq'] == 0 and rec['prev'] is not None:
            p.append('a record of seq 0 has a prev')
        if not all_not_run():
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
        if ignored and declared is not None and not all(covered(e['path'], declared) for e in ignored):
            p.append('a pass record lists an ignored entry outside every declared path')
    elif result == 'fail':
        if rec['reason'] == 'interrupted':
            if rec['failed_step'] is not None or not all_not_run():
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
        if not all_not_run():
            p.append('an aborted record has a step that is not not-run')
        if ignored != []:
            p.append('an aborted record has ignored entries')
    return p


# ---------------------------------------------------------------------------------------------------------------- key directory

class Entry:
    """One name of a key directory: regular says whether it is a regular file; read() gives its bytes."""

    def __init__(self, name, regular, reader, size):
        self.name, self.regular, self._reader, self.size = name, regular, reader, size

    def read(self):
        return self._reader()


def disk_entries(keydir):
    """{name: Entry} of a key directory on disk; {} when it does not exist."""
    out = {}
    try:
        names = os.listdir(keydir)
    except FileNotFoundError:
        return out
    except OSError as e:
        raise Usage('cannot list %s: %s' % (keydir, e.strerror))
    for name in names:
        path = os.path.join(keydir, name)
        st = os.lstat(path)

        def reader(path=path):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as f:
                return f.read(MAX_RECORD + 1)
        out[name] = Entry(name, stat.S_ISREG(st.st_mode), reader, st.st_size)
    return out


def log_matches(keydir, name, log):
    """None when the log file NAME is absent or equals LOG, else why not (spec 11.1)."""
    path = os.path.join(keydir, name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as e:
        return 'cannot read %s: %s' % (name, e.strerror)
    h, n = hashlib.sha256(), 0
    with os.fdopen(fd, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
            n += len(chunk)
    if h.hexdigest() != log['sha256'] or n != log['bytes']:
        return '%s does not match the log field' % name
    return None


class Ctx:
    """How one key directory is verified.
    trust: the Trust; key: (tree, base or None, digest, env), the key asked about; git: a Git for the objects (item 9) or None;
    require_objects: a missing subject commit is invalid; checks: (file_sha256, [(name, sha256)], steps, ignored_paths) or None
    (item 10); lock: 'held' or 'free'; principal: the mirror principal directory, or None for a ledger; keydir: the directory on
    disk whose logs are checked, or None; late: a function sha256 -> reason when a pass descends from a late root, or None."""

    def __init__(self, trust, key, git=None, require_objects=False, checks=None, lock='free', principal=None, keydir=None,
                 late=None):
        self.trust, self.key, self.git, self.require_objects, self.checks = trust, key, git, require_objects, checks
        self.lock, self.principal, self.keydir, self.late = lock, principal, keydir, late
        self.subjects = {}


class Rec:
    def __init__(self, name, seq, result):
        self.name, self.seq, self.result = name, seq, result
        self.data = self.obj = self.sha = None
        self.problems = []
        self.valid = None


def _key_of(rec):
    k = rec['key']
    return (k['tree'], k['base'], k['checks_digest'], k['env'])


def _subject_problems(ctx, subject, key):
    """Item 9, cached per commit."""
    commit = subject['commit']
    if commit not in ctx.subjects:
        g, p = ctx.git, []
        if not g.has_commit(commit):
            if ctx.require_objects:
                p.append('the subject commit %s is not in the repository' % commit)
        else:
            if g.format != subject['object_format']:
                p.append('subject.object_format is not the repository object format')
            if g.tree_of(commit) != key[0]:
                p.append("the subject commit's tree is not key.tree")
            parents = g.parents(commit)
            if parents != subject['parents']:
                p.append("the subject commit's parents are not subject.parents")
            if (parents[0] if parents else None) != key[1]:
                p.append("the subject commit's first parent is not key.base")
        ctx.subjects[commit] = p
    return ctx.subjects[commit]


def standalone(entries, rec, ctx):
    """Items 1 to 6, 8 to 10 for one record file."""
    e = entries[rec.name]
    if not e.regular:
        return ['not a regular file']
    data = e.read()
    if len(data) > MAX_RECORD:
        return ['larger than %d bytes' % MAX_RECORD]
    rec.data, rec.sha = data, sha256(data)
    try:
        obj = strict_load(data)
        if canonical(obj) != data:
            return ['not the canonical JSON of its own parse']
    except (ValueError, RecursionError) as ex:
        return ['not JSON of check-record/1 (%s)' % ex]
    rec.obj = obj
    p = record_problems(obj, rec.sha)
    if p:
        return p
    if obj['seq'] != rec.seq or obj['result'] != rec.result:
        p.append('seq or result differs from the file name')
    key = _key_of(obj)
    if key != ctx.key:
        p.append('key %s is not the key of the directory %s' % ('/'.join(str(x) for x in key), '/'.join(str(x) for x in ctx.key)))
    if ctx.principal is not None and obj['runner']['signer'] != ctx.principal:
        p.append('runner.signer %s is not the principal directory %s' % (obj['runner']['signer'], ctx.principal))
    sb = obj['runner']['sandbox']
    if (sb['id'], sb['sha256']) not in ctx.trust.profiles:
        p.append('runner.sandbox %s %s is not in the trusted sandbox_profiles' % (sb['id'], sb['sha256']))
    if obj['key']['env'] not in ctx.trust.envs:
        p.append('key.env %s is not in the trusted envs' % obj['key']['env'])
    if ctx.git is not None:
        p += _subject_problems(ctx, obj['subject'], key)
    if ctx.checks is not None:
        file_sha, pins, steps, ignored_paths = ctx.checks
        if obj['checks']['file_sha256'] != file_sha or [(x['name'], x['sha256']) for x in obj['checks']['pins']] != pins:
            p.append('checks differ from the checks file and pins given')
        if obj['key']['checks_digest'] != checks_digest(file_sha, pins):
            p.append('key.checks_digest is not the digest of the checks file and pins given')
        if [(s['name'], s['command']) for s in obj['steps']] != steps or obj['checks']['ignored_paths'] != ignored_paths:
            p.append('steps or ignored_paths differ from the checks file given')
    sig = entries.get(rec.name + '.sig')
    if sig is None:
        p.append('no .sig')
    elif not sig.regular:
        p.append('the .sig is not a regular file')
    else:
        why = ctx.trust.signers.check(obj['runner']['signer'], sig.read()[:MAX_SIG + 1], data)
        if why:
            p.append(why)
    return p


class KeyResult:
    def __init__(self):
        self.records = []          # [Rec], sorted by seq and name
        self.unexpected = []       # names that are neither ignored nor a record or its signature
        self.repeated = []         # seq values held by more than one record
        self.verdict = None
        self.last = None           # the Rec that decided a pass, busy or dead-pending verdict

    def well_formed(self):
        return not self.unexpected and not self.repeated and all(r.valid for r in self.records)

    def pending_of(self, rec):
        for r in self.records:
            if r.seq == rec.seq - 1 and r.valid and r.sha == rec.obj['prev']:
                return r
        return None


def verify_keydir(entries, ctx):
    """Spec 11.1 for every record of a key directory, then the verdict of spec 11.2."""
    res = KeyResult()
    for name in sorted(entries):
        if name == 'lock' or name.endswith('.log') or name.startswith('.'):
            continue
        m = REC_NAME.match(name)
        if m:
            res.records.append(Rec(name, int(m.group(1)), m.group(2)))
        elif not SIG_NAME.match(name):
            res.unexpected.append(name)
    for rec in res.records:
        rec.problems = standalone(entries, rec, ctx)
    by_seq = {}
    for rec in res.records:
        by_seq.setdefault(rec.seq, []).append(rec)
    res.repeated = sorted(s for s, rs in by_seq.items() if len(rs) > 1)
    # item 7 and the chain shape, in seq order: a record is valid only when the record it follows is
    for seq in sorted(by_seq):
        for rec in by_seq[seq]:
            if rec.problems:
                rec.valid = False
                continue
            obj = rec.obj
            if seq == 0:
                rec.valid = obj['prev'] is None
                if not rec.valid:
                    rec.problems.append('seq 0 has a prev')
                continue
            if obj['prev'] is None:
                rec.problems.append('seq %d has no prev' % seq)
            else:
                before = [r for r in by_seq.get(seq - 1, []) if r.valid and r.sha == obj['prev']]
                if not before:
                    rec.problems.append('prev names no valid record of seq %d' % (seq - 1))
                else:
                    b = before[0].obj
                    if rec.result == 'pending' and before[0].result != 'aborted':
                        rec.problems.append('a pending record of seq %d follows a %s record, not an aborted one' % (seq, before[0].result))
                    if rec.result != 'pending':
                        if before[0].result != 'pending':
                            rec.problems.append('a %s record follows a %s record, not a pending one' % (rec.result, before[0].result))
                        for f in ('key', 'subject', 'checks', 'run_id'):
                            if obj[f] != b[f]:
                                rec.problems.append('%s differs from the pending record it follows' % f)
                        for f in ('sandbox', 'signer'):
                            if obj['runner'][f] != b['runner'][f]:
                                rec.problems.append('runner.%s differs from the pending record it follows' % f)
            if ctx.keydir is not None and obj['log'] is not None:
                why = log_matches(ctx.keydir, '%04d.log' % (seq - 1), obj['log'])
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
    """Spec 11.2, the first row that holds."""
    if any(r.valid and r.result == 'fail' for r in res.records):
        return 'fail'
    if not res.well_formed():
        return 'invalid'
    if not res.records:
        return 'none'
    last = max(res.records, key=lambda r: r.seq)
    res.last = last
    if last.result == 'pending':
        return 'busy' if ctx.lock == 'held' else 'fail'
    if last.result == 'pass':
        return 'pass'
    return 'none'   # an aborted record (a fail is the first row)


def lock_state(keydir):
    """'held' when another process holds KEYDIR/lock; tested without waiting and without creating the file."""
    try:
        fd = os.open(os.path.join(keydir, 'lock'), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return 'free'
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as e:
        return 'held' if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN) else 'free'
    finally:
        os.close(fd)
    return 'free'


def read_checks(checks, pin_paths):
    """(file_sha256, [(name, sha256)] sorted by name, [(step, command)], [ignored path]) of a checks file and its pins."""
    try:
        with open(checks, 'rb') as f:
            data = f.read()
        pins = []
        for path in pin_paths:
            with open(path, 'rb') as f:
                pins.append((os.path.basename(path), sha256(f.read())))
    except OSError as e:
        raise Usage('cannot read %s: %s' % (e.filename, e.strerror))
    pins.sort(key=lambda x: x[0].encode())
    steps, ignored = [], []
    for line in data.decode('ascii', errors='replace').split('\n'):
        if line == '' or line.startswith('#'):
            continue
        if line.startswith('!ignored '):
            ignored.append(line[len('!ignored '):])
            continue
        name, _, command = line.partition(' ')
        steps.append((name, command))
    return sha256(data), pins, steps, ignored


def print_key(res):
    for r in res.records:
        print('ok %s' % r.name if r.valid else 'invalid %s: %s' % (r.name, '; '.join(r.problems)))
    for n in res.unexpected:
        print('unexpected %s' % n)
    for s in res.repeated:
        print('repeated seq %04d' % s)
    print('verdict %s' % res.verdict)


def cmd_key(a, workdir):
    if a.keydir:
        keydir = a.keydir
    else:
        if not (a.ledger and a.tree and a.base and a.digest and a.env):
            raise Usage('key: give KEYDIR, or --ledger with --tree, --base, --digest and --env')
        keydir = os.path.join(a.ledger, 'check-record-1', a.tree, a.base, a.digest, a.env)
    parts = os.path.normpath(os.path.abspath(keydir)).split(os.sep)
    tree, base, digest, env = (['-'] * 4 + parts)[-4:]
    if not (OID.match(tree) and (base == 'root' or OID.match(base)) and HEX64.match(digest) and ENV.match(env)):
        raise Usage('%s is not a key directory <tree>/<base or root>/<digest>/<env>' % keydir)
    key = (tree, None if base == 'root' else base, digest, env)
    for opt, val in (('tree', tree), ('base', base), ('digest', digest), ('env', env)):
        if getattr(a, opt) not in (None, val):
            raise Usage('--%s %s is not the key directory component %s' % (opt, getattr(a, opt), val))
    git = Git(a.repo) if a.repo else None
    if a.trust:
        trust = Trust.from_dir(a.trust, workdir)
    elif git is not None:
        rev = a.trust_rev or key[1]
        if rev is None:
            raise Usage('a root key needs --trust DIR (spec 10.3)')
        trust = Trust.from_rev(git, rev, workdir)
    else:
        raise Usage('key: give --trust DIR, or --repo REPO to read the trust set from the base')
    if a.pin and not a.checks:
        raise Usage('--pin needs --checks')
    checks = read_checks(a.checks, a.pin) if a.checks else None
    ctx = Ctx(trust, key, git=git, require_objects=a.require_objects, checks=checks,
              lock='free' if a.no_lock else lock_state(keydir), keydir=keydir)
    res = verify_keydir(disk_entries(keydir), ctx)
    print_key(res)
    if a.expect:
        return 0 if res.verdict == a.expect else 1
    return 0 if res.well_formed() else 1


# ---------------------------------------------------------------------------------------------------------------- audit

def cmd_audit(a, workdir):
    root = os.path.join(a.ledger, 'check-record-1')
    if not os.path.isdir(root):
        if os.path.exists(root):
            raise Usage('%s is not a directory' % root)
        print('audit intact 0')
        return 0
    broken, recs = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        depth = 0 if rel == '.' else rel.count(os.sep) + 1
        dirnames.sort()
        if depth != 4:
            continue
        for name in sorted(filenames):
            if not REC_NAME.match(name):
                continue
            path = os.path.join(dirpath, name)
            relpath = os.path.join(rel, name)
            try:
                with open(path, 'rb') as f:
                    data = f.read(MAX_RECORD + 1)
                obj = strict_load(data)
                ls, lp = obj['ledger_seq'], obj['ledger_prev']
                if not is_int(ls) or ls < 0 or (lp is not None and not is_hex64(lp)):
                    raise ValueError('bad ledger fields')
            except (OSError, ValueError, KeyError, TypeError) as e:
                broken.append('%s: cannot read its ledger_seq and ledger_prev (%s)' % (relpath, e))
                continue
            recs.append((ls, lp, sha256(data), relpath))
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
    for ls, lp, sha, relpath in recs:
        if ls == 0:
            if lp is not None:
                broken.append('%s: ledger_seq 0 with a ledger_prev' % relpath)
        elif lp is None or not any(r[2] == lp for r in by_seq.get(ls - 1, [])):
            broken.append('%s: ledger_prev names no record of ledger_seq %d' % (relpath, ls - 1))
    head_path = os.path.join(root, 'HEAD')
    try:
        with open(head_path, 'rb') as f:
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
        m = HEAD_LINE.match(head or '')
        if not m:
            broken.append('HEAD is not `LEDGER_SEQ SHA256 PATH`')
        else:
            hs, hsha, hpath = int(m.group(1)), m.group(2), m.group(3)
            last = by_seq.get(top, [])
            if not recs:
                broken.append('HEAD names %s, but the ledger holds no record' % hpath)
            elif hs != top or not any(r[2] == hsha and r[3] == os.path.normpath(hpath) for r in last):
                broken.append('HEAD (%d %s) is not the record with the highest ledger_seq (%d)' % (hs, hpath, top))
    for b in broken:
        print('broken: %s' % b)
    print('audit %s %d' % ('broken' if broken else 'intact', len(recs)))
    return 1 if broken else 0


# ---------------------------------------------------------------------------------------------------------------- mirror and CI

class Mirror:
    """The tree of a record ref commit (spec 9.3): {(base, digest, env): {principal: {name: Entry}}}, the record bytes by sha256,
    and the paths that are outside the layout."""

    def __init__(self, git, commit):
        self.keys, self.records, self.stray = {}, {}, []
        for mode, typ, oid, path in git.record_tree(commit):
            parts = path.split('/')
            if (len(parts) != 5 or typ != 'blob' or mode not in ('100644', '100755') or not oid.strip('0')
                    or not (parts[0] == 'root' or OID.match(parts[0])) or not HEX64.match(parts[1])
                    or not ENV.match(parts[2]) or not PRINCIPAL.match(parts[3])):
                self.stray.append(path)
                continue
            base, digest, env, principal, name = parts

            def reader(oid=oid):
                return git.blob(oid)
            self.keys.setdefault((base, digest, env), {}).setdefault(principal, {})[name] = Entry(name, True, reader, None)
            if REC_NAME.match(name):
                data = git.blob(oid)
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
                m = REC_NAME.match(name)
                if m:
                    why = _misplaced_record(entries[name].read(), (tree, base, digest, env, principal, int(m.group(1)), m.group(2)))
                elif not SIG_NAME.match(name):
                    why = 'its name is not that of a record or of a signature'
                else:
                    why = None if name[:-len('.sig')] in entries else 'the record it signs is not beside it'
                if why:
                    out.append(('/'.join((base, digest, env, principal, name)), why))
    return out


def record_set(items):
    """{(path, blob oid)} of the record files among the entries of a record ref commit."""
    return {(path, oid) for mode, typ, oid, path in items
            if typ == 'blob' and len(path.split('/')) == 5 and REC_NAME.match(path.rsplit('/', 1)[1])}


def _tree_prev(data):
    try:
        obj = strict_load(data)
        tp = obj['tree_prev']
        return tp if tp is None or is_hex64(tp) else 'bad'
    except (ValueError, KeyError, TypeError):
        return 'bad'


def first_root(git, ref):
    """Spec 11.4 item 8: the sha256 of the first root of the record ref's first-parent history, or None when there is none."""
    history = [git.record_tree(commit) for commit in git.first_parent_history(ref)]
    if any(typ == 'tree' for items in history for _, typ, _, _ in items):   # what such a commit added cannot be known
        return None
    prev = set()
    for cur in map(record_set, history):
        added = cur - prev
        if added:
            if any(not oid.strip('0') for _, oid in added):   # the all-zero id names no object
                return None
            roots = [sha256(git.blob(oid)) for path, oid in added if _tree_prev(git.blob(oid)) is None]
            return roots[0] if len(roots) == 1 else None
        prev = cur
    return None


def late_check(mirror, first):
    """A function sha256 -> why, for a pass record whose tree_prev chain does not end at the first root."""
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
                if cur != first:
                    return 'it descends from a late root (spec 11.4 item 8)'
                return None
            cur = tp
    return late


def mirror_key_verdict(mirror, tree, mkey, trust, git, late, checks=None):
    """Spec 11.4: the mirror verdict of one key path, and {principal: KeyResult}."""
    base, digest, env = mkey
    key = (tree, None if base == 'root' else base, digest, env)
    results = {}
    for principal, entries in sorted(mirror.keys.get(mkey, {}).items()):
        ctx = Ctx(trust, key, git=git, require_objects=True, checks=checks, lock='free', principal=principal, late=late)
        results[principal] = verify_keydir(entries, ctx)
    words = [r.verdict for r in results.values()]
    for w in ('fail', 'invalid', 'pass'):
        if w in words:
            return w, results
    return 'none', results


def principal_audit(mirror):
    """The audit CI SHOULD run over the records it fetched, per principal: two records of one principal with one ledger_seq,
    or a record whose ledger_prev differs from the record one lower of the same principal. Warnings only."""
    warn, by = [], {}
    for data in mirror.records.values():
        try:
            obj = strict_load(data)
            ls, signer = obj['ledger_seq'], obj['runner']['signer']
            if is_int(ls) and isinstance(signer, str) and PRINCIPAL.match(signer):   # misplaced() rejects the others
                by.setdefault(signer, {}).setdefault(ls, []).append((obj['ledger_prev'], sha256(data)))
        except (ValueError, KeyError, TypeError):
            continue
    for principal, seqs in sorted(by.items()):
        for ls, rs in sorted(seqs.items()):
            if len(rs) > 1:
                warn.append('%s: %d records with ledger_seq %d' % (principal, len(rs), ls))
            for lp, _ in rs:
                below = seqs.get(ls - 1)
                if below and len(below) == 1 and lp != below[0][1]:
                    warn.append('%s: the record of ledger_seq %d does not name the one of %d' % (principal, ls, ls - 1))
    return warn


def cmd_ci(a, workdir):
    if not a.target:
        raise Usage("ci: --target is missing: give the head of the target branch before the push or, for a pull request, the present head of its target branch. The trust "
                    "set is read there; read from the commit's own parent, a push of two commits could bring its own signer, and so could one for which the caller computes COMMIT^")
    if not a.require_objects:
        raise Usage('ci: --require-objects is missing: a CI must find the subject commit of every record in --repo (spec 11.4, rev 3 D4), or a '
                    'record could speak of a commit that nobody can look at')
    git = Git(a.repo)
    c = git.commit(a.commit)
    if c is None:
        raise Usage('%s is not a commit' % a.commit)
    if a.digest and a.checks:
        raise Usage('give --digest or --checks, not both')
    if a.digest:
        if not HEX64.match(a.digest):
            raise Usage('--digest is not a hex64')
        digest, checks = a.digest, None
    elif a.checks:
        checks = read_checks(a.checks, a.pin)
        digest = checks_digest(checks[0], checks[1])
    else:
        raise Usage('ci: give --digest or --checks')
    if not ENV.match(a.env):
        raise Usage('--env is not an env id')
    tree = git.tree_of(c)
    parents = git.parents(c)
    first = parents[0] if parents else None
    base = first or 'root'
    reasons = []

    def done(word):
        for r in reasons:
            print('reject: %s' % r)
        print('ci %s verdict=%s tree=%s base=%s digest=%s env=%s' % ('rejected' if reasons else 'accepted', word, tree, base,
                                                                      digest, a.env))
        return 1 if reasons else 0

    # item 1: the trust set of the trusted revision
    target = git.commit(a.target)
    if target is None:
        raise Usage('--target %s is not a commit' % a.target)
    broken = git.broken_trust(c, workdir)
    if broken:
        reasons.append("the commit's own tree has a .check-record entry and no valid trust set (%s): no commit on it could be gated" % broken)
    try:
        trust = Trust.from_rev(git, target, workdir)
    except TrustError as e:
        reasons.append('item 1: the trusted revision %s holds no valid trust set (%s); only the bootstrap rule can accept' % (target, e))
        return done('none')
    # item 2
    if first != target:
        reasons.append("item 2: the commit's first parent %s is not the target %s" % (first, target))
    # item 3
    if a.env not in trust.envs:
        reasons.append('item 3: the env %s is not in the trusted envs' % a.env)
    # item 4: the record ref
    ref = a.ref or 'refs/check-record/1/%s' % tree
    tip = git.commit(ref)
    if tip is None:
        reasons.append('item 4: there is no record ref %s' % ref)
        return done('none')
    mirror = Mirror(git, tip)
    if mirror.stray:   # a path is the pusher's data: ascii() keeps a newline in it from starting a line of the output
        reasons.append('the mirror holds paths outside the layout of spec 9.3, or that are no ordinary file: %s' % ', '.join(ascii(p) for p in mirror.stray[:5]))
    astray = misplaced(mirror, tree)
    reasons += ['the mirror file %s does not belong at its place: %s' % (ascii(p), why) for p, why in astray[:5]]
    if len(astray) > 5:
        reasons.append('%d more mirror files do not belong at their place' % (len(astray) - 5))
    merges = [m for m in git.first_parent_history(tip) if len(git.parents(m)) > 1]
    if merges:
        reasons.append('the history of the record ref holds a commit with more than one parent: %s' % ', '.join(merges[:5]))
    # item 8 is part of every mirror verdict: a pass from a late root is invalid
    root = first_root(git, tip)
    if mirror.records and root is None:
        reasons.append('item 8: the record ref has no first root, so no pass of it counts: the first commit of its history that adds a '
                       'record adds no root, several, or an entry that cannot be read, or a commit of the history holds a directory '
                       'with the all-zero id')
    late = late_check(mirror, root)
    word, results = mirror_key_verdict(mirror, tree, (base, digest, a.env), trust, git, late, checks)
    for principal, res in sorted(results.items()):
        for r in res.records:
            if not r.valid:
                print('note: %s/%s: %s' % (principal, r.name, '; '.join(r.problems)))
    if word != 'pass':
        reasons.append('item 4: the mirror verdict of the key is %s' % word)
    else:
        # item 5: a deciding pass and its pending record under a profile other than none
        deciding = []
        for principal, res in sorted(results.items()):
            if res.verdict == 'pass':
                pend = res.pending_of(res.last)
                if res.last.obj['runner']['sandbox']['id'] != 'none' and pend is not None \
                        and pend.obj['runner']['sandbox']['id'] != 'none':
                    deciding.append(principal)
        if not deciding:
            reasons.append('item 5: every pass of the key was written under the sandbox profile none')
    # item 6: the any-digest refusal on the mirror
    for (b, d, e) in sorted(mirror.keys):
        if b == base and e == a.env and d != digest:
            w, _ = mirror_key_verdict(mirror, tree, (b, d, e), trust, git, late)
            if w in ('fail', 'invalid'):
                reasons.append('item 6: the checks digest %s of the same tree, base and env has the mirror verdict %s' % (d, w))
    # item 7: tree chain presence
    for sha, data in sorted(mirror.records.items()):
        tp = _tree_prev(data)
        if tp not in (None, 'bad') and tp not in mirror.records:
            reasons.append('item 7: the record %s names in tree_prev the record %s, which is not in the mirror' % (sha, tp))
    for w in principal_audit(mirror):
        print('audit: %s' % w)
    return done(word)


# ---------------------------------------------------------------------------------------------------------------- bootstrap

def split_signature(raw, fmt):
    """(payload, signature) of a commit object: the payload is the object without its signature headers (as git signs it)."""
    head, sep, body = raw.partition(b'\n\n')
    native = b'gpgsig' if fmt == 'sha1' else b'gpgsig-sha256'
    payload, sigs, cur = [], {}, None
    for line in head.split(b'\n'):
        if line.startswith(b' ') and cur is not None:
            sigs[cur].append(line[1:])
            continue
        cur = None
        name = line.split(b' ', 1)[0]
        if name in (b'gpgsig', b'gpgsig-sha256'):
            if name in sigs:
                return None, None
            cur = name
            sigs[name] = [line[len(name) + 1:]]
            continue
        payload.append(line)
    if set(sigs) != {native}:
        return None, None
    return b'\n'.join(payload) + sep + body, b'\n'.join(sigs[native]) + b'\n'


# ---------------------------------------------------------------------------------------------------------------- policy qargi-owner
# The owner rules of qargi (bootstrap --policy qargi-owner; ERRATA.md E2), read again here without importing qargi: one fixed
# principal; owner keys of three types (sk-ssh-ed25519@openssh.com and sk-ecdsa-sha2-nistp256@openssh.com, which must show touch and
# PIN, flags & 0x05 == 0x05, and the given application; software ssh-ed25519, which shows no flags); a signers file of one strict
# grammar (literal principal and namespaces, one comma-separated options field, namespaces and valid-before only); the SSHSIG parsed
# whole, every length bounded and every level consumed. The same rules, refusal codes and limits as qargi's owner_sig.py, so its
# vectors give the same outcomes here (the verifier's unit tests compare the two).

OWNER_POLICY = 'qargi-owner'
OW_ED = 'ssh-ed25519'
OW_SK_ED = 'sk-ssh-ed25519@openssh.com'
OW_SK_EC = 'sk-ecdsa-sha2-nistp256@openssh.com'
OW_WEBAUTHN = 'webauthn-sk-ecdsa-sha2-nistp256@openssh.com'
OW_SK = (OW_SK_ED, OW_SK_EC)
OW_TYPES = (OW_SK_ED, OW_SK_EC, OW_ED)
# namespace -> (key types it admits, the flags an sk signature must show); `git` is the row of the bootstrap commit
OW_ROWS = {'git': (OW_TYPES, 0x05), 'qargi-release-file/1': (OW_TYPES, 0x05), 'qargi-grant/1': (OW_SK, 0x01)}
OW_FLAG_WORDS = ((0x01, 'touch'), (0x04, 'PIN'))
OW_SOFTWARE = 'software key: no touch or PIN'
OW_MAX_FILE, OW_MAX_LINE, OW_MAX_ARMOR, OW_MAX_KEY, OW_MAX_SIG = 65536, 4096, 16384, 1024, 1024
OW_MAX_NAME, OW_MAX_NS, OW_MAX_APP, OW_MAX_MPINT = 64, 64, 256, 33
OW_PRINCIPAL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}\Z')
OW_NS = re.compile(r'[a-z0-9][a-z0-9._+-]*(/[a-z0-9][a-z0-9._+-]*)*\Z')
OW_OPTION = re.compile(r'([A-Za-z][A-Za-z0-9-]*)(?:="([^"\\]*)")?')
OW_ARMOR_EDGE = re.compile(r'-----(BEGIN|END) ([A-Z0-9 ]+)-----\Z')
OW_B64 = re.compile(r'[A-Za-z0-9+/=]{1,76}\Z')
OW_PATTERN = set('*?!,')
OW_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
OW_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
OW_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


class OwnerRefusal(Exception):
    """A refusal of the qargi-owner policy: CODE is the refusal code of qargi's owner_sig.py, the text says what was found."""

    def __init__(self, code, why):
        self.code = code
        super().__init__('%s: %s' % (code, why))


def ow_fingerprint(blob):
    return 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode('ascii').rstrip('=')


def ow_flag_words(flags):
    words = [w for bit, w in OW_FLAG_WORDS if flags & bit]
    return ' and '.join(words) if words else 'no touch or PIN'


class OwWire:
    """SSH wire values of BYTES, each read bounded; end() requires that nothing is left. WHAT names the level in a refusal."""

    def __init__(self, data, what):
        self.b, self.o, self.what = data, 0, what

    def bad(self, why):
        raise OwnerRefusal('sig-malformed', '%s: %s' % (self.what, why))

    def take(self, n):
        if self.o + n > len(self.b):
            self.bad('truncated')
        v = self.b[self.o:self.o + n]
        self.o += n
        return v

    def u32(self):
        return int.from_bytes(self.take(4), 'big')

    def string(self, bound):
        n = self.u32()
        if n > bound:
            self.bad('a string of %d bytes, over its bound of %d' % (n, bound))
        return self.take(n)

    def name(self):
        raw = self.string(OW_MAX_NAME)
        if not raw or any(not 0x21 <= c <= 0x7e for c in raw):
            self.bad('a name that is not printable ASCII')
        return raw.decode('ascii')

    def mpint(self):
        raw = self.string(OW_MAX_MPINT)
        if not raw:
            self.bad('an mpint of zero')
        if raw[0] & 0x80:
            self.bad('a negative mpint')
        if raw[0] == 0 and (len(raw) == 1 or not raw[1] & 0x80):
            self.bad('an mpint that is not minimally encoded')
        return int.from_bytes(raw, 'big')

    def end(self):
        if self.o != len(self.b):
            self.bad('%d trailing bytes' % (len(self.b) - self.o))


def ow_kind(name, what):
    """The refusal (sig-kind) of a key type or signature algorithm NAME that is not an owner type."""
    if name.endswith('-cert-v01@openssh.com'):
        return OwnerRefusal('sig-kind', '%s %s is a certificate: refused' % (what, name))
    if name == OW_WEBAUTHN:
        return OwnerRefusal('sig-kind', '%s %s is a WebAuthn signature: reserved, not built, refused' % (what, name))
    return OwnerRefusal('sig-kind', '%s %s is not an owner key type (%s)' % (what, name, ', '.join(OW_TYPES)))


def ow_key(blob, what='the key'):
    """(type, public bytes, application or None) of an owner public key blob, consumed whole."""
    if len(blob) > OW_MAX_KEY:
        raise OwnerRefusal('sig-malformed', '%s: a key blob over %d bytes' % (what, OW_MAX_KEY))
    r = OwWire(blob, what)
    t = r.name()
    if t not in OW_TYPES:
        raise ow_kind(t, 'key type')
    if t in (OW_ED, OW_SK_ED):
        public = r.string(OW_MAX_KEY)
        if len(public) != 32:
            r.bad('an Ed25519 key of %d bytes, not 32' % len(public))
    else:
        if r.string(OW_MAX_NAME) != b'nistp256':
            r.bad('the curve is not nistp256')
        public = r.string(OW_MAX_KEY)
        if len(public) != 65 or public[0] != 4:
            r.bad('a P-256 key that is not a 65-byte uncompressed point')
        x, y = int.from_bytes(public[1:33], 'big'), int.from_bytes(public[33:], 'big')
        if not (x < OW_P and y < OW_P and (y * y - (x * x * x - 3 * x + OW_B)) % OW_P == 0):
            r.bad('a P-256 key that is not a point of the curve')
    app = None
    if t in OW_SK:
        raw = r.string(OW_MAX_APP)
        if not raw or any(not 0x20 <= c <= 0x7e for c in raw):
            r.bad('an application that is empty or not printable ASCII')
        app = raw.decode('ascii')
    r.end()
    return t, public, app


def ow_dearmor(armored):
    """The blob of an armoured SSH signature (bytes or text), canonical base64 only."""
    if isinstance(armored, (bytes, bytearray)):
        try:
            armored = bytes(armored).decode('ascii')
        except UnicodeDecodeError:
            raise OwnerRefusal('sig-armor', 'the signature is not ASCII') from None
    if len(armored) > OW_MAX_ARMOR:
        raise OwnerRefusal('sig-armor', 'the signature is over %d bytes' % OW_MAX_ARMOR)
    if not armored.isascii() or '\r' in armored:
        raise OwnerRefusal('sig-armor', 'the signature is not ASCII text with LF line ends')
    lines = armored.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    if len(lines) < 3:
        raise OwnerRefusal('sig-armor', 'not an armoured signature')
    for edge, kind in ((lines[0], 'BEGIN'), (lines[-1], 'END')):
        m = OW_ARMOR_EDGE.match(edge)
        if not m or m.group(1) != kind:
            raise OwnerRefusal('sig-armor', "the armour's %s line is missing" % kind)
        if m.group(2) != 'SSH SIGNATURE':
            raise OwnerRefusal('sig-armor', "the armour type is %r, not 'SSH SIGNATURE'" % m.group(2))
    if any(not OW_B64.match(ln) for ln in lines[1:-1]):
        raise OwnerRefusal('sig-armor', 'the armour holds a line that is not base64')
    text = ''.join(lines[1:-1])
    try:
        blob = base64.b64decode(text, validate=True)
    except ValueError:
        raise OwnerRefusal('sig-armor', 'the armour is not base64') from None
    if base64.b64encode(blob).decode('ascii') != text:
        raise OwnerRefusal('sig-armor', "the armour's base64 is not in its canonical spelling")
    return blob


def ow_signature(armored):
    """{key_blob, type, app, namespace, flags, counter, blob} of an armoured SSHSIG, under the exact wire contract; OwnerRefusal
    (sig-armor, sig-malformed, sig-kind, sig-mismatch) otherwise. Nothing here authenticates: ssh-keygen does, on the same bytes."""
    blob = ow_dearmor(armored)
    if blob[:6] != b'SSHSIG':
        raise OwnerRefusal('sig-malformed', 'the blob does not start with SSHSIG')
    r = OwWire(blob[6:], 'the SSHSIG blob')
    version = r.u32()
    if version != 1:
        raise OwnerRefusal('sig-malformed', 'SSHSIG version %d, not 1' % version)
    key_blob, ns, reserved, hash_alg, sig = (r.string(OW_MAX_KEY), r.string(OW_MAX_NS), r.string(OW_MAX_NS), r.string(OW_MAX_NAME),
                                             r.string(OW_MAX_SIG))
    r.end()
    if reserved:
        raise OwnerRefusal('sig-malformed', 'the reserved field is not empty')
    if hash_alg not in (b'sha256', b'sha512'):
        raise OwnerRefusal('sig-malformed', 'the hash algorithm is not sha256 or sha512')
    try:
        namespace = ns.decode('ascii')
    except UnicodeDecodeError:
        raise OwnerRefusal('sig-malformed', 'the namespace is not ASCII') from None
    if not OW_NS.match(namespace):
        raise OwnerRefusal('sig-malformed', 'the namespace %r is not a literal namespace' % namespace)
    ktype, _, app = ow_key(key_blob, "the signature's key")
    s = OwWire(sig, 'the signature')
    alg = s.name()
    if alg not in OW_TYPES:
        raise ow_kind(alg, 'signature algorithm')
    if alg != ktype:
        raise OwnerRefusal('sig-mismatch', 'the signature algorithm %s is not the key type %s' % (alg, ktype))
    data = s.string(OW_MAX_SIG)
    if ktype in (OW_ED, OW_SK_ED):
        if len(data) != 64:
            raise OwnerRefusal('sig-malformed', 'an Ed25519 signature of %d bytes, not 64' % len(data))
    else:
        d = OwWire(data, 'the ECDSA signature')
        rr, ss = d.mpint(), d.mpint()
        d.end()
        if not (0 < rr < OW_N and 0 < ss < OW_N):
            raise OwnerRefusal('sig-malformed', 'an ECDSA integer outside 1..n-1')
    flags = counter = None
    if ktype in OW_SK:
        flags = s.take(1)[0]
        counter = s.u32()
    s.end()
    return {'key_blob': key_blob, 'type': ktype, 'app': app, 'namespace': namespace, 'flags': flags, 'counter': counter, 'blob': blob}


def ow_grammar(lineno, why):
    return OwnerRefusal('signers-grammar', 'line %d: %s' % (lineno, why))


def ow_options(text, lineno):
    """{name: value} of the one comma-separated options field: namespaces and valid-before, each once, each quoted."""
    out, i = {}, 0
    while True:
        m = OW_OPTION.match(text, i)
        if not m or m.end() == i:
            raise ow_grammar(lineno, 'the options %r do not parse: name="value" separated by commas' % text)
        name, value = m.group(1), m.group(2)
        low = name.lower()
        if low == 'cert-authority':
            raise ow_grammar(lineno, 'cert-authority is refused: an owner line names one key')
        if low not in ('namespaces', 'valid-before'):
            raise ow_grammar(lineno, 'the option %s is refused (only namespaces and valid-before)' % name)
        if name != low:
            raise ow_grammar(lineno, 'the option %s is written in lower case' % name)
        if value is None:
            raise ow_grammar(lineno, 'the option %s needs a quoted value' % name)
        if name in out:
            raise ow_grammar(lineno, 'the option %s is given twice' % name)
        out[name] = value
        i = m.end()
        if i == len(text):
            return out
        if text[i] != ',':
            raise ow_grammar(lineno, 'the options %r are not one comma-separated field' % text)
        i += 1


def ow_date(text, lineno):
    """valid-before: a calendar date YYYYMMDD, from 1970; it ends the line at 00:00:00 UTC of that day."""
    if not re.match(r'[0-9]{8}\Z', text):
        raise ow_grammar(lineno, 'valid-before=%r is not YYYYMMDD' % text)
    try:
        d = datetime.date(int(text[:4]), int(text[4:6]), int(text[6:]))
    except ValueError:
        raise ow_grammar(lineno, 'valid-before=%r is not a calendar date' % text) from None
    if d.year < 1970:
        raise ow_grammar(lineno, 'valid-before=%r is before 1970' % text)
    return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)


def ow_signers(data):
    """[{lineno, principal, namespaces, valid_before, valid_before_text, type, public, app, blob}] of an owner signers file (bytes):
        PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]
    Blank lines and lines starting with # are skipped. The first refusal refuses the whole file (signers-grammar, with its line)."""
    if len(data) > OW_MAX_FILE:
        raise OwnerRefusal('signers-grammar', 'the file is over %d bytes' % OW_MAX_FILE)
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise OwnerRefusal('signers-grammar', 'the file is not ASCII') from None
    out, seen = [], {}
    for lineno, line in enumerate(text.split('\n'), 1):
        if len(line) > OW_MAX_LINE:
            raise ow_grammar(lineno, 'longer than %d characters' % OW_MAX_LINE)
        if any((c < ' ' and c != '\t') or c == '\x7f' for c in line):
            raise ow_grammar(lineno, 'a control character (a CR line end among them)')
        line = line.strip(' \t')
        if not line or line.startswith('#'):
            continue
        parts = re.split(r'[ \t]+', line)
        if len(parts) >= 2 and (parts[1] in OW_TYPES or parts[1].endswith('@openssh.com') or parts[1].startswith(('ssh-', 'ecdsa-'))):
            raise ow_grammar(lineno, 'no options: an owner line needs namespaces="..."')
        if len(parts) < 4:
            raise ow_grammar(lineno, 'not PRINCIPAL OPTIONS TYPE BASE64 [COMMENT]')
        principal, opts_text, ktype, b64 = parts[:4]
        if set(principal) & OW_PATTERN:
            raise ow_grammar(lineno, 'the principal %r is a pattern (wildcard, negation or list): principals are literal' % principal)
        if not OW_PRINCIPAL.match(principal):
            raise ow_grammar(lineno, 'the principal %r is not a literal principal' % principal)
        if '=' in ktype or ktype.lower() == 'cert-authority':
            raise ow_grammar(lineno, 'options separated by whitespace: OpenSSH reads one comma-separated options field '
                                    '(namespaces="...",valid-before="...")')
        opts = ow_options(opts_text, lineno)
        if 'namespaces' not in opts:
            raise ow_grammar(lineno, 'no namespaces option')
        namespaces = opts['namespaces'].split(',')
        for ns in namespaces:
            if set(ns) & OW_PATTERN:
                raise ow_grammar(lineno, 'the namespace %r is a pattern: namespaces are literal' % ns)
            if not OW_NS.match(ns) or len(ns) > OW_MAX_NS:
                raise ow_grammar(lineno, 'the namespace %r is not a literal namespace' % ns)
            if ns not in OW_ROWS:
                raise ow_grammar(lineno, 'the namespace %r is not an owner namespace (%s)' % (ns, ', '.join(OW_ROWS)))
        if len(set(namespaces)) != len(namespaces):
            raise ow_grammar(lineno, 'a namespace is listed twice')
        vb = ow_date(opts['valid-before'], lineno) if 'valid-before' in opts else None
        if ktype not in OW_TYPES:
            raise ow_grammar(lineno, str(ow_kind(ktype, 'key type')).split(': ', 1)[1])
        try:
            blob = base64.b64decode(b64, validate=True)
        except ValueError:
            raise ow_grammar(lineno, 'the key is not base64') from None
        if base64.b64encode(blob).decode('ascii') != b64:
            raise ow_grammar(lineno, "the key's base64 is not in its canonical spelling")
        try:
            t, public, app = ow_key(blob)
        except OwnerRefusal as e:
            raise ow_grammar(lineno, str(e).split(': ', 1)[1]) from None
        if t != ktype:
            raise ow_grammar(lineno, 'the line says %s but the key blob is %s' % (ktype, t))
        for ns in namespaces:
            if t not in OW_ROWS[ns][0]:
                raise ow_grammar(lineno, 'a %s key is listed for %s, which admits only %s (a software key never signs a grant)'
                                 % (t, ns, ', '.join(OW_ROWS[ns][0])))
        if blob in seen:
            raise ow_grammar(lineno, 'the key of line %d is listed again' % seen[blob])
        seen[blob] = lineno
        out.append({'lineno': lineno, 'principal': principal, 'namespaces': tuple(namespaces), 'valid_before': vb,
                    'valid_before_text': opts.get('valid-before'), 'type': t, 'public': public, 'app': app, 'blob': blob})
    if not out:
        raise OwnerRefusal('signers-grammar', 'no owner key is listed')
    return out


def ow_distinct(entries, allowed_signers):
    """OwnerRefusal signers-not-distinct when an owner key is also a key of ALLOWED_SIGNERS (the trust set's allowed_signers, bytes):
    by its blob, and for the Ed25519 family by the raw public key, so the same key under the other type is caught too."""
    blobs, raws = set(), set()
    for line in allowed_signers.decode('ascii', 'replace').splitlines():
        tokens = line.split()
        for t, b in zip(tokens, tokens[1:]):
            try:
                blob = base64.b64decode(b, validate=True)
                r = OwWire(blob, 'key')
                if r.name() != t:
                    continue
            except (ValueError, OwnerRefusal):
                continue
            blobs.add(blob)
            if t in (OW_ED, OW_SK_ED):
                try:
                    raws.add(r.string(OW_MAX_KEY))
                except OwnerRefusal:
                    pass
    for e in entries:
        if e['blob'] in blobs or (e['type'] in (OW_ED, OW_SK_ED) and e['public'] in raws):
            raise OwnerRefusal('signers-not-distinct', 'line %d: the owner key %s is also listed in .check-record/allowed_signers: '
                               'an owner key is never an automated signer\'s key' % (e['lineno'], ow_fingerprint(e['blob'])))


def ow_rearmor(blob):
    t = base64.b64encode(blob).decode('ascii')
    return ('-----BEGIN SSH SIGNATURE-----\n' + '\n'.join(t[i:i + 70] for i in range(0, len(t), 70))
            + '\n-----END SSH SIGNATURE-----\n').encode('ascii')


def ow_keygen_verify(signers_data, sig_blob, message, principal, namespace, when, workdir):
    """(status, first line) of `ssh-keygen -Y verify` on the snapshot of the signers file and the parsed signature bytes, at WHEN
    (-O verify-time, TZ=UTC so that valid-before is read in UTC), with no agent and no git variables."""
    if not shutil.which('ssh-keygen'):
        raise Usage('ssh-keygen is not installed')
    d = tempfile.mkdtemp(prefix='owner.', dir=workdir)
    sf, sg = os.path.join(d, 'owner_signers'), os.path.join(d, 'sig')
    for path, content in ((sf, signers_data), (sg, ow_rearmor(sig_blob))):
        with open(path, 'wb') as f:
            f.write(content)
    env = _env()
    env.update(TZ='UTC', HOME=d)
    for k in [k for k in env if k.startswith(('SSH_', 'LD_'))]:
        del env[k]
    try:
        p = subprocess.run(['ssh-keygen', '-Y', 'verify', '-f', sf, '-I', principal, '-n', namespace, '-s', sg,
                            '-O', 'verify-time=' + when.strftime('%Y%m%d%H%M%S')], input=message, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, env=env, timeout=TIMEOUT, cwd=d)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    out = p.stdout.decode('utf-8', 'replace').strip()
    return p.returncode, out.splitlines()[0] if out else ''


def owner_check(signers_data, principal, application, namespace, message, armored, workdir, now=None, allowed_signers=None):
    """The receipt (dict) of an owner signature ARMORED over MESSAGE by PRINCIPAL in NAMESPACE under the qargi-owner policy, checked
    against the owner signers file SIGNERS_DATA (bytes, read once) at NOW (an aware datetime, default the current time); OwnerRefusal
    otherwise. ALLOWED_SIGNERS: the trust set's allowed_signers (bytes), whose keys an owner key must not be. The order of the checks
    is owner_sig.py's, so a signature that breaks two rules gives the same code in both."""
    when = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc).replace(microsecond=0)
    entries = ow_signers(signers_data)
    if allowed_signers is not None:
        ow_distinct(entries, allowed_signers)
    types, mask = OW_ROWS[namespace]
    sig = ow_signature(armored)
    if sig['namespace'] != namespace:
        raise OwnerRefusal('sig-namespace', 'the signature is for namespace %r, not %r' % (sig['namespace'], namespace))
    fp = ow_fingerprint(sig['key_blob'])
    if sig['type'] not in types:
        raise OwnerRefusal('sig-type', 'a %s key does not sign %s, which admits only %s (a software key never signs a grant)'
                           % (sig['type'], namespace, ', '.join(types)))
    mine = [e for e in entries if e['principal'] == principal]
    if not mine:
        raise OwnerRefusal('sig-principal', 'the signers file lists no key for %s' % principal)
    mine = [e for e in mine if e['blob'] == sig['key_blob']]
    if not mine:
        raise OwnerRefusal('sig-key', 'the key %s is not listed for %s (currently unlisted)' % (fp, principal))
    mine = [e for e in mine if namespace in e['namespaces']]
    if not mine:
        raise OwnerRefusal('sig-namespace', 'the key %s is not listed for %s in namespace %s' % (fp, principal, namespace))
    live = [e for e in mine if e['valid_before'] is None or when < e['valid_before']]
    if not live:
        raise OwnerRefusal('sig-expired', 'the line of the key %s is valid before %s UTC, not at %s'
                           % (fp, mine[0]['valid_before_text'], when.strftime('%Y-%m-%dT%H:%M:%SZ')))
    if sig['type'] in OW_SK:
        if not application:
            raise OwnerRefusal('sig-application', 'no application is given for %s: an sk key is refused' % namespace)
        if sig['app'] != application:
            raise OwnerRefusal('sig-application', "the key's application is %r, not %r" % (sig['app'], application))
    rc, first = ow_keygen_verify(signers_data, sig['blob'], message, principal, namespace, when, workdir)
    if rc != 0 or not first.startswith('Good "%s" signature for %s with ' % (namespace, principal)):
        raise OwnerRefusal('sig-invalid', 'ssh-keygen does not verify the signature (status %d): %s'
                           % (rc, ''.join(c for c in first if ' ' <= c <= '~')[:200]))
    named = first[len('Good "%s" signature for %s with ' % (namespace, principal)):].split()[-1:]   # `TYPE key SHA256:...`: its last word
    if named != [fp]:
        raise OwnerRefusal('sig-tool-key', 'ssh-keygen verifies the signature with the key %s, and the signature carries the key %s: the key tool '
                           'and the parser do not agree about which key signed'
                           % (''.join(c for c in (named[0] if named else '(none named)') if ' ' <= c <= '~')[:120], fp))
    if sig['type'] in OW_SK and sig['flags'] & mask != mask:
        raise OwnerRefusal('sig-flags', 'flags 0x%02x lack 0x%02x: %s needs %s'
                           % (sig['flags'], mask & ~sig['flags'], namespace, ow_flag_words(mask)))
    software = sig['type'] == OW_ED
    return {'principal': principal, 'namespace': namespace, 'key_fingerprint': fp, 'key_type': sig['type'], 'flags': sig['flags'],
            'software_key': software, 'note': OW_SOFTWARE if software else ow_flag_words(sig['flags'] & 0x05),
            'line': live[0]['lineno'], 'signers_sha256': sha256(signers_data)}


def ow_exact_commit(git, oid):
    """The raw bytes of commit OID, after the object id is computed again from them; Usage when they are not the object OID names."""
    raw = git.raw_commit(oid)
    h = hashlib.new('sha256' if git.format == 'sha256' else 'sha1', b'commit %d\0' % len(raw) + raw).hexdigest()
    if h != oid:
        raise Usage('the bytes read for commit %s hash to %s' % (oid, h))
    return raw


def ow_pins(path, fmt):
    """(set of commit ids, sha256 of the file) of the pins file PATH (rev 3 D9): one full commit id per line in the object format
    FMT, blank lines (empty, or spaces and tabs only) ignored. Usage for anything else: an abbreviated id, an id of the other format, a
    pattern, a comment, upper case, white space around an id, bytes that are not ASCII, a file larger than OW_MAX_FILE."""
    width = 64 if fmt == 'sha256' else 40
    try:
        with open(path, 'rb') as f:
            data = f.read(OW_MAX_FILE + 1)
    except OSError as e:
        raise Usage('cannot read the pins file %s: %s' % (path, e.strerror))
    if len(data) > OW_MAX_FILE:
        raise Usage('the pins file %s is larger than %d bytes' % (path, OW_MAX_FILE))
    pins = set()
    for n, line in enumerate(data.split(b'\n'), 1):
        if not line.strip(b' \t'):
            continue
        if len(line) != width or re.fullmatch(rb'[0-9a-f]+', line) is None:
            shown = ''.join(c if ' ' <= c <= '~' else '?' for c in line.decode('ascii', 'replace'))[:80]
            raise Usage('the pins file %s, line %d, is not a full commit id of this %s repository (%d lower-case hex digits): %r'
                        % (path, n, fmt, width, shown))
        pins.add(line.decode('ascii'))
    return pins, sha256(data)


def cmd_bootstrap(a, workdir):
    policy = a.policy is not None
    if policy:
        if a.policy != OWNER_POLICY:
            raise Usage('--policy takes %s, not %r' % (OWNER_POLICY, a.policy))
        if not a.principal or not a.application:
            raise Usage('--policy %s needs --principal and --application' % OWNER_POLICY)
        if set(a.principal) & OW_PATTERN or not OW_PRINCIPAL.match(a.principal):
            raise Usage('--principal %r is not a literal principal' % a.principal)
        if not a.application.isascii() or not a.application.isprintable() or len(a.application) > OW_MAX_APP:
            raise Usage('--application %r is not printable ASCII' % a.application)
    elif a.principal is not None or a.application is not None or a.pins is not None:
        raise Usage('--principal, --application and --pins belong to --policy %s' % OWNER_POLICY)
    if not a.target:
        raise Usage('bootstrap: --target is missing: give the head of the target branch before the push or, for a pull request, the present head of its target branch. '
                    'Without it nothing says that the signed commit is the only one that lands')
    git = Git(a.repo)
    c = git.commit(a.commit)
    if c is None:
        raise Usage('%s is not a commit' % a.commit)
    target = git.commit(a.target)
    if target is None:
        raise Usage('--target %s is not a commit' % a.target)
    if policy and c != a.commit:
        raise Usage('--policy %s takes the full object id of the commit, not %r' % (OWNER_POLICY, a.commit))
    try:
        with open(a.owner_signers, 'rb') as f:
            owner = f.read(OW_MAX_FILE + 1) if policy else f.read()
    except OSError as e:
        raise Usage('cannot read the owner signers file %s: %s' % (a.owner_signers, e.strerror))
    raw = ow_exact_commit(git, c) if policy else None
    pins, pins_sha = ow_pins(a.pins, git.format) if a.pins is not None else (set(), None)

    def reject(why):
        print('bootstrap rejected: %s' % why)
        return 1
    parents = git.parents(c)
    if len(parents) != 1:
        return reject('item 1: the commit has %d parents, not one' % len(parents))
    if parents[0] != target:
        return reject("item 1: the commit's one parent %s is not the target %s" % (parents[0], target))
    if git.ls_tree(parents[0], '.check-record', recursive=False):
        return reject('item 1: the parent already has a .check-record entry; a change to the trust set goes through the gate')
    # --ignore-submodules=none: the .gitmodules of the checkout of --repo can have `ignore = all`, which leaves a gitlink out of the comparison
    rc, out, err = git.run('diff-tree', '-r', '-z', '--no-renames', '--no-commit-id', '--ignore-submodules=none', parents[0], c)
    if rc != 0:
        raise Usage('cannot compare the commit with its parent: %s' % err.decode(errors='replace').strip())
    fields = out.split(b'\0')
    changes = []
    for i in range(0, len(fields) - 1, 2):
        meta = fields[i].decode().split(' ')
        changes.append((meta[0].lstrip(':'), meta[1], meta[4], fields[i + 1].decode('utf-8', errors='surrogateescape')))
    wanted = {'.check-record/' + n for n in TRUST_FILES}
    if sorted(p for _, _, _, p in changes) != sorted(wanted) \
            or not all(st == 'A' and old == '000000' and new in ('100644', '100755') for old, new, st, _ in changes):
        # the path names are the subject's data, printed with ascii(): a newline in one would start a line of its own in the log (a runner's command)
        return reject('item 2: the commit does not differ from its parent only by adding the three trust files (%s%s)'
                      % (', '.join('%s %s' % (st, ascii(p)) for _, _, st, p in changes[:10]),
                         ', and %d more' % (len(changes) - 10) if len(changes) > 10 else ''))
    try:
        Trust.from_rev(git, c, workdir)
    except TrustError as e:
        return reject('item 2: %s' % e)
    if c in pins:
        # item 3 by the pin (rev 3 D9): c is the object whose bytes ow_exact_commit hashed again, read as stored
        print('bootstrap accepted pinned=%s policy=%s pins=sha256:%s' % (c, OWNER_POLICY, pins_sha))
        return 0
    payload, sig = split_signature(raw if policy else git.raw_commit(c), git.format)
    if payload is None:
        return reject('item 3: the commit carries no single commit signature')
    if policy:
        try:
            got = owner_check(owner, a.principal, a.application, 'git', payload, sig, workdir,
                              allowed_signers=read_trust_files(git, c)['allowed_signers'])
        except OwnerRefusal as e:
            return reject('item 3: policy %s: %s' % (OWNER_POLICY, e))
        print('bootstrap accepted signer=%s policy=%s type=%s key=%s flags=%s signers=sha256:%s (%s)'
              % (got['principal'], OWNER_POLICY, got['key_type'], got['key_fingerprint'],
                 'none' if got['flags'] is None else '0x%02x' % got['flags'], got['signers_sha256'], got['note']))
        return 0
    signers = Signers(owner, workdir)
    if len(sig) > MAX_SIG or not SIG_ARMOR.match(sig):
        return reject('item 3: the commit signature is not one armored SSH SIGNATURE block')
    sp = os.path.join(workdir, 'commit.sig')
    with open(sp, 'wb') as f:
        f.write(sig)
    rc, out, _ = run(['ssh-keygen', '-Y', 'find-principals', '-f', signers.path, '-s', sp])
    principals = out.decode(errors='replace').splitlines() if rc == 0 else []
    for p in principals:
        if signers.check(p, sig, payload, namespace='git', exact=False) is None:
            print('bootstrap accepted signer=%s' % p)
            return 0
    return reject('item 3: the commit signature does not verify against the owner signers file')


# ---------------------------------------------------------------------------------------------------------------- main

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def parser():
    p = Parser(prog='verify-record.py', allow_abbrev=False, description='The reference verifier of check-record/1.')
    sub = p.add_subparsers(dest='mode', parser_class=Parser)
    k = sub.add_parser('key', allow_abbrev=False)
    k.add_argument('keydir', nargs='?')
    for opt in ('--ledger', '--tree', '--base', '--digest', '--env', '--trust', '--trust-rev', '--repo', '--checks', '--expect'):
        k.add_argument(opt)
    k.add_argument('--pin', action='append', default=[])
    k.add_argument('--require-objects', action='store_true')
    k.add_argument('--no-lock', action='store_true')
    au = sub.add_parser('audit', allow_abbrev=False)
    au.add_argument('ledger')
    c = sub.add_parser('ci', allow_abbrev=False)
    for opt in ('--repo', '--commit'):
        c.add_argument(opt, required=True)
    for opt in ('--target', '--ref', '--digest', '--checks'):
        c.add_argument(opt)
    c.add_argument('--env', default='none')
    c.add_argument('--pin', action='append', default=[])
    c.add_argument('--require-objects', action='store_true')
    b = sub.add_parser('bootstrap', allow_abbrev=False)
    for opt in ('--repo', '--commit', '--owner-signers'):
        b.add_argument(opt, required=True)
    for opt in ('--target', '--policy', '--principal', '--application', '--pins'):
        b.add_argument(opt)
    return p


def main(argv):
    workdir = tempfile.mkdtemp(prefix='verify-record.')
    try:
        a = parser().parse_args(argv)
        if a.mode is None:
            raise Usage('give a mode: key, audit, ci or bootstrap')
        if a.mode == 'key' and a.expect and a.expect not in ('pass', 'fail', 'busy', 'none', 'invalid'):
            raise Usage('--expect is not a verdict')
        return {'key': cmd_key, 'audit': cmd_audit, 'ci': cmd_ci, 'bootstrap': cmd_bootstrap}[a.mode](a, workdir)
    except Usage as e:
        print('verify-record.py: %s' % e, file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(workdir, True)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
