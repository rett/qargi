#!/usr/bin/env python3
"""Signed marshal records: payload, OpenSSH ed25519 signature, allowed signers file and accepted high-water mark. A library and a command line (python3 -I).

Signing makes a forged or altered record detectable; it cannot stop a deletion or a rewind. The private key is only ever named by its path.
Environment: QARGI_MARSHAL_KEYGEN, the key tool; QARGI_MARSHAL_SIGN_TIMEOUT, seconds for one call of it.
Exit status: 0; 1 not verified, or `signers remove` of a principal that is not listed; 2 the call is wrong or could not be done."""
import argparse, base64, binascii, fcntl, getpass, hashlib, json, os, re, shutil, signal, socket, stat, subprocess, sys, tempfile

NS = 'qargi-marshal'
CHECK_RECORD_NS = 'check-record/2'
PAYLOAD_NS = 'qargi-marshal-r2'   # the `ns` inside the payload, not the ssh namespace: a signature of a record on refs/qargi/r2/ is none on another ref namespace
PAYLOAD_V = 1
KINDS = ('features', 'done')
MAX_ARMOR = 2048
MAX_MESSAGE = 8192        # also the largest payload of a namespace not in MAX_PAYLOAD
MAX_STATEMENT = 1024 * 1024   # of a check record; what is signed is dsse_head() and the statement
DSSE_PAYLOAD_TYPE = 'application/vnd.in-toto+json'


def dsse_head(length):
    """What the pre-authentication encoding of DSSE puts before a payload of LENGTH bytes."""
    return b'DSSEv1 %d %s %d ' % (len(DSSE_PAYLOAD_TYPE), DSSE_PAYLOAD_TYPE.encode(), length)


MAX_PAYLOAD = {NS: MAX_MESSAGE, CHECK_RECORD_NS: len(dsse_head(MAX_STATEMENT)) + MAX_STATEMENT, 'qargi-suite-run/1': 1024 * 1024}
MAX_FILE = 1024 * 1024
PRINCIPAL_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}')
NS_MAX = 64
# Nothing the allowed signers format reads as a pattern or a separator ('*', '?', '!', ',', '"') and no white space.
NS_RE = re.compile(r'(?=[a-z0-9./-]{1,%d}\Z)[a-z0-9][a-z0-9.-]{0,%d}(?:/[a-z0-9][a-z0-9.-]{0,%d})*' % (NS_MAX, NS_MAX - 1, NS_MAX - 1))
OID_RE = re.compile(r'[0-9a-f]{40}([0-9a-f]{24})?')
NAME_RE = re.compile(r'[a-z0-9]+(-[a-z0-9]+)*')
B64_RE = re.compile(r'[A-Za-z0-9+/]+={0,2}')
BEGIN = '-----BEGIN SSH SIGNATURE-----'
END = '-----END SSH SIGNATURE-----'
_SIGNER_RES = {}
OTHER_NS_RE = re.compile(PRINCIPAL_RE.pattern + r' namespaces="([^"]*)" ')
COMMENT_RE = re.compile(r"(?: [ -&(-~]*)?")   # no single quote: it would end the word in the printed command


class SignError(Exception):
    pass


def principal_ok(p):
    return isinstance(p, str) and PRINCIPAL_RE.fullmatch(p) is not None


def _ns_ok(ns):
    return isinstance(ns, str) and NS_RE.fullmatch(ns) is not None


def max_payload(ns):
    return MAX_PAYLOAD.get(ns, MAX_MESSAGE) if isinstance(ns, str) else MAX_MESSAGE


def signer_re(ns=NS):
    """One allowed signers line of `ns`. OpenSSH trusts a line whatever its comment holds, so any comment matches here; signers_add takes fewer. SignError for a malformed namespace."""
    if not _ns_ok(ns):
        raise SignError('%r is not a namespace' % (ns,))
    r = _SIGNER_RES.get(ns)
    if r is None:
        r = _SIGNER_RES[ns] = re.compile(r'(?P<p>%s) namespaces="%s" (?P<t>ssh-ed25519) (?P<k>[A-Za-z0-9+/]+={0,2})(?:[ \r][^\n]*)?'
                                         % (PRINCIPAL_RE.pattern, re.escape(ns)))
    return r


