#!/usr/bin/env python3
"""The reference verifier of check-record/2. It is written from the two texts alone, the statement document and the ledger document,
and imports nothing of qargi: the standard library, plus git and ssh-keygen.

Usage:
  verify-record.py key   [KEYDIR] [--ledger L --tree T --base B|root --digest D --env E] (--trust DIR | --repo R [--trust-rev REV])
                         [--repo R] [--require-objects] [--checks FILE [--pin FILE]...] [--no-lock] [--expect WORD]
  verify-record.py audit LEDGER
  verify-record.py ci    --repo R --commit C --target T --require-objects --record-ref ID|none --old-record-ref ID|none --env E
                         (--digest D | --checks FILE [--pin FILE]...)
  verify-record.py bootstrap --repo R --commit C --target T --owner-signers FILE
                         [--policy qargi-owner --principal P --application A [--pins PINS]]

key (ledger document, 11.1 and 11.2): verifies every record of one key directory and prints its verdict. KEYDIR is
LEDGER/check-record-2/<tree>/<base or root>/<digest>/<env>; --ledger and the four values name the same. The trust set comes from
--trust DIR, or else from the base commit in --repo (or --trust-rev REV). With --repo the subject commits are compared too; one that
is not there is passed over, unless --require-objects is given. --no-lock takes the key lock as free. Output: `ok NAME` or
`invalid NAME: why` for each record, `unexpected NAME`, `repeated seq NNNN`, then `verdict WORD`. Exit 0 when nothing is invalid,
unexpected or repeated, whatever the verdict, else 1. With --expect WORD: exit 0 only for that verdict.

audit (11.5): checks the ledger chain of LEDGER, the directory that holds check-record-2/. Prints `audit intact N`, or a
`broken: why` line for each problem and `audit broken N`. Exit 0 intact, 1 broken.

ci (11.4): decides whether commit C may land on T. T is the head of the target branch by the server's own record, never computed from
C. --record-ref is the object id that refs/check-record/2/<tree of C> has on the server, --old-record-ref that of
refs/check-record/1/<tree of C>, each as one `git ls-remote` for both full names gives it, or `none` when the server answered and does
not have the ref. Both refs have to be in --repo at these ids, with their whole history. The env and the checks are those that the
project requires. Prints `reject: why` lines and `ci accepted|rejected verdict=WORD tree=... base=... digest=... env=...`. Exit 0
accepted, 1 rejected. The decision holds for C on T with these two ids, and for nothing else. With --digest, a listed signer is taken
at its word for the steps that ran.

bootstrap (10.4): decides whether C, which adds the first trust set on T, lands on the owner's signature. FILE is an OpenSSH allowed
signers file from outside the repository. Prints `bootstrap accepted signer=P` or `bootstrap rejected: why`. Exit 0 accepted, 1
rejected.

bootstrap --policy qargi-owner (10.5): the stricter rule of qargi's own repository. C is named by its full id, and P alone may sign.
A refusal of the signature is `bootstrap rejected: item 3: policy qargi-owner: CODE: why`; an acceptance names the signer, the key,
its flags and the sha256 of FILE. PINS lists full commit ids, one on a line: a listed commit needs no signature.

In every mode, exit 2 means that nothing was decided: the call, the trust set of a key, a tool or the repository is not usable. Then
nothing is printed on standard output."""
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
import signal
import stat
import subprocess
import sys
import tempfile

VERSION = 'check-record/2'                    # the namespace of the signatures and the schema of the checks digest
TYPE = 'https://qargi.rettware.com/check-record/v2'
STATEMENT_TYPE = 'https://in-toto.io/Statement/v1'
PAYLOAD_TYPE = 'application/vnd.in-toto+json'
LEDGER_DIR = 'check-record-2'
MAX_STATEMENT, MAX_FILE = 1048576, 1398616
MAX_INT = 9007199254740991
MAX_CHECKS = 65536
NONE_SHA = 'e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe'
TRUST_FILES = ('allowed_signers', 'sandbox_profiles', 'envs')
RESULTS = ('pending', 'pass', 'fail', 'aborted')
STEP_REASONS = ('no-containment', 'exit', 'left-processes', 'worktree-changed', 'ignored-outside', 'ignored-special',
                'repo-changed', 'error')
SHELLS = ('bash -e -o pipefail -c', 'sh -e -c')

# What the texts do not bound. A repository or a ref beyond these is not accepted.
TIMEOUT, MAX_TIME = 60, 900                  # seconds for one call of a tool, and for the whole program
MAX_SMALL = 1048576                           # a trust file, a signers file
MAX_COMMIT, MAX_TREE = 4194304, 67108864
MAX_OBJECTS, MAX_BYTES = 200000, 268435456    # read from the repository in one call
MAX_PATHS = 50000                             # files of a mirror, names of a key directory, records of a ledger

HEX64 = re.compile(r'[0-9a-f]{64}\Z')
OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
RUN_ID = re.compile(r'[0-9a-f]{32}\Z')
ENV = re.compile(r'(?!\.\.?\Z)[A-Za-z0-9._-]{1,64}\Z')
NAME64 = re.compile(r'[A-Za-z0-9._-]{1,64}\Z')
PIN_NAME = re.compile(r'[A-Za-z0-9._-]{1,128}\Z')
COMMAND = re.compile(r'[\x21-\x7e][\x20-\x7e]*\Z')
PRINTABLE = re.compile(r'[\x20-\x7e]+\Z')
IGNORED = re.compile(r'(?!/|\./|\.\Z)(?!.*(?:\.\.|//))[\x21-\x29\x2b-\x3e\x40-\x5a\x5d-\x7e]+\Z')   # neither * ? [ nor a backslash
PRINCIPAL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}\Z')
TOOL = re.compile(r'[\x21-\x2e\x30-\x7e]+/[\x21-\x7e]+\Z')
HOST = re.compile(r'[\x21-\x7e]+\Z')
STAMP = re.compile(r'([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z\Z')
REC_NAME = re.compile(r'([0-9]{4})\.(pending|pass|fail|aborted)\.json\Z')
HEAD_LINE = re.compile(r'(0|[1-9][0-9]{0,15}) ([0-9a-f]{64}) (\S+)\n\Z')
B64 = r'[A-Za-z0-9+/]+={0,2}'
ENVELOPE = re.compile(r'\{"payload":"(%s)","payloadType":"%s","signatures":\[\{"keyid":"","sig":"(%s)"\}\]\}'
                      % (B64, re.escape(PAYLOAD_TYPE), B64))
SIGNER_LINE = re.compile(r'(\S+) namespaces="%s" ssh-ed25519 (%s)\Z' % (VERSION, B64))
PROFILE_LINE = re.compile(r'(\S+) (\S+)\Z')
ORDINARY = ('100644', '100755')


class Usage(Exception):
    """Nothing can be decided: exit 2."""


class TrustError(Exception):
    """A trust set that is missing or not valid."""


class NotReadable(Exception):
    """A file that is no record (ledger document, section 7)."""


class BadObject(Exception):
    """An object of the repository that is not what it has to be, or is over a limit."""


class Missing(BadObject):
    """An object that the repository does not have."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')


def b64_exact(text):
    """The bytes of standard base64 TEXT in its one spelling, or None."""
    try:
        data = base64.b64decode(text, validate=True)
    except ValueError:
        return None
    return data if base64.b64encode(data).decode('ascii') == text else None


def read_file(path, limit, what):
    """At most LIMIT + 1 bytes of the regular file PATH, links followed; Usage when it cannot be read."""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), 'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Usage('%s %s is not a regular file' % (what, path))
            return f.read(limit + 1)
    except OSError as e:
        raise Usage('cannot read %s %s: %s' % (what, path, e.strerror))


# ---------------------------------------------------------------------------------------------------------------- tools

def tool_path():
    """The absolute entries of PATH: any other would find a program in the directory the call was made from."""
    return os.pathsep.join(p for p in os.environ.get('PATH', os.defpath).split(os.pathsep) if os.path.isabs(p))


def tool(name):
    path = shutil.which(name, path=tool_path())
    if not path:
        raise Usage('%s is not installed: install it, or put its directory on PATH as an absolute path' % name)
    return path


def tool_env(workdir):
    """All of the environment that a tool gets. Nothing of the caller's is passed but PATH."""
    return {'PATH': tool_path(), 'HOME': workdir, 'TMPDIR': workdir, 'LC_ALL': 'C', 'TZ': 'UTC', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_ATTR_NOSYSTEM': '1', 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_NO_LAZY_FETCH': '1',
            'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0'}


