#!/usr/bin/env python3
"""Makes the fixed owner-signature vectors of tests/fixtures/owner-sig/ once, without a security key (lib/owner_sig.py is the code they
test; nothing here imports it or any other qargi module).

  python3 tests/sk_forge.py OUT_DIR [--work DIR]

writes OUT_DIR/vectors.json. The private keys are made in a temporary directory (under --work when given) and removed at exit: only public
keys and signatures are written, so no private key is ever committed.

How each kind is made:
  ssh-ed25519                  the real `ssh-keygen -t ed25519` and `ssh-keygen -Y sign` (no agent: SSH_AUTH_SOCK is not passed)
  sk-ssh-ed25519@openssh.com   an Ed25519 key made by `openssl genpkey` stands in for the authenticator's credential. The authenticator
                               signs  sha256(application) || flags || uint32 counter || sha256(data)  where data is the SSHSIG signed
                               blob ("SSHSIG", string namespace, string reserved, string hash algorithm, string H(message)); `openssl
                               pkeyutl -sign -rawin` signs those bytes as they are (PureEd25519), the signature data is its 64 bytes
  sk-ecdsa-sha2-nistp256@...   a P-256 key made by `openssl genpkey`; `openssl dgst -sha256 -sign` signs the same concatenation (ECDSA over
                               its SHA-256), and the DER signature is re-encoded as two SSH mpints r and s. Signatures are made until each
                               of the mpint lengths the tests need occurs (33 bytes with a leading zero, 32, and 31 or fewer, for r and
                               for s), because ECDSA integers have no fixed length on the wire

For both sk kinds the signature blob is string(algorithm), string(signature data), byte flags, uint32 counter, and the key blob carries
the application; flags and counter are chosen per vector, so the refusal tests have authentic signatures that lack a flag. Each vector
names its outcome (`expect`: accept, or the refusal code of lib/owner_sig.py) under a signers file that lists every key for the
namespaces its row admits, with the owner application for git and release files and the grant application for grants.
OpenSSH, not this script, decides whether a vector verifies: tests/test_owner_sig.py runs `ssh-keygen -Y verify` on every positive one.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

MESSAGE = b"qargi owner signature test vector\nthe bytes every vector signs\n"
PRINCIPAL = "owner@test.invalid"
OWNER_APP = "ssh:qargi-owner"
GRANT_APP = "ssh:qargi-grant"
NS_GIT, NS_FILE, NS_GRANT = "git", "qargi-release-file/1", "qargi-grant/1"
SK_ED = "sk-ssh-ed25519@openssh.com"
SK_EC = "sk-ecdsa-sha2-nistp256@openssh.com"
ED = "ssh-ed25519"
P256_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def sstr(b):
    return len(b).to_bytes(4, "big") + b


def mpint(n):
    if n == 0:
        return sstr(b"")
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return sstr(raw)


def armor(blob):
    text = base64.b64encode(blob).decode("ascii")
    return "-----BEGIN SSH SIGNATURE-----\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n-----END SSH SIGNATURE-----\n"


def run(args, data=None):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C", "HOME": WORK}
    p = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False)
    if p.returncode != 0:
        sys.exit("sk_forge: %s failed: %s" % (args[0], p.stderr.decode("utf-8", "replace").strip()))
    return p.stdout


def der_ints(der):
    """r and s of a DER ECDSA-Sig-Value (SEQUENCE of two INTEGERs, short lengths only: a P-256 signature fits)."""
    if der[0] != 0x30 or der[1] != len(der) - 2:
        raise ValueError("not a DER signature")
    out, i = [], 2
    for _ in range(2):
        if der[i] != 0x02:
            raise ValueError("not a DER integer")
        n = der[i + 1]
        out.append(int.from_bytes(der[i + 2:i + 2 + n], "big"))
        i += 2 + n
    if i != len(der):
        raise ValueError("trailing bytes in the DER signature")
    return out


def signed_data(namespace, hash_alg="sha512"):
    h = hashlib.new(hash_alg, MESSAGE).digest()
    return b"SSHSIG" + sstr(namespace.encode()) + sstr(b"") + sstr(hash_alg.encode()) + sstr(h)


def sk_preimage(application, flags, counter, namespace):
    return (hashlib.sha256(application.encode()).digest() + bytes([flags]) + counter.to_bytes(4, "big")
            + hashlib.sha256(signed_data(namespace)).digest())


def sshsig(key_blob, namespace, sig_blob, hash_alg="sha512"):
    return armor(b"SSHSIG" + (1).to_bytes(4, "big") + sstr(key_blob) + sstr(namespace.encode()) + sstr(b"") + sstr(hash_alg.encode())
                 + sstr(sig_blob))


class SkEd:
    def __init__(self, name, application):
        self.name, self.application = name, application
        self.pem = os.path.join(WORK, name + ".pem")
        run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", self.pem])
        spki = run(["openssl", "pkey", "-in", self.pem, "-pubout", "-outform", "DER"])
        self.public = spki[-32:]
        self.blob = sstr(SK_ED.encode()) + sstr(self.public) + sstr(application.encode())

    def sign(self, namespace, flags, counter):
        path = os.path.join(WORK, "data")
        with open(path, "wb") as f:
            f.write(sk_preimage(self.application, flags, counter, namespace))
        sig = run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", self.pem, "-in", path])
        if len(sig) != 64:
            sys.exit("sk_forge: an Ed25519 signature of %d bytes" % len(sig))
        blob = sstr(SK_ED.encode()) + sstr(sig) + bytes([flags]) + counter.to_bytes(4, "big")
        return sshsig(self.blob, namespace, blob), {}


class SkEc:
    def __init__(self, name, application):
        self.name, self.application = name, application
        self.pem = os.path.join(WORK, name + ".pem")
        run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", self.pem])
        spki = run(["openssl", "pkey", "-in", self.pem, "-pubout", "-outform", "DER"])
        self.point = spki[-65:]
        if self.point[0] != 4:
            sys.exit("sk_forge: the P-256 public key is not an uncompressed point")
        self.blob = sstr(SK_EC.encode()) + sstr(b"nistp256") + sstr(self.point) + sstr(application.encode())

    def sign_rs(self, namespace, flags, counter):
        path = os.path.join(WORK, "data")
        with open(path, "wb") as f:
            f.write(sk_preimage(self.application, flags, counter, namespace))
        r, s = der_ints(run(["openssl", "dgst", "-sha256", "-sign", self.pem, path]))
        if not (0 < r < P256_N and 0 < s < P256_N):
            sys.exit("sk_forge: r or s out of range")
        return r, s

    def encode(self, namespace, flags, counter, r, s):
        rb, sb = mpint(r), mpint(s)
        blob = sstr(SK_EC.encode()) + sstr(rb + sb) + bytes([flags]) + counter.to_bytes(4, "big")
        return sshsig(self.blob, namespace, blob), {"r_len": len(rb) - 4, "s_len": len(sb) - 4}

    def sign(self, namespace, flags, counter):
        return self.encode(namespace, flags, counter, *self.sign_rs(namespace, flags, counter))


class Ed:
    def __init__(self, name):
        self.name, self.application = name, None
        self.path = os.path.join(WORK, name)
        run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", self.path])
        with open(self.path + ".pub") as f:
            t, b64 = f.read().split()[:2]
        self.blob = base64.b64decode(b64)

    def sign(self, namespace, flags, counter):
        out = run(["ssh-keygen", "-q", "-Y", "sign", "-f", self.path, "-n", namespace], MESSAGE)
        return out.decode("ascii"), {}


def key_type(k):
    return {SkEd: SK_ED, SkEc: SK_EC, Ed: ED}[type(k)]


def main():
    global WORK
    ap = argparse.ArgumentParser(description="make tests/fixtures/owner-sig/vectors.json")
    ap.add_argument("out")
    ap.add_argument("--work", help="the directory the temporary private keys go under")
    a = ap.parse_args()
    for tool in ("openssl", "ssh-keygen"):
        if not shutil.which(tool):
            sys.exit("sk_forge: %s is not installed" % tool)
    WORK = tempfile.mkdtemp(prefix="sk-forge.", dir=a.work)
    try:
        keys = [SkEd("ske-owner", OWNER_APP), SkEd("ske-grant", GRANT_APP), SkEc("skp-owner", OWNER_APP), SkEc("skp-grant", GRANT_APP),
                Ed("ed-owner")]
        K = {k.name: k for k in keys}
        vectors = []
        counter = [100]

        def add(name, key, namespace, flags, expect, note):
            counter[0] += 1
            armored, extra = K[key].sign(namespace, flags, counter[0])
            v = {"name": name, "key": key, "namespace": namespace, "flags": flags, "counter": counter[0] if flags is not None else None,
                 "expect": expect, "note": note, "armored": armored}
            v.update(extra)
            vectors.append(v)

        for key in ("ske-owner", "skp-owner"):
            add(key + "-git-05", key, NS_GIT, 0x05, "accept", "touch and PIN, tag namespace")
            add(key + "-file-05", key, NS_FILE, 0x05, "accept", "touch and PIN, release file")
            add(key + "-file-01", key, NS_FILE, 0x01, "sig-flags", "touch only, release file: no PIN")
            add(key + "-file-04", key, NS_FILE, 0x04, "sig-flags", "PIN only, release file: no touch")
            add(key + "-file-00", key, NS_FILE, 0x00, "sig-flags", "no flag, release file")
            add(key + "-git-01", key, NS_GIT, 0x01, "sig-flags", "touch only, tag namespace: no PIN")
            add(key + "-file-85", key, NS_FILE, 0x85, "accept", "touch, PIN and an unrelated high bit (the mask decides)")
        for key in ("ske-grant", "skp-grant"):
            add(key + "-grant-01", key, NS_GRANT, 0x01, "accept", "touch, grant")
            add(key + "-grant-05", key, NS_GRANT, 0x05, "accept", "touch and PIN, grant")
            add(key + "-grant-04", key, NS_GRANT, 0x04, "sig-flags", "PIN only, grant: no touch")
            add(key + "-grant-00", key, NS_GRANT, 0x00, "sig-flags", "no flag, grant")
            add(key + "-file-05", key, NS_FILE, 0x05, "sig-application", "the grant credential signing a release file")
        add("ed-owner-git", "ed-owner", NS_GIT, None, "accept", "software key, tag namespace")
        add("ed-owner-file", "ed-owner", NS_FILE, None, "accept", "software key, release file")
        add("ed-owner-grant", "ed-owner", NS_GRANT, None, "sig-type", "software key, grant: a software key never signs a grant")

        # P-256 integers of every length class, for r and for s: (33, 33), (32, 32), (33, 32), (32, 33), r of 31 or fewer, s of 31 or fewer
        want = {"r33-s33": lambda r, s: r == 33 and s == 33, "r32-s32": lambda r, s: r == 32 and s == 32,
                "r33-s32": lambda r, s: r == 33 and s == 32, "r32-s33": lambda r, s: r == 32 and s == 33,
                "r-short": lambda r, s: r <= 31, "s-short": lambda r, s: s <= 31}
        ec = K["skp-owner"]
        tries = 0
        while want and tries < 40000:
            tries += 1
            counter[0] += 1
            r, s = ec.sign_rs(NS_FILE, 0x05, counter[0])
            armored, extra = ec.encode(NS_FILE, 0x05, counter[0], r, s)
            for label, ok in list(want.items()):
                if ok(extra["r_len"], extra["s_len"]):
                    v = {"name": "skp-owner-file-05-" + label, "key": "skp-owner", "namespace": NS_FILE, "flags": 0x05,
                         "counter": counter[0], "expect": "accept",
                         "note": "P-256 integers of lengths r %d, s %d" % (extra["r_len"], extra["s_len"]),
                         "armored": armored}
                    v.update(extra)
                    vectors.append(v)
                    del want[label]
                    break
        if want:
            sys.exit("sk_forge: no signature with %s after %d tries" % (", ".join(sorted(want)), tries))

        out = {
            "schema": "qargi.owner-sig-vectors/1",
            "made_by": "tests/sk_forge.py",
            "message": MESSAGE.decode("ascii"),
            "principal": PRINCIPAL,
            "applications": {"owner": OWNER_APP, "grant": GRANT_APP},
            "keys": {k.name: {"type": key_type(k), "application": k.application,
                              "public": key_type(k) + " " + base64.b64encode(k.blob).decode("ascii")} for k in keys},
            "vectors": vectors,
        }
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "vectors.json"), "w") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
        print("sk_forge: %d vectors, %d keys, %d P-256 signatures tried" % (len(vectors), len(keys), tries))
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


WORK = None
if __name__ == "__main__":
    main()
