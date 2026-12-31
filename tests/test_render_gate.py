#!/usr/bin/env python3
"""lib/render_codec.py and lib/render_gate.py: the gate side of the render broker protocol against the shared vectors of draft revision 18
(tests/fixtures/render-broker: the common vectors and the qargi vectors q01-q15, pinned by their manifest lines), and the gate's own state.

  the vendored set        its files are exactly the manifest's lines, and the README names the revision and the manifest digest
  common vectors          canonical JSON (accepted bytes, every refusal, the three digest preimages), the keys, every signature case in both
                          directions (our signatures reproduce the vectors byte for byte, our verifiers give each case's answer), the
                          eight ordered owner checks, and the pack hash cases against lib/packs_manifest.py; where ssh-keygen is installed,
                          `ssh-keygen -Y verify` agrees with the SSHSIG verifier on every owner signature case, and `ssh-keygen -Y sign`
                          makes what the verifier accepts
  qargi vectors           q01-q15 give their exact verdict, code, stop sequence and head (q13: each of its malformed receipts; q09: the
                          gate rule with an unreachable broker); the history is read through a fake broker
  bounds and points       a frame over its byte or value bound is refused before it is decoded; Ed25519 refuses small-order keys and R
                          points and encodings that are not canonical, and the gate a small-order pinned broker key
  the verifier            the codes of section 12 in their order for each receipt (a live receipt's steps 1 to 3 before any history
                          read), the journal compared for held receipts read again, pinned sequences, whole history pages, the receipt
                          schema of section 4.7
  the gate's state        the state path walked from / without links (a link only root made excepted) through directories no one else
                          may write, each new directory fsynced in its parent; the key file (made 0600 on first use; a link, a second
                          name, a non-regular file, a file open to others refused), the intent journal (fsynced and committed before the
                          launch is sent; a failed fsync leaves no line and stops the gate; torn, damaged, reordered, truncated, missing or
                          conflicting lines and damaged launch signatures fail closed), the held chain (atomic, every signature checked
                          on reading, compared with the journal; a missing or older copy is refused or caught up)
  round trip              envelope, launch, a fake broker's receipt, verified before it is returned; output bytes released only when they
                          match; a withheld receipt caught up from the history; a gap that cannot be caught up now kept and refusing
                          sends; a failure that sends its stop and raises OwnerAlert, kept until a matching receipt acknowledges it;
                          sending under the envelope's lock; an unreachable broker and the identical retransmission

The skill-manifest vectors' manifest texts and fixture pack directories are not vendored (qargi reads no manifest text; its pack hash is
computed from a directory by lib/packs_manifest.py), so only the cases of entries are checked here.
Offline. Run: python3 tests/test_render_gate.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import base64, hashlib, json, os, pickle, shutil, stat, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)
import render_codec as C  # noqa: E402
import render_gate as G  # noqa: E402
import packs_manifest  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "render-broker")
VEC = os.path.join(FIX, "vectors")
REVISION = "draft revision 18"
OVERALL = "sha256:aabd2411f896479be70fc93392240850ae2fa4d561c13f333bd49f81922ba1de"
SSH_KEYGEN = shutil.which("ssh-keygen")


def load(rel):
    with open(os.path.join(VEC, rel), encoding="utf-8") as f:
        return json.load(f)


KEYS = load("common/keys.json")
SIGS = load("common/signatures.json")
SEED = {role: bytes.fromhex(k["seed_hex"]) for role, k in KEYS["ed25519"]["keys"].items()}
PUBLIC = {role: base64.b64decode(k["public"]) for role, k in KEYS["ed25519"]["keys"].items()}
OWNER_PIN = SIGS["owner_pin"]
CHECK = {c["name"]: c for c in SIGS["checks"]}
ENVELOPE = CHECK["envelope-owner"]["record"]
BROKER_KEY = {"key_id": KEYS["ed25519"]["keys"]["broker"]["key_id"], "public": KEYS["ed25519"]["keys"]["broker"]["public"]}
with open(os.path.join(VEC, "common", KEYS["owner"]["private_key_file"])) as _f:
    OWNER_SEED = C.openssh_private_seed(_f.read())


def sstr(b):
    return len(b).to_bytes(4, "big") + b


def sshsig(seed, namespace, message, hash_alg="sha512"):
    """A test-only SSHSIG signer (the gate never signs as the owner): byte-identical to `ssh-keygen -Y sign` for Ed25519."""
    public = C.ed25519_public(seed)
    ns = namespace.encode()
    h = hashlib.new(hash_alg, message).digest()
    sig = C.ed25519_sign(seed, b"SSHSIG" + sstr(ns) + sstr(b"") + sstr(hash_alg.encode()) + sstr(h))
    blob = (b"SSHSIG" + (1).to_bytes(4, "big") + sstr(C.ssh_public_blob(public)) + sstr(ns) + sstr(b"") + sstr(hash_alg.encode())
            + sstr(sstr(b"ssh-ed25519") + sstr(sig)))
    text = base64.b64encode(blob).decode()
    return ("-----BEGIN SSH SIGNATURE-----\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70))
            + "\n-----END SSH SIGNATURE-----\n")


def sign_owner(record, namespace, *, seed=OWNER_SEED, claim=None, blob_namespace=None, hash_alg="sha512"):
    body = C.unsigned(record)
    sig = {"alg": "sshsig", "namespace": namespace, "principal": OWNER_PIN["principal"], "key_id": OWNER_PIN["key_id"],
           "value": sshsig(seed, blob_namespace or namespace, C.canonical(body), hash_alg)}
    sig.update(claim or {})
    return dict(body, signature=sig)


def keygen_verify(tmp, principal, namespace, armored, message):
    sig, msg = os.path.join(tmp, "sig"), os.path.join(tmp, "msg")
    with open(sig, "w") as f:
        f.write(armored)
    with open(msg, "wb") as f:
        f.write(message)
    with open(msg, "rb") as f:
        r = subprocess.run([SSH_KEYGEN, "-Y", "verify", "-f", os.path.join(VEC, "common/owner-ssh/allowed_signers"), "-I", principal,
                            "-n", namespace, "-s", sig], stdin=f, capture_output=True)
    return r.returncode == 0


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="render.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = os.path.join(self.tmp, "state")


# =============================================================================================== the vendored set

class VendoredSet(unittest.TestCase):
    def test_the_files_are_exactly_the_manifest_lines(self):
        paths = []
        for d, _, files in os.walk(VEC):
            for f in files:
                paths.append(os.path.relpath(os.path.join(d, f), FIX).replace(os.sep, "/"))
        lines = []
        for rel in sorted(paths, key=lambda p: p.encode()):
            with open(os.path.join(FIX, rel), "rb") as f:
                lines.append("%s  %s\n" % (hashlib.sha256(f.read()).hexdigest(), rel))
        with open(os.path.join(FIX, "MANIFEST.sha256"), "rb") as f:
            self.assertEqual(f.read(), "".join(lines).encode())
        self.assertEqual(sorted(os.listdir(FIX)), ["MANIFEST.sha256", "README", "vectors"])
        self.assertEqual(sorted(os.listdir(VEC)), ["common", "qargi"])
        self.assertEqual(len([p for p in paths if p.startswith("vectors/qargi/")]), 15)

    def test_the_readme_names_the_revision_and_the_digest(self):
        with open(os.path.join(FIX, "README")) as f:
            text = f.read()
        self.assertIn(REVISION, text)
        self.assertIn(OVERALL, text)


# =============================================================================================== canonical JSON and digests

class Canonical(unittest.TestCase):
    V = load("common/canonical-json.json")

    def test_accepted_wire_bytes_canonicalise_to_the_vectors(self):
        for a in self.V["accept"]:
            b = C.canonical(C.parse_wire(bytes.fromhex(a["wire_hex"])))
            self.assertEqual((b.hex(), C.bytes_digest(b)), (a["canonical_hex"], a["sha256"]), a["name"])
        self.assertEqual(len(self.V["accept"]), 9)

    def test_every_refusal_of_the_wire_rules(self):
        for r in self.V["reject"]:
            with self.assertRaises(C.WireError, msg=r["name"]):
                C.parse_wire(bytes.fromhex(r["wire_hex"]))
        self.assertEqual(len(self.V["reject"]), 12)

    def test_the_three_digest_preimages(self):
        for p in self.V["preimages"]:
            if p["kind"] == "record":
                pre, dig = C.canonical(C.unsigned(p["value"])), C.record_digest(p["value"])
            elif p["kind"] == "body":
                pre, dig = C.canonical(p["value"]), C.body_digest(p["value"])
            else:
                pre = bytes.fromhex(p["preimage_hex"])
                dig = C.bytes_digest(pre)
            self.assertEqual((pre.hex(), dig), (p["preimage_hex"], p["sha256"]), p["name"])

    def test_values_off_the_wire_rules_have_no_canonical_bytes(self):
        for bad in (1.5, float("nan"), 2**53, -(2**53), {"é": 1}, "\ud800", {1: 2}, b"x", {"a": [1, {"b": 0.0}]}):
            with self.assertRaises(C.WireError, msg=repr(bad)):
                C.canonical(bad)
        self.assertEqual(C.canonical({"b": [2**53 - 1, -(2**53 - 1)], "a": " <&>/\x7f\x01"}),
                         '{"a":" <&>/\x7f\\u0001","b":[9007199254740991,-9007199254740991]}'.encode())
        with self.assertRaises(C.WireError):
            C.parse_record(b"[1]")
        with self.assertRaises(C.WireError):
            C.parse_wire(b"[" * 100000 + b"]" * 100000)
        with self.assertRaises(C.WireError):
            C.parse_wire("{}")


class WireBounds(unittest.TestCase):
    def test_a_frame_is_bounded_before_it_is_decoded(self):
        big = b'"' + b"a" * C.MAX_WIRE_BYTES + b'"'
        wide = b"[" + b"0," * C.MAX_NODES + b"0]"
        real = C.json.loads

        def never(*a, **k):
            raise AssertionError("decoded")
        C.json.loads = never
        try:
            for data in (big, wide, b"{" + b'"a":{' * 70000 + b"}" * 70001):
                with self.assertRaises(C.WireError):
                    C.parse_wire(data)
        finally:
            C.json.loads = real
        self.assertEqual(len(C.parse_wire(big, limit=len(big))), C.MAX_WIRE_BYTES)
        self.assertEqual(len(C.parse_wire(b"[" + b"0," * 999 + b"0]")), 1000)

    def test_a_parsed_value_is_bounded_too(self):
        with self.assertRaises(C.WireError):
            C.check_value(list(range(C.MAX_NODES)))
        C.check_value(list(range(C.MAX_NODES - 1)))
        self.assertEqual(len(C.canonical(list(range(C.MAX_NODES)))), len(json.dumps(list(range(C.MAX_NODES)), separators=(",", ":"))))
        with self.assertRaises(G.GateError) as e:
            G.verify_envelope(dict(ENVELOPE, extra=list(range(C.MAX_NODES))), OWNER_PIN, G.GateKey.from_seed(SEED["gate"]))
        self.assertEqual(e.exception.code, "MALFORMED")


# =============================================================================================== keys

class Keys(Tmp):
    def test_the_derived_keys_and_their_ids(self):
        C.selftest()
        for role, k in KEYS["ed25519"]["keys"].items():
            seed = bytes.fromhex(k["seed_hex"])
            self.assertEqual(hashlib.sha256(("FAKE TEST KEY render-broker draft role=%s NEVER USE" % role).encode()).digest(), seed)
            p = C.ed25519_public(seed)
            self.assertEqual((base64.b64encode(p).decode(), C.key_id(p)), (k["public"], k["key_id"]), role)

    def test_the_owner_key(self):
        o = KEYS["owner"]
        public = C.public_from_ssh_line(o["ssh_public"])
        self.assertEqual(C.ed25519_public(OWNER_SEED), public)
        self.assertEqual(C.key_id(public), o["key_id"])
        self.assertEqual(o["key_id"], OWNER_PIN["key_id"])
        with open(os.path.join(VEC, "common/owner-ssh/owner-FAKE-TEST-KEY.pub")) as f:
            self.assertEqual(C.public_from_ssh_line(f.read()), public)
        if SSH_KEYGEN:
            r = subprocess.run([SSH_KEYGEN, "-l", "-E", "sha256", "-f", os.path.join(VEC, "common/owner-ssh/owner-FAKE-TEST-KEY.pub")],
                               capture_output=True, text=True)
            self.assertEqual(r.stdout.split()[1], o["key_id"])

    def test_an_openssh_private_key_round_trips(self):
        text = C.openssh_private_key(SEED["gate"], "qargi-render-gate")
        self.assertEqual(C.openssh_private_seed(text), SEED["gate"])
        lines = text.split("\n")
        mid = base64.b64decode("".join(lines[1:-2]))
        for damaged in (text.replace("OPENSSH PRIVATE", "OPENSSH PUBLIC"), "\n".join(lines[:-3] + lines[-2:]),
                        lines[0] + "\n" + base64.b64encode(mid + b"x").decode() + "\n" + lines[-2] + "\n"):
            with self.assertRaises(ValueError):
                C.openssh_private_seed(damaged)
        if SSH_KEYGEN:
            p = os.path.join(self.tmp, "k")
            with open(p, "w") as f:
                f.write(text)
            os.chmod(p, 0o600)
            r = subprocess.run([SSH_KEYGEN, "-y", "-f", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(C.public_from_ssh_line(r.stdout), PUBLIC["gate"])


# =============================================================================================== signatures

class Signatures(Tmp):
    def test_every_case_verifies_as_the_vector_says(self):
        for ch in SIGS["checks"]:
            if ch["verify"] == "ed25519":
                got = "valid" if C.verify_ed(ch["record"], PUBLIC[ch["key"]]) else "invalid"
            else:
                got = C.owner_check(ch["record"], OWNER_PIN, ch["namespace"]) or "valid"
            self.assertEqual((got, C.record_digest(ch["record"])), (ch["expect"], ch["digest"]), ch["name"])
        self.assertEqual(len(SIGS["checks"]), 18)

    def test_our_signatures_reproduce_the_vectors(self):
        """The signing direction: Ed25519 is deterministic, so signing a valid case's bytes again gives its signature byte for byte."""
        n = 0
        for ch in SIGS["checks"]:
            if ch["expect"] != "valid":
                continue
            if ch["verify"] == "ed25519":
                self.assertEqual(C.sign_ed(ch["record"], SEED[ch["key"]]), ch["record"], ch["name"])
            else:
                self.assertEqual(sign_owner(ch["record"], ch["namespace"]), ch["record"], ch["name"])
            n += 1
        self.assertEqual(n, 6)

    def test_a_signature_by_another_key_or_over_other_bytes_fails(self):
        launch = CHECK["launch-gate"]["record"]
        self.assertTrue(C.verify_ed(launch, PUBLIC["gate"]))
        self.assertFalse(C.verify_ed(launch, PUBLIC["broker"]))
        self.assertFalse(C.verify_ed(dict(launch, attempt_id="att-other"), PUBLIC["gate"]))
        sig = dict(launch["signature"])
        raw = base64.b64decode(sig["value"])
        for bad in (dict(sig, alg="sshsig"), dict(sig, value=sig["value"].rstrip("=")), dict(sig, value=base64.b64encode(raw[:63]).decode()),
                    dict(sig, value=7), "x", None):
            self.assertFalse(C.verify_ed(dict(launch, signature=bad), PUBLIC["gate"]), bad)
        self.assertFalse(C.verify_ed(dict(launch, extra=1.5), PUBLIC["gate"]))
        self.assertFalse(C.verify_ed("not a record", PUBLIC["gate"]))

    def test_the_eight_owner_checks_in_order(self):
        env = C.unsigned(ENVELOPE)
        good = sign_owner(env, "render-envelope")
        self.assertIsNone(C.owner_check(good, OWNER_PIN, "render-envelope"))
        self.assertIsNone(C.owner_check(sign_owner(env, "render-envelope", hash_alg="sha256"), OWNER_PIN, "render-envelope"))
        rogue = sign_owner(env, "render-envelope", seed=SEED["rogue"])
        cases = [
            ("1 alg", dict(good, signature=dict(good["signature"], alg="ed25519")), "OWNER_SIGNATURE"),
            ("1 before 2", dict(good, signature=dict(good["signature"], alg="x", namespace="x")), "OWNER_SIGNATURE"),
            ("1 no signature", env, "OWNER_SIGNATURE"),
            ("2 namespace", dict(good, signature=dict(good["signature"], namespace="render-reconcile")), "OWNER_NAMESPACE"),
            ("2 before 3", dict(good, signature=dict(good["signature"], namespace="x", principal="x")), "OWNER_NAMESPACE"),
            ("3 principal", dict(good, signature=dict(good["signature"], principal="someone@test.invalid")), "OWNER_PRINCIPAL"),
            ("3 before 4", dict(good, signature=dict(good["signature"], principal="x", key_id=KEYS["ed25519"]["keys"]["rogue"]["key_id"])),
             "OWNER_PRINCIPAL"),
            ("4 key id", dict(good, signature=dict(good["signature"], key_id=KEYS["ed25519"]["keys"]["rogue"]["key_id"])), "OWNER_KEY"),
            ("4 before 5", dict(good, signature=dict(good["signature"], key_id=KEYS["ed25519"]["keys"]["rogue"]["key_id"], value="x")),
             "OWNER_KEY"),
            ("5 armour", dict(good, signature=dict(good["signature"], value="-----BEGIN SSH SIGNATURE-----\nAAAA\n-----END SSH SIGNATURE-----")),
             "OWNER_SIGNATURE"),
            ("5 not base64", dict(good, signature=dict(good["signature"], value="-----BEGIN SSH SIGNATURE-----\n!!\n-----END SSH SIGNATURE-----")),
             "OWNER_SIGNATURE"),
            ("6 blob namespace", sign_owner(env, "render-envelope", blob_namespace="render-reconcile"), "OWNER_NAMESPACE"),
            ("6 before 7", sign_owner(env, "render-envelope", seed=SEED["rogue"], blob_namespace="render-qualify",
                                      claim={"key_id": OWNER_PIN["key_id"]}), "OWNER_NAMESPACE"),
            ("7 blob key", dict(rogue, signature=dict(rogue["signature"], key_id=OWNER_PIN["key_id"])), "OWNER_KEY"),
            ("8 hash", sign_owner(env, "render-envelope", hash_alg="sha1"), "OWNER_SIGNATURE"),
            ("8 tampered", dict(good, work_item="work-item-0002"), "OWNER_SIGNATURE"),
        ]
        for name, rec, code in cases:
            self.assertEqual(C.owner_check(rec, OWNER_PIN, "render-envelope"), code, name)
        if SSH_KEYGEN:      # the cases the blob decides (5 to 8) are refused by ssh-keygen too; the valid ones are accepted
            for name, rec, code in cases[9:] + [("valid", good, None)]:
                ok = keygen_verify(self.tmp, OWNER_PIN["principal"], "render-envelope", rec["signature"]["value"],
                                   C.canonical(C.unsigned(rec)))
                self.assertEqual(ok, code is None, name)

    @unittest.skipUnless(SSH_KEYGEN, "ssh-keygen is not installed")
    def test_ssh_keygen_agrees_with_the_sshsig_verifier(self):
        n = 0
        for ch in SIGS["checks"]:
            if ch["verify"] != "sshsig":
                continue
            sk = ch["ssh_keygen"]
            message = bytes.fromhex(sk["signed_bytes_hex"])
            self.assertEqual(message, C.canonical(C.unsigned(ch["record"])), ch["name"])
            ok = keygen_verify(self.tmp, sk["principal"], ch["namespace"], ch["record"]["signature"]["value"], message)
            self.assertEqual(ok, sk["expect_exit_zero"], ch["name"])
            self.assertEqual(ok, C.owner_check(ch["record"], OWNER_PIN, ch["namespace"]) is None, ch["name"])
            n += 1
        self.assertEqual(n, 14)

    @unittest.skipUnless(SSH_KEYGEN, "ssh-keygen is not installed")
    def test_what_ssh_keygen_signs_the_verifier_accepts(self):
        key = os.path.join(self.tmp, "owner")
        shutil.copyfile(os.path.join(VEC, "common", KEYS["owner"]["private_key_file"]), key)
        os.chmod(key, 0o600)
        env = dict(C.unsigned(ENVELOPE), work_item="work-item-0009")
        message = C.canonical(env)
        with open(os.path.join(self.tmp, "m"), "wb") as f:
            f.write(message)
        r = subprocess.run([SSH_KEYGEN, "-Y", "sign", "-f", key, "-n", "render-envelope", os.path.join(self.tmp, "m")], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.tmp, "m.sig")) as f:
            armored = f.read()
        self.assertEqual(armored, sshsig(OWNER_SEED, "render-envelope", message))
        rec = dict(env, signature={"alg": "sshsig", "namespace": "render-envelope", "principal": OWNER_PIN["principal"],
                                   "key_id": OWNER_PIN["key_id"], "value": armored})
        self.assertIsNone(C.owner_check(rec, OWNER_PIN, "render-envelope"))
        self.assertEqual(C.owner_check(rec, OWNER_PIN, "render-reconcile"), "OWNER_NAMESPACE")


