#!/usr/bin/env python3
"""lib/owner_sig.py: owner signatures of hardware security keys (sk-ssh-ed25519, sk-ecdsa-sha2-nistp256) and software ssh-ed25519 keys.

  vectors        the fixed vectors of tests/fixtures/owner-sig/vectors.json (made once by tests/sk_forge.py with openssl and ssh-keygen,
                 not by the code under test) give their recorded outcome: every positive one for the three types (P-256 integers of
                 every mpint length among them) is accepted and was authenticated by the real ssh-keygen, every authentic signature
                 that lacks a flag of its namespace is refused (sig-flags), the grant credential signing a release file is refused
                 (sig-application), a software key signing a grant is refused (sig-type); the flags and counter are authenticated
  policy         require_uv only raises the requirement; git is reserved for the object verifiers; key, namespace, principal and
                 application mismatches; valid-before in UTC, at its boundary, the same as ssh-keygen reads it
  wire           every truncation, trailing bytes at every level, bounds, mpint encodings, points, algorithm and key type mismatches,
                 certificates, WebAuthn and unknown kinds, the armour; canonical_armor() of a signature file from another machine
                 (CR line ends and blank lines around removed, re-armoured as ssh-keygen writes it; two armours, an oversized file and
                 everything parse_signature() refuses are refused)
  grammar        one comma-separated options field (a space-separated one is refused), literal principals and namespaces, the
                 refused options, key types and lines, calendar dates; ssh-keygen accepts the lines the grammar accepts
  location       /etc/qargi/owner_signers below an injected root when it exists (no fallback when it is unsafe), else the qargi home,
                 flagged unprotected; links, modes, owners, link counts and file types; one snapshot, hashed, used by ssh-keygen
  distinct       an owner key that is an automated signer's key refuses the file
  keygen         the key tool's minimal environment and arguments
  catalogue      every code the module raises is in the header's list of codes and in the catalogue of refusals (lib/refusals.json)
Offline; needs the real ssh-keygen (a bootstrap tool). Run: python3 tests/test_owner_sig.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import ast, base64, datetime, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)
import owner_sig as O  # noqa: E402
import owner_sig_harness as H  # noqa: E402

with open(os.path.join(HERE, "fixtures", "owner-sig", "vectors.json")) as _f:
    VEC = json.load(_f)
MESSAGE = VEC["message"].encode("ascii")
PRINCIPAL = VEC["principal"]
APP = VEC["applications"]
KEYS = VEC["keys"]
V = {v["name"]: v for v in VEC["vectors"]}
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 12, 12, 0, 0, tzinfo=UTC)
ALL_NS = "git,qargi-release-file/1,qargi-grant/1"
SW_NS = "git,qargi-release-file/1"
UID = os.getuid()


def app_for(ns):
    return APP["grant"] if ns == O.NS_GRANT else APP["owner"]


def line(key, ns=None, principal=PRINCIPAL, extra="", comment=None):
    k = KEYS[key]
    if ns is None:
        ns = SW_NS if k["type"] == O.ED else ALL_NS
    return '%s namespaces="%s"%s %s %s' % (principal, ns, extra, k["public"], comment if comment is not None else key)


def standard_lines():
    return [line(k) for k in sorted(KEYS)]


# ---- an independent SSH wire reader and writer (the tests' own, not the module's) -----------------------------------

def sstr(b):
    return len(b).to_bytes(4, "big") + b


def strings(b):
    out, o = [], 0
    while o < len(b):
        n = int.from_bytes(b[o:o + 4], "big")
        out.append(b[o + 4:o + 4 + n])
        o += 4 + n
    return out


def unarmor(armored):
    lines = armored.strip().split("\n")
    return base64.b64decode("".join(lines[1:-1]))


def armor(blob, width=70, kind="SSH SIGNATURE"):
    t = base64.b64encode(blob).decode("ascii")
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (kind, "\n".join(t[i:i + width] for i in range(0, len(t), width)), kind)


def split(armored):
    """(key blob, namespace, reserved, hash, signature blob) of an SSHSIG."""
    blob = unarmor(armored)
    assert blob[:6] == b"SSHSIG" and blob[6:10] == b"\x00\x00\x00\x01"
    parts = strings(blob[10:])
    assert len(parts) == 5
    return parts


def build(key, ns, reserved, hash_alg, sig, version=1, magic=b"SSHSIG", tail=b""):
    return armor(magic + version.to_bytes(4, "big") + sstr(key) + sstr(ns) + sstr(reserved) + sstr(hash_alg) + sstr(sig) + tail)


def with_parts(armored, **kv):
    k, ns, res, h, s = split(armored)
    d = dict(key=k, ns=ns, reserved=res, hash_alg=h, sig=s)
    d.update(kv)
    return build(**d)


def sig_parts(sig_blob):
    """(algorithm, data, trailer bytes) of a signature blob."""
    n = int.from_bytes(sig_blob[:4], "big")
    alg = sig_blob[4:4 + n]
    o = 4 + n
    m = int.from_bytes(sig_blob[o:o + 4], "big")
    return alg, sig_blob[o + 4:o + 4 + m], sig_blob[o + 4 + m:]


def mpints(data):
    return strings(data)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="owner-sig-root.")
        os.chmod(self.root, 0o755)
        self.home = os.path.join(self.root, "home", "u", ".qargi")
        os.makedirs(self.home)
        for d in (os.path.join(self.root, "home"), os.path.join(self.root, "home", "u"), self.home):
            os.chmod(d, 0o755)
        self.addCleanup(shutil.rmtree, self.root, True)

    def write_home(self, lines, mode=0o600):
        p = os.path.join(self.home, "owner_signers")
        data = ("\n".join(lines) + "\n").encode("ascii") if isinstance(lines, list) else lines
        with open(p, "wb") as f:
            f.write(data)
        os.chmod(p, mode)
        return p

    def write_system(self, lines, mode=0o644):
        d = os.path.join(self.root, "etc", "qargi")
        os.makedirs(d, exist_ok=True)
        os.chmod(os.path.join(self.root, "etc"), 0o755)
        os.chmod(d, 0o755)
        p = os.path.join(d, "owner_signers")
        with open(p, "wb") as f:
            f.write(("\n".join(lines) + "\n").encode("ascii"))
        os.chmod(p, mode)
        return p

    def signers(self, lines=None, automated=()):
        self.write_home(standard_lines() if lines is None else lines)
        return O.read_signers(automated=automated, root=self.root, home=self.home, root_uid=UID)

    def verify(self, name_or_armored, signers=None, message=MESSAGE, **kv):
        """O.verify of a vector (by name) or an armoured text, with the standard signers, principal, application and time."""
        v = V.get(name_or_armored)
        armored = v["armored"] if v else name_or_armored
        ns = kv.pop("namespace", v["namespace"] if v else O.NS_FILE)
        args = dict(signers=signers or self.signers(), principal=PRINCIPAL, namespace=ns, application=app_for(ns), now=NOW,
                    git_object=(ns == O.NS_GIT))
        args.update(kv)
        return O.verify(message, armored, **args)

    def refused(self, code, fn, *a, **kv):
        with self.assertRaises(O.OwnerSigError) as cm:
            fn(*a, **kv)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return str(cm.exception)


# ---- the fixed vectors --------------------------------------------------------------------------------------------

class Vectors(Base):
    def test_the_vector_file_is_complete(self):
        self.assertEqual(VEC["schema"], "qargi.owner-sig-vectors/1")
        self.assertEqual(sorted(k["type"] for k in KEYS.values()), sorted([O.ED, O.SK_ED, O.SK_ED, O.SK_EC, O.SK_EC]))
        accepted = {KEYS[v["key"]]["type"] for v in VEC["vectors"] if v["expect"] == "accept"}
        self.assertEqual(accepted, {O.ED, O.SK_ED, O.SK_EC})
        lens = [(v["r_len"], v["s_len"]) for v in VEC["vectors"] if "r_len" in v and v["expect"] == "accept"]
        for i in (0, 1):
            seen = {n[i] for n in lens}
            self.assertIn(33, seen)
            self.assertIn(32, seen)
            self.assertTrue(any(x <= 31 for x in seen), "a P-256 integer of 31 bytes or fewer")
        for v in VEC["vectors"]:
            self.assertNotIn("PRIVATE KEY", v["armored"])
        with open(os.path.join(HERE, "fixtures", "owner-sig", "vectors.json")) as f:
            self.assertNotIn("PRIVATE", f.read())

    @H.needs_owner_tools
    def test_every_vector_gives_its_recorded_outcome(self):
        s = self.signers()
        for name, v in sorted(V.items()):
            with self.subTest(name):
                if v["expect"] == "accept":
                    r = self.verify(name, signers=s)
                    self.assertEqual((r["namespace"], r["key_type"], r["flags"], r["counter"]),
                                     (v["namespace"], KEYS[v["key"]]["type"], v["flags"], v["counter"]))
                else:
                    self.refused(v["expect"], self.verify, name, signers=s)

    @H.needs_owner_tools
    def test_each_missing_flag_per_namespace(self):
        s = self.signers()
        for kind in ("ske", "skp"):
            for name in ("-owner-file-01", "-owner-file-04", "-owner-file-00", "-owner-git-01", "-grant-grant-04", "-grant-grant-00"):
                with self.subTest(kind + name):
                    msg = self.refused("sig-flags", self.verify, kind + name, signers=s)
                    self.assertIn("lack", msg)

    @H.needs_owner_tools
    def test_the_receipt(self):
        s = self.signers()
        d = tempfile.mkdtemp(dir=self.root)
        for name in ("ske-owner-file-05", "skp-grant-grant-01", "ed-owner-file"):
            v = V[name]
            k = KEYS[v["key"]]
            r = self.verify(name, signers=s)
            pub = os.path.join(d, name + ".pub")
            with open(pub, "w") as f:
                f.write(k["public"] + "\n")
            fp = subprocess.run([O.KEYGEN, "-l", "-E", "sha256", "-f", pub], capture_output=True, text=True, check=True).stdout.split()[1]
            self.assertEqual(r["key_fingerprint"], fp)
            self.assertEqual(r["schema"], "qargi.owner-sig-receipt/1")
            self.assertEqual(r["key_type"], k["type"])
            self.assertEqual(r["application"], k["application"])
            self.assertEqual(r["namespace"], v["namespace"])
            self.assertEqual(r["principal"], PRINCIPAL)
            self.assertEqual(r["signers_sha256"], hashlib.sha256(("\n".join(standard_lines()) + "\n").encode()).hexdigest())
            self.assertEqual(r["signers_path"], os.path.join(self.home, "owner_signers"))
            self.assertIs(r["unprotected"], True)
            self.assertEqual(r["verified_at"], "2026-12-12T12:00:00Z")
            self.assertEqual(r["message_sha256"], hashlib.sha256(MESSAGE).hexdigest())
            if k["type"] == O.ED:
                self.assertEqual((r["flags"], r["counter"], r["software_key"], r["note"]), (None, None, True, "software key: no touch or PIN"))
            else:
                self.assertEqual((r["flags"], r["software_key"]), (v["flags"], False))
                self.assertEqual(r["flags_required"], 0x05 if v["namespace"] != O.NS_GRANT else 0x01)

    @H.needs_owner_tools
    def test_flags_and_counter_are_authenticated(self):
        """Raising the flags of an authentic signature (or changing its counter) breaks it: ssh-keygen refuses it."""
        s = self.signers()
        for name in ("ske-owner-file-01", "skp-owner-file-01", "ske-grant-grant-00", "skp-grant-grant-04"):
            k, ns, res, h, sig = split(V[name]["armored"])
            alg, data, trailer = sig_parts(sig)
            with self.subTest(name):
                raised = sstr(alg) + sstr(data) + bytes([0x05]) + trailer[1:]
                self.refused("sig-invalid", self.verify, build(k, ns, res, h, raised), signers=s, namespace=V[name]["namespace"])
                counter = sstr(alg) + sstr(data) + trailer[:1] + (int.from_bytes(trailer[1:], "big") + 1).to_bytes(4, "big")
                self.refused("sig-invalid", self.verify, build(k, ns, res, h, counter), signers=s, namespace=V[name]["namespace"])

    @H.needs_owner_tools
    def test_another_message_is_refused(self):
        s = self.signers()
        for name in ("ske-owner-file-05", "skp-owner-file-05", "ed-owner-file"):
            with self.subTest(name):
                self.refused("sig-invalid", O.verify, MESSAGE + b"x", V[name]["armored"], signers=s, principal=PRINCIPAL,
                             namespace=O.NS_FILE, application=APP["owner"], now=NOW)

    @H.needs_owner_tools
    def test_a_rewrapped_armour_is_the_same_signature(self):
        text = armor(unarmor(V["skp-owner-file-05"]["armored"]), width=64)
        self.assertEqual(self.verify(text, namespace=O.NS_FILE)["flags"], 5)


# ---- the namespace policy and the line checks -----------------------------------------------------------------------

class Policy(Base):
    def test_the_table(self):
        self.assertEqual(O.POLICY[O.NS_GIT]["sk_flags"], 0x05)
        self.assertEqual(O.POLICY[O.NS_FILE]["sk_flags"], 0x05)
        self.assertEqual(O.POLICY[O.NS_GRANT]["sk_flags"], 0x01)
        self.assertNotIn(O.ED, O.POLICY[O.NS_GRANT]["types"])
        self.assertEqual(set(O.POLICY[O.NS_GIT]["types"]), {O.ED, O.SK_ED, O.SK_EC})
        self.assertEqual(set(O.POLICY), {"git", "qargi-release-file/1", "qargi-grant/1"})

    @H.needs_owner_tools
    def test_require_uv_only_raises(self):
        s = self.signers()
        self.refused("sig-flags", self.verify, "ske-grant-grant-01", signers=s, require_uv=True)
        self.refused("sig-flags", self.verify, "skp-grant-grant-01", signers=s, require_uv=True)
        self.assertEqual(self.verify("ske-grant-grant-05", signers=s, require_uv=True)["flags_required"], 0x05)
        self.refused("sig-flags", self.verify, "ske-owner-file-01", signers=s, require_uv=False)
        self.refused("sig-flags", self.verify, "ed-owner-file", signers=s, require_uv=True)
        self.refused("usage", self.verify, "ske-owner-file-05", signers=s, require_uv="no")
        self.refused("usage", self.verify, "ske-owner-file-05", signers=s, require_uv=0)

    @H.needs_owner_tools
    def test_git_is_reserved_for_the_object_verifiers(self):
        s = self.signers()
        self.refused("sig-reserved", self.verify, "ske-owner-git-05", signers=s, git_object=False)
        self.refused("sig-reserved", self.verify, "ed-owner-git", signers=s, git_object=1)
        self.assertEqual(self.verify("ske-owner-git-05", signers=s)["namespace"], "git")

    @H.needs_owner_tools
    def test_namespace_mismatch(self):
        s = self.signers()
        self.refused("sig-namespace", self.verify, "ske-owner-git-05", signers=s, namespace=O.NS_FILE)
        self.refused("sig-namespace", self.verify, "ske-owner-file-05", signers=s, namespace=O.NS_GRANT)
        self.refused("sig-namespace", self.verify, "ske-owner-file-05", signers=s, namespace="file")
        only_git = self.signers([line("ske-owner", ns="git")])
        msg = self.refused("sig-namespace", self.verify, "ske-owner-file-05", signers=only_git)
        self.assertIn("not listed", msg)

    @H.needs_owner_tools
    def test_principal_mismatch(self):
        s = self.signers()
        self.refused("sig-principal", self.verify, "ske-owner-file-05", signers=s, principal="other@test.invalid")
        other = self.signers([line(k, principal="other@test.invalid") for k in sorted(KEYS)])
        self.refused("sig-principal", self.verify, "ske-owner-file-05", signers=other)
        for bad in ("*", "owner*", "!owner@test.invalid", "a,b", "", None):
            self.refused("usage", self.verify, "ske-owner-file-05", signers=s, principal=bad)

    @H.needs_owner_tools
    def test_key_mismatch(self):
        s = self.signers([line("skp-owner"), line("ske-grant")])
        msg = self.refused("sig-key", self.verify, "ske-owner-file-05", signers=s)
        self.assertIn("currently unlisted", msg)
        under_other = self.signers([line("skp-owner"), line("ske-owner", principal="other@test.invalid")])
        self.refused("sig-key", self.verify, "ske-owner-file-05", signers=under_other)

    @H.needs_owner_tools
    def test_application_mismatch(self):
        s = self.signers()
        self.refused("sig-application", self.verify, "ske-owner-file-05", signers=s, application="ssh:qargi-other")
        self.refused("sig-application", self.verify, "skp-owner-file-05", signers=s, application=None)
        self.refused("sig-application", self.verify, "skp-grant-grant-01", signers=s, application=APP["owner"])
        self.assertTrue(self.verify("ed-owner-file", signers=s, application=None)["software_key"])

    @H.needs_owner_tools
    def test_valid_before_is_utc_and_ends_at_midnight(self):
        s = self.signers([line("ske-owner", extra=',valid-before="20261213"')])
        just_before = datetime.datetime(2026, 12, 12, 23, 59, 59, tzinfo=UTC)
        midnight = datetime.datetime(2026, 12, 13, 0, 0, 0, tzinfo=UTC)
        self.assertEqual(self.verify("ske-owner-file-05", signers=s, now=just_before)["valid_before"], "20261213")
        self.refused("sig-expired", self.verify, "ske-owner-file-05", signers=s, now=midnight)
        east = datetime.timezone(datetime.timedelta(hours=5))
        self.refused("sig-expired", self.verify, "ske-owner-file-05", signers=s, now=datetime.datetime(2026, 12, 13, 4, 0, 0, tzinfo=east) +
                     datetime.timedelta(hours=1))
        self.assertTrue(self.verify("ske-owner-file-05", signers=s, now=datetime.datetime(2026, 12, 13, 4, 59, 59, tzinfo=east)))
        self.refused("usage", self.verify, "ske-owner-file-05", signers=s, now=datetime.datetime(2026, 12, 12))
        # ssh-keygen reads the same snapshot at the same time as UTC too (TZ=UTC in its environment); a local reading would move the end by hours
        sig = O._rearmor(O.parse_signature(V["ske-owner-file-05"]["armored"]))
        rc, out = O._keygen_verify(O.KEYGEN, s, sig, MESSAGE, PRINCIPAL, O.NS_FILE, just_before)
        self.assertEqual(rc, 0, out)
        rc, out = O._keygen_verify(O.KEYGEN, s, sig, MESSAGE, PRINCIPAL, O.NS_FILE, midnight + datetime.timedelta(seconds=1))
        self.assertNotEqual(rc, 0, out)                     # OpenSSH ends the line one second after qargi does: the stricter reading holds

    @H.needs_owner_tools
    def test_an_expired_line_beside_a_live_one(self):
        s = self.signers([line("ske-owner", ns="qargi-release-file/1", extra=',valid-before="20200101"'),
                          line("skp-owner", ns="qargi-release-file/1")])
        self.refused("sig-expired", self.verify, "ske-owner-file-05", signers=s)
        self.assertTrue(self.verify("skp-owner-file-05", signers=s))

    @H.needs_owner_tools
    def test_the_default_time_is_now(self):
        s = self.signers()
        r = O.verify(MESSAGE, V["ed-owner-file"]["armored"], signers=s, principal=PRINCIPAL, namespace=O.NS_FILE)
        t = datetime.datetime.strptime(r["verified_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        self.assertLess(abs((datetime.datetime.now(UTC) - t).total_seconds()), 120)

    @H.needs_owner_tools
    def test_usage(self):
        s = self.signers()
        self.refused("usage", O.verify, MESSAGE, V["ed-owner-file"]["armored"], signers=s.data, principal=PRINCIPAL, namespace=O.NS_FILE)
        self.refused("usage", O.verify, "text", V["ed-owner-file"]["armored"], signers=s, principal=PRINCIPAL, namespace=O.NS_FILE)
        self.refused("usage", self.verify, "ed-owner-file", signers=s, keygen="ssh-keygen")
        self.refused("keygen-missing", self.verify, "ed-owner-file", signers=s, keygen=os.path.join(self.root, "no-such-keygen"))
        self.assertTrue(os.path.isabs(O.KEYGEN))


# ---- the wire parser ----------------------------------------------------------------------------------------------

POSITIVE = ("ske-owner-file-05", "skp-owner-file-05", "ed-owner-file", "skp-owner-file-05-r-short", "skp-owner-file-05-s-short")


class Wire(Base):
    def test_the_parse_of_each_type(self):
        e = O.parse_signature(V["ske-owner-file-05"]["armored"])
        self.assertEqual((e.alg, len(e.data), e.flags, e.counter, e.key.application, len(e.key.public)),
                         (O.SK_ED, 64, 5, V["ske-owner-file-05"]["counter"], APP["owner"], 32))
        p = O.parse_signature(V["skp-owner-file-05-r-short"]["armored"])
        self.assertEqual((p.alg, p.flags, len(p.key.public)), (O.SK_EC, 5, 65))
        self.assertLess(p.r, 1 << 248)
        s = O.parse_signature(V["ed-owner-file"]["armored"])
        self.assertEqual((s.alg, len(s.data), s.flags, s.counter, s.key.application), (O.ED, 64, None, None, None))
        self.assertEqual(s.hash_alg, "sha512")

    def test_every_truncation_is_refused(self):
        for name in POSITIVE:
            blob = unarmor(V[name]["armored"])
            for n in range(1, len(blob)):
                with self.subTest(name=name, n=n):
                    self.refused("sig-malformed", O.parse_signature, armor(blob[:n]))

    def test_trailing_bytes_at_every_level(self):
        for name in POSITIVE:
            k, ns, res, h, sig = split(V[name]["armored"])
            alg, data, trailer = sig_parts(sig)
            cases = {"blob": build(k, ns, res, h, sig, tail=b"\x00"),
                     "key": build(k + b"\x00", ns, res, h, sig),
                     "signature": build(k, ns, res, h, sig + b"\x00"),
                     "signature data": build(k, ns, res, h, sstr(alg) + sstr(data + b"\x00") + trailer)}
            if trailer:
                cases["counter of three bytes"] = build(k, ns, res, h, sig[:-1])
                cases["no counter"] = build(k, ns, res, h, sig[:-4])
                cases["no flags"] = build(k, ns, res, h, sig[:-5])
            else:
                cases["an sk trailer on a software signature"] = build(k, ns, res, h, sig + b"\x05\x00\x00\x00\x01")
            if alg == O.SK_EC.encode():
                r, s = mpints(data)
                cases["a third mpint"] = build(k, ns, res, h, sstr(alg) + sstr(sstr(r) + sstr(s) + sstr(b"\x01")) + trailer)
                cases["one mpint"] = build(k, ns, res, h, sstr(alg) + sstr(sstr(r)) + trailer)
            for label, text in cases.items():
                with self.subTest(name=name, case=label):
                    self.refused("sig-malformed", O.parse_signature, text)

    def test_the_outer_fields(self):
        a = V["ske-owner-file-05"]["armored"]
        k, ns, res, h, sig = split(a)
        for label, text in {"magic": build(k, ns, res, h, sig, magic=b"SSHSIH"),
                            "version 2": build(k, ns, res, h, sig, version=2),
                            "version 0": build(k, ns, res, h, sig, version=0),
                            "reserved": build(k, ns, b"x", h, sig),
                            "sha1": build(k, ns, res, b"sha1", sig),
                            "empty hash": build(k, ns, res, b"", sig),
                            "namespace pattern": build(k, b"qargi-*", res, h, sig),
                            "namespace not ascii": build(k, "né".encode(), res, h, sig),
                            "a huge length": armor(b"SSHSIG\x00\x00\x00\x01\xff\xff\xff\xff" + k),
                            "a key blob over its bound": build(k + b"\x00" * 2000, ns, res, h, sig),
                            "a signature over its bound": build(k, ns, res, h, sig + b"\x00" * 2000)}.items():
            with self.subTest(label):
                self.refused("sig-malformed", O.parse_signature, text)

    def test_ed25519_lengths(self):
        for name in ("ske-owner-file-05", "ed-owner-file"):
            k, ns, res, h, sig = split(V[name]["armored"])
            alg, data, trailer = sig_parts(sig)
            ktype, pub = strings(k)[:2]
            rest = k[8 + len(ktype) + len(pub):]
            with self.subTest(name):
                self.refused("sig-malformed", O.parse_signature, build(k, ns, res, h, sstr(alg) + sstr(data[:63]) + trailer))
                self.refused("sig-malformed", O.parse_signature, build(k, ns, res, h, sstr(alg) + sstr(data + b"\x00") + trailer))
                self.refused("sig-malformed", O.parse_signature, build(sstr(ktype) + sstr(pub[:31]) + rest, ns, res, h, sig))

    def test_ecdsa_integers(self):
        v = V["skp-owner-file-05-r33-s32"]
        k, ns, res, h, sig = split(v["armored"])
        alg, data, trailer = sig_parts(sig)
        r, s = mpints(data)
        self.assertEqual((len(r), r[0]), (33, 0))

        def with_rs(rb, sb):
            return build(k, ns, res, h, sstr(alg) + sstr(sstr(rb) + sstr(sb)) + trailer)
        n = O._N.to_bytes(32, "big")
        for label, text in {"negative r (the leading zero dropped)": with_rs(r[1:], s),
                            "r with a needless leading zero": with_rs(b"\x00" + s, s),
                            "r zero": with_rs(b"", s),
                            "r a lone zero byte": with_rs(b"\x00", s),
                            "r equal to the order": with_rs(b"\x00" + n, s),
                            "s over 33 bytes": with_rs(r, b"\x00" * 2 + s)}.items():
            with self.subTest(label):
                self.refused("sig-malformed", O.parse_signature, text)

    def test_p256_points(self):
        k, ns, res, h, sig = split(V["skp-owner-file-05"]["armored"])
        ktype, curve, point, app = strings(k)

        def with_key(c=curve, q=point):
            return build(sstr(ktype) + sstr(c) + sstr(q) + sstr(app), ns, res, h, sig)
        off = bytearray(point)
        off[-1] ^= 1
        for label, text in {"not on the curve": with_key(q=bytes(off)),
                            "compressed": with_key(q=bytes([2 + (point[-1] & 1)]) + point[1:33]),
                            "another curve": with_key(c=b"nistp384"),
                            "x beyond the field": with_key(q=b"\x04" + b"\xff" * 64)}.items():
            with self.subTest(label):
                self.refused("sig-malformed", O.parse_signature, text)

    def test_algorithm_and_key_type_must_agree(self):
        k, ns, res, h, sig = split(V["ske-owner-file-05"]["armored"])
        alg, data, trailer = sig_parts(sig)
        self.refused("sig-mismatch", O.parse_signature, build(k, ns, res, h, sstr(O.ED.encode()) + sstr(data)))
        self.refused("sig-mismatch", O.parse_signature, build(k, ns, res, h, sstr(O.SK_EC.encode()) + sstr(data) + trailer))
        ek, ens, eres, eh, esig = split(V["ed-owner-file"]["armored"])
        _, edata, _ = sig_parts(esig)
        self.refused("sig-mismatch", O.parse_signature, build(ek, ens, eres, eh, sstr(O.SK_ED.encode()) + sstr(edata) + b"\x05\x00\x00\x00\x01"))

    def test_certificates_webauthn_and_unknown_kinds(self):
        k, ns, res, h, sig = split(V["skp-owner-file-05"]["armored"])
        alg, data, trailer = sig_parts(sig)
        webauthn = sstr(O.WEBAUTHN.encode()) + sstr(data) + trailer + sstr(b"https://example.invalid") + sstr(b"{}") + sstr(b"")
        msg = self.refused("sig-kind", O.parse_signature, build(k, ns, res, h, webauthn))
        self.assertIn("WebAuthn", msg)
        for ktype in (b"sk-ssh-ed25519-cert-v01@openssh.com", b"sk-ecdsa-sha2-nistp256-cert-v01@openssh.com", b"ssh-ed25519-cert-v01@openssh.com"):
            with self.subTest(ktype):
                cert = sstr(ktype) + sstr(b"\x00" * 32) + k[4 + len(strings(k)[0]):]
                self.assertIn("certificate", self.refused("sig-kind", O.parse_signature, build(cert, ns, res, h, sig)))
        self.assertIn("certificate", self.refused("sig-kind", O.parse_signature,
                                                  build(k, ns, res, h, sstr(b"sk-ecdsa-sha2-nistp256-cert-v01@openssh.com") + sstr(data) + trailer)))
        for ktype in (b"ssh-rsa", b"ecdsa-sha2-nistp256", b"ssh-dss", b"sk-ssh-ed448@openssh.com"):
            with self.subTest(ktype):
                self.refused("sig-kind", O.parse_signature, build(sstr(ktype) + sstr(b"\x00" * 32), ns, res, h, sig))
        self.refused("sig-kind", O.parse_signature, build(k, ns, res, h, sstr(b"rsa-sha2-512") + sstr(data) + trailer))
        self.refused("sig-malformed", O.parse_signature, build(sstr(b"") + sstr(b"\x00" * 32), ns, res, h, sig))

    def test_the_armour(self):
        a = V["ske-owner-file-05"]["armored"]
        blob = unarmor(a)
        lines = a.strip().split("\n")
        body = "\n".join(lines[1:-1])
        for label, text in {"another armour type": armor(blob, kind="PGP SIGNATURE"),
                            "a signed message armour": a.replace("SSH SIGNATURE", "SSH SIGNED MESSAGE"),
                            "no END": "\n".join(lines[:-1]) + "\n",
                            "no BEGIN": "\n".join(lines[1:]) + "\n",
                            "a header line": lines[0] + "\nVersion: 1\n" + body + "\n" + lines[-1] + "\n",
                            "an empty line": lines[0] + "\n\n" + body + "\n" + lines[-1] + "\n",
                            "CRLF": a.replace("\n", "\r\n"),
                            "text before": "x\n" + a,
                            "not ASCII": a.replace(lines[1], lines[1][:-1] + "é"),
                            "not base64": a.replace(lines[1], lines[1][:-1] + "*"),
                            "a padding character inside": a.replace(lines[1], lines[1][:-1] + "="),
                            "over its bound": lines[0] + "\n" + (lines[1] + "\n") * 300 + lines[-1] + "\n",
                            "not text": 42,
                            "bytes not ASCII": a.encode("ascii") + b"\xff"}.items():
            with self.subTest(label):
                self.refused("sig-armor", O.parse_signature, text)
        self.assertEqual(O.parse_signature(a.encode("ascii")).flags, 5)
        self.assertEqual(O.parse_signature(a.rstrip("\n")).flags, 5)

    def test_non_canonical_base64_padding(self):
        """Base64 whose unused bits are not zero decodes to the same bytes; the canonical spelling is required."""
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        padded = [n for n in POSITIVE if base64.b64encode(unarmor(V[n]["armored"])).endswith(b"=")]
        self.assertTrue(padded)
        for name in padded:
            t = base64.b64encode(unarmor(V[name]["armored"])).decode("ascii")
            i = len(t.rstrip("=")) - 1
            bad = t[:i] + alphabet[alphabet.index(t[i]) ^ 1] + t[i + 1:]
            self.assertEqual(base64.b64decode(bad), base64.b64decode(t))
            text = "-----BEGIN SSH SIGNATURE-----\n" + "\n".join(bad[j:j + 70] for j in range(0, len(bad), 70)) + "\n-----END SSH SIGNATURE-----\n"
            with self.subTest(name):
                self.refused("sig-armor", O.parse_signature, text)

    def test_the_canonical_armour_of_a_signature_file(self):
        """canonical_armor(): what a signature file may carry from another machine (CR line ends, blank lines around the armour, another
        line width) is armoured again as ssh-keygen writes it; anything else is refused as parse_signature() refuses it."""
        for name in ("ske-owner-file-05", "skp-owner-file-05-r-short", "ed-owner-file"):
            a = V[name]["armored"]
            want = a.encode("ascii")
            lines = a.strip().split("\n")
            for label, text in {"as written": a, "bytes": want, "CRLF": a.replace("\n", "\r\n"),
                                "CRLF, no last line end": a.replace("\n", "\r\n")[:-2], "no last line end": a.rstrip("\n"),
                                "blank lines around": "\n \t\r\n\r\n" + a.replace("\n", "\r\n") + "\r\n\t\n\n",
                                "a CR before the end": a.rstrip("\n") + "\r", "another width": armor(unarmor(a), width=64),
                                "mixed line ends": a.replace("\n", "\r\n", 2)}.items():
                with self.subTest(name=name, label=label):
                    self.assertEqual(O.canonical_armor(text), want)
                    self.assertEqual(O.parse_signature(O.canonical_armor(text)).blob, unarmor(a))
            body = "\n".join(lines[1:-1])
            for label, text in {"two armours": a + a, "two armours apart": a + "\r\n\r\n" + a.replace("\n", "\r\n"),
                                "a blank line inside": lines[0] + "\n\r\n" + body + "\n" + lines[-1] + "\n",
                                "a CR inside a line": a.replace(lines[1], lines[1][:10] + "\r" + lines[1][10:]),
                                "a bare CR line end": a.replace("\n", "\r"),
                                "text after": a + "trailer\n", "text before": "x\r\n" + a,
                                "a byte order mark": b"\xef\xbb\xbf" + want, "not ASCII": a + "é\n",
                                "over its bound in bytes": want + b"\n" * (O.MAX_ARMOR + 1 - len(want)),
                                "over its bound in text": a + " " * (O.MAX_ARMOR + 1 - len(a)),
                                "only blank lines": "\r\n \r\n", "empty": b"", "not text": 42}.items():
                with self.subTest(name=name, label=label):
                    self.refused("sig-armor", O.canonical_armor, text)
            # the bound is on what came, before anything is removed: exactly MAX_ARMOR bytes is taken in
            self.assertEqual(O.canonical_armor(want + b"\r\n" * ((O.MAX_ARMOR - len(want)) // 2)), want)
        msg = self.refused("sig-armor", O.canonical_armor, V["ed-owner-file"]["armored"] * 2)
        self.assertIn("2 armours", msg)
        # the wire contract still holds after the armour is normalised
        self.refused("sig-malformed", O.canonical_armor, build(b"x", b"git", b"", b"sha512", b"y"))
        self.refused("sig-kind", O.canonical_armor, with_parts(V["ske-owner-file-05"]["armored"], key=sstr(b"ssh-rsa") + sstr(b"x")))


# ---- the grammar of the signers file ---------------------------------------------------------------------------------

class Grammar(Base):
    def bad(self, text, needle=None):
        msg = self.refused("signers-grammar", O.parse_signers, text.encode("utf-8") if isinstance(text, str) else text)
        if needle:
            self.assertIn(needle, msg)
        return msg

    def test_the_accepted_form(self):
        text = "\n".join(["# owner keys", "", "\t", line("ske-owner"), line("skp-owner", extra=',valid-before="20991231"'),
                          '%s\tnamespaces="qargi-release-file/1"\t%s  a comment with spaces' % (PRINCIPAL, KEYS["ed-owner"]["public"]),
                          line("ske-grant", ns="qargi-grant/1", principal="second.owner+key@test.invalid")]) + "\n"
        es = O.parse_signers(text.encode("ascii"))
        self.assertEqual([e.lineno for e in es], [4, 5, 6, 7])
        self.assertEqual(es[1].valid_before, datetime.datetime(2099, 12, 31, tzinfo=UTC))
        self.assertEqual(es[2].comment, "a comment with spaces")
        self.assertEqual(es[3].namespaces, ("qargi-grant/1",))
        self.assertEqual(O.parse_signers(('namespaces="git"'.join(["%s " % PRINCIPAL, " %s" % KEYS["ske-owner"]["public"]])).encode()
                                         )[0].comment, "")
        self.assertEqual(O.parse_signers(('%s valid-before="20991231",namespaces="git" %s' % (PRINCIPAL, KEYS["ske-owner"]["public"])
                                          ).encode())[0].valid_before_text, "20991231")

    def test_space_separated_options_are_refused(self):
        self.bad('%s namespaces="git" valid-before="20991231" %s' % (PRINCIPAL, KEYS["ske-owner"]["public"]), "comma-separated")
        self.bad('%s namespaces="git" cert-authority %s' % (PRINCIPAL, KEYS["ske-owner"]["public"]), "comma-separated")
        self.bad('%s namespaces="git", valid-before="20991231" %s' % (PRINCIPAL, KEYS["ske-owner"]["public"]))

    @H.needs_owner_tools
    def test_openssh_agrees_with_the_comma_form(self):
        """The comma-separated line verifies through ssh-keygen; the same options separated by a space do not (OpenSSH refuses them too)."""
        good = line("ske-owner", ns="qargi-release-file/1", extra=',valid-before="20991231"')
        s = self.signers([good])
        self.assertTrue(self.verify("ske-owner-file-05", signers=s))
        spaced = good.replace(',valid-before', ' valid-before')
        snap = O.Signers("x", True, (spaced + "\n").encode(), [])
        sig = O._rearmor(O.parse_signature(V["ske-owner-file-05"]["armored"]))
        rc, out = O._keygen_verify(O.KEYGEN, snap, sig, MESSAGE, PRINCIPAL, O.NS_FILE, NOW)
        self.assertNotEqual(rc, 0, out)

    def test_literal_principals_and_namespaces(self):
        pub = KEYS["ske-owner"]["public"]
        for p in ("*", "owner*", "own?r@test.invalid", "!owner@test.invalid", "owner@test.invalid,other@test.invalid", "-owner", "oé"):
            with self.subTest(principal=p):
                self.bad('%s namespaces="git" %s' % (p, pub))
        for ns in ("*", "qargi-*", "!git", "gi?", "Git", "git,git", "", "file", "qargi-release-file/2", "git,", ",git", "a b"):
            with self.subTest(namespaces=ns):
                self.bad('%s namespaces="%s" %s' % (PRINCIPAL, ns, pub))

    def test_refused_options(self):
        pub = KEYS["ske-owner"]["public"]
        for opts in ('cert-authority', 'cert-authority,namespaces="git"', 'namespaces="git",cert-authority',
                     'namespaces="git",valid-after="20200101"', 'namespaces="git",verify-required', 'namespaces="git",no-touch-required',
                     'namespaces="git",foo="x"', 'Namespaces="git"', 'namespaces=git', 'namespaces', 'namespaces="git",namespaces="git"',
                     'namespaces="git",valid-before="20991231",valid-before="20991231"', 'valid-before="20991231"', 'namespaces="git",,',
                     'namespaces="git"x', 'namespaces="g\\"it"'):
            with self.subTest(opts):
                self.bad("%s %s %s" % (PRINCIPAL, opts, pub))
        self.assertIn("cert-authority", self.bad("%s cert-authority %s" % (PRINCIPAL, pub)))
        self.bad("%s %s" % (PRINCIPAL, pub), "no options")

    def test_dates(self):
        pub = KEYS["ske-owner"]["public"]
        for d in ("20270230", "20271301", "20270000", "2027010", "202701011", "2027-01-01", "19691231", "abcdefgh", "202701011200"):
            with self.subTest(d):
                self.bad('%s namespaces="git",valid-before="%s" %s' % (PRINCIPAL, d, pub))
        self.assertEqual(O.parse_signers(('%s namespaces="git",valid-before="20280229" %s' % (PRINCIPAL, pub)).encode())[0].valid_before,
                         datetime.datetime(2028, 2, 29, tzinfo=UTC))

    def test_key_types_and_blobs(self):
        ske = KEYS["ske-owner"]["public"].split()[1]
        ed = KEYS["ed-owner"]["public"].split()[1]
        for t, b, needle in (("sk-ssh-ed25519-cert-v01@openssh.com", ske, "certificate"), (O.WEBAUTHN, ske, "WebAuthn"),
                             ("ssh-rsa", ske, "not an owner key type"), ("ecdsa-sha2-nistp256", ske, None),
                             (O.SK_EC, ske, "the key blob is"), (O.SK_ED, ed, "the key blob is"),
                             (O.SK_ED, ske[:-4], None), (O.SK_ED, ske + "AAAA", None), (O.SK_ED, "!!!!", "base64")):
            with self.subTest(type=t, blob=b[:12]):
                self.bad('%s namespaces="git" %s %s' % (PRINCIPAL, t, b), needle)

    def test_a_software_key_is_never_listed_for_grants(self):
        self.bad(line("ed-owner", ns="qargi-grant/1"), "never signs a grant")
        self.bad(line("ed-owner", ns="git,qargi-grant/1"), "never signs a grant")

    def test_a_key_is_listed_once(self):
        self.bad("\n".join([line("ske-owner", ns="git"), line("ske-owner", ns="qargi-release-file/1")]), "listed again")
        self.bad("\n".join([line("ske-owner"), line("ske-owner", principal="other@test.invalid")]), "listed again")

    def test_the_bytes_of_the_file(self):
        self.bad(line("ske-owner").encode() + b" \xc3\xa9\n", "not ASCII")
        self.bad(line("ske-owner") + "\r\n", "control character")
        self.bad(line("ske-owner") + "\x00\n", "control character")
        self.bad(line("ske-owner") + "\x0b\n", "control character")
        self.bad("# nothing\n\n", "no owner key")
        self.bad("", "no owner key")
        self.bad("x" * 5000 + "\n", "longer than")
        self.bad(b"#" * (O.MAX_SIGNERS + 1), "over")
        self.bad("%s namespaces=\"git\" %s" % (PRINCIPAL, O.SK_ED), "not PRINCIPAL")
        self.refused("usage", O.parse_signers, "text")


# ---- where the file is and how it is read ----------------------------------------------------------------------------

class Location(Base):
    def read(self, **kv):
        args = dict(automated=(), root=self.root, home=self.home, root_uid=UID)
        args.update(kv)
        return O.read_signers(**args)

    def test_the_home_file_is_unprotected(self):
        p = self.write_home(standard_lines())
        s = self.read()
        self.assertEqual((s.path, s.unprotected, len(s.entries)), (p, True, len(KEYS)))
        with open(p, "rb") as f:
            self.assertEqual(s.sha256, hashlib.sha256(f.read()).hexdigest())

    def test_the_system_file_wins_when_it_exists(self):
        self.write_home([line("ske-owner")])
        p = self.write_system(standard_lines())
        s = self.read()
        self.assertEqual((s.path, s.unprotected, len(s.entries)), (p, False, len(KEYS)))
        os.unlink(p)
        self.assertEqual((self.read().path, self.read().unprotected), (os.path.join(self.home, "owner_signers"), True))

    def test_an_unsafe_system_file_is_refused_and_not_replaced_by_the_home_file(self):
        self.write_home(standard_lines())
        p = self.write_system(standard_lines())
        msg = self.refused("signers-unsafe", self.read, root_uid=UID + 1)
        self.assertIn("owned by uid %d" % UID, msg)
        os.chmod(p, 0o664)
        self.assertIn("writable by group or others", self.refused("signers-unsafe", self.read))
        os.chmod(p, 0o646)
        self.refused("signers-unsafe", self.read)
        os.chmod(p, 0o644)
        os.chmod(os.path.dirname(p), 0o775)
        self.assertIn(os.path.dirname(p), self.refused("signers-unsafe", self.read))
        os.chmod(os.path.dirname(p), 0o755)
        os.chmod(self.root, 0o757)
        self.refused("signers-unsafe", self.read)
        os.chmod(self.root, 0o755)
        self.assertEqual(self.read().unprotected, False)

    def test_the_home_walk_requires_root_or_this_user(self):
        self.write_home(standard_lines())
        self.assertTrue(self.read(root_uid=UID + 1).unprotected)            # the home tree is this user's: accepted
        os.chmod(self.home, 0o775)
        self.assertIn(self.home, self.refused("signers-unsafe", self.read))
        os.chmod(self.home, 0o755)
        os.chmod(os.path.join(self.home, "owner_signers"), 0o620)
        self.refused("signers-unsafe", self.read)

    def test_links_are_refused(self):
        real = self.write_home(standard_lines())
        other = os.path.join(self.root, "elsewhere")
        os.rename(real, other)
        os.symlink(other, real)
        self.assertIn("a link", self.refused("signers-unsafe", self.read))
        os.unlink(real)
        os.rename(other, real)
        os.link(real, other)
        self.assertIn("2 links", self.refused("signers-unsafe", self.read))
        os.unlink(other)
        # a directory of the path that is a link
        moved = os.path.join(self.root, "home", "u", "real-qargi")
        os.rename(self.home, moved)
        os.symlink(moved, self.home)
        self.assertIn("a link or not a directory", self.refused("signers-unsafe", self.read))
        os.unlink(self.home)
        os.rename(moved, self.home)
        # the system directory as a link: it exists, so it is refused, not passed over
        os.makedirs(os.path.join(self.root, "etc"))
        target = os.path.join(self.root, "fake-etc-qargi")
        os.makedirs(target)
        with open(os.path.join(target, "owner_signers"), "w") as f:
            f.write("\n".join(standard_lines()) + "\n")
        os.symlink(target, os.path.join(self.root, "etc", "qargi"))
        self.refused("signers-unsafe", self.read)

    def test_other_file_types_are_refused(self):
        p = os.path.join(self.home, "owner_signers")
        os.mkfifo(p, 0o600)
        self.assertIn("not a regular file", self.refused("signers-unsafe", self.read))
        os.unlink(p)
        os.mkdir(p, 0o700)
        self.refused("signers-unsafe", self.read)
        os.rmdir(p)
        sysdir = os.path.join(self.root, "etc", "qargi")
        os.makedirs(os.path.dirname(sysdir))
        with open(sysdir, "w") as f:
            f.write("a file where a directory belongs\n")
        os.chmod(sysdir, 0o644)
        self.write_home(standard_lines())
        self.assertTrue(self.read().unprotected)                           # /etc/qargi/owner_signers does not exist below a file

    def test_missing(self):
        msg = self.refused("signers-missing", self.read)
        self.assertIn(os.path.join(self.root, "etc", "qargi", "owner_signers"), msg)
        self.assertIn(os.path.join(self.home, "owner_signers"), msg)
        os.makedirs(os.path.join(self.root, "etc", "qargi"))
        self.refused("signers-missing", self.read)

    def test_the_root_and_home_are_arguments(self):
        self.write_home(standard_lines())
        self.refused("usage", self.read, home=os.path.join(os.path.dirname(self.root), "elsewhere"))
        self.refused("usage", self.read, home=self.root)
        self.refused("usage", self.read, root="relative")
        self.refused("usage", self.read, root=self.root + "/")
        with self.assertRaises(TypeError):
            O.read_signers(root=self.root, home=self.home, root_uid=UID)       # the automated keys are never left out by accident
        with open(O.__file__) as f:
            src = f.read()
        self.assertNotIn("os.environ", src)                                     # no variable relocates or changes anything
        self.assertNotIn("getenv", src)

    def test_an_oversize_file(self):
        self.write_home(b"#" * (O.MAX_SIGNERS + 10))
        self.assertIn("over", self.refused("signers-grammar", self.read))

    @H.needs_owner_tools
    def test_one_snapshot(self):
        """What was read is what is verified: changing the file afterwards changes nothing for that snapshot."""
        p = self.write_home(standard_lines())
        s = self.read()
        digest = s.sha256
        with open(p, "w") as f:
            f.write(line("skp-grant", ns="qargi-grant/1") + "\n")
        r = self.verify("ske-owner-file-05", signers=s)
        self.assertEqual(r["signers_sha256"], digest)
        os.unlink(p)
        self.assertTrue(self.verify("ed-owner-file", signers=s))

    def test_a_bad_line_refuses_the_whole_file(self):
        self.write_home(standard_lines() + ["owner* namespaces=\"git\" " + KEYS["ske-owner"]["public"]])
        self.assertIn("line %d" % (len(KEYS) + 1), self.refused("signers-grammar", self.read))


# ---- owner keys and automated keys --------------------------------------------------------------------------------

class Distinct(Base):
    def test_an_automated_key_refuses_the_file(self):
        ed = KEYS["ed-owner"]["public"]
        blob = base64.b64decode(ed.split()[1])
        self.write_home(standard_lines())
        for automated in ([blob], [ed + " marshal"], ['lead-1 namespaces="qargi-marshal" ' + ed],
                          [("render pin", O.fingerprint(blob))], [("a grantee", ed)]):
            with self.subTest(automated=str(automated)[:40]):
                msg = self.refused("signers-not-distinct", O.read_signers, automated=automated, root=self.root, home=self.home, root_uid=UID)
                self.assertIn(O.fingerprint(blob), msg)
        unrelated = sstr(b"ssh-ed25519") + sstr(b"\x01" * 32)
        self.assertTrue(O.read_signers(automated=[unrelated, b"\x00" * 10, "not a key", "SHA256:abc"], root=self.root, home=self.home,
                                       root_uid=UID).entries)

    def test_the_same_ed25519_key_under_another_type(self):
        """An sk-ed25519 owner key whose 32-byte public key is an automated ssh-ed25519 key is the same key."""
        sk_blob = base64.b64decode(KEYS["ske-owner"]["public"].split()[1])
        pub = strings(sk_blob)[1]
        as_software = sstr(b"ssh-ed25519") + sstr(pub)
        self.write_home(standard_lines())
        self.refused("signers-not-distinct", O.read_signers, automated=[("marshal", as_software)], root=self.root, home=self.home,
                     root_uid=UID)

    def test_automated_keys_finds_the_known_places(self):
        conf, state, repo = (os.path.join(self.root, n) for n in ("conf", "state", "repo"))
        cdir, mdir, gdir = os.path.join(conf, "credentials"), os.path.join(state, "marshal"), os.path.join(repo, ".check-record")
        for d in (cdir, mdir, gdir):
            os.makedirs(d)
        ed = KEYS["ed-owner"]["public"]
        sources = {os.path.join(cdir, "marshal_ed25519.pub"): ed + " marshal\n",
                   os.path.join(mdir, "proj.signers"): 'lead-1 namespaces="qargi-marshal" %s\n' % ed,
                   os.path.join(mdir, "proj.suite-signers"): 'hostb namespaces="qargi-suite-run/1" %s\n' % ed,
                   os.path.join(gdir, "allowed_signers"): 'gate namespaces="check-record/1" %s\n' % ed}
        self.write_home(standard_lines())
        for path, text in sources.items():
            with self.subTest(path):
                with open(path, "w") as f:
                    f.write(text)
                found = O.automated_keys(conf=conf, state=state, repo=repo)
                self.assertEqual([s for s, _ in found], [path])
                msg = self.refused("signers-not-distinct", O.read_signers, automated=found, root=self.root, home=self.home, root_uid=UID)
                self.assertIn(path, msg)
                os.unlink(path)
        self.assertEqual(O.automated_keys(conf=conf, state=state, repo=repo, extra=[("x", "SHA256:abc")]), [("x", "SHA256:abc")])
        self.assertEqual(O.automated_keys(conf=os.path.join(self.root, "none"), state=os.path.join(self.root, "none")), [])


# ---- the key tool ---------------------------------------------------------------------------------------------------

class Keygen(Base):
    def test_minimal_environment_and_arguments(self):
        d = tempfile.mkdtemp(dir=self.root)
        record = os.path.join(d, "record")
        fake = os.path.join(d, "fake-keygen")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\n{ env | sort; echo '--'; printf '%%s\\n' \"$@\"; echo '--'; "
                    "cat \"$4\"; echo '--'; cat; } > '%s'\necho no; exit 1\n" % record)
        os.chmod(fake, 0o755)
        s = self.signers()
        os.environ["SSH_AUTH_SOCK"] = "/nonexistent/agent"
        os.environ["SSH_SK_PROVIDER"] = "/nonexistent/provider.so"
        self.addCleanup(os.environ.pop, "SSH_AUTH_SOCK", None)
        self.addCleanup(os.environ.pop, "SSH_SK_PROVIDER", None)
        self.refused("sig-invalid", self.verify, "ske-owner-file-05", signers=s, keygen=fake)
        with open(record) as f:
            env, args, snap, msg = f.read().split("--\n")
        names = sorted(l.split("=", 1)[0] for l in env.splitlines() if "=" in l)
        self.assertEqual([n for n in names if n not in ("PWD", "SHLVL", "_", "OLDPWD")], ["HOME", "LANG", "LC_ALL", "PATH", "TZ"])
        self.assertIn("TZ=UTC", env)
        self.assertIn("PATH=/usr/bin:/bin", env)
        a = args.splitlines()
        self.assertEqual(a[:2], ["-Y", "verify"])
        self.assertEqual(a[a.index("-I") + 1], PRINCIPAL)
        self.assertEqual(a[a.index("-n") + 1], O.NS_FILE)
        self.assertEqual(a[a.index("-O") + 1], "verify-time=20261212120000")
        self.assertEqual(snap.encode(), s.data)
        self.assertEqual(msg.encode(), MESSAGE)

    def yes_keygen(self, fp):
        """A stand-in key tool that says Good for any signature and names the key FP as the one it verified with."""
        d = tempfile.mkdtemp(dir=self.root)
        fake = os.path.join(d, "yes-keygen")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\ncat >/dev/null; echo "Good \\"$8\\" signature for $6 with ED25519-SK key %s"; exit 0\n' % fp)
        os.chmod(fake, 0o755)
        return fake

    def test_a_tool_that_says_good_does_not_lift_the_flags(self):
        fake = self.yes_keygen(O.fingerprint(base64.b64decode(KEYS["ske-owner"]["public"].split()[1])))
        s = self.signers()
        self.refused("sig-flags", self.verify, "ske-owner-file-01", signers=s, keygen=fake)
        self.assertTrue(self.verify("ske-owner-file-05", signers=s, keygen=fake))

    def test_a_good_line_that_names_another_key_than_the_signature_carries_is_refused(self):
        # the tool names another listed key of the same principal (skp-owner) for a signature by ske-owner: the receipt would name a key that did not sign
        other = O.fingerprint(base64.b64decode(KEYS["skp-owner"]["public"].split()[1]))
        own = O.fingerprint(base64.b64decode(KEYS["ske-owner"]["public"].split()[1]))
        self.assertNotEqual(other, own)
        s = self.signers()
        msg = self.refused("sig-tool-key", self.verify, "ske-owner-file-05", signers=s, keygen=self.yes_keygen(other))
        self.assertIn(other, msg)
        self.assertIn(own, msg)
        for named in ("", "SHA256:x", own + " trailing"):
            with self.subTest(named=named):
                self.refused("sig-tool-key", self.verify, "ske-owner-file-05", signers=s, keygen=self.yes_keygen(named))
        self.assertTrue(self.verify("ske-owner-file-05", signers=s, keygen=self.yes_keygen(own)))

    def test_a_good_line_for_another_principal_or_namespace_is_not_good(self):
        d = tempfile.mkdtemp(dir=self.root)
        fake = os.path.join(d, "odd-keygen")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\ncat >/dev/null; echo "Good \\"git\\" signature for someone with ED25519-SK key SHA256:x"; exit 0\n')
        os.chmod(fake, 0o755)
        self.refused("sig-invalid", self.verify, "ske-owner-file-05", keygen=fake)


class Catalogue(unittest.TestCase):
    """The codes of OwnerSigError are refusals of the catalogue: docs/reference/refusals.md lists them, and docs/reference/owner-signers.md points there.
    lib/release_sign.py raises OwnerSigError too, for the requests and the owner answer owner.signing (the first argument of each call): those codes
    are of the same class, printed the same way."""
    CODE = re.compile(r"(?:sig|sign|signers|object|keygen|git)(?:-[a-z]+)+|owner-key(?:-unprotected)?")

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(LIB, "owner_sig.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        doc = ast.get_docstring(tree)
        cls.listed = set(doc.split("Refusal codes (OwnerSigError.code):")[1].split())
        # every string constant of the module that has the shape of one of its codes (a code is passed to OwnerSigError, _object_error, _root_owned and _system_tool)
        cls.raised = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and cls.CODE.fullmatch(n.value)}
        with open(os.path.join(LIB, "release_sign.py"), encoding="utf-8") as f:
            calls = [n for n in ast.walk(ast.parse(f.read())) if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "OwnerSigError"]
        cls.elsewhere = {c.args[0].value for c in calls if c.args and isinstance(c.args[0], ast.Constant)}
        cls.elsewhere_calls = len(calls)
        with open(os.path.join(LIB, "refusals.json"), encoding="utf-8") as f:
            cls.catalogue = json.load(f)["codes"]

    def test_the_module_header_lists_every_code_the_module_raises(self):
        # usage is a caller's mistake in the call (a code of one word, not a refusal of the catalogue)
        self.assertEqual(sorted(self.raised), sorted(self.listed - {"usage"}))

    def test_every_code_the_module_raises_is_a_live_code_of_the_catalogue_that_lists_where_it_prints(self):
        missing = sorted(c for c in self.raised if c not in self.catalogue)
        self.assertEqual(missing, [], "add each to lib/refusals.json (class owner-signature) and regenerate docs/reference/refusals.md")
        for code in sorted(self.raised):
            with self.subTest(code=code):
                e = self.catalogue[code]
                self.assertEqual(e["status"], "live")
                self.assertTrue(e["sites"] and all(s["verbs"] for s in e["sites"]), "a code that no refuse call raises lists the verbs that print it")
                # sign-context exits 2 in a class of its own (a member run, a nested call or a coordinator session cannot sign; the signing
                # verb refuses it, not a member's guard, so it is not of class guard); every other one exits 1
                self.assertEqual((e["class"], e["exit"]), ("owner-context", 2) if code == "sign-context" else ("owner-signature", 1))

    def test_the_codes_of_release_sign_are_of_the_class_and_list_where_they_print(self):
        self.assertTrue(self.elsewhere)
        self.assertEqual(sorted(c for c in self.elsewhere if not self.CODE.fullmatch(c)), [], "a code of release_sign.py has the shape of one")
        self.assertGreaterEqual(self.elsewhere_calls, len(self.elsewhere))
        for code in sorted(self.elsewhere):
            with self.subTest(code=code):
                e = self.catalogue.get(code)
                self.assertIsNotNone(e, "add it to lib/refusals.json (class owner-signature) and regenerate docs/reference/refusals.md")
                self.assertEqual((e["class"], e["exit"], e["status"]), ("owner-signature", 1, "live"))
                self.assertTrue(e.get("sites") and any("[%s]" % code in s["text"] for s in e["sites"]), "it lists where it prints")

    def test_the_class_holds_the_codes_of_the_module_and_no_other(self):
        self.assertEqual(sorted(c for c, e in self.catalogue.items() if e["class"] == "owner-signature"),
                         sorted((self.raised | self.elsewhere) - {"sign-context"}))
        self.assertEqual(sorted(c for c, e in self.catalogue.items() if e["class"] == "owner-context"), ["prefs-terminal", "sign-context"])   # prefs-terminal: qargi prefs


if __name__ == "__main__":
    unittest.main()