def run(argv, workdir, data=b''):
    """(status, stdout, stderr) of a tool; Usage when it could not do its work, so that no verdict comes from that."""
    try:
        p = subprocess.run([tool(argv[0])] + argv[1:], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=tool_env(workdir), cwd=workdir, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Usage('%s could not be run: %s' % (argv[0], e))
    if p.returncode < 0:
        raise Usage('%s was ended by signal %d' % (argv[0], -p.returncode))
    return p.returncode, p.stdout, p.stderr


def said(err):
    return ascii(err.decode('ascii', 'replace').strip()[:300])


GIT = ['git', '--no-replace-objects', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false', '-c', 'protocol.allow=never']


PROCESSES = []     # what main has to end


class Commit:
    def __init__(self, tree, parents, raw):
        self.tree, self.parents, self.raw = tree, parents, raw


class Repo:
    """A repository, as its objects are stored. Its own configuration, grafts, replacement refs, shallow file and commit-graph have no
    say: git is asked there for places and names only, and the objects are read by a git in an empty repository made here, which has the
    object directory of the other one. Trees and commits are parsed here, and every object is hashed again."""

    def __init__(self, path, workdir):
        self.path, self.workdir = os.path.abspath(path), workdir
        self.objects = self.bytes = 0
        self.trees, self.commits, self.procs = {}, {}, {}
        rc, _, err = self.ask('rev-parse', '--git-dir')
        if rc != 0:
            raise Usage('--repo %s is not a git repository that can be read: %s' % (path, said(err)))
        rc, out, _ = self.ask('rev-parse', '--show-object-format')
        self.format = out.decode('ascii', 'replace').strip()
        if rc != 0 or self.format not in ('sha1', 'sha256'):
            raise Usage('the object format of %s is not known: git 2.36 or newer is needed' % path)
        self.width = 40 if self.format == 'sha1' else 64
        self.refuse_grafts(self.place('info/grafts'))
        self.store = os.path.join(workdir, 'store.git')
        rc, _, err = run(['git', 'init', '-q', '--bare', '--template=', '--object-format=' + self.format, self.store], workdir)
        if rc != 0:
            raise Usage('cannot make a repository to read with: %s' % said(err))
        self.object_dir = self.place('objects')

    def ask(self, *args):
        return run(GIT + ['-C', self.path] + list(args), self.workdir)

    def place(self, name):
        rc, out, err = self.ask('rev-parse', '--path-format=absolute', '--git-path', name)
        if rc != 0 or not out.startswith(b'/'):
            raise Usage('cannot find %s of %s: %s' % (name, self.path, said(err)))
        return os.fsdecode(out[:-1])

    @staticmethod
    def refuse_grafts(path):
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return
        except OSError as e:
            raise Usage('cannot look at the graft file %s: %s' % (path, e.strerror))
        if not stat.S_ISREG(st.st_mode) or st.st_size:
            raise Usage('the repository has a graft file that is not an empty file, which changes the parents that git shows: remove %s' % path)

    def resolve(self, rev, option):
        """The id of the commit that REV names."""
        rc, out, _ = self.ask('rev-parse', '--verify', '--quiet', '--end-of-options', rev + '^{commit}')
        oid = out.decode('ascii', 'replace').strip()
        if rc != 0 or not self.is_oid(oid):
            raise Usage('%s %s is not a commit of %s: fetch it, or give the right id' % (option, ascii(rev), self.path))
        return oid

    def ref(self, name):
        """The object id of the ref with exactly this full NAME, or None. (rev-parse would also take refs/heads/NAME for it.)"""
        rc, out, err = self.ask('for-each-ref', '--format=%(objectname) %(refname)', name)
        if rc != 0 or err.strip():
            raise Usage('cannot read the ref %s: %s' % (name, said(err)))
        if self.ask('symbolic-ref', '-q', name)[0] == 0:   # for-each-ref says nothing of one that leads nowhere
            raise Usage('the ref %s is a symbolic ref, which no fetch makes: delete it and fetch the ref' % name)
        for line in out.decode('ascii', 'replace').splitlines():
            oid, _, ref = line.partition(' ')
            if ref == name:
                return oid
        return None

    def is_oid(self, oid):
        return OID.match(oid) is not None and len(oid) == self.width

    def _reply(self, mode, oid):
        """The first line that `git cat-file MODE` answers for OID, and its output to read on from."""
        p = self.procs.get(mode)
        if p is None:
            env = dict(tool_env(self.workdir), GIT_DIR=self.store, GIT_OBJECT_DIRECTORY=self.object_dir)
            p = self.procs[mode] = subprocess.Popen([tool('git')] + GIT[1:] + ['cat-file', mode], stdin=subprocess.PIPE, env=env,
                                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=self.workdir)
            PROCESSES.append(p)
        try:
            p.stdin.write(oid.encode('ascii') + b'\n')
            p.stdin.flush()
            line = p.stdout.readline(4096)
        except OSError:
            line = b''
        if not line.endswith(b'\n'):
            raise Usage('git cat-file ended at the object %s: check the repository with git fsck' % oid)
        return line.decode('ascii', 'replace').split(), p.stdout

    def read(self, oid, kind, limit):
        """The bytes of the object OID, which has to be a KIND of at most LIMIT bytes."""
        head, _ = self._reply('--batch-check', oid)
        if head[1:] == ['missing']:
            raise Missing('the %s %s is not in the repository' % (kind, oid))
        if len(head) != 3 or head[1] != kind:
            raise BadObject('the object %s is not a %s' % (oid, kind))
        size = int(head[2])
        if size > limit:
            raise BadObject('the %s %s is larger than %d bytes' % (kind, oid, limit))
        self.objects += 1
        self.bytes += size
        if self.objects > MAX_OBJECTS or self.bytes > MAX_BYTES:
            raise BadObject('there is more to read than the %d objects or %d bytes that this verifier takes' % (MAX_OBJECTS, MAX_BYTES))
        head, pipe = self._reply('--batch', oid)
        data = pipe.read(size + 1)[:-1] if len(head) == 3 else b''
        if hashlib.new(self.format, b'%s %d\0' % (kind.encode('ascii'), len(data)) + data).hexdigest() != oid:
            raise Usage('the bytes stored for the object %s are not its own: check the repository with git fsck' % oid)
        return data

    def commit(self, oid):
        if oid not in self.commits:
            raw = self.read(oid, 'commit', MAX_COMMIT)
            lines = [line.partition(b' ') for line in raw.split(b'\n\n', 1)[0].split(b'\n')]
            n = 1
            while n < len(lines) and lines[n][0] == b'parent':
                n += 1
            ids = [value.decode('ascii', 'replace') for _, _, value in lines[:n]]
            if lines[0][0] != b'tree' or not all(map(self.is_oid, ids)) or any(k in (b'tree', b'parent') for k, _, _ in lines[n:]):
                raise BadObject('the commit %s is malformed' % oid)
            self.commits[oid] = Commit(ids[0], ids[1:], raw)
        return self.commits[oid]

    def tree(self, oid):
        """{name: (mode, oid)} of a tree object. The mode is written as it is stored; a directory is 40000 or 040000."""
        if oid not in self.trees:
            data, out, at, raw = self.read(oid, 'tree', MAX_TREE), {}, 0, self.width // 2
            while at < len(data):
                nul = data.find(b'\0', at)
                mode, space, name = data[at:nul].partition(b' ')
                at = nul + 1 + raw
                if nul < 0 or at > len(data) or not space or not re.match(rb'[0-7]{5,6}\Z', mode) or name in (b'', b'.', b'..') or b'/' in name:
                    raise BadObject('the tree %s is malformed' % oid)
                name = name.decode('utf-8', 'surrogateescape')
                if name in out:
                    raise BadObject('the tree %s has the name %s twice' % (oid, ascii(name)))
                out[name] = (mode.decode('ascii'), data[at - raw:at].hex())
            self.trees[oid] = out
        return self.trees[oid]

    def history(self, tip):
        """Every commit that can be reached from TIP; Usage when the history is cut."""
        seen, todo = {tip}, [tip]
        while todo:
            oid = todo.pop()
            try:
                parents = self.commit(oid).parents
            except Missing:
                raise Usage('the history of %s is cut at %s, which the repository does not have: fetch the whole history (no --depth)' % (tip, oid))
            new = [p for p in parents if p not in seen]
            seen.update(new)
            todo += new
        return seen


def is_dir(mode):
    return mode.lstrip('0') == '40000'


def is_zero(oid):
    return not oid.strip('0')


def files_below(repo, tree, depth):
    """[(mode, oid, path)] of what lies in a tree, directories opened to DEPTH levels. A directory that is not opened, because it is
    deeper or has the all-zero id, is an entry itself."""
    out, todo = [], [(tree, '', 1)]
    while todo:
        oid, at, level = todo.pop()
        for name, (mode, o) in repo.tree(oid).items():
            if is_dir(mode) and level < depth and not is_zero(o):
                todo.append((o, at + name + '/', level + 1))
            else:
                out.append((mode, o, at + name))
        if len(out) + len(todo) > MAX_PATHS:
            raise BadObject('the tree %s has more than %d paths' % (tree, MAX_PATHS))
    return out


def zero_directory(repo, trees):
    """Whether a directory with the all-zero id is anywhere in TREES; BadObject when one of their directories cannot be read."""
    seen, todo, zero = set(), list(trees), False
    while todo:
        oid = todo.pop()
        if oid not in seen:
            seen.add(oid)
            below = [o for mode, o in repo.tree(oid).values() if is_dir(mode)]
            zero = zero or any(map(is_zero, below))
            todo += [o for o in below if not is_zero(o)]
    return zero


# ---------------------------------------------------------------------------------------------------------------- the signature

ED25519_L = 2 ** 252 + 27742317777372353535851937790883648493


def ssh_string(data):
    return len(data).to_bytes(4, 'big') + data


ED25519 = ssh_string(b'ssh-ed25519')


def armor(blob):
    text = base64.b64encode(blob).decode('ascii')
    return ('-----BEGIN SSH SIGNATURE-----\n' + ''.join(text[i:i + 70] + '\n' for i in range(0, len(text), 70))
            + '-----END SSH SIGNATURE-----\n').encode('ascii')


def signature_key(sig):
    """The 51 bytes of the public key in the armored signature SIG, which has to have the form of the statement document, section 4."""
    lines = sig.split(b'\n')
    blob = b64_exact(b''.join(lines[1:-2]).decode('ascii', 'replace')) if len(sig) == 310 else None
    if not blob or len(blob) != 184:
        raise NotReadable('the signature is not the 310 bytes that ssh-keygen writes for an ssh-ed25519 key (hardware keys and '
                          'certificates are refused)')
    key, number = blob[14:65], blob[120:]
    form = (b'SSHSIG\0\0\0\1' + ssh_string(ED25519 + ssh_string(key[19:])) + ssh_string(VERSION.encode('ascii')) + ssh_string(b'')
            + ssh_string(b'sha512') + ssh_string(ED25519 + ssh_string(number)))
    if blob != form or armor(blob) != sig:
        raise NotReadable('the signature has not the form of an ssh-ed25519 signature in the namespace %s' % VERSION)
    if int.from_bytes(number[32:], 'little') >= ED25519_L:
        raise NotReadable('the number S of the signature is not below the group order')
    return key


def pae(statement):
    return b'DSSEv1 %d %s %d %s' % (len(PAYLOAD_TYPE), PAYLOAD_TYPE.encode('ascii'), len(statement), statement)


# ---------------------------------------------------------------------------------------------------------------- the statement

def _no_dups(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError('a key stands twice in an object')
    return out


def _integer(text):
    if text.startswith('-') or len(text) > 16 or int(text) > MAX_INT:
        raise ValueError('the number %s is not an integer from 0 to %d' % (text[:40], MAX_INT))
    return int(text)


def _no_number(text):
    raise ValueError('%s is not an integer' % text[:40])


def parse_statement(data):
    """The parse of canonical JSON (statement document, section 2.1)."""
    if len(data) > MAX_STATEMENT:
        raise NotReadable('the statement is larger than %d bytes' % MAX_STATEMENT)
    if re.search(rb'[^\x20-\x7e]', data) or b'\\' in re.sub(rb'\\["\\]', b'', data):
        raise NotReadable('the statement holds a byte or an escape that is not printable ASCII')
    try:
        obj = json.loads(data.decode('ascii'), object_pairs_hook=_no_dups, parse_int=_integer, parse_float=_no_number,
                         parse_constant=_no_number)
        same = canonical(obj) == data
    except (ValueError, RecursionError) as e:
        raise NotReadable('the statement is not JSON of this form: %s' % ascii(str(e)[:200]))
    if not same:
        raise NotReadable('the statement is not the canonical JSON of its own parse')
    return obj


def checks_digest(file_sha, pins):
    """Statement document, section 3.2. PINS: [(name, sha256)] in the order of their names."""
    return sha256(canonical({'file_sha256': file_sha, 'pins': [{'name': n, 'sha256': s} for n, s in pins], 'schema': VERSION}))


def covered(path, declared):
    for d in declared:
        d = d[:-1] if d.endswith('/') else d
        if path == d or path.startswith(d + '/'):
            return True
    return False


def need(good, why):
    if not good:
        raise NotReadable(why)


def is_int(v):
    return type(v) is int


def matches(v, pattern):
    return type(v) is str and pattern.match(v) is not None


def fields(v, *names):
    return type(v) is dict and set(v) == set(names)


def null_or(v, pattern):
    return v is None or matches(v, pattern)


def is_time(v):
    m = STAMP.match(v) if type(v) is str else None
    try:
        return m is not None and datetime.datetime(*map(int, m.groups())) is not None
    except ValueError:
        return False


PREDICATE = ('result', 'key', 'parents', 'checks', 'steps', 'failedStep', 'reason', 'ignored', 'runner', 'runId', 'seq', 'prev', 'ledgerSeq',
             'ledgerPrev', 'treePrev', 'startedAt', 'endedAt', 'log')


def check_statement(st, sha):
    """Statement document, section 3; raises NotReadable for the first rule that ST breaks."""
    need(fields(st, '_type', 'subject', 'predicateType', 'predicate'), 'the statement has not exactly the four fields of a statement')
    need(st['_type'] == STATEMENT_TYPE, '_type is not %s' % STATEMENT_TYPE)
    need(st['predicateType'] == TYPE, 'predicateType is not %s' % TYPE)
    subject = st['subject']
    need(type(subject) is list and len(subject) == 1 and fields(subject[0], 'digest') and fields(subject[0]['digest'], 'gitCommit')
         and matches(subject[0]['digest']['gitCommit'], OID), 'subject is not one entry with a digest gitCommit and nothing else')
    width = len(subject[0]['digest']['gitCommit'])
    p = st['predicate']
    need(type(p) is dict, 'predicate is not an object')
    need(set(p) == set(PREDICATE), 'the predicate has a field too many or too few: %s' % ascii(', '.join(sorted(set(p) ^ set(PREDICATE)))[:200]))

    def oid(v):
        return matches(v, OID) and len(v) == width
    key, parents, result = p['key'], p['parents'], p['result']
    need(type(result) is str and result in RESULTS, 'result is not one of %s' % ', '.join(RESULTS))
    need(fields(key, 'tree', 'base', 'checksDigest', 'env') and oid(key['tree']) and (key['base'] is None or oid(key['base']))
         and matches(key['checksDigest'], HEX64) and matches(key['env'], ENV), 'key is not {tree, base, checksDigest, env}')
    need(type(parents) is list and all(map(oid, parents)), 'parents is not a list of object ids of the length of the subject')
    need(key['base'] == (parents[0] if parents else None), 'key.base is not the first of parents')

    checks = p['checks']
    need(fields(checks, 'fileSha256', 'pins', 'ignoredPaths') and matches(checks['fileSha256'], HEX64) and type(checks['pins']) is list
         and type(checks['ignoredPaths']) is list, 'checks is not {fileSha256, pins, ignoredPaths}')
    need(all(fields(x, 'name', 'sha256') and matches(x['name'], PIN_NAME) and matches(x['sha256'], HEX64) for x in checks['pins']),
         'checks.pins is not a list of {name, sha256}')
    names = [x['name'] for x in checks['pins']]
    need(names == sorted(set(names)), 'checks.pins is not sorted by name, or has a name twice')
    need(key['checksDigest'] == checks_digest(checks['fileSha256'], [(x['name'], x['sha256']) for x in checks['pins']]),
         'key.checksDigest is not the digest of checks')
    need(all(matches(x, IGNORED) for x in checks['ignoredPaths']), 'checks.ignoredPaths holds a path that no checks file can declare')

    steps = p['steps']
    need(type(steps) is list and steps and all(fields(s, 'name', 'command', 'result', 'exit', 'seconds', 'reason') for s in steps),
         'steps is not a list of one or more steps with their six fields')
    for s in steps:
        need(matches(s['name'], NAME64) and matches(s['command'], COMMAND), 'the name or the command of a step has not its form')
        need((s['exit'] is None or is_int(s['exit']) and s['exit'] <= 255) and (s['seconds'] is None or is_int(s['seconds'])),
             'exit or seconds of the step %s has not its form' % s['name'])
        if s['result'] == 'not-run':
            need(s['exit'] is None and s['seconds'] is None and s['reason'] is None, 'the step %s did not run and has an exit, seconds or a reason' % s['name'])
        elif s['result'] == 'pass':
            need(s['exit'] == 0 and s['seconds'] is not None and s['reason'] is None,
                 'the step %s passed, and exit is not 0, seconds is missing or a reason is there' % s['name'])
        elif s['result'] == 'fail':
            need(type(s['reason']) is str and s['reason'] in STEP_REASONS, 'the step %s failed without a reason that exists' % s['name'])
            need(s['reason'] != 'exit' or s['exit'], 'the step %s failed by its exit status, and exit is null or 0' % s['name'])
        else:
            raise NotReadable('the result of the step %s is not pass, fail or not-run' % s['name'])
    need(len({s['name'] for s in steps}) == len(steps), 'two steps have the same name')

    ignored = p['ignored']
    need(type(ignored) is list and all(fields(e, 'path', 'type', 'sha256') and matches(e['path'], PRINTABLE) and type(e['type']) is str
                                       and e['type'] in ('file', 'symlink') and matches(e['sha256'], HEX64) for e in ignored),
         'ignored is not a list of {path, type, sha256}')
    paths = [e['path'] for e in ignored]
    need(paths == sorted(set(paths)), 'ignored is not sorted by path, or has a path twice')

    runner = p['runner']
    need(fields(runner, 'host', 'sandbox', 'shell', 'signer', 'tool'), 'runner is not {host, sandbox, shell, signer, tool}')
    need(matches(runner['host'], HOST), 'runner.host is empty, or not printable ASCII without a space')
    need(fields(runner['sandbox'], 'id', 'sha256') and matches(runner['sandbox']['id'], NAME64) and matches(runner['sandbox']['sha256'], HEX64),
         'runner.sandbox is not {id, sha256}')
    need(type(runner['shell']) is str and runner['shell'] in SHELLS, 'runner.shell is neither `%s` nor `%s`' % SHELLS)
    need(matches(runner['signer'], PRINCIPAL), 'runner.signer is not a principal')
    need(matches(runner['tool'], TOOL), 'runner.tool is not NAME/VERSION')

    need(matches(p['runId'], RUN_ID), 'runId is not 32 lowercase hex characters')
    need(is_int(p['seq']) and p['seq'] <= 9999, 'seq is not an integer from 0 to 9999')
    need(is_int(p['ledgerSeq']), 'ledgerSeq is not an integer')
    need(null_or(p['prev'], HEX64) and null_or(p['ledgerPrev'], HEX64) and null_or(p['treePrev'], HEX64),
         'prev, ledgerPrev or treePrev is neither null nor a sha256')
    need((p['prev'] is None) == (p['seq'] == 0), 'prev has to be null in the record of seq 0, and only there')
    need(p['seq'] != 0 or result == 'pending', 'the record of seq 0 is not pending')
    need((p['ledgerPrev'] is None) == (p['ledgerSeq'] == 0), 'ledgerPrev has to be null in the record of ledgerSeq 0, and only there')
    need(p['treePrev'] is not None or p['seq'] == 0, 'treePrev is null in a record of a seq above 0')
    need(p['treePrev'] != sha, 'treePrev names the record itself')
    need(is_time(p['startedAt']) and (p['endedAt'] is None or is_time(p['endedAt'])), 'startedAt or endedAt is not a real time YYYY-MM-DDTHH:MM:SSZ')
    log = p['log']
    need(log is None or fields(log, 'sha256', 'bytes') and matches(log['sha256'], HEX64) and is_int(log['bytes']), 'log is neither null nor {sha256, bytes}')

    ran = [s['result'] for s in steps]
    interrupted = result == 'fail' and p['reason'] == 'interrupted'
    failed = ran.index('fail') if result == 'fail' and 'fail' in ran else None
    if result == 'pass':
        need(set(ran) == {'pass'}, 'a step of a pass did not pass')
        need(all(covered(x, checks['ignoredPaths']) for x in paths), 'a pass lists an ignored file outside every declared path')
    elif result == 'fail' and not interrupted:
        need(failed is not None and ran == ['pass'] * failed + ['fail'] + ['not-run'] * (len(ran) - failed - 1),
             'the steps of a fail are not some that passed, one that failed and the rest not run')
    else:
        need(set(ran) == {'not-run'}, 'a step has a result in a record that is pending, aborted or interrupted')
        need(not ignored, 'ignored files are listed in a record that is pending, aborted or interrupted')
    step, reason = (None, None) if failed is None else (steps[failed]['name'], steps[failed]['reason'])
    if interrupted or result == 'aborted':
        reason = 'interrupted' if interrupted else 'infrastructure'
    need(p['failedStep'] == step, 'failedStep is not %s' % (step or 'null'))
    need(p['reason'] == reason, 'reason is not %s' % (reason or 'null'))
    need((p['endedAt'] is None) == (result == 'pending'), 'endedAt has to be null in a pending record, and only there')
    if result != 'aborted':
        need((log is None) == (result == 'pending' or interrupted), 'log has to be null in a pending or interrupted record, and set in a pass and in any other fail')


class Rec:
    """A readable record: the statement's hash and predicate, and what the signature is about."""

    def __init__(self, data):
        need(len(data) <= MAX_FILE, 'the file is larger than %d bytes' % MAX_FILE)
        m = ENVELOPE.fullmatch(data.decode('latin-1'))
        need(m, 'the file is not one envelope of %s: another field, order, spacing, payload type or number of signatures' % VERSION)
        statement, self.sig = b64_exact(m.group(1)), b64_exact(m.group(2))
        need(statement is not None and self.sig is not None, 'the payload or the signature is not base64 in its one spelling')
        self.sig_key = signature_key(self.sig)
        self.sha = sha256(statement)
        obj = parse_statement(statement)
        check_statement(obj, self.sha)
        self.statement = statement
        self.p = obj['predicate']
        self.commit = obj['subject'][0]['digest']['gitCommit']
        self.seq, self.result, self.signer = self.p['seq'], self.p['result'], self.p['runner']['signer']
        k = self.p['key']
        self.key = (k['tree'], k['base'], k['checksDigest'], k['env'])
        self.sandbox = (self.p['runner']['sandbox']['id'], self.p['runner']['sandbox']['sha256'])


# ---------------------------------------------------------------------------------------------------------------- trust set

def _trust_lines(name, data):
    if len(data) > MAX_SMALL:
        raise TrustError('.check-record/%s is larger than %d bytes' % (name, MAX_SMALL))
    if re.search(rb'[^\n\x20-\x7e]', data):
        raise TrustError('.check-record/%s holds a byte outside printable ASCII and LF' % name)
    seen = set()
    for line in data.decode('ascii').split('\n'):
        if line == '' or line.startswith('#'):
            continue
        if line in seen:
            raise TrustError('.check-record/%s repeats the line %r' % (name, line[:200]))
        seen.add(line)
        yield line


def parse_signers(data):
    """{the 51 bytes of a key: its principal}."""
    out = {}
    for line in _trust_lines('allowed_signers', data):
        m = SIGNER_LINE.match(line)
        if not m or not PRINCIPAL.match(m.group(1)):
            raise TrustError('.check-record/allowed_signers: %r is not `PRINCIPAL namespaces="%s" ssh-ed25519 KEY`' % (line[:200], VERSION))
        key = b64_exact(m.group(2))
        if key is None or len(key) != 51 or not key.startswith(ED25519 + b'\0\0\0\x20'):
            raise TrustError('.check-record/allowed_signers: the key of %s is not an ssh-ed25519 public key' % m.group(1))
        if key in out:
            raise TrustError('.check-record/allowed_signers: one key stands on two lines, for %s and %s' % (out[key], m.group(1)))
        out[key] = m.group(1)
    return out


def parse_profiles(data):
    out = set()
    for line in _trust_lines('sandbox_profiles', data):
        m = PROFILE_LINE.match(line)
        if not m or not NAME64.match(m.group(1)) or not HEX64.match(m.group(2)):
            raise TrustError('.check-record/sandbox_profiles: %r is not `ID SHA256`' % line[:200])
        if m.group(1) == 'none' and m.group(2) != NONE_SHA:
            raise TrustError('.check-record/sandbox_profiles: the sha256 of `none` is not that of the built-in profile')
        out.add(m.groups())
    return out


def parse_envs(data):
    out = set(_trust_lines('envs', data))
    for line in out:
        if not ENV.match(line):
            raise TrustError('.check-record/envs: %r is not an env id' % line[:200])
    return out


class Trust:
    def __init__(self, files, workdir):
        """FILES: {name: bytes} (ledger document, section 10.3)."""
        for name in TRUST_FILES:
            if name not in files:
                raise TrustError('the trust set has no .check-record/%s' % name)
        self.signers = parse_signers(files['allowed_signers'])
        self.profiles = parse_profiles(files['sandbox_profiles'])
        self.envs = parse_envs(files['envs'])
        if not self.signers:
            raise TrustError('.check-record/allowed_signers lists no signer')
        if all(name == 'none' for name, _ in self.profiles):
            raise TrustError('.check-record/sandbox_profiles lists no profile other than none')
        if not self.envs:
            raise TrustError('.check-record/envs lists no env')
        self.workdir, self.checked = workdir, {}

    @classmethod
    def from_dir(cls, d, workdir):
        files = {}
        for name in TRUST_FILES:
            path = os.path.join(d, name)
            if os.path.islink(path):
                raise TrustError('%s is a link, not an ordinary file' % path)
            if os.path.lexists(path):
                files[name] = read_file(path, MAX_SMALL, 'the trust file')
        return cls(files, workdir)

    def signature_problem(self, rec):
        """None when the signature of REC is a good one of its signer (statement document, section 4), else why not."""
        if self.signers.get(rec.sig_key) != rec.signer:
            return 'the key that signed it is not listed for %s' % rec.signer
        at = (rec.sha, rec.sig)
        if at not in self.checked:
            signers, sig = os.path.join(self.workdir, 'record.signers'), os.path.join(self.workdir, 'record.sig')
            line = '%s namespaces="%s" ssh-ed25519 %s\n' % (rec.signer, VERSION, base64.b64encode(rec.sig_key).decode('ascii'))
            for path, data in ((signers, line.encode('ascii')), (sig, rec.sig)):
                with open(path, 'wb') as f:
                    f.write(data)
            rc, _, _ = run(['ssh-keygen', '-Y', 'verify', '-n', VERSION, '-f', signers, '-I', rec.signer, '-s', sig], self.workdir,
                           pae(rec.statement))
            self.checked[at] = rc == 0
        return None if self.checked[at] else 'the signature does not verify'


def trust_files(repo, commit):
    """{name: bytes} of the trust files in the tree of COMMIT."""
    mode, oid = repo.tree(repo.commit(commit).tree).get('.check-record', ('', ''))
    if not mode:
        raise TrustError('the commit %s has no .check-record entry' % commit)
    if not is_dir(mode):
        raise TrustError('.check-record of the commit %s is not a directory' % commit)
    files, entries = {}, repo.tree(oid)
    for name in TRUST_FILES:
        if name in entries:
            mode, oid = entries[name]
            if mode not in ORDINARY:
                raise TrustError('.check-record/%s of the commit %s is not an ordinary file' % (name, commit))
            files[name] = repo.read(oid, 'blob', MAX_SMALL)
    return files


def trust_at(repo, commit, workdir):
    """The trust set of COMMIT; TrustError when it has none that is valid, Usage when the repository lacks a part of it."""
    try:
        return Trust(trust_files(repo, commit), workdir)
    except Missing as e:
        raise Usage('the trust set of %s cannot be read: %s: fetch the commit with its files' % (commit, e))
    except BadObject as e:
        raise TrustError(str(e))


# ---------------------------------------------------------------------------------------------------------------- key directory

class Ctx:
    """How one key directory is judged. key: (tree, base or None, digest, env); repo: a Repo for the subject commits, or None;
    checks: what read_checks gives, or None; lock: `held` or `free`; keydir: the directory whose logs are compared, or None; late: a
    function that says why the pass of a Rec does not count in a mirror, or None."""

    def __init__(self, trust, key, repo=None, require_objects=False, checks=None, lock='free', principal=None, keydir=None, late=None):
        self.trust, self.key, self.repo, self.require_objects, self.checks = trust, key, repo, require_objects, checks
        self.lock, self.principal, self.keydir, self.late = lock, principal, keydir, late


class Entry:
    """A file with the name of a record: rec, or why it is not readable."""

    def __init__(self, data=None, why=None):
        self.rec, self.why = None, why
        if data is not None:
            try:
                self.rec = Rec(data)
            except NotReadable as e:
                self.why = str(e)


def disk_entry(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), 'rb') as f:
            if stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return Entry(f.read(MAX_FILE + 1))
    except OSError as e:
        return Entry(why='it cannot be read: %s' % e.strerror)
    return Entry(why='it is not a regular file')


def disk_names(d):
    """The sorted names of a directory; [] when there is none."""
    try:
        with os.scandir(d) as it:
            names = [e.name for _, e in zip(range(MAX_PATHS + 1), it)]
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Usage('cannot list %s: %s' % (d, e.strerror))
    if len(names) > MAX_PATHS:
        raise Usage('%s has more than %d names' % (d, MAX_PATHS))
    return sorted(names)


def log_problem(path, log):
    """Why the log file PATH is not the LOG of its record; None when it is, or is not there."""
    h, n = hashlib.sha256(), 0
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), 'rb') as f:
            st = os.fstat(f.fileno())
            if stat.S_ISREG(st.st_mode) and st.st_size == log['bytes']:
                while n < log['bytes']:
                    chunk = f.read(min(1 << 20, log['bytes'] - n))
                    if not chunk:
                        break
                    h.update(chunk)
                    n += len(chunk)
                if n == log['bytes'] and h.hexdigest() == log['sha256']:
                    return None
    except FileNotFoundError:
        return None
    except OSError as e:
        return 'its log cannot be read: %s' % e.strerror
    return 'the log beside it is not the one that it names'


