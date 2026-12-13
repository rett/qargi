#!/usr/bin/env python3
"""Owner signatures: the one place qargi accepts the owner's keys (hardware security keys of the types sk-ssh-ed25519@openssh.com and
sk-ecdsa-sha2-nistp256@openssh.com, or a software ssh-ed25519 key) and verifies what they sign: release files, signed release tags, the
check-record bootstrap commit and, later, grants. The automated signers (the marshal, the gate's check records, render envelopes) keep their
own parsers, which refuse sk types.

  read_signers(automated=..., root="/", home=None, root_uid=0) -> Signers
      The owner signers file, read once into a snapshot: /etc/qargi/owner_signers when it exists (every directory from ROOT down and the
      file owned by root, ROOT_UID), else HOME/owner_signers, HOME being the qargi home (~/.qargi or the configured one), every directory
      and the file owned by root or this user; flagged `unprotected`, because this user can rewrite it. Each directory is opened from its
      parent's descriptor without following a link and must not be writable by group or others; the file must be a regular file with one
      link, not writable by group or others. The bytes are read once, hashed (sha256) and parsed; every check of that verb uses those bytes.
      ROOT and ROOT_UID are function arguments for tests (a scratch root owned by the test's user): no environment variable relocates the
      file. AUTOMATED is the keys of the automated signers (automated_keys()); an owner line with one of them refuses the whole file.
  parse_signers(data) -> [Entry]          the grammar, one line per key (blank lines and lines starting with # are skipped):
          PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]
      Options are one comma-separated field, as OpenSSH reads them. PRINCIPAL and each NS are literal tokens (no *, ?, ! or pattern list);
      every NS is a row of POLICY; valid-before is a real calendar date and means 00:00:00 UTC of that day. Refused: cert-authority and any
      other option, an option given twice, a certificate, webauthn or unknown key type, a key blob whose type is not the line's, a key given
      on two lines, a software key listed for a namespace whose row admits only sk keys, non-ASCII or a control character. Any refusal
      refuses the whole file (OwnerSigError signers-grammar, with the line number).
  parse_signature(armored) -> Sig         the exact SSHSIG wire contract (below); OwnerSigError naming what is wrong
  verify(message, armored, signers=, principal=, namespace=, application=, require_uv=False, now=None, keygen=None, git_object=False)
      -> receipt (dict). Refuses (OwnerSigError, code below) unless: NAMESPACE is a row of POLICY (`git` only with git_object=True: it is
      reserved for the structured tag and commit verifiers); the signature parses; its namespace is NAMESPACE; its key type is admitted by
      the row; a line of the snapshot lists that exact key for PRINCIPAL and NAMESPACE and its valid-before is after NOW; an sk key's
      application is APPLICATION; `ssh-keygen -Y verify` authenticates the same bytes against the same snapshot at the same time
      (-O verify-time); and then the flags the parser read hold the row's mask. require_uv=True adds user verification (0x04) to the mask; it
      can only raise the requirement (a software key, which has no flags, is then refused).
  check_distinct(entries, automated)      refuses (signers-not-distinct) an owner key that is also an automated signer's key
  automated_keys(conf=None, state=None, repo=None, extra=()) -> [(source, key)]   the automated signers' keys qargi knows on this host
  fingerprint(blob) -> "SHA256:..."       the OpenSSH fingerprint of a key blob

POLICY (design section 3; R2: PIN for release, touch for grants; R3: a software key never signs a grant):
  git                    tag objects and the bootstrap commit   sk-ed25519, sk-ecdsa, ssh-ed25519   sk: flags & 0x05 == 0x05
  qargi-release-file/1   detached release file signatures       sk-ed25519, sk-ecdsa, ssh-ed25519   sk: flags & 0x05 == 0x05
  qargi-grant/1          root grant records                     sk-ed25519, sk-ecdsa                flags & 0x01 == 0x01
OpenSSH does not enforce the flags of an SSHSIG (R1): `ssh-keygen -Y verify` accepts an sk signature with none, so qargi requires them
from the bytes ssh-keygen authenticated (the flags are inside the signed data: a raised flag breaks the signature). The flags attest what
the authenticator reported (presence 0x01, verification 0x04); they do not prove a PIN was typed for that very signature. A software
key shows no flags: its receipt says `software key: no touch or PIN`.
valid-before="D" ends a line at 00:00:00 UTC of D; ssh-keygen runs with TZ=UTC so it reads the date the same way (it ends the line one
second later, at the end of that second; the stricter reading of the two holds).

The receipt: schema qargi.owner-sig-receipt/1, principal, namespace, key_fingerprint, key_type, application (sk keys), flags and
flags_required (sk keys), counter, software_key, note, line (of the signers file), valid_before, message_sha256, signers_path,
signers_sha256, unprotected, verified_at (UTC). A key that is not listed is reported as `currently unlisted`.

SSHSIG wire contract: the armour is `-----BEGIN SSH SIGNATURE-----`, base64 lines, `-----END SSH SIGNATURE-----` (canonical base64, no
other armour type). The blob is "SSHSIG", uint32 version 1, then the strings publickey, namespace, reserved (empty), hash algorithm (sha256
or sha512) and signature, each length bounded and the blob consumed completely. The public key blob: ssh-ed25519 (string type, string
32-byte key), sk-ssh-ed25519@openssh.com (string type, string 32-byte key, string application), sk-ecdsa-sha2-nistp256@openssh.com
(string type, string "nistp256", string 65-byte uncompressed point on P-256, string application), consumed completely. The signature
string: string(algorithm), string(signature data), then for sk types one flags byte and exactly four counter bytes, and nothing after.
ssh-ed25519 and sk-ed25519 signature data is 64 bytes; sk-ecdsa signature data is exactly two minimal positive mpints r and s below the group
order. The algorithm must be the key's type. Certificates (*-cert-v01@openssh.com), webauthn-sk-ecdsa-sha2-nistp256@openssh.com and every
other kind are refused by name.

Refusal codes (OwnerSigError.code):
  signers-missing signers-unsafe signers-grammar signers-not-distinct
  sig-armor sig-malformed sig-kind sig-mismatch sig-namespace sig-reserved sig-type sig-principal sig-key sig-expired sig-application
  sig-invalid sig-flags keygen-missing usage
"""
import base64
import datetime
import errno
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile

NS_GIT = "git"
NS_FILE = "qargi-release-file/1"
NS_GRANT = "qargi-grant/1"

ED = "ssh-ed25519"
SK_ED = "sk-ssh-ed25519@openssh.com"
SK_EC = "sk-ecdsa-sha2-nistp256@openssh.com"
WEBAUTHN = "webauthn-sk-ecdsa-sha2-nistp256@openssh.com"
SK_TYPES = (SK_ED, SK_EC)
KEY_TYPES = (SK_ED, SK_EC, ED)

FLAG_UP = 0x01            # user presence: a touch
FLAG_UV = 0x04            # user verification: the authenticator reported a PIN or similar

POLICY = {
    NS_GIT: {"types": KEY_TYPES, "sk_flags": FLAG_UP | FLAG_UV, "application": "owner", "use": "tag objects and the bootstrap commit"},
    NS_FILE: {"types": KEY_TYPES, "sk_flags": FLAG_UP | FLAG_UV, "application": "owner", "use": "detached release file signatures"},
    NS_GRANT: {"types": SK_TYPES, "sk_flags": FLAG_UP, "application": "grant", "use": "root grant records"},
}
SOFTWARE_NOTE = "software key: no touch or PIN"

SYSTEM_PARTS = ("etc", "qargi", "owner_signers")
SIGNERS_NAME = "owner_signers"
RECEIPT_SCHEMA = "qargi.owner-sig-receipt/1"

MAX_SIGNERS = 64 * 1024   # bytes of the signers file
MAX_LINE = 4096
MAX_ARMOR = 16 * 1024
MAX_KEY_BLOB = 1024
MAX_SIG_BLOB = 1024
MAX_NAME = 64             # a key type or algorithm name
MAX_NS = 64
MAX_APP = 256
MAX_MPINT = 33
KEYGEN_TIMEOUT = 30

BEGIN = "-----BEGIN SSH SIGNATURE-----"
END = "-----END SSH SIGNATURE-----"
_ARMOR_LINE = re.compile(r"-----(BEGIN|END) ([A-Z0-9 ]+)-----\Z")
_B64_LINE = re.compile(r"[A-Za-z0-9+/=]{1,76}\Z")
_PRINCIPAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}\Z")
_NS_TOKEN = re.compile(r"[a-z0-9][a-z0-9._+-]*(/[a-z0-9][a-z0-9._+-]*)*\Z")
_OPTION = re.compile(r'([A-Za-z][A-Za-z0-9-]*)(?:="([^"\\]*)")?')
_DATE = re.compile(r"[0-9]{8}\Z")
_PATTERN_CHARS = set("*?!,")

# P-256 (SEC 2): field prime, curve coefficient b (a = -3), group order
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


class OwnerSigError(Exception):
    """A refusal: CODE is one of the codes of the module's header, the message says what was found."""

    def __init__(self, code, message):
        self.code = code
        super().__init__("%s: %s" % (code, message))


def _resolve_keygen():
    found = shutil.which("ssh-keygen")
    return os.path.realpath(found) if found else None


KEYGEN = _resolve_keygen()        # resolved once, at import; verify(keygen=) passes another absolute path


# ---- wire --------------------------------------------------------------------------------------------------------

class _Reader:
    """SSH wire values from BYTES; every read is bounded, and end() requires that nothing is left. WHAT names the level in errors."""

    def __init__(self, data, what):
        self.b, self.o, self.what = data, 0, what

    def _fail(self, why):
        raise OwnerSigError("sig-malformed", "%s: %s" % (self.what, why))

    def u8(self):
        if self.o + 1 > len(self.b):
            self._fail("truncated")
        v = self.b[self.o]
        self.o += 1
        return v

    def u32(self):
        if self.o + 4 > len(self.b):
            self._fail("truncated")
        v = int.from_bytes(self.b[self.o:self.o + 4], "big")
        self.o += 4
        return v

    def string(self, limit):
        n = self.u32()
        if n > limit:
            self._fail("a string of %d bytes, over its bound of %d" % (n, limit))
        if self.o + n > len(self.b):
            self._fail("truncated")
        v = self.b[self.o:self.o + n]
        self.o += n
        return v

    def name(self):
        raw = self.string(MAX_NAME)
        if not raw or not all(0x21 <= c <= 0x7E for c in raw):
            self._fail("a name that is not printable ASCII")
        return raw.decode("ascii")

    def mpint(self):
        raw = self.string(MAX_MPINT)
        if not raw:
            self._fail("an mpint of zero")
        if raw[0] & 0x80:
            self._fail("a negative mpint")
        if raw[0] == 0 and (len(raw) == 1 or not raw[1] & 0x80):
            self._fail("an mpint that is not minimally encoded")
        return int.from_bytes(raw, "big")

    def end(self):
        if self.o != len(self.b):
            self._fail("%d trailing bytes" % (len(self.b) - self.o))