class Points(Tmp):
    """Ed25519 refuses a public key or an R point of small order, and any encoding that is not canonical."""
    SMALL = ["01" + "00" * 31, "ec" + "ff" * 30 + "7f", "00" * 32, "00" * 31 + "80",
             "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
             "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85",
             "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
             "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa"]
    NOT_CANONICAL = ["ed" + "ff" * 30 + "7f", "ee" + "ff" * 30 + "7f", "01" + "00" * 30 + "80"]
    IDENTITY = bytes.fromhex(SMALL[0])

    def test_small_order_keys_prove_nothing(self):
        """With the identity as the key, R the identity and S zero, the group equation holds for every message."""
        for message in (b"", b"any message", C.canonical(ENVELOPE)):
            self.assertFalse(C.ed25519_verify(self.IDENTITY, message, self.IDENTITY + bytes(32)))
        for h in self.SMALL:
            p = bytes.fromhex(h)
            self.assertFalse(C.ed25519_public_ok(p), h)
            for r in self.SMALL:
                self.assertFalse(C.ed25519_verify(p, b"m", bytes.fromhex(r) + bytes(32)), (h, r))
        for k in PUBLIC.values():
            self.assertTrue(C.ed25519_public_ok(k))

    def test_a_small_order_r_with_a_real_key(self):
        launch = CHECK["launch-gate"]["record"]
        raw = base64.b64decode(launch["signature"]["value"])
        for r in self.SMALL:
            forged = dict(launch, signature=dict(launch["signature"], value=base64.b64encode(bytes.fromhex(r) + raw[32:]).decode()))
            self.assertFalse(C.verify_ed(forged, PUBLIC["gate"]))

    def test_encodings_that_are_not_canonical(self):
        for h in self.NOT_CANONICAL:
            p = bytes.fromhex(h)
            self.assertFalse(C.ed25519_public_ok(p), h)
            self.assertFalse(C.ed25519_verify(p, b"", self.IDENTITY + bytes(32)), h)
        self.assertFalse(C.ed25519_public_ok(b"\x01" * 31))

    def test_x_zero_with_the_sign_bit_is_refused_by_the_decode_itself(self):
        """RFC 8032 5.1.3: y = p - 1 gives x = 0, and the sign bit 1 then has no decoding. The decode refuses it, not only the small-order check."""
        p = (1 << 255) - 19
        self.assertIsNone(C._decompress(int.to_bytes((p - 1) | (1 << 255), 32, "little")))
        self.assertIsNone(C._recover_x(p - 1, 1))
        self.assertEqual(C._recover_x(p - 1, 0), 0)
        self.assertIsNotNone(C._decompress(int.to_bytes(p - 1, 32, "little")))

    def test_an_owner_signature_by_a_small_order_key(self):
        ns = b"render-envelope"
        env = C.unsigned(ENVELOPE)
        blob = (b"SSHSIG" + (1).to_bytes(4, "big") + sstr(C.ssh_public_blob(self.IDENTITY)) + sstr(ns) + sstr(b"") + sstr(b"sha512")
                + sstr(sstr(b"ssh-ed25519") + sstr(self.IDENTITY + bytes(32))))
        armored = "-----BEGIN SSH SIGNATURE-----\n" + base64.b64encode(blob).decode() + "\n-----END SSH SIGNATURE-----\n"
        pin = {"principal": OWNER_PIN["principal"], "key_id": C.key_id(self.IDENTITY)}
        rec = dict(env, signature={"alg": "sshsig", "namespace": "render-envelope", "principal": pin["principal"], "key_id": pin["key_id"],
                                   "value": armored})
        self.assertEqual(C.owner_check(rec, pin, "render-envelope"), "OWNER_SIGNATURE")

    def test_the_gate_refuses_a_small_order_pinned_broker_key(self):
        for h in self.SMALL[:2]:
            p = bytes.fromhex(h)
            pinned = {"key_id": C.key_id(p), "public": base64.b64encode(p).decode()}
            with self.assertRaises(ValueError):
                G.Gate(G.GateKey.from_seed(SEED["gate"]), dict(ENVELOPE, broker_key_id=pinned["key_id"]), pinned, G.Broker(), self.state)
        self.assertFalse(os.path.exists(self.state))


# =============================================================================================== the pack hash (skill-manifest/1)

