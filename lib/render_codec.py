#!/usr/bin/env python3
"""The codec of the render broker protocol (draft revision 16, formats.md sections 2 and 3), the part the gate needs and no more.

  parse_wire(bytes)        strict wire parsing (section 2.1): no byte order mark, valid UTF-8, no lone surrogate, no duplicate member
                           (compared after unescaping), ASCII member names, integers only (no fraction, no exponent, no -0) within
                           +-(2^53-1), no NaN or Infinity; anything else raises WireError. Bounded before anything is decoded: at most
                           MAX_WIRE_BYTES bytes and MAX_NODES values (an upper bound counted on the raw bytes), so a large frame is
                           refused before the decoder allocates its tree
  canonical(value)         canonical bytes (section 2.2): members sorted by name, no whitespace, shortest integers, only `"`, `\\` and the
                           controls escaped (lowercase \\u00XX), every other code point literal UTF-8 (U+007F, `/`, `<`, `>`, `&`, U+2028)
  record_digest(record)    sha256 over the canonical bytes without the top-level `signature` member (section 2.3)
  body_digest(body)        sha256 over the canonical bytes of the whole body, a member named `signature` included
  bytes_digest(data)       sha256 over raw bytes; every digest is written `sha256:` and 64 lowercase hex digits
  ed25519_*                RFC 8032 Ed25519 in pure Python (the standard library has none); checked against RFC 8032 test 1; a public
                           key or an R point that is not canonically encoded or has small order is refused
  key_id(public)           the OpenSSH SHA256 fingerprint of an Ed25519 key, as `ssh-keygen -l` prints it
  sign_ed / verify_ed      the `sig-ed` signature object of a gate or broker record (section 3)
  owner_check(...)         the eight ordered checks of an owner record's SSHSIG against the pinned principal and fingerprint (section 3)
  openssh_private_*        the unencrypted openssh-key-v1 file the gate key is kept in (and the fake owner key of the test vectors)

Nothing here reads or writes a file; nothing prints. A private seed is never part of an exception's text."""
import base64
import hashlib
import json
import os

MAX_INT = 2**53 - 1
MAX_WIRE_BYTES = 1 << 20        # the largest record or broker answer parse_wire takes unless the caller gives another bound
MAX_NODES = 1 << 16             # the most JSON values (objects, lists, strings, numbers, literals) one parsed value may hold


class WireError(ValueError):
    """Bytes or a value that the wire rules of section 2.1 refuse (the broker's MALFORMED)."""


# =============================================================================================== wire parsing and canonical bytes

def check_value(value, max_nodes=MAX_NODES):
    """Raise WireError unless VALUE holds only what the wire allows: null, booleans, integers within +-(2^53-1), strings that are valid
    Unicode (no lone surrogate), lists, and objects whose member names are ASCII strings, and no more than MAX_NODES values (None: no
    bound, for a value this process built). Iterative, so deep nesting cannot exhaust the stack."""
    stack, nodes = [value], 0
    while stack:
        v = stack.pop()
        nodes += 1
        if max_nodes is not None and nodes > max_nodes:
            raise WireError("the value holds more than %d values" % max_nodes)
        if v is None or isinstance(v, bool):
            continue
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                raise WireError("a string holds a lone surrogate") from None
            continue
        if isinstance(v, int):
            if not -MAX_INT <= v <= MAX_INT:
                raise WireError("an integer is outside +-(2^53-1)")
            continue
        if isinstance(v, float):
            raise WireError("a number has a fraction or an exponent")
        if isinstance(v, list):
            stack.extend(v)
            continue
        if isinstance(v, dict):
            for k, item in v.items():
                if not isinstance(k, str) or not k.isascii():
                    raise WireError("a member name is not ASCII")
                stack.append(item)
            continue
        raise WireError("a value of type %s is not allowed" % type(v).__name__)


def canonical(value) -> bytes:
    """The canonical bytes of VALUE (section 2.2). Python's encoder with ensure_ascii off escapes exactly `"`, `\\` and the controls below
    U+0020 (\\b \\t \\n \\f \\r, the others as lowercase \\u00XX) and nothing else; member names are ASCII, so sorting them as strings is
    sorting them as bytes."""
    check_value(value, None)
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError) as e:
        raise WireError("the value has no canonical form: %s" % type(e).__name__) from None


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise WireError("a member name is repeated")
        out[k] = v
    return out


def _integer(token):
    if token == "-0":
        raise WireError("-0 is not allowed")
    return int(token)


def _refuse_number(token):
    raise WireError("the number %.20s is not allowed" % token)


