#!/usr/bin/env python3
"""The run-state reader (lib/run_state.py read, the stages command line): one fixture for each stage, and the two authorities, the gate's
(per-row, and open_runs itself) and the display's (snapshot), which must give every run the same stage on the same state: an ambiguous id, a
malformed line that names an id, a duplicate line, a row the registry's bytes do not hold, an oversized line and a registry that is not private
among them. A lenient snapshot counts the lines it passes over; the registry is read once, under its shared lock, and nothing is written.
Offline; real lifecycle records (lib/attempts.py), a real git repository. Run: python3 tests/test_run_state.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, fcntl, json, os, subprocess, sys, tempfile, threading, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import attempts as A  # noqa: E402
import merged as M  # noqa: E402
import run_state as RS  # noqa: E402
PY = os.path.join(ROOT, "lib", "run_state.py")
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
        self.project("app", path=self.repo, url=URL)
        self.rows, self.extra = [], []

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def project(self, name, **identity):
        with open(os.path.join(self.conf, "projects", name + ".json"), "w") as f:
            json.dump({"schema": 1, "project": name, "repo": identity}, f)

    def projects(self):
        return RS.projects_of(self.conf)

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

    # the three views of one state -------------------------------------------------------------------------------------------------

    def gate(self):
        """open_runs of each stored project, as feature finish, compact-check and move-check read it."""
        out = []
        for name, repo, url in self.projects():
            for run in RS.open_runs(self.state, repo, url):
                out.append((name, run[0], run[1], run[2], run[3], run[4], run.cls, run.apply_status, run.private_tip, run.private_branch,
                            run.repo, RS.closing(run)))
        return out

    def opened(self, runs):
        """The open runs of a read, in the form gate() gives them (WHAT words, by project, then registry order)."""
        out = []
        for name, _, _ in self.projects():
            for run in runs:
                if run.project == name and run.stage in RS.OPEN:
                    out.append((name, run[0], run[1], run[2], run[3], RS.WHAT[run.stage], run.cls, run.apply_status, run.private_tip,
                                run.private_branch, run.repo, RS.closing(run)))
        return out

    @staticmethod
    def full(runs):
        return [(r.run, r.project, r.stage, r.text, r.legacy, r.cls, r.apply_status, r.private_tip, r.private_branch, r.repo, r.url,
                 r.started, r.directory, r.verified_at, r.saved, r.output, r.liveness) for r in runs]

    def same(self, **kw):
        """The gate, the per-row read and the snapshot read agree about every run; returns the snapshot's runs."""
        per_row = RS.read(self.state, self.projects(), authority="per-row", **kw)
        snapshot = RS.read(self.state, self.projects(), authority="snapshot", **kw)
        self.assertEqual(self.full(snapshot), self.full(per_row))
        self.assertEqual(self.opened(snapshot), self.gate())
        self.assertEqual((snapshot.unread, per_row.unread), (0, 0))
        return snapshot

    def stages(self, runs):
        return {r.run: r.stage for r in runs}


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
        runs = self.same()
        stage = self.stages(runs)
        want = {"prepared": "prepared", "verified": "verified", "report": "verified", "applied": "applied", "merged": "merged",
                "building": "applied", "url_only": "merged", "closed": "closed", "cleaned": "cleaned", "failed": "inspection-failed",
                "outer": "held", "nested": "prepared", "legacy_verified": "verified", "legacy_applied": "applied", "legacy_merged": "merged",
                "legacy_prepared": "prepared", "legacy_gone": "gone", "elsewhere": "prepared"}
        self.assertEqual({k: stage[s[k]] for k in want}, want)
        self.assertEqual(set(stage.values()), set(RS.STAGES))
        by = {r.run: r for r in runs}
        self.assertEqual(by[s["report"]].text, "verified (a report): read it, then clean")
        self.assertEqual(by[s["verified"]].text, "verified, not applied")
        self.assertEqual(by[s["merged"]].text, "merged, not cleaned")
        self.assertTrue(by[s["legacy_verified"]].legacy)
        self.assertIn("legacy run", by[s["legacy_verified"]].text)
        self.assertFalse(by[s["verified"]].legacy)
        # a url-only row is tested against the stored project's repository, and belongs to it
        self.assertEqual((by[s["url_only"]].project, by[s["url_only"]].repo), ("app", None))
        # a row of no stored project is tested against its own repository and says so
        self.assertEqual(by[s["elsewhere"]].project, None)
        # output: the saved copy for a verified run, the member's file (marked) for a prepared one; liveness from RUN/dispatch.json
        self.assertEqual(by[s["verified"]].output, {"status": "BLOCKED", "source": "saved"})
        self.assertEqual(by[s["prepared"]].output, {"status": "DONE", "source": "member"})
        self.assertEqual(by[s["prepared"]].liveness, "prepared")
        self.assertEqual(by[s["verified"]].saved, os.path.join(self.state, "runs", "qargi.Ver123"))
        self.assertRegex(by[s["verified"]].verified_at, r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
        self.assertIsNone(by[s["cleaned"]].directory)
        self.assertEqual((by[s["legacy_gone"]].directory, by[s["prepared"]].directory), (False, True))
        self.assertEqual(by[s["building"]].apply_status, "built")
        self.assertEqual(by[s["applied"]].private_tip, self.on_agent)
        # a member's file never stages a lifecycle run: no manifest, no marker
        self.assertEqual(by[s["prepared"]].stage, "prepared")

    def test_an_apply_that_is_only_built_is_not_merged(self):
        run = self.lifecycle("qargi.Bui123")
        self.registry()
        self.applied(run, self.on_main, "built")               # its tip is on a long-lived branch already
        self.assertEqual([r[1:6:4] for r in self.gate()], [(run, "applied, not merged")])

    def test_the_project_and_base_selection_comes_before_any_read(self):
        s = self.build()
        seen = []
        with mock.patch.object(RS, "stage_of", wraps=RS.stage_of) as staged:
            runs = RS.read(self.state, self.projects(), authority="snapshot",
                           select=lambda run, project, base: seen.append((run, project, base)) or run == s["applied"])
        self.assertEqual([r.run for r in runs], [s["applied"]])
        self.assertEqual(staged.call_count, 1)
        self.assertEqual(len(seen), len(self.rows))
        self.assertIn((s["elsewhere"], None, "feature/dots"), seen)
        with mock.patch.object(RS, "stage_of") as staged:
            runs = RS.read(self.state, self.projects(), authority="snapshot",
                           select=lambda run, project, base: run in (s["cleaned"], s["closed"]))
        self.assertEqual(staged.call_count, 0)                # cleaned and closed rows are read no further
        self.assertEqual([r.stage for r in runs], ["closed", "cleaned"])

    def test_unknown_authority_and_a_lenient_gate_are_refused(self):
        with self.assertRaises(ValueError):
            RS.read(self.state, [], authority="per-row", lenient=True)
        with self.assertRaises(ValueError):
            RS.read(self.state, [], authority="listing")


class Authorities(Case):
    """The same answer about every run from the gate and from the snapshot, on states where the registry and the records disagree."""

    def base(self):
        self.prepared = self.lifecycle("qargi.Pre123")
        self.applied_run = self.lifecycle("qargi.App123")
        self.legacy_run = self.legacy("legacy-v", ("verified", "refs"))

    def finish(self):
        self.registry()
        self.applied(self.applied_run, self.on_agent)

    def test_an_ambiguous_id_fails_inspection_in_both(self):
        self.base()
        one = self.lifecycle("a/qargi.Amb123")
        two = self.lifecycle("b/qargi.Amb123", init=False)
        self.finish()
        stage = self.stages(self.same())
        self.assertEqual((stage[one], stage[two]), ("inspection-failed", "inspection-failed"))
        self.assertEqual((stage[self.prepared], stage[self.applied_run]), ("prepared", "applied"))

    def test_a_duplicate_line_fails_inspection_in_both(self):
        self.base()
        self.rows.append(dict(self.rows[0]))
        self.finish()
        runs = self.same()
        self.assertEqual([r.stage for r in runs if r.run == self.prepared], ["inspection-failed", "inspection-failed"])

    def test_a_malformed_line_that_names_the_id_and_a_row_the_bytes_do_not_hold(self):
        # One physical line holds two rows split by a form feed: the listing (text lines) reads both rows, the authority (byte lines) reads one
        # line that does not parse. The first row's id is in its bytes (ambiguous malformed line); the second spells its id with escapes, so no
        # line of the bytes is its own (absent from the registry). Both fail inspection in both modes; the other rows keep their stages.
        self.base()
        held = self.lifecycle("qargi.Fom123")
        missing = self.lifecycle("qargi.Mis123")
        first, second = self.rows.pop(), self.rows.pop()
        self.assertEqual((first["run"], second["run"]), (missing, held))
        escaped = A.encode(first).rstrip(b"\n").replace(b"qargi.Mis123", b"qargi.Mis\\u0031\\u0032\\u0033")
        self.extra.append(A.encode(second).rstrip(b"\n") + b"\x0c" + escaped + b"\n")
        self.finish()
        self.assertNotIn(b"qargi.Mis123", self.extra[0])
        stage = self.stages(self.same())
        self.assertEqual((stage[held], stage[missing]), ("inspection-failed", "inspection-failed"))
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), ("prepared", "applied", "verified"))
        for store in (A.Store(held), A.Store(missing)):
            with self.assertRaises(A.Refuse):
                store.show()

    def test_an_oversized_line_and_a_registry_that_is_not_private_fail_every_lifecycle_run_in_both(self):
        self.base()
        self.row(os.path.join(self.root, "big"), slug="x" * (A.MAX_RECORD + 1))
        self.finish()
        stage = self.stages(self.same())
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), ("inspection-failed",) * 2 + ("verified",))
        self.rows.pop()
        self.registry(0o644)
        stage = self.stages(self.same())
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), ("inspection-failed",) * 2 + ("verified",))

    def test_a_state_directory_that_is_not_private_fails_every_lifecycle_run_in_both(self):
        self.base()
        self.finish()
        os.chmod(self.state, 0o750)
        stage = self.stages(self.same())
        self.assertEqual((stage[self.prepared], stage[self.applied_run], stage[self.legacy_run]), ("inspection-failed",) * 2 + ("verified",))

    def test_a_bad_lock_fails_every_lifecycle_run_in_both(self):
        self.base()
        self.finish()
        lock = os.path.join(self.state, "local-runs.jsonl.lock")
        os.unlink(lock)
        os.mkdir(lock)
        stage = self.stages(self.same())
        self.assertEqual((stage[self.prepared], stage[self.applied_run]), ("inspection-failed",) * 2)

    def test_a_line_the_strict_read_refuses_is_an_error_and_a_lenient_snapshot_counts_it(self):
        self.base()
        self.finish()
        clean = self.full(RS.read(self.state, self.projects(), authority="snapshot"))
        with open(os.path.join(self.state, "local-runs.jsonl"), "ab") as f:
            f.write(b"not json, it names qargi.Pre123\n" + A.encode({"run": "relative"}) + b"\xff\xfe\n")
        for authority in ("per-row", "snapshot"):
            with self.assertRaises(RS.OpenRunsError):
                RS.read(self.state, self.projects(), authority=authority)
        with self.assertRaises(RS.OpenRunsError):
            self.gate()
        lenient = RS.read(self.state, self.projects(), authority="snapshot", lenient=True)
        self.assertEqual(lenient.unread, 3)
        # the run whose id the unread line holds fails inspection, as the gate's authority would make it; the others are as before
        want = [row if row[0] != self.prepared else row[:2] + ("inspection-failed", RS.INSPECTION_FAILED) + row[4:15] + (None, None)
                for row in clean]
        self.assertEqual(self.full(lenient), want)

    def test_an_unreadable_or_absent_registry(self):
        self.assertEqual(RS.read(self.state, self.projects(), authority="snapshot"), [])
        os.mkdir(os.path.join(self.state, "local-runs.jsonl"))
        for authority, lenient in (("per-row", False), ("snapshot", False), ("snapshot", True)):
            with self.assertRaises(RS.OpenRunsError):
                RS.read(self.state, self.projects(), authority=authority, lenient=lenient)