class PackHash(unittest.TestCase):
    def test_the_entry_cases_against_the_packs_manifest_rule(self):
        """lib/packs_manifest.py computes qargi's pack hash: each accepted case has the vector's digest, each refused case none."""
        sm = load("common/skill-manifest.json")
        for case in sm["cases"]:
            files = [e for e in case["entries"] if e["type"] == "file"]
            rows = []
            for e in case["entries"]:
                if e["type"] == "file":
                    content = base64.b64decode(e["content_b64"])
                    rows.append(packs_manifest.entry(e["path"], hashlib.sha256(content).hexdigest(), bool(e["mode"] & 0o111),
                                                     len(content), None, bool(e["mode"] & 0o100)))
                elif e["type"] == "symlink":
                    rows.append(packs_manifest.entry(e["path"], refused="symlink"))
                elif e["type"] == "dir":
                    if not any(f["path"].startswith(e["path"] + "/") for f in files):
                        rows.append(packs_manifest.entry(e["path"], refused="empty-dir"))
                else:
                    rows.append(packs_manifest.entry(e["path"], refused="not-regular"))
            got = packs_manifest.apply_manifest_rule(rows)
            if "refused" in case:
                self.assertIsNone(got, case["name"])
            else:
                self.assertEqual("sha256:%s" % got, case["sha256"], case["name"])
                self.assertEqual(C.bytes_digest(bytes.fromhex(case["manifest_hex"])), case["sha256"], case["name"])
        self.assertEqual(len(sm["cases"]), 22)


# =============================================================================================== the qargi vectors

def page_broker(history):
    """A fake broker's render-receipts/1: the vector's page, whatever is asked."""
    calls = []

    def page(frm):
        calls.append(frm)
        return {"answer": "history", "history": history, "next_sequence": None}
    return page, calls


def run_vector(inputs, held=None):
    bk = inputs["broker_key"]
    public = base64.b64decode(bk["public"])
    assert C.key_id(public) == bk["key_id"]
    page, _ = page_broker(inputs.get("history", []))
    return G.verify_receipts(broker_public=public, envelope=inputs["envelope"], journal=inputs["journal"],
                             held={} if held is None else held, stream=inputs["stream"], history=page,
                             delivered=inputs.get("delivered", []))


class QargiVectors(Tmp):
    def vectors(self):
        q = os.path.join(VEC, "qargi")
        return [(f, load("qargi/" + f)) for f in sorted(os.listdir(q))]

    def test_every_verifier_vector(self):
        n = 0
        for f, vec in self.vectors():
            if vec["side"] == "qargi-verifier":
                self.assertEqual(run_vector(vec["inputs"]), vec["expected"], f)
                n += 1
            elif vec["side"] == "qargi-verifier-set":
                for c in vec["cases"]:
                    self.assertEqual(run_vector(c["inputs"]), c["expected"], "%s %s" % (f, c["name"]))
                    n += 1
        self.assertEqual(n, 13 + 18)

    def test_the_gate_rule_when_the_broker_cannot_be_reached(self):
        vec = load("qargi/q09-broker-unreachable.json")
        self.assertEqual(vec["inputs"], {"broker": "unreachable"})
        self.assertEqual(G.gate_rule(False), vec["expected"])
        broker = FakeBroker(ENVELOPE)
        broker.down = True
        with G.Gate.open(G.GateKey.from_seed(SEED["gate"]), ENVELOPE, OWNER_PIN, BROKER_KEY, broker, self.state) as gate:
            res = gate.launch(**launch_args("att-q09", "intent-q09"))
            self.assertEqual(res["decision"], vec["expected"])
            self.assertIsNone(res["answer"])
            self.assertIn("att-q09", gate.journal.entries())

    def test_the_stop_rule(self):
        for at, want in ((2, 2), (1, 1), (2**53 - 1, 2**53 - 1), (0, None), (-1, None), ("2", None), (True, None), (2**53, None),
                         (2.0, None), (None, None)):
            self.assertEqual(G.wire_sequence(at), want, repr(at))

    def test_history_is_read_only_for_a_gap_and_before_any_receipt_is_taken(self):
        q01 = load("qargi/q01-duplicate-is-idempotent.json")["inputs"]
        page, calls = page_broker([])
        G.verify_receipts(broker_public=PUBLIC["broker"], envelope=q01["envelope"], journal=q01["journal"], held={}, stream=q01["stream"],
                          history=page)
        self.assertEqual(calls, [])
        q14 = load("qargi/q14-history-string-sequence.json")["inputs"]
        held = {}
        page, calls = page_broker(q14["history"])
        v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=q14["envelope"], journal=q14["journal"], held=held,
                              stream=q14["stream"], history=page)
        self.assertEqual((calls, held, v["code"], v["at_sequence"]), ([1], {}, "RECEIPT_MALFORMED", None))

    def test_without_a_broker_a_gap_stays_a_gap(self):
        q03 = load("qargi/q03-missed-reply-filled.json")["inputs"]
        v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=q03["envelope"], journal=q03["journal"], held={},
                              stream=q03["stream"], history=None)
        self.assertEqual((v["verdict"], v["code"], v["at_sequence"], v["head"]), ("stop", "RECEIPT_SEQUENCE_GAP", 3, 1))

    def test_history_paging_failures(self):
        q03 = load("qargi/q03-missed-reply-filled.json")["inputs"]
        hist = q03["history"]

        def run(page):
            held = {}
            v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=q03["envelope"], journal=q03["journal"], held=held,
                                  stream=q03["stream"], history=page)
            return v["verdict"], v["code"], v["at_sequence"], sorted(held)

        def unreachable(frm):
            raise G.BrokerUnreachable()
        self.assertEqual(run(unreachable), ("pending", None, None, []))
        self.assertEqual(run(lambda frm: {"answer": "error", "code": "BROKER_DOWN"}), ("pending", None, None, []))
        self.assertEqual(run(lambda frm: {"answer": "error", "code": "STORE_STALE"}), ("stop", "RECEIPT_SEQUENCE_GAP", 3, [1]))
        for bad in ("x", {"answer": "history", "history": "x", "next_sequence": None},
                    {"answer": "history", "history": hist * 40, "next_sequence": None},
                    {"answer": "history", "history": hist, "next_sequence": "4"},
                    {"answer": "history", "history": hist, "next_sequence": 1},
                    {"answer": "history", "history": [dict(hist[0], sequence=True)], "next_sequence": None},
                    {"answer": "history", "history": [None], "next_sequence": None}):
            self.assertEqual(run(lambda frm, bad=bad: bad), ("stop", "RECEIPT_MALFORMED", None, []), repr(bad)[:60])
        self.assertEqual(run(lambda frm: {"answer": "history", "history": [], "next_sequence": frm + 1}),
                         ("stop", "RECEIPT_MALFORMED", None, []))       # pages without end
        pages = {1: {"answer": "history", "history": hist[:2], "next_sequence": 3},
                 3: {"answer": "history", "history": hist[2:], "next_sequence": None}}
        self.assertEqual(run(lambda frm: pages[frm]), ("ok", None, None, [1, 2, 3]))
        # every page asked for must come whole: no next_sequence member is malformed, a continuation that fails leaves the gap open
        self.assertEqual(run(lambda frm: {"answer": "history", "history": hist}), ("stop", "RECEIPT_MALFORMED", None, []))
        self.assertEqual(run(lambda frm: {"answer": "history", "next_sequence": None}), ("stop", "RECEIPT_MALFORMED", None, []))
        broken = {1: {"answer": "history", "history": hist[:2], "next_sequence": 3}, 3: {"answer": "error", "code": "STORE_STALE"}}
        self.assertEqual(run(lambda frm: broken[frm]), ("stop", "RECEIPT_SEQUENCE_GAP", 3, [1]))
        broken[3] = {"answer": "error", "code": "BROKER_DOWN"}
        self.assertEqual(run(lambda frm: broken[frm]), ("pending", None, None, []))

    def test_a_history_that_cannot_be_read_never_takes_the_place_of_a_failed_live_receipt(self):
        q03 = load("qargi/q03-missed-reply-filled.json")["inputs"]
        hist, last = q03["history"], q03["stream"][-1]
        stream = q03["stream"] + [C.sign_ed(dict(last, sequence=4), SEED["rogue"])]

        def run(history, stream=stream):
            v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=q03["envelope"], journal=q03["journal"], held={},
                                  stream=stream, history=history)
            return v["verdict"], v["code"], v["at_sequence"]
        failed = ("stop", "RECEIPT_BAD_SIGNATURE", 4)
        page = {"answer": "history", "history": hist, "next_sequence": None}
        self.assertEqual(run(lambda frm: page), failed)
        for name, history in (("malformed", lambda frm: "x"),
                              ("a page that does not go on", lambda frm: dict(page, next_sequence=1)),
                              ("pages without end", lambda frm: {"answer": "history", "history": [], "next_sequence": frm + 1}),
                              ("an error answer", lambda frm: {"answer": "error", "code": "STORE_STALE"}),
                              ("BROKER_DOWN", lambda frm: {"answer": "error", "code": "BROKER_DOWN"}),
                              ("no broker", None)):
            with self.subTest(name):
                self.assertEqual(run(history), failed)
        # a history read whole proves the gap, which comes before the failed receipt
        self.assertEqual(run(lambda frm: dict(page, history=hist[:1])), ("stop", "RECEIPT_SEQUENCE_GAP", 3))

    def test_the_held_chain_survives_a_restart(self):
        q01 = load("qargi/q01-duplicate-is-idempotent.json")["inputs"]
        q02 = load("qargi/q02-fork.json")["inputs"]
        with G._Dir(os.path.join(self.state, "render-gate")) as d:
            chain = G.HeldChain(d, q01["envelope"], PUBLIC["broker"])
            with self.assertRaises(G.GateError) as e:            # a missing held chain is a loss, never an empty one
                chain.load()
            self.assertEqual(e.exception.code, G.STATE_CORRUPT)
            chain.save({})
            self.assertEqual(chain.load(), {})
            held = {}
            self.assertEqual(run_vector(dict(q01, stream=q01["stream"][:2]), held)["head"], 2)
            chain.save(held)
            held = chain.load()
            self.assertEqual(sorted(held), [1, 2])
            self.assertEqual(run_vector(dict(q01, stream=q01["stream"][2:]), held),
                             {"verdict": "ok", "code": None, "at_sequence": None, "head": 2, "send_stop": False})
            held = chain.load()
            self.assertEqual(run_vector(dict(q02, stream=q02["stream"][2:]), held)["code"], "RECEIPT_FORK")
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d.path, "held.json")).st_mode), 0o600)
            self.assertEqual(sorted(os.listdir(d.path)), ["held.json"])


