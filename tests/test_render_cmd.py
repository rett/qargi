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
import base64, hashlib, json, os, shutil, subprocess, sys, tempfile, unittest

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
        res = gate.launch(**launch_args("att-1", "intent-1"))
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


# =============================================================================================== the verbs (qargi render)

QARGI = os.path.join(ROOT, "bin", "qargi")
BOOK = os.path.join(HERE, "fixtures", "media", "book-good.json")
LIBRARY = {}                    # the pack library seeded once (qargi packs seed --install), copied for each test


def seeded_library():
    if "dir" not in LIBRARY:
        conf = tempfile.mkdtemp(prefix="render-conf.")
        r = subprocess.run([QARGI, "packs", "seed", "--install"], capture_output=True, text=True,
                           env=dict(os.environ, QARGI_CONF=conf, QARGI_STATE=tempfile.mkdtemp(prefix="render-seed.")), cwd=tempfile.gettempdir())
        assert r.returncode == 0, r.stdout + r.stderr
        LIBRARY["dir"] = os.path.join(conf, "packs")
    return LIBRARY["dir"]


def manifest_digest(kind_dir, name):
    import packs_manifest as PM
    fd = os.open(kind_dir, PM.DIR_FLAGS)
    try:
        return "sha256:" + PM.pack_of(fd, "skill", name)["manifest_sha256"]
    finally:
        os.close(fd)