def wire_nodes(data: bytes) -> int:
    """An upper bound on the number of JSON values DATA can hold, counted on the raw bytes without decoding them: every value but the
    first follows a `,` or opens right after a `[` or `{`, so the values are at most 1 + the count of those three bytes (the ones inside
    strings make the bound looser, never smaller)."""
    return 1 + data.count(b",") + data.count(b"[") + data.count(b"{")


def parse_wire(data: bytes, limit=MAX_WIRE_BYTES, max_nodes=MAX_NODES):
    """Parse DATA under the strict rules of section 2.1, or raise WireError. DATA longer than LIMIT bytes, or able to hold more than
    MAX_NODES values, is refused before it is decoded."""
    if not isinstance(data, (bytes, bytearray)):
        raise WireError("wire data must be bytes")
    if len(data) > limit:
        raise WireError("the bytes are longer than %d" % limit)
    if wire_nodes(data) > max_nodes:
        raise WireError("the bytes can hold more than %d values" % max_nodes)
    if bytes(data[:3]) == b"\xef\xbb\xbf":
        raise WireError("the bytes start with a byte order mark")
    try:
        text = bytes(data).decode("utf-8")
        value = json.loads(text, object_pairs_hook=_no_duplicates, parse_int=_integer, parse_float=_refuse_number,
                           parse_constant=_refuse_number)
    except WireError:
        raise
    except (ValueError, RecursionError) as e:
        raise WireError("the bytes are not strict JSON: %s" % type(e).__name__) from None
    check_value(value, max_nodes)
    return value


def parse_record(data: bytes, limit=MAX_WIRE_BYTES) -> dict:
    """A record off the wire: strict JSON whose top level is an object."""
    value = parse_wire(data, limit)
    if not isinstance(value, dict):
        raise WireError("a record is a JSON object")
    return value


# =============================================================================================== digests

def bytes_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def unsigned(record: dict) -> dict:
    return {k: v for k, v in record.items() if k != "signature"}


def record_digest(record: dict) -> str:
    """The record digest: the canonical bytes without the top-level `signature` member."""
    return bytes_digest(canonical(unsigned(record)))


def body_digest(body) -> str:
    """The body digest: the canonical bytes of the whole body; nothing is removed, not even a member named `signature`."""
    return bytes_digest(canonical(body))


# =============================================================================================== Ed25519 (RFC 8032 section 5.1)
#
# Pure Python on the standard library, which has no Ed25519, and no tool the project installs signs raw Ed25519 either: `ssh-keygen -Y
# sign` and ssh-agent sign only the SSHSIG wrapping (section 3's owner records), never the raw canonical bytes a `sig-ed` record needs. So the
# gate signs here, and that has a cost that is stated plainly:
#
# Signing is NOT constant time. Python's integers take time that depends on their values, and so does every modular operation below.
# _mul_fixed runs the same sequence of point operations for every scalar (a double and an add for each of 256 bits, the result picked by
# index), so the gross control flow does not follow the key's bits, but the arithmetic underneath still varies with the secret scalar and
# the nonce. A process that can time the gate's signing finely enough may learn something about the key. Who can do that:
#   - the owner's own account, which can read the key file anyway;
#   - ANOTHER LOCAL ACCOUNT on the same machine: file permissions keep it from the key file, but not from timers, caches and scheduling it
#     shares with the gate's process. This is the case the permissions do not cover. No attack is known to us against this code, and none
#     was tried, but nothing here rules one out; a gate on a machine shared with accounts that are not trusted is outside what this
#     implementation protects;
#   - the broker, which sees only when a request arrives, after the network's jitter.
# What the key can do is bounded: it asks the broker for work inside an owner-signed envelope whose caps the broker meters, and the owner
# replaces it by signing an envelope for a new gate key.
#
# Verification handles only public values and uses the faster _mul. It refuses a public key or an R point that is not canonically encoded
# (y >= p, or x = 0 with the sign bit set) or has small order (8 * P is the identity): with such a pinned key the group equation can hold
# for a signature that proves no possession of a key. S must be below the group order.

_P = 2**255 - 19
_Q = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)
_IDENTITY = (0, 1, 1, 0)


def _inv(x):
    return pow(x, _P - 2, _P)


def _add(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s, p):
    """s * p by double and add (public scalars only)."""
    q = _IDENTITY
    while s > 0:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _mul_fixed(s, p):
    """s * p for a secret scalar 0 <= s < 2^256: the same 256 additions and 256 doublings whatever s is."""
    q = _IDENTITY
    for i in range(255, -1, -1):
        q = _add(q, q)
        both = (q, _add(q, p))
        q = both[(s >> i) & 1]
    return q