class Snapshot(Case):
    def test_the_registry_is_read_once_under_its_shared_lock_and_nothing_is_written(self):
        """600 rows: 560 cleaned, 30 prepared, 10 applied and merged. The snapshot reads the registry once, parses the journal once and resolves the
        repository once; the per-row path reads the registry again for each lifecycle row."""
        applied = []
        for i in range(40):
            run = self.lifecycle("qargi.R%05d" % i)
            if i >= 30:
                applied.append(run)
        for i in range(560):
            self.row(os.path.join(self.root, "qargi.C%05d" % i), lifecycle=1, cleaned="2026-12-02T00:00:00Z")
        self.registry()
        for run in applied:
            self.applied(run, self.on_main)
        lock = os.path.join(self.state, "local-runs.jsonl.lock")
        os.unlink(lock)

        def tree():
            out = {}
            for d, dirs, files in os.walk(self.state):
                for n in dirs + files:
                    st = os.lstat(os.path.join(d, n))
                    out[os.path.join(d, n)] = (st.st_mode, st.st_size, st.st_mtime_ns)
            return out
        before = tree()
        reads, real = [], A.read_at

        def read_at(fd, name, *a, **k):
            if name == "local-runs.jsonl":
                reads.append(name)
            return real(fd, name, *a, **k)
        with mock.patch.object(A, "read_at", side_effect=read_at), \
                mock.patch.object(A.Store, "_registry_lock", side_effect=AssertionError("a per-row registry read")), \
                mock.patch.object(M, "journal_records", wraps=M.journal_records) as journal, \
                mock.patch.object(M, "journal_keys", wraps=M.journal_keys) as common:
            runs = RS.read(self.state, self.projects(), authority="snapshot")
        self.assertEqual(len(runs), 600)
        self.assertEqual(reads, ["local-runs.jsonl"])
        self.assertEqual(journal.call_count, 1)
        self.assertEqual(common.call_count, 1)
        self.assertEqual(sum(r.stage == "merged" for r in runs), 10)
        self.assertEqual(sum(r.stage == "prepared" for r in runs), 30)
        self.assertEqual(tree(), before)                       # no lock file made, nothing written
        reads.clear()
        with mock.patch.object(A, "read_at", side_effect=read_at):
            per_row = RS.read(self.state, self.projects(), authority="per-row")
        self.assertEqual(len(reads), 30 * 2 + 10)                # the gate's path: twice for each prepared run (observe, verified), once for an applied one
        self.assertEqual(self.full(per_row), self.full(runs))

    def test_the_snapshot_waits_for_a_writer_of_the_registry(self):
        self.lifecycle("qargi.Pre123")
        self.registry()
        lock = os.open(os.path.join(self.state, "local-runs.jsonl.lock"), os.O_RDWR)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        done = []
        reader = threading.Thread(target=lambda: done.append(RS.read(self.state, self.projects(), authority="snapshot")))
        reader.start()
        reader.join(0.5)
        self.assertEqual(done, [])
        fcntl.flock(lock, fcntl.LOCK_UN)
        reader.join(10)
        self.assertEqual([r.stage for r in done[0]], ["prepared"])