def subject_problems(ctx, rec):
    """Ledger document, 11.1, item 7."""
    if len(rec.commit) != ctx.repo.width:
        return ['its object ids are not of the format %s of the repository' % ctx.repo.format]
    try:
        commit = ctx.repo.commit(rec.commit)
    except Missing:
        return ['its commit %s is not in the repository' % rec.commit] if ctx.require_objects else []
    except BadObject as e:
        return [str(e)]
    out = []
    if commit.tree != rec.key[0]:
        out.append('the tree of its commit is not key.tree')
    if commit.parents != rec.p['parents']:
        out.append('the parents of its commit are not parents')
    return out


def record_problems(rec, seq, result, ctx):
    """Ledger document, 11.1, without the chain."""
    out = []
    if (rec.seq, rec.result) != (seq, result):
        out.append('its seq or result is not that of its name')
    if rec.key != ctx.key:
        out.append('its key is not that of its directory')
    if ctx.principal is not None and rec.signer != ctx.principal:
        out.append('its signer %s is not that of its directory' % rec.signer)
    if rec.sandbox not in ctx.trust.profiles:
        out.append('its sandbox profile %s with this sha256 is not listed' % rec.sandbox[0])
    if rec.key[3] not in ctx.trust.envs:
        out.append('its env %s is not listed' % rec.key[3])
    if ctx.repo is not None:
        out += subject_problems(ctx, rec)
    if ctx.checks is not None:
        checks = rec.p['checks']
        if rec.key[2] != ctx.checks.digest:
            out.append('its checks digest is not that of the checks file and the pins given')
        if [(s['name'], s['command']) for s in rec.p['steps']] != ctx.checks.steps or checks['ignoredPaths'] != ctx.checks.ignored:
            out.append('its steps, commands or ignored paths are not those of the checks file given')
    why = ctx.trust.signature_problem(rec)
    return out + [why] if why else out


