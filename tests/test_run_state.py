#!/usr/bin/env python3
"""lib/run_state.py open_runs on real lifecycle records (lib/attempts.py) and a real git repository: one run for each stage, and the states where the registry
and a run's own record disagree. Offline. Run: python3 tests/test_run_state.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, fcntl, json, os, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import attempts as A  # noqa: E402
import run_state as RS  # noqa: E402
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
URL = "https://example.invalid/acme/app"


class Case(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="rs."))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.root])
        self.state, self.conf, self.repo = (os.path.join(self.root, d) for d in ("state", "conf", "repo"))
        os.makedirs(self.state, mode=0o700)
        os.chmod(self.state, 0o700)
        os.makedirs(os.path.join(self.conf, "projects"))
        os.makedirs(self.repo)
        env = mock.patch.dict(os.environ, QARGI_STATE=self.state, QARGI_CONF=self.conf, DA_NOSETUP="1", **GIT_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "one")
        self.on_main = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "agent/x")
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.on_agent = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.rows, self.extra = [], []

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def write(self, path, data, mode=0o600):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, mode)

    @contextlib.contextmanager
    def locked(self, store):
        fd = store.open_lock()
        if fd != 7:
            os.dup2(fd, 7)
            os.close(fd)
        fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            os.close(7)

    def row(self, run, **fields):
        r = dict({"run": run, "slug": os.path.basename(run), "ability": "build", "base": "feature/dots", "started": "2026-12-01T00:00:00Z",
                  "class": "write", "repo": self.repo}, **fields)
        for key in [k for k, v in r.items() if v is None]:
            del r[key]
        self.rows.append(r)
        return r

    def lifecycle(self, name, init=True, **fields):
        run = os.path.join(self.root, name)
        os.makedirs(run, mode=0o700, exist_ok=True)
        if init:
            store = A.Store(run)
            with self.locked(store):
                store.init(b"lead refs\n", epoch=10, base="feature/dots", base_sha="a" * 40)
        self.row(run, lifecycle=1, **fields)
        return run

    def legacy(self, name, *markers, directory=True, **fields):
        run = os.path.join(self.root, name)
        if directory:
            os.makedirs(run)
        for marker, text in markers:
            with open(os.path.join(run, marker), "w") as f:
                f.write(text)
        self.row(run, **fields)
        return run

    def registry(self, mode=0o600):
        lines = [A.encode(r) for r in self.rows] + self.extra
        self.write(os.path.join(self.state, "local-runs.jsonl"), b"".join(lines), mode)

    def verify(self, run, saved_status="DONE"):
        """A verified attempt: the lead's saved copy with its marker (and a manifest), then the verification record."""
        store = A.Store(run)
        with self.locked(store):
            marker = store.prepare_save().encode()
            saved = os.path.join(self.state, "runs", store.id)
            self.write(os.path.join(saved, "attempt"), marker)
            self.write(os.path.join(saved, "out", "manifest.json"), json.dumps({"status": saved_status}).encode())
            store.verified(b"verified refs\n")

    def applied(self, run, tip, status="done"):
        self.write(os.path.join(self.state, "apply", os.path.basename(run) + ".json"),
                   A.encode(dict(schema=1, run=run, branch="agent/x", status=status, tip=tip)))

    def member_files(self, run, status="DONE"):
        """What a member can write in its run: a manifest, and markers that would stage a legacy run."""
        self.write(os.path.join(run, "out", "manifest.json"), json.dumps({"status": status}).encode(), 0o644)
        for marker in ("verified", "applied"):
            self.write(os.path.join(run, marker), ("agent/x %s\n" % self.on_main).encode(), 0o644)

    def gate(self):
        return RS.open_runs(self.state, self.repo, URL)

    def stages(self):
        return {run[0]: run[4] for run in self.gate()}