def _equal(p, q):
    return (p[0] * q[2] - q[0] * p[2]) % _P == 0 and (p[1] * q[2] - q[1] * p[2]) % _P == 0


def _recover_x(y, sign):
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * _inv(5) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _compress(p):
    zinv = _inv(p[2])
    x, y = p[0] * zinv % _P, p[1] * zinv % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s):
    """The point S encodes, or None when S is not the canonical encoding of a point (y >= p, x = 0 with the sign bit set, no square root)."""
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _small_order(p):
    """True when 8 * P is the identity: P is one of the eight points of the torsion subgroup."""
    for _ in range(3):
        p = _add(p, p)
    return _equal(p, _IDENTITY)


def ed25519_public_ok(public) -> bool:
    """True when PUBLIC is 32 bytes that canonically encode a point of the curve that does not have small order: a key a signature can
    prove possession of. Never raises."""
    if not isinstance(public, (bytes, bytearray)) or len(public) != 32:
        return False
    a = _decompress(bytes(public))
    return a is not None and not _small_order(a)


def _expand(seed):
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def _hq(data):
    return int.from_bytes(hashlib.sha512(data).digest(), "little") % _Q


def _seed_bytes(seed):
    if not isinstance(seed, (bytes, bytearray)) or len(seed) != 32:
        raise ValueError("an Ed25519 seed is 32 bytes")
    return bytes(seed)


def ed25519_public(seed: bytes) -> bytes:
    a, _ = _expand(_seed_bytes(seed))
    return _compress(_mul_fixed(a, _G))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _expand(_seed_bytes(seed))
    public = _compress(_mul_fixed(a, _G))
    r = _hq(prefix + message)
    rs = _compress(_mul_fixed(r, _G))
    s = (r + _hq(rs + public + message) * a) % _Q
    return rs + int.to_bytes(s, 32, "little")


def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if not isinstance(public, (bytes, bytearray)) or not isinstance(signature, (bytes, bytearray)):
        return False
    if len(public) != 32 or len(signature) != 64:
        return False
    a, r = _decompress(bytes(public)), _decompress(bytes(signature[:32]))
    if a is None or r is None or _small_order(a) or _small_order(r):
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _Q:
        return False
    h = _hq(bytes(signature[:32]) + bytes(public) + message)
    return _equal(_mul(s, _G), _add(r, _mul(h, a)))


_SELFTEST = []


def selftest():
    """RFC 8032 section 7.1, test 1: the seed gives the public key, the signature of the empty message, and the signature verifies (and fails
    for another message). Run once before the first signature; raises AssertionError if the arithmetic is wrong."""
    if _SELFTEST:
        return
    seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    public = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    if not (ed25519_public(seed) == public and ed25519_sign(seed, b"") == sig and ed25519_verify(public, b"", sig)
            and not ed25519_verify(public, b"x", sig)):
        raise AssertionError("Ed25519 does not reproduce RFC 8032 test 1")
    _SELFTEST.append(True)


# =============================================================================================== SSH wire, key ids

def _sstr(b: bytes) -> bytes:
    return len(b).to_bytes(4, "big") + b


class _Reader:
    def __init__(self, b):
        self.b, self.o = b, 0

    def u32(self):
        if self.o + 4 > len(self.b):
            raise ValueError("short")
        v = int.from_bytes(self.b[self.o:self.o + 4], "big")
        self.o += 4
        return v

    def s(self):
        n = self.u32()
        if self.o + n > len(self.b):
            raise ValueError("short")
        v = self.b[self.o:self.o + n]
        self.o += n
        return v

    def rest(self):
        return self.b[self.o:]

    def done(self):
        return self.o == len(self.b)


def ssh_public_blob(public: bytes) -> bytes:
    return _sstr(b"ssh-ed25519") + _sstr(public)