class Verbs(unittest.TestCase):
    """qargi render, run as the lead runs it, over the fake broker: a project acme whose answers pin the test owner key and name the fake."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="render-cli.")
        self.conf, self.state = os.path.join(self.tmp, "conf"), os.path.join(self.tmp, "state")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.conf, "projects"))
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, "images"))
        shutil.copytree(seeded_library(), os.path.join(self.conf, "packs"), symlinks=True)
        self.env = dict(os.environ, QARGI_CONF=self.conf, QARGI_STATE=self.state)
        self.env.pop("QARGI_MEMBER_RUN", None)
        self.key = G.GateKey.load_or_create(self.state)
        self.fake = Fake(self.tmp, None, self.state)
        self.answers({"owner": OWNER, "broker": broker_answer(self.fake.command(), 30)})
        self.flux = manifest_digest(os.path.join(self.conf, "packs", "generators"), "flux-3-1")
        self.envelope = self.add_envelope()

    def answers(self, render):
        with open(os.path.join(self.conf, "projects", "acme.json"), "w") as f:
            json.dump({"project": "acme", "repo": {"path": self.repo}, "render": render}, f)

    def envelope_record(self, **changes):
        gen = dict(ENVELOPE["generator"], pack_sha256=self.flux)
        return envelope_for(self.key, **dict({"generator": gen}, **changes))

    def add_envelope(self, **changes):
        rec = self.envelope_record(**changes)
        path = os.path.join(self.tmp, "envelope-%s.json" % C.record_digest(rec)[7:19])
        with open(path, "w") as f:
            json.dump(rec, f, indent=2)
        self.fake.set(envelope=rec)
        self.run_ok("envelope", "add", path)
        return rec

    def qargi(self, *args, env=None, cwd=None):
        return subprocess.run([QARGI, "render"] + list(args), capture_output=True, text=True, env=env or self.env, cwd=cwd or self.repo, timeout=120)

    def run_ok(self, *args):
        r = self.qargi(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def launch(self, *extra, item=1, medium="storybook", generator="flux-3-1"):
        return self.qargi("launch", self.envelope["id"], "--medium", medium, "--spec", BOOK, "--item", str(item), "--generator", generator, *extra)

    def journal(self):
        p = os.path.join(self.state, "render-gate", "envelopes", C.record_digest(self.envelope)[7:], G.JOURNAL_NAME)
        if not os.path.exists(p):
            return []                                                           # the journal is made with its first line
        with open(p) as f:
            return [json.loads(l) for l in f if l.strip()]

    def attempt_of(self, out):
        return next(w for w in out.split() if w.startswith("att-"))

    def nothing_sent(self, before=0):
        self.assertEqual(self.fake.read().get("requests", [])[before:], [])
        self.assertEqual([l for l in self.journal() if l["kind"] == "launch"], [])

    # ------------------------------------------------------------------------------------------- key and envelopes

    def test_key_prints_the_public_line_and_id_only(self):
        r = self.run_ok("key")
        self.assertEqual(r.stdout.splitlines()[0], self.key.public_line())
        self.assertIn("key id: %s" % self.key.key_id, r.stdout)
        self.assertNotIn("PRIVATE", r.stdout + r.stderr)
        self.assertEqual(stat_mode(os.path.join(self.state, "render-gate", G.KEY_NAME)), 0o600)

    def test_the_gate_works_beside_the_renders_of_the_runtimes(self):
        """A host that has renders (STATE/render, mode 755, as qargi packs apply makes it) and no gate state yet: the gate makes its own private
        directory, STATE/render-gate, and leaves the renders as they are."""
        state = os.path.join(self.tmp, "state2")
        live = os.path.join(state, "render", "acme", "claude-code")
        os.makedirs(live)
        with open(os.path.join(live, "MANIFEST.json"), "w") as f:
            f.write("{}\n")
        for d in (state, os.path.join(state, "render"), os.path.dirname(live), live):
            os.chmod(d, 0o755)
        env = dict(self.env, QARGI_STATE=state)
        r = self.qargi("key", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        key = G.GateKey.load_or_create(state)
        self.assertEqual(r.stdout.splitlines()[0], key.public_line())
        self.assertEqual(stat_mode(os.path.join(state, "render-gate")), 0o700)
        self.assertEqual(stat_mode(os.path.join(state, "render-gate", G.KEY_NAME)), 0o600)
        rec = envelope_for(key, generator=dict(ENVELOPE["generator"], pack_sha256=self.flux))
        path = os.path.join(self.tmp, "envelope-state2.json")
        with open(path, "w") as f:
            json.dump(rec, f)
        r = self.qargi("envelope", "add", path, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.qargi("envelope", "list", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(C.record_digest(rec)[7:19], r.stdout)
        self.assertEqual(os.listdir(os.path.join(state, "render")), ["acme"])
        self.assertEqual(os.listdir(live), ["MANIFEST.json"])
        self.assertEqual(stat_mode(os.path.join(state, "render")), 0o755)

    def test_envelope_add_list_show(self):
        hexd = C.record_digest(self.envelope)[7:]
        kept = os.path.join(self.state, "render-gate", "envelopes", hexd, "envelope.json")
        with open(kept, "rb") as f:
            self.assertEqual(f.read(), C.canonical(self.envelope))
        r = self.run_ok("envelope", "list")
        self.assertRegex(r.stdout, r"renv-test-0001 +%s +flux-3-1 +flux-3\.1-quality +image +2099-01-01T00:00:00Z +open, head none" % hexd[:12])
        r = self.run_ok("envelope", "show", hexd[:10])
        self.assertIn("caps: 4 units a call, 8 in all, 10 calls", r.stdout)
        self.assertIn("attempts journaled: 0", r.stdout)
        path = os.path.join(self.tmp, "again.json")
        with open(path, "w") as f:
            json.dump(self.envelope, f)
        self.assertIn("present envelope renv-test-0001", self.run_ok("envelope", "add", path).stdout)
        with open(os.path.join(self.state, "audit.log")) as f:
            self.assertEqual(sum(1 for l in f if json.loads(l)["verb"] == "render-envelope-add"), 2)

    def test_envelope_refusals_keep_nothing(self):
        other = G.GateKey.from_seed(bytes(range(32)))
        cases = [(envelope_for(other), "GATE_KEY_MISMATCH"),
                 (dict(self.envelope, work_item="work-item-0002"), "OWNER_SIGNATURE"),
                 (dict(self.envelope, extra=1), "MALFORMED"),
                 (self.envelope_record(broker_key_id=KEYS["ed25519"]["keys"]["rogue"]["key_id"]), "BROKER_MISMATCH")]
        for rec, code in cases:
            path = os.path.join(self.tmp, "bad.json")
            with open(path, "w") as f:
                json.dump(rec, f)
            r = self.qargi("envelope", "add", path)
            self.assertEqual(r.returncode, 1, (code, r.stdout, r.stderr))
            self.assertIn(code, r.stderr)
        self.answers({"owner": dict(OWNER, principal="someone@test.invalid"), "broker": broker_answer(self.fake.command())})
        r = self.qargi("envelope", "add", path)
        self.assertIn("OWNER_PRINCIPAL", r.stderr)
        r = self.qargi("envelope", "show", "renv-test-0001")                 # a kept envelope is verified again at each use
        self.assertEqual(r.returncode, 1)
        self.assertIn("OWNER_PRINCIPAL", r.stderr)
        self.answers({"owner": OWNER, "broker": broker_answer(self.fake.command())})
        self.assertEqual(len(os.listdir(os.path.join(self.state, "render-gate", "envelopes"))), 1)

    def test_a_project_without_the_answers_is_told_what_to_set(self):
        self.answers(None)
        r = self.qargi("envelope", "list")
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no render.owner answer", r.stderr)
        r = self.qargi("envelope", "list", cwd=self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("which project?", r.stderr)

    # ------------------------------------------------------------------------------------------- launch, status, fetch

    def test_launch_status_fetch(self):
        r = self.launch()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        att = self.attempt_of(r.stdout)
        st = self.fake.read()
        self.assertNotIn("journal_missing", st)                               # the journal line was there before the broker saw the launch
        self.assertEqual(st["requests"], ["render-launch/1"])
        launch = [l for l in self.journal() if l["kind"] == "launch"][0]["entry"]["launch"]
        with open(BOOK) as f:
            page1 = json.load(f)["pages"][0]
        self.assertEqual(launch["request"]["body"], {"prompt": page1["illustration_brief"], "width": 1024, "height": 1024, "num_images": 1, "output_format": "png"})
        self.assertEqual(launch["declared"], {"unit": "image", "worst_case_units": 1})
        self.assertEqual(launch["endpoint"], {"origin": "https://api.bfl.ai", "path": "/v1/flux-3.1-quality"})
        self.assertEqual(launch["medium"]["name"], "storybook")
        self.assertEqual(launch["medium"]["sha256"], manifest_digest(os.path.join(self.conf, "packs", "media"), "storybook"))
        with open(BOOK, "rb") as f:
            self.assertEqual(launch["medium"]["spec_sha256"], C.bytes_digest(f.read()))
        self.assertIn("receipt 1 attempt %s settled" % att, r.stdout)
        slot = launch["output_slots"][0]["slot"]
        self.assertIn("next: qargi render fetch renv-test-0001 %s %s --to DIR" % (att, slot), r.stdout)
        # the same item again is the same intent, a new attempt
        r2 = self.launch()
        self.assertEqual(r2.returncode, 0, r2.stderr)
        two = [l["entry"] for l in self.journal() if l["kind"] == "launch"]
        self.assertEqual((two[0]["intent_id"], len({e["attempt_id"] for e in two})), (two[1]["intent_id"], 2))
        r = self.run_ok("status", "renv-test-0001", att)
        self.assertIn("verdict: ok; head 2", r.stdout)
        r = self.run_ok("status", "renv-test-0001")
        self.assertIn("renv-test-0001 sha256:%s: open; head 2" % C.record_digest(self.envelope)[7:], r.stdout)
        # fetch: the bytes the receipt signs, into the store; the pointer and the production record into DIR
        out = os.path.join(self.repo, "images")
        r = self.run_ok("fetch", "renv-test-0001", att, slot, "--to", out)
        ptr_path = os.path.join(out, slot + ".png.pointer.json")
        prod_path = os.path.join(out, slot + ".png.production.json")
        with open(ptr_path, "rb") as f:
            ptr = json.loads(f.read())
        with open(prod_path, "rb") as f:
            prod_raw = f.read()
        prod = json.loads(prod_raw)
        receipt = st = self.fake.read()["ledger"][0]
        self.assertEqual(ptr["path"], "images/%s.png" % slot)
        self.assertEqual(ptr["production_record_sha256"], hashlib.sha256(prod_raw).hexdigest())
        self.assertEqual("sha256:" + ptr["sha256"], receipt["outputs"][0]["sha256"])
        self.assertEqual(prod["receipt"], {"sequence": 1, "sha256": C.record_digest(receipt)})
        self.assertEqual((prod["attempt_id"], prod["launch_sha256"], prod["generator"]["model"], prod["generator"]["pack"]),
                         (att, C.record_digest(launch), "flux-3.1-quality", "flux-3-1"))
        self.assertEqual(prod["envelope"], {"id": "renv-test-0001", "sha256": C.record_digest(self.envelope)})
        self.assertEqual(subprocess.run([sys.executable, "-I", os.path.join(LIB, "jsonkind.py"), "validate", "qargi-render-production", prod_path]).returncode, 0)
        chk = subprocess.run([QARGI, "artifact", "check", ptr_path], capture_output=True, text=True, env=self.env, cwd=self.repo)
        self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
        self.assertIn("format       pass  1024x1024", chk.stdout)
        # and against the medium it was rendered for: storybook's spec is JSON, and it renders PNG and JPEG images (produce.output_media_types)
        chk = subprocess.run([QARGI, "artifact", "check", ptr_path, "--medium", "storybook"], capture_output=True, text=True, env=self.env, cwd=self.repo)
        self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
        self.assertRegex(chk.stdout, r"(?m)^media-type +pass")
        self.assertRegex(chk.stdout, r"(?m)^dimensions +pass")
        self.assertRegex(chk.stdout, r"(?m)^state: checked")
        # the same fetch again writes the same bytes; another file in the way is never written over
        r = self.run_ok("fetch", "renv-test-0001", att, slot, "--to", out)
        self.assertIn("(present)", r.stdout)
        with open(prod_path, "w") as f:
            f.write("{}\n")
        r = self.qargi("fetch", "renv-test-0001", att, slot, "--to", out)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FETCH_EXISTS", r.stderr)
        with open(prod_path) as f:
            self.assertEqual(f.read(), "{}\n")
        r = self.qargi("fetch", "renv-test-0001", att, "intent-nothing-image-9", "--to", out)
        self.assertEqual(r.returncode, 1)
        self.assertIn("OUTPUT_UNKNOWN", r.stderr)
        with open(os.path.join(self.state, "audit.log")) as f:
            verbs = [json.loads(l)["verb"] for l in f]
        self.assertEqual(verbs.count("render-launch"), 2)
        self.assertEqual(verbs.count("render-fetch"), 2)

    def test_an_unreachable_broker_then_the_identical_retransmission(self):
        self.fake.set(modes=["unreachable"])
        r = self.launch()
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertIn("the broker cannot be reached (the command exited 3: fake broker: connection refused)", r.stdout)
        att = self.attempt_of(r.stdout)
        self.assertEqual([l["entry"]["attempt_id"] for l in self.journal() if l["kind"] == "launch"], [att])
        r = self.qargi("retransmit", "renv-test-0001", att)
        self.assertEqual(r.returncode, 75)
        self.fake.set(modes=[])
        r = self.run_ok("retransmit", "renv-test-0001", att)
        self.assertIn("receipt 1 attempt %s settled" % att, r.stdout)
        sent = self.fake.read()["stdin"]
        self.assertEqual(len(set(sent)), 1)                                     # three sends of one signed launch, byte for byte
        r = self.qargi("retransmit", "renv-test-0001", "att-unknown")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ATTEMPT_UNKNOWN", r.stderr)

    def test_an_answer_without_a_receipt_of_the_attempt_is_not_done(self):
        empty = os.path.join(self.tmp, "empty_broker.py")
        with open(empty, "w") as f:
            f.write("import sys\nsys.stdin.buffer.read()\nsys.stdout.write('{}')\n")          # a JSON object with no receipts, for every request
        self.answers({"owner": OWNER, "broker": broker_answer([sys.executable, "-I", empty], 30)})
        r = self.launch()
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        att = self.attempt_of(r.stdout)
        self.assertIn("no receipt of attempt %s came back" % att, r.stdout)
        self.assertIn("no verified receipt of the attempt %s came back" % att, r.stderr)
        self.assertNotIn("next: qargi render fetch", r.stdout)
        self.assertEqual([l["entry"]["attempt_id"] for l in self.journal() if l["kind"] == "launch"], [att])      # journaled, so it can be sent again
        r = self.qargi("retransmit", self.envelope["id"], att)
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertIn("no receipt of attempt %s came back" % att, r.stdout)

    def test_a_gap_is_filled_from_the_history(self):
        self.fake.set(modes=["gap"])
        r = self.launch()
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)                 # the answer left the attempt's receipt out: not a success
        self.fake.set(modes=[])
        r = self.launch(item=2)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("verdict: ok; head 2", r.stdout)
        self.assertIn("render-receipts/1", self.fake.read()["requests"])

    def test_a_signed_refusal_when_the_cap_is_reached(self):
        self.fake.set(modes=["refused"])
        r = self.launch()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("refused CAP_CALLS", r.stdout)
        self.assertIn("the broker refused the attempt (CAP_CALLS): nothing was rendered", r.stderr)

    # ------------------------------------------------------------------------------------------- owner alerts

    def audit_lines(self, verb):
        with open(os.path.join(self.state, "audit.log")) as f:
            return [json.loads(l) for l in f if json.loads(l)["verb"] == verb]

    def test_wrong_output_bytes_are_an_owner_alert_and_stop_the_envelope(self):
        r = self.launch()
        att = self.attempt_of(r.stdout)
        slot = [l for l in self.journal() if l["kind"] == "launch"][0]["entry"]["launch"]["output_slots"][0]["slot"]
        self.fake.set(modes=["wrong-output"])
        out = os.path.join(self.repo, "images")
        r = self.qargi("fetch", "renv-test-0001", att, slot, "--to", out)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        for want in ("qargi: OWNER ALERT: a check of the render gate failed", "  code: OUTPUT_MISMATCH", "  envelope: renv-test-0001 sha256:",
                     "  sequence: none", "  render-stop/1: sent and acknowledged by the broker"):
            self.assertIn(want, r.stderr)
        self.assertEqual(os.listdir(out), [])                                  # nothing of the bytes was kept
        self.assertFalse(os.path.exists(os.path.join(self.state, "artifacts")))
        line = self.audit_lines("render-alert")
        self.assertEqual(len(line), 1)
        self.assertIn("code=OUTPUT_MISMATCH", line[0]["detail"])
        self.assertIn("stop=acknowledged", line[0]["detail"])
        self.fake.set(modes=[])
        r = self.launch(item=2)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ENVELOPE_STOPPED", r.stderr)

    def test_a_fork_is_an_owner_alert(self):
        att = self.attempt_of(self.launch().stdout)
        self.fake.set(modes=["fork"])
        r = self.qargi("status", "renv-test-0001", att)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("  code: RECEIPT_FORK", r.stderr)
        self.assertIn("  sequence: 1", r.stderr)

    def test_an_alert_whose_stop_cannot_be_delivered_then_render_stop(self):
        att = self.attempt_of(self.launch().stdout)
        self.fake.set(modes=["fork"])
        self.qargi("status", "renv-test-0001", att)                           # acknowledged: the envelope is stopped
        r = self.qargi("stop", "renv-test-0001")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("is stopped already (receipt 2)", r.stdout)
        # a second envelope: the stop cannot be delivered, so the alert says so and render stop sends it later
        self.envelope = self.add_envelope(id="renv-test-0002")
        self.fake.set(modes=["garbage"], ledger=[], bodies={})
        r = self.launch()
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("  code: RECEIPT_MALFORMED", r.stderr)
        self.assertIn("render-stop/1: sent, not yet acknowledged: qargi render stop renv-test-0002 sends it again", r.stderr)
        r = self.launch(item=2)
        self.assertEqual(r.returncode, 1)
        self.assertIn("LAUNCH_REFUSED", r.stderr)
        self.fake.set(modes=[])
        r = self.run_ok("stop", "renv-test-0002")
        self.assertIn("the broker acknowledged every stop", r.stdout)

    def test_render_stop_raises_a_stop_of_its_own(self):
        self.launch()
        r = self.run_ok("stop", "renv-test-0001")
        self.assertIn("raised render-stop/1 OWNER_REQUESTED at 1", r.stdout)
        st = self.fake.read()
        self.assertEqual(st["ledger"][-1]["stop_detail"]["code"], "OWNER_REQUESTED")
        self.assertEqual(self.audit_lines("render-stop")[0]["detail"], "project=acme envelope=renv-test-0001 code=OWNER_REQUESTED at_sequence=1")
        r = self.launch(item=2)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ENVELOPE_STOPPED", r.stderr)

    # ------------------------------------------------------------------------------------------- what is refused before anything is sent

    def library_medium(self, name, edit):
        """A copy of the library's storybook named NAME, its medium.json changed by EDIT, approved by its own content hash."""
        import packs_check as PC
        d = os.path.join(self.conf, "packs", "media", name)
        shutil.copytree(os.path.join(self.conf, "packs", "media", "storybook"), d)
        with open(os.path.join(d, "medium.json")) as f:
            m = json.load(f)
        edit(m)
        m["name"] = name
        with open(os.path.join(d, "medium.json"), "w") as f:
            json.dump(m, f, indent=2)
        with open(os.path.join(d, ".pack.json")) as f:
            rec = json.load(f)
        rec["sha256"] = PC.content_hash(d)
        with open(os.path.join(d, ".pack.json"), "w") as f:
            json.dump(rec, f)

    def refused(self, code, *extra, medium="storybook", item=1, generator="flux-3-1"):
        n = len(self.fake.read().get("requests", []))
        r = self.launch(*extra, item=item, medium=medium, generator=generator)
        self.assertEqual(r.returncode, 1, (code, r.stdout, r.stderr))
        self.assertIn("render launch: %s:" % code, r.stderr)
        self.assertIn("nothing was sent", r.stderr)
        self.nothing_sent(n)
        return r

    def test_the_mapping_and_the_egress(self):
        def egress(m):
            m["render"]["request"]["prompt"] = {"from": "pages[].text"}
        self.library_medium("sb-egress", egress)
        r = self.refused("MEDIUM_INVALID", medium="sb-egress")
        self.assertIn("render-egress", r.stderr)

        def const_prompt(m):
            m["render"]["request"]["prompt"] = {"const": "a fixed prompt"}
        self.library_medium("sb-const", const_prompt)
        self.refused("RENDER_REQUEST", medium="sb-const")

        def no_render(m):
            del m["render"]
            del m["generator_needs"]
            del m["produce"]["output_media_types"]
        self.library_medium("sb-none", no_render)
        self.refused("RENDER_REQUEST", medium="sb-none")

    def test_the_body_against_the_generator_s_typed_fields(self):
        cases = {"sb-wide": (lambda m: m["render"]["request"].update(width={"const": 2048}), "BODY_INVALID", "width is a whole number from 256 to 1024"),
                 "sb-odd": (lambda m: m["render"]["request"].update(width={"const": 1000}), "BODY_INVALID", "in multiples of 16"),
                 "sb-webp": (lambda m: m["render"]["request"].update(output_format={"const": "webp"}), "BODY_INVALID", "output_format is one of jpeg, png"),
                 "sb-extra": (lambda m: m["render"]["request"].update(style={"const": 3}), "BODY_FIELD_NOT_ALLOWED", "not a request field of the generator"),
                 "sb-short": (lambda m: m["render"]["request"].pop("num_images"), "BODY_INVALID", "requires num_images"),
                 "sb-jpeg": (lambda m: m["produce"].update(output_media_types=["image/jpeg"]), "MEDIUM_MEDIA_TYPE",
                             "makes the format png as image/png, which the medium sb-jpeg does not render (produce.output_media_types: image/jpeg)")}
        for name, (edit, code, text) in cases.items():
            with self.subTest(name=name):
                self.library_medium(name, edit)
                self.assertIn(text, self.refused(code, medium=name).stderr)

    def test_the_spec_the_item_and_the_envelope(self):
        self.refused("ITEM_UNKNOWN", item=4)
        bad = os.path.join(self.tmp, "bad-book.json")
        with open(BOOK) as f:
            b = json.load(f)
        b["pages"][0]["narration_text"] = "something else entirely"
        with open(bad, "w") as f:
            json.dump(b, f)
        n = len(self.fake.read().get("requests", []))
        r = self.qargi("launch", "renv-test-0001", "--medium", "storybook", "--spec", bad, "--item", "1", "--generator", "flux-3-1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("SPEC_INVALID: the spec fails the check narration", r.stderr)
        self.nothing_sent(n)
        self.refused("PACK_UNSUPPORTED", generator="gpt-image-2-6-flare")
        self.refused("GENERATOR_UNKNOWN", generator="nothing-here")
        self.refused("MEDIUM_UNKNOWN", medium="nothing-here")
        for changes, code in (({"generator": dict(self.envelope["generator"], pack_sha256="sha256:" + "0" * 64)}, "PACK_MISMATCH"),
                              ({"hosts": dict(self.envelope["hosts"], submit=["other.test.invalid"])}, "HOST_NOT_ALLOWED"),
                              ({"generator": dict(self.envelope["generator"], model="another-model")}, "MODEL_NOT_ALLOWED"),
                              ({"expires_at": "2021-01-01T00:00:00Z"}, "ENVELOPE_EXPIRED"),
                              ({"bounds": dict(self.envelope["bounds"], output_formats=["jpeg"])}, "BOUND_FORMAT")):
            self.envelope = self.add_envelope(id="renv-%s" % code.lower().replace("_", "-"), **changes)
            self.refused(code)

    # ------------------------------------------------------------------------------------------- a member's run

    def test_a_member_s_run_is_refused_by_the_verbs_and_by_the_guard(self):
        for args in (["key"], ["envelope", "list"], ["launch", "renv-test-0001", "--medium", "storybook", "--spec", BOOK, "--item", "1", "--generator", "flux-3-1"],
                     ["stop", "renv-test-0001"]):
            r = self.qargi(*args, env=dict(self.env, QARGI_MEMBER_RUN="1"))
            self.assertEqual(r.returncode, 2, (args, r.stderr))
            self.assertIn("is the lead's", r.stderr)
        self.assertEqual(self.fake.read().get("requests", []), [])
        for c in ("qargi render key", "qargi render launch renv-test-0001 --medium storybook --spec b.json --item 1 --generator flux-3-1",
                  "qargi render fetch renv-test-0001 att-1 s --to images", "qargi render stop renv-test-0001", "qargi render envelope add e.json",
                  "python3 lib/render_verbs.py status renv-test-0001", "python3 /opt/q/lib/render_adapter.py", "qargi project set acme render.broker.command x",
                  "cat %s" % os.path.join(self.state, "render-gate", G.KEY_NAME)):
            r = subprocess.run([QARGI, "__guard"], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": c}, "cwd": "/"}), capture_output=True,
                               text=True, env=self.env)
            self.assertNotEqual(r.returncode, 0, c)
        r = subprocess.run([QARGI, "__guard"], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "qargi medium list"}, "cwd": "/"}),
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_help(self):
        r = subprocess.run([QARGI, "render", "--help"], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertIn("qargi render launch ENVELOPE", r.stdout)
        r = subprocess.run([QARGI, "render", "fetch", "--help"], capture_output=True, text=True, env=self.env)
        self.assertIn("qargi-render-production", r.stdout)
        self.assertEqual(self.qargi("nothing").returncode, 2)
        self.assertEqual(self.qargi("launch", "renv-test-0001").returncode, 2)
        self.assertEqual(self.qargi("launch", "renv-test-0001", "--medium", "storybook", "--spec", BOOK, "--item", "0", "--generator", "x").returncode, 2)


def stat_mode(path):
    import stat as S
    return S.S_IMODE(os.lstat(path).st_mode)


if __name__ == "__main__":
    unittest.main()
