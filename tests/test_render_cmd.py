#!/usr/bin/env python3
"""The render gate reached through its broker command (lib/render_adapter.py), with the fake broker of tests/fixtures/render-broker-fake.

  the answers             render.owner and render.broker as project validate judges them, and the configuration a verb reads from them
  the command adapter     the argv run with no shell, in a fixed small environment, with the signed request's canonical bytes on its standard
                          input; a command that exits non-zero, runs past its timeout (its process group killed) or writes more than the bound
                          is the broker unreachable: the launch stays journaled and its identical bytes are sent again later; an answer that
                          is not strict JSON is refused by the gate's checks (a stop and an owner alert)
  a round trip            a launch through the command, its receipt verified, a gap filled from the history, a fork, a signed refusal

Offline; a scratch home. Run: python3 tests/test_render_cmd.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import base64, hashlib, json, os, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import render_codec as C  # noqa: E402
import render_gate as G  # noqa: E402
import render_adapter as A  # noqa: E402

VEC = os.path.join(HERE, "fixtures", "render-broker", "vectors")
FAKE = os.path.join(HERE, "fixtures", "render-broker-fake", "fake_broker.py")


def load(rel):
    with open(os.path.join(VEC, rel), encoding="utf-8") as f:
        return json.load(f)


KEYS = load("common/keys.json")
SIGS = load("common/signatures.json")
OWNER_PIN = SIGS["owner_pin"]
ENVELOPE = next(c["record"] for c in SIGS["checks"] if c["name"] == "envelope-owner")
LAUNCH = next(c["record"] for c in SIGS["checks"] if c["name"] == "launch-gate")
BROKER = KEYS["ed25519"]["keys"]["broker"]
BROKER_LINE = C.ssh_public_line(base64.b64decode(BROKER["public"]), "fake-broker")
ROGUE_LINE = C.ssh_public_line(base64.b64decode(KEYS["ed25519"]["keys"]["rogue"]["public"]), "rogue")
with open(os.path.join(VEC, "common", KEYS["owner"]["private_key_file"])) as _f:
    OWNER_SEED = C.openssh_private_seed(_f.read())
OWNER = {"principal": OWNER_PIN["principal"], "fingerprint": OWNER_PIN["key_id"]}


def sstr(b):
    return len(b).to_bytes(4, "big") + b


def sshsig(seed, namespace, message):
    """A test-only SSHSIG signer (the gate never signs as the owner), byte-identical to `ssh-keygen -Y sign` for Ed25519."""
    public = C.ed25519_public(seed)
    ns = namespace.encode()
    h = hashlib.sha512(message).digest()
    sig = C.ed25519_sign(seed, b"SSHSIG" + sstr(ns) + sstr(b"") + sstr(b"sha512") + sstr(h))
    blob = (b"SSHSIG" + (1).to_bytes(4, "big") + sstr(C.ssh_public_blob(public)) + sstr(ns) + sstr(b"") + sstr(b"sha512")
            + sstr(sstr(b"ssh-ed25519") + sstr(sig)))
    text = base64.b64encode(blob).decode()
    return ("-----BEGIN SSH SIGNATURE-----\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70))
            + "\n-----END SSH SIGNATURE-----\n")


def owner_signed(record, namespace="render-envelope"):
    body = C.unsigned(record)
    return dict(body, signature={"alg": "sshsig", "namespace": namespace, "principal": OWNER_PIN["principal"], "key_id": OWNER_PIN["key_id"],
                                 "value": sshsig(OWNER_SEED, namespace, C.canonical(body))})


def envelope_for(key, **changes):
    """The vector envelope, for the gate key KEY, valid from 2020 to 2099, with CHANGES, signed by the test owner key."""
    rec = dict(C.unsigned(ENVELOPE), gate_key=key.envelope_member(), not_before="2020-01-01T00:00:00Z", expires_at="2099-01-01T00:00:00Z")
    rec.update(changes)
    return owner_signed(rec)


def broker_answer(command, timeout=None):
    b = {"key": BROKER_LINE, "command": command}
    if timeout is not None:
        b["timeout_seconds"] = timeout
    return b


class Answers(unittest.TestCase):
    """render.owner and render.broker: what project validate says of them, and the configuration a verb reads."""

    def test_good_answers(self):
        self.assertEqual(A.problems(None), [])
        self.assertEqual(A.problems({"owner": OWNER, "broker": broker_answer(["/usr/bin/true"], 5)}), [])
        cfg = A.config_of({"render": {"owner": OWNER, "broker": broker_answer(["/usr/bin/true", "--x"])}}, "acme")
        self.assertEqual(cfg.owner_pin, {"principal": OWNER_PIN["principal"], "key_id": OWNER_PIN["key_id"]})
        self.assertEqual(cfg.broker_key, {"key_id": BROKER["key_id"], "public": BROKER["public"]})
        self.assertEqual((cfg.command, cfg.timeout), (["/usr/bin/true", "--x"], A.DEFAULT_SECONDS))

    def test_each_problem(self):
        cases = [
            ("not an object", "render: an object"),
            ({"owner": OWNER, "extra": 1}, "render: an object"),
            ({"owner": {"principal": "x"}}, "render.owner: an object"),
            ({"owner": dict(OWNER, principal="a b")}, "render.owner.principal"),
            ({"owner": dict(OWNER, fingerprint="MD5:00")}, "render.owner.fingerprint"),
            ({"broker": {"key": BROKER_LINE}}, "render.broker: an object"),
            ({"broker": dict(broker_answer(["/bin/true"]), extra=1)}, "render.broker: an object"),
            ({"broker": dict(broker_answer(["/bin/true"]), key="ssh-rsa AAAA x")}, "render.broker.key"),
            ({"broker": dict(broker_answer(["/bin/true"]), key=BROKER_LINE + "\nssh-ed25519 x")}, "render.broker.key"),
            ({"broker": broker_answer([])}, "render.broker.command"),
            ({"broker": broker_answer("/bin/true")}, "render.broker.command"),
            ({"broker": broker_answer(["/bin/true", ""])}, "render.broker.command"),
            ({"broker": broker_answer(["true"])}, "absolute path"),
            ({"broker": broker_answer(["/bin/true"], 0)}, "render.broker.timeout_seconds"),
            ({"broker": broker_answer(["/bin/true"], 3601)}, "render.broker.timeout_seconds"),
            ({"broker": broker_answer(["/bin/true"], True)}, "render.broker.timeout_seconds"),
        ]
        for value, want in cases:
            got = A.problems(value)
            self.assertTrue(got and any(want in p for p in got), "%r: %r" % (value, got))

    def test_a_small_order_broker_key_is_refused(self):
        line = C.ssh_public_line(bytes(32), "zero")                   # the identity point: of small order
        self.assertTrue(any("render.broker.key" in p for p in A.problems({"broker": dict(broker_answer(["/bin/true"]), key=line)})))

    def test_a_verb_names_the_answer_to_set(self):
        for answers, want in (({}, "has no render.owner answer"), ({"render": {"owner": OWNER}}, "has no render.broker answer"),
                              ({"render": {"owner": "x"}}, "are not usable")):
            with self.assertRaises(A.ConfigError) as e:
                A.config_of(answers, "acme")
            self.assertIn(want, str(e.exception))
        self.assertIsNone(A.config_of({"render": {"owner": OWNER}}, "acme", need_broker=False).broker_key)

    def test_project_validate_reads_them(self):
        """lib/project.sh validate reports the render answers' problems (and accepts good ones)."""
        conf = tempfile.mkdtemp()
        tool = os.path.join(ROOT, "lib", "project.sh")
        env = dict(os.environ, QARGI_CONF=conf)
        out = subprocess.run(["bash", tool, "template", "acme"], capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        answers = json.loads(out.stdout)
        answers["repo"] = dict(answers.get("repo") or {}, path=conf)
        for render, rc, want in (({"owner": OWNER, "broker": broker_answer(["/usr/bin/true"])}, None, None),
                                 ({"owner": dict(OWNER, fingerprint="nope")}, 1, "render.owner.fingerprint"),
                                 ({"broker": broker_answer(["relative"])}, 1, "render.broker.command")):
            path = os.path.join(conf, "answers.json")
            with open(path, "w") as f:
                json.dump(dict(answers, render=render), f)
            r = subprocess.run(["bash", tool, "validate", path], capture_output=True, text=True, env=env)
            if want is None:
                self.assertNotIn("render", r.stdout + r.stderr, r.stdout)
            else:
                self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
                self.assertIn(want, r.stdout + r.stderr)


class Fake:
    """The fake broker's state file for one test: MODES, the envelope it answers for and the gate's state directory."""

    def __init__(self, tmp, envelope, state, modes=(), **more):
        self.path = os.path.join(tmp, "fake.json")
        self.write(dict({"envelope": envelope, "state": state, "modes": list(modes)}, **more))

    def read(self):
        with open(self.path) as f:
            return json.load(f)

    def write(self, st):
        with open(self.path, "w") as f:
            json.dump(st, f)

    def set(self, **kw):
        st = self.read()
        st.update(kw)
        self.write(st)

    def command(self, *extra):
        return [sys.executable, "-I", FAKE, self.path] + list(extra)


def launch_args(attempt, intent, width=1024):
    body = {"prompt": "a small fictional fox under a tree", "width": width, "height": width, "num_images": 1, "output_format": "png"}
    return dict(attempt_id=attempt, intent_id=intent, operation=LAUNCH["operation"], endpoint=LAUNCH["endpoint"], body=body, worst_case_units=1,
                output_slots=[{"slot": intent + "-image-1", "media_types": ["image/png"]}], medium=LAUNCH["medium"])


class Adapter(unittest.TestCase):
    """The command adapter, driven through the gate as a verb drives it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="render.")
        self.state = os.path.join(self.tmp, "state")
        self.key = G.GateKey.load_or_create(self.state)
        self.env = envelope_for(self.key)
        self.fake = Fake(self.tmp, self.env, self.state)
        self.bkey = {"key_id": BROKER["key_id"], "public": BROKER["public"]}

    def gate(self, timeout=30, extra=()):
        broker = A.CommandBroker(self.fake.command(*extra), timeout)
        gate = G.Gate.open(self.key, C.canonical(self.env), OWNER_PIN, self.bkey, broker, self.state)
        self.addCleanup(gate.close)
        return gate, broker

    def test_a_launch_through_the_command(self):
        gate, broker = self.gate(extra=("$HOME", "$(id)", "a b"))
        res = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(res["decision"], {"action": "send"})
        self.assertEqual(res["answer"]["verdict"]["verdict"], "ok")
        st = self.fake.read()
        self.assertEqual(st["requests"], ["render-launch/1"])
        self.assertEqual(st["stdin"], [C.bytes_digest(C.canonical(res["launch"]))])     # the canonical bytes of the signed launch, nothing else
        self.assertEqual(st["argv"], [self.fake.path, "$HOME", "$(id)", "a b"])              # no shell read the argv
        self.assertEqual(st["environ"], A.ENV)                                                # the fixed environment, nothing of the caller's
        self.assertNotIn("journal_missing", st)                                              # the launch was journaled before the broker saw it
        self.assertEqual(res["answer"]["receipts"], st["ledger"])

    def test_an_unreachable_broker_and_the_identical_retransmission(self):
        gate, broker = self.gate()
        self.fake.set(modes=["unreachable"])
        res = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(res["decision"]["action"], "pending")
        self.assertIn("exited 3: fake broker: connection refused", broker.why_last)
        self.assertIn("att-1", gate.journal.entries())
        self.fake.set(modes=[])
        again = gate.retransmit("att-1")
        st = self.fake.read()
        self.assertEqual(again["answer"]["verdict"]["verdict"], "ok")
        self.assertEqual(st["stdin"][0], st["stdin"][1])                                     # the identical signed launch, byte for byte
        self.assertEqual(st["stdin"][1], C.bytes_digest(C.canonical(res["launch"])))

    def test_a_command_past_its_timeout_is_unreachable_and_killed(self):
        gate, broker = self.gate(timeout=1)
        self.fake.set(modes=["slow"], sleep=30)
        t0 = time.monotonic()
        res = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertLess(time.monotonic() - t0, 10)
        self.assertEqual(res["decision"]["action"], "pending")
        self.assertIn("did not answer within 1 seconds", broker.why_last)

    def test_an_answer_over_its_bound_is_unreachable(self):
        gate, broker = self.gate()
        self.fake.set(modes=["flood"])
        res = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(res["decision"]["action"], "pending")
        self.assertIn("more than %d bytes" % C.MAX_WIRE_BYTES, broker.why_last)

    def test_a_command_that_cannot_start_is_unreachable(self):
        broker = A.CommandBroker([os.path.join(self.tmp, "nothing-here")], 5)
        with self.assertRaises(G.BrokerUnreachable):
            broker.status({"format": "render-status/1"})
        self.assertIn("cannot be started", broker.why_last)

    def test_an_answer_that_is_not_strict_json_is_refused_by_the_checks(self):
        gate, broker = self.gate()
        self.fake.set(modes=["garbage"])
        with self.assertRaises(G.OwnerAlert) as e:
            gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(e.exception.code, "RECEIPT_MALFORMED")
        self.assertFalse(e.exception.acknowledged)
        self.assertEqual(gate.state()["qargi_stop"]["code"], "RECEIPT_MALFORMED")

    def test_an_output_answer_has_a_bound_of_its_own(self):
        self.assertEqual(A.OUTPUT_LIMIT, 4 * ((G.MAX_OUTPUT_BYTES + 2) // 3) + C.MAX_WIRE_BYTES)
        self.assertGreater(A.OUTPUT_LIMIT, C.MAX_WIRE_BYTES)


class RoundTrip(Adapter):
    """The fake broker's switches, through the command."""

    def test_a_gap_is_filled_from_the_history(self):
        gate, broker = self.gate()
        self.fake.set(modes=["gap"])
        first = gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(first["answer"]["receipts"], [])
        self.fake.set(modes=[])
        second = gate.launch(**launch_args("att-2", "intent-2"))
        self.assertEqual(second["answer"]["verdict"]["head"], 2)
        self.assertIn("render-receipts/1", self.fake.read()["requests"])
        self.assertEqual(gate.state()["head"]["sequence"], 2)

    def test_a_gap_the_history_cannot_fill_now_waits(self):
        gate, broker = self.gate()
        self.fake.set(modes=["gap"])
        gate.launch(**launch_args("att-1", "intent-1"))
        self.fake.set(modes=["history-down"])
        res = gate.launch(**launch_args("att-2", "intent-2"))
        self.assertEqual(res["answer"]["verdict"]["verdict"], "pending")
        with self.assertRaises(G.GateError) as e:
            gate.launch(**launch_args("att-3", "intent-3"))
        self.assertEqual(e.exception.code, G.CATCH_UP_REQUIRED)

    def test_a_fork_is_an_owner_alert(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        self.fake.set(modes=["fork"])
        with self.assertRaises(G.OwnerAlert) as e:
            gate.status("att-1")
        self.assertEqual((e.exception.code, e.exception.sent, e.exception.acknowledged), ("RECEIPT_FORK", True, True))
        self.assertEqual(self.fake.read()["requests"][-1], "render-stop/1")

    def test_wrong_output_bytes_are_an_owner_alert(self):
        gate, broker = self.gate()
        gate.launch(**launch_args("att-1", "intent-1"))
        self.assertEqual(gate.output("att-1", "intent-1-image-1")["body"][:8], b"\x89PNG\r\n\x1a\n")
        self.fake.set(modes=["wrong-output"])
        with self.assertRaises(G.OwnerAlert) as e:
            gate.output("att-1", "intent-1-image-1")
        self.assertEqual(e.exception.code, "OUTPUT_MISMATCH")

    def test_a_signed_refusal_when_the_cap_is_reached(self):
        gate, broker = self.gate()
        self.fake.set(modes=["refused"])
        res = gate.launch(**launch_args("att-1", "intent-1"))
        r = res["answer"]["receipts"][0]
        self.assertEqual((res["answer"]["verdict"]["verdict"], r["status"], r["code"], r["outputs"]), ("ok", "refused", "CAP_CALLS", []))


if __name__ == "__main__":
    unittest.main()