class Stages(Case):
    def build(self):
        s = {}
        s["prepared"] = self.lifecycle("qargi.Pre123")
        self.member_files(s["prepared"])                  # the member's manifest and markers decide nothing
        s["verified"] = self.lifecycle("qargi.Ver123")
        s["report"] = self.lifecycle("qargi.Rev123", **{"class": "read-only"})
        s["applied"] = self.lifecycle("qargi.App123")
        s["merged"] = self.lifecycle("qargi.Mer123")
        s["building"] = self.lifecycle("qargi.Bui123")
        s["url_only"] = self.lifecycle("qargi.Url123", repo=None, url=URL)
        s["closed"] = self.lifecycle("qargi.Clo123", closed="2026-12-02T00:00:00Z")
        s["cleaned"] = self.lifecycle("qargi.Cle123", init=False, cleaned="2026-12-02T00:00:00Z")
        s["failed"] = self.lifecycle("qargi.Fai123", init=False)          # registered, with no lifecycle record
        s["outer"] = self.legacy("outer")
        s["nested"] = self.lifecycle("outer/qargi.Nes123")
        s["legacy_verified"] = self.legacy("legacy-v", ("verified", "refs"))
        s["legacy_applied"] = self.legacy("legacy-a", ("applied", "agent/x %s\n" % self.on_agent))
        s["legacy_merged"] = self.legacy("legacy-m", ("applied", "agent/x %s\n" % self.on_main))
        s["legacy_prepared"] = self.legacy("legacy-p")
        s["legacy_gone"] = self.legacy("legacy-g", directory=False)
        s["elsewhere"] = self.lifecycle("qargi.Els123", repo=os.path.join(self.root, "other"))
        self.registry()
        for name in ("verified", "report"):
            self.verify(s[name], "BLOCKED")
        self.member_files(s["verified"])
        self.applied(s["applied"], self.on_agent)
        self.applied(s["merged"], self.on_main)
        self.applied(s["building"], self.on_agent, "built")
        self.applied(s["url_only"], self.on_main)
        return s

    def test_one_fixture_for_each_stage(self):
        s = self.build()
        runs = {run[0]: run for run in self.gate()}
        want = {"prepared": "prepared", "verified": "verified", "report": "verified", "applied": "applied", "building": "applied", "failed": "inspection-failed",
                "outer": "held", "nested": "prepared", "legacy_verified": "verified", "legacy_applied": "applied", "legacy_prepared": "prepared"}
        self.assertEqual({run: r[4] for run, r in runs.items()}, {s[k]: RS.WHAT[v] for k, v in want.items()})   # not listed: the merged, closed and cleaned ones
        self.assertEqual(set(want.values()), set(RS.WHAT))
        self.assertEqual((runs[s["building"]].apply_status, runs[s["applied"]].private_tip, runs[s["report"]].cls), ("built", self.on_agent, "read-only"))
        for name, advice in (("prepared", "qargi local verify"), ("verified", "qargi local close"), ("report", "qargi local clean"), ("applied", "qargi feature merge"),
                             ("building", "preserve and inspect"), ("failed", "preserve the run"), ("outer", "overlapping registrations")):
            self.assertIn(advice, RS.closing(runs[s[name]]))

    def test_a_run_known_by_its_url_alone_is_one_of_the_project(self):
        run = self.lifecycle("qargi.Url123", repo=None, url=URL)
        self.registry()
        self.assertEqual(self.stages(), {run: "prepared, not verified"})

    def test_an_apply_that_is_only_built_is_not_merged(self):
        run = self.lifecycle("qargi.Bui123")
        self.registry()
        self.applied(run, self.on_main, "built")               # its tip is on a long-lived branch already
        self.assertEqual(self.stages(), {run: "applied, not merged"})


PREPARED, VERIFIED, APPLIED, FAILED = (RS.WHAT[k] for k in ("prepared", "verified", "applied", "inspection-failed"))