def timeout_secs():
    try:
        t = float(os.environ.get('QARGI_MARSHAL_SIGN_TIMEOUT', '10'))
    except ValueError:
        return 10.0
    return t if t > 0 else 10.0


def _check_json(v, depth=0):
    if depth > 20:
        raise ValueError('nested too deeply')
    if v is None or isinstance(v, (bool, int, str)):
        return
    if isinstance(v, float):
        raise ValueError('a float has no canonical form here')
    if isinstance(v, (list, tuple)):
        for x in v:
            _check_json(x, depth + 1)
    elif isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str):
                raise ValueError('a key that is not a string')
            _check_json(x, depth + 1)
    else:
        raise ValueError('%s has no JSON form' % type(v).__name__)


def canonical_json(obj):
    """The one byte form that is signed; ValueError for a float, a non-string key or a type JSON has no form for."""
    _check_json(obj)
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')


def signed_payload(project, feature, kind, rev, parent, lead, record):
    """The bytes a record's signature covers. `record` is the whole record including its sig_v and signer."""
    if not isinstance(project, str) or not isinstance(feature, str):
        raise ValueError('project and feature are strings')
    if kind not in KINDS:
        raise ValueError('kind is features or done')
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
        raise ValueError('rev is a non-negative integer')
    if parent is not None and not (isinstance(parent, str) and OID_RE.fullmatch(parent)):
        raise ValueError('parent is a commit id or null')
    if lead is not None and not isinstance(lead, str):
        raise ValueError('lead is a string or null')
    if not isinstance(record, dict):
        raise ValueError('record is an object')
    return canonical_json({'v': PAYLOAD_V, 'ns': PAYLOAD_NS, 'project': project, 'feature': feature, 'kind': kind, 'rev': rev,
                           'parent': parent, 'lead': lead, 'record_sha256': hashlib.sha256(canonical_json(record)).hexdigest()})


def record_ident(record, parent):
    """(rev, sha256 of the canonical form, parent oid or None), or None. Two commits with one identity carry the same signed record, whatever their oids."""
    try:
        rev = record.get('rev')
        if type(rev) is not int or rev < 0:
            return None
        return rev, hashlib.sha256(canonical_json(record)).hexdigest(), parent
    except (ValueError, AttributeError):
        return None


def parse_armor(armored):
    """(text ending in a newline, "") or ("", why): exactly one block and nothing else."""
    if isinstance(armored, (bytes, bytearray)):
        try:
            armored = bytes(armored).decode('ascii')
        except UnicodeDecodeError:
            return '', 'the signature is not ASCII'
    if not isinstance(armored, str) or not armored:
        return '', 'no signature'
    if len(armored) > MAX_ARMOR:
        return '', 'the signature is over %d bytes' % MAX_ARMOR
    if not all(c == '\n' or ' ' <= c <= '~' for c in armored):
        return '', 'the signature has a control or non-ASCII character'
    if armored.count(BEGIN) != 1 or armored.count(END) != 1:
        return '', 'the signature is not exactly one block'
    lines = armored.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    if len(lines) < 3 or lines[0] != BEGIN or lines[-1] != END:
        return '', 'the signature is not exactly one block'
    if not all(B64_RE.fullmatch(ln) for ln in lines[1:-1]):
        return '', 'the signature body is not base64'
    return '\n'.join(lines) + '\n', ''


ED25519 = 'ssh-ed25519'


def _wire_strings(blob, count):
    out, o = [], 0
    for _ in range(count):
        if o + 4 > len(blob):
            return None
        n = int.from_bytes(blob[o:o + 4], 'big')
        if o + 4 + n > len(blob):
            return None
        out.append(blob[o + 4:o + 4 + n])
        o += 4 + n
    return out, blob[o:]


def _is_ed25519_blob(blob):
    p = _wire_strings(blob, 2)
    return bool(p) and p[0][0] == ED25519.encode() and len(p[0][1]) == 32 and p[1] == b''