def key_id(public: bytes) -> str:
    """The OpenSSH SHA256 fingerprint of an Ed25519 public key (`SHA256:` and 43 base64 characters)."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(ssh_public_blob(public)).digest()).decode().rstrip("=")


def ssh_public_line(public: bytes, comment: str) -> str:
    return "ssh-ed25519 " + base64.b64encode(ssh_public_blob(public)).decode() + " " + comment


def public_from_ssh_line(line: str) -> bytes:
    """The 32-byte key of an `ssh-ed25519 BASE64 [comment]` line; ValueError for anything else."""
    parts = line.split()
    if len(parts) < 2 or parts[0] != "ssh-ed25519":
        raise ValueError("not an ssh-ed25519 public key line")
    r = _Reader(b64decode_strict(parts[1]))
    if r.s() != b"ssh-ed25519":
        raise ValueError("not an ssh-ed25519 key blob")
    public = r.s()
    if not r.done() or len(public) != 32:
        raise ValueError("a malformed ssh-ed25519 key blob")
    return public


def b64decode_strict(text) -> bytes:
    """Base64 with padding and nothing else, in its one canonical spelling (the bytes encode back to the same text); ValueError otherwise."""
    if isinstance(text, str):
        if not text.isascii():
            raise ValueError("base64 text is ASCII")
        raw = text.encode("ascii")
    elif isinstance(text, (bytes, bytearray)):
        raw = bytes(text)
    else:
        raise ValueError("base64 text is a string")
    try:
        out = base64.b64decode(raw, validate=True)
    except ValueError:
        raise ValueError("not base64") from None
    if base64.b64encode(out) != raw:
        raise ValueError("base64 that is not in its canonical spelling")
    return out


# =============================================================================================== openssh-key-v1 (unencrypted)

_KEY_MAGIC = b"openssh-key-v1\x00"
_KEY_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----"
_KEY_END = "-----END OPENSSH PRIVATE KEY-----"


def openssh_private_key(seed: bytes, comment: str) -> str:
    """The unencrypted openssh-key-v1 text of an Ed25519 seed, as `ssh-keygen -t ed25519 -N ''` writes it (a random check integer)."""
    seed = _seed_bytes(seed)
    public = ed25519_public(seed)
    check = os.urandom(4)
    private = (check + check + _sstr(b"ssh-ed25519") + _sstr(public) + _sstr(seed + public) + _sstr(comment.encode("utf-8")))
    pad = 1
    while len(private) % 8:
        private += bytes([pad])
        pad += 1
    blob = (_KEY_MAGIC + _sstr(b"none") + _sstr(b"none") + _sstr(b"") + (1).to_bytes(4, "big") + _sstr(ssh_public_blob(public))
            + _sstr(private))
    text = base64.b64encode(blob).decode()
    return _KEY_BEGIN + "\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n" + _KEY_END + "\n"


def openssh_private_seed(text: str) -> bytes:
    """The Ed25519 seed of an unencrypted openssh-key-v1 text holding one ssh-ed25519 key; ValueError (naming no key material) for an
    encrypted key, another key type, a damaged check integer or padding, a public key that does not match the seed, or trailing bytes."""
    lines = text.strip().split("\n")
    if len(lines) < 3 or lines[0].strip() != _KEY_BEGIN or lines[-1].strip() != _KEY_END:
        raise ValueError("not an OpenSSH private key")
    try:
        blob = base64.b64decode("".join(l.strip() for l in lines[1:-1]), validate=True)
    except ValueError:
        raise ValueError("the private key is not base64") from None
    if not blob.startswith(_KEY_MAGIC):
        raise ValueError("not an openssh-key-v1 private key")
    r = _Reader(blob[len(_KEY_MAGIC):])
    if r.s() != b"none" or r.s() != b"none" or r.s() != b"":
        raise ValueError("an encrypted private key")
    if r.u32() != 1:
        raise ValueError("one key expected")
    outer_public = r.s()
    private = r.s()
    if not r.done():
        raise ValueError("trailing bytes after the private key")
    p = _Reader(private)
    if p.u32() != p.u32():
        raise ValueError("the private key's check integers differ")
    if p.s() != b"ssh-ed25519":
        raise ValueError("not an Ed25519 private key")
    public = p.s()
    pair = p.s()
    p.s()                                                                   # the comment
    padding = p.rest()
    if padding != bytes(range(1, len(padding) + 1)) or len(padding) >= 8 or len(private) % 8:
        raise ValueError("the private key's padding is damaged")
    if len(public) != 32 or len(pair) != 64 or pair[32:] != public or outer_public != ssh_public_blob(public):
        raise ValueError("the private key's public parts disagree")
    seed = pair[:32]
    if ed25519_public(seed) != public:
        raise ValueError("the private key does not match its public key")
    return seed


# =============================================================================================== record signatures (section 3)

def sign_ed(record: dict, seed: bytes) -> dict:
    """RECORD with its `sig-ed` signature over the canonical bytes without `signature` (any old one is replaced)."""
    selftest()
    body = unsigned(record)
    sig = ed25519_sign(seed, canonical(body))
    out = dict(body)
    out["signature"] = {"alg": "ed25519", "key_id": key_id(ed25519_public(seed)), "value": base64.b64encode(sig).decode()}
    return out


def verify_ed(record, public: bytes) -> bool:
    """True when RECORD carries a `sig-ed` signature by PUBLIC: `alg` ed25519, `key_id` the key's fingerprint (compared before the value),
    a canonical base64 value of 64 bytes, verified over the canonical bytes without `signature`. Never raises."""
    try:
        sig = record.get("signature")
        if not isinstance(sig, dict) or sig.get("alg") != "ed25519" or sig.get("key_id") != key_id(public):
            return False
        raw = b64decode_strict(sig.get("value"))
        return ed25519_verify(public, canonical(unsigned(record)), raw)
    except (ValueError, TypeError, AttributeError):
        return False


# =============================================================================================== owner SSHSIG (section 3)

_SIG_BEGIN = "-----BEGIN SSH SIGNATURE-----"
_SIG_END = "-----END SSH SIGNATURE-----"


def sshsig_parse(armored: str) -> dict:
    """The parts of an armoured SSHSIG of an ssh-ed25519 key; ValueError when the armour or the blob does not parse."""
    if not isinstance(armored, str):
        raise ValueError("armour")
    lines = armored.strip().split("\n")
    if len(lines) < 3 or lines[0] != _SIG_BEGIN or lines[-1] != _SIG_END:
        raise ValueError("armour")
    b = base64.b64decode("".join(lines[1:-1]), validate=True)
    if not b.startswith(b"SSHSIG"):
        raise ValueError("magic")
    r = _Reader(b[6:])
    if r.u32() != 1:
        raise ValueError("version")
    pk = _Reader(r.s())
    if pk.s() != b"ssh-ed25519":
        raise ValueError("key type")
    public = pk.s()
    namespace, reserved, hash_alg = r.s(), r.s(), r.s()
    sg = _Reader(r.s())
    if sg.s() != b"ssh-ed25519":
        raise ValueError("signature type")
    sig = sg.s()
    if not r.done() or not pk.done() or not sg.done() or len(public) != 32:
        raise ValueError("trailing bytes")
    return {"public": public, "namespace": namespace, "reserved": reserved, "hash_alg": hash_alg, "sig": sig}


def owner_check(record, pin: dict, namespace: str):
    """The owner signature of RECORD under PIN ({"principal", "key_id"}) for the format's NAMESPACE, checked in the order of section 3; the
    first failure decides the code. None when it verifies, else OWNER_SIGNATURE, OWNER_NAMESPACE, OWNER_PRINCIPAL or OWNER_KEY. Never raises.
      1 alg is sshsig                          OWNER_SIGNATURE
      2 the stated namespace is NAMESPACE      OWNER_NAMESPACE
      3 principal is the pinned principal      OWNER_PRINCIPAL
      4 key_id is the pinned fingerprint       OWNER_KEY
      5 the armour and the blob parse          OWNER_SIGNATURE
      6 the blob's namespace is NAMESPACE      OWNER_NAMESPACE
      7 the blob's key has the pinned print    OWNER_KEY
      8 sha512 or sha256, and it verifies      OWNER_SIGNATURE"""
    sig = record.get("signature") if isinstance(record, dict) else None
    if not isinstance(sig, dict) or sig.get("alg") != "sshsig":
        return "OWNER_SIGNATURE"
    if sig.get("namespace") != namespace:
        return "OWNER_NAMESPACE"
    if sig.get("principal") != pin.get("principal"):
        return "OWNER_PRINCIPAL"
    if sig.get("key_id") != pin.get("key_id"):
        return "OWNER_KEY"
    try:
        s = sshsig_parse(sig.get("value"))
    except ValueError:
        return "OWNER_SIGNATURE"
    if s["namespace"] != namespace.encode("utf-8"):
        return "OWNER_NAMESPACE"
    if key_id(s["public"]) != pin.get("key_id"):
        return "OWNER_KEY"
    if s["hash_alg"] not in (b"sha512", b"sha256") or s["reserved"] != b"":
        return "OWNER_SIGNATURE"
    try:
        message = canonical(unsigned(record))
    except WireError:
        return "OWNER_SIGNATURE"
    h = hashlib.new(s["hash_alg"].decode("ascii"), message).digest()
    signed = b"SSHSIG" + _sstr(s["namespace"]) + _sstr(b"") + _sstr(s["hash_alg"]) + _sstr(h)
    return None if ed25519_verify(s["public"], signed, s["sig"]) else "OWNER_SIGNATURE"