def chain_problems(rec, before):
    """Section 8 of the ledger document. BEFORE: the valid records of the seq before."""
    prev = next((b for b in before if b.sha == rec.p['prev']), None)
    if prev is None:
        return ['prev names no valid record of the seq before']
    if rec.result == 'pending':
        return [] if prev.result == 'aborted' else ['a pending record follows a %s one' % prev.result]
    if prev.result != 'pending':
        return ['a %s record follows a %s one' % (rec.result, prev.result)]
    same = [('subject', rec.commit, prev.commit), ('runner.sandbox', rec.sandbox, prev.sandbox), ('runner.signer', rec.signer, prev.signer)]
    same += [(f, rec.p[f], prev.p[f]) for f in ('key', 'parents', 'checks', 'runId')]
    return ['%s is not that of the pending record before it' % f for f, a, b in same if a != b]


class KeyResult:
    def __init__(self):
        self.files = []            # (name, Rec or None, [why it is not valid])
        self.unexpected = []
        self.repeated = []
        self.valid = {}            # seq -> [Rec]
        self.verdict = self.last = None

    def well_formed(self):
        return not self.unexpected and not self.repeated and not any(why for _, _, why in self.files)

    def before(self, rec):
        return next((b for b in self.valid.get(rec.seq - 1, []) if b.sha == rec.p['prev']), None)