def signature_kind(arm):
    """(key type, algorithm) or None. A security-key signature names sk-*, which nothing here accepts."""
    try:
        blob = base64.b64decode(''.join(arm.strip().split('\n')[1:-1]), validate=True)
    except (ValueError, binascii.Error):
        return None
    if blob[:6] != b'SSHSIG' or len(blob) < 10 or int.from_bytes(blob[6:10], 'big') != 1:
        return None
    p = _wire_strings(blob[10:], 5)
    if not p:
        return None
    key, _ns, _reserved, _hash, sig = p[0]
    k, s = _wire_strings(key, 1), _wire_strings(sig, 1)
    if not k or not s:
        return None
    ktype, alg = k[0][0].decode('ascii', 'replace'), s[0][0].decode('ascii', 'replace')
    if ktype == ED25519 and not _is_ed25519_blob(key):
        return None
    return ktype, alg


def private_key_type(data):
    """The key type in the public part, or None. That part is plain text even in an encrypted key, so a security key's stub is told apart."""
    lines = data.decode('ascii', 'replace').strip().split('\n')
    if len(lines) < 3 or lines[0] != '-----BEGIN OPENSSH PRIVATE KEY-----' or lines[-1] != '-----END OPENSSH PRIVATE KEY-----':
        return None
    try:
        blob = base64.b64decode(''.join(lines[1:-1]), validate=True)
    except (ValueError, binascii.Error):
        return None
    magic = b'openssh-key-v1\0'
    if not blob.startswith(magic):
        return None
    head = _wire_strings(blob[len(magic):], 3)
    if not head or len(head[1]) < 4 or int.from_bytes(head[1][:4], 'big') != 1:
        return None
    pub = _wire_strings(head[1][4:], 1)
    k = _wire_strings(pub[0][0], 1) if pub else None
    return k[0][0].decode('ascii', 'replace') if k else None


def armor_from_message(message):
    """(armor, "") or ("", why): exactly one block; the rest of the message is ignored."""
    if isinstance(message, (bytes, bytearray)):
        message = bytes(message).decode('utf-8', 'replace')
    if not isinstance(message, str):
        return '', 'no message'
    if len(message.encode('utf-8', 'replace')) > MAX_MESSAGE:
        return '', 'the commit message is over %d bytes' % MAX_MESSAGE
    if message.count(BEGIN) != 1 or message.count(END) != 1:
        return '', 'the commit message does not hold exactly one signature block'
    a = message.index(BEGIN)
    b = message.index(END)
    if b < a:
        return '', 'the commit message does not hold exactly one signature block'
    return parse_armor(message[a:b + len(END)] + '\n')


def keygen_bin():
    return os.environ.get('QARGI_MARSHAL_KEYGEN') or 'ssh-keygen'


def _run(args, data=None):
    """(returncode, stdout bytes, stderr text, timed_out). No shell, no agent, no terminal; the timeout kills the whole process group."""
    env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'C', 'LC_ALL': 'C'}
    try:
        p = subprocess.Popen([keygen_bin()] + list(args), stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, start_new_session=True)
    except OSError as e:
        return 127, b'', 'cannot run the key tool: %s' % e, False
    t = timeout_secs()
    try:
        out, err = p.communicate(data, timeout=t)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for f in (p.stdin, p.stdout, p.stderr):
            try:
                if f:
                    f.close()
            except OSError:
                pass
        return 124, b'', 'timed out after %g s' % t, True
    except OSError as e:  # the tool closed its input early
        return 126, b'', 'the key tool failed: %s' % e, False
    return p.returncode, out, err.decode('utf-8', 'replace'), False


def _why(rc, err, timed_out):
    if timed_out:
        return err
    for ln in (err or '').splitlines():
        if ln.strip():
            return ''.join(c for c in ln.strip() if ' ' <= c <= '~')[:200]
    return 'the key tool failed (status %d)' % rc


