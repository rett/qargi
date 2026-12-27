#!/usr/bin/env python3
"""qargi noticed and mark --why: notes from a manifest, dispositions, the report lines. Offline; temporary state.
Run: python3 tests/test_noticed.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, subprocess, sys, tempfile, unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, os.path.join(ROOT, "lib"))
import noticed as N  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.state, self.conf = os.path.join(self.t, "s"), os.path.join(self.t, "c")
        os.makedirs(self.state), os.makedirs(self.conf)
        self.env = dict(os.environ, HOME=self.t, QARGI_STATE=self.state, QARGI_CONF=self.conf)

    def q(self, *a):
        return subprocess.run([BIN, *a], capture_output=True, text=True, env=self.env)

    def run_dir(self, name, notes, sub=None):
        d = os.path.join(self.t, name, sub or "")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "manifest.json"), "w") as f:
            json.dump({"status": "DONE", "noticed_not_acted_on": notes}, f)
        return os.path.join(self.t, name)

    def ingest(self, sid, d):
        return subprocess.run(["python3", "-I", os.path.join(ROOT, "lib", "noticed.py"), "ingest", sid, d], capture_output=True, text=True, env=self.env)

    def events(self):
        return N.read_events(os.path.join(self.state, "events.jsonl"))


class Notes(Base):
    def test_ingest_records_once_and_redacts(self):
        d = self.run_dir("r1", ["the lint config ignores tests/", "token sk-ant-" "api03-ABCDEFGHIJKLMNOPQRSTUVWX was in the log", {"file": "a.py"}])
        self.assertIn("3 new", self.ingest("sesn_1", d).stdout)
        self.assertIn("nothing new", self.ingest("sesn_1", d).stdout)          # idempotent
        text = json.dumps(self.events())
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWX", text)
        self.assertIn("[redacted]", text)
        self.assertEqual(oct(os.stat(os.path.join(self.state, "events.jsonl")).st_mode & 0o777), "0o600")

    def test_team_members_are_separate(self):
        d = self.run_dir("r2", ["same words"], sub="build")
        self.run_dir("r2", ["same words"], sub="test")
        self.ingest("sesn_2", d)
        self.assertEqual(sorted(e["member"] for e in self.events()), ["build", "test"])

    def test_text_is_capped(self):
        self.ingest("sesn_3", self.run_dir("r3", ["word " * 200]))
        self.assertLessEqual(len(self.events()[0]["text"]), N.MAXLEN)

    def test_dispositions(self):
        self.ingest("sesn_4", self.run_dir("r4", ["one", "two"]))
        a, b = sorted(e["id"] for e in self.events())
        self.assertIn(a, self.q("noticed", "list").stdout)
        self.assertEqual(self.q("noticed", "resolve", a, "dismissed").returncode, 2)            # needs --why
        self.assertEqual(self.q("noticed", "resolve", a, "dismissed", "--why", "nonsense").returncode, 2)
        self.assertEqual(self.q("noticed", "resolve", a, "dismissed", "--why", "style").returncode, 0)
        self.assertEqual(self.q("noticed", "resolve", "nope", "accepted").returncode, 1)
        self.assertEqual(self.q("noticed", "resolve", b, "later").returncode, 2)
        listed = self.q("noticed", "list").stdout
        self.assertNotIn(a, listed)
        self.assertIn(b, listed)
        self.assertIn("dismissed", self.q("noticed", "list", "--all").stdout)
        self.assertEqual(self.q("noticed", "resolve", b, "followup").returncode, 0)

    def test_report_shows_counts_not_text(self):
        self.ingest("sesn_5", self.run_dir("r5", ["SECRET-NOTE-TEXT", "other"]))
        nid = self.events()[0]["id"]
        self.q("noticed", "resolve", nid, "accepted")
        r = self.q("report")
        self.assertIn("Noticed, not acted on", r.stdout)
        self.assertIn("1 open", r.stdout)
        self.assertIn("accepted 1", r.stdout)
        self.assertNotIn("SECRET-NOTE-TEXT", r.stdout)

    def test_summary_age(self):
        ev = [{"kind": "noticed", "id": "a", "ts": "2026-10-30T10:00:00Z", "text": "x"}]
        s = N.summary(ev, datetime(2026, 10, 30, 12, 0, 0, tzinfo=timezone.utc))
        self.assertEqual((s["open"], s["oldest_open_seconds"]), (1, 7200))


IDENT_A, IDENT_B, NONCE = "a" * 32, "b" * 32, "c" * 32


class RunNotes(Base):
    """ingest-run: the notes of the lead's saved copy of a local run (STATE/runs/RUNID), as local verify records them after its save."""

    def saved(self, notes=None, run="qargi.Ab12Cd", ident=IDENT_A, manifest=None):
        d = os.path.join(self.state, "runs", run)
        os.makedirs(os.path.join(d, "out"), exist_ok=True)
        with open(os.path.join(d, "attempt"), "w") as f:
            f.write("%s 1 %s\n" % (ident, NONCE))
        if manifest is None:
            manifest = json.dumps({"status": "DONE", "noticed_not_acted_on": notes or []})
        if isinstance(manifest, str):
            manifest = manifest.encode()
        with open(os.path.join(d, "out", "manifest.json"), "wb") as f:
            f.write(manifest)
        return d

    def ingest_run(self, d, label="fix-x"):
        return subprocess.run(["python3", "-I", os.path.join(ROOT, "lib", "noticed.py"), "ingest-run", d, label],
                              capture_output=True, text=True, env=self.env)

    def assertNothing(self, d, why):
        r = self.ingest_run(d)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "noticed: not recorded (%s)\n" % why, ""))
        self.assertEqual(self.events(), [])

    def test_records_once_under_the_run_and_its_slug(self):
        d = self.saved(["the changelog test still names the old flag", {"file": "a.py"}])
        r = self.ingest_run(d)
        self.assertEqual((r.returncode, r.stdout), (0, "noticed: 2 new note(s) recorded\n"), r.stderr)
        ev = self.events()
        self.assertEqual({(e["session"], e["member"]) for e in ev}, {("local:qargi.Ab12Cd", "fix-x")})
        self.assertIn('{"file": "a.py"}', [e["text"] for e in ev])
        listed = self.q("noticed", "list").stdout
        self.assertIn("local:qargi.Ab12Cd/fix-x  the changelog test still names the old flag", listed)
        self.assertEqual(self.ingest_run(d).stdout, "noticed: nothing new\n")          # a verify again records none
        self.assertEqual(len(self.events()), 2)
        self.assertEqual(oct(os.stat(os.path.join(self.state, "events.jsonl")).st_mode & 0o777), "0o600")

    def test_a_new_identity_records_new_notes(self):
        d = self.saved(["same words"])
        self.ingest_run(d)
        self.saved(["same words"], ident=IDENT_B)                      # the same directory name, prepared again
        self.assertEqual(self.ingest_run(d).stdout, "noticed: 1 new note(s) recorded\n")
        self.assertEqual(len({e["id"] for e in self.events()}), 2)

    def test_redacted_capped_and_bounded_in_number(self):
        secret = "sk-ant-" "api03-ABCDEFGHIJKLMNOPQRSTUVWX"
        d = self.saved(["token %s was in the log" % secret, "word " * 200] + ["note %d" % i for i in range(N.MAX_RUN_NOTES + 20)])
        r = self.ingest_run(d)
        self.assertEqual(r.stdout, "noticed: %d new note(s) recorded; 22 more not recorded (at most %d of one run)\n"
                         % (N.MAX_RUN_NOTES, N.MAX_RUN_NOTES))
        text = json.dumps(self.events())
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWX", text)
        self.assertIn("[redacted]", text)
        self.assertTrue(all(len(e["text"]) <= N.MAXLEN for e in self.events()))
        # the bound holds over every verify of the run: a second ingest adds none of the rest
        self.assertEqual(self.ingest_run(d).stdout, "noticed: nothing new; 22 more not recorded (at most %d of one run)\n" % N.MAX_RUN_NOTES)
        self.assertEqual(len(self.events()), N.MAX_RUN_NOTES)

    def test_a_lone_surrogate_does_not_break_the_list(self):
        d = self.saved(manifest='{"noticed_not_acted_on": ["half \\ud800 a pair"]}')
        self.assertEqual(self.ingest_run(d).stdout, "noticed: 1 new note(s) recorded\n")
        r = self.q("noticed", "list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("half ? a pair", r.stdout)

    def test_a_manifest_that_cannot_be_read_records_nothing(self):
        d = self.saved(["x"])
        m = os.path.join(d, "out", "manifest.json")
        real = os.path.join(self.t, "elsewhere.json")
        os.rename(m, real)
        os.symlink(real, m)
        self.assertNothing(d, "out/manifest.json of the saved copy is a link")
        os.unlink(m)
        self.assertNothing(d, "the saved copy holds no out/manifest.json")
        os.mkfifo(m)                                                    # never waits on it
        self.assertNothing(d, "out/manifest.json of the saved copy is not a regular file")
        os.unlink(m)
        self.saved(manifest=json.dumps({"noticed_not_acted_on": ["x" * N.MAX_MANIFEST]}))
        self.assertNothing(d, "out/manifest.json of the saved copy is larger than %d bytes" % N.MAX_MANIFEST)
        self.saved(manifest="[" * 100000)
        self.assertNothing(d, "out/manifest.json of the saved copy does not parse as JSON")
        self.saved(manifest="[]")
        self.assertNothing(d, "out/manifest.json of the saved copy is not a JSON object")
        self.saved(manifest='{"noticed_not_acted_on": "x"}')
        self.assertNothing(d, "noticed_not_acted_on in out/manifest.json of the saved copy is not a list")
        self.saved(manifest='{"status": "DONE"}')
        self.assertEqual(self.ingest_run(d).stdout, "noticed: nothing new\n")
        os.remove(os.path.join(d, "out", "manifest.json"))
        os.rmdir(os.path.join(d, "out"))
        os.symlink(os.path.join(self.t), os.path.join(d, "out"))
        self.assertNothing(d, "out of the saved copy is a link")

    def test_a_missing_or_bad_attempt_marker_records_nothing(self):
        d = self.saved(["x"])
        a = os.path.join(d, "attempt")
        os.remove(a)
        self.assertNothing(d, "the attempt marker of the saved copy is missing")
        with open(a, "w") as f:
            f.write("not-an-identity 1 %s\n" % NONCE)
        self.assertNothing(d, "the attempt marker of the saved copy does not begin with a prepared identity")
        with open(a, "w") as f:
            f.write(IDENT_A * 4)
        self.assertNothing(d, "the attempt marker of the saved copy is larger than %d bytes" % N.MAX_MARKER)
        os.remove(a)
        os.symlink(os.path.join(self.t, "nowhere"), a)
        self.assertNothing(d, "the attempt marker of the saved copy is a link")
        self.assertNothing(os.path.join(self.state, "runs", "qargi.Zz99Zz"), "no saved copy at %s (No such file or directory)"
                           % os.path.join(self.state, "runs", "qargi.Zz99Zz"))
        link = os.path.join(self.state, "runs", "qargi.Yy88Yy")
        os.symlink(d, link)
        self.assertNothing(link, "no saved copy at %s (a link)" % link)
        other = os.path.join(self.t, "notarun")
        os.makedirs(other)
        self.assertNothing(other, "%s is not the saved copy of a run (its name is not qargi.XXXXXX)" % other)

    def test_a_bad_call_and_a_store_that_cannot_be_written(self):
        d = self.saved(["x"])
        for label in ("", "Fix X", "a/b", "x" * 42):
            with self.subTest(label=label):
                self.assertEqual(self.ingest_run(d, label).returncode, 2)
        os.makedirs(os.path.join(self.state, "events.jsonl"))
        r = self.ingest_run(d)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("qargi: noticed: could not write", r.stderr)


class MarkWhy(Base):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.state, "sessions.json"), "w") as f:
            json.dump({"s1": {"instance": "i", "label": "l", "status": "archived", "review_state": "pending", "last_seen": "2026-10-30T10:00:00Z"}}, f)

    def row(self):
        with open(os.path.join(self.state, "sessions.json")) as f:
            return json.load(f)["s1"]

    def test_why_is_recorded_and_validated(self):
        self.assertNotEqual(self.q("mark", "s1", "rejected", "--why", "nonsense").returncode, 0)
        self.assertNotEqual(self.q("mark", "s1", "pending", "--why", "style").returncode, 0)
        self.assertNotEqual(self.q("mark", "nosuch", "applied").returncode, 0)
        self.assertEqual(self.row()["review_state"], "pending")
        self.assertEqual(self.q("mark", "s1", "rejected", "--why", "broke-check").returncode, 0)
        r = self.row()
        self.assertEqual((r["review_state"], r["review_reason"]), ("rejected", "broke-check"))
        self.assertTrue(r["reviewed_at"])
        self.assertIn("rejected: broke-check 1", self.q("report").stdout)
        self.q("mark", "s1", "pending")
        self.assertIsNone(self.row()["review_reason"])

    def test_mark_without_why_still_works(self):
        self.assertEqual(self.q("mark", "s1", "applied").returncode, 0)
        self.assertEqual(self.row()["review_state"], "applied")


if __name__ == "__main__":
    unittest.main()