class Order(unittest.TestCase):
    """A receipt that breaks two checks gets the code of the earlier one in section 12's order."""
    key = G.GateKey.from_seed(SEED["gate"])

    def setUp(self):
        self.ref = G.envelope_ref(ENVELOPE)
        self.other = {"id": "renv-other", "sha256": "sha256:" + "d" * 64}
        self.l1 = G.build_launch(self.key, ENVELOPE, **launch_args("att-1", "intent-1"))
        self.l2 = G.build_launch(self.key, ENVELOPE, **launch_args("att-2", "intent-2"))
        self.stray = G.build_launch(self.key, ENVELOPE, **launch_args("att-9", "intent-9"))
        self.journal = {la["attempt_id"]: G._journal_entry(la) for la in (self.l1, self.l2)}
        self.r1 = receipt(self.ref, 1, None, launch=self.l1)

    def code(self, stream, held=None, delivered=(), journal=None):
        v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=self.ref, journal=self.journal if journal is None else journal,
                              held=dict(held or {}), stream=stream, history=None, delivered=delivered)
        return v["code"], v["at_sequence"]

    def resign(self, r, **kw):
        return C.sign_ed(dict(r, **kw), SEED["broker"])

    def test_the_order(self):
        link = C.record_digest(self.r1)
        self.assertEqual(self.code([self.r1]), (None, None))
        self.assertEqual(self.code([dict(self.r1, units=None)]), ("RECEIPT_BAD_SIGNATURE", 1))                  # 1 before 2
        self.assertEqual(self.code([C.sign_ed(self.r1, SEED["rogue"])]), ("RECEIPT_BAD_SIGNATURE", 1))
        self.assertEqual(self.code([self.resign(self.r1, units=None, envelope=self.other)]), ("RECEIPT_MALFORMED", 1))   # 2 before 3
        self.assertEqual(self.code([self.resign(self.r1, envelope=self.other, sequence=5)]), ("ENVELOPE_DIGEST_MISMATCH", 5))  # 3 before 4
        self.assertEqual(self.code([self.resign(self.r1, intent_id="intent-x")], {1: self.r1}), ("RECEIPT_FORK", 1))    # 4 before 5
        bad_link = receipt(self.ref, 2, "sha256:" + "0" * 64, launch=self.stray)
        self.assertEqual(self.code([bad_link], {1: self.r1}), ("RECEIPT_FORK", 2))
        gap = receipt(self.ref, 3, link, launch=self.stray)
        self.assertEqual(self.code([gap], {1: self.r1}), ("RECEIPT_SEQUENCE_GAP", 3))
        stray = receipt(self.ref, 2, link, launch=self.stray, outputs=[{"slot": "intent-9-image-1", "sha256": C.bytes_digest(b"x"),
                                                                        "media_type": "image/png", "size": 1}])
        wrong = [{"attempt_id": "att-9", "slot": "intent-9-image-1", "body_b64": base64.b64encode(b"y").decode()}]
        self.assertEqual(self.code([stray], {1: self.r1}, wrong), ("INTENT_MISMATCH", 2))                     # 5 before 6

    def test_a_transport_refusal_is_a_refused_attempt_receipt(self):
        """TRANSPORT_REFUSED (section 6.2): a submission the transport refused before any connection is a `refused` attempt receipt with its
        units released, like the send-time refusal of a deferred admission, and the possibly-sent shape (provider with a null job and status,
        usage derived); the gate takes it as it takes any refusal, and one that keeps its reservation is malformed."""
        self.assertIn("TRANSPORT_REFUSED", G.SECTION_10_CODES)
        refused = self.resign(self.r1, status="refused", code="TRANSPORT_REFUSED", provider={"job_ref": None, "http_status": None},
                              units={"unit": "image", "declared": 1, "derived": 1, "reserved": 0, "settled": 0, "overrun": 0},
                              delivery=None, outputs=[])
        self.assertEqual(self.code([refused]), (None, None))
        kept = self.resign(refused, units=dict(refused["units"], reserved=1))
        self.assertEqual(self.code([kept]), ("RECEIPT_MALFORMED", 1))

    def test_a_spent_wall_clock_is_a_refused_attempt_receipt(self):
        """WALL_CLOCK_SPENT (sections 6.1, 6.2, 7.2): a submission never dialled because the operation's wall clock was already spent at the
        submit's reading is a `refused` attempt receipt with its units released and its call consumed, in the possibly-sent shape (provider
        with a null job and status, usage derived), like TRANSPORT_REFUSED; the gate takes it as it takes any refusal, and one that keeps its
        reservation is malformed."""
        self.assertIn("WALL_CLOCK_SPENT", G.SECTION_10_CODES)
        refused = self.resign(self.r1, status="refused", code="WALL_CLOCK_SPENT", provider={"job_ref": None, "http_status": None},
                              units={"unit": "image", "declared": 1, "derived": 1, "reserved": 0, "settled": 0, "overrun": 0},
                              delivery=None, outputs=[])
        self.assertEqual(self.code([refused]), (None, None))
        kept = self.resign(refused, units=dict(refused["units"], reserved=1))
        self.assertEqual(self.code([kept]), ("RECEIPT_MALFORMED", 1))

    def test_a_held_receipt_read_again_is_compared_with_the_journal(self):
        self.assertEqual(self.code([self.r1], {1: self.r1}), (None, None))
        self.assertEqual(self.code([self.r1], {1: self.r1}, journal={}), ("INTENT_MISMATCH", 1))
        changed = dict(self.journal, **{"att-1": dict(self.journal["att-1"], intent_id="intent-other")})
        self.assertEqual(self.code([self.r1], {1: self.r1}, journal=changed), ("INTENT_MISMATCH", 1))

    def test_a_pinned_sequence_must_have_its_digest(self):
        for known, want in (({1: C.record_digest(self.r1)}, None), ({1: "sha256:" + "0" * 64}, "RECEIPT_FORK")):
            v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=self.ref, journal=self.journal, held={}, stream=[self.r1],
                                  known=known)
            self.assertEqual(v["code"], want)

    def test_steps_1_to_3_come_before_any_history_read(self):
        """A live receipt beyond the head that fails its signature, its schema or its envelope gets that code, whatever the history
        does; it never makes the gate read the history."""
        link = C.record_digest(self.r1)
        later = receipt(self.ref, 3, "sha256:" + "5" * 64, launch=self.l2)
        failing = [(C.sign_ed(later, SEED["rogue"]), "RECEIPT_BAD_SIGNATURE"),
                   (self.resign(later, units=None), "RECEIPT_MALFORMED"),
                   (self.resign(later, envelope=self.other), "ENVELOPE_DIGEST_MISMATCH")]
        calls = []

        def unreachable(frm):
            calls.append(frm)
            raise G.BrokerUnreachable()

        def malformed(frm):
            calls.append(frm)
            return "x"
        for r, code in failing:
            for history in (unreachable, malformed, lambda frm: {"answer": "error", "code": "BROKER_DOWN"}):
                held = {1: self.r1}
                v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=self.ref, journal=self.journal, held=held, stream=[r],
                                      history=history)
                self.assertEqual((v["verdict"], v["code"], v["at_sequence"], v["head"]), ("stop", code, 3, 1), code)
        self.assertEqual(calls, [])
        # a gap later in the delivery does not hide an earlier receipt that fails: the receipts before it are taken, then its code
        r2 = receipt(self.ref, 2, link, launch=self.l2)
        gap = receipt(self.ref, 5, "sha256:" + "6" * 64, launch=self.l2)
        for history in (unreachable, malformed):
            held = {}
            v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=self.ref, journal=self.journal, held=held,
                                  stream=[self.r1, C.sign_ed(r2, SEED["rogue"]), gap], history=history)
            self.assertEqual((v["code"], v["at_sequence"], v["head"]), ("RECEIPT_BAD_SIGNATURE", 2, 1))
        # receipts before the failing one that need the history still wait for it, and the failing one's code still stands
        held = {}
        v = G.verify_receipts(broker_public=PUBLIC["broker"], envelope=self.ref, journal=self.journal, held=held,
                              stream=[gap, C.sign_ed(r2, SEED["rogue"])], history=unreachable)
        self.assertEqual((v["code"], v["at_sequence"], v["head"]), ("RECEIPT_BAD_SIGNATURE", 2, None))

    def test_the_receipt_schema_of_section_4_7(self):
        ready = {"path": "usage.images", "unit": "image", "value": "1", "valid": True, "phase": "ready"}
        submit = dict(ready, phase="submit")
        good = [dict(code="FETCH_FAILED"), dict(usage={"source": "provider-reported", "readings": [ready]}),
                dict(usage={"source": "derived", "readings": [submit, dict(submit, value="1.2e1", valid=False)]}),
                dict(usage={"source": "provider-reported", "readings": [ready]}, cost=dict(ready, value="0.04"))]
        bad = [dict(code="NOT_A_CODE"), dict(code="RECEIPT_MALFORMED"),
               dict(usage={"source": "provider-reported", "readings": []}),
               dict(usage={"source": "provider-reported", "readings": [submit]}),
               dict(usage={"source": "derived", "readings": [ready]}),
               dict(usage={"source": "derived", "readings": [dict(submit, value="1.2e1")]}),
               dict(usage={"source": "derived", "readings": [dict(submit, value='"12"')]}),
               dict(usage={"source": "provider-reported", "readings": [ready]}, cost=dict(ready, value="1.0000000001"))]
        for kw in good:
            self.assertEqual(self.code([self.resign(self.r1, **kw)]), (None, None), kw)
        for kw in bad:
            self.assertEqual(self.code([self.resign(self.r1, **kw)]), ("RECEIPT_MALFORMED", 1), kw)

    def test_each_journal_field(self):
        for field, value in (("launch_sha256", "sha256:" + "1" * 64), ("request_sha256", "sha256:" + "2" * 64),
                             ("intent_id", "intent-other"), ("generator_sha256", "sha256:" + "3" * 64)):
            journal = dict(self.journal, **{"att-1": dict(self.journal["att-1"], **{field: value})})
            self.assertEqual(self.code([self.r1], journal=journal), ("INTENT_MISMATCH", 1), field)
        self.assertEqual(self.code([self.r1], journal={}), ("INTENT_MISMATCH", 1))
        # the declared body digest is the journal's, not the digest the broker computed
        r = self.resign(self.r1, request=dict(self.r1["request"], sha256="sha256:" + "4" * 64))
        self.assertEqual(self.code([r]), (None, None))

    def test_delivered_bytes(self):
        body = b"\x89PNG bytes"
        out = {"slot": "intent-1-image-1", "sha256": C.bytes_digest(body), "media_type": "image/png", "size": len(body)}
        r1 = receipt(self.ref, 1, None, launch=self.l1, outputs=[out])
        good = {"attempt_id": "att-1", "slot": "intent-1-image-1", "body_b64": base64.b64encode(body).decode()}
        self.assertEqual(self.code([r1], delivered=[good]), (None, None))
        for bad in (dict(good, body_b64=base64.b64encode(body + b"!").decode()), dict(good, slot="intent-1-image-2"),
                    dict(good, attempt_id="att-2"), dict(good, body_b64="not base64!"), {"slot": "intent-1-image-1"}, "x"):
            self.assertEqual(self.code([r1], delivered=[bad]), ("OUTPUT_MISMATCH", None), repr(bad)[:50])
        # the base64 length is compared with the signed size before anything is decoded
        texts = (base64.b64encode(body + b"!" * 4000).decode(), "A" * 10**6, base64.b64encode(body[:-3]).decode())
        decoded, real = [], C.b64decode_strict
        C.b64decode_strict = lambda text: (text in texts and decoded.append(text)) or real(text)
        try:
            for text in texts:
                self.assertEqual(self.code([r1], delivered=[dict(good, body_b64=text)]), ("OUTPUT_MISMATCH", None))
            self.assertEqual(decoded, [])
        finally:
            C.b64decode_strict = real
        cap = G.MAX_OUTPUT_BYTES
        G.MAX_OUTPUT_BYTES = len(body) - 1                              # a signed size above the bound is refused, whatever the bytes
        try:
            self.assertEqual(self.code([r1], delivered=[good]), ("OUTPUT_MISMATCH", None))
        finally:
            G.MAX_OUTPUT_BYTES = cap
        # the latest receipt of the attempt decides: a later one without the slot's output refuses the bytes
        r2 = receipt(self.ref, 2, C.record_digest(r1), launch=self.l1)
        self.assertEqual(self.code([r1, r2], delivered=[good]), ("OUTPUT_MISMATCH", None))


# =============================================================================================== the gate's records

def launch_args(attempt, intent, body=None):
    vec = CHECK["launch-gate"]["record"]
    return dict(attempt_id=attempt, intent_id=intent, operation=vec["operation"], endpoint=vec["endpoint"],
                body=body or vec["request"]["body"], worst_case_units=1,
                output_slots=[{"slot": intent + "-image-1", "media_types": ["image/png"]}], medium=vec["medium"],
                issued_at="2026-12-09T10:00:00Z")


class Records(Tmp):
    key = G.GateKey.from_seed(SEED["gate"])

    def test_the_launch_vector_is_reproduced_byte_for_byte(self):
        vec = CHECK["launch-gate"]["record"]
        got = G.build_launch(self.key, ENVELOPE, **dict(launch_args("att-sig", "intent-sig"), output_slots=vec["output_slots"]))
        self.assertEqual(C.canonical(got), C.canonical(vec))
        self.assertEqual(C.record_digest(got), CHECK["launch-gate"]["digest"])

    def test_the_read_and_stop_requests_are_signed_and_closed(self):
        ref = G.envelope_ref(ENVELOPE)
        head = {"sequence": 2, "sha256": "sha256:" + "a" * 64}
        for fmt, rec in (("render-status/1", G.build_status(self.key, ref, "att-1", head)),
                         ("render-status/1", G.build_status(self.key, ref, "att-1", None)),
                         ("render-receipts/1", G.build_receipts(self.key, ref, 1)),
                         ("render-output/1", G.build_output(self.key, ref, "att-1", "slot-1")),
                         ("render-stop/1", G.build_stop(self.key, ref, "RECEIPT_FORK", 3, None))):
            G.validate_record(rec, fmt)
            self.assertEqual(rec["format"], fmt)
            self.assertTrue(C.verify_ed(rec, PUBLIC["gate"]), fmt)
            self.assertEqual(rec["envelope"], ref)
        for at in ("2", 0, True, 2**53, None):
            self.assertIsNone(G.build_stop(self.key, ref, "RECEIPT_MALFORMED", at)["at_sequence"], repr(at))
        for bad in (lambda: G.build_receipts(self.key, ref, 0), lambda: G.build_output(self.key, ref, "Att", "s"),
                    lambda: G.build_stop(self.key, ref, "bad code", 1), lambda: G.build_status(self.key, ref, "a", {"sequence": 1})):
            with self.assertRaises(G.GateError) as e:
                bad()
            self.assertEqual(e.exception.code, "MALFORMED")

    def test_a_launch_body_is_a_canonical_json_object_to_a_submit_host(self):
        for body, code in (([1], "MALFORMED"), ({"w": 1.5}, "MALFORMED"), ({"w": float("nan")}, "MALFORMED"), ({"é": 1}, "MALFORMED")):
            with self.assertRaises(G.GateError) as e:
                G.build_launch(self.key, ENVELOPE, **dict(launch_args("att-1", "intent-1"), body=body))
            self.assertEqual(e.exception.code, code, repr(body))
        for origin in ("http://api.bfl.ai", "https://other.test.invalid", "https://api.bfl.ai/", None):
            with self.assertRaises(G.GateError) as e:
                G.build_launch(self.key, ENVELOPE, **dict(launch_args("att-1", "intent-1"), endpoint={"origin": origin, "path": "/x"}))
            self.assertEqual(e.exception.code, "HOST_NOT_ALLOWED", origin)
        body = {"prompt": "a fox", "signature": {"kept": True}}
        rec = G.build_launch(self.key, ENVELOPE, **dict(launch_args("att-1", "intent-1"), body=body))
        self.assertEqual(rec["request"]["sha256"], C.bytes_digest(C.canonical(body)))