def _read_regular(path, limit=MAX_FILE):
    """SignError for a symlink, no regular file or one over `limit` bytes."""
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise SignError('%s is a symlink' % path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise SignError('%s does not exist' % path)
    except OSError as e:
        raise SignError('cannot open %s: %s' % (path, e.strerror))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SignError('%s is not a regular file' % path)
        data = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        raise SignError('%s is over %d bytes' % (path, limit))
    return data


def _release_layout():
    """python -I does not put this directory on sys.path"""
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import release_layout
    return release_layout


def _atomic_write(path, data):
    """Refuses a symlink or non-regular file; keeps owner, group, mode and extended attributes, a new file gets 0600. On failure `path` is as it was."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise SignError('%s is not a regular file (or is a symlink)' % path)
    RL = _release_layout()
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix='.qargi-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            if st is not None:
                try:
                    RL.keep_metadata(f.fileno(), st, RL.xattrs_of(path))
                except OSError as e:
                    raise SignError('%s is not replaced: %s' % (path, e.strerror or e))
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(d, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def sign(payload, keyfile, ns=NS):
    """The armored signature. The key must be a regular file, no symlink, with no group or other access, and no security key; SignError otherwise."""
    cap = max_payload(ns)
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > cap:
        raise SignError('nothing to sign, or more than %d bytes' % cap)
    if not _ns_ok(ns):
        raise SignError('%r is not a namespace' % (ns,))
    keyfile = os.path.abspath(keyfile)
    try:
        st = os.lstat(keyfile)
    except OSError as e:
        raise SignError('cannot use the key %s: %s' % (keyfile, e.strerror))
    if not stat.S_ISREG(st.st_mode):
        raise SignError('the key %s is not a regular file (a symlink is refused)' % keyfile)
    if st.st_mode & 0o077:
        raise SignError('the key %s is accessible to others (mode %o): chmod 600' % (keyfile, stat.S_IMODE(st.st_mode)))
    ktype = private_key_type(_read_regular(keyfile, 16384))
    if ktype != ED25519:
        raise SignError('the key %s is %s: only an ssh-ed25519 software key signs here (a security key never does)'
                        % (keyfile, 'not an OpenSSH private key' if ktype is None else 'of type %s' % ktype))
    rc, out, err, to = _run(['-Y', 'sign', '-f', keyfile, '-n', ns], bytes(payload))
    if rc != 0:
        raise SignError('signing failed: ' + _why(rc, err, to))
    arm, why = parse_armor(out)
    if not arm:
        raise SignError('the key tool returned no usable signature: ' + why)
    kind = signature_kind(arm)
    if kind != (ED25519, ED25519):
        raise SignError('the key tool returned a signature that is not ssh-ed25519')
    return arm


def verify(payload, armored, signers_file, principal, ns=NS):
    """(True, "") or (False, why). Never raises. A security key's signature is never good: an automated signer cannot be asked for a touch."""
    try:
        return _verify(payload, armored, signers_file, principal, ns)
    except SignError as e:
        return False, str(e)
    except (OSError, ValueError) as e:
        return False, 'cannot verify: %s' % e


def _verify(payload, armored, signers_file, principal, ns):
    if not principal_ok(principal):
        return False, 'the signer %r is not a valid id' % (principal if isinstance(principal, str) and len(principal) < 40 else '...')
    if not _ns_ok(ns):
        return False, '%r is not a namespace' % (ns,)
    cap = max_payload(ns)
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > cap:
        return False, 'the signed payload is empty or over %d bytes' % cap
    arm, why = parse_armor(armored)
    if not arm:
        return False, why
    kind = signature_kind(arm)
    if kind != (ED25519, ED25519):
        return False, ('the signature is not an ssh-ed25519 one%s: only a software key signs automated records, never a security key'
                       % ('' if kind is None else ' (%s)' % kind[0]))
    signers = _read_regular(signers_file)  # a copy is verified against: the file cannot change between the two calls
    d = tempfile.mkdtemp(prefix='marshal-sign.')
    try:
        os.chmod(d, 0o700)
        sig = os.path.join(d, 'sig')
        sf = os.path.join(d, 'signers')
        for path, content in ((sig, arm.encode('ascii')), (sf, signers)):
            with open(path, 'wb') as f:
                f.write(content)
        rc, out, err, to = _run(['-Y', 'find-principals', '-f', sf, '-s', sig])
        if rc != 0:
            return False, 'no allowed signer matches this signature' if not to else err
        found = [ln.strip() for ln in out.decode('utf-8', 'replace').splitlines() if ln.strip()]
        if found != [principal]:
            return False, 'the signature is not by %s' % principal
        rc, out, err, to = _run(['-Y', 'verify', '-f', sf, '-I', principal, '-n', ns, '-s', sig], bytes(payload))
        if rc != 0:
            return False, 'signature does not verify: ' + _why(rc, err, to)
        return True, ''
    finally:
        shutil.rmtree(d, ignore_errors=True)


def old_default_principal():
    """The principal keys once got by default: kept to recognise and refuse such a key (marshal-key-old), never to name a new one."""
    raw = '%s@%s' % (getpass.getuser(), socket.gethostname().split('.')[0])
    p = re.sub(r'[^A-Za-z0-9._+@-]', '-', raw).lstrip('-.@+_')[:128]
    return p or 'lead@machine'


def keygen(keyfile, principal):
    """Creates a key (0600, no passphrase) -> its allowed signers line. An existing file is never overwritten."""
    if not principal_ok(principal):
        raise SignError('%r is not a valid signer id (letters, digits and . _ + @ -, not starting with -)' % (principal,))
    keyfile = os.path.abspath(keyfile)
    for p in (keyfile, keyfile + '.pub'):
        if os.path.lexists(p):
            raise SignError('%s already exists: it is never overwritten' % p)
    d = os.path.dirname(keyfile)
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = tempfile.mkdtemp(dir=d, prefix='.keygen.')
    try:
        os.chmod(tmp, 0o700)
        priv = os.path.join(tmp, 'key')
        rc, _, err, to = _run(['-q', '-t', 'ed25519', '-N', '', '-C', principal, '-f', priv])
        if rc != 0:
            raise SignError('key generation failed: ' + _why(rc, err, to))
        parts = _read_regular(priv + '.pub', 4096).decode('ascii', 'replace').split()
        if len(parts) < 2 or parts[0] != 'ssh-ed25519' or not B64_RE.fullmatch(parts[1]):
            raise SignError('the key tool made no ed25519 public key')
        os.chmod(priv, 0o600)
        try:
            os.link(priv, keyfile)  # fails when it exists: no overwrite, even in a race
            os.link(priv + '.pub', keyfile + '.pub')
        except FileExistsError:
            raise SignError('%s already exists: it is never overwritten' % keyfile)
        except OSError as e:
            raise SignError('cannot place the key: %s' % e.strerror)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return '%s namespaces="%s" ssh-ed25519 %s' % (principal, NS, parts[1])


def _signer_lines(path):
    """Only a line feed ends a line, as for OpenSSH: splitlines() also splits at U+2028, and what follows in a comment would become a trusted key at the next write."""
    try:
        data = _read_regular(path)
    except SignError as e:
        if not os.path.lexists(path):
            return []
        raise e
    lines = data.decode('utf-8', 'replace').split('\n')
    return lines if lines[-1] else lines[:-1]


def _principal_of(line, ns=NS):
    m = signer_re(ns).fullmatch(line)
    return m.group('p') if m else None


def signers_list(path, ns=NS):
    rx = signer_re(ns)
    out = []
    for ln in _signer_lines(path):
        m = rx.fullmatch(ln)
        if m:
            out.append((m.group('p'), m.group('t'), m.group('k')))
    return out


def signers_unread(path, ns=NS):
    """[(line number, text)] of the lines that signers_list cannot read and OpenSSH may still trust in namespace `ns`."""
    rx = signer_re(ns)
    out = []
    for n, ln in enumerate(_signer_lines(path), 1):
        if not ln.strip() or ln.lstrip(' \t').startswith('#') or rx.fullmatch(ln):
            continue
        m = OTHER_NS_RE.match(ln)
        if m and m.group(1) != ns and _ns_ok(m.group(1)):
            continue
        out.append((n, ''.join(c if ' ' <= c <= '~' else '?' for c in ln)[:200]))
    return out


def signers_add(path, line, ns=NS):
    """SignError for a principal already listed for `ns` (a key is never replaced silently) and for a line with anything hidden in it."""
    m = signer_re(ns).fullmatch(line) if isinstance(line, str) else None
    if not m:
        raise SignError('not a signers line: PRINCIPAL namespaces="%s" ssh-ed25519 KEY' % ns)
    if not COMMENT_RE.fullmatch(line, m.end('k')):
        raise SignError('the comment after the key of %s may hold printable ASCII characters only, and no single quote: leave it out' % m.group('p'))
    lines = _signer_lines(path)
    who = m.group('p')
    if any(_principal_of(x, ns) == who for x in lines):
        raise SignError('%s is already listed: remove it first' % who)
    _atomic_write(path, ('\n'.join(lines + [line]) + '\n').encode('utf-8'))


def signers_remove(path, principal, ns=NS):
    """True when there was one; every other line is kept as written."""
    if not principal_ok(principal):
        raise SignError('%r is not a valid signer id' % (principal,))
    signer_re(ns)
    lines = _signer_lines(path)
    keep = [x for x in lines if _principal_of(x, ns) != principal]
    if len(keep) == len(lines):
        return False
    _atomic_write(path, (('\n'.join(keep) + '\n') if keep else '').encode('utf-8'))
    return True


# The accepted high-water mark, {name: [rev, oid]}. A machine with no mark yet trusts what it first sees.

def _mark_args(name, rev, oid):
    if not (isinstance(name, str) and 0 < len(name) <= 40 and NAME_RE.fullmatch(name)):
        raise ValueError('%r is not a feature name' % (name,))
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
        raise ValueError('rev is a non-negative integer')
    if not (isinstance(oid, str) and OID_RE.fullmatch(oid)):
        raise ValueError('oid is a commit id')


def hw_load(path):
    """{} when there is no file. A damaged file raises SignError: read as an empty mark it would switch the protection off."""
    if not os.path.lexists(path):
        return {}
    data = _read_regular(path)
    try:
        d = json.loads(data.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise SignError('%s is not valid JSON' % path)
    if not isinstance(d, dict):
        raise SignError('%s is not a JSON object' % path)
    out = {}
    for name, v in d.items():
        try:
            if not (isinstance(v, list) and len(v) == 2):
                raise ValueError('not a pair')
            _mark_args(name, v[0], v[1])
        except ValueError:
            raise SignError('%s holds a bad entry for %r' % (path, name if isinstance(name, str) and len(name) < 60 else '...'))
        out[name] = [v[0], v[1]]
    return out


def _hw_save(path, marks):
    _atomic_write(path, (json.dumps(marks, sort_keys=True, indent=1) + '\n').encode('ascii'))


def hw_record(path, name, rev, oid):
    """True when the mark is now (rev, oid). A mark never moves backward."""
    _mark_args(name, rev, oid)
    marks = hw_load(path)
    cur = marks.get(name)
    if cur is not None:
        if rev < cur[0] or (rev == cur[0] and oid != cur[1]):
            return False
        if cur == [rev, oid]:
            return True
    marks[name] = [rev, oid]
    _hw_save(path, marks)
    return True


def hw_drop(path, name):
    marks = hw_load(path)
    if name not in marks:
        return False
    del marks[name]
    _hw_save(path, marks)
    return True


def hw_check(marks, name, rev, oid, is_ancestor, same=None):
    """(True, "") or (False, why). is_ancestor(accepted_oid, oid): an exception or no is a rollback. same(accepted_oid, oid): the same signed record under another oid is no fork."""
    _mark_args(name, rev, oid)
    cur = marks.get(name)
    if cur is None:
        return True, ''
    arev, aoid = cur
    if rev < arev:
        return False, 'rollback detected: %s is at rev %d, rev %d was accepted before' % (name, rev, arev)
    if rev == arev:
        if oid == aoid:
            return True, ''
        try:
            if same is not None and same(aoid, oid):
                return True, ''
        except Exception:
            pass
        return False, 'rollback detected: %s rev %d is a different record than the one accepted' % (name, rev)
    try:
        ok = bool(is_ancestor(aoid, oid))
    except Exception:
        ok = False
    if not ok:
        return False, 'rollback detected: %s rev %d does not descend from the accepted rev %d' % (name, rev, arev)
    return True, ''


def _no_float(x):
    raise ValueError('a float has no canonical form here')


def _cli_hw(a):
    """`hw drop` drops the mark only while it still is --rev and --oid, under the marshal's lock when --lock is given. Exit 2 when there is no mark."""
    try:
        _mark_args(a.name, 0, '0' * 40)
        if a.op == 'drop':
            if a.rev is None or a.oid is None:
                raise SignError('hw drop needs --rev and --oid: the mark that was shown')
            _mark_args(a.name, a.rev, a.oid)
    except ValueError as e:
        raise SignError(str(e))
    lk = open(a.lock, 'a') if a.lock else None
    try:
        if lk is not None:
            fcntl.flock(lk, fcntl.LOCK_EX)
        cur = hw_load(a.file).get(a.name)
        if cur is None:
            raise SignError('there is no accepted mark for %s' % a.name)
        if a.op == 'show':
            sys.stdout.write('rev %d\noid %s\n' % (cur[0], cur[1]))
        else:
            if cur != [a.rev, a.oid]:
                raise SignError('the accepted mark of %s changed since the plan (now rev %d, oid %s): run the plan again' % (a.name, cur[0], cur[1]))
            hw_drop(a.file, a.name)
    finally:
        if lk is not None:
            lk.close()
    return 0


def _cli(argv):
    ap = argparse.ArgumentParser(prog='marshal_sign.py', description='Signed marshal records (see the module text).')
    sub = ap.add_subparsers(dest='cmd', required=True)
    k = sub.add_parser('keygen')
    k.add_argument('--key', required=True)
    k.add_argument('--principal', required=True)
    sg = sub.add_parser('sign')
    sg.add_argument('--key', required=True)
    sg.add_argument('--ns', default=NS)
    v = sub.add_parser('verify')
    v.add_argument('--signers', required=True)
    v.add_argument('--principal', required=True)
    v.add_argument('--sig', required=True)
    v.add_argument('--ns', default=NS)
    sn = sub.add_parser('signers')
    sn.add_argument('op', choices=('add', 'remove', 'list', 'unread'))
    sn.add_argument('--file', required=True)
    sn.add_argument('--line')
    sn.add_argument('--principal')
    sn.add_argument('--ns', default=NS)
    hw = sub.add_parser('hw')
    hw.add_argument('op', choices=('show', 'drop'))
    hw.add_argument('--file', required=True)
    hw.add_argument('--name', required=True)
    hw.add_argument('--rev', type=int)
    hw.add_argument('--oid')
    hw.add_argument('--lock')
    pl = sub.add_parser('payload')
    pl.add_argument('--project', required=True)
    pl.add_argument('--feature', required=True)
    pl.add_argument('--kind', required=True)
    pl.add_argument('--rev', required=True, type=int)
    pl.add_argument('--parent')
    pl.add_argument('--lead')
    pl.add_argument('--record', required=True)
    a = ap.parse_args(argv)
    out = sys.stdout.buffer
    if a.cmd == 'keygen':
        out.write((keygen(a.key, a.principal) + '\n').encode('ascii'))
    elif a.cmd == 'sign':
        out.write(sign(sys.stdin.buffer.read(max_payload(a.ns) + 1), a.key, a.ns).encode('ascii'))
    elif a.cmd == 'verify':
        ok, why = verify(sys.stdin.buffer.read(max_payload(a.ns) + 1), _read_regular(a.sig, MAX_MESSAGE), a.signers, a.principal, a.ns)
        if not ok:
            sys.stderr.write('marshal_sign: %s\n' % why)
            return 1
    elif a.cmd == 'signers':
        if a.op == 'add':
            if a.line is None:
                raise SignError('signers add needs a line')
            signers_add(a.file, a.line, a.ns)
        elif a.op == 'remove':
            if a.principal is None:
                raise SignError('signers remove needs a principal')
            if not signers_remove(a.file, a.principal, a.ns):
                sys.stderr.write('marshal_sign: %s is not listed in %s: nothing was removed\n' % (a.principal, a.file))
                return 1
        elif a.op == 'unread':
            for n, text in signers_unread(a.file, a.ns):
                out.write(('%d %s\n' % (n, text)).encode('ascii'))
        else:
            for p, t, key in signers_list(a.file, a.ns):
                out.write(('%s %s %s\n' % (p, t, key)).encode('ascii'))
            for n, text in signers_unread(a.file, a.ns):
                sys.stderr.write('marshal_sign: line %d of %s cannot be read as a signer of %s and may still be trusted (repair or delete it by hand): %s\n' % (n, a.file, a.ns, text))
    elif a.cmd == 'hw':
        return _cli_hw(a)
    else:
        try:
            rec = json.loads(_read_regular(a.record).decode('utf-8'), parse_float=_no_float)
        except (ValueError, UnicodeDecodeError) as e:
            raise SignError('the record is not usable JSON: %s' % e)
        try:
            out.write(signed_payload(a.project, a.feature, a.kind, a.rev, a.parent, a.lead, rec))
        except ValueError as e:
            raise SignError(str(e))
    out.flush()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(_cli(sys.argv[1:]))
    except SignError as e:
        sys.stderr.write('marshal_sign: %s\n' % e)
        sys.exit(2)