class Command(Case):
    def stages_cli(self, dirs, *flags):
        return subprocess.run([sys.executable, "-I", PY, "stages", "--state", self.state, "--conf", self.conf, *flags],
                              input=b"".join(os.fsencode(d) + b"\0" for d in dirs), capture_output=True, timeout=60)

    def test_stages_by_directory(self):
        prepared = self.lifecycle("qargi.Pre123")
        merged = self.lifecycle("qargi.Mer123")
        url_only = self.lifecycle("qargi.Url123", repo=None, url=URL)
        self.registry()
        self.applied(merged, self.on_main)
        self.applied(url_only, self.on_main)
        os.symlink(prepared, os.path.join(self.root, "link"))
        dirs = [merged, os.path.join(self.root, "link"), url_only, os.path.join(self.root, "unknown")]
        r = self.stages_cli(dirs)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertEqual(r.stdout.split(b"\0"), [os.fsencode(dirs[0]), b"merged", os.fsencode(dirs[1]), b"prepared",
                                                 os.fsencode(dirs[2]), b"merged", os.fsencode(dirs[3]), b"unregistered", b""])

    def test_a_damaged_registry(self):
        prepared = self.lifecycle("qargi.Pre123")
        self.registry()
        with open(os.path.join(self.state, "local-runs.jsonl"), "ab") as f:
            f.write(b"not json\n")
        r = self.stages_cli([prepared])
        self.assertEqual((r.returncode, r.stdout), (2, b""))
        self.assertEqual(r.stderr, b"qargi: cannot read the open-run registry (unreadable or malformed records)\n")
        r = self.stages_cli([prepared], "--lenient")
        self.assertEqual((r.returncode, r.stdout), (0, os.fsencode(prepared) + b"\0prepared\0"))
        self.assertEqual(r.stderr, b"qargi: 1 line of the lead's registry of local runs cannot be read; a run that only it names shows as unregistered\n")
        self.assertEqual(self.stages_cli([prepared], "--frob").returncode, 2)


if __name__ == "__main__":
    unittest.main()
