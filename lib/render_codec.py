#!/usr/bin/env python3
"""The codec of the render broker protocol (draft revision 18, formats.md sections 2 and 3), the part the gate needs and no more.

Reads and writes no file and prints nothing. A private seed is never part of an exception's text."""
import base64
import hashlib
import json
import os

MAX_INT = 2**53 - 1
MAX_WIRE_BYTES = 1 << 20        # unless the caller gives another bound
MAX_NODES = 1 << 16


class WireError(ValueError):
    """The broker's MALFORMED."""


def check_value(value, max_nodes=MAX_NODES):
    """Raises WireError. Iterative, so deep nesting cannot exhaust the stack. max_nodes None: no bound, for a value this process built."""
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
    """Python's encoder with ensure_ascii off escapes exactly what section 2.2 asks; member names are ASCII, so their text order is the byte order."""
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
    """An upper bound without decoding: every value but the first has a `,`, a `[` or a `{` of its own before it. Those inside strings only make it looser."""
    return 1 + data.count(b",") + data.count(b"[") + data.count(b"{")


def parse_wire(data: bytes, limit=MAX_WIRE_BYTES, max_nodes=MAX_NODES):
    """WireError; what is too long or could hold too many values is refused before it is decoded."""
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
    value = parse_wire(data, limit)
    if not isinstance(value, dict):
        raise WireError("a record is a JSON object")
    return value


def bytes_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def unsigned(record: dict) -> dict:
    return {k: v for k, v in record.items() if k != "signature"}


def record_digest(record: dict) -> str:
    """Without the top-level `signature` member."""
    return bytes_digest(canonical(unsigned(record)))


def body_digest(body) -> str:
    """The whole body: nothing is removed, not even a member named `signature`."""
    return bytes_digest(canonical(body))


# Ed25519 (RFC 8032 section 5.1) in pure Python: the standard library has none, and ssh-keygen signs only the SSHSIG wrapping.
# Signing is NOT constant time: _mul_fixed hides the control flow, but the arithmetic varies with the key and the nonce. Another local account that can
# time the gate may learn something about the key; a machine shared with untrusted accounts is outside what this protects.
# Verification refuses a key or an R point that is not canonical or has small order: with such a key the equation can hold for a signature that
# proves no possession.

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
    """Public scalars only: its time depends on s."""
    q = _IDENTITY
    while s > 0:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _mul_fixed(s, p):
    """For a secret scalar 0 <= s < 2^256: the same additions and doublings whatever s is."""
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
    """None when S is not the canonical encoding of a point."""
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _small_order(p):
    for _ in range(3):
        p = _add(p, p)
    return _equal(p, _IDENTITY)


def ed25519_public_ok(public) -> bool:
    """Never raises. False for a key a signature cannot prove possession of."""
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
    """RFC 8032 section 7.1, test 1, run once before the first signature; AssertionError if the arithmetic is wrong."""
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
    return "SHA256:" + base64.b64encode(hashlib.sha256(ssh_public_blob(public)).digest()).decode().rstrip("=")


def ssh_public_line(public: bytes, comment: str) -> str:
    return "ssh-ed25519 " + base64.b64encode(ssh_public_blob(public)).decode() + " " + comment


def public_from_ssh_line(line: str) -> bytes:
    """ValueError for anything but an `ssh-ed25519 BASE64 [comment]` line."""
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
    """ValueError unless the bytes encode back to the same text: one canonical spelling."""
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


_KEY_MAGIC = b"openssh-key-v1\x00"
_KEY_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----"
_KEY_END = "-----END OPENSSH PRIVATE KEY-----"


def openssh_private_key(seed: bytes, comment: str) -> str:
    """As `ssh-keygen -t ed25519 -N ''` writes it."""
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
    """ValueError, which names no key material, for anything but one unencrypted, undamaged ssh-ed25519 key."""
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


def sign_ed(record: dict, seed: bytes) -> dict:
    """Any old signature is replaced."""
    selftest()
    body = unsigned(record)
    sig = ed25519_sign(seed, canonical(body))
    out = dict(body)
    out["signature"] = {"alg": "ed25519", "key_id": key_id(ed25519_public(seed)), "value": base64.b64encode(sig).decode()}
    return out


def verify_ed(record, public: bytes) -> bool:
    """Never raises. key_id is compared before the value."""
    try:
        sig = record.get("signature")
        if not isinstance(sig, dict) or sig.get("alg") != "ed25519" or sig.get("key_id") != key_id(public):
            return False
        raw = b64decode_strict(sig.get("value"))
        return ed25519_verify(public, canonical(unsigned(record)), raw)
    except (ValueError, TypeError, AttributeError):
        return False


_SIG_BEGIN = "-----BEGIN SSH SIGNATURE-----"
_SIG_END = "-----END SSH SIGNATURE-----"


def sshsig_parse(armored: str) -> dict:
    """ValueError when the armour or the blob does not parse."""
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
    """None when it verifies, else OWNER_SIGNATURE, OWNER_NAMESPACE, OWNER_PRINCIPAL or OWNER_KEY. Never raises. The order of the checks is the one of section 3,
    and the first failure decides the code."""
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
