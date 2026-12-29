#!/usr/bin/env python3
"""The carry script of the CI (.github/carry.py): a push whose tree equals the tree that an earlier run of the workflow tested, and
named in its `tested tree <hash>` job, with the whole suite green, carries that verdict; anything else answers carried=false. No
network: the answers of the GitHub API are fixture files (CARRY_FIXTURES), and a small git repository in a temporary directory has
the shape of a release finish (the release head h that the pull request into master ran on, the master merge nm that no run has,
and the merge of nm into develop). The runs are as GitHub has them after the merge: `pull_requests` is empty. One class runs the
script against a local HTTP server to cover the real request path.
Run: python3 tests/test_ci_carry.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, http.server, io, json, os, shutil, subprocess, tempfile, threading, unittest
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


def suite_jobs(tree, how="pull_request into master", **conclusions):
    """The jobs of a run of the whole suite: the tree it tested and what started it (`push`, `pull_request into master`, ...), six
    shards and `result`, success unless a conclusion says otherwise (name with _ for a space; `tested` for the job that names the tree)."""
    names = ["shard %d of 6" % i for i in range(1, 7)] + ["result"]
    jobs = [{"name": n, "conclusion": conclusions.get(n.replace(" ", "_"), "success")} for n in names]
    return jobs + [{"name": "tested tree %s %s" % (tree, how), "conclusion": conclusions.get("tested", "success")}]


class World:
    """A repository shaped like a release finish, a fixture directory, and a way to run the script in it."""

    def __init__(self, develop_moved=False):
        self.dir = tempfile.mkdtemp(prefix="carry.")
        self.repo = os.path.join(self.dir, "repo")
        self.fix = os.path.join(self.dir, "fix")
        os.makedirs(self.repo)
        g = lambda *a: git(self.repo, *a)
        g("init", "-q", "-b", "develop")
        self.write("a.txt", "one\n")
        g("add", "."); g("commit", "-q", "-m", "base")
        self.base = g("rev-parse", "HEAD")                      # master == develop here
        g("branch", "master")
        g("checkout", "-q", "-b", "release/1")
        self.write("VERSION", "1\n")
        g("add", "."); g("commit", "-q", "-m", "bump")
        self.h = g("rev-parse", "HEAD")                          # the release head the pull request into master ran on
        self.h_tree = g("rev-parse", "HEAD^{tree}")              # the tree its merge ref had (master is an ancestor of h)
        g("checkout", "-q", "master")
        g("merge", "-q", "--no-ff", "-m", "Merge branch release/1", "release/1")
        self.nm = g("rev-parse", "HEAD")                         # the master merge (tagged): master is no push trigger, no run
        g("checkout", "-q", "develop")
        if develop_moved:
            self.write("b.txt", "other feature\n")
            g("add", "."); g("commit", "-q", "-m", "another feature")
        g("merge", "-q", "--no-ff", "-m", "Merge tag 1 into develop", "master")
        self.head = g("rev-parse", "HEAD")                       # the pushed commit
        self.tree = g("rev-parse", "HEAD^{tree}")
        self.behind = g("log", "--max-count=10", "--format=%H", "HEAD^@").split()
        self.out = os.path.join(self.dir, "output")
        self.summary = os.path.join(self.dir, "summary")
        self.reset()

    def reset(self):
        """No fixture but an empty list of runs at each commit behind the push (GitHub's answer for a commit no run tested)."""
        shutil.rmtree(self.fix, ignore_errors=True)
        os.makedirs(self.fix)
        for sha in self.behind:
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

    def run(self, rid, sha, event="push", repository=REPO, conclusion="success", started=None, prs=None,
            path=".github/workflows/test.yml", status="completed"):
        return {"id": rid, "path": path, "event": event, "status": status, "conclusion": conclusion, "head_sha": sha,
                "head_repository": {"full_name": repository}, "run_started_at": started or when(hours=3), "pull_requests": prs or []}

    def release_run(self, rid, **kw):
        """The run of the release pull request into master, at h, as GitHub has it once the pull request is merged: no pull request."""
        return self.run(rid, self.h, event="pull_request", **kw)

    def runs(self, sha, *runs):
        self.put(self.runs_key(sha), {"total_count": len(runs), "workflow_runs": list(runs)})

    def jobs(self, run_id, jobs=None, tree=None, how="pull_request into master"):
        jobs = jobs if jobs is not None else suite_jobs(tree or self.tree, how)
        self.put(self.jobs_key(run_id), {"total_count": len(jobs), "jobs": jobs})

    def chain(self, n, tag):
        """n empty commits on a new branch from base (they have base's tree); a fixture of no runs for each. The commits, oldest first."""
        git(self.repo, "checkout", "-q", "-b", "chain-" + tag, self.base)
        commits = []
        for i in range(n):
            git(self.repo, "commit", "-q", "--allow-empty", "-m", "empty %d" % i)
            commits.append(git(self.repo, "rev-parse", "HEAD"))
            self.runs(commits[-1])
        git(self.repo, "checkout", "-q", "develop")
        return commits

    # ---- the script
    def carry(self, env=None, cwd=None, fixtures=True, script=SCRIPT):
        e = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", ""), "GITHUB_REPOSITORY": REPO, "GITHUB_SHA": self.head,
             "GITHUB_OUTPUT": self.out, "GITHUB_STEP_SUMMARY": self.summary, "GITHUB_SERVER_URL": "https://github.com"}
        if fixtures:
            e["CARRY_FIXTURES"] = self.fix
        e.update(env or {})
        for f in (self.out, self.summary):
            if os.path.exists(f):
                os.remove(f)
        p = subprocess.run(["python3", "-I", script], cwd=cwd or self.repo, env=e, capture_output=True, text=True, timeout=60)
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
    def test_the_run_of_the_release_pull_request_with_no_pull_request_left_is_carried(self):
        w = self.w
        self.assertEqual(w.h_tree, w.tree)                           # the shape the flow makes: develop's tree is the release head's
        w.runs(w.h, w.release_run(202))                              # pull_requests is [] once the pull request is merged
        w.jobs(202)
        p, out = w.carry()
        self.assertCarried(p, out, 202)
        with open(w.summary) as f:
            self.assertIn("carried the verdict", f.read())

    def test_the_pull_requests_of_the_run_object_are_not_read(self):
        w = self.w
        stale = [{"number": 9, "head": {"ref": "x", "sha": "1" * 40}, "base": {"ref": "develop", "sha": "2" * 40}}, "junk"]
        w.runs(w.h, w.release_run(203, prs=stale))                   # an entry of another pull request, or nothing sensible
        w.jobs(203)
        self.assertCarried(*w.carry(), 203)

    def test_a_push_run_that_tested_the_tree_is_carried(self):
        w = self.w
        chain = w.chain(6, "push")                                   # develop pushes that left the tree as it was
        tree = git(w.repo, "rev-parse", w.base + "^{tree}")
        w.runs(chain[2], w.run(204, chain[2]))
        w.jobs(204, tree=tree, how="push")
        p, out = w.carry({"GITHUB_SHA": chain[5]})
        self.assertEqual(out.get("carried"), "true", p.stdout)
        self.assertEqual((out["carried_from"], out["tree"]), ("https://github.com/%s/actions/runs/204" % REPO, tree))

    # ---- what started the source run: a push, or a pull request into master
    def test_a_pull_request_into_master_is_a_source_and_one_into_another_branch_is_not(self):
        w = self.w
        w.runs(w.h, w.release_run(206))
        w.jobs(206, how="pull_request into develop")                # a pull request into develop with the whole suite (full-suite)
        self.assertRefused(*w.carry(), "'pull_request into develop' (only 'pull_request into master' fits a pull_request run)")
        w.jobs(206, how="pull_request into master")
        self.assertCarried(*w.carry(), 206)
        w.jobs(206, how="pull_request into master2")
        self.assertRefused(*w.carry(), "only 'pull_request into master' fits")

    def test_the_source_the_run_names_must_fit_its_event(self):
        w = self.w
        w.runs(w.h, w.release_run(207))
        for how in ("push", "workflow_dispatch"):                    # a pull request run that says it was something else
            w.jobs(207, how=how)
            with self.subTest(pull_request_run_says=how):
                self.assertRefused(*w.carry(), "only 'pull_request into master' fits a pull_request run")
        w.runs(w.h, w.run(207, w.h, event="push"))
        w.jobs(207, how="pull_request into master")                  # a push run that says it was a pull request into master
        self.assertRefused(*w.carry(), "only 'push' fits a push run")
        w.jobs(207, how="push")
        self.assertCarried(*w.carry(), 207)

    def test_the_first_qualifying_run_of_several_is_taken(self):
        w = self.w
        w.runs(w.h, w.release_run(1, repository=OTHER), w.release_run(2, conclusion="failure"), w.release_run(3), w.release_run(4))
        w.jobs(3)
        w.jobs(4)
        self.assertCarried(*w.carry(), 3)

    def test_a_run_a_little_under_the_age_limit_is_carried(self):
        w = self.w
        w.runs(w.h, w.release_run(5, started=when(days=6, hours=20)))
        w.jobs(5)
        self.assertCarried(*w.carry(), 5)

    def test_the_age_limit_is_set_by_the_environment(self):
        w = self.w
        w.runs(w.h, w.release_run(6, started=when(days=2)))
        w.jobs(6)
        self.assertCarried(*w.carry({"CARRY_MAX_AGE_DAYS": "3"}), 6)
        p, out = w.carry({"CARRY_MAX_AGE_DAYS": "1"})
        self.assertRefused(p, out, "older than 1 days")

    def test_the_server_url_names_the_run(self):
        w = self.w
        w.runs(w.h, w.release_run(7))
        w.jobs(7)
        p, out = w.carry({"GITHUB_SERVER_URL": "https://ghe.example.invalid"})
        self.assertEqual(out["carried_from"], "https://ghe.example.invalid/%s/actions/runs/7" % REPO)

    def test_a_run_with_a_ref_suffix_on_its_path_is_accepted(self):
        w = self.w
        w.runs(w.h, w.release_run(8, path=".github/workflows/test.yml@refs/pull/7/merge"))
        w.jobs(8)
        self.assertCarried(*w.carry(), 8)

    # ---- refused: the tree the run named
    def test_a_run_whose_named_tree_differs_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(11))
        w.jobs(11, tree="0" * 40)
        self.assertRefused(*w.carry(), "the run tested tree 000000000000, not %s" % w.tree[:12])

    def test_a_push_after_develop_moved_is_refused_because_the_trees_differ(self):
        w = World(develop_moved=True)       # another feature reached develop between the release start and the finish
        self.addCleanup(w.close)
        self.assertNotEqual(w.tree, w.h_tree)
        w.runs(w.h, w.release_run(12))
        w.jobs(12, tree=w.h_tree)                                    # the pull request run did name the release head's tree
        p, out = w.carry()
        self.assertEqual(out.get("carried"), "false", p.stdout)
        self.assertIn("nothing to carry", p.stdout)                  # no commit behind the push has its tree

    def test_a_run_at_a_commit_with_another_tree_is_never_read_whatever_its_jobs_say(self):
        # X changes test.yml so that its pull request (or push) run is green and names the tree T of a later commit, with shards that do
        # nothing; Y reverts it. The run at X must not be carried to the push of Y, or of any commit of tree T.
        w = self.w
        x = w.base                                                   # a commit whose own tree is not T
        self.assertNotEqual(git(w.repo, "rev-parse", x + "^{tree}"), w.tree)
        for event, how in (("pull_request", "pull_request into master"), ("push", "push")):
            w.runs(x, w.run(301, x, event=event))
            w.jobs(301, how=how)                                     # all green, and it names exactly the pushed tree
            with self.subTest(event=event):
                p, out = w.carry({"GITHUB_SHA": w.head})
                self.assertEqual(out.get("carried"), "false", p.stdout)
                self.assertNotIn("301", p.stdout)                    # not even looked at
        w.runs(x, w.run(301, x, event="push"))
        self.assertEqual(w.carry({"GITHUB_SHA": w.head})[1].get("carried"), "false")
        # the same run is a source when its commit really has the tree: the check is the commit's tree, then the name
        chain = w.chain(3, "forged")
        tree = git(w.repo, "rev-parse", x + "^{tree}")
        w.runs(chain[0], w.run(302, chain[0]))
        w.jobs(302, tree=tree, how="push")
        self.assertEqual(w.carry({"GITHUB_SHA": chain[2]})[1].get("carried"), "true")

    def test_a_run_with_no_tree_in_its_jobs_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(13))
        w.jobs(13, [j for j in suite_jobs(w.tree) if not j["name"].startswith("tested tree")])      # a run of the older workflow
        self.assertRefused(*w.carry(), "the run does not say which tree it tested")

    def test_a_fast_tier_run_that_names_the_same_tree_is_refused_for_want_of_shards(self):
        w = self.w
        w.runs(w.h, w.release_run(14))
        w.jobs(14, [{"name": "fast tier and changed areas", "conclusion": "success"}, {"name": "result", "conclusion": "success"},
                    {"name": "tested tree " + w.tree + " pull_request into master", "conclusion": "success"}])
        self.assertRefused(*w.carry(), "no job 'shard 1 of 6'")

    def test_a_tree_job_that_did_not_succeed_or_was_skipped_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(15))
        for c in ("failure", "skipped", "cancelled", None):
            w.jobs(15, suite_jobs(w.tree, tested=c))
            self.assertRefused(*w.carry(), "did not succeed")

    def test_two_tree_jobs_or_a_malformed_name_are_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(16))
        w.jobs(16, suite_jobs(w.tree) + [{"name": "tested tree %s pull_request into master" % w.tree, "conclusion": "success"}])
        self.assertRefused(*w.carry(), "more than one job that names a tested tree")
        for bad in ("tested tree " + w.tree[:39] + " push", "tested tree " + w.tree.upper() + " push", "tested tree " + w.tree + "0 push",
                    "tested tree  push", "tested tree not a tree", "tested tree " + w.tree, "tested tree " + w.tree + " ",
                    "tested tree " + w.tree + " pull_request into master extra", "tested tree " + w.tree + " pull_request into ",
                    "tested tree " + w.tree + "  push", "tested tree " + w.tree + " from nowhere"):
            jobs = [j for j in suite_jobs(w.tree) if not j["name"].startswith("tested")] + [{"name": bad, "conclusion": "success"}]
            w.jobs(16, jobs)
            with self.subTest(name=bad):
                self.assertRefused(*w.carry(), "is not named 'tested tree <40 lower-case hex>")

    # ---- refused: the source run
    def test_a_fork_run_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(21, repository=OTHER))
        w.jobs(21)
        self.assertRefused(*w.carry(), "another repository (a fork)")

    def test_a_run_with_a_failed_shard_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(23))
        w.jobs(23, suite_jobs(w.tree, shard_3_of_6="failure"))
        self.assertRefused(*w.carry(), "job 'shard 3 of 6' did not succeed")

    def test_a_run_with_a_skipped_shard_or_result_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(24))
        w.jobs(24, suite_jobs(w.tree, result="skipped"))
        self.assertRefused(*w.carry(), "job 'result' did not succeed")
        w.jobs(24, suite_jobs(w.tree, shard_1_of_6="skipped"))      # a run that was itself carried skipped its shards
        self.assertRefused(*w.carry(), "job 'shard 1 of 6' did not succeed")

    def test_a_run_missing_the_result_job_or_a_shard_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(25))
        w.jobs(25, [j for j in suite_jobs(w.tree) if j["name"] != "result"])
        self.assertRefused(*w.carry(), "no job 'result'")
        w.jobs(25, [j for j in suite_jobs(w.tree) if j["name"] != "shard 6 of 6"])
        self.assertRefused(*w.carry(), "no job 'shard 6 of 6'")

    def test_a_run_split_into_another_number_of_shards_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(26))
        with open(SCRIPT) as f:
            src = f.read()
        self.assertEqual(src.count("\nSHARDS = 6\n"), 1)
        five = os.path.join(w.dir, "carry_of_five.py")
        with open(five, "w") as f:
            f.write(src.replace("\nSHARDS = 6\n", "\nSHARDS = 5\n"))

        def ran(n):
            w.jobs(26, [{"name": "shard %d of %d" % (i, n), "conclusion": "success"} for i in range(1, n + 1)] + suite_jobs(w.tree)[-2:])
        ran(5)
        self.assertRefused(*w.carry(), "no job 'shard 1 of 6'")
        self.assertEqual(w.carry(script=five)[1].get("carried"), "true")
        ran(6)
        self.assertRefused(*w.carry(script=five), "no job 'shard 1 of 5'")
        self.assertEqual(w.carry()[1].get("carried"), "true")

    def test_a_run_older_than_the_limit_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(26, started=when(days=8)))
        w.jobs(26)
        self.assertRefused(*w.carry(), "older than 7 days")

    def test_a_run_with_no_usable_date_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(27, started="last tuesday"))
        w.jobs(27)
        self.assertRefused(*w.carry(), "no usable date")

    def test_a_manual_run_is_never_a_source(self):
        w = self.w
        w.runs(w.h, w.run(28, w.h, event="workflow_dispatch"))
        w.jobs(28)
        self.assertRefused(*w.carry(), "a workflow_dispatch run")

    def test_a_run_that_did_not_succeed_or_is_not_complete_is_refused(self):
        w = self.w
        for conclusion, status in (("failure", "completed"), ("cancelled", "completed"), (None, "in_progress"), ("success", "queued")):
            w.runs(w.h, w.release_run(29, conclusion=conclusion, status=status))
            w.jobs(29)
            self.assertRefused(*w.carry(), "did not succeed")

    def test_a_run_of_another_workflow_or_another_commit_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(30, path=".github/workflows/release.yml"))
        w.jobs(30)
        self.assertRefused(*w.carry(), "another workflow")
        w.runs(w.h, w.run(30, w.base, event="pull_request"))
        self.assertRefused(*w.carry(), "another commit")

    def test_a_run_id_that_is_not_a_number_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run("1\ncarried=true"))
        self.assertRefused(*w.carry(), "no numeric id")

    def test_the_push_of_a_feature_finish_has_no_run_to_carry(self):
        w = self.w
        p, out = w.carry()                                           # no run at any commit behind the push
        self.assertRefused(p, out, "no successful run at the")

    # ---- the commits looked at
    def test_a_commit_with_no_parent_is_refused(self):
        w = self.w
        p, out = w.carry({"GITHUB_SHA": w.base})
        self.assertEqual(out.get("carried"), "false", p.stdout)
        self.assertIn("has no parent", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_only_the_first_ten_commits_behind_are_looked_at(self):
        w = self.w
        g = lambda *a: git(w.repo, *a)
        g("checkout", "-q", "-b", "chain", w.base)                  # base has a run; empty commits after it have its tree
        chain = []
        for i in range(12):
            g("commit", "-q", "--allow-empty", "-m", "empty %d" % i)
            chain.append(g("rev-parse", "HEAD"))
        base_tree = g("rev-parse", "%s^{tree}" % w.base)
        w.runs(w.base, w.run(91, w.base))
        w.jobs(91, tree=base_tree, how="push")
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
        self.assertEqual(out.get("tree"), base_tree)

    # ---- refused: the API
    def test_an_api_error_is_refused(self):
        w = self.w
        w.status(w.runs_key(w.h), 500)
        self.assertRefused(*w.carry(), "answered 500")

    def test_a_rate_limit_answer_is_refused(self):
        w = self.w
        w.status(w.runs_key(w.nm), 403)
        self.assertRefused(*w.carry(), "answered 403")

    def test_a_missing_answer_is_refused(self):
        w = self.w
        os.remove(os.path.join(w.fix, w.runs_key(w.h) + ".json"))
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
        w.reset()
        w.runs(w.h, w.release_run(61))
        w.put(w.jobs_key(61), {"jobs": "none"})
        self.assertRefused(*w.carry(), "no job list")
        w.put(w.jobs_key(61), {"total_count": 200, "jobs": suite_jobs(w.tree)})
        self.assertRefused(*w.carry(), "more jobs than one page")

    def test_an_error_on_the_jobs_of_the_run_is_refused(self):
        w = self.w
        w.runs(w.h, w.release_run(62))
        w.status(w.jobs_key(62), 502)
        self.assertRefused(*w.carry(), "answered 502")

    # ---- the script never fails the job
    def test_it_exits_0_with_no_environment_a_bad_repository_or_no_git_repository(self):
        w = self.w
        for env, cwd in (({"GITHUB_REPOSITORY": "not a repository"}, None), ({"GITHUB_REPOSITORY": ""}, None), ({}, w.dir),
                         ({"GITHUB_SHA": "f" * 40}, None), ({"CARRY_MAX_AGE_DAYS": "soon"}, None), ({"CARRY_MAX_AGE_DAYS": "0"}, None)):
            p, out = w.carry(env, cwd=cwd)
            with self.subTest(env=env):
                self.assertEqual((p.returncode, out.get("carried")), (0, "false"), p.stdout)

    def test_it_exits_0_and_prints_the_reason_when_it_cannot_write_its_output(self):
        w = self.w
        w.runs(w.h, w.release_run(71))
        w.jobs(71)
        p, out = w.carry({"GITHUB_OUTPUT": os.path.join(w.dir, "no", "such", "dir", "out")})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("cannot write GITHUB_OUTPUT", p.stdout)

    def test_the_flag_is_written_last_so_a_write_cut_short_never_leaves_carried_true_without_the_source(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("carry_under_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        src, tree = "https://github.com/owner/proj/actions/runs/9", "ab" * 20
        for carried in (True, False):
            for fail_at in range(4):
                with self.subTest(carried=carried, fail_at=fail_at):
                    written = []

                    def fake_append(var, text, written=written, fail_at=fail_at):
                        if var != "GITHUB_OUTPUT":
                            return True
                        if len(written) == fail_at:
                            return False
                        written.append(text)
                        return True
                    mod.append = fake_append
                    with contextlib.redirect_stdout(io.StringIO()):
                        mod.emit(carried, src if carried else "", tree if carried else "", "why")
                    want = ["carried_from=%s\n" % (src if carried else ""), "tree=%s\n" % (tree if carried else ""), "carried=%s\n" % ("true" if carried else "false")]
                    self.assertEqual(written, want[:fail_at] if fail_at < 3 else want)
                    self.assertEqual("carried=true\n" in written, carried and fail_at >= 3)
        w = self.w
        w.runs(w.h, w.release_run(72))
        w.jobs(72)
        p, out = w.carry()
        with open(w.out) as f:
            self.assertEqual([l.split("=", 1)[0] for l in f.read().splitlines()], ["carried_from", "tree", "carried"], p.stdout)
        self.assertEqual(out.get("carried"), "true", p.stdout)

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

    def test_the_script_is_standard_library_only_and_does_not_read_the_pull_requests_of_a_run(self):
        with open(SCRIPT) as f:
            src = f.read()
        imports = {l.split()[1].split(".")[0] for l in src.splitlines() if l.startswith(("import ", "from "))}
        self.assertEqual(sorted(imports - {"json", "os", "re", "subprocess", "sys", "time", "urllib", "datetime"}), [])
        body = src.split('"""', 2)[2]                                   # past the docstring, which explains why it is not read
        code = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("pull_requests", code)


class Http(unittest.TestCase):
    """The request path of the script against a local server: the headers it sends, the 200 it reads, the 403 of a rate limit."""

    def setUp(self):
        self.w = shared_world()
        self.seen = []
        w = self.w
        seen = self.seen
        answers = {
            "/repos/%s/actions/workflows/test.yml/runs" % REPO: {"workflow_runs": [w.release_run(81)]},
            "/repos/%s/actions/runs/81/jobs" % REPO: {"total_count": 8, "jobs": suite_jobs(w.tree)},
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
        w = self.w
        first_candidate = next(c for c in w.behind if git(w.repo, "rev-parse", c + "^{tree}") == w.tree)   # the first commit behind the push that has its tree
        self.assertIn("head_sha=%s" % first_candidate, first)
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
