#!/usr/bin/env python3
"""Signs as a hardware security key would, without one: the two test-only sk credentials of the check-record/1 conformance suite
(for the fixtures of group Y that need a security-key signature). Standard library only; it imports nothing of qargi and
nothing of verify-record.py, so the verifier is checked against signatures it did not make. OpenSSH (`ssh-keygen -Y verify`) decides
whether a signature made here is good.

  skforge.py pub  TYPE APPLICATION
      prints the public key as an allowed signers line takes it: `TYPE-NAME BASE64`
  skforge.py sign TYPE APPLICATION NAMESPACE FLAGS COUNTER [--hash sha256|sha512] [--lens R,S] [--alg NAME] [--key-type NAME]
                  [--trailing HEX] < MESSAGE
      prints the armoured SSH signature (SSHSIG) of the bytes on standard input in NAMESPACE, as the authenticator reports FLAGS
      (0x01 touch, 0x04 PIN; decimal or 0x hex) and COUNTER

TYPE is sk-ed25519 (sk-ssh-ed25519@openssh.com) or sk-ecdsa (sk-ecdsa-sha2-nistp256@openssh.com). The private keys are not stored:
each is derived from a fixed public label (LABELS), so anyone can sign with them. TEST ONLY: never list one of them in an owner
signers file that guards a real repository. APPLICATION is part of the public key blob, so one credential under two applications is
two keys.

The authenticator signs  sha256(application) || flags || uint32 counter || sha256(data)  where data is the SSHSIG signed blob
("SSHSIG", string namespace, string reserved, string hash algorithm, string H(message)): sk-ed25519 signs those bytes (PureEd25519,
RFC 8032), sk-ecdsa signs their SHA-256 (ECDSA on P-256, the nonce derived from the key and the digest). The signature blob is
string(algorithm), string(signature data), byte flags, uint32 counter; the ECDSA signature data is two SSH mpints r and s.

Options for the refusal fixtures (each makes a signature that a strict verifier refuses):
  --lens R,S       sign again (another nonce) until the mpints r and s are R and S bytes long (sk-ecdsa: 33, 32, or 31 for 31 or fewer)
  --alg NAME       write NAME as the signature algorithm (the signature data is unchanged)
  --key-type NAME  write NAME as the type of the key blob in the signature (the rest of the blob is unchanged)
  --trailing HEX   append these bytes to the signature blob, after the counter
"""
import argparse
import base64
import hashlib
import hmac
import sys

SK_ED = 'sk-ssh-ed25519@openssh.com'
SK_EC = 'sk-ecdsa-sha2-nistp256@openssh.com'
TYPES = {'sk-ed25519': SK_ED, 'sk-ecdsa': SK_EC}
LABELS = {'sk-ed25519': b'check-record/1 conformance suite: test-only sk-ssh-ed25519 credential (public, never trusted)',
          'sk-ecdsa': b'check-record/1 conformance suite: test-only sk-ecdsa-sha2-nistp256 credential (public, never trusted)'}

# ---- Ed25519 (RFC 8032) ---------------------------------------------------------------------------------------------------------

EP = 2 ** 255 - 19
EL = 2 ** 252 + 27742317777372353535851937790883648493
ED_D = -121665 * pow(121666, EP - 2, EP) % EP
SQRT_M1 = pow(2, (EP - 1) // 4, EP)


def _ed_add(P, Q):
    a = (P[1] - P[0]) * (Q[1] - Q[0]) % EP
    b = (P[1] + P[0]) * (Q[1] + Q[0]) % EP
    c = 2 * P[3] * Q[3] * ED_D % EP
    d = 2 * P[2] * Q[2] % EP
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % EP, g * h % EP, f * g % EP, e * h % EP)


def _ed_mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _ed_add(Q, P)
        P = _ed_add(P, P)
        s >>= 1
    return Q


def _ed_encode(P):
    zi = pow(P[2], EP - 2, EP)
    x, y = P[0] * zi % EP, P[1] * zi % EP
    return (y | ((x & 1) << 255)).to_bytes(32, 'little')