# =============================================================================================== the envelope

class Envelope(Tmp):
    key = G.GateKey.from_seed(SEED["gate"])

    def test_the_vector_envelope_names_the_test_gate_key(self):
        for data in (ENVELOPE, C.canonical(ENVELOPE), json.dumps(ENVELOPE, indent=2).encode()):
            self.assertEqual(G.verify_envelope(data, OWNER_PIN, self.key, BROKER_KEY["key_id"]), ENVELOPE)

    def test_refusals(self):
        other = G.GateKey.from_seed(SEED["rogue"])
        cases = [
            (lambda: G.verify_envelope(ENVELOPE, OWNER_PIN, other), "GATE_KEY_MISMATCH"),
            (lambda: G.verify_envelope(ENVELOPE, OWNER_PIN, self.key, KEYS["ed25519"]["keys"]["rogue"]["key_id"]), "BROKER_MISMATCH"),
            (lambda: G.verify_envelope(ENVELOPE, dict(OWNER_PIN, principal="x@test.invalid"), self.key), "OWNER_PRINCIPAL"),
            (lambda: G.verify_envelope(ENVELOPE, dict(OWNER_PIN, key_id=KEYS["ed25519"]["keys"]["rogue"]["key_id"]), self.key), "OWNER_KEY"),
            (lambda: G.verify_envelope(dict(ENVELOPE, work_item="work-item-0002"), OWNER_PIN, self.key), "OWNER_SIGNATURE"),
            (lambda: G.verify_envelope(dict(ENVELOPE, extra=1), OWNER_PIN, self.key), "MALFORMED"),
            (lambda: G.verify_envelope(dict(ENVELOPE, caps=dict(ENVELOPE["caps"], max_calls=0)), OWNER_PIN, self.key), "MALFORMED"),
            (lambda: G.verify_envelope(dict(ENVELOPE, expires_at="2026-13-45T00:00:00Z"), OWNER_PIN, self.key), "MALFORMED"),
            (lambda: G.verify_envelope(C.canonical(ENVELOPE)[:-1] + b',"id":"x"}', OWNER_PIN, self.key), "MALFORMED"),
            (lambda: G.verify_envelope(b"\xef\xbb\xbf" + C.canonical(ENVELOPE), OWNER_PIN, self.key), "MALFORMED"),
            (lambda: G.verify_envelope(CHECK["envelope-tampered"]["record"], OWNER_PIN, self.key), "OWNER_SIGNATURE"),
            (lambda: G.verify_envelope(CHECK["envelope-wrong-namespace"]["record"], OWNER_PIN, self.key), "OWNER_NAMESPACE"),
            (lambda: G.verify_envelope(CHECK["envelope-wrong-principal"]["record"], OWNER_PIN, self.key), "OWNER_PRINCIPAL"),
            (lambda: G.verify_envelope(CHECK["envelope-rogue-key"]["record"], OWNER_PIN, self.key), "OWNER_KEY"),
            (lambda: G.verify_envelope(CHECK["reconcile-owner"]["record"], OWNER_PIN, self.key), "MALFORMED"),
        ]
        for i, (fn, code) in enumerate(cases):
            with self.assertRaises(G.GateError, msg=i) as e:
                fn()
            self.assertEqual(e.exception.code, code, i)

    def test_an_envelope_for_a_new_gate_key(self):
        key = G.GateKey.load_or_create(self.state)
        env = sign_owner(dict(C.unsigned(ENVELOPE), gate_key=key.envelope_member()), "render-envelope")
        self.assertEqual(G.verify_envelope(C.canonical(env), OWNER_PIN, key), env)
        with self.assertRaises(G.GateError) as e:
            G.verify_envelope(env, OWNER_PIN, self.key)
        self.assertEqual(e.exception.code, "GATE_KEY_MISMATCH")
        half = sign_owner(dict(C.unsigned(ENVELOPE), gate_key=dict(key.envelope_member(), key_id=self.key.key_id)), "render-envelope")
        with self.assertRaises(G.GateError) as e:
            G.verify_envelope(half, OWNER_PIN, self.key)
        self.assertEqual(e.exception.code, "GATE_KEY_MISMATCH")
        if SSH_KEYGEN:
            self.assertTrue(keygen_verify(self.tmp, OWNER_PIN["principal"], "render-envelope", env["signature"]["value"],
                                          C.canonical(C.unsigned(env))))


# =============================================================================================== the gate key file

class KeyFile(Tmp):
    def path(self):
        return os.path.join(self.state, "render-gate", G.KEY_NAME)

    def refused(self, code):
        with self.assertRaises(G.GateError) as e:
            G.GateKey.load_or_create(self.state)
        self.assertEqual(e.exception.code, code)
        return str(e.exception)

    def test_made_on_first_use_and_read_after(self):
        key = G.GateKey.load_or_create(self.state)
        st = os.lstat(self.path())
        self.assertTrue(stat.S_ISREG(st.st_mode))
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path())).st_mode), 0o700)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path()))), [G.KEY_NAME])
        again = G.GateKey.load_or_create(self.state)
        self.assertEqual((again.public, again.key_id), (key.public, key.key_id))
        line = key.public_line()
        self.assertTrue(line.startswith("ssh-ed25519 ") and line.endswith(" qargi-render-gate"))
        self.assertEqual(C.public_from_ssh_line(line), key.public)
        self.assertEqual(C.key_id(key.public), key.key_id)
        self.assertRegex(key.key_id, r"^SHA256:[A-Za-z0-9+/]{43}$")
        with open(self.path()) as f:
            secret = "".join(f.read().split("\n")[1:-2])
        self.assertNotIn(secret[:40], repr(key) + str(key) + line + json.dumps(key.envelope_member()))
        with self.assertRaises(TypeError):
            pickle.dumps(key)
        with self.assertRaises(AttributeError):
            key.public = b"x"
        if SSH_KEYGEN:
            r = subprocess.run([SSH_KEYGEN, "-y", "-f", self.path()], capture_output=True, text=True)
            self.assertEqual(C.public_from_ssh_line(r.stdout), key.public)

    def test_the_default_is_the_qargi_state_directory(self):
        os.environ["QARGI_STATE"] = self.state
        try:
            key = G.GateKey.load_or_create()
        finally:
            del os.environ["QARGI_STATE"]
        self.assertEqual(G.GateKey.load_or_create(self.state).key_id, key.key_id)

    def test_a_link_is_refused_and_not_followed(self):
        real = os.path.join(self.tmp, "elsewhere")
        with open(real, "w") as f:
            f.write(C.openssh_private_key(SEED["gate"], "x"))
        os.chmod(real, 0o600)
        os.makedirs(os.path.dirname(self.path()), mode=0o700)
        os.symlink(real, self.path())
        text = self.refused(G.GATE_KEY_UNSAFE)
        self.assertIn("link", text)

    def test_a_key_open_to_others_is_refused(self):
        G.GateKey.load_or_create(self.state)
        for mode in (0o640, 0o604, 0o620, 0o644, 0o601):
            os.chmod(self.path(), mode)
            self.refused(G.GATE_KEY_UNSAFE)
        os.chmod(self.path(), 0o400)
        G.GateKey.load_or_create(self.state)

    def test_a_key_that_is_not_a_regular_file_is_refused_without_blocking(self):
        os.makedirs(os.path.dirname(self.path()), mode=0o700)
        os.mkfifo(self.path(), 0o600)
        self.refused(G.GATE_KEY_UNSAFE)
        os.unlink(self.path())
        os.mkdir(self.path(), 0o700)
        self.refused(G.GATE_KEY_UNSAFE)

    def test_a_damaged_key_is_refused_without_its_bytes_in_the_error(self):
        G.GateKey.load_or_create(self.state)
        with open(self.path()) as f:
            text = f.read()
        body = "".join(text.split("\n")[1:-2])
        for damaged in (text[:-40], "garbage", text.replace(body[30:50], "A" * 20), "x" * 5000):
            with open(self.path(), "w") as f:
                f.write(damaged)
            msg = self.refused(G.GATE_KEY_INVALID)
            self.assertNotIn(body[:40], msg)

    def test_a_key_with_a_second_name_is_refused(self):
        G.GateKey.load_or_create(self.state)
        os.link(self.path(), os.path.join(self.tmp, "second-name"))
        self.assertIn("names", self.refused(G.GATE_KEY_UNSAFE))
        os.unlink(os.path.join(self.tmp, "second-name"))
        G.GateKey.load_or_create(self.state)

    def test_a_link_above_the_gate_directory_is_refused(self):
        real = os.path.join(self.tmp, "real")
        os.mkdir(real, 0o700)
        os.symlink(real, os.path.join(self.tmp, "via"))
        for state in (os.path.join(self.tmp, "via", "state"), os.path.join(self.tmp, "via")):
            with self.assertRaises(G.GateError) as e:
                G.GateKey.load_or_create(state)
            self.assertEqual(e.exception.code, G.STATE_UNSAFE)
        self.assertEqual(os.listdir(real), [])

    def test_an_ancestor_others_may_write_is_refused(self):
        os.makedirs(self.state, mode=0o700)
        for d, mode in ((self.state, 0o770), (self.state, 0o702), (self.tmp, 0o777)):
            os.chmod(d, mode)
            self.refused(G.STATE_UNSAFE)
            os.chmod(d, 0o755)
        G.GateKey.load_or_create(self.state)
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o755)

    def test_a_dotdot_component_is_refused(self):
        with self.assertRaises(G.GateError) as e:
            G.GateKey.load_or_create(os.path.join(self.tmp, "x", "..", "state"))
        self.assertEqual(e.exception.code, G.STATE_UNSAFE)

    def test_a_relative_state_path(self):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            key = G.GateKey.load_or_create("state")
        finally:
            os.chdir(cwd)
        self.assertEqual(G.GateKey.load_or_create(self.state).key_id, key.key_id)

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "no /proc")
    def test_new_directories_are_synced_in_their_parents(self):
        calls, real = [], os.fsync

        def spy(fd):
            calls.append(os.readlink("/proc/self/fd/%d" % fd))
            return real(fd)
        G.os.fsync = spy
        try:
            key = G.GateKey.load_or_create(self.state)
            gate = G.Gate(key, dict(ENVELOPE, gate_key=key.envelope_member()), BROKER_KEY, G.Broker(), self.state)
            gate.close()
        finally:
            G.os.fsync = real
        render = os.path.join(self.state, "render-gate")
        for parent in (self.tmp, self.state, render, os.path.join(render, "envelopes")):
            self.assertIn(os.path.realpath(parent), calls)

    def test_the_renders_of_the_runtimes_beside_the_gate_are_left_alone(self):
        """STATE/render holds the renders a runtime loads, made readable to others (mode 755) by qargi packs apply: the gate keeps its state in a
        directory of its own and works beside them, and changes nothing there."""
        render = os.path.join(self.state, "render")
        os.makedirs(os.path.join(render, "acme", "claude-code"))
        with open(os.path.join(render, "acme", "claude-code", "MANIFEST.json"), "w") as f:
            f.write("{}\n")
        for d in (self.state, render, os.path.join(render, "acme"), os.path.join(render, "acme", "claude-code")):
            os.chmod(d, 0o755)
        key = G.GateKey.load_or_create(self.state)
        gate = G.Gate(key, dict(ENVELOPE, gate_key=key.envelope_member()), BROKER_KEY, G.Broker(), self.state)
        gate.close()
        self.assertEqual(G.GateKey.load_or_create(self.state).key_id, key.key_id)
        self.assertEqual(os.path.dirname(self.path()), G.gate_dir(self.state))
        self.assertEqual(stat.S_IMODE(os.stat(G.gate_dir(self.state)).st_mode), 0o700)
        self.assertEqual(os.listdir(render), ["acme"])
        self.assertEqual(stat.S_IMODE(os.stat(render).st_mode), 0o755)
        self.assertEqual(os.listdir(os.path.join(render, "acme", "claude-code")), ["MANIFEST.json"])

    def test_an_unsafe_gate_directory_is_refused(self):
        G.GateKey.load_or_create(self.state)
        d = os.path.dirname(self.path())
        os.chmod(d, 0o755)
        self.refused(G.STATE_UNSAFE)
        os.chmod(d, 0o700)
        os.rename(d, d + ".real")
        os.symlink(d + ".real", d)
        self.refused(G.STATE_UNSAFE)