def _refuse_kind(name, what):
    """OwnerSigError sig-kind naming why NAME (a key type or signature algorithm) is refused."""
    if name.endswith("-cert-v01@openssh.com"):
        raise OwnerSigError("sig-kind", "%s %s is a certificate: refused" % (what, name))
    if name == WEBAUTHN:
        raise OwnerSigError("sig-kind", "%s %s is a WebAuthn signature: reserved, not built, refused" % (what, name))
    raise OwnerSigError("sig-kind", "%s %s is not an owner key type (%s)" % (what, name, ", ".join(KEY_TYPES)))


def fingerprint(blob):
    """The OpenSSH SHA256 fingerprint of a public key blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")


def _on_p256(point):
    x = int.from_bytes(point[1:33], "big")
    y = int.from_bytes(point[33:65], "big")
    return x < _P and y < _P and (y * y - (x * x * x - 3 * x + _B)) % _P == 0


class Key:
    """A parsed owner public key: TYPE, PUBLIC (the 32-byte Ed25519 key or the 65-byte P-256 point), APPLICATION (sk types, else None),
    BLOB (the exact wire bytes) and FINGERPRINT."""

    def __init__(self, type_, public, application, blob):
        self.type, self.public, self.application, self.blob = type_, public, application, blob
        self.fingerprint = fingerprint(blob)

    @property
    def software(self):
        return self.type == ED


def parse_key_blob(blob, what="the key"):
    """A Key from an OpenSSH public key blob of one of the three owner types; OwnerSigError otherwise."""
    if len(blob) > MAX_KEY_BLOB:
        raise OwnerSigError("sig-malformed", "%s: a key blob over %d bytes" % (what, MAX_KEY_BLOB))
    r = _Reader(blob, what)
    t = r.name()
    if t not in KEY_TYPES:
        _refuse_kind(t, "key type")
    if t in (ED, SK_ED):
        public = r.string(MAX_KEY_BLOB)
        if len(public) != 32:
            r._fail("an Ed25519 key of %d bytes, not 32" % len(public))
    else:
        curve = r.string(MAX_NAME)
        if curve != b"nistp256":
            r._fail("the curve is not nistp256")
        public = r.string(MAX_KEY_BLOB)
        if len(public) != 65 or public[0] != 4:
            r._fail("a P-256 key that is not a 65-byte uncompressed point")
        if not _on_p256(public):
            r._fail("a P-256 key that is not a point of the curve")
    application = None
    if t in SK_TYPES:
        raw = r.string(MAX_APP)
        if not raw or not all(0x20 <= c <= 0x7E for c in raw):
            r._fail("an application that is empty or not printable ASCII")
        application = raw.decode("ascii")
    r.end()
    return Key(t, public, application, blob)


# ---- the signature -----------------------------------------------------------------------------------------------

class Sig:
    """A parsed SSHSIG: KEY (Key), NAMESPACE, HASH_ALG, ALG (the signature algorithm), DATA (the signature data: 64 bytes, or the two
    mpints of an sk-ecdsa signature), R and S (sk-ecdsa only), FLAGS and COUNTER (sk types only, else None), BLOB (the whole SSHSIG blob)."""


def _dearmor(armored):
    if isinstance(armored, (bytes, bytearray)):
        try:
            armored = bytes(armored).decode("ascii")
        except UnicodeDecodeError:
            raise OwnerSigError("sig-armor", "the signature is not ASCII") from None
    if not isinstance(armored, str):
        raise OwnerSigError("sig-armor", "the signature is not text")
    if len(armored) > MAX_ARMOR:
        raise OwnerSigError("sig-armor", "the signature is over %d bytes" % MAX_ARMOR)
    if not armored.isascii() or "\r" in armored:
        raise OwnerSigError("sig-armor", "the signature is not ASCII text with LF line ends")
    lines = armored.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if len(lines) < 3:
        raise OwnerSigError("sig-armor", "not an armoured signature")
    for edge, kind in ((lines[0], "BEGIN"), (lines[-1], "END")):
        m = _ARMOR_LINE.match(edge)
        if not m or m.group(1) != kind:
            raise OwnerSigError("sig-armor", "the armour's %s line is missing" % kind)
        if m.group(2) != "SSH SIGNATURE":
            raise OwnerSigError("sig-armor", "the armour type is %r, not 'SSH SIGNATURE'" % m.group(2))
    body = lines[1:-1]
    if any(not _B64_LINE.match(ln) for ln in body):
        raise OwnerSigError("sig-armor", "the armour holds a line that is not base64")
    text = "".join(body)
    try:
        blob = base64.b64decode(text, validate=True)
    except ValueError:
        raise OwnerSigError("sig-armor", "the armour is not base64") from None
    if base64.b64encode(blob).decode("ascii") != text:
        raise OwnerSigError("sig-armor", "the armour's base64 is not in its canonical spelling")
    return blob


def parse_signature(armored):
    """The Sig of an armoured SSHSIG, under the exact wire contract of the module's header; OwnerSigError (sig-armor, sig-malformed,
    sig-kind, sig-mismatch) otherwise. Nothing here authenticates: verify() runs ssh-keygen on the same bytes."""
    blob = _dearmor(armored)
    if not blob.startswith(b"SSHSIG"):
        raise OwnerSigError("sig-malformed", "the blob does not start with SSHSIG")
    r = _Reader(blob[6:], "the SSHSIG blob")
    version = r.u32()
    if version != 1:
        raise OwnerSigError("sig-malformed", "SSHSIG version %d, not 1" % version)
    key_blob = r.string(MAX_KEY_BLOB)
    ns_raw = r.string(MAX_NS)
    reserved = r.string(MAX_NS)
    hash_alg = r.string(MAX_NAME)
    sig_blob = r.string(MAX_SIG_BLOB)
    r.end()
    if reserved:
        raise OwnerSigError("sig-malformed", "the reserved field is not empty")
    if hash_alg not in (b"sha256", b"sha512"):
        raise OwnerSigError("sig-malformed", "the hash algorithm is not sha256 or sha512")
    try:
        namespace = ns_raw.decode("ascii")
    except UnicodeDecodeError:
        raise OwnerSigError("sig-malformed", "the namespace is not ASCII") from None
    if not _NS_TOKEN.match(namespace):
        raise OwnerSigError("sig-malformed", "the namespace %r is not a literal namespace" % namespace)
    key = parse_key_blob(key_blob, "the signature's key")

    s = _Reader(sig_blob, "the signature")
    alg = s.name()
    if alg not in KEY_TYPES:
        _refuse_kind(alg, "signature algorithm")
    if alg != key.type:
        raise OwnerSigError("sig-mismatch", "the signature algorithm %s is not the key type %s" % (alg, key.type))
    data = s.string(MAX_SIG_BLOB)
    out = Sig()
    out.r = out.s = out.flags = out.counter = None
    if key.type in (ED, SK_ED):
        if len(data) != 64:
            raise OwnerSigError("sig-malformed", "an Ed25519 signature of %d bytes, not 64" % len(data))
    else:
        d = _Reader(data, "the ECDSA signature")
        out.r, out.s = d.mpint(), d.mpint()
        d.end()
        if not (0 < out.r < _N and 0 < out.s < _N):
            raise OwnerSigError("sig-malformed", "an ECDSA integer outside 1..n-1")
    if key.type in SK_TYPES:
        out.flags = s.u8()
        out.counter = s.u32()
    s.end()
    out.key, out.namespace, out.hash_alg, out.alg, out.data, out.blob = key, namespace, hash_alg.decode("ascii"), alg, data, blob
    return out


# ---- the signers file ---------------------------------------------------------------------------------------------

class Entry:
    """One line of the owner signers file: LINENO, PRINCIPAL, NAMESPACES (tuple), VALID_BEFORE (an aware UTC datetime or None),
    VALID_BEFORE_TEXT, KEY (Key), COMMENT."""

    def __repr__(self):
        return "Entry(line %d, %s, %s, %s)" % (self.lineno, self.principal, ",".join(self.namespaces), self.key.fingerprint)


def _grammar(lineno, why):
    raise OwnerSigError("signers-grammar", "line %d: %s" % (lineno, why))


def _literal_principal(p, lineno):
    if set(p) & _PATTERN_CHARS:
        _grammar(lineno, "the principal %r is a pattern (wildcard, negation or list): principals are literal" % p)
    if not _PRINCIPAL.match(p):
        _grammar(lineno, "the principal %r is not a literal principal" % p)


def _options(text, lineno):
    """{name: value} of the one comma-separated options field."""
    out, i = {}, 0
    while True:
        m = _OPTION.match(text, i)
        if not m or m.end() == i:
            _grammar(lineno, "the options %r do not parse: name=\"value\" separated by commas" % text)
        name, value = m.group(1), m.group(2)
        low = name.lower()
        if low == "cert-authority":
            _grammar(lineno, "cert-authority is refused: an owner line names one key")
        if low not in ("namespaces", "valid-before"):
            _grammar(lineno, "the option %s is refused (only namespaces and valid-before)" % name)
        if name != low:
            _grammar(lineno, "the option %s is written in lower case" % name)
        if value is None:
            _grammar(lineno, "the option %s needs a quoted value" % name)
        if name in out:
            _grammar(lineno, "the option %s is given twice" % name)
        out[name] = value
        i = m.end()
        if i == len(text):
            return out
        if text[i] != ",":
            _grammar(lineno, "the options %r are not one comma-separated field" % text)
        i += 1


def _valid_before(text, lineno):
    if not _DATE.match(text):
        _grammar(lineno, "valid-before=%r is not YYYYMMDD" % text)
    try:
        d = datetime.date(int(text[:4]), int(text[4:6]), int(text[6:]))
    except ValueError:
        _grammar(lineno, "valid-before=%r is not a calendar date" % text)
    if d.year < 1970:
        _grammar(lineno, "valid-before=%r is before 1970" % text)
    return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)


def parse_signers(data):
    """The entries of the owner signers file DATA (bytes), under the grammar of the module's header; OwnerSigError signers-grammar
    (naming the line) for the first refusal, signers-grammar when no line lists a key."""
    if not isinstance(data, (bytes, bytearray)):
        raise OwnerSigError("usage", "the signers are bytes")
    if len(data) > MAX_SIGNERS:
        raise OwnerSigError("signers-grammar", "the file is over %d bytes" % MAX_SIGNERS)
    try:
        text = bytes(data).decode("ascii")
    except UnicodeDecodeError:
        raise OwnerSigError("signers-grammar", "the file is not ASCII") from None
    entries, seen = [], {}
    for lineno, line in enumerate(text.split("\n"), 1):
        if len(line) > MAX_LINE:
            _grammar(lineno, "longer than %d characters" % MAX_LINE)
        if any((c < " " and c != "\t") or c == "\x7f" for c in line):
            _grammar(lineno, "a control character (a CR line end among them)")
        stripped = line.strip(" \t")
        if not stripped or stripped.startswith("#"):
            continue
        parts = re.split(r"[ \t]+", stripped)
        if len(parts) >= 2 and (parts[1] in KEY_TYPES or parts[1].endswith("@openssh.com") or parts[1].startswith(("ssh-", "ecdsa-"))):
            _grammar(lineno, "no options: an owner line needs namespaces=\"...\"")
        if len(parts) < 4:
            _grammar(lineno, "not PRINCIPAL OPTIONS TYPE BASE64 [COMMENT]")
        principal, opts_text, ktype, b64 = parts[:4]
        _literal_principal(principal, lineno)
        if "=" in ktype or ktype.lower() == "cert-authority":
            _grammar(lineno, "options separated by whitespace: OpenSSH reads one comma-separated options field "
                             "(namespaces=\"...\",valid-before=\"...\")")
        opts = _options(opts_text, lineno)
        if "namespaces" not in opts:
            _grammar(lineno, "no namespaces option")
        namespaces = opts["namespaces"].split(",")
        for ns in namespaces:
            if set(ns) & _PATTERN_CHARS:
                _grammar(lineno, "the namespace %r is a pattern: namespaces are literal" % ns)
            if not _NS_TOKEN.match(ns) or len(ns) > MAX_NS:
                _grammar(lineno, "the namespace %r is not a literal namespace" % ns)
            if ns not in POLICY:
                _grammar(lineno, "the namespace %r is not an owner namespace (%s)" % (ns, ", ".join(POLICY)))
        if len(set(namespaces)) != len(namespaces):
            _grammar(lineno, "a namespace is listed twice")
        vb = _valid_before(opts["valid-before"], lineno) if "valid-before" in opts else None
        if ktype not in KEY_TYPES:
            try:
                _refuse_kind(ktype, "key type")
            except OwnerSigError as e:
                _grammar(lineno, str(e).split(": ", 1)[1])
        try:
            blob = base64.b64decode(b64, validate=True)
        except ValueError:
            _grammar(lineno, "the key is not base64")
        if base64.b64encode(blob).decode("ascii") != b64:
            _grammar(lineno, "the key's base64 is not in its canonical spelling")
        try:
            key = parse_key_blob(blob, "the key")
        except OwnerSigError as e:
            _grammar(lineno, str(e).split(": ", 1)[1])
        if key.type != ktype:
            _grammar(lineno, "the line says %s but the key blob is %s" % (ktype, key.type))
        for ns in namespaces:
            if key.type not in POLICY[ns]["types"]:
                _grammar(lineno, "a %s key is listed for %s, which admits only %s (a software key never signs a grant)"
                         % (key.type, ns, ", ".join(POLICY[ns]["types"])))
        if key.blob in seen:
            _grammar(lineno, "the key of line %d is listed again" % seen[key.blob])
        seen[key.blob] = lineno
        e = Entry()
        e.lineno, e.principal, e.namespaces, e.valid_before, e.key = lineno, principal, tuple(namespaces), vb, key
        e.valid_before_text = opts.get("valid-before")
        e.comment = " ".join(parts[4:])
        entries.append(e)
    if not entries:
        raise OwnerSigError("signers-grammar", "no owner key is listed")
    return entries


class Signers:
    """One snapshot of the owner signers file: PATH, UNPROTECTED (the home file, which this user can rewrite), DATA (the bytes read),
    SHA256 (their hex digest) and ENTRIES."""

    def __init__(self, path, unprotected, data, entries):
        self.path, self.unprotected, self.data, self.entries = path, unprotected, bytes(data), entries
        self.sha256 = hashlib.sha256(self.data).hexdigest()


def _unsafe(path, why):
    raise OwnerSigError("signers-unsafe", "%s: %s" % (path, why))


def _check_dir(fd, path, uids):
    st = os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode):
        _unsafe(path, "not a directory")
    if st.st_uid not in uids:
        _unsafe(path, "owned by uid %d, not %s" % (st.st_uid, " or ".join(str(u) for u in sorted(uids))))
    if st.st_mode & 0o022:
        _unsafe(path, "writable by group or others (mode %o)" % stat.S_IMODE(st.st_mode))


def _read_trusted(anchor, parts, uids):
    """The bytes of ANCHOR/PARTS..., walked from ANCHOR one directory descriptor at a time without following a link; None when a
    component does not exist. Every directory and the file must be owned by a uid of UIDS and not writable by group or others; the file
    must be a regular file with one link."""
    flags_dir = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    path = anchor
    try:
        fd = os.open(anchor, flags_dir)
    except FileNotFoundError:
        return None
    except OSError as e:
        _unsafe(anchor, "cannot open: %s" % (e.strerror or e))
    try:
        _check_dir(fd, path, uids)
        for name in parts[:-1]:
            path = os.path.join(path, name)
            try:
                nfd = os.open(name, flags_dir, dir_fd=fd)
            except FileNotFoundError:
                return None
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    _unsafe(path, "a link or not a directory")
                _unsafe(path, "cannot open: %s" % (e.strerror or e))
            os.close(fd)
            fd = nfd
            _check_dir(fd, path, uids)
        path = os.path.join(path, parts[-1])
        try:
            ffd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno == errno.ELOOP:
                _unsafe(path, "a link")
            _unsafe(path, "cannot open: %s" % (e.strerror or e))
        try:
            st = os.fstat(ffd)
            if not stat.S_ISREG(st.st_mode):
                _unsafe(path, "not a regular file")
            if st.st_nlink != 1:
                _unsafe(path, "has %d links, not one" % st.st_nlink)
            if st.st_uid not in uids:
                _unsafe(path, "owned by uid %d, not %s" % (st.st_uid, " or ".join(str(u) for u in sorted(uids))))
            if st.st_mode & 0o022:
                _unsafe(path, "writable by group or others (mode %o)" % stat.S_IMODE(st.st_mode))
            chunks, size = [], 0
            while True:
                b = os.read(ffd, 65536)
                if not b:
                    break
                chunks.append(b)
                size += len(b)
                if size > MAX_SIGNERS:
                    raise OwnerSigError("signers-grammar", "%s: over %d bytes" % (path, MAX_SIGNERS))
            return b"".join(chunks)
        finally:
            os.close(ffd)
    finally:
        os.close(fd)


def _parts_under(root, path):
    """The components of absolute PATH below ROOT; OwnerSigError usage when it is not below ROOT or has . or .. components."""
    if not (isinstance(root, str) and isinstance(path, str) and os.path.isabs(root) and os.path.isabs(path)
            and os.path.normpath(root) == root and os.path.normpath(path) == path):
        raise OwnerSigError("usage", "%r and %r must be absolute and normal" % (root, path))
    prefix = root if root == "/" else root + "/"
    if not path.startswith(prefix) or path == root:
        raise OwnerSigError("usage", "%s is not below %s" % (path, root))
    return path[len(prefix):].split("/")


def read_signers(*, automated, root="/", home=None, root_uid=0):
    """The owner signers snapshot (Signers), read as the module's header says; OwnerSigError signers-missing, signers-unsafe,
    signers-grammar or signers-not-distinct. AUTOMATED: the automated signers' keys (automated_keys()), or () where none can exist."""
    uid = os.geteuid()
    system = os.path.join(root, *SYSTEM_PARTS)
    _parts_under(root, system)                                # ROOT is absolute and normal
    if os.path.lexists(system):                               # it exists: it is the file, and it must be safe (no fallback)
        data = _read_trusted(root, SYSTEM_PARTS, {root_uid})
        if data is None:
            _unsafe(system, "removed while it was read")
        path, unprotected = system, False
    else:
        if home is None:
            import paths                                      # the configured qargi home (lib/paths.py)
            home = paths.live_root()
        home_parts = _parts_under(root, os.path.abspath(home))
        data = _read_trusted(root, tuple(home_parts) + (SIGNERS_NAME,), {root_uid, uid})
        path, unprotected = os.path.join(os.path.abspath(home), SIGNERS_NAME), True
        if data is None:
            raise OwnerSigError("signers-missing", "no owner signers file: neither %s nor %s" % (system, path))
    entries = parse_signers(data)
    check_distinct(entries, automated)
    return Signers(path, unprotected, data, entries)