def _ed_base():
    y = 4 * pow(5, EP - 2, EP) % EP
    x2 = (y * y - 1) * pow(ED_D * y * y + 1, EP - 2, EP) % EP
    x = pow(x2, (EP + 3) // 8, EP)
    if (x * x - x2) % EP:
        x = x * SQRT_M1 % EP
    if x & 1:
        x = EP - x
    return (x, y, 1, x * y % EP)


ED_B = _ed_base()


class Ed25519:
    def __init__(self, seed):
        h = hashlib.sha512(seed).digest()
        a = int.from_bytes(h[:32], 'little')
        a &= (1 << 254) - 8
        a |= 1 << 254
        self.a, self.prefix = a, h[32:]
        self.public = _ed_encode(_ed_mul(a, ED_B))

    def sign(self, msg):
        r = int.from_bytes(hashlib.sha512(self.prefix + msg).digest(), 'little') % EL
        R = _ed_encode(_ed_mul(r, ED_B))
        k = int.from_bytes(hashlib.sha512(R + self.public + msg).digest(), 'little') % EL
        return R + ((r + k * self.a) % EL).to_bytes(32, 'little')


# ---- ECDSA on P-256 (SEC 2), Jacobian coordinates --------------------------------------------------------------------------------

PP = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
PN = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
PG = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _jdouble(P):
    X, Y, Z = P
    if not Y:
        return (0, 1, 0)
    ysq = Y * Y % PP
    s = 4 * X * ysq % PP
    zz = Z * Z % PP
    m = 3 * (X - zz) * (X + zz) % PP
    nx = (m * m - 2 * s) % PP
    ny = (m * (s - nx) - 8 * ysq * ysq) % PP
    return (nx, ny, 2 * Y * Z % PP)


def _jadd(P, Q):
    if not P[2]:
        return Q
    if not Q[2]:
        return P
    z1, z2 = P[2] * P[2] % PP, Q[2] * Q[2] % PP
    u1, u2 = P[0] * z2 % PP, Q[0] * z1 % PP
    s1, s2 = P[1] * z2 * Q[2] % PP, Q[1] * z1 * P[2] % PP
    if u1 == u2:
        return _jdouble(P) if s1 == s2 else (0, 1, 0)
    h, r = (u2 - u1) % PP, (s2 - s1) % PP
    h2 = h * h % PP
    h3 = h * h2 % PP
    u1h2 = u1 * h2 % PP
    nx = (r * r - h3 - 2 * u1h2) % PP
    ny = (r * (u1h2 - nx) - s1 * h3) % PP
    return (nx, ny, h * P[2] * Q[2] % PP)


def _p_mul(k, G=PG):
    """k * G in Jacobian coordinates."""
    R, Q = (0, 1, 0), (G[0], G[1], 1)
    while k:
        if k & 1:
            R = _jadd(R, Q)
        Q = _jdouble(Q)
        k >>= 1
    return R


def _p_x(R):
    zi = pow(R[2], PP - 2, PP)
    return R[0] * zi * zi % PP


class P256:
    def __init__(self, seed):
        self.d = int.from_bytes(hashlib.sha256(seed).digest(), 'big') % (PN - 1) + 1
        R = _p_mul(self.d)
        zi = pow(R[2], PP - 2, PP)
        x, y = R[0] * zi * zi % PP, R[1] * zi * zi * zi % PP
        self.point = b'\x04' + x.to_bytes(32, 'big') + y.to_bytes(32, 'big')

    def signatures(self, msg):
        """(r, s) signatures of MSG (ECDSA over its SHA-256), one per nonce: the first nonce is derived from the key and the digest, each
        next one is the previous plus one, so that a search for mpint lengths costs one point addition per signature. A test key's
        nonces need not be secret."""
        e = int.from_bytes(hashlib.sha256(msg).digest(), 'big')
        k = int.from_bytes(hmac.new(self.d.to_bytes(32, 'big'), e.to_bytes(32, 'big'), hashlib.sha256).digest(), 'big') % (PN // 2) + 1
        R, G = _p_mul(k), (PG[0], PG[1], 1)
        while True:
            r = _p_x(R) % PN
            s = pow(k, PN - 2, PN) * (e + r * self.d) % PN
            if r and s:
                yield r, s
            R, k = _jadd(R, G), k + 1


# ---- SSH wire ------------------------------------------------------------------------------------------------------------------------

def sstr(b):
    return len(b).to_bytes(4, 'big') + b


def mpint(n):
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big') if n else b''
    if raw and raw[0] & 0x80:
        raw = b'\x00' + raw
    return sstr(raw)


def key_blob(kind, app, key_type=None):
    name = (key_type or TYPES[kind]).encode()
    if kind == 'sk-ed25519':
        return sstr(name) + sstr(Ed25519(LABELS[kind]).public) + sstr(app.encode())
    return sstr(name) + sstr(b'nistp256') + sstr(P256(LABELS[kind]).point) + sstr(app.encode())


def armor(blob):
    t = base64.b64encode(blob).decode('ascii')
    return '-----BEGIN SSH SIGNATURE-----\n' + '\n'.join(t[i:i + 70] for i in range(0, len(t), 70)) + '\n-----END SSH SIGNATURE-----\n'


def _len_ok(raw_len, want):
    return raw_len <= 31 if want == 31 else raw_len == want


def sign(kind, app, namespace, flags, counter, message, hash_alg='sha512', lens=None, alg=None, key_type=None, trailing=b''):
    signed = b'SSHSIG' + sstr(namespace.encode()) + sstr(b'') + sstr(hash_alg.encode()) + sstr(hashlib.new(hash_alg, message).digest())
    pre = hashlib.sha256(app.encode()).digest() + bytes([flags]) + counter.to_bytes(4, 'big') + hashlib.sha256(signed).digest()
    if kind == 'sk-ed25519':
        data = Ed25519(LABELS[kind]).sign(pre)
    else:
        for tries, (r, s) in enumerate(P256(LABELS[kind]).signatures(pre)):
            data = mpint(r) + mpint(s)
            if lens is None or (_len_ok(len(mpint(r)) - 4, lens[0]) and _len_ok(len(mpint(s)) - 4, lens[1])):
                break
            if tries > 60000:
                sys.exit('skforge: no signature with mpints of %d and %d bytes' % lens)
    sig = sstr((alg or TYPES[kind]).encode()) + sstr(data) + bytes([flags]) + counter.to_bytes(4, 'big') + trailing
    return armor(b'SSHSIG' + (1).to_bytes(4, 'big') + sstr(key_blob(kind, app, key_type)) + sstr(namespace.encode()) + sstr(b'')
                 + sstr(hash_alg.encode()) + sstr(sig))


def main(argv):
    ap = argparse.ArgumentParser(prog='skforge.py', description='sign as a test-only security key would')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('pub')
    p.add_argument('type', choices=sorted(TYPES))
    p.add_argument('application')
    s = sub.add_parser('sign')
    s.add_argument('type', choices=sorted(TYPES))
    s.add_argument('application')
    s.add_argument('namespace')
    s.add_argument('flags', type=lambda v: int(v, 0))
    s.add_argument('counter', type=int)
    s.add_argument('--hash', default='sha512', choices=('sha256', 'sha512'))
    s.add_argument('--lens', type=lambda v: tuple(int(x) for x in v.split(',')))
    s.add_argument('--alg')
    s.add_argument('--key-type')
    s.add_argument('--trailing', type=bytes.fromhex, default=b'')
    a = ap.parse_args(argv)
    if a.cmd == 'pub':
        print('%s %s' % (TYPES[a.type], base64.b64encode(key_blob(a.type, a.application)).decode('ascii')))
        return 0
    if not 0 <= a.flags <= 255 or not 0 <= a.counter < 2 ** 32:
        ap.error('flags is a byte and counter a uint32')
    sys.stdout.write(sign(a.type, a.application, a.namespace, a.flags, a.counter, sys.stdin.buffer.read(), a.hash, a.lens, a.alg,
                          a.key_type, a.trailing))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
