#!/usr/bin/env python3
"""The carry script of the CI (.github/carry.py): a push whose tree equals the tree of an earlier run that passed the whole suite
carries that verdict; anything else answers carried=false. No network: the answers of the GitHub API are fixture files (CARRY_FIXTURES),
and a small git repository in a temporary directory has the shape of a release finish (the release head h, the master merge nm, and
the merge of nm into develop). One case runs the script against a local HTTP server to cover the real request path.
Run: python3 tests/test_ci_carry.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import http.server, json, os, shutil, subprocess, tempfile, threading, unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, ".github", "carry.py")
REPO = "owner/proj"
OTHER = "stranger/proj"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env={**os.environ, **GIT_ENV})
    assert p.returncode == 0, "git %s: %s" % (" ".join(args), p.stderr)
    return p.stdout.strip()


def when(**delta):
    return (datetime.now(timezone.utc) - timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def key(path, head_sha=None):
    return path.strip("/").replace("/", "__") + ("@" + head_sha if head_sha else "")


def shards(**conclusions):
    """The job list of a whole-suite run: five shards and `result`, success unless a conclusion says otherwise (name with _ for a space)."""
    names = ["shard %d of 5" % i for i in range(1, 6)] + ["result"]
    return [{"name": n, "conclusion": conclusions.get(n.replace(" ", "_"), "success")} for n in names]


class World:
    """A repository shaped like a release finish, a fixture directory, and a way to run the script in it."""

    def __init__(self, develop_moved=False):
        self.dir = tempfile.mkdtemp(prefix="carry.")
        self.repo = os.path.join(self.dir, "repo")
        self.fix = os.path.join(self.dir, "fix")
        os.makedirs(self.repo)
        os.makedirs(self.fix)
        g = lambda *a: git(self.repo, *a)
        g("init", "-q", "-b", "develop")
        self.write("a.txt", "one\n")
        g("add", "."); g("commit", "-q", "-m", "base")
        self.base = g("rev-parse", "HEAD")                      # master == develop here: the base of the pull request
        g("branch", "master")
        g("checkout", "-q", "-b", "release/1")
        self.write("VERSION", "1\n")
        g("add", "."); g("commit", "-q", "-m", "bump")
        self.h = g("rev-parse", "HEAD")                          # the release head the pull request ran on
        g("checkout", "-q", "master")
        g("merge", "-q", "--no-ff", "-m", "Merge branch release/1", "release/1")
        self.nm = g("rev-parse", "HEAD")                         # the master merge (tagged)
        g("checkout", "-q", "develop")
        if develop_moved:
            self.write("b.txt", "other feature\n")
            g("add", "."); g("commit", "-q", "-m", "another feature")
        g("merge", "-q", "--no-ff", "-m", "Merge tag 1 into develop", "master")
        self.head = g("rev-parse", "HEAD")                       # the pushed commit
        self.tree = g("rev-parse", "HEAD^{tree}")
        self.out = os.path.join(self.dir, "output")
        self.summary = os.path.join(self.dir, "summary")
        self.reset()

    def reset(self):
        """No fixture but an empty list of runs at each candidate (the answer of GitHub for a commit that no run tested)."""
        shutil.rmtree(self.fix, ignore_errors=True)
        os.makedirs(self.fix)
        for sha in (self.nm, self.h):
            self.runs(sha)

    def write(self, name, text):
        with open(os.path.join(self.repo, name), "w") as f:
            f.write(text)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- the fixtures
    def put(self, name, doc, raw=False):
        with open(os.path.join(self.fix, name + ".json"), "w") as f:
            f.write(doc if raw else json.dumps(doc))

    def status(self, name, code):
        with open(os.path.join(self.fix, name + ".status"), "w") as f:
            f.write(str(code))

    def runs_key(self, sha):
        return key("/repos/%s/actions/workflows/test.yml/runs" % REPO, sha)

    def jobs_key(self, run_id):
        return key("/repos/%s/actions/runs/%d/jobs" % (REPO, run_id))

    def run(self, rid, sha, event="push", repository=REPO, conclusion="success", started=None, prs=None, path=".github/workflows/test.yml",
            status="completed"):
        r = {"id": rid, "path": path, "event": event, "status": status, "conclusion": conclusion, "head_sha": sha,
             "head_repository": {"full_name": repository}, "run_started_at": started or when(hours=3), "pull_requests": prs or []}
        return r

    def pr(self, base_sha=None, base_ref="master", head_sha=None, url_repo=REPO):
        side = lambda ref, sha: {"ref": ref, "sha": sha, "repo": {"url": "https://api.github.com/repos/" + url_repo}}
        return {"number": 7, "head": side("release/1", head_sha or self.h), "base": side(base_ref, base_sha or self.base)}

    def runs(self, sha, *runs):
        self.put(self.runs_key(sha), {"total_count": len(runs), "workflow_runs": list(runs)})

    def jobs(self, run_id, jobs=None):
        self.put(self.jobs_key(run_id), {"total_count": len(jobs or shards()), "jobs": jobs if jobs is not None else shards()})

    # ---- the script
    def carry(self, env=None, cwd=None, fixtures=True):
        e = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", ""), "GITHUB_REPOSITORY": REPO, "GITHUB_SHA": self.head,
             "GITHUB_OUTPUT": self.out, "GITHUB_STEP_SUMMARY": self.summary, "GITHUB_SERVER_URL": "https://github.com"}
        if fixtures:
            e["CARRY_FIXTURES"] = self.fix
        e.update(env or {})
        for f in (self.out, self.summary):
            if os.path.exists(f):
                os.remove(f)
        p = subprocess.run(["python3", "-I", SCRIPT], cwd=cwd or self.repo, env=e, capture_output=True, text=True, timeout=60)
        outputs = {}
        if os.path.exists(self.out):
            with open(self.out) as f:
                outputs = dict(l.rstrip("\n").split("=", 1) for l in f if "=" in l)
        return p, outputs


SHARED = {}


def shared_world():
    """One repository for the cases that only change fixtures (making it takes more time than a case)."""
    if "w" not in SHARED:
        SHARED["w"] = World()
    SHARED["w"].reset()
    return SHARED["w"]


def tearDownModule():
    for w in SHARED.values():
        w.close()


class Carry(unittest.TestCase):
    def setUp(self):
        self.w = shared_world()

    def assertCarried(self, p, out, run_id):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out.get("carried"), "true", p.stdout + p.stderr)
        self.assertEqual(out["carried_from"], "https://github.com/%s/actions/runs/%d" % (REPO, run_id))
        self.assertEqual(out["tree"], self.w.tree)
        self.assertIn("carried the verdict of the whole suite of https://github.com/%s/actions/runs/%d" % (REPO, run_id), p.stdout)

    def assertRefused(self, p, out, why):
        self.assertEqual(p.returncode, 0, p.stderr)         # it never fails the job
        self.assertEqual(out.get("carried"), "false", p.stdout + p.stderr)
        self.assertEqual(out.get("carried_from"), "")
        self.assertIn("not carried", p.stdout)
        self.assertIn(why, p.stdout, p.stdout)
        with open(self.w.summary) as f:
            self.assertIn("not carried", f.read())

    # ---- carried
    def test_the_push_run_of_the_master_merge_is_carried(self):
        w = self.w
        w.runs(w.nm, w.run(101, w.nm))
        w.jobs(101)
        p, out = w.carry()
        self.assertCarried(p, out, 101)
        with open(w.summary) as f:
            self.assertIn("carried the verdict", f.read())

    def test_the_pull_request_run_of_the_release_head_into_master_is_carried(self):
        w = self.w
        w.runs(w.nm)                                                # the master merge has no run (master is not a push trigger)
        w.runs(w.h, w.run(202, w.h, event="pull_request", prs=[w.pr()]))
        w.jobs(202)
        p, out = w.carry()
        self.assertCarried(p, out, 202)

    def test_the_pull_request_base_may_be_a_later_ancestor_of_the_head(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h, w.run(203, w.h, event="pull_request", prs=[w.pr(base_sha=w.h)]))    # the head is its own ancestor
        w.jobs(203)
        self.assertCarried(*w.carry(), 203)

    def test_the_first_qualifying_run_of_several_is_taken(self):
        w = self.w
        w.runs(w.nm, w.run(1, w.nm, repository=OTHER), w.run(2, w.nm, conclusion="failure"), w.run(3, w.nm), w.run(4, w.nm))
        w.jobs(3)
        w.jobs(4)
        self.assertCarried(*w.carry(), 3)

    def test_a_run_a_little_under_the_age_limit_is_carried(self):
        w = self.w
        w.runs(w.nm, w.run(5, w.nm, started=when(days=6, hours=20)))
        w.jobs(5)
        self.assertCarried(*w.carry(), 5)

    def test_the_age_limit_is_set_by_the_environment(self):
        w = self.w
        w.runs(w.nm, w.run(6, w.nm, started=when(days=2)))
        w.jobs(6)
        self.assertCarried(*w.carry({"CARRY_MAX_AGE_DAYS": "3"}), 6)
        p, out = w.carry({"CARRY_MAX_AGE_DAYS": "1"})
        self.assertRefused(p, out, "older than 1 days")

    def test_the_server_url_names_the_run(self):
        w = self.w
        w.runs(w.nm, w.run(7, w.nm))
        w.jobs(7)
        p, out = w.carry({"GITHUB_SERVER_URL": "https://ghe.example.invalid"})
        self.assertEqual(out["carried_from"], "https://ghe.example.invalid/%s/actions/runs/7" % REPO)

    # ---- refused: the source run
    def test_a_fork_run_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(11, w.nm, repository=OTHER))
        w.jobs(11)
        self.assertRefused(*w.carry(), "another repository (a fork)")

    def test_a_fast_tier_pull_request_run_is_refused(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h, w.run(12, w.h, event="pull_request", prs=[w.pr()]))
        w.jobs(12, [{"name": "fast tier and changed areas", "conclusion": "success"}, {"name": "result", "conclusion": "success"}])
        self.assertRefused(*w.carry(), "no job 'shard 1 of 5'")

    def test_a_run_with_a_failed_shard_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(13, w.nm))
        w.jobs(13, shards(shard_3_of_5="failure"))
        self.assertRefused(*w.carry(), "job 'shard 3 of 5' did not succeed")

    def test_a_run_with_a_skipped_shard_or_result_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(14, w.nm))
        w.jobs(14, shards(result="skipped"))
        self.assertRefused(*w.carry(), "job 'result' did not succeed")
        w.jobs(14, shards(shard_1_of_5="skipped"))                  # a run that was itself carried skipped its shards
        self.assertRefused(*w.carry(), "job 'shard 1 of 5' did not succeed")

    def test_a_run_missing_the_result_job_or_a_shard_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(15, w.nm))
        w.jobs(15, [j for j in shards() if j["name"] != "result"])
        self.assertRefused(*w.carry(), "no job 'result'")
        w.jobs(15, [j for j in shards() if j["name"] != "shard 5 of 5"])
        self.assertRefused(*w.carry(), "no job 'shard 5 of 5'")

    def test_a_run_older_than_the_limit_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(16, w.nm, started=when(days=8)))
        w.jobs(16)
        self.assertRefused(*w.carry(), "older than 7 days")

    def test_a_run_with_no_usable_date_is_refused(self):
        w = self.w
        r = w.run(17, w.nm, started="last tuesday")
        w.runs(w.nm, r)
        w.jobs(17)
        self.assertRefused(*w.carry(), "no usable date")

    def test_a_manual_run_is_never_a_source(self):
        w = self.w
        w.runs(w.nm, w.run(18, w.nm, event="workflow_dispatch"))
        w.jobs(18)
        self.assertRefused(*w.carry(), "a workflow_dispatch run")

    def test_a_run_that_did_not_succeed_or_is_not_complete_is_refused(self):
        w = self.w
        for conclusion, status in (("failure", "completed"), ("cancelled", "completed"), (None, "in_progress"), ("success", "queued")):
            w.runs(w.nm, w.run(19, w.nm, conclusion=conclusion, status=status))
            w.jobs(19)
            self.assertRefused(*w.carry(), "did not succeed")

    def test_a_run_of_another_workflow_or_another_commit_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(20, w.nm, path=".github/workflows/release.yml"))
        w.jobs(20)
        self.assertRefused(*w.carry(), "another workflow")
        w.runs(w.nm, w.run(20, w.base))
        self.assertRefused(*w.carry(), "another commit")

    def test_a_run_with_a_ref_suffix_on_its_path_is_accepted(self):
        w = self.w
        w.runs(w.nm, w.run(21, w.nm, path=".github/workflows/test.yml@refs/heads/develop"))
        w.jobs(21)
        self.assertCarried(*w.carry(), 21)

    def test_a_run_id_that_is_not_a_number_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run("1\ncarried=true", w.nm))
        self.assertRefused(*w.carry(), "no numeric id")

    # ---- refused: the pull request
    def test_a_pull_request_whose_base_is_not_an_ancestor_is_refused(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h, w.run(31, w.h, event="pull_request", prs=[w.pr(base_sha=w.nm)]))     # nm is a descendant of h, not an ancestor
        w.jobs(31)
        self.assertRefused(*w.carry(), "is not an ancestor of the commit")

    def test_a_pull_request_with_an_unknown_base_commit_is_refused(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h, w.run(32, w.h, event="pull_request", prs=[w.pr(base_sha="1" * 40)]))
        w.jobs(32)
        self.assertRefused(*w.carry(), "is not an ancestor of the commit")

    def test_a_pull_request_into_another_branch_is_refused(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h, w.run(33, w.h, event="pull_request", prs=[w.pr(base_ref="develop")]))
        w.jobs(33)
        self.assertRefused(*w.carry(), "a pull request into develop, not master")

    def test_a_pull_request_run_with_one_entry_that_fails_is_refused(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h, w.run(34, w.h, event="pull_request", prs=[w.pr(), w.pr(base_ref="develop")]))
        w.jobs(34)
        self.assertRefused(*w.carry(), "into develop, not master")

    def test_a_pull_request_run_with_no_pull_request_or_a_malformed_one_is_refused(self):
        w = self.w
        w.runs(w.nm)
        for prs, why in (([], "names no pull request"), (["x"], "not an object"), ([{"base": {}, "head": {}}], "into None, not master"),
                         ([{"number": 1}], "no base or head"),
                         ([w.pr(base_sha="zz")], "no base commit"), ([w.pr(url_repo=OTHER)], "another repository"),
                         ([w.pr(head_sha=w.base)], "whose head is not the commit")):
            w.runs(w.h, w.run(35, w.h, event="pull_request", prs=prs))
            w.jobs(35)
            with self.subTest(prs=prs):
                self.assertRefused(*w.carry(), why)

    # ---- refused: the tree
    def test_a_push_whose_tree_differs_from_every_candidate_is_refused(self):
        w = World(develop_moved=True)       # another feature reached develop between the release start and the finish
        self.addCleanup(w.close)
        w.runs(w.nm, w.run(41, w.nm))
        w.runs(w.h, w.run(42, w.h, event="pull_request", prs=[w.pr()]))
        w.jobs(41)
        w.jobs(42)
        p, out = w.carry()
        self.assertEqual(out.get("carried"), "false", p.stdout)
        self.assertIn("nothing to carry", p.stdout)

    def test_the_push_of_a_feature_finish_has_no_run_to_carry(self):
        w = self.w
        w.runs(w.nm)
        w.runs(w.h)
        w.runs(w.base)
        p, out = w.carry()
        self.assertRefused(p, out, "no successful run")

    def test_a_commit_with_no_parent_is_refused(self):
        w = self.w
        p, out = w.carry({"GITHUB_SHA": w.base})
        self.assertEqual(out.get("carried"), "false", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_only_the_first_ten_commits_behind_are_candidates(self):
        w = self.w
        g = lambda *a: git(w.repo, *a)
        g("checkout", "-q", "-b", "chain", w.base)                  # base has a run; empty commits after it have its tree
        chain = []
        for i in range(12):
            g("commit", "-q", "--allow-empty", "-m", "empty %d" % i)
            chain.append(g("rev-parse", "HEAD"))
        w.runs(w.base, w.run(91, w.base))
        w.jobs(91)
        for c in chain:
            w.runs(c)
        # the push is chain[11]: the ten commits behind it are chain[10] .. chain[1]; base is further, out of reach
        p, out = w.carry({"GITHUB_SHA": chain[11]})
        self.assertEqual(out.get("carried"), "false", p.stdout)
        self.assertIn("no successful run", p.stdout)
        # the push is chain[9]: base is the tenth commit behind it, in reach
        p, out = w.carry({"GITHUB_SHA": chain[9]})
        self.assertEqual(out.get("carried"), "true", p.stdout)
        self.assertEqual(out.get("carried_from"), "https://github.com/%s/actions/runs/91" % REPO)

    # ---- refused: the API
    def test_an_api_error_is_refused(self):
        w = self.w
        w.status(w.runs_key(w.nm), 500)
        self.assertRefused(*w.carry(), "answered 500")

    def test_a_rate_limit_answer_is_refused(self):
        w = self.w
        w.status(w.runs_key(w.nm), 403)
        self.assertRefused(*w.carry(), "answered 403")

    def test_a_missing_answer_is_refused(self):
        w = self.w
        os.remove(os.path.join(w.fix, w.runs_key(w.nm) + ".json"))
        self.assertRefused(*w.carry(), "404")

    def test_malformed_json_is_refused(self):
        w = self.w
        w.put(w.runs_key(w.nm), "{not json", raw=True)
        self.assertRefused(*w.carry(), "not JSON")

    def test_json_of_the_wrong_shape_is_refused(self):
        w = self.w
        w.put(w.runs_key(w.nm), "[1, 2]", raw=True)
        self.assertRefused(*w.carry(), "not an object")
        w.put(w.runs_key(w.nm), {"workflow_runs": "none"})
        self.assertRefused(*w.carry(), "malformed")
        w.runs(w.nm, w.run(61, w.nm))
        w.put(w.jobs_key(61), {"jobs": "none"})
        self.assertRefused(*w.carry(), "no job list")
        w.put(w.jobs_key(61), {"total_count": 200, "jobs": shards()})
        self.assertRefused(*w.carry(), "more jobs than one page")

    def test_an_error_on_the_jobs_of_the_run_is_refused(self):
        w = self.w
        w.runs(w.nm, w.run(62, w.nm))
        w.status(w.jobs_key(62), 502)
        self.assertRefused(*w.carry(), "answered 502")

    # ---- the script never fails the job
    def test_it_exits_0_with_no_environment_a_bad_repository_or_no_git_repository(self):
        w = self.w
        p, out = w.carry({"GITHUB_REPOSITORY": "not a repository"})
        self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)
        p, out = w.carry({"GITHUB_REPOSITORY": ""})
        self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)
        p, out = w.carry(cwd=w.dir)
        self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)
        p, out = w.carry({"GITHUB_SHA": "f" * 40})
        self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)
        p, out = w.carry({"CARRY_MAX_AGE_DAYS": "soon"})
        self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)
        p, out = w.carry({"CARRY_MAX_AGE_DAYS": "0"})
        self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)

    def test_it_exits_0_and_prints_the_reason_when_it_cannot_write_its_output(self):
        w = self.w
        w.runs(w.nm, w.run(71, w.nm))
        w.jobs(71)
        p, out = w.carry({"GITHUB_OUTPUT": os.path.join(w.dir, "no", "such", "dir", "out")})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("cannot write GITHUB_OUTPUT", p.stdout)

    def test_it_exits_0_without_the_github_variables(self):
        w = self.w
        env = {"PATH": os.environ["PATH"], "CARRY_FIXTURES": w.fix}
        p = subprocess.run(["python3", "-I", SCRIPT], cwd=w.repo, env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        self.assertIn("not carried", p.stdout)

    def test_without_a_token_the_real_request_is_not_made(self):
        w = self.w
        p, out = w.carry(fixtures=False, env={"CARRY_API": "http://127.0.0.1:9"})
        self.assertRefused(p, out, "no GITHUB_TOKEN")

    def test_the_script_is_standard_library_only_and_runs_isolated(self):
        with open(SCRIPT) as f:
            src = f.read()
        imports = {l.split()[1].split(".")[0] for l in src.splitlines() if l.startswith(("import ", "from "))}
        self.assertEqual(sorted(imports - {"json", "os", "re", "subprocess", "sys", "urllib", "datetime"}), [])


class Http(unittest.TestCase):
    """The request path of the script against a local server: the headers it sends, the 200 it reads, the 403 of a rate limit."""

    def setUp(self):
        self.w = shared_world()
        self.seen = []
        w = self.w
        seen = self.seen
        answers = {
            "/repos/%s/actions/workflows/test.yml/runs" % REPO: {"workflow_runs": [w.run(81, w.nm)]},
            "/repos/%s/actions/runs/81/jobs" % REPO: {"total_count": 6, "jobs": shards()},
        }
        self.mode = {"code": 200}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(h):
                seen.append((h.path, h.headers.get("Authorization"), h.headers.get("Accept")))
                path = h.path.split("?")[0]
                if self.mode["code"] != 200 or path not in answers:
                    h.send_response(self.mode["code"] if self.mode["code"] != 200 else 404)
                    h.end_headers()
                    return
                body = json.dumps(answers[path]).encode()
                h.send_response(200)
                h.send_header("Content-Type", "application/json")
                h.send_header("Content-Length", str(len(body)))
                h.end_headers()
                h.wfile.write(body)

            def log_message(h, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.env = {"CARRY_API": "http://127.0.0.1:%d" % self.server.server_address[1], "GITHUB_TOKEN": "tok-123"}

    def test_a_200_is_carried_and_the_token_goes_in_the_header(self):
        p, out = self.w.carry(self.env, fixtures=False)
        self.assertEqual(out.get("carried"), "true", p.stdout + p.stderr)
        self.assertEqual(out["carried_from"], "https://github.com/%s/actions/runs/81" % REPO)
        self.assertTrue(self.seen)
        for path, auth, accept in self.seen:
            self.assertEqual(auth, "Bearer tok-123")
            self.assertEqual(accept, "application/vnd.github+json")
        first = self.seen[0][0]
        self.assertIn("head_sha=%s" % self.w.nm, first)
        self.assertIn("status=success", first)

    def test_a_403_is_refused_and_the_job_does_not_fail(self):
        self.mode["code"] = 403
        p, out = self.w.carry(self.env, fixtures=False)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(out.get("carried"), "false")
        self.assertIn("answered 403", p.stdout)

    def test_a_server_that_is_not_there_is_refused(self):
        self.server.shutdown()
        self.server.server_close()          # nothing listens on the port any more: the connection is refused
        p, out = self.w.carry(self.env, fixtures=False)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(out.get("carried"), "false")
        self.assertIn("could not be reached", p.stdout)


if __name__ == "__main__":
    unittest.main()