# ---- the automated signers' keys ----------------------------------------------------------------------------------

_ANY_KEY_TYPE = re.compile(r"(ssh-|sk-|ecdsa-|webauthn-)[A-Za-z0-9@.-]+\Z")


def _keys_in_text(text):
    """The key blobs of TEXT: every `TYPE BASE64` pair of a line whose blob names TYPE (public key files, allowed signers lines)."""
    out = []
    for line in text.splitlines():
        tokens = line.split()
        for t, b in zip(tokens, tokens[1:]):
            if not _ANY_KEY_TYPE.match(t):
                continue
            try:
                blob = base64.b64decode(b, validate=True)
                if _Reader(blob, "key").name() == t:
                    out.append(blob)
            except (ValueError, OwnerSigError):
                continue
    return out


def _small_file(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, MAX_SIGNERS).decode("ascii", "replace")
    finally:
        os.close(fd)


def automated_keys(conf=None, state=None, repo=None, extra=()):
    """[(source, key)] of the automated signers qargi knows on this host: the public keys under CONF/credentials (the marshal's key, a
    grantee's key), every marshal allowed signers file STATE/marshal/*.signers, the gate's REPO/.check-record/allowed_signers when REPO is
    given, and EXTRA (source, key) pairs (a render pin's fingerprint, a grant's grantee key). CONF and STATE default to lib/paths.py's."""
    if conf is None or state is None:
        import paths
        conf = paths.conf() if conf is None else conf
        state = paths.state() if state is None else state
    files = []
    for d, pred in ((os.path.join(conf, "credentials"), lambda n: n.endswith(".pub")),
                    (os.path.join(state, "marshal"), lambda n: n.endswith(".signers"))):
        try:
            files += [os.path.join(d, n) for n in sorted(os.listdir(d)) if pred(n)]
        except OSError:
            pass
    if repo is not None:
        files.append(os.path.join(repo, ".check-record", "allowed_signers"))
    out = []
    for f in files:
        text = _small_file(f)
        if text is not None:
            out += [(f, blob) for blob in _keys_in_text(text)]
    return out + list(extra)