def judge(entries, ctx):
    """The KeyResult of {name: Entry} (Entry None for a name that is not a record's)."""
    res, count = KeyResult(), {}
    for name in sorted(entries):
        m = REC_NAME.match(name)
        if not m:
            res.unexpected.append(name)
            continue
        seq, result, e = int(m.group(1)), m.group(2), entries[name]
        count[seq] = count.get(seq, 0) + 1
        why = [e.why] if e.rec is None else record_problems(e.rec, seq, result, ctx)
        if not why and seq > 0:
            why = chain_problems(e.rec, res.valid.get(seq - 1, []))
        if not why and ctx.keydir is not None and e.rec.p['log'] is not None:
            why = [w for w in [log_problem(os.path.join(ctx.keydir, '%04d.log' % (seq - 1)), e.rec.p['log'])] if w]
        if not why and ctx.late is not None and result == 'pass':
            why = [w for w in [ctx.late(e.rec)] if w]
        if not why:
            res.valid.setdefault(seq, []).append(e.rec)
        res.files.append((name, e.rec, why))
    res.repeated = sorted(s for s, n in count.items() if n > 1)
    if any(r.result == 'fail' for rs in res.valid.values() for r in rs):
        res.verdict = 'fail'
    elif not res.well_formed():
        res.verdict = 'invalid'
    elif not res.files:
        res.verdict = 'none'
    else:
        res.last = res.valid[max(res.valid)][0]
        res.verdict = {'pending': 'busy' if ctx.lock == 'held' else 'fail', 'pass': 'pass', 'aborted': 'none'}[res.last.result]
    return res


def lock_state(keydir):
    """`held` when a process has KEYDIR/lock. The file is never created."""
    try:
        fd = os.open(os.path.join(keydir, 'lock'), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return 'free'
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as e:
        return 'held' if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN) else 'free'
    finally:
        os.close(fd)
    return 'free'


class Checks:
    def __init__(self, digest, steps, ignored):
        self.digest, self.steps, self.ignored = digest, steps, ignored


def read_checks(path, pin_paths):
    """The Checks of a checks file and its pins; Usage when section 4 or 5 of the ledger document refuses them."""
    def refuse(why):
        raise Usage('the checks file %s is refused: %s' % (path, why))
    data = read_file(path, MAX_CHECKS, 'the checks file')
    if len(data) > MAX_CHECKS:
        refuse('it is larger than %d bytes' % MAX_CHECKS)
    if re.search(rb'[^\n\x20-\x7e]', data):
        refuse('it holds a byte outside LF and printable ASCII')
    steps, ignored = [], []
    for n, line in enumerate(data.decode('ascii').split('\n'), 1):
        if line == '' or line.startswith('#'):
            continue
        name, _, rest = line.partition(' ')
        if name == '!ignored' and IGNORED.match(rest):
            ignored.append(rest)
        elif NAME64.match(name) and COMMAND.match(rest):
            steps.append((name, rest))
        else:
            refuse('line %d is no comment, no `!ignored PATH` and no `NAME COMMAND`' % n)
    if not steps:
        refuse('it has no step')
    if len({name for name, _ in steps}) != len(steps):
        refuse('two steps have the same name')
    pins = {}
    for p in pin_paths:
        name, h = os.path.basename(p), hashlib.sha256()
        if not PIN_NAME.match(name) or name in pins:
            raise Usage('the pin %s has a name that is not [A-Za-z0-9._-]{1,128}, or that another pin has' % ascii(p))
        try:
            with os.fdopen(os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), 'rb') as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    raise Usage('the pin %s is not a regular file' % p)
                for chunk in iter(lambda: f.read(1 << 20), b''):
                    h.update(chunk)
        except OSError as e:
            raise Usage('cannot read the pin %s: %s' % (p, e.strerror))
        pins[name] = h.hexdigest()
    return Checks(checks_digest(sha256(data), sorted(pins.items())), steps, ignored)


def cmd_key(a, workdir, say):
    values = {'tree': a.tree, 'base': a.base, 'digest': a.digest, 'env': a.env}
    if a.keydir:
        keydir = a.keydir
    elif a.ledger and all(values.values()):
        keydir = os.path.join(a.ledger, LEDGER_DIR, a.tree, a.base, a.digest, a.env)
    else:
        raise Usage('key: give KEYDIR, or --ledger with --tree, --base, --digest and --env')
    parts = (['-'] * 4 + os.path.abspath(keydir).split(os.sep))[-4:]
    tree, base, digest, env = parts
    if not (OID.match(tree) and (base == 'root' or OID.match(base)) and HEX64.match(digest) and ENV.match(env)):
        raise Usage('%s is not a key directory <tree>/<base or root>/<digest>/<env>' % keydir)
    for (option, given), part in zip(values.items(), parts):
        if given not in (None, part):
            raise Usage('--%s %s is not that part of the key directory, %s' % (option, given, part))
    key = (tree, None if base == 'root' else base, digest, env)
    if a.pin and not a.checks:
        raise Usage('--pin needs --checks')
    if a.require_objects and not a.repo:
        raise Usage('--require-objects needs --repo')
    repo = Repo(a.repo, workdir) if a.repo else None
    try:
        if a.trust:
            trust = Trust.from_dir(a.trust, workdir)
        elif repo is None:
            raise Usage('key: give --trust DIR, or --repo REPO to read the trust set from the base')
        elif not a.trust_rev and key[1] is None:
            raise Usage('a key without a base needs --trust DIR')
        else:
            trust = trust_at(repo, repo.resolve(a.trust_rev or key[1], '--trust-rev' if a.trust_rev else 'the base'), workdir)
    except TrustError as e:
        raise Usage('there is no valid trust set to judge with: %s' % e)
    checks = read_checks(a.checks, a.pin) if a.checks else None
    # The lock comes before the names: a run that ends in between has written its last record by then.
    lock = 'free' if a.no_lock else lock_state(keydir)
    names = [n for n in disk_names(keydir) if n != 'lock' and not n.endswith('.log') and not n.startswith('.')]
    entries = {n: disk_entry(os.path.join(keydir, n)) if REC_NAME.match(n) else None for n in names}
    res = judge(entries, Ctx(trust, key, repo=repo, require_objects=a.require_objects, checks=checks, lock=lock, keydir=keydir))
    for name, _, why in res.files:
        say('invalid %s: %s' % (name, '; '.join(why)) if why else 'ok %s' % name)
    for n in res.unexpected:
        say('unexpected %s' % ascii(n)[1:-1])
    for s in res.repeated:
        say('repeated seq %04d' % s)
    say('verdict %s' % res.verdict)
    if a.expect:
        return 0 if res.verdict == a.expect else 1
    return 0 if res.well_formed() else 1