# =============================================================================================== a fake broker and the round trip

def receipt(ref, seq, prev, *, launch=None, outputs=(), stop=None, time_="2026-12-09T10:00:00Z", calls=0):
    r = {"format": "render-receipt/1", "envelope": ref, "sequence": seq, "previous_sha256": prev, "owner_record_sha256": None,
         "terms": None, "key_label": "flux-prepaid-test", "broker_version": "0.0.0-test", "time": time_,
         "cumulative": {"calls": calls, "reserved_open": 0, "settled": calls}}
    if stop is not None:
        r.update(kind="stop", attempt_id=None, intent_id=None, request=None, packs=None, model=None, output_slots=[], status=None,
                 code="QARGI_STOP", stop_detail={"by": "qargi", "code": stop["code"], "at_sequence": stop["at_sequence"],
                                                 "evidence_sha256": stop["evidence_sha256"], "conflict": None},
                 envelope_state="stopped", provider=None, units=None, usage={"source": "none", "readings": []}, cost=None, delivery=None,
                 outputs=[])
    else:
        r.update(kind="attempt", attempt_id=launch["attempt_id"], intent_id=launch["intent_id"],
                 request={"sha256": launch["request"]["sha256"], "declared_sha256": launch["request"]["sha256"],
                          "launch_sha256": C.record_digest(launch)},
                 packs={"generator": {"name": launch["generator"]["pack"], "sha256": launch["generator"]["pack_sha256"]},
                        "medium": launch["medium"]},
                 model=launch["generator"]["model"], output_slots=[s["slot"] for s in launch["output_slots"]], status="settled", code=None,
                 stop_detail=None, envelope_state="open", provider={"job_ref": None, "http_status": 200},
                 units={"unit": "image", "declared": 1, "derived": 1, "reserved": 0, "settled": 1, "overrun": 0},
                 usage={"source": "derived", "readings": []}, cost=None, delivery="complete", outputs=list(outputs))
    return C.sign_ed(r, SEED["broker"])


class FakeBroker(G.Broker):
    """A broker of the test: it checks the gate's signature and schema on every request, and that a launch is in the journal before it
    arrives; it keeps a ledger of signed receipts. DOWN makes every request unreachable, HISTORY_DOWN and STOP_DOWN only history reads and
    stops; WITHHOLD drops the receipts of that many launch answers; SERVE (attempt, slot) -> bytes replaces what output serves; ON_SEND is
    called with each launch as it arrives."""

    def __init__(self, envelope, journal_path=None):
        self.ref = G.envelope_ref(envelope)
        self.gate_public = base64.b64decode(envelope["gate_key"]["public"])
        self.journal_path, self.down, self.history_down, self.stop_down, self.withhold = journal_path, False, False, False, 0
        self.ledger, self.sent, self.bodies, self.stops, self.outputs, self.serve, self.on_send = [], [], {}, [], [], {}, None

    def _check(self, record, fmt):
        assert C.verify_ed(record, self.gate_public), fmt
        G.validate_record(record, fmt)
        assert record["envelope"] == self.ref

    def _append(self, **kw):
        prev = C.record_digest(self.ledger[-1]) if self.ledger else None
        r = receipt(self.ref, len(self.ledger) + 1, prev, calls=sum(1 for x in self.ledger if x["kind"] == "attempt") + 1, **kw)
        self.ledger.append(r)
        return r

    def launch(self, record):
        if self.down:
            raise G.BrokerUnreachable()
        self._check(record, "render-launch/1")
        if self.on_send:
            self.on_send(record)
        self.sent.append(C.canonical(record))
        if self.journal_path:
            with open(self.journal_path) as f:
                assert C.record_digest(record) in f.read(), "the launch reached the broker before the journal"
        for s in record["output_slots"]:
            self.bodies[(record["attempt_id"], s["slot"])] = b"\x89PNG FAKE " + record["attempt_id"].encode()
        outs = [{"slot": s["slot"], "sha256": C.bytes_digest(self.bodies[(record["attempt_id"], s["slot"])]), "media_type": "image/png",
                 "size": len(self.bodies[(record["attempt_id"], s["slot"])])} for s in record["output_slots"]]
        r = self._append(launch=record, outputs=outs)
        if self.withhold:
            self.withhold -= 1
            return {"answer": "receipt", "receipts": []}
        return {"answer": "receipt", "receipts": [r]}

    def status(self, record):
        if self.down:
            raise G.BrokerUnreachable()
        self._check(record, "render-status/1")
        known = record["known_head"]["sequence"] if record["known_head"] else 0
        return {"answer": "receipt", "receipts": self.ledger[known:known + 100]}

    def receipts(self, record):
        if self.down or self.history_down:
            raise G.BrokerUnreachable()
        self._check(record, "render-receipts/1")
        frm = record["from_sequence"]
        page = self.ledger[frm - 1:frm - 1 + 100]
        return {"answer": "history", "history": page, "next_sequence": frm + 100 if len(self.ledger) >= frm + 100 else None}

    def output(self, record):
        if self.down:
            raise G.BrokerUnreachable()
        self._check(record, "render-output/1")
        self.outputs.append(record)
        key = (record["attempt_id"], record["slot"])
        body = self.serve.get(key, self.bodies[key])
        return {"answer": "output", "output": {"slot": record["slot"], "body_b64": base64.b64encode(body).decode(),
                                               "sha256": C.bytes_digest(body), "size": len(body), "media_type": "image/png"}}

    def stop(self, record):
        if self.down or self.stop_down:
            raise G.BrokerUnreachable()
        self._check(record, "render-stop/1")
        self.stops.append(record)
        return {"answer": "receipt", "receipts": [self._append(stop=record)]}


class GateCase(Tmp):
    def gate(self, broker=None):
        key = G.GateKey.load_or_create(self.state)
        env = sign_owner(dict(C.unsigned(ENVELOPE), gate_key=key.envelope_member()), "render-envelope")
        if broker is None:
            broker = FakeBroker(env)
        gate = G.Gate.open(key, C.canonical(env), OWNER_PIN, BROKER_KEY, broker, self.state)
        self.addCleanup(gate.close)
        broker.journal_path = os.path.join(gate.dir.path, G.JOURNAL_NAME)
        return gate, broker

    def alert(self, fn, code):
        with self.assertRaises(G.OwnerAlert) as e:
            fn()
        self.assertEqual(e.exception.code, code)
        return e.exception


class RoundTrip(GateCase):
    def test_launch_receipt_output_gap_stop(self):
        gate, broker = self.gate()
        res = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(res["decision"], {"action": "send"})
        self.assertIsNone(res["launch"]["prior_receipt"])
        ok1 = {"verdict": "ok", "code": None, "at_sequence": None, "head": 1, "send_stop": False}
        self.assertEqual(res["answer"]["verdict"], ok1)                 # the reply was checked before it came back
        self.assertEqual(res["answer"]["receipts"], broker.ledger[:1])
        self.assertEqual(gate.verify(res["answer"]["receipts"]), ok1)   # and checking it again is an idempotent read
        out = gate.output("att-1", "intent-1-image-1")
        self.assertEqual(out["body"], broker.bodies[("att-1", "intent-1-image-1")])
        self.assertEqual(out["output"], dict(broker.ledger[0]["outputs"][0], body_b64=base64.b64encode(out["body"]).decode()))
        # a receipt the broker withheld is caught up from the history while the next launch's reply is checked
        broker.withhold = 1
        res2 = gate.launch(**launch_args("att-2", "intent-2"))
        self.assertEqual(res2["launch"]["prior_receipt"], {"sequence": 1, "sha256": C.record_digest(broker.ledger[0])})
        self.assertEqual(res2["answer"]["receipts"], [])
        res3 = gate.launch(**launch_args("att-3", "intent-3"))
        self.assertEqual(res3["answer"]["verdict"]["head"], 3)
        self.assertEqual(gate.state()["head"]["sequence"], 3)
        # bytes that do not match: the gate stops, sends the stop itself and alerts; the broker acknowledges it
        broker.serve[("att-3", "intent-3-image-1")] = b"other"
        n = len(broker.sent)
        a = self.alert(lambda: gate.output("att-3", "intent-3-image-1"), "OUTPUT_MISMATCH")
        self.assertEqual((a.verdict["at_sequence"], a.verdict["head"], a.sent, a.acknowledged), (None, 3, True, True))
        self.assertEqual([(r["code"], r["at_sequence"]) for r in broker.stops], [("OUTPUT_MISMATCH", None)])
        self.assertEqual(a.stop, broker.stops[0])
        st = gate.state()
        self.assertEqual((st["qargi_stop"], st["head"]["sequence"], st["envelope_state"]), (None, 4, "stopped"))
        self.assertIsNone(gate.stop_request())
        self.assertIsNone(gate.send_stop())
        with self.assertRaises(G.GateError) as e:
            gate.launch(**launch_args("att-4", "intent-4"))
        self.assertEqual((e.exception.code, len(broker.sent)), ("ENVELOPE_STOPPED", n))
        # a fresh gate over the same state sees the same chain
        gate2 = G.Gate.open(gate.key, gate.envelope, OWNER_PIN, BROKER_KEY, broker, self.state)
        self.addCleanup(gate2.close)
        self.assertEqual(gate2.state()["head"]["sequence"], 4)
        self.assertEqual(sorted(gate2.journal.entries()), ["att-1", "att-2", "att-3"])

    def test_status_catches_up(self):
        gate, broker = self.gate()
        broker.withhold = 2
        gate.launch(**launch_args("att-1", "intent-1"))
        gate.launch(**launch_args("att-2", "intent-2"))
        ans = gate.status("att-2")
        self.assertEqual((ans["verdict"]["head"], ans["receipts"]), (2, broker.ledger))
        self.assertEqual(gate.verify(ans["receipts"])["head"], 2)

    def test_an_unreachable_broker_and_the_identical_retransmission(self):
        gate, broker = self.gate()
        broker.down = True
        res = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(res["decision"]["action"], "pending")
        self.assertEqual(broker.sent, [])
        entry = gate.journal.entries()["att-1"]
        self.assertEqual(entry["launch_sha256"], C.record_digest(res["launch"]))
        broker.down = False
        again = gate.retransmit("att-1")
        self.assertEqual(broker.sent, [C.canonical(res["launch"])])
        self.assertEqual(again["decision"], {"action": "send"})
        self.assertEqual(again["answer"]["verdict"]["verdict"], "ok")
        with self.assertRaises(G.GateError) as e:
            gate.retransmit("att-9")
        self.assertEqual(e.exception.code, "ATTEMPT_UNKNOWN")

    def test_history_while_the_broker_is_down_waits(self):
        """A gap the history cannot fill now is journaled: it refuses launch, retransmission and output, in this process and the next,
        until the history fills it."""
        gate, broker = self.gate()
        broker.withhold = 1
        gate.launch(**launch_args("att-1", "intent-1"))
        broker.history_down = True
        res = gate.launch(**launch_args("att-2", "intent-2"))
        v = res["answer"]["verdict"]
        self.assertEqual((v["verdict"], v["send_stop"], v["head"], res["answer"]["receipts"]), ("pending", False, None, []))
        self.assertEqual(gate.state()["catch_up"], 2)
        self.assertIsNone(gate.state()["qargi_stop"])
        n = len(broker.sent)
        for fn in (lambda: gate.launch(**launch_args("att-3", "intent-3")), lambda: gate.retransmit("att-2"),
                   lambda: gate.output("att-1", "intent-1-image-1")):
            with self.assertRaises(G.GateError) as e:
                fn()
            self.assertEqual(e.exception.code, G.CATCH_UP_REQUIRED)
        self.assertEqual((len(broker.sent), broker.outputs), (n, []))
        gate2 = G.Gate.open(gate.key, gate.envelope, OWNER_PIN, BROKER_KEY, broker, self.state)
        self.addCleanup(gate2.close)
        self.assertEqual(gate2.state()["catch_up"], 2)
        self.assertEqual(gate2.verify([])["verdict"], "pending")        # still down: still waiting, no stop
        broker.history_down = False
        self.assertEqual(gate2.verify([])["head"], 2)
        self.assertIsNone(gate.state()["catch_up"])
        self.assertEqual(gate.launch(**launch_args("att-3", "intent-3"))["answer"]["verdict"]["head"], 3)

    def test_a_receipt_for_an_attempt_not_journaled_is_an_intent_mismatch(self):
        gate, broker = self.gate()
        broker.journal_path = None
        launch = G.build_launch(gate.key, gate.envelope, **launch_args("att-x", "intent-x"))
        r = broker.launch(launch)["receipts"]
        a = self.alert(lambda: gate.verify(r), "INTENT_MISMATCH")
        self.assertEqual((a.verdict["at_sequence"], a.verdict["head"]), (1, None))
        self.assertEqual([(s["code"], s["at_sequence"]) for s in broker.stops], [("INTENT_MISMATCH", 1)])