def _key_ids(key):
    """(fingerprints, raw Ed25519 keys) of one automated KEY: a blob, a public key or allowed signers line, or a SHA256: fingerprint."""
    if isinstance(key, (bytes, bytearray)):
        blobs = [bytes(key)]
    elif isinstance(key, str) and key.startswith("SHA256:"):
        return {key}, set()
    elif isinstance(key, str):
        blobs = _keys_in_text(key)
    else:
        raise OwnerSigError("usage", "an automated key is bytes or text")
    fps, raws = set(), set()
    for blob in blobs:
        fps.add(fingerprint(blob))
        try:
            r = _Reader(blob, "key")
            if r.name() in (ED, SK_ED):
                raws.add(r.string(MAX_KEY_BLOB))
        except OwnerSigError:
            pass
    return fps, raws


def check_distinct(entries, automated):
    """OwnerSigError signers-not-distinct when an owner key of ENTRIES is a key of AUTOMATED ((source, key) pairs or bare keys, as
    automated_keys() gives them): by fingerprint, and for the Ed25519 family by the raw public key, so the same key under another type
    is caught too. An owner key is never an automated key."""
    known = _known_automated(automated)
    for e in entries:
        source = _automated_source(e.key, known)
        if source is not None:
            raise OwnerSigError("signers-not-distinct", "line %d: the owner key %s is also a key of %s: an owner key is never an "
                                "automated signer's key" % (e.lineno, e.key.fingerprint, source))