# ---------------------------------------------------------------------------------------------------------------- audit

def cmd_audit(a, workdir, say):
    root = os.path.join(a.ledger, LEDGER_DIR)
    for d in (a.ledger, root):
        if os.path.lexists(d) and not os.path.isdir(d):
            raise Usage('%s is not a directory' % d)
    broken, recs, at_seq = [], [], {}
    dirs = ['']
    for level in range(4):
        below = []
        for d in dirs:
            below += [os.path.join(d, n) for n in disk_names(os.path.join(root, d)) if os.path.isdir(os.path.join(root, d, n))]
        dirs = below
    for d in dirs:
        for name in disk_names(os.path.join(root, d)):
            if REC_NAME.match(name):
                path = os.path.join(d, name)
                e = disk_entry(os.path.join(root, path))
                if e.rec is None:
                    broken.append('%s is not a record: %s' % (ascii(path)[1:-1], e.why))
                else:
                    recs.append((e.rec.p['ledgerSeq'], e.rec.p['ledgerPrev'], e.rec.sha, path))
                if len(recs) + len(broken) > MAX_PATHS:
                    raise Usage('the ledger has more than %d records' % MAX_PATHS)
    for r in sorted(recs):
        at_seq.setdefault(r[0], []).append(r)
    expected = 0
    for seq in sorted(at_seq):
        if seq != expected:
            broken.append('no record has a ledgerSeq from %d to %d' % (expected, seq - 1))
        expected = seq + 1
        if len(at_seq[seq]) > 1:
            broken.append('the ledgerSeq %d stands in %s' % (seq, ', '.join(ascii(r[3])[1:-1] for r in at_seq[seq][:10])))
        before = {r[2] for r in at_seq.get(seq - 1, [])}
        for _, prev, _, path in at_seq[seq]:
            if seq and prev not in before:
                broken.append('%s: ledgerPrev names no record of the ledgerSeq %d' % (ascii(path)[1:-1], seq - 1))
    head = os.path.join(root, 'HEAD')
    if os.path.lexists(head):
        try:
            m = HEAD_LINE.match(read_file(head, 65536, 'the file').decode('latin-1'))
        except Usage:
            m = None
        last = at_seq[max(at_seq)] if at_seq else []
        if not m:
            broken.append('HEAD is not one line `LEDGERSEQ HASH PATH`')
        elif (int(m.group(1)), m.group(2), m.group(3)) not in [(r[0], r[2], r[3]) for r in last]:
            broken.append('HEAD does not name the last record, its hash and its path')
    elif recs:
        broken.append('HEAD is missing, and the ledger holds records')
    for b in broken:
        say('broken: %s' % b)
    say('audit %s %d' % ('broken' if broken else 'intact', len(recs)))
    return 1 if broken else 0


# ---------------------------------------------------------------------------------------------------------------- mirror and CI

PLACE = ('the tree', 'the base', 'the checks digest', 'the env', 'the signer', 'the seq', 'the result')


def place_of(path):
    """(base, digest, env, principal, seq, result) of a path of section 9.3, or None."""
    parts = path.split('/')
    m = REC_NAME.match(parts[-1])
    if (len(parts) != 5 or not m or not (parts[0] == 'root' or OID.match(parts[0])) or not HEX64.match(parts[1])
            or not ENV.match(parts[2]) or not PRINCIPAL.match(parts[3])):
        return None
    return tuple(parts[:4]) + (int(m.group(1)), m.group(2))


class Mirror:
    """What a record ref shows: keys {(base, digest, env): {principal: {name: Entry}}}, records {hash: Rec} of all readable files, stray
    [(path, why)] of the files that do not belong where they are, and first, the hash of the first root or None."""

    def __init__(self, repo, tree, chain):
        self.repo, self.entries, self.ends = repo, {}, {}
        self.keys, self.records, self.stray = {}, {}, []
        for mode, oid, path in files_below(repo, repo.commit(chain[-1]).tree, 5):
            place = place_of(path)
            if place is None or is_dir(mode):
                self.stray.append((path, 'it is not at a path <base or root>/<checks digest>/<env>/<principal>/NNNN.RESULT.json'))
                continue
            e = self.entry(oid)
            if mode not in ORDINARY:
                self.stray.append((path, 'it is not an ordinary file'))
            elif e.rec is None:
                self.stray.append((path, e.why))
            else:
                r = e.rec
                says = (r.key[0], r.key[1] or 'root', r.key[2], r.key[3], r.signer, r.seq, r.result)
                wrong = ['%s %s, not %s' % (what, x, y) for what, x, y in zip(PLACE, says, (tree,) + place) if x != y]
                if wrong:
                    self.stray.append((path, 'it says ' + ', '.join(wrong)))
            if e.rec is not None:
                self.records[e.rec.sha] = e.rec
            self.keys.setdefault(place[:3], {}).setdefault(place[3], {})[path.rsplit('/', 1)[1]] = e
        self.first = self.first_root(chain)

    def entry(self, oid):
        if oid not in self.entries:
            try:
                self.entries[oid] = Entry(self.repo.read(oid, 'blob', MAX_FILE))
            except BadObject as e:
                self.entries[oid] = Entry(why=str(e))
        return self.entries[oid]

    def first_root(self, chain):
        """Section 11.4, item 8. CHAIN: the first-parent history, oldest first."""
        trees = [self.repo.commit(commit).tree for commit in chain]
        if zero_directory(self.repo, trees):
            return None
        for tree in trees:
            added = [oid for mode, oid, path in files_below(self.repo, tree, 5) if not is_dir(mode) and place_of(path)]
            if added:
                roots = [e.rec.sha for e in map(self.entry, added) if e.rec is not None and e.rec.p['treePrev'] is None]
                return roots[0] if len(roots) == 1 and not any(map(is_zero, added)) else None
        return None

    def late(self, rec):
        """Why the pass REC does not count, or None: its treePrev chain has to end at the first root."""
        walk = []
        while rec is not None and rec.sha not in self.ends:
            self.ends[rec.sha] = None
            walk.append(rec.sha)
            prev = rec.p['treePrev']
            if prev is None:
                self.ends[rec.sha] = rec.sha
                break
            rec = self.records.get(prev)
        end = self.ends[rec.sha] if rec is not None else None
        self.ends.update(dict.fromkeys(walk, end))
        if end is None:
            return 'its treePrev chain leads to a record that is missing'
        return None if end == self.first else 'its treePrev chain ends at a late root (item 8)'

    def verdict(self, tree, place, trust, checks=None):
        """The mirror verdict of a key (section 11.4), and {principal: KeyResult}."""
        base, digest, env = place
        results = {}
        for principal, entries in sorted(self.keys.get(place, {}).items()):
            results[principal] = judge(entries, Ctx(trust, (tree, None if base == 'root' else base, digest, env), repo=self.repo,
                                                    require_objects=True, checks=checks, principal=principal, late=self.late))
        words = [r.verdict for r in results.values()]
        return next((w for w in ('fail', 'invalid', 'pass') if w in words), 'none'), results


def audit_warnings(mirror):
    """The audit of section 11.5 as far as a mirror allows it: the links between neighbours of one principal."""
    out, by = [], {}
    for rec in mirror.records.values():
        by.setdefault(rec.signer, {}).setdefault(rec.p['ledgerSeq'], []).append(rec)
    for signer, seqs in sorted(by.items()):
        for seq, recs in sorted(seqs.items()):
            if len(recs) > 1:
                out.append('%s has %d records with the ledgerSeq %d' % (signer, len(recs), seq))
            below = {b.sha for b in seqs.get(seq - 1, [])}
            if below and any(r.p['ledgerPrev'] not in below for r in recs):
                out.append('%s: the record of the ledgerSeq %d does not name the one before it' % (signer, seq))
    return out


def old_record(repo, commits, base, env):
    """The path of an old record of BASE and ENV in one of COMMITS (section 9.5), or None. Every tree of the history has to be readable."""
    trees = {repo.commit(commit).tree: commit for commit in sorted(commits)}
    if zero_directory(repo, trees):
        raise BadObject('a directory in its history has the all-zero id')
    for top, commit in sorted(trees.items(), key=lambda x: x[1]):
        mode, oid = repo.tree(top).get(base, ('', ''))
        for digest, (m, d) in sorted(repo.tree(oid).items() if is_dir(mode) else ()):
            m, e = repo.tree(d).get(env, ('', '')) if is_dir(m) else ('', '')
            name = first_file(repo, e) if is_dir(m) else None
            if name is not None:
                return '%s/%s/%s/%s of the commit %s' % (base, digest, env, name, commit)
    return None


