#!/usr/bin/env python3
"""qargi owner signers status and the probe of this host's key tool (lib/owner_sig.py signers_status, status_text, main, sk_probe, keygen_version).

  status     the location and whether it is protected, the sha256 of the bytes read, and for each line its principal, key type, namespaces,
             valid-before and whether it would be accepted for git, qargi-release-file/1 and grants, with the reason when it is not: the namespace
             is not listed, the key type does not sign it, valid-before has passed, and with a project's owner answers the principal or the
             application is not the project's; the text and the JSON document say the same
  command    qargi owner signers status ... (main): exit 0 with the status, 1 with the refusal of an unsafe or missing file and nothing on
             standard output, 2 for a wrong call or a project that is not stored; it writes nothing; bin/qargi serves it and its help
  probe      the two fixed vectors the doctor uses are the ones of tests/fixtures/owner-sig/vectors.json; the real key tool verifies both; a key
             tool that does not is reported per type; the version is read from the ssh next to the key tool
The signers files are snapshots made in scratch directories (the harness), or built in memory; the real /etc/qargi and the real home are
never read: main is driven with read_signers replaced by a snapshot. Offline; needs the real ssh-keygen. Run: python3 tests/test_owner_signers_status.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import base64, contextlib, datetime, io, json, os, shutil, stat, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import owner_sig_harness as H  # noqa: E402

O = H.O
ROOT = H.REPO
BIN = os.path.join(ROOT, "bin", "qargi")
with open(os.path.join(HERE, "fixtures", "owner-sig", "vectors.json")) as _f:
    VEC = json.load(_f)
KEYS = VEC["keys"]
PRINCIPAL = VEC["principal"]
APP = VEC["applications"]
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 12, 12, 0, 0, tzinfo=UTC)
ALL_NS = "git,qargi-release-file/1,qargi-grant/1"
SW_NS = "git,qargi-release-file/1"


def line(key, ns=None, principal=PRINCIPAL, extra=""):
    k = KEYS[key]
    return '%s namespaces="%s"%s %s %s' % (principal, ns or (SW_NS if k["type"] == O.ED else ALL_NS), extra, k["public"], key)


def snapshot(lines, path="/etc/qargi/owner_signers", unprotected=False):
    """A signers snapshot built in memory (no file is read): what read_signers() would give for LINES at PATH."""
    data = ("\n".join(lines) + "\n").encode("ascii")
    return O.Signers(path, unprotected, data, O.parse_signers(data))


def tree(*paths):
    out = {}
    for top in paths:
        for d, ds, fs in os.walk(top):
            for n in [""] + ds + fs:
                p = os.path.join(d, n) if n else d
                st = os.lstat(p)
                out[p] = (stat.S_IMODE(st.st_mode), st.st_size, st.st_mtime_ns)
    return out


def script(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)
    return path


class Status(unittest.TestCase):
    def setUp(self):
        self.lines = [
            line("ske-owner"),                                                  # line 1: sk ed25519, every namespace
            line("skp-owner", extra=',valid-before="20260101"'),                # line 2: sk ecdsa, ended
            line("ed-owner"),                                                   # line 3: software key
            line("ske-grant", ns="qargi-grant/1", principal="other@test.invalid"),   # line 4: the grant credential of another principal
        ]
        self.doc = O.signers_status(snapshot(self.lines), now=NOW)
        self.by = {ln["line"]: ln for ln in self.doc["lines"]}

    def ok(self, n, label):
        return self.by[n]["accepted"][label]["accepted"]

    def why(self, n, label):
        return self.by[n]["accepted"][label]["why"]

    def test_the_document_names_the_file_its_protection_and_its_digest(self):
        snap = snapshot(self.lines)
        d = self.doc
        self.assertEqual((d["kind"], d["schema"]), ("qargi-owner-signers-status", 1))
        self.assertEqual((d["path"], d["protected"], d["sha256"]), ("/etc/qargi/owner_signers", True, snap.sha256))
        self.assertEqual((d["checked_at"], d["project"], d["answers_checked"]), ("2026-12-12T12:00:00Z", None, False))
        home = O.signers_status(snapshot(self.lines, path="/home/u/.qargi/owner_signers", unprotected=True), now=NOW)
        self.assertFalse(home["protected"])

    def test_each_line_with_its_key_namespaces_and_valid_before(self):
        self.assertEqual([ln["line"] for ln in self.doc["lines"]], [1, 2, 3, 4])
        one = self.by[1]
        self.assertEqual((one["principal"], one["key_type"], one["application"], one["software_key"]), (PRINCIPAL, O.SK_ED, APP["owner"], False))
        self.assertEqual((one["namespaces"], one["valid_before"]), ([O.NS_GIT, O.NS_FILE, O.NS_GRANT], None))
        self.assertTrue(one["key_fingerprint"].startswith("SHA256:"))
        self.assertEqual((self.by[2]["key_type"], self.by[2]["valid_before"]), (O.SK_EC, "20260101"))
        three = self.by[3]
        self.assertEqual((three["key_type"], three["application"], three["software_key"]), (O.ED, None, True))
        self.assertEqual(three["namespaces"], [O.NS_GIT, O.NS_FILE])

    def test_what_a_line_would_be_accepted_for(self):
        for label in ("git", "qargi-release-file/1", "grants"):
            self.assertTrue(self.ok(1, label), label)
            self.assertIsNone(self.why(1, label))
        self.assertEqual([self.doc["lines"][0]["accepted"][k]["namespace"] for k in ("git", "qargi-release-file/1", "grants")],
                         [O.NS_GIT, O.NS_FILE, O.NS_GRANT])
        self.assertTrue(self.ok(3, "git") and self.ok(3, "qargi-release-file/1"))
        self.assertTrue(self.ok(4, "grants"))

    def test_the_reasons_a_line_is_not_accepted(self):
        self.assertIn("does not list the namespace qargi-grant/1", self.why(3, "grants"))      # a software key is not listed for grants
        self.assertIn("valid-before 20260101 has passed", self.why(2, "git"))
        self.assertIn("valid-before 20260101 has passed", self.why(2, "grants"))
        self.assertIn("does not list the namespace git", self.why(4, "git"))
        self.assertIn("does not list the namespace qargi-release-file/1", self.why(4, "qargi-release-file/1"))

    def test_a_software_key_never_signs_a_grant_even_where_a_line_were_to_list_it(self):
        entry = snapshot([line("ed-owner")]).entries[0]
        entry.namespaces = (O.NS_GRANT,)                       # a line the grammar refuses: the verdict still says no
        ok, why = O._accepted(entry, O.NS_GRANT, NOW, None)
        self.assertFalse(ok)
        self.assertIn("a ssh-ed25519 key does not sign qargi-grant/1", why)

    def test_valid_before_is_the_start_of_that_day_in_utc(self):
        snap = snapshot([line("ske-owner", extra=',valid-before="20261212"')])
        for when, want in ((datetime.datetime(2026, 12, 11, 23, 59, 59, tzinfo=UTC), True), (datetime.datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC), False),
                           (datetime.datetime(2026, 12, 12, 1, 0, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2))), True)):
            d = O.signers_status(snap, now=when)
            self.assertEqual(d["lines"][0]["accepted"]["git"]["accepted"], want, when)

    def test_a_project_s_answers_check_the_principal_and_the_application(self):
        answers = {"principal": PRINCIPAL, "application": APP["owner"], "grant_application": APP["grant"]}
        lines = self.lines[:3] + [line("ske-grant", ns="qargi-grant/1"), line("skp-grant", ns="qargi-grant/1", principal="other@test.invalid")]
        d = O.signers_status(snapshot(lines), now=NOW, answers=answers, project="acme")
        self.assertEqual((d["project"], d["answers_checked"]), ("acme", True))
        by = {ln["line"]: ln["accepted"] for ln in d["lines"]}
        self.assertTrue(by[1]["git"]["accepted"] and by[1]["qargi-release-file/1"]["accepted"])
        self.assertFalse(by[1]["grants"]["accepted"])                                       # the owner credential is not the grant application
        self.assertIn("the application %s is not owner.grant_application (%s)" % (APP["owner"], APP["grant"]), by[1]["grants"]["why"])
        self.assertTrue(by[3]["git"]["accepted"])                                           # a software key has no application
        self.assertTrue(by[4]["grants"]["accepted"])                                        # the grant credential of the owner principal
        self.assertFalse(by[4]["git"]["accepted"])
        self.assertIn("the principal is not owner.principal (%s)" % PRINCIPAL, by[5]["grants"]["why"])
        none = O.signers_status(snapshot(self.lines), now=NOW, answers={"principal": None, "application": None, "grant_application": None}, project="bare")
        self.assertIn("owner.principal (not set)", {ln["line"]: ln for ln in none["lines"]}[1]["accepted"]["git"]["why"])
        part = O.signers_status(snapshot(self.lines), now=NOW, answers={"principal": PRINCIPAL, "application": None, "grant_application": None}, project="part")
        self.assertIn("owner.application is not set", {ln["line"]: ln for ln in part["lines"]}[1]["accepted"]["git"]["why"])

    def test_the_text_says_it_all(self):
        text = "\n".join(O.status_text(self.doc))
        self.assertIn("location: /etc/qargi/owner_signers", text)
        self.assertIn("protection: protected (root-owned", text)
        self.assertIn("sha256: " + self.doc["sha256"], text)
        self.assertIn("lines: 4", text)
        self.assertIn("project: none given", text)
        self.assertIn("line 1: %s  %s" % (PRINCIPAL, O.SK_ED), text)
        self.assertIn("application %s" % APP["owner"], text)
        self.assertIn("namespaces: git, qargi-release-file/1, qargi-grant/1   valid-before: none", text)
        self.assertIn("valid-before: 20260101 (UTC)", text)
        self.assertIn("(software key: no touch or PIN)", text)
        self.assertIn("accepted for git: yes", text)
        self.assertIn("accepted for grants: no (the line does not list the namespace qargi-grant/1)", text)
        self.assertIn("accepted for git: no (valid-before 20260101 has passed)", text)
        home = "\n".join(O.status_text(O.signers_status(snapshot(self.lines, path="/h/.qargi/owner_signers", unprotected=True), now=NOW)))
        self.assertIn("protection: unprotected: not protected from this user", home)
        self.assertNotIn("protected (root-owned", home)
        proj = "\n".join(O.status_text(O.signers_status(snapshot(self.lines), now=NOW, answers={"principal": PRINCIPAL, "application": None,
                                                                                               "grant_application": None}, project="acme")))
        self.assertIn("project: acme", proj)

    def test_a_snapshot_is_required(self):
        with self.assertRaises(O.OwnerSigError) as c:
            O.signers_status(b"not a snapshot", now=NOW)
        self.assertEqual(c.exception.code, "usage")


class Command(unittest.TestCase):
    """O.main(argv) with the signers read replaced by a snapshot, and bin/qargi for the routing."""

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="owner-status.")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.snap = snapshot([line("ske-owner"), line("ed-owner")], path="/etc/qargi/owner_signers")
        os.makedirs(os.path.join(os.environ["QARGI_CONF"], "projects"), exist_ok=True)

    def project(self, name="acme", **owner):
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", name + ".json"), "w") as f:
            json.dump({"schema": 1, "project": name, "owner": owner}, f)

    def main(self, *argv, read=None):
        out, err = io.StringIO(), io.StringIO()
        fake = mock.Mock(return_value=self.snap) if read is None else mock.Mock(side_effect=read)
        with mock.patch.object(O, "read_signers", fake), mock.patch.object(O, "automated_keys", return_value=[]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = O.main(list(argv))
        return rc, out.getvalue(), err.getvalue(), fake

    def test_text(self):
        rc, out, err, fake = self.main("signers", "status")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("location: /etc/qargi/owner_signers", out)
        self.assertIn("sha256: " + self.snap.sha256, out)
        self.assertIn("accepted for qargi-release-file/1: yes", out)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(list(fake.call_args.kwargs), ["automated"])                      # the live location: no root, no home, no uid is passed

    def test_json(self):
        rc, out, err, _ = self.main("signers", "status", "--json")
        self.assertEqual((rc, err), (0, ""))
        doc = json.loads(out)
        self.assertEqual((doc["kind"], doc["schema"], doc["path"], doc["protected"], doc["sha256"]), ("qargi-owner-signers-status", 1, "/etc/qargi/owner_signers", True, self.snap.sha256))
        self.assertEqual([ln["line"] for ln in doc["lines"]], [1, 2])
        self.assertEqual(sorted(doc["lines"][0]), ["accepted", "application", "key_fingerprint", "key_type", "line", "namespaces", "principal", "software_key", "valid_before"])
        self.assertEqual(sorted(doc["lines"][0]["accepted"]), ["git", "grants", "qargi-release-file/1"])

    def test_with_a_project_its_answers_are_read(self):
        self.project(principal=PRINCIPAL, application=APP["owner"], grant_application=APP["grant"])
        rc, out, err, _ = self.main("signers", "status", "--project", "acme", "--json")
        self.assertEqual((rc, err), (0, ""))
        doc = json.loads(out)
        self.assertEqual((doc["project"], doc["answers_checked"]), ("acme", True))
        self.assertTrue(doc["lines"][0]["accepted"]["git"]["accepted"])
        self.assertIn("is not owner.grant_application", doc["lines"][0]["accepted"]["grants"]["why"])
        self.project(principal="someone@test.invalid", application=APP["owner"])
        out = json.loads(self.main("signers", "status", "--project", "acme", "--json")[1])
        self.assertIn("is not owner.principal (someone@test.invalid)", out["lines"][0]["accepted"]["git"]["why"])

    def test_a_refused_file_is_exit_one_with_nothing_on_standard_output(self):
        for code in ("signers-missing", "signers-unsafe", "signers-grammar", "signers-not-distinct"):
            def refuse(**kw):
                raise O.OwnerSigError(code, "the file is no good")
            rc, out, err, _ = self.main("signers", "status", read=refuse)
            self.assertEqual((rc, out), (1, ""), code)
            self.assertIn("refused: %s: the file is no good" % code, err)
            rc, out, err, _ = self.main("signers", "status", "--json", read=refuse)
            self.assertEqual((rc, out), (1, ""), code)

    def test_a_wrong_call_is_exit_two_and_reads_nothing(self):
        for argv in ([], ["signers"], ["status"], ["signers", "list"], ["signers", "status", "extra"], ["signers", "status", "--bogus"], ["signers", "status", "--project"],
                     ["signers", "status", "--project", "a", "--project", "b"], ["signers", "status", "--project", "no-such-project"], ["signers", "status", "--project", "../x"],
                     ["sk-probe", "extra"]):
            rc, out, err, fake = self.main(*argv)
            self.assertEqual((rc, out), (2, ""), argv)
            self.assertIn("usage: qargi owner signers status", err, argv)
            self.assertEqual(fake.call_count, 0, argv)

    def test_a_project_without_owner_answers_reads_them_as_not_set(self):
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "bare.json"), "w") as f:
            json.dump({"schema": 1, "project": "bare"}, f)
        doc = json.loads(self.main("signers", "status", "--project", "bare", "--json")[1])
        self.assertIn("owner.principal (not set)", doc["lines"][0]["accepted"]["git"]["why"])

    def test_it_writes_nothing(self):
        self.project(principal=PRINCIPAL)
        top = [os.environ["QARGI_CONF"], os.environ["QARGI_HOME"] if os.environ.get("QARGI_HOME") else self.t, self.t]
        before = tree(*top)
        self.main("signers", "status", "--project", "acme")
        self.main("signers", "status", "--json")
        self.assertEqual(tree(*top), before)

    def test_the_command_is_served_by_bin_qargi_and_documented(self):
        env = dict(os.environ)
        for argv, want in ((["owner", "signers", "--help"], "qargi owner signers"), (["owner", "--help"], "signers"), (["help", "owner"], "qargi owner"),
                           (["owner", "signers", "status", "--help"], "qargi owner signers")):
            r = subprocess.run([BIN] + argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, cwd=self.t)
            self.assertEqual(r.returncode, 0, (argv, r.stderr))
            self.assertIn(want, r.stdout, argv)
        r = subprocess.run([BIN, "help", "owner", "signers"], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, cwd=self.t)
        for word in ("--project", "--json", "protected", "sha256", "qargi-release-file/1", "grants"):
            self.assertIn(word, r.stdout)
        self.assertNotIn("Global options", r.stdout)
        for argv in (["owner"], ["owner", "signers"], ["owner", "signers", "status", "--project", "no-such-project"], ["owner", "signers", "status", "--bogus"]):
            r = subprocess.run([BIN] + argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, cwd=self.t)
            self.assertEqual((r.returncode, r.stdout), (2, ""), (argv, r.stderr))
            self.assertIn("usage: qargi owner signers status", r.stderr, argv)


class Probe(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="owner-probe.")
        self.addCleanup(shutil.rmtree, self.t, True)

    def test_the_fixed_vectors_are_the_ones_of_the_fixture(self):
        names = {O.SK_ED: ("ske-owner", "ske-owner-git-05"), O.SK_EC: ("skp-owner", "skp-owner-git-05")}
        self.assertEqual([t for t, _, _ in O.SK_PROBES], [O.SK_ED, O.SK_EC])
        vectors = {v["name"]: v for v in VEC["vectors"]}
        for key_type, public, body in O.SK_PROBES:
            key, name = names[key_type]
            v = vectors[name]
            self.assertEqual(public, KEYS[key]["public"])
            self.assertEqual(KEYS[key]["type"], key_type)
            self.assertEqual("".join(l for l in v["armored"].splitlines() if not l.startswith("-----")), body)
            self.assertEqual((v["namespace"], v["flags"], v["expect"], v["key"]), ("git", 5, "accept", key))
        self.assertEqual(O.PROBE_MESSAGE, VEC["message"].encode("ascii"))
        self.assertEqual((O.PROBE_PRINCIPAL, O.PROBE_APPLICATION), (VEC["principal"], APP["owner"]))

    @H.needs_owner_tools
    def test_the_real_key_tool_verifies_both(self):
        self.assertEqual(O.sk_probe(H.REAL_KEYGEN), [(O.SK_ED, None), (O.SK_EC, None)])
        self.assertEqual(O.sk_probe(), [(O.SK_ED, None), (O.SK_EC, None)])

    def test_a_key_tool_that_verifies_nothing_is_reported_for_each_type(self):
        bad = script(os.path.join(self.t, "ssh-keygen"), "#!/bin/sh\necho 'unknown option -- Y' >&2\nexit 1\n")
        got = O.sk_probe(bad)
        self.assertEqual([t for t, _ in got], [O.SK_ED, O.SK_EC])
        for _, why in got:
            self.assertTrue(why.startswith("sig-invalid: ssh-keygen does not verify the signature (status 1)"), why)

    def test_a_key_tool_that_verifies_one_type_only(self):
        # accepts a signature of sk-ssh-ed25519 and refuses the other, by what it was asked: its input is the signature file given with -s
        text = ("#!/bin/sh\nwhile [ $# -gt 0 ]; do case \"$1\" in -s) sig=$2;; -I) who=$2;; -n) ns=$2;; esac; shift; done\n"
                "if grep -q 'c2stc3NoLWVkMjU1MTlAb3BlbnNzaC5jb20' \"$sig\"; then echo \"Good \\\"$ns\\\" signature for $who with ED25519-SK key %s\"; exit 0; fi\n"
                "exit 255\n") % O.fingerprint(base64.b64decode(O.SK_PROBES[0][1].split()[1]))   # the key the probe's signature carries
        got = dict(O.sk_probe(script(os.path.join(self.t, "ssh-keygen"), text)))
        self.assertIsNone(got[O.SK_ED], got)                       # the stand-in says Good, and qargi read the flags from the signature itself
        self.assertIn("sig-invalid", got[O.SK_EC])

    def test_no_usable_key_tool_is_a_refusal(self):
        with mock.patch.object(O, "system_keygen", side_effect=O.OwnerSigError("keygen-missing", "none")):
            with self.assertRaises(O.OwnerSigError) as c:
                O.sk_probe()                                       # no key tool is given and none is found: nothing is verified
        self.assertEqual(c.exception.code, "keygen-missing")

    def test_the_version_is_read_from_the_ssh_next_to_the_key_tool(self):
        d = os.path.join(self.t, "bin")
        os.makedirs(d)
        keygen = script(os.path.join(d, "ssh-keygen"), "#!/bin/sh\nexit 0\n")
        self.assertIsNone(O.keygen_version(keygen))                                         # no ssh next to it
        script(os.path.join(d, "ssh"), "#!/bin/sh\necho 'OpenSSH_9.9p1 Debian-3, OpenSSL 3.0.15 3 Sep 2024' >&2\n")
        self.assertEqual(O.keygen_version(keygen), "9.9p1")
        script(os.path.join(d, "ssh"), "#!/bin/sh\necho 'OpenSSH_10.6p2, OpenSSL 4.1.1 1 Dec 2026' >&2\n")
        self.assertEqual(O.keygen_version(keygen), "10.6p2")
        script(os.path.join(d, "ssh"), "#!/bin/sh\necho 'something else'\n")
        self.assertIsNone(O.keygen_version(keygen))
        script(os.path.join(d, "ssh"), "#!/bin/sh\nexit 3\n")
        self.assertIsNone(O.keygen_version(keygen))

    def test_the_version_is_asked_with_an_environment_built_from_nothing(self):
        d = os.path.join(self.t, "bin")
        os.makedirs(d)
        keygen = script(os.path.join(d, "ssh-keygen"), "#!/bin/sh\nexit 0\n")
        log = os.path.join(self.t, "env.log")
        script(os.path.join(d, "ssh"), "#!/bin/sh\nenv > '%s'\necho 'OpenSSH_9.9p1, x' >&2\n" % log)
        with mock.patch.dict(os.environ, {"SSH_AUTH_SOCK": "/nonexistent/agent", "SSH_ASKPASS": "/nonexistent/askpass", "LD_PRELOAD": ""}):
            self.assertEqual(O.keygen_version(keygen), "9.9p1")
        with open(log) as f:
            names = sorted(l.split("=", 1)[0] for l in f.read().splitlines() if "=" in l)
        self.assertEqual([n for n in names if n not in ("PWD", "SHLVL", "_", "OLDPWD")], ["LANG", "LC_ALL", "PATH"])

    @H.needs_owner_tools
    def test_the_make_doctor_line(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "owner_sig.py"), "sk-probe"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"\Aok: ssh-keygen \S+ verifies an sk-ssh-ed25519 and an sk-ecdsa signature \(the fixed vectors of tests/fixtures/owner-sig\)\n\Z")

    def test_make_doctor_line_when_the_key_tool_cannot_verify(self):
        out = io.StringIO()
        with mock.patch.object(O, "system_keygen", return_value="/x/ssh-keygen"), mock.patch.object(O, "keygen_version", return_value="7.9p1"), \
                mock.patch.object(O, "sk_probe", return_value=[(O.SK_ED, "sig-invalid: no"), (O.SK_EC, None)]), contextlib.redirect_stdout(out):
            self.assertEqual(O.main(["sk-probe"]), 0)
        self.assertEqual(out.getvalue(), "expected: ssh-keygen 7.9p1 does not verify %s (owner keys of those types are refused; OpenSSH 8.2 or newer verifies sk signatures)\n" % O.SK_ED)
        out = io.StringIO()
        with mock.patch.object(O, "system_keygen", side_effect=O.OwnerSigError("keygen-missing", "no ssh-keygen")), contextlib.redirect_stdout(out):
            self.assertEqual(O.main(["sk-probe"]), 0)
        self.assertTrue(out.getvalue().startswith("expected: no ssh-keygen to verify an sk signature with (keygen-missing: no ssh-keygen"), out.getvalue())


if __name__ == "__main__":
    unittest.main()