def _known_automated(automated):
    """[(source, fingerprints, raw Ed25519 keys)] of AUTOMATED ((source, key) pairs or bare keys)."""
    known = []
    for item in automated:
        source, key = item if isinstance(item, tuple) else ("an automated signer", item)
        fps, raws = _key_ids(key)
        known.append((source, fps, raws))
    return known


def _automated_source(key, known):
    """The source of KNOWN (_known_automated()) whose key is KEY (Key), or None."""
    for source, fps, raws in known:
        if key.fingerprint in fps or (key.type in (ED, SK_ED) and key.public in raws):
            return source
    return None


# ---- verification -------------------------------------------------------------------------------------------------

def _utc(now):
    if now is None:
        return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    if not isinstance(now, datetime.datetime) or now.tzinfo is None:
        raise OwnerSigError("usage", "the verification time is an aware datetime")
    return now.astimezone(datetime.timezone.utc).replace(microsecond=0)


def _keygen_verify(keygen, signers, sig_bytes, message, principal, namespace, when):
    """(returncode, output) of `ssh-keygen -Y verify` on the snapshot bytes and the exact signature bytes, at WHEN, in a fresh private
    directory, with a minimal environment (no agent, no askpass, no provider; TZ=UTC, so valid-before and verify-time read as UTC)."""
    d = tempfile.mkdtemp(prefix="owner-sig.")
    try:
        os.chmod(d, 0o700)
        sf, sg = os.path.join(d, "owner_signers"), os.path.join(d, "sig")
        for path, content in ((sf, signers.data), (sg, sig_bytes)):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(content)
        env = {"PATH": "/usr/bin:/bin", "HOME": d, "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}
        args = [keygen, "-Y", "verify", "-f", sf, "-I", principal, "-n", namespace, "-s", sg,
                "-O", "verify-time=" + when.strftime("%Y%m%d%H%M%S")]
        try:
            p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=d,
                                 start_new_session=True)
        except OSError as e:
            raise OwnerSigError("keygen-missing", "cannot run %s: %s" % (keygen, e.strerror or e)) from None
        try:
            out, _ = p.communicate(message, timeout=KEYGEN_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.communicate()
            return 124, "timed out after %d s" % KEYGEN_TIMEOUT
        return p.returncode, out.decode("utf-8", "replace")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _listed(signers, principal, namespace, key, when, application):
    """The line of the snapshot SIGNERS that lets KEY (Key) sign NAMESPACE for PRINCIPAL at WHEN, with APPLICATION for an sk key;
    OwnerSigError sig-type, sig-principal, sig-key, sig-namespace, sig-expired or sig-application otherwise."""
    row = POLICY[namespace]
    if key.type not in row["types"]:
        raise OwnerSigError("sig-type", "a %s key does not sign %s, which admits only %s (a software key never signs a grant)"
                            % (key.type, namespace, ", ".join(row["types"])))
    mine = [e for e in signers.entries if e.principal == principal]
    if not mine:
        raise OwnerSigError("sig-principal", "the signers file lists no key for %s" % principal)
    mine = [e for e in mine if e.key.blob == key.blob]
    if not mine:
        raise OwnerSigError("sig-key", "the key %s is not listed for %s (currently unlisted)" % (key.fingerprint, principal))
    mine = [e for e in mine if namespace in e.namespaces]
    if not mine:
        raise OwnerSigError("sig-namespace", "the key %s is not listed for %s in namespace %s" % (key.fingerprint, principal, namespace))
    live = [e for e in mine if e.valid_before is None or when < e.valid_before]
    if not live:
        raise OwnerSigError("sig-expired", "the line of the key %s is valid before %s UTC, not at %s"
                            % (key.fingerprint, mine[0].valid_before_text, when.strftime("%Y-%m-%dT%H:%M:%SZ")))
    if key.type in SK_TYPES:
        if not isinstance(application, str) or not application:
            raise OwnerSigError("sig-application", "no application is configured for %s: an sk key is refused" % namespace)
        if key.application != application:
            raise OwnerSigError("sig-application", "the key's application is %r, not %r" % (key.application, application))
    return live[0]


def verify(message, armored, *, signers, principal, namespace, application=None, require_uv=False, now=None, keygen=None,
           git_object=False):
    """The receipt (dict) of an owner signature ARMORED over MESSAGE (bytes) by PRINCIPAL in NAMESPACE, checked against the snapshot
    SIGNERS (Signers) as the module's header says; OwnerSigError otherwise. APPLICATION is the project's application for this row (sk
    keys are refused without one). REQUIRE_UV can only add user verification to the row's flags. NOW (an aware datetime, default the
    current time) is used for valid-before and for ssh-keygen's -O verify-time. KEYGEN: an absolute path, default the ssh-keygen found
    at import. GIT_OBJECT: only the tag and commit verifiers pass it; `git` is refused without it."""
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    if not isinstance(message, (bytes, bytearray)):
        raise OwnerSigError("usage", "the message is bytes")
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    if namespace == NS_GIT and git_object is not True:
        raise OwnerSigError("sig-reserved", "the git namespace is reserved for signed tag and commit objects; release files use %s"
                            % NS_FILE)
    if not isinstance(principal, str) or set(principal) & _PATTERN_CHARS or not _PRINCIPAL.match(principal):
        raise OwnerSigError("usage", "the principal %r is not a literal principal" % (principal,))
    if not isinstance(require_uv, bool):
        raise OwnerSigError("usage", "require_uv is True or False")
    keygen = KEYGEN if keygen is None else keygen
    if not keygen:
        raise OwnerSigError("keygen-missing", "ssh-keygen was not found when owner_sig was imported")
    if not os.path.isabs(keygen):
        raise OwnerSigError("usage", "the key tool is an absolute path, not %r" % keygen)
    when = _utc(now)
    row = POLICY[namespace]

    sig = parse_signature(armored)
    if sig.namespace != namespace:
        raise OwnerSigError("sig-namespace", "the signature is for namespace %r, not %r" % (sig.namespace, namespace))
    key = sig.key
    entry = _listed(signers, principal, namespace, key, when, application)

    rc, out = _keygen_verify(keygen, signers, _rearmor(sig), bytes(message), principal, namespace, when)
    first = out.strip().splitlines()[0] if out.strip() else ""
    if rc != 0 or not first.startswith('Good "%s" signature for %s with ' % (namespace, principal)):
        raise OwnerSigError("sig-invalid", "ssh-keygen does not verify the signature (status %d): %s"
                            % (rc, "".join(c for c in first if " " <= c <= "~")[:200]))

    need = None
    if key.type in SK_TYPES:
        need = row["sk_flags"] | (FLAG_UV if require_uv else 0)
        if sig.flags & need != need:
            raise OwnerSigError("sig-flags", "flags 0x%02x lack 0x%02x: %s needs %s" % (sig.flags, need & ~sig.flags, namespace, _flag_words(need)))
    elif require_uv:
        raise OwnerSigError("sig-flags", "user verification is required and a software key shows no flags")

    return {
        "schema": RECEIPT_SCHEMA,
        "principal": principal,
        "namespace": namespace,
        "key_fingerprint": key.fingerprint,
        "key_type": key.type,
        "application": key.application,
        "flags": sig.flags,
        "flags_required": need,
        "counter": sig.counter,
        "software_key": key.software,
        "note": SOFTWARE_NOTE if key.software else _flag_words(sig.flags & (FLAG_UP | FLAG_UV)),
        "line": entry.lineno,
        "valid_before": entry.valid_before_text,
        "message_sha256": hashlib.sha256(bytes(message)).hexdigest(),
        "signers_path": signers.path,
        "signers_sha256": signers.sha256,
        "unprotected": signers.unprotected,
        "verified_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _rearmor(sig):
    """The armoured text of SIG's blob as ssh-keygen writes it (the bytes the parser read, re-armoured canonically)."""
    text = base64.b64encode(sig.blob).decode("ascii")
    return (BEGIN + "\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n" + END + "\n").encode("ascii")


def _flag_words(flags):
    words = [w for bit, w in ((FLAG_UP, "touch"), (FLAG_UV, "PIN")) if flags & bit]
    return " and ".join(words) if words else "no touch or PIN"