def first_file(repo, tree):
    """The path of some file in TREE, or None when it holds none."""
    seen, todo = {tree}, [(tree, '')]
    while todo:
        oid, at = todo.pop()
        for name, (mode, o) in repo.tree(oid).items():
            if not is_dir(mode):
                return at + name
            if o not in seen:
                seen.add(o)
                todo.append((o, at + name + '/'))
    return None


def given_ref(repo, name, given, option):
    """The id of the ref NAME, or None, when --repo shows what the caller was told by the server; Usage otherwise."""
    if given != 'none' and (not repo.is_oid(given) or is_zero(given)):
        raise Usage('%s takes the full object id that %s has on the server, or none, not %s' % (option, name, ascii(given)[:100]))
    here = repo.ref(name)
    if given == 'none':
        if here is not None:
            raise Usage('%s says none, and %s is in the repository, at %s: ask the server again (git ls-remote), and delete the local ref '
                        'if the server does not have it' % (option, name, here))
        return None
    if here != given:
        raise Usage('%s says %s, and %s in the repository is %s: ask the server for the id and fetch the ref, in this order'
                    % (option, given, name, 'at %s' % here if here else 'not there'))
    return given


def cmd_ci(a, workdir, say):
    for given, option, what in (
            (a.target, '--target', 'the head of the target branch before the push or, for a pull request, the present head of its target '
                                   'branch, from the server and not computed from the commit'),
            (a.require_objects, '--require-objects', 'the flag itself: the commit of every record has to be in --repo'),
            (a.env, '--env', 'the env id that the project requires, or none'),
            (a.record_ref, '--record-ref', 'the object id that refs/check-record/2/<tree> has on the server, or none'),
            (a.old_record_ref, '--old-record-ref', 'the object id that refs/check-record/1/<tree> has on the server, or none'),
            (a.digest or a.checks, '--checks or --digest', 'the checks file that the project requires, with its pins, or their digest')):
        if not given:
            raise Usage('ci: %s is missing: give %s' % (option, what))
    if a.digest and (a.checks or a.pin):
        raise Usage('ci: give --digest, or --checks with its pins, not both')
    if a.digest and not HEX64.match(a.digest):
        raise Usage('--digest is not 64 lowercase hex characters')
    if not ENV.match(a.env):
        raise Usage('--env is not an env id')
    checks = read_checks(a.checks, a.pin) if a.checks else None
    digest = checks.digest if checks else a.digest
    repo = Repo(a.repo, workdir)
    c, target = repo.resolve(a.commit, '--commit'), repo.resolve(a.target, '--target')
    try:
        tree, parents = repo.commit(c).tree, repo.commit(c).parents
    except BadObject as e:
        raise Usage('--commit cannot be judged: %s' % e)
    names = ['refs/check-record/%d/%s' % (n, tree) for n in (2, 1)]
    tips = [given_ref(repo, name, given, option) for name, given, option in
            zip(names, (a.record_ref, a.old_record_ref), ('--record-ref', '--old-record-ref'))]
    return decide(a, workdir, say, repo, c, target, tree, parents, digest, checks, names, tips)


def decide(a, workdir, say, repo, c, target, tree, parents, digest, checks, names, tips):
    """Section 11.4. Everything that can end without a decision comes before the first line that is said."""
    base = parents[0] if parents else 'root'
    reasons, notes, commits, word = [], [], [None, None], 'none'
    for i, (name, tip) in enumerate(zip(names, tips)):
        try:
            commits[i] = tip and repo.history(tip)
        except BadObject as e:
            reasons.append('item %d: the history of %s cannot be read: %s' % ((4, 12)[i], name, e))
    try:
        trust = trust_at(repo, target, workdir)
    except TrustError as e:
        trust = None
        reasons.append('item 1: the target %s has no valid trust set (%s): only the bootstrap rule can accept a commit there' % (target, e))
    if not parents or parents[0] != target:
        reasons.append('item 2: the first parent of the commit, %s, is not the target %s: put the commit on the present head' % (base, target))
    if trust and a.env not in trust.envs:
        reasons.append('item 3: the env %s is not listed in .check-record/envs of the target' % a.env)
    if tips[0] is None:
        reasons.append('item 4: there is no record ref %s: gate the commit and push its records' % names[0])
    elif commits[0]:
        merges = sorted(m for m in commits[0] if len(repo.commit(m).parents) > 1)
        if merges:
            reasons.append('item 10: the history of %s holds a commit with more than one parent: %s' % (names[0], ', '.join(merges[:5])))
        chain = [tips[0]]
        while repo.commit(chain[-1]).parents:
            chain.append(repo.commit(chain[-1]).parents[0])
        try:
            mirror = Mirror(repo, tree, chain[::-1])
        except BadObject as e:
            reasons.append('item 9: %s cannot be read whole: %s' % (names[0], e))
        else:
            word = judge_mirror(mirror, trust, tree, (base, digest, a.env), checks, reasons, notes)
    try:
        if '.check-record' in repo.tree(repo.commit(c).tree):
            trust_at(repo, c, workdir)
    except Missing as e:
        raise Usage('--commit cannot be judged: %s: fetch the commit with its files' % e)
    except (BadObject, TrustError) as e:
        reasons.append('item 11: the commit has a .check-record entry and no valid trust set (%s): no commit on top of it could be gated' % e)
    if commits[1]:
        try:
            found = old_record(repo, commits[1], target, a.env)
        except BadObject as e:
            reasons.append('item 12: %s cannot be read whole: %s' % (names[1], e))
        else:
            if found:
                reasons.append('item 12: %s has a record of version 1 for this tree, target and env, %s: change the content of the commit, '
                               'or put it on another base' % (names[1], ascii(found)[1:-1]))
    for n in notes:
        say(n)
    for r in reasons:
        say('reject: %s' % r)
    say('ci %s verdict=%s tree=%s base=%s digest=%s env=%s' % ('rejected' if reasons else 'accepted', word, tree, base, digest, a.env))
    return 1 if reasons else 0


def judge_mirror(mirror, trust, tree, place, checks, reasons, notes):
    """Items 4 to 9 of section 11.4; the mirror verdict of the key."""
    for path, why in mirror.stray[:5]:
        reasons.append('item 9: the file %s of the record ref does not belong there: %s' % (ascii(path), why))
    if len(mirror.stray) > 5:
        reasons.append('item 9: %d more files of the record ref do not belong where they are' % (len(mirror.stray) - 5))
    lost = sorted((r.p['treePrev'], sha) for sha, r in mirror.records.items() if r.p['treePrev'] is not None and r.p['treePrev'] not in mirror.records)
    for prev, sha in lost[:5]:
        reasons.append('item 7: the record %s names in treePrev the record %s, which the record ref does not have' % (sha, prev))
    if mirror.first is None:
        reasons.append('item 8: the record ref has no first root, so no pass of it counts')
    notes += ['audit: %s' % w for w in audit_warnings(mirror)[:20]]
    if trust is None:
        return 'none'
    word, results = mirror.verdict(tree, place, trust, checks)
    for principal, res in results.items():
        notes += ['note: %s/%s: %s' % (principal, name, '; '.join(why)) for name, _, why in res.files if why]
    if word != 'pass':
        reasons.append('item 4: the verdict of the key in the record ref is %s' % word)
    elif not any(res.verdict == 'pass' and 'none' not in (res.last.sandbox[0], res.before(res.last).sandbox[0]) for res in results.values()):
        reasons.append('item 5: every pass of the key was made without a sandbox, under the profile none')
    for other in sorted(mirror.keys):
        if other != place and (other[0], other[2]) == (place[0], place[2]):
            w, _ = mirror.verdict(tree, other, trust)
            if w in ('fail', 'invalid'):
                reasons.append('item 6: the same tree, base and env has the verdict %s under the checks digest %s' % (w, other[1]))
    return word


# ---------------------------------------------------------------------------------------------------------------- bootstrap

def split_signature(raw, fmt):
    """(payload, signature) of a commit with exactly one signature, the payload as git signs it; (None, None) for any other."""
    head, sep, body = raw.partition(b'\n\n')
    payload, sigs, cur = [], [], None
    for line in head.split(b'\n'):
        if line.startswith(b' ') and cur is not None:
            cur.append(line[1:])
            continue
        cur = None
        name, _, value = line.partition(b' ')
        if name in (b'gpgsig', b'gpgsig-sha256'):
            cur = [value]
            sigs.append((name, cur))
        else:
            payload.append(line)
    if [name for name, _ in sigs] != [b'gpgsig' if fmt == 'sha1' else b'gpgsig-sha256']:
        return None, None
    return b'\n'.join(payload) + sep + body, b'\n'.join(sigs[0][1]) + b'\n'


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


def ow_keygen_verify(signers_data, sig_blob, message, principal, namespace, when, workdir):
    """(status, first line) of `ssh-keygen -Y verify` on the snapshot of the signers file and the parsed signature bytes, at WHEN
    (-O verify-time, TZ=UTC so that valid-before is read in UTC), with no agent and no git variables."""
    d = tempfile.mkdtemp(prefix='owner.', dir=workdir)
    sf, sg = os.path.join(d, 'owner_signers'), os.path.join(d, 'sig')
    for path, content in ((sf, signers_data), (sg, armor(sig_blob))):
        with open(path, 'wb') as f:
            f.write(content)
    rc, out, err = run(['ssh-keygen', '-Y', 'verify', '-f', sf, '-I', principal, '-n', namespace, '-s', sg,
                        '-O', 'verify-time=' + when.strftime('%Y%m%d%H%M%S')], workdir, message)
    text = (out + err).decode('utf-8', 'replace').strip()
    return rc, text.splitlines()[0] if text else ''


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