class Authorities(Case):
    def base(self):
        self.prepared = self.lifecycle("qargi.Pre123")
        self.applied_run = self.lifecycle("qargi.App123")
        self.legacy_run = self.legacy("legacy-v", ("verified", "refs"))

    def finish(self):
        self.registry()
        self.applied(self.applied_run, self.on_agent)

    def test_an_ambiguous_id_fails_inspection(self):
        self.base()
        one = self.lifecycle("a/qargi.Amb123")
        two = self.lifecycle("b/qargi.Amb123", init=False)
        self.finish()
        stage = self.stages()
        self.assertEqual((stage[one], stage[two]), (FAILED, FAILED))
        self.assertEqual((stage[self.prepared], stage[self.applied_run]), (PREPARED, APPLIED))

    def test_a_duplicate_line_fails_inspection(self):
        self.base()
        self.rows.append(dict(self.rows[0]))
        self.finish()
        self.assertEqual([r[4] for r in self.gate() if r[0] == self.prepared], [RS.INSPECTION_FAILED] * 2)

    def test_a_malformed_line_that_names_the_id_and_a_row_the_bytes_do_not_hold(self):
        # A form feed splits one line of bytes, which is what a run's authority reads, into two lines of text, which is what the listing reads.
        self.base()
        held = self.lifecycle("qargi.Fom123")
        missing = self.lifecycle("qargi.Mis123")
        first, second = self.rows.pop(), self.rows.pop()
        self.assertEqual((first["run"], second["run"]), (missing, held))
        escaped = A.encode(first).rstrip(b"\n").replace(b"qargi.Mis123", b"qargi.Mis\\u0031\\u0032\\u0033")
        self.extra.append(A.encode(second).rstrip(b"\n") + b"\x0c" + escaped + b"\n")
        self.finish()
        self.assertNotIn(b"qargi.Mis123", self.extra[0])
        stage = self.stages()
        self.assertEqual((stage[held], stage[missing]), (FAILED, FAILED))
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), (PREPARED, APPLIED, VERIFIED))
        for store in (A.Store(held), A.Store(missing)):
            with self.assertRaises(A.Refuse):
                store.show()

    def test_an_oversized_line_and_a_registry_that_is_not_private_fail_every_lifecycle_run(self):
        self.base()
        self.row(os.path.join(self.root, "big"), slug="x" * (A.MAX_RECORD + 1))
        self.finish()
        stage = self.stages()
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), (FAILED,) * 2 + (VERIFIED,))
        self.rows.pop()
        self.registry(0o644)
        stage = self.stages()
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), (FAILED,) * 2 + (VERIFIED,))

    def test_a_state_directory_that_is_not_private_fails_every_lifecycle_run(self):
        self.base()
        self.finish()
        os.chmod(self.state, 0o750)
        stage = self.stages()
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), (FAILED,) * 2 + (VERIFIED,))

    def test_a_bad_lock_fails_every_lifecycle_run(self):
        self.base()
        self.finish()
        lock = os.path.join(self.state, "local-runs.jsonl.lock")
        os.unlink(lock)
        os.mkdir(lock)
        stage = self.stages()
        self.assertEqual((stage[self.prepared], stage[self.applied_run]), (FAILED,) * 2)

    def test_a_line_that_cannot_be_read_is_an_error_of_the_whole_read(self):
        self.base()
        self.finish()
        path = os.path.join(self.state, "local-runs.jsonl")
        with open(path, "rb") as f:
            good = f.read()
        for bad in (b"not json\n", A.encode({"run": "relative"}), b"\xff\xfe\n"):
            self.write(path, good + bad)
            self.assertRaises(RS.OpenRunsError, self.gate)

    def test_an_absent_registry_has_no_runs_and_an_unreadable_one_is_an_error(self):
        self.assertEqual(self.gate(), [])
        os.mkdir(os.path.join(self.state, "local-runs.jsonl"))
        self.assertRaises(RS.OpenRunsError, self.gate)


if __name__ == "__main__":
    unittest.main()
