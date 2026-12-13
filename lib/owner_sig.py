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
  system_keygen(candidates=SYSTEM_KEYGEN, root_uid=0) -> path
      The key tool: the first of a fixed list of system paths that exists (never a PATH lookup), as its real path, when the file and every
      directory to it (the path as written and its real path) are owned by ROOT_UID and not writable by group or others; OwnerSigError
      keygen-missing (none exists) or keygen-unsafe (the first that exists is not root's: no fallback to the next). KEYGEN, the default
      of verify(), is its answer at import (None when it refused). No environment variable names another tool.
  sign(key, namespace, payload, *, signers, principal, automated, environ, application=None, name=None, lines=(), git_object=False,
       now=None, context=None) -> (signature, receipt)
      The owner's signature (the armoured bytes ssh-keygen wrote) over PAYLOAD (bytes) with the private key file KEY in NAMESPACE, and
      the receipt verify() gives for it: one helper for release sign-tag, release file signing and grant issue. In order, before the
      device or the passphrase is asked: not in a member run, nor with QARGI_NESTED or QARGI_ACTOR in ENVIRON (sign-context); the code
      runs from the installed tool root (paths.installed_tool_root()), never from a checkout (sign-checkout); stdin is a terminal and the
      process has one (sign-terminal); the key tool is system_keygen()'s; the key file is an OpenSSH private key of an owner type
      (owner-key), its public key listed for PRINCIPAL and NAMESPACE in the snapshot SIGNERS and live at NOW, an sk key's application
      APPLICATION (the refusals of verify()), and not a key of AUTOMATED (as read_signers() takes it); a software key (R13) also
      passphrase-encrypted (its cipher is not none), a regular file of this user with one link and mode 0600 or stricter, outside every
      git work tree and repository, every member run directory and every qargi directory (home, config, state, the tool roots), else
      owner-key-unprotected. Then it prints what is signed, from the exact bytes (describe()), and runs `ssh-keygen -Y sign` on private
      copies of the key file and the payload (the bytes checked are the bytes signed) with an environment built from nothing
      (PATH=/usr/bin:/bin, HOME a private directory, TERM when it is a plain name, LANG=C, LC_ALL=C, TZ=UTC: no agent socket, askpass,
      security key provider or helper, LD_*, GIT_* or DISPLAY variable), on the caller's terminal: the PIN or passphrase prompt is
      ssh-keygen's own (sign-failed when it fails or times out). The signature must be by that key and is verified at once (verify(),
      with GIT_OBJECT); a signature that lacks the row's flags is refused (sig-flags), never returned.
      These checks prevent mistakes and substituted helpers; they do not authenticate the person (one OS user runs members, the lead
      and the owner's shell): the device's touch and PIN do, and a software key has only its passphrase.
      ENVIRON is the caller's environment (every caller passes its process environment): QARGI_NESTED and QARGI_ACTOR refuse, TERM is
      passed on when it is a plain name, nothing else of it is read. It is an argument because this module reads no environment of its
      own: its behaviour follows from its arguments, and no variable relocates or loosens anything.
      CONTEXT (SignContext) is for tests only (tests/owner_sig_harness.py injects the key tool, the terminal, the run and the roots
      through it); every other caller leaves it None, which reads the live process.
  describe(namespace, payload, *, key, principal, name=None, lines=(), key_file=None) -> [str]
      The display sign() prints before it signs: the namespace, the key (and KEY_FILE), the payload's size and sha256, and from the
      bytes: a tag's object, type, tag and tagger, a commit's tree, parents, author and committer (git; any other payload is refused,
      sign-payload), the file NAME (release files; required), the record's text (grants); then the caller's LINES (project, version,
      merge parents, push destinations, the grant in words). Every character outside printable ASCII, and the backslash, is shown
      escaped (\\xNN).
  parse_private_key(data) -> (cipher, Key)   the clear header of an OpenSSH private key file (openssh-key-v1, one key); nothing decrypted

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
  sig-invalid sig-flags keygen-missing keygen-unsafe usage
  sign-checkout sign-terminal sign-context sign-payload sign-failed owner-key owner-key-unprotected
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
import sys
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


# ---- the key tool ---------------------------------------------------------------------------------------------------

SYSTEM_KEYGEN = ("/usr/bin/ssh-keygen", "/bin/ssh-keygen")


def _root_owned(path, what, uid):
    """OwnerSigError keygen-unsafe unless PATH (stat follows links) is owned by UID and not writable by group or others."""
    try:
        st = os.stat(path)
    except OSError as e:
        raise OwnerSigError("keygen-unsafe", "%s %s: cannot stat: %s" % (what, path, e.strerror or e)) from None
    if st.st_uid != uid:
        raise OwnerSigError("keygen-unsafe", "%s %s is owned by uid %d, not %d" % (what, path, st.st_uid, uid))
    if st.st_mode & 0o022:
        raise OwnerSigError("keygen-unsafe", "%s %s is writable by group or others (mode %o)" % (what, path, stat.S_IMODE(st.st_mode)))
    return st


def system_keygen(candidates=SYSTEM_KEYGEN, root_uid=0):
    """The real path of the key tool, as the module's header says; OwnerSigError keygen-missing or keygen-unsafe. CANDIDATES and ROOT_UID
    are arguments for tests only."""
    for cand in candidates:
        if not (isinstance(cand, str) and os.path.isabs(cand) and os.path.normpath(cand) == cand):
            raise OwnerSigError("usage", "a key tool candidate is an absolute normal path, not %r" % (cand,))
        if not os.path.lexists(cand):
            continue
        real = os.path.realpath(cand)
        for p in (cand, real):
            d = os.path.dirname(p)
            while True:
                _root_owned(d, "the directory", root_uid)
                if d == os.path.dirname(d):
                    break
                d = os.path.dirname(d)
        st = _root_owned(real, "the key tool", root_uid)
        if not stat.S_ISREG(st.st_mode):
            raise OwnerSigError("keygen-unsafe", "the key tool %s is not a regular file" % real)
        if not st.st_mode & 0o111:
            raise OwnerSigError("keygen-unsafe", "the key tool %s is not executable" % real)
        return real
    raise OwnerSigError("keygen-missing", "no ssh-keygen at %s (the key tool is taken from this fixed list, never from PATH)"
                        % " or ".join(candidates))


def _resolve_keygen():
    try:
        return system_keygen(), None
    except OwnerSigError as e:
        return None, e


KEYGEN, KEYGEN_REFUSAL = _resolve_keygen()   # resolved once, at import; verify(keygen=) and SignContext(keygen=) pass another (tests)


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
        e = KEYGEN_REFUSAL
        raise OwnerSigError(e.code if e else "keygen-missing", "at import: %s" % (str(e).split(": ", 1)[-1] if e else "no ssh-keygen"))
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


# ---- signing ------------------------------------------------------------------------------------------------------

SIGN_TIMEOUT = 300        # seconds ssh-keygen may wait for the touch, the PIN or the passphrase
MAX_KEY_FILE = 16 * 1024  # bytes of a private key file (an sk key's file holds a handle, not the key)
MAX_SHOW = 200            # characters of one displayed value
MAX_SHOW_LINES = 60       # lines of a grant record shown
PRIVATE_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----"
PRIVATE_END = "-----END OPENSSH PRIVATE KEY-----"
PRIVATE_MAGIC = b"openssh-key-v1\x00"
_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z")
_HEX_OID = re.compile(rb"([0-9a-f]{40}|[0-9a-f]{64})\Z")


class SignContext:
    """What sign() reads of the process it runs in: TOOL_ROOT (the real tool root of this code), INSTALLED_ROOT (the one install.sh
    recorded, or None), TERMINAL (stdin is a terminal and the process has one), MEMBER_RUN (lib/marshal_refs.py's rule, shared with the
    guard), KEYGEN (None: system_keygen() at the call), QARGI_DIRS (the directories a software owner key may not be below), UID and OUT
    (where the display is written). live() reads the process; only tests build one (tests/owner_sig_harness.py)."""

    FIELDS = ("tool_root", "installed_root", "terminal", "member_run", "keygen", "qargi_dirs", "uid", "out")

    def __init__(self, **kv):
        if set(kv) != set(self.FIELDS):
            raise OwnerSigError("usage", "a sign context has exactly the fields %s" % ", ".join(self.FIELDS))
        for k, v in kv.items():
            setattr(self, k, v)

    @classmethod
    def live(cls):
        import marshal_refs                                    # the member-run rule of lib/guard.py (lib/marshal_refs.py)
        import paths                                           # the qargi locations (lib/paths.py)
        tool_root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        installed = paths.installed_tool_root()
        dirs = [paths.root(), paths.conf(), paths.state(), paths.live_root(), paths.live_conf(), paths.tool_root(), tool_root, installed]
        return cls(tool_root=tool_root, installed_root=installed, terminal=_has_terminal(), member_run=marshal_refs.in_member_run(),
                   keygen=None, qargi_dirs=[d for d in dirs if d], uid=os.geteuid(), out=sys.stderr)


def _has_terminal():
    if not os.isatty(0):
        return False
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        return False
    os.close(fd)
    return True


def _owner_context(ctx, environ):
    """OwnerSigError sign-context, sign-checkout or sign-terminal unless CTX and the caller's ENVIRON are the owner's own signing context
    (design section 4). These refusals prevent mistakes; they do not authenticate anyone."""
    if ctx.member_run:
        raise OwnerSigError("sign-context", "a member run cannot sign with an owner key: the owner signs at their own terminal")
    if environ.get("QARGI_NESTED"):
        raise OwnerSigError("sign-context", "QARGI_NESTED is set: a nested call cannot sign with an owner key")
    if environ.get("QARGI_ACTOR"):
        raise OwnerSigError("sign-context", "QARGI_ACTOR is set: a coordinator session cannot sign with an owner key")
    tool = os.path.realpath(ctx.tool_root) if ctx.tool_root else None
    installed = os.path.realpath(ctx.installed_root) if ctx.installed_root else None
    if installed is None:
        raise OwnerSigError("sign-checkout", "no installed tool root is recorded (install.sh --user records it): owner signing runs only "
                            "from the installed copy of qargi")
    if tool != installed:
        raise OwnerSigError("sign-checkout", "this code runs from %s, not from the installed tool root %s: owner signing never runs "
                            "from a checkout" % (tool, installed))
    if not ctx.terminal:
        raise OwnerSigError("sign-terminal", "stdin is not a terminal: the owner signs at their own terminal (ssh-keygen asks there)")


def _owner_key(msg):
    raise OwnerSigError("owner-key", msg)


def _read_key_file(path, uid):
    """(bytes, real path, stat) of the private key file PATH: a regular file of UID, opened by its real path without following a link."""
    real = os.path.realpath(path)
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError as e:
        _owner_key("%s: cannot open: %s" % (path, e.strerror or e))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            _owner_key("%s is not a regular file" % path)
        if st.st_uid != uid:
            _owner_key("%s is owned by uid %d, not this user (%d)" % (path, st.st_uid, uid))
        data = os.read(fd, MAX_KEY_FILE + 1)
        if len(data) > MAX_KEY_FILE:
            _owner_key("%s is over %d bytes: not a private key file" % (path, MAX_KEY_FILE))
        return data, real, st
    finally:
        os.close(fd)


def parse_private_key(data, what="the key file"):
    """(cipher name, Key) of an OpenSSH private key file DATA (openssh-key-v1, one key): the public key is read from the file's clear
    header, nothing is decrypted. OwnerSigError owner-key when it is not such a file or its key is not an owner type."""
    try:
        text = bytes(data).decode("ascii")
    except UnicodeDecodeError:
        _owner_key("%s is not ASCII: not an OpenSSH private key" % what)
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if len(lines) < 3 or lines[0] != PRIVATE_BEGIN or lines[-1] != PRIVATE_END:
        _owner_key("%s is not an OpenSSH private key (%s)" % (what, PRIVATE_BEGIN))
    try:
        blob = base64.b64decode("".join(lines[1:-1]), validate=True)
    except ValueError:
        _owner_key("%s: the key is not base64" % what)
    if not blob.startswith(PRIVATE_MAGIC):
        _owner_key("%s is not in the openssh-key-v1 format" % what)
    try:
        r = _Reader(blob[len(PRIVATE_MAGIC):], what)
        cipher, kdf = r.name(), r.name()
        r.string(MAX_KEY_FILE)                                 # kdf options
        n = r.u32()
        if n != 1:
            _owner_key("%s holds %d keys, not one" % (what, n))
        pub = r.string(MAX_KEY_BLOB)
        r.string(MAX_KEY_FILE)                                 # the private section (encrypted unless the cipher is none)
        r.end()
        key = parse_key_blob(pub, "the key of %s" % what)
    except OwnerSigError as e:
        if e.code == "owner-key":
            raise
        _owner_key(str(e).split(": ", 1)[1])
    if (cipher == "none") != (kdf == "none"):
        _owner_key("%s: the cipher %s and the kdf %s do not go together" % (what, cipher, kdf))
    return cipher, key


def _below(path, root):
    root = os.path.realpath(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


def _git_dir(p):
    """True when P is what git takes for a repository: a directory with HEAD, objects and refs, or a `gitdir:` file (a linked work tree
    or a submodule). An empty directory named .git is not one."""
    if os.path.isfile(p):
        try:
            with open(p, "rb") as f:
                return f.read(8) == b"gitdir: "
        except OSError:
            return False
    return os.path.isdir(p) and os.path.isfile(os.path.join(p, "HEAD")) and all(
        os.path.isdir(os.path.join(p, n)) for n in ("objects", "refs"))


def _software_rules(path, real, st, cipher, ctx):
    """OwnerSigError owner-key-unprotected unless the software owner key file PATH (real path REAL, stat ST) keeps R13's rules."""
    def no(why):
        raise OwnerSigError("owner-key-unprotected", "the software owner key %s %s (R13: passphrase-encrypted, mode 0600, outside every "
                            "work tree, run directory and qargi directory)" % (path, why))
    if cipher == "none":
        no("is not passphrase-encrypted")
    if st.st_mode & 0o077:
        no("has mode %o: group or others can reach it" % stat.S_IMODE(st.st_mode))
    if st.st_nlink != 1:
        no("has %d links, not one" % st.st_nlink)
    d = os.path.dirname(real)
    while True:
        if _git_dir(os.path.join(d, ".git")):
            no("is inside the git work tree %s" % d)
        if _git_dir(d):
            no("is inside the git repository %s" % d)
        if os.path.isfile(os.path.join(d, "ability")) and os.path.isfile(os.path.join(d, "refs.before")):
            no("is inside the member run directory %s" % d)
        if d == os.path.dirname(d):
            break
        d = os.path.dirname(d)
    for q in ctx.qargi_dirs:
        if _below(real, q):
            no("is inside the qargi directory %s" % q)


def _show(value):
    """VALUE (bytes or text) as printable ASCII: every other byte (and the backslash) escaped as \\xNN, at most MAX_SHOW characters."""
    b = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8", "replace")
    out = "".join(chr(c) if 0x20 <= c <= 0x7E and c != 0x5C else "\\x%02x" % c for c in b)
    return out if len(out) <= MAX_SHOW else out[:MAX_SHOW] + "... (%d characters)" % len(out)


def _payload(why):
    raise OwnerSigError("sign-payload", why)


def _describe_git(payload):
    header, sep, body = payload.partition(b"\n\n")
    if not sep:
        _payload("the git namespace signs a tag or commit object; this payload has no header and message")
    fields = header.split(b"\n")
    msg = body.split(b"\n")
    if fields[0].startswith(b"object "):
        names = [f.split(b" ", 1)[0] for f in fields]
        if names != [b"object", b"type", b"tag", b"tagger"] or any(b" " not in f for f in fields):
            _payload("a tag object's header is object, type, tag and tagger, in that order")
        if not _HEX_OID.match(fields[0].split(b" ", 1)[1]):
            _payload("the tag's object is not a full object id")
        out = ["  tag object"]
        out += ["    %-9s %s" % (n.decode("ascii"), _show(f.split(b" ", 1)[1])) for n, f in zip(names, fields)]
    elif fields[0].startswith(b"tree "):
        out, seen, other = ["  commit object"], [], []
        for f in fields:
            if f.startswith(b" "):
                continue                                       # the continuation of a multi-line header
            n, _, v = f.partition(b" ")
            if n in (b"tree", b"parent", b"author", b"committer"):
                seen.append(n)
                out.append("    %-9s %s" % (n.decode("ascii"), _show(v)))
            else:
                other.append(_show(n))
        if seen.count(b"tree") != 1 or seen.count(b"author") != 1 or seen.count(b"committer") != 1:
            _payload("a commit object's header has one tree, one author and one committer")
        if other:
            out.append("    other     %s" % ", ".join(other))
    else:
        _payload("the git namespace signs a tag or commit object; this payload is neither")
    count = len(msg) - (1 if msg[-1] == b"" else 0)
    out.append("    message   %s (%d lines)" % (_show(msg[0]) if msg[0] else "(empty first line)", count))
    return out


def describe(namespace, payload, *, key, principal, name=None, lines=(), key_file=None):
    """The lines sign() prints before it signs (the module's header); OwnerSigError sign-payload when PAYLOAD is not what NAMESPACE
    signs."""
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    payload = bytes(payload)
    if key.software:
        kind = SOFTWARE_NOTE + "; ssh-keygen asks for its passphrase"
    else:
        kind = "application %s; the device asks for %s" % (_show(key.application), _flag_words(POLICY[namespace]["sk_flags"]))
    out = ["qargi: an owner signature is asked for; check what is signed before you touch the key or type the passphrase",
           "  namespace   %s (%s)" % (namespace, POLICY[namespace]["use"]),
           "  principal   %s" % _show(principal),
           "  key         %s %s (%s)" % (key.type, key.fingerprint, kind)]
    if key_file:
        out.append("  key file    %s (ssh-keygen is given a private copy of it)" % _show(key_file))
    out.append("  payload     %d bytes, sha256 %s" % (len(payload), hashlib.sha256(payload).hexdigest()))
    if namespace == NS_GIT:
        out += _describe_git(payload)
    elif namespace == NS_FILE:
        if not isinstance(name, str) or not name:
            _payload("a release file is signed with its name: pass name=")
        out.append("  file        %s" % _show(name))
    else:
        text = payload.split(b"\n")
        if text and text[-1] == b"":
            text.pop()
        out.append("  record")
        out += ["    %s" % _show(t) for t in text[:MAX_SHOW_LINES]]
        if len(text) > MAX_SHOW_LINES:
            out.append("    ... %d more lines" % (len(text) - MAX_SHOW_LINES))
    if isinstance(lines, (str, bytes)):
        lines = [lines]
    if lines:
        out.append("  context")
        out += ["    %s" % _show(t) for t in lines]
    return out


def _sign_env(environ, home):
    term = environ.get("TERM", "")
    return {"PATH": "/usr/bin:/bin", "HOME": home, "TERM": term if _TERM.match(term) else "dumb", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}


def _private_write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _keygen_sign(keygen, key_data, payload, namespace, environ):
    """The armoured signature `ssh-keygen -Y sign` writes for PAYLOAD with the key file bytes KEY_DATA, both copied into a fresh private
    directory (the bytes that were checked are the bytes signed), with the environment of _sign_env and the caller's terminal."""
    d = tempfile.mkdtemp(prefix="owner-sign.")
    try:
        os.chmod(d, 0o700)
        kf, pf = os.path.join(d, "key"), os.path.join(d, "payload")
        _private_write(kf, key_data)
        _private_write(pf, payload)
        args = [keygen, "-Y", "sign", "-f", kf, "-n", namespace, pf]
        try:
            p = subprocess.Popen(args, env=_sign_env(environ, d), cwd=d, close_fds=True)    # stdin, stdout and stderr: the caller's terminal
        except OSError as e:
            raise OwnerSigError("keygen-missing", "cannot run %s: %s" % (keygen, e.strerror or e)) from None
        try:
            rc = p.wait(timeout=SIGN_TIMEOUT)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise OwnerSigError("sign-failed", "ssh-keygen did not sign within %d s" % SIGN_TIMEOUT) from None
        if rc != 0:
            raise OwnerSigError("sign-failed", "ssh-keygen -Y sign exited %d: nothing was signed" % rc)
        try:
            fd = os.open(pf + ".sig", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as e:
            raise OwnerSigError("sign-failed", "ssh-keygen wrote no signature: %s" % (e.strerror or e)) from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OwnerSigError("sign-failed", "the signature ssh-keygen wrote is not a regular file")
            out = os.read(fd, MAX_ARMOR + 1)
        finally:
            os.close(fd)
        if len(out) > MAX_ARMOR:
            raise OwnerSigError("sign-failed", "the signature ssh-keygen wrote is over %d bytes" % MAX_ARMOR)
        return out
    finally:
        shutil.rmtree(d, ignore_errors=True)


def sign(key, namespace, payload, *, signers, principal, automated, environ, application=None, name=None, lines=(), git_object=False,
         now=None, context=None):
    """(signature bytes, receipt) of the owner's signature over PAYLOAD with the private key file KEY in NAMESPACE, as the module's header
    says; OwnerSigError otherwise. Nothing is asked of the device or the person until every check before signing has passed."""
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    if not isinstance(payload, (bytes, bytearray)):
        raise OwnerSigError("usage", "the payload is bytes")
    payload = bytes(payload)
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    if namespace == NS_GIT and git_object is not True:
        raise OwnerSigError("sig-reserved", "the git namespace is reserved for signed tag and commit objects; release files use %s"
                            % NS_FILE)
    if not isinstance(principal, str) or set(principal) & _PATTERN_CHARS or not _PRINCIPAL.match(principal):
        raise OwnerSigError("usage", "the principal %r is not a literal principal" % (principal,))
    if not isinstance(key, str) or not os.path.isabs(key):
        raise OwnerSigError("usage", "the key file is an absolute path, not %r" % (key,))
    if not hasattr(environ, "get"):
        raise OwnerSigError("usage", "environ is the caller's environment (a mapping: its process environment)")
    ctx = SignContext.live() if context is None else context
    if not isinstance(ctx, SignContext):
        raise OwnerSigError("usage", "context is a SignContext")
    _owner_context(ctx, environ)
    keygen = system_keygen() if ctx.keygen is None else ctx.keygen
    if not isinstance(keygen, str) or not os.path.isabs(keygen):
        raise OwnerSigError("usage", "the key tool is an absolute path, not %r" % (keygen,))
    when = _utc(now)

    data, real, st = _read_key_file(key, ctx.uid)
    cipher, owner = parse_private_key(data, key)
    _listed(signers, principal, namespace, owner, when, application)
    source = _automated_source(owner, _known_automated(automated))
    if source is not None:
        raise OwnerSigError("owner-key-unprotected" if owner.software else "signers-not-distinct",
                            "the owner key %s is also a key of %s: an owner key is never an automated signer's key"
                            % (owner.fingerprint, source))
    if owner.software:
        _software_rules(key, real, st, cipher, ctx)
    shown = describe(namespace, payload, key=owner, principal=principal, name=name, lines=lines, key_file=key)
    ctx.out.write("\n".join(shown) + "\n")
    ctx.out.flush()

    armored = _keygen_sign(keygen, data, payload, namespace, environ)
    sig = parse_signature(armored)
    if sig.key.blob != owner.blob:
        raise OwnerSigError("sign-failed", "the signature is by the key %s, not by %s" % (sig.key.fingerprint, owner.fingerprint))
    receipt = verify(payload, armored, signers=signers, principal=principal, namespace=namespace, application=application, now=when,
                     keygen=keygen, git_object=git_object)
    return armored, receipt