def ow_pins(path, fmt):
    """(set of commit ids, sha256 of the file) of the pins file PATH: one full commit id per line in the object format
    FMT, blank lines (empty, or spaces and tabs only) ignored. Usage for anything else: an abbreviated id, an id of the other format, a
    pattern, a comment, upper case, white space around an id, bytes that are not ASCII, a file larger than OW_MAX_FILE."""
    width = 64 if fmt == 'sha256' else 40
    data = read_file(path, OW_MAX_FILE, 'the pins file')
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


def changes(repo, old, new):
    """[(word, path)] of every entry that differs between two trees, as they are stored; it ends once there are more than 20."""
    out, todo = [], [(old, new, '')]
    while todo and len(out) <= 20:
        a, b, at = todo.pop()
        left, right = repo.tree(a) if a else {}, repo.tree(b) if b else {}
        for name in sorted(set(left) | set(right)):
            x, y = left.get(name), right.get(name)
            if x == y:
                continue
            dirs = [e is not None and is_dir(e[0]) and not is_zero(e[1]) for e in (x, y)]
            if (x is None or dirs[0]) and (y is None or dirs[1]) and (x is None or y is None or x[0] == y[0]) \
                    and all(e is None or repo.tree(e[1]) for e in (x, y)):
                todo.append((x and x[1], y and y[1], at + name + '/'))
            elif x is None and y[0] in ORDINARY:
                out.append(('adds', at + name))
            else:
                out.append(('adds, not as an ordinary file,' if x is None else 'removes' if y is None else 'changes', at + name))
    return out


def owner_signature(owner, payload, sig, workdir):
    """(principal, None) for a commit signature that section 10.4, item 3 accepts, else (None, why)."""
    try:
        blob = ow_dearmor(sig)
        wire = OwWire(blob[10:], 'the SSHSIG blob')
        key = wire.string(65536)
        for _ in range(3):
            wire.string(65536)
        names = [OwWire(key, "the signature's key").name(), OwWire(wire.string(65536), 'the signature').name()]
        wire.end()
        if blob[:10] != b'SSHSIG\0\0\0\1':
            return None, 'the commit signature is not SSHSIG version 1'
        if any(n.startswith(('sk-', 'webauthn-')) for n in names) and not ow_signature(sig)['flags'] & 0x01:
            return None, 'the signature of the hardware key does not show touch (flag 0x01): sign again and touch the key'
    except OwnerRefusal as e:
        return None, str(e)
    signers, path = os.path.join(workdir, 'owner.signers'), os.path.join(workdir, 'commit.sig')
    for p, data in ((signers, owner), (path, armor(blob))):
        with open(p, 'wb') as f:
            f.write(data)
    rc, out, _ = run(['ssh-keygen', '-Y', 'find-principals', '-f', signers, '-s', path], workdir)
    for principal in out.decode('utf-8', 'replace').splitlines()[:100] if rc == 0 else []:
        if run(['ssh-keygen', '-Y', 'verify', '-n', 'git', '-I', principal, '-f', signers, '-s', path], workdir, payload)[0] == 0:
            return principal, None
    return None, 'the commit signature does not verify for a principal of the owner signers file in the namespace git'


def cmd_bootstrap(a, workdir, say):
    policy = a.policy is not None
    if policy:
        if a.policy != OWNER_POLICY:
            raise Usage('--policy takes %s, not %r' % (OWNER_POLICY, a.policy))
        if not a.principal or not a.application:
            raise Usage('--policy %s needs --principal and --application' % OWNER_POLICY)
        if not OW_PRINCIPAL.match(a.principal):
            raise Usage('--principal %r is not a literal principal' % a.principal)
        if not a.application.isascii() or not a.application.isprintable() or len(a.application) > OW_MAX_APP:
            raise Usage('--application %r is not printable ASCII' % a.application)
    elif a.principal is not None or a.application is not None or a.pins is not None:
        raise Usage('--principal, --application and --pins belong to --policy %s' % OWNER_POLICY)
    if not a.target:
        raise Usage('bootstrap: --target is missing: give the head of the target branch before the push or, for a pull request, the present '
                    'head of its target branch. Without it nothing says that the signed commit is the only one that lands')
    repo = Repo(a.repo, workdir)
    c, target = repo.resolve(a.commit, '--commit'), repo.resolve(a.target, '--target')
    if policy and c != a.commit:
        raise Usage('--policy %s takes the full object id of the commit, not %r' % (OWNER_POLICY, a.commit))
    limit = OW_MAX_FILE if policy else MAX_SMALL
    owner = read_file(a.owner_signers, limit, 'the owner signers file')
    if len(owner) > limit and not policy:
        raise Usage('the owner signers file %s is larger than %d bytes' % (a.owner_signers, limit))
    pins, pins_sha = ow_pins(a.pins, repo.format) if a.pins is not None else (set(), None)

    def reject(why):
        say('bootstrap rejected: %s' % why)
        return 1
    try:
        commit, parent = repo.commit(c), repo.commit(target)
        if len(commit.parents) != 1:
            return reject('item 1: the commit has %d parents, not one' % len(commit.parents))
        if commit.parents[0] != target:
            return reject("item 1: the commit's one parent %s is not the target %s" % (commit.parents[0], target))
        if '.check-record' in repo.tree(parent.tree):
            return reject('item 1: the parent already has a .check-record entry; a change to the trust set goes through the gate')
        found = changes(repo, parent.tree, commit.tree)
        if sorted(found) != sorted(('adds', '.check-record/' + n) for n in TRUST_FILES):
            return reject('item 2: the commit does not differ from its parent only by adding the three trust files: it %s%s'
                          % (', '.join('%s %s' % (w, ascii(p)) for w, p in found[:10]) or 'changes nothing', ', and more' if len(found) > 10 else ''))
        files = trust_files(repo, c)
        Trust(files, workdir)
    except Missing as e:
        raise Usage('the commit cannot be judged: %s: fetch the commit and its parent with their files' % e)
    except (BadObject, TrustError) as e:
        return reject('item 2: %s' % e)
    if c in pins:
        say('bootstrap accepted pinned=%s policy=%s pins=sha256:%s' % (c, OWNER_POLICY, pins_sha))
        return 0
    payload, sig = split_signature(commit.raw, repo.format)
    if payload is None:
        return reject('item 3: the commit does not carry exactly one commit signature')
    if policy:
        try:
            got = owner_check(owner, a.principal, a.application, 'git', payload, sig, workdir, allowed_signers=files['allowed_signers'])
        except OwnerRefusal as e:
            return reject('item 3: policy %s: %s' % (OWNER_POLICY, e))
        say('bootstrap accepted signer=%s policy=%s type=%s key=%s flags=%s signers=sha256:%s (%s)'
            % (got['principal'], OWNER_POLICY, got['key_type'], got['key_fingerprint'],
               'none' if got['flags'] is None else '0x%02x' % got['flags'], got['signers_sha256'], got['note']))
        return 0
    principal, why = owner_signature(owner, payload, sig, workdir)
    if why:
        return reject('item 3: %s' % why)
    say('bootstrap accepted signer=%s' % principal)
    return 0


# ---------------------------------------------------------------------------------------------------------------- main

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


class Once(argparse.Action):
    """An option that may stand once: with two values, the caller and the reader of the log could each mean another one."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            raise Usage('%s is given twice' % option_string)
        setattr(namespace, self.dest, values)


def parser():
    p = Parser(prog='verify-record.py', allow_abbrev=False, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='mode', parser_class=Parser)
    options = {
        'key': ('', '--ledger --tree --base --digest --env --trust --trust-rev --repo --checks --expect', '--require-objects --no-lock'),
        'audit': ('', '', ''),
        'ci': ('--repo --commit', '--target --digest --checks --env --record-ref --old-record-ref', '--require-objects'),
        'bootstrap': ('--repo --commit --owner-signers', '--target --policy --principal --application --pins', '')}
    for mode, (required, optional, flags) in options.items():
        m = sub.add_parser(mode, allow_abbrev=False)
        for o in (required + ' ' + optional).split():
            m.add_argument(o, action=Once, required=o in required.split())
        for o in flags.split():
            m.add_argument(o, action='store_true')
        if mode in ('key', 'ci'):
            m.add_argument('--pin', action='append', default=[])
        if mode == 'key':
            m.add_argument('keydir', nargs='?')
        if mode == 'audit':
            m.add_argument('ledger')
    return p


def too_long(signum, frame):
    raise Usage('there was no decision within %d seconds' % MAX_TIME)


def main(argv):
    lines, workdir = [], None
    try:
        a = parser().parse_args(argv)
        if a.mode is None:
            raise Usage('give a mode: key, audit, ci or bootstrap (--help explains them)')
        if a.mode == 'key' and a.expect and a.expect not in ('pass', 'fail', 'busy', 'none', 'invalid'):
            raise Usage('--expect is not a verdict')
        signal.signal(signal.SIGALRM, too_long)
        signal.alarm(MAX_TIME)
        workdir = tempfile.mkdtemp(prefix='verify-record.')
        rc = {'key': cmd_key, 'audit': cmd_audit, 'ci': cmd_ci, 'bootstrap': cmd_bootstrap}[a.mode](a, workdir, lines.append)
        signal.alarm(0)
        sys.stdout.write(''.join(line + '\n' for line in lines))
        sys.stdout.flush()
        return rc
    except Usage as e:
        print('verify-record.py: %s' % e, file=sys.stderr)
    except Exception as e:   # python would end with 1, which is a decision
        print('verify-record.py: nothing was decided, an error of this program: %s: %s' % (type(e).__name__, ascii(str(e)[:300])), file=sys.stderr)
    finally:
        signal.alarm(0)
        while PROCESSES:
            p = PROCESSES.pop()
            p.kill()
            p.communicate()
        if workdir:
            shutil.rmtree(workdir, True)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