class Replies(GateCase):
    """No receipt or byte reaches the caller before the checks pass; a failure sends the stop and alerts the owner."""

    def test_a_launch_reply_with_a_receipt_the_broker_did_not_sign(self):
        gate, broker = self.gate()
        real = broker._append

        def forged(**kw):
            r = real(**kw)
            broker.ledger[-1] = C.sign_ed(r, SEED["rogue"])
            return broker.ledger[-1]
        broker._append = forged
        a = self.alert(lambda: gate.launch(**launch_args("att-1", "intent-1")), "RECEIPT_BAD_SIGNATURE")
        self.assertEqual((a.verdict["at_sequence"], a.stop["code"], a.stop["at_sequence"], a.sent), (1, "RECEIPT_BAD_SIGNATURE", 1, True))
        self.assertEqual([s["code"] for s in broker.stops], ["RECEIPT_BAD_SIGNATURE"])
        self.assertFalse(a.acknowledged)                # the broker's stop receipt is not signed by its pinned key either
        self.assertEqual(gate.state()["qargi_stop"]["code"], "RECEIPT_BAD_SIGNATURE")
        self.assertIn("att-1", gate.journal.entries())

    def test_a_status_reply_is_checked_before_it_is_returned(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        other = C.sign_ed(dict(broker.ledger[0], time="2026-12-09T10:00:09Z"), SEED["broker"])
        broker.status = lambda record: {"answer": "receipt", "receipts": [other]}
        self.alert(lambda: gate.status("att-1"), "RECEIPT_FORK")
        self.assertEqual([s["code"] for s in broker.stops], ["RECEIPT_FORK"])

    def test_output_of_another_slot_or_a_malformed_answer(self):
        for answer in ({"answer": "output", "output": {"slot": "intent-1-image-9", "body_b64": ""}}, {"answer": "output"}, "x",
                       {"answer": "output", "output": {"slot": "intent-1-image-1", "body_b64": 7}}):
            with self.subTest(answer=repr(answer)[:40]):
                self.tmp = tempfile.mkdtemp(prefix="render.", dir=self.tmp)
                self.state = os.path.join(self.tmp, "state")
                gate, broker = self.gate()
                gate.launch(**launch_args("att-1", "intent-1"))
                broker.output = lambda record, answer=answer: answer
                self.alert(lambda: gate.output("att-1", "intent-1-image-1"), "OUTPUT_MISMATCH")

    def test_an_unsigned_error_is_passed_on_without_bytes(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        broker.output = lambda record: {"answer": "error", "code": "OUTPUT_DAMAGED", "output": {"body_b64": "AAAA"}}
        self.assertEqual(gate.output("att-1", "intent-1-image-1"), {"answer": "error", "code": "OUTPUT_DAMAGED"})

    def test_a_slot_no_verified_receipt_publishes_is_not_asked_for(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        for attempt, slot in (("att-1", "intent-1-image-2"), ("att-2", "intent-1-image-1")):
            with self.assertRaises(G.GateError) as e:
                gate.output(attempt, slot)
            self.assertEqual(e.exception.code, "OUTPUT_UNKNOWN")
        self.assertEqual(broker.outputs, [])

    def test_the_base64_length_is_bounded_by_the_signed_size_before_decoding(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        broker.serve[("att-1", "intent-1-image-1")] = b"\x00" * 3000
        decoded = []
        real = C.b64decode_strict

        def spy(text):
            decoded.append(len(text))
            return real(text)
        C.b64decode_strict = spy
        try:
            self.alert(lambda: gate.output("att-1", "intent-1-image-1"), "OUTPUT_MISMATCH")
        finally:
            C.b64decode_strict = real
        self.assertNotIn(4000, decoded)

    def test_a_stop_the_broker_cannot_receive_is_kept_and_refuses_sending(self):
        gate, broker = self.gate()
        broker.down = True
        gate.launch(**launch_args("att-1", "intent-1"))                 # journaled, not delivered
        broker.down = False
        broker.withhold = 1
        gate.launch(**launch_args("att-2", "intent-2"))
        gate.launch(**launch_args("att-3", "intent-3"))
        broker.stop_down = True
        bad = [{"attempt_id": "att-3", "slot": "intent-3-image-1", "body_b64": base64.b64encode(b"other").decode()}]
        a = self.alert(lambda: gate.verify([], bad), "OUTPUT_MISMATCH")
        self.assertEqual((a.sent, a.acknowledged, broker.stops), (False, False, []))
        n = len(broker.sent)
        for fn in (lambda: gate.launch(**launch_args("att-4", "intent-4")), lambda: gate.retransmit("att-1")):
            with self.assertRaises(G.GateError) as e:
                fn()
            self.assertEqual(e.exception.code, G.LAUNCH_REFUSED)
        self.assertEqual(len(broker.sent), n)
        stop = gate.stop_request()
        self.assertEqual((stop["code"], stop["at_sequence"]), ("OUTPUT_MISMATCH", None))
        self.assertTrue(C.verify_ed(stop, gate.key.public))
        # the same failure again is the same obligation, not a second stop
        self.alert(lambda: gate.verify([], bad), "OUTPUT_MISMATCH")
        self.assertEqual(len(gate.journal.read().stops), 1)
        broker.stop_down = False
        out = gate.send_stop()
        self.assertEqual((out["sent"], out["acknowledged"]), (True, True))
        self.assertEqual(broker.stops, [stop])                           # the exact record journaled
        self.assertIsNone(gate.state()["qargi_stop"])

    def test_only_a_matching_stop_receipt_acknowledges(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        broker.stop_down = True
        bad = [{"attempt_id": "att-1", "slot": "intent-1-image-1", "body_b64": base64.b64encode(b"other").decode()}]
        self.alert(lambda: gate.verify([], bad), "OUTPUT_MISMATCH")
        broker.stop_down = False
        unrelated = broker.stop(G.build_stop(gate.key, gate.ref, "RECEIPT_FORK", 1))["receipts"]
        self.assertEqual(gate.verify(unrelated)["verdict"], "stopped-by-broker")
        self.assertEqual(gate.state()["qargi_stop"]["code"], "OUTPUT_MISMATCH")
        self.assertTrue(gate.send_stop()["acknowledged"])
        self.assertIsNone(gate.state()["qargi_stop"])

    def test_sending_holds_the_envelope_lock(self):
        """The checks before a send and the send itself run under the lock another gate process would need to raise a stop."""
        gate, broker = self.gate()
        held = []

        def probe(record):
            fd = os.open(gate.dir.path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                G.fcntl.flock(fd, G.fcntl.LOCK_EX | G.fcntl.LOCK_NB)
                held.append(False)
            except BlockingIOError:
                held.append(True)
            finally:
                os.close(fd)
        broker.on_send = probe
        gate.launch(**launch_args("att-1", "intent-1"))
        broker.down = True
        gate.launch(**launch_args("att-2", "intent-2"))
        broker.down = False
        gate.retransmit("att-2")
        self.assertEqual(held, [True, True])


class Durability(GateCase):
    """A journal line is sent only once it is durable and committed."""

    def fsyncs(self, fail_on=None):
        """Record the path of every fsync; FAIL_ON(path) -> True makes that one fail."""
        calls, real = [], os.fsync

        def spy(fd):
            path = os.readlink("/proc/self/fd/%d" % fd)
            calls.append(path)
            if fail_on and fail_on(path):
                raise OSError(5, "Input/output error")
            return real(fd)
        G.os.fsync = spy
        self.addCleanup(setattr, G.os, "fsync", real)
        return calls

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "no /proc")
    def test_a_failed_fsync_leaves_no_line_and_refuses_further_use(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        path = os.path.join(gate.dir.path, G.JOURNAL_NAME)
        with open(path, "rb") as f:
            before = f.read()
        failed = []
        self.fsyncs(lambda p: p == path and not failed and not failed.append(1))
        with self.assertRaises(G.GateError) as e:
            gate.launch(**launch_args("att-2", "intent-2"))
        self.assertEqual(e.exception.code, G.STATE_UNSYNCED)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)                          # the line was cut off again
        self.assertEqual(len(broker.sent), 1)
        for fn in (lambda: gate.launch(**launch_args("att-2", "intent-2")), lambda: gate.retransmit("att-1"), gate.state):
            with self.assertRaises(G.GateError) as e:
                fn()
            self.assertEqual(e.exception.code, G.STATE_UNSYNCED)
        gate2 = G.Gate.open(gate.key, gate.envelope, OWNER_PIN, BROKER_KEY, broker, self.state)
        self.addCleanup(gate2.close)
        self.assertEqual(sorted(gate2.journal.entries()), ["att-1"])
        gate2.launch(**launch_args("att-2", "intent-2"))
        self.assertEqual(len(broker.sent), 2)

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "no /proc")
    def test_a_line_not_committed_is_made_durable_before_it_is_sent(self):
        gate, broker = self.gate()
        real = G.Journal._write_head
        G.Journal._write_head = lambda self, count, head: (_ for _ in ()).throw(OSError(28, "No space left on device"))
        try:
            with self.assertRaises(OSError):
                gate.launch(**launch_args("att-1", "intent-1"))
        finally:
            G.Journal._write_head = real
        self.assertEqual(broker.sent, [])
        view = gate.journal.read()
        self.assertEqual((len(view.lines), view.count), (1, 0))       # written, not committed
        path = os.path.join(gate.dir.path, G.JOURNAL_NAME)
        events = self.fsyncs()
        broker.on_send = lambda record: events.append("sent")
        gate.retransmit("att-1")
        self.assertIn(path, events)
        self.assertLess(events.index(path), events.index("sent"))
        view = gate.journal.read()
        self.assertEqual(view.count, len(view.lines))

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "no /proc")
    def test_the_same_launch_again_is_made_durable_before_it_is_returned(self):
        gate, broker = self.gate()
        launch = G.build_launch(gate.key, gate.envelope, **launch_args("att-1", "intent-1"))
        real = G.Journal._write_head
        G.Journal._write_head = lambda self, count, head: (_ for _ in ()).throw(OSError(28, "No space left on device"))
        try:
            with self.assertRaises(OSError):
                gate.journal.record(launch)
        finally:
            G.Journal._write_head = real
        calls = self.fsyncs()
        gate.journal.record(launch)
        self.assertIn(os.path.join(gate.dir.path, G.JOURNAL_NAME), calls)
        self.assertEqual(gate.journal.read().count, 1)



# =============================================================================================== the journal

class JournalFile(Tmp):
    def setUp(self):
        super().setUp()
        self.key = G.GateKey.from_seed(SEED["gate"])
        self.broker = FakeBroker(ENVELOPE)
        self.g = G.Gate.open(self.key, ENVELOPE, OWNER_PIN, BROKER_KEY, self.broker, self.state)
        self.addCleanup(self.g.close)
        self.path = os.path.join(self.g.dir.path, G.JOURNAL_NAME)
        self.launches = [G.build_launch(self.key, ENVELOPE, **launch_args("att-%d" % i, "intent-%d" % i)) for i in (1, 2, 3)]
        for launch in self.launches:
            self.g.journal.record(launch)

    def read(self):
        with open(self.path, "rb") as f:
            return f.read()

    def write(self, data):
        with open(self.path, "wb") as f:
            f.write(data)

    def corrupt(self, data):
        if data is None:
            os.unlink(self.path)
        else:
            self.write(data)
        self.refused(G.JOURNAL_CORRUPT)

    def refused(self, code):
        for fn in (self.g.journal.entries, lambda: self.g.verify([]), lambda: self.g.journal.record(self.launches[0]),
                   lambda: self.g.retransmit("att-1"), self.g.state):
            with self.assertRaises(G.GateError) as e:
                fn()
            self.assertEqual(e.exception.code, code)
        n = len(self.broker.sent)
        with self.assertRaises(G.GateError):
            self.g.launch(**launch_args("att-9", "intent-9"))
        self.assertEqual(len(self.broker.sent), n)            # nothing is sent on a journal that does not read

    def commit_to(self, count, head):
        """journal.head as the gate writes it, committing COUNT lines ending in HEAD."""
        p = os.path.join(self.g.dir.path, G.JOURNAL_HEAD_NAME)
        with open(p, "wb") as f:
            f.write(C.canonical({"format": G.JOURNAL_HEAD_FORMAT, "envelope": self.g.ref, "count": count, "head": head}))

    def test_lines_and_their_chain(self):
        lines = self.read().split(b"\n")
        self.assertEqual(lines[-1], b"")
        recs = [C.parse_record(line) for line in lines[:-1]]
        self.assertEqual([r["seq"] for r in recs], [1, 2, 3])
        self.assertEqual([r["prev"] for r in recs], [None, C.record_digest(recs[0]), C.record_digest(recs[1])])
        e = recs[0]["entry"]
        self.assertEqual({k: e[k] for k in ("attempt_id", "intent_id", "launch_sha256", "request_sha256", "generator_sha256")},
                         {"attempt_id": "att-1", "intent_id": "intent-1", "launch_sha256": C.record_digest(self.launches[0]),
                          "request_sha256": self.launches[0]["request"]["sha256"],
                          "generator_sha256": ENVELOPE["generator"]["pack_sha256"]})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(sorted(self.g.journal.entries()), ["att-1", "att-2", "att-3"])

    def test_the_same_launch_again_changes_nothing_and_another_conflicts(self):
        before = self.read()
        self.g.journal.record(self.launches[1])
        self.assertEqual(self.read(), before)
        other = G.build_launch(self.key, ENVELOPE, **dict(launch_args("att-2", "intent-2"), issued_at="2026-12-09T10:00:01Z"))
        with self.assertRaises(G.GateError) as e:
            self.g.journal.record(other)
        self.assertEqual(e.exception.code, G.JOURNAL_CONFLICT)
        self.assertEqual(self.read(), before)
        foreign = dict(self.launches[0], envelope={"id": "renv-x", "sha256": "sha256:" + "b" * 64})
        with self.assertRaises(G.GateError) as e:
            self.g.journal.record(foreign)
        self.assertEqual(e.exception.code, "ENVELOPE_DIGEST_MISMATCH")

    def test_a_torn_last_line(self):
        self.corrupt(self.read()[:-1])

    def test_a_truncated_line(self):
        self.corrupt(self.read()[:-200] + b"\n")

    def test_a_line_removed(self):
        lines = self.read().split(b"\n")
        self.corrupt(b"\n".join([lines[0], lines[2], b""]))

    def test_the_last_line_removed(self):
        lines = self.read().split(b"\n")
        self.corrupt(b"\n".join(lines[:2] + [b""]))

    def test_every_line_removed(self):
        self.corrupt(b"")

    def test_a_missing_journal(self):
        self.corrupt(None)

    def test_a_missing_or_damaged_commitment(self):
        p = os.path.join(self.g.dir.path, G.JOURNAL_HEAD_NAME)
        with open(p, "rb") as f:
            data = f.read()
        for damaged in (data[:-1], data.replace(b'"count":3', b'"count":0'), C.canonical(dict(C.parse_record(data), count=4))):
            with open(p, "wb") as f:
                f.write(damaged)
            self.refused(G.JOURNAL_CORRUPT)
        os.unlink(p)
        self.refused(G.JOURNAL_CORRUPT)

    def test_a_launch_whose_signature_is_damaged(self):
        """The commitment agrees with the damaged line, and the entry's digests with its launch (the record digest leaves the signature
        out): only the launch's own signature shows the damage."""
        lines = self.read().split(b"\n")
        rec = C.parse_record(lines[2])
        sig = rec["entry"]["launch"]["signature"]
        raw = bytearray(base64.b64decode(sig["value"]))
        raw[40] ^= 1
        sig["value"] = base64.b64encode(bytes(raw)).decode()
        self.write(b"\n".join(lines[:2] + [C.canonical(rec), b""]))
        self.commit_to(3, C.record_digest(rec))
        self.refused(G.JOURNAL_CORRUPT)

    def test_a_line_written_but_not_committed(self):
        """A crash between the journal's fsync and its commitment: the line is read (its launch may be retransmitted), and the next write
        makes it durable and commits it."""
        lines = self.read().split(b"\n")
        self.commit_to(2, C.record_digest(C.parse_record(lines[1])))
        view = self.g.journal.read()
        self.assertEqual((sorted(view.entries), view.count), (["att-1", "att-2", "att-3"], 2))
        self.g.journal.commit()
        self.assertEqual(self.g.journal.read().count, 3)

    def test_a_launch_not_signed_by_the_gate_is_not_journaled(self):
        rogue = C.sign_ed(G.build_launch(self.key, ENVELOPE, **launch_args("att-8", "intent-8")), SEED["rogue"])
        with self.assertRaises(G.GateError) as e:
            self.g.journal.record(rogue)
        self.assertEqual(e.exception.code, "MALFORMED")
        self.assertNotIn("att-8", self.g.journal.entries())

    def test_a_journal_with_a_second_name(self):
        os.link(self.path, os.path.join(self.tmp, "second-name"))
        self.refused(G.STATE_UNSAFE)

    def test_lines_reordered(self):
        lines = self.read().split(b"\n")
        self.corrupt(b"\n".join([lines[1], lines[0], lines[2], b""]))

    def test_an_entry_that_does_not_match_its_launch(self):
        lines = self.read().split(b"\n")
        rec = C.parse_record(lines[0])
        rec["entry"]["intent_id"] = "intent-other"
        self.corrupt(b"\n".join([C.canonical(rec)] + lines[1:]))

    def test_a_line_not_in_canonical_form(self):
        lines = self.read().split(b"\n")
        self.corrupt(b"\n".join([json.dumps(C.parse_record(lines[0])).encode()] + lines[1:]))

    def test_bytes_that_do_not_parse(self):
        self.corrupt(self.read().replace(b'"seq":2', b'"seq":2.0'))
        self.corrupt(b"\x00" + self.read()[1:])

    def test_an_attempt_twice(self):
        lines = self.read().split(b"\n")
        rec = C.parse_record(lines[2])
        rec["entry"] = C.parse_record(lines[0])["entry"]
        self.corrupt(b"\n".join(lines[:2] + [C.canonical(rec), b""]))

    def test_a_journal_that_is_a_link_or_open_to_others(self):
        data = self.read()
        os.chmod(self.path, 0o644)
        with self.assertRaises(G.GateError) as e:
            self.g.journal.entries()
        self.assertEqual(e.exception.code, G.STATE_UNSAFE)
        os.unlink(self.path)
        real = os.path.join(self.tmp, "real")
        with open(real, "wb") as f:
            f.write(data)
        os.chmod(real, 0o600)
        os.symlink(real, self.path)
        with self.assertRaises(G.GateError) as e:
            self.g.journal.record(self.launches[0])
        self.assertEqual(e.exception.code, G.STATE_UNSAFE)
        os.unlink(self.path)
        os.mkfifo(self.path, 0o600)
        with self.assertRaises(G.GateError) as e:
            self.g.journal.entries()
        self.assertEqual(e.exception.code, G.STATE_UNSAFE)


# =============================================================================================== the held chain on disk

class HeldFile(Tmp):
    def setUp(self):
        super().setUp()
        self.key = G.GateKey.from_seed(SEED["gate"])
        self.broker = FakeBroker(ENVELOPE)
        self.g = G.Gate.open(self.key, ENVELOPE, OWNER_PIN, BROKER_KEY, self.broker, self.state)
        self.addCleanup(self.g.close)
        for i in (1, 2, 3):
            self.g.verify(self.g.launch(**launch_args("att-%d" % i, "intent-%d" % i))["answer"]["receipts"])
        self.path = os.path.join(self.g.dir.path, G.HELD_NAME)
        with open(self.path, "rb") as f:
            self.data = f.read()

    def damaged(self, data):
        if data is None:
            os.unlink(self.path)
        else:
            with open(self.path, "wb") as f:
                f.write(data)
        for fn in (self.g.state, lambda: self.g.verify([]), lambda: self.g.launch(**launch_args("att-9", "intent-9"))):
            with self.assertRaises(G.GateError) as e:
                fn()
            self.assertEqual(e.exception.code, G.STATE_CORRUPT)

    def rec(self):
        return C.parse_record(self.data)

    def test_written_whole(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(self.g.dir.path)), [G.HELD_NAME, G.JOURNAL_HEAD_NAME, G.JOURNAL_NAME])
        self.assertEqual(C.parse_record(self.data)["receipts"], self.broker.ledger)

    def test_truncated(self):
        self.damaged(self.data[:-10])

    def test_an_earlier_receipt_changed(self):
        rec = self.rec()
        rec["receipts"][0]["time"] = "2026-12-09T10:00:01Z"
        self.damaged(C.canonical(rec))

    def test_the_head_receipt_changed(self):
        rec = self.rec()
        rec["receipts"][2]["time"] = "2026-12-09T10:00:01Z"
        self.damaged(C.canonical(rec))

    def test_a_receipt_removed(self):
        rec = self.rec()
        del rec["receipts"][1]
        self.damaged(C.canonical(rec))

    def test_another_envelope_or_broker(self):
        self.damaged(C.canonical(dict(self.rec(), envelope={"id": "renv-x", "sha256": "sha256:" + "c" * 64})))
        self.damaged(C.canonical(dict(self.rec(), broker_key_id=KEYS["ed25519"]["keys"]["rogue"]["key_id"])))

    def test_not_canonical(self):
        self.damaged(json.dumps(self.rec()).encode())

    def test_a_malformed_receipt(self):
        rec = self.rec()
        rec["receipts"][2]["units"]["reserved"] = "0"
        self.damaged(C.canonical(rec))

    def test_missing(self):
        self.damaged(None)

    def test_an_earlier_receipt_signature_damaged(self):
        """The chain of record digests leaves signatures out: every receipt's own signature is checked."""
        rec = self.rec()
        sig = rec["receipts"][0]["signature"]
        raw = bytearray(base64.b64decode(sig["value"]))
        raw[3] ^= 1
        sig["value"] = base64.b64encode(bytes(raw)).decode()
        self.damaged(C.canonical(rec))

    def test_a_receipt_the_journal_does_not_hold(self):
        state = os.path.join(self.tmp, "fresh")
        g = G.Gate.open(self.key, ENVELOPE, OWNER_PIN, BROKER_KEY, self.broker, state)
        self.addCleanup(g.close)
        stray = receipt(g.ref, 1, None, launch=G.build_launch(self.key, ENVELOPE, **launch_args("att-x", "intent-x")))
        with open(os.path.join(g.dir.path, G.HELD_NAME), "wb") as f:
            f.write(C.canonical({"format": G.HELD_FORMAT, "envelope": g.ref, "broker_key_id": BROKER_KEY["key_id"], "receipts": [stray]}))
        for fn in (g.state, lambda: g.verify([]), lambda: g.launch(**launch_args("att-9", "intent-9"))):
            with self.assertRaises(G.GateError) as e:
                fn()
            self.assertEqual(e.exception.code, G.STATE_CORRUPT)

    def test_an_older_copy_is_caught_up_from_the_history(self):
        """A held chain restored from an older copy reads, but the journal pins the head the gate had verified: launch waits until the
        history brings the chain back to it."""
        rec = self.rec()
        rec["receipts"] = rec["receipts"][:1]
        with open(self.path, "wb") as f:
            f.write(C.canonical(rec))
        st = self.g.state()
        self.assertEqual((st["head"]["sequence"], st["catch_up"]), (1, 3))
        n = len(self.broker.sent)
        with self.assertRaises(G.GateError) as e:
            self.g.launch(**launch_args("att-9", "intent-9"))
        self.assertEqual((e.exception.code, len(self.broker.sent)), (G.CATCH_UP_REQUIRED, n))
        self.assertEqual(self.g.verify([])["head"], 3)
        self.assertIsNone(self.g.state()["catch_up"])

    def test_an_older_copy_and_a_history_that_differs(self):
        rec = self.rec()
        rec["receipts"] = rec["receipts"][:1]
        with open(self.path, "wb") as f:
            f.write(C.canonical(rec))
        self.broker.ledger[2] = C.sign_ed(dict(self.broker.ledger[2], time="2026-12-09T10:00:09Z"), SEED["broker"])
        with self.assertRaises(G.OwnerAlert) as e:
            self.g.verify([])
        self.assertEqual((e.exception.code, e.exception.verdict["at_sequence"]), ("RECEIPT_FORK", 3))

    def test_another_journal_pin(self):
        rec = self.rec()
        r3 = C.sign_ed(dict(rec["receipts"][2], time="2026-12-09T10:00:09Z"), SEED["broker"])
        rec["receipts"][2] = r3
        self.damaged(C.canonical(rec))


if __name__ == "__main__":
    unittest.main()
