#!/usr/bin/env python3
"""The CI workflow, tests/durations.txt and the shellcheck steps of tests/suite.txt. Run: python3 tests/test_ci.py"""
import hermetic  # first: scrubs the caller's environment
import ast, glob, math, os, re, shutil, subprocess, sys, tempfile, unittest
import unittest.mock
from functools import cache

try:
    import yaml
except ImportError:   # the text tests still run without yaml (outside CI: need_yaml)
    yaml = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(ROOT, ".github", "workflows", "test.yml")
ACTIONS = [WF, os.path.join(ROOT, ".github", "actions", "tools", "action.yml")]
SLOW = 1.5      # the runner reports a step over 1.5 x its budget
SETUP = 600     # seconds for checkout, packages and the git identity
SHARDS = 6
PROVIDER_PARTS = ("CasesPackHook", "CasesShippedHook", "CasesSealedAdapter", "ExceptCases")
# what CONTRIBUTING.md (Tests) says always keeps a part in the fast tier: the area, and the command of a step that tests it
FAST_AREAS = {"approvals": r"tests/test_approvals", "finishing": r"tests/test_finish_", "gates": r"tests/test_gate(?:s?\.|_refs)", "the guard": r"tests/test_guard",
              "signing": r"tests/test_(?:sign_check|owner_sign|marshal_sign)", "the sandbox": r"tests/test_(?:member|gate)_sandbox", "the secret scan": r"tests/test_secret_scan"}
SANDBOX_TESTS = ["python3 tests/test_member_sandbox.py", "python3 tests/test_member_box.py",
                 "python3 tests/test_escape_corpus.py", "bash tests/test_local_run.sh fake"]


def need_yaml(have=None, ci=None):
    """Without PyYAML the parsing tests skip on a developer's machine and fail in CI."""
    have = yaml if have is None else have
    ci = (os.environ.get("CI") == "true" or os.environ.get("GITHUB_ACTIONS") == "true") if ci is None else ci
    if have:
        return
    if ci:
        raise AssertionError("PyYAML is not installed in CI: the workflow tests cannot run; install it in .github/actions/tools (python3-yaml)")
    raise unittest.SkipTest("PyYAML is not installed")


def plan(*args, root=ROOT):
    """tests/run.sh --plan: (the shard-plan line or '', [(weight, command)])."""
    p = subprocess.run(["bash", "tests/run.sh", "--plan", *args], cwd=root, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    lines = p.stdout.splitlines()
    head = lines[0] if lines and lines[0].startswith("shard plan") else ""
    return head, [(int(w), c) for w, c in (l.split(" ", 1) for l in lines[1 if head else 0:])]


def shard_totals(*extra):
    """The planned seconds of each of the six shards, as the runner prints its plan."""
    head, _ = plan("--shard", "1/%d" % SHARDS, *extra)
    return [int(x) for x in re.findall(r"=(\d+)s\(", head)]


@cache
def suite_plans():
    """Share the unweighted plan and CI shard commands between the timeout and coverage checks."""
    _, whole = plan()
    shards = []
    for i in range(1, SHARDS + 1):
        _, steps = plan("--shard", "%d/%d" % (i, SHARDS), "--durations", "tests/durations.txt")
        shards.append([command for _, command in steps])
    return whole, shards


def text(path):
    with open(path) as f:
        return f.read()


def case_classes(source):
    """The names of the TestCase classes of a python test file that have tests (a test_ method of their own or of a class they extend)."""
    tree = ast.parse(source)
    classes = {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)}

    def base_names(name):
        return [b.id if isinstance(b, ast.Name) else b.attr if isinstance(b, ast.Attribute) else "" for b in classes[name].bases]

    def lineage(name, seen=()):
        if name not in classes or name in seen:
            return []
        return [name] + [a for b in base_names(name) for a in lineage(b, seen + (name,))]

    def is_case(name):
        return any(b == "TestCase" or b not in classes and b != "object" for n in lineage(name) for b in base_names(n))

    def has_tests(name):
        return any(isinstance(f, ast.FunctionDef) and f.name.startswith("test") for n in lineage(name) for f in classes[n].body)

    return sorted(n for n in classes if is_case(n) and has_tests(n))


def shell_parts(source):
    """The part names a shell test selects code by, outside comments; `all` is left out."""
    used = set()
    for line in source.splitlines():
        if line.lstrip().startswith("#"):
            continue
        used.update(re.findall(r"(?:^|\bif|\belif|!|&&|\|\||;)\s*part ([A-Za-z0-9_-]+)\b", line))
        used.update(re.findall(r'"\$PART" !?= ([A-Za-z0-9_-]+)', line))
        for m in re.finditer(r"case \$PART in ([A-Za-z0-9_|-]+)\)", line):
            used.update(m.group(1).split("|"))
    used.discard("all")
    return used


def shell_sections(source):
    """The names a shell test asks its function sec for, in the order of the file."""
    return re.findall(r"^\s*if sec ([a-z0-9]+);", source, re.M)


def other_section_calls(source):
    """The lines that call the function sec in a form that shell_sections does not read, so that their section would run in no step."""
    if "sec() " not in source:
        return []
    call = re.compile(r"(?:^|[;&|!({`]|\b(?:if|elif|then|else|do|while|until))\s*sec\s+\S")
    return [x.strip() for x in source.splitlines() if not x.lstrip().startswith("#") and len(call.findall(x)) != len(shell_sections(x))]


def split_problems(manifest, read):
    """Messages for test files run in parts: every class, declared part or section is named by exactly one step, and a step names nothing else."""
    alone, parts = set(), {}
    for line in manifest.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        words = line.split("|")[4].split()
        if len(words) < 2 or words[0] not in ("python3", "bash") or not re.fullmatch(r"tests/test_[^/]+\.(py|sh)", words[1]):
            continue
        if len(words) == 2:
            alone.add(words[1])
        else:
            parts.setdefault(words[1], []).append(words[2:])
    problems = []
    for path, steps in sorted(parts.items()):
        if path in alone:
            continue   # a step with arguments runs a selection of the file again
        named = [w for s in steps for w in s]
        if path == "tests/test_provider.py":
            want, what = PROVIDER_PARTS, "selector"
        elif path.endswith(".py"):
            want, what = case_classes(read(path)), "class"
        else:
            m = re.search(r'^PARTS="([^"]*)"', read(path), re.M)
            sections = shell_sections(read(path))
            problems += ["%s: a section is not asked for as `if sec NAME;`: %s" % (path, x[:80]) for x in other_section_calls(read(path))]
            if sections:   # comma lists: the only argument, or the second one, of the one part that has the sections
                lists = [s[-1].split(",") for s in steps if len(s) == (2 if m else 1)]
                held = sorted({s[0] for s in steps if m and len(s) == 2})
                if m and len(held) != 1:
                    problems.append("%s: sections are named for %d parts, not one" % (path, len(held)))
                steps = [s for s in steps if m and len(s) != 2] + [[h] for h in held] + [s for s in steps if not m and len(s) != 1]
                given = [n for l in lists for n in l]
                for n in sorted(set(sections) | set(given)):
                    if n not in sections:
                        problems.append("%s: a step names %s, which is no section of the file" % (path, n))
                    elif given.count(n) != 1 or sections.count(n) != 1:
                        problems.append("%s: the section %s is named by %d steps, not exactly one" % (path, n, given.count(n)))
                if not m:
                    problems += ["%s: a step names %s, not one list of sections" % (path, " ".join(s)) for s in steps]
                    continue
                named = [w for s in steps for w in s]
            if not m:
                problems.append('%s is run in parts but declares no PARTS="..." line' % path)
                continue
            want, what = m.group(1).split(), "part"
            problems += ["%s: a step names %s, not one part" % (path, " ".join(s)) for s in steps if len(s) != 1]
            used = shell_parts(read(path))
            problems += ["%s: the file selects the part %s, which PARTS does not declare (it runs in no step)" % (path, n)
                         for n in sorted(used - set(want))]
            problems += ["%s: PARTS declares %s, which the file never selects (its step would test nothing)" % (path, n)
                         for n in sorted(set(want) - used)]
        for n in sorted(set(want) | set(named)):
            if n not in want:
                problems.append("%s: a step names %s, which is no %s of the file" % (path, n, what))
            elif named.count(n) != 1:
                problems.append("%s: the %s %s is named by %d steps, not exactly one" % (path, what, n, named.count(n)))
    return problems


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_yaml()
        cls.doc = yaml.safe_load(text(WF))
        cls.on = cls.doc.get("on", cls.doc.get(True))   # YAML 1.1 reads the key `on` as true

    def test_parses_and_has_the_jobs(self):
        self.assertEqual(sorted(self.doc["jobs"]), ["carry", "member-sandbox", "pr", "result", "smoke", "suite", "tested", "tree"])

    def test_triggers_and_no_schedule(self):
        self.assertEqual(sorted(self.on), ["pull_request", "push", "workflow_dispatch"])
        self.assertEqual(self.on["push"]["branches"], ["develop"])
        self.assertIn("labeled", self.on["pull_request"]["types"])
        self.assertIn("edited", self.on["pull_request"]["types"])
        self.assertNotIn("schedule", self.on)
        self.assertNotRegex(text(WF), r"(?m)^\s*(schedule:|- cron:)")    # no trigger by the clock, however the comments word it

    def test_release_evidence_names_the_event_and_every_required_job(self):
        import json
        self.assertEqual(self.doc["run-name"], "${{ github.event_name == 'pull_request' && "
                         "format('qargi release PR {0} into {1} at {2}', github.event.number, github.base_ref, "
                         "github.event.pull_request.head.sha) || github.ref_name }}")
        declaration, = re.findall(r"^# qargi-release-checks: (.+)$", text(WF), re.M)
        suite = self.doc["jobs"]["suite"]
        names = [suite["name"].replace("${{ matrix.shard }}", str(i)) for i in suite["strategy"]["matrix"]["shard"]]
        self.assertEqual(json.loads(declaration), names + [self.doc["jobs"]["result"]["name"]])

    def test_release_ref_requires_one_exact_hosted_commit(self):
        import json
        repo, branch, head = "github.com/acme/sample", "hotfix/1.0.1", "d" * 40
        api = "https://api.github.com/repos/Acme/Sample/git/"
        ref = "refs/heads/" + branch
        valid = json.dumps(dict(ref=ref, url=api + ref,
                                object=dict(type="commit", sha=head, url=api + "commits/" + head)))
        cmd = ["python3", "-I", os.path.join(ROOT, "lib", "release_pr.py"), "github-ref", repo, branch, head]
        for response in (valid, "", "{", "{}", "[" + valid + "]", valid + valid,
                         '{"ref":"other",' + valid[1:], '{"extra":NaN,' + valid[1:],
                         valid.replace('"sha":', '"sha":null,"sha":'),
                         valid.replace("Acme", "Other", 1), valid.replace("commits/", "trees/"),
                         valid.replace(branch, branch.upper(), 1), valid.replace('"commit"', '"tag"'),
                         valid.replace(head, "e" * 40), valid.replace("github.com", "example.net")):
            with self.subTest(response=response):
                result = subprocess.run(cmd, input=response, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0 if response == valid else 1, result.stderr)

    def test_release_evidence_rejects_duplicate_fields_and_non_json_constants(self):
        import base64
        import json
        repo, branch, head = "github.com/acme/sample", "release/1.0.0", "d" * 40
        path = os.path.relpath(WF, ROOT)
        pr = [dict(number=1, url=f"https://{repo}/pull/1", state="OPEN", baseRefName="master",
                   headRefName=branch, headRefOid=head, isCrossRepository=False,
                   headRepository=dict(name="sample"), headRepositoryOwner=dict(login="acme"))]
        origin = dict(id=3, full_name="acme/sample")
        run = dict(id=9, run_attempt=1, run_number=2, workflow_id=4, path=path, event="pull_request",
                   display_title=f"qargi release PR 1 into master at {head}", repository=origin,
                   head_repository=origin, head_sha=head, head_branch=branch, status="completed", conclusion="success",
                   pull_requests=[dict(number=1, head=dict(ref=branch, sha=head, repo=origin),
                                       base=dict(ref="master", repo=origin))])
        link = f"https://{repo}/actions/runs/9/job/2"
        checks = [dict(name="build", link=link, bucket="pass")]
        job = dict(id=2, run_id=9, run_attempt=1, head_sha=head, name="build", html_url=link,
                   status="completed", conclusion="success")
        contents = 'run-name: ' + self.doc["run-name"] + '\n# qargi-release-checks: ["build"]'
        source = dict(type="file", path=path, encoding="base64", content=base64.b64encode(contents.encode()).decode())

        # the same three inputs as github_run_proven, the second read of checks included
        def probe(args, documents, keys):
            responses = list(map(json.dumps, documents))
            cmd = ["bash", "-c", 'exec python3 -I "${@:3}" 3<<<"$1" 4<<<"$2"', "_"]

            def invoke(data, workflow="", rows=""):
                return subprocess.run([*cmd, workflow, rows, os.path.join(ROOT, "lib", "release_pr.py"), *args],
                                      input=data, text=True, capture_output=True)

            valid = invoke(*responses)
            self.assertEqual(valid.returncode, 0, valid.stdout + valid.stderr)
            for i, key in enumerate(keys):
                field = json.dumps(key) + ":"
                for extra in (field + '"wrong",', '"extra":NaN,', '"extra":Infinity,', '"extra":-Infinity,'):
                    with self.subTest(operation=args[0], field=key, extra=extra):
                        bad = responses.copy()
                        bad[i] = bad[i].replace(field, extra + field, 1)
                        result = invoke(*bad)
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn(result.stdout.strip(), ("duplicate response field", "invalid JSON constant"))

        probe(["identify", repo, "master", branch, head], [pr], ["baseRefName"])
        probe(["checks", "0"], [checks], ["bucket"])
        probe(["outside"], [checks], ["bucket"])
        probe(["combined", "0", head, "1"], [dict(data=dict(repository=dict(object=dict(oid=head, statusCheckRollup=dict(
            state="SUCCESS", contexts=dict(totalCount=1, checkRunCountsByState=[dict(state="SUCCESS", count=1)], statusContextCountsByState=[]))))))], ["count"])
        probe(["github-run", repo, "master", branch, head, "1"],
              [dict(total_count=1, workflow_runs=[run])], ["conclusion"])
        probe(["github-jobs", path, repo, head, "9", "1"],
              [dict(total_count=1, jobs=[job]), source, checks], ["conclusion", "path", "bucket"])

    def test_release_decoder_requires_the_shards_and_result_in_one_attempt(self):
        import base64
        import importlib.util
        import json
        spec = importlib.util.spec_from_file_location("release_pr", os.path.join(ROOT, "lib", "release_pr.py"))
        decoder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(decoder)
        path = os.path.relpath(WF, ROOT)
        source = dict(type="file", path=path, encoding="base64", content=base64.encodebytes(text(WF).encode()).decode())
        names = [f"shard {i} of {SHARDS}" for i in range(1, SHARDS + 1)] + ["result"]
        repo, head = "github.com/acme/sample", "d" * 40
        jobs = [dict(name=n, id=i, run_id=9, run_attempt=1, head_sha=head, status="completed", conclusion="success",
                     html_url=f"https://{repo}/actions/runs/9/job/{i}")
                for i, n in enumerate(names, 1)]
        rows = [dict(name=n, link=f"https://{repo}/actions/runs/9/job/{i}", bucket="pass") for i, n in enumerate(names, 1)]

        def verify(entries, count=None, checks=rows, workflow=source):
            doc = dict(jobs=entries, total_count=len(entries) if count is None else count)
            decoder.github_jobs(doc, workflow, checks, path, repo, head, "9", "1")

        verify(jobs)
        for malformed, message in (('[NaN]', "invalid JSON constant"), ('build', "is not a JSON list"), ('[{"a":1,"a":2}]', "duplicate response field")):
            contents = re.sub(r"(?m)^# qargi-release-checks: .*", "# qargi-release-checks: " + malformed, text(WF))
            with self.subTest(declaration=malformed), self.assertRaisesRegex(ValueError, message):
                verify(jobs, workflow=dict(source, content=base64.b64encode(contents.encode()).decode()))
        for i, name in enumerate(names):
            with self.subTest(missing=name), self.assertRaises(ValueError):
                verify(jobs[:i] + jobs[i+1:])
        # a run split into another number of shards proves nothing for the release commit
        for here, there in ((SHARDS, SHARDS - 1), (SHARDS - 1, SHARDS)):
            def split(n):
                run = [dict(jobs[0], name=f"shard {i} of {n}", id=i, html_url=f"https://{repo}/actions/runs/9/job/{i}") for i in range(1, n + 1)]
                run.append(dict(jobs[-1], id=n + 1, html_url=f"https://{repo}/actions/runs/9/job/{n + 1}"))
                return run, [dict(name=j["name"], link=j["html_url"], bucket="pass") for j in run]
            declared = json.dumps([j["name"] for j in split(here)[0]])
            contents = re.sub(r"(?m)^# qargi-release-checks: .*", "# qargi-release-checks: " + declared, text(WF))
            flow = dict(source, content=base64.b64encode(contents.encode()).decode())
            verify(split(here)[0], checks=split(here)[1], workflow=flow)
            with self.subTest(tree=here, run=there), self.assertRaises(ValueError):
                verify(split(there)[0], checks=split(there)[1], workflow=flow)
        with self.assertRaises(ValueError):
            verify(jobs + jobs[:1])
        with self.assertRaises(ValueError):
            verify(jobs, len(jobs) + 1)
        for expression in ("github.event.number", "github.base_ref", "github.event.pull_request.head.sha"):
            contents = text(WF).replace(expression, "'constant'")
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                verify(jobs, workflow=dict(source, content=base64.b64encode(contents.encode()).decode()))
        link = rows[0]["link"]
        verify(jobs, checks=[dict(rows[0], link=link.replace("acme", "Acme")), *rows[1:]])
        for bad in (None, "", link + "?pr=2", link.replace("/runs/", "/RUNS/"), link.replace("acme", "other")):
            with self.subTest(link=bad), self.assertRaises(ValueError):
                verify(jobs, checks=[dict(rows[0], link=bad), *rows[1:]])
        with self.assertRaises(ValueError):
            verify([jobs[0], dict(jobs[0], name=names[1]), *jobs[2:]],
                   checks=[rows[0], dict(rows[0], name=names[1]), *rows[2:]])

    def test_release_policy_requires_independent_event_and_association(self):
        import sys
        with unittest.mock.patch.object(sys, "path", [os.path.join(ROOT, "lib"), *sys.path]):
            from release_evidence import Job, Scope, require_run, require_success

        expected = Scope("example.net/team/tool", "stable", "fix", "a" * 40, 12)
        require_run(expected, expected, expected, True)
        for key, value in dict(repository="other", base="next", branch="topic", head="b" * 40, number=1).items():
            other = expected._replace(**{key: value})
            for event, association in ((other, expected), (expected, other)):
                with self.subTest(field=key, event=event), self.assertRaises(ValueError):
                    require_run(expected, event, association, True)
        with self.assertRaises(ValueError):
            require_run(expected, expected, expected, False)
        job = Job("package", "opaque-id", True)
        require_success(["package"], [job], [job])
        for checks in ([], [job, job], [job._replace(identity="")], [job._replace(passed=False)]):
            with self.subTest(checks=checks), self.assertRaises(ValueError):
                require_success(["package"], [job], checks)

    def test_concurrency(self):
        c = self.doc["concurrency"]
        self.assertIn("github.sha", c["group"])      # a push: no run replaces another
        self.assertIn("github.ref", c["group"])      # a pull request: a newer run replaces an older one
        self.assertEqual(c["cancel-in-progress"], "${{ github.event_name == 'pull_request' }}")

    def test_the_pull_request_job_runs_the_fast_tier_and_the_changed_areas(self):
        job = self.doc["jobs"]["pr"]
        self.assertIn("full-suite", job["if"])
        self.assertIn("!contains(", job["if"])
        self.assertIn("!= 'master'", job["if"])
        run = [s["run"] for s in job["steps"] if "run" in s and "tests/run.sh" in s["run"]]
        self.assertEqual(len(run), 1)
        self.assertRegex(run[0], r"tests/run\.sh --tier fast --changed-from ")

    def test_the_suite_job_runs_six_shards_with_the_durations(self):
        job = self.doc["jobs"]["suite"]
        self.assertEqual(job["strategy"]["matrix"]["shard"], list(range(1, SHARDS + 1)))
        self.assertIs(job["strategy"]["fail-fast"], False)
        for want in ("github.event_name != 'pull_request'", "github.base_ref == 'master'", "full-suite"):
            self.assertIn(want, job["if"])
        self.assertEqual(job["needs"], "carry")
        run = [s["run"] for s in job["steps"] if "run" in s and "tests/run.sh" in s["run"]]
        self.assertEqual(run, ["bash tests/run.sh --shard ${{ matrix.shard }}/%d --durations tests/durations.txt" % SHARDS])

    def test_the_member_sandbox_requires_bubblewrap_on_every_run(self):
        job = self.doc["jobs"]["member-sandbox"]
        self.assertNotIn("if", job)
        self.assertNotIn("needs", job)
        self.assertEqual(job["runs-on"], "ubuntu-24.04")
        self.assertEqual(job.get("permissions", self.doc["permissions"]), {"contents": "read"})
        checkout, tools, identity, tests, check = job["steps"]
        self.assertEqual([checkout, tools, identity], self.doc["jobs"]["suite"]["steps"][:3])
        self.assertEqual(tests["env"]["QARGI_TEST_REQUIRE_SANDBOX"], "1")
        self.assertEqual(tests["shell"], "bash")  # Actions runs an explicit bash with -e and pipefail
        self.assertIn('HOME=$(mktemp -d -p "$RUNNER_TEMP")', tests["run"])
        self.assertEqual([line.strip() for line in tests["run"].splitlines() if "tests/" in line], SANDBOX_TESTS)
        self.assertIn('2>&1 | tee "$RUNNER_TEMP/member-sandbox.log"', tests["run"])
        self.assertEqual(check["if"], "always()")

    def test_every_job_that_runs_tests_gets_bubblewrap(self):
        default = yaml.safe_load(text(ACTIONS[1]))["inputs"]["packages"]["default"]
        for name in ("pr", "suite", "smoke", "member-sandbox"):
            with self.subTest(name):
                tools, = [s for s in self.doc["jobs"][name]["steps"] if s.get("uses") == "./.github/actions/tools"]
                self.assertIn("bubblewrap", tools.get("with", {}).get("packages", default).split())

    def test_the_member_sandbox_log_must_exist_and_have_no_skip(self):
        script = self.doc["jobs"]["member-sandbox"]["steps"][-1]["run"]
        with tempfile.TemporaryDirectory() as temp:
            for log, ok in [(None, False), ("tests passed", True), ("skip member sandbox: restricted", False)]:
                with self.subTest(log=log):
                    if log is not None:
                        with open(os.path.join(temp, "member-sandbox.log"), "w") as f:
                            f.write(log + "\n")
                    p = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True,
                                       env=dict(os.environ, RUNNER_TEMP=temp))
                    self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)

    def test_the_result_job_waits_for_every_part_and_always_runs(self):
        job = self.doc["jobs"]["result"]
        self.assertEqual(sorted(job["needs"]), ["carry", "member-sandbox", "pr", "smoke", "suite"])
        self.assertEqual(job["if"], "always()")

    def test_the_carry_job_runs_on_push_only_with_a_timeout_and_the_two_read_permissions(self):
        job = self.doc["jobs"]["carry"]
        self.assertEqual(job["if"], "github.event_name == 'push'")
        # only the proof step's complete output counts
        complete = ("steps.proof.outputs.proof == 'true' && steps.proof.outputs.proof_reason == 'ok' "
                    "&& steps.proof.outputs.proof_tree != '' && steps.proof.outputs.proof_tree != 'none'")
        self.assertIsInstance(job["timeout-minutes"], int)
        self.assertLessEqual(job["timeout-minutes"], 10)
        self.assertEqual(job["permissions"], {"actions": "read", "contents": "read"})
        self.assertNotIn("needs", job)
        self.assertEqual(job["outputs"], {"carried": "${{ steps.carry.outputs.carried }}",
                                          "carried_from": "${{ steps.carry.outputs.carried_from }}",
                                          "proof": "${{ %s }}" % complete,
                                          "proof_tree": "${{ steps.proof.outputs.proof_tree }}",
                                          "proof_reason": "${{ steps.proof.outputs.proof_reason }}",
                                          "fast": "${{ (steps.carry.outputs.carried == 'true' && steps.carry.outputs.carried_from != '') || (%s) }}" % complete})

    def test_a_decision_cut_short_never_selects_the_fast_tier(self):
        fast = self.doc["jobs"]["carry"]["outputs"]["fast"][len("${{ "):-len(" }}")]
        py = fast.replace("steps.carry.outputs.carried", "carried").replace("steps.proof.outputs.proof_reason", "reason") \
                 .replace("steps.proof.outputs.proof_tree", "tree").replace("steps.proof.outputs.proof", "flag").replace("&&", " and ").replace("||", " or ")
        src = "https://example.invalid/runs/9"
        for flag, reason, tree, carried, source, want in (
                ("true", "ok", "ab" * 20, "", "", True), ("true", "", "ab" * 20, "", "", False), ("true", "ok", "", "", "", False),
                ("true", "ok", "none", "", "", False), ("true", "", "", "", "", False), ("false", "stale", "none", "", "", False),
                ("", "", "", "", "", False), ("true", "", "", "true", src, True), ("", "", "", "true", src, True),
                # carried=true with no source never selects the fast tier
                ("", "", "", "true", "", False), ("true", "", "", "true", "", False), ("true", "ok", "ab" * 20, "true", "", True),
                ("", "", "", "false", src, False)):
            with self.subTest(flag=flag, reason=reason, tree=tree, carried=carried, source=source):
                self.assertEqual(eval(py, {"__builtins__": {}}, {"flag": flag, "reason": reason, "tree": tree, "carried": carried, "carried_from": source}), want)

    def test_the_carry_job_uses_no_action_but_the_pinned_checkout_and_runs_the_script_isolated(self):
        steps = self.doc["jobs"]["carry"]["steps"]
        uses = [s["uses"] for s in steps if "uses" in s]
        self.assertEqual(len(uses), 1)
        self.assertRegex(uses[0], r"^actions/checkout@[0-9a-f]{40}$")
        pinned = [s["uses"] for s in self.doc["jobs"]["pr"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]
        self.assertEqual(uses, pinned)
        self.assertEqual(steps[0]["with"], {"persist-credentials": False, "fetch-depth": 0})
        run = [s for s in steps if "run" in s]
        self.assertEqual([s["run"] for s in run], ["python3 -I .github/proof.py", "python3 -I .github/carry.py"])
        self.assertEqual([s["id"] for s in run], ["proof", "carry"])
        self.assertEqual(sorted(run[1]["env"]), ["CARRY_MAX_AGE_DAYS", "GITHUB_TOKEN"])
        self.assertEqual(run[1]["env"]["GITHUB_TOKEN"], "${{ github.token }}")
        self.assertEqual(str(run[1]["env"]["CARRY_MAX_AGE_DAYS"]), "7")

    def test_the_carry_job_reads_the_proof_line_before_the_carry_step_and_only_the_carry_step_has_the_token(self):
        steps = self.doc["jobs"]["carry"]["steps"]
        self.assertEqual([s.get("id") or s.get("uses", "").split("@")[0] for s in steps], ["actions/checkout", "proof", "carry"])
        proof = steps[1]
        self.assertEqual(proof["name"], "Read the proof line of feature finish")
        self.assertEqual(proof["env"], {"PROOF_MAX_AGE_DAYS": "7"})
        self.assertEqual(proof["run"], "python3 -I .github/proof.py")
        for s in steps[:2]:
            self.assertNotIn("GITHUB_TOKEN", s.get("env", {}))
            self.assertNotIn("token", "".join(str(v) for v in s.get("with", {}).values()).lower())
        self.assertEqual([i for i, s in enumerate(steps) if "GITHUB_TOKEN" in s.get("env", {})], [2])
        self.assertNotIn("secrets.", text(WF))
        self.assertEqual(text(WF).count("github.token"), 1)

    def test_no_job_but_carry_has_a_permission_and_the_workflow_reads_only_the_contents(self):
        self.assertEqual(self.doc["permissions"], {"contents": "read"})
        for name, job in self.doc["jobs"].items():
            if name != "carry":
                self.assertNotIn("permissions", job, name)
                for s in job["steps"]:
                    self.assertNotIn("GITHUB_TOKEN", s.get("env", {}), name)

    @staticmethod
    def evaluate(expr, event, base="", labels=(), carry="", fast=""):
        """The `if` of a job for one event, by a small translation of the expression to Python (it knows what the workflow's
        conditions use: && || ! == != contains() cancelled() and the names below). carry is the result of the carry job
        (success, failure, skipped), fast its output of that name."""
        py = " ".join(expr.split())
        for gh, name in (("github.event.pull_request.labels.*.name", "labels"), ("github.event_name", "event"),
                         ("github.base_ref", "base"), ("needs.carry.outputs.fast", "fast"), ("needs.carry.result", "carry")):
            py = py.replace(gh, name)
        py = py.replace("!cancelled()", "True").replace("&&", " and ").replace("||", " or ")
        py = re.sub(r"!(?!=)", " not ", py)
        return bool(eval(py, {"__builtins__": {}}, {"event": event, "base": base, "labels": list(labels), "carry": carry, "fast": fast,
                                                    "contains": lambda items, x: x in items}))

    def test_the_shards_are_skipped_only_when_the_carry_job_succeeded_and_said_fast(self):
        suite, smoke, pr = (self.doc["jobs"][n]["if"] for n in ("suite", "smoke", "pr"))
        cases = [
            ("push", "", (), "success", "true", False, True, False),
            ("push", "", (), "success", "false", True, False, False),
            ("push", "", (), "success", "", True, False, False),
            ("push", "", (), "failure", "true", True, False, False),         # carry failed after the proof step wrote its output
            ("push", "", (), "failure", "", True, False, False),
            ("push", "", (), "skipped", "", True, False, False),
            ("workflow_dispatch", "", (), "skipped", "", True, False, False),     # a manual run never takes the fast tier alone
            ("pull_request", "master", (), "skipped", "", True, False, False),
            ("pull_request", "develop", (), "skipped", "", False, False, True),
            ("pull_request", "develop", ("full-suite",), "skipped", "", True, False, False),
            ("pull_request", "develop", ("other",), "skipped", "", False, False, True),
        ]
        for event, base, labels, carry, fast, want_suite, want_smoke, want_pr in cases:
            with self.subTest(event=event, base=base, labels=labels, carry=carry, fast=fast):
                kw = dict(event=event, base=base, labels=labels, carry=carry, fast=fast)
                self.assertEqual(self.evaluate(suite, **kw), want_suite)
                self.assertEqual(self.evaluate(smoke, **kw), want_smoke)
                self.assertEqual(self.evaluate(pr, **kw), want_pr)
        fast_if = "needs.carry.result == 'success' && needs.carry.outputs.fast == 'true'"
        self.assertEqual(smoke, fast_if)
        self.assertEqual(suite, "!cancelled() && !(" + fast_if + ") && (github.event_name != 'pull_request' || github.base_ref == 'master' || "
                                "contains(github.event.pull_request.labels.*.name, 'full-suite'))")
        self.assertEqual(self.doc["jobs"]["smoke"]["needs"], "carry")
        self.assertEqual(self.doc["jobs"]["smoke"]["name"], "fast tier, verdict carried or claimed")

    def test_every_run_with_a_whole_suite_names_the_tree_it_tested(self):
        tree, tested = self.doc["jobs"]["tree"], self.doc["jobs"]["tested"]
        # the name is what .github/carry.py parses
        import importlib.util
        spec = importlib.util.spec_from_file_location("carry", os.path.join(ROOT, ".github", "carry.py"))
        carry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(carry)
        self.assertTrue(tested["name"].startswith("tested tree ${{ needs.tree.outputs.tree }} ${{ "), tested["name"])
        fake = "a1" * 20
        for event, base, want in (("push", "", "push"), ("workflow_dispatch", "", "workflow_dispatch"),
                                  ("pull_request", "master", "pull_request into master"),
                                  ("pull_request", "develop", "pull_request into develop")):
            with self.subTest(event=event, base=base):
                name = tested["name"].replace("${{ needs.tree.outputs.tree }}", fake)
                def expr(m, event=event, base=base):
                    py = m.group(1).replace("github.event_name", "event").replace("github.base_ref", "base")
                    py = py.replace("&&", " and ").replace("||", " or ").replace("format(", "fmt(")
                    return str(eval(py, {"__builtins__": {}}, {"event": event, "base": base, "fmt": lambda f, *a: f.format(*a)}))
                name = re.sub(r"\$\{\{ (.*?) \}\}", expr, name)
                self.assertEqual(name, "tested tree %s %s" % (fake, want))
                m = carry.NAMED.fullmatch(name)
                self.assertEqual((m.group(1), m.group(2)), (fake, want))
        self.assertEqual(carry.SOURCES, {"push": "push", "pull_request": "pull_request into master"})
        self.assertEqual(tested["needs"], "tree")
        self.assertEqual(tree["outputs"], {"tree": "${{ steps.tree.outputs.tree }}"})
        with open(os.path.join(ROOT, ".github", "carry.py")) as f:
            self.assertIn('TESTED = "tested tree "', f.read())
        self.assertEqual([s for s in tree["steps"] if "uses" in s][0]["with"], {"persist-credentials": False, "fetch-depth": 1})
        self.assertEqual([s for s in tree["steps"] if "uses" in s][0]["uses"], [s for s in self.doc["jobs"]["suite"]["steps"] if "uses" in s][0]["uses"])
        self.assertNotIn("ref", [s for s in tree["steps"] if "uses" in s][0]["with"])
        # no permission and nothing waits for them: no shard can be skipped through them
        for name in ("tree", "tested"):
            self.assertNotIn("permissions", self.doc["jobs"][name])
        for name, job in self.doc["jobs"].items():
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            if name != "tested":
                self.assertNotIn("tree", needs, name)
            self.assertNotIn("tested", needs, name)

    def test_the_tree_job_runs_where_the_whole_suite_can_and_the_step_writes_the_trees_hash(self):
        tree = self.doc["jobs"]["tree"]
        for event, base, labels, want in (("push", "", (), True), ("workflow_dispatch", "", (), True), ("pull_request", "master", (), True),
                                          ("pull_request", "develop", (), False), ("pull_request", "develop", ("full-suite",), True)):
            with self.subTest(event=event, base=base, labels=labels):
                self.assertEqual(self.evaluate(tree["if"], event, base, labels), want)
        script = [s["run"] for s in tree["steps"] if "run" in s]
        self.assertEqual(len(script), 1)
        with tempfile.TemporaryDirectory() as d:
            env = {"PATH": os.environ["PATH"], "HOME": d, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@example.invalid", "GITHUB_OUTPUT": os.path.join(d, "out")}
            repo = os.path.join(d, "repo")
            os.mkdir(repo)
            for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
                subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)
            want = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, env=env, capture_output=True, text=True).stdout.strip()
            p = subprocess.run(["bash", "-c", script[0]], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            with open(env["GITHUB_OUTPUT"]) as f:
                self.assertEqual(f.read(), "tree=%s\n" % want)
            self.assertRegex(want, r"^[0-9a-f]{40}$")
            p = subprocess.run(["bash", "-c", script[0]], cwd=d, env=env, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0)

    def test_a_pull_request_run_and_a_manual_run_have_no_carry_output_to_follow(self):
        self.assertEqual(self.doc["jobs"]["carry"]["if"], "github.event_name == 'push'")
        self.assertNotIn("carry", self.doc["jobs"]["pr"].get("needs", []))

    def test_the_smoke_job_runs_the_fast_tier_once_set_up_like_a_shard(self):
        smoke, suite = self.doc["jobs"]["smoke"], self.doc["jobs"]["suite"]
        run = [s["run"] for s in smoke["steps"] if "run" in s and "tests/run.sh" in s["run"]]
        self.assertEqual(run, ["bash tests/run.sh --tier fast"])
        self.assertNotIn("strategy", smoke)
        setup = lambda job: [{k: v for k, v in s.items() if k != "run" or "tests/run.sh" not in v} for s in job["steps"][:-1]]
        self.assertEqual(setup(smoke), setup(suite))
        self.assertEqual(smoke["runs-on"], suite["runs-on"])
        self.assertNotIn("permissions", smoke)

    RESULT_ENV = {"PR": "skipped", "SUITE": "skipped", "SMOKE": "skipped", "SANDBOX": "success",
                  "FAST": "false", "CARRIED": "", "SOURCE": "", "PROOF": "", "PROOF_TREE": ""}

    def run_result(self, **kw):
        script = self.doc["jobs"]["result"]["steps"][0]["run"]
        env = dict(self.RESULT_ENV, **kw)
        p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=dict(env, PATH=os.environ["PATH"]))
        return p.returncode, p.stdout

    def test_the_result_job_has_its_parts_and_names_what_a_fast_tier_verdict_stands_on(self):
        job = self.doc["jobs"]["result"]
        env = job["steps"][0]["env"]
        self.assertEqual(sorted(job["needs"]), ["carry", "member-sandbox", "pr", "smoke", "suite"])
        self.assertEqual(env, {"PR": "${{ needs.pr.result }}", "SUITE": "${{ needs.suite.result }}", "SMOKE": "${{ needs.smoke.result }}",
                               "SANDBOX": "${{ needs.member-sandbox.result }}",
                               "FAST": "${{ needs.carry.result == 'success' && needs.carry.outputs.fast == 'true' }}",
                               "CARRIED": "${{ needs.carry.outputs.carried == 'true' && needs.carry.outputs.carried_from != '' }}", "SOURCE": "${{ needs.carry.outputs.carried_from }}",
                               "PROOF": "${{ needs.carry.outputs.proof }}", "PROOF_TREE": "${{ needs.carry.outputs.proof_tree }}"})
        script = job["steps"][0]["run"]
        self.assertNotIn("${{", script)
        self.assertEqual(sorted(self.RESULT_ENV), sorted(env))

    def test_the_result_job_by_each_set_of_parts(self):
        tree, src = "ab" * 20, "https://example.invalid/runs/9"
        claim = ("fast tier only: the merge message of qargi feature finish claims a passing run of the whole-suite command on tree %s on the "
                 "lead's machine; not a CI run; the release pull request schedules the whole suite" % tree)
        carried = "the whole suite is carried from %s (the same tree); the fast tier passed on this commit" % src
        proof_env = dict(PROOF="true", PROOF_TREE=tree)
        cases = [
            ("proof only", dict(SMOKE="success", FAST="true", **proof_env), 0, [claim], ["carried from"]),
            ("carry only", dict(SMOKE="success", FAST="true", CARRIED="true", SOURCE=src), 0, [carried], ["fast tier only"]),
            ("both", dict(SMOKE="success", FAST="true", CARRIED="true", SOURCE=src, **proof_env), 0, [carried, claim], []),
            ("neither: the shards green", dict(SUITE="success"), 0, [], ["carried from", "fast tier only"]),
            ("carry failed, fast left at true: the shards ran and are green", dict(SUITE="success", FAST="false", PROOF="true", PROOF_TREE=tree), 0, [], ["fast tier only"]),
            ("carry failed, fast left at true, no shard", dict(FAST="false", PROOF="true", PROOF_TREE=tree), 1, ["no part of the suite ran"], ["fast tier only"]),
            ("a claim with the smoke skipped", dict(FAST="true", **proof_env), 1, ["no part of the suite ran"], ["fast tier only"]),
            ("a claim with the smoke failed", dict(SMOKE="failure", FAST="true", **proof_env), 1, ["a part of the suite did not pass"], ["fast tier only"]),
            ("a claim with the smoke cancelled", dict(SMOKE="cancelled", FAST="true", **proof_env), 1, ["a part of the suite did not pass"], ["fast tier only"]),
            ("a claim with a shard red", dict(SMOKE="success", SUITE="failure", FAST="true", **proof_env), 1, ["a part of the suite did not pass"], []),
            ("an ordinary pull request that passed", dict(PR="success"), 0, [], []),
            ("an ordinary pull request that failed", dict(PR="failure"), 1, ["a part of the suite did not pass"], []),
            ("sandbox failed", dict(PR="success", SANDBOX="failure"), 1, ["member sandbox: failure"], []),
            ("sandbox cancelled", dict(SUITE="success", SANDBOX="cancelled"), 1, ["member sandbox: cancelled"], []),
            ("sandbox skipped", dict(FAST="true", SMOKE="success", SANDBOX="skipped"), 1, ["member sandbox: skipped"], []),
            ("a pull request into master, the shards green", dict(SUITE="success"), 0, [], []),
            ("a manual run, the shards green", dict(SUITE="success"), 0, [], []),
            ("only the sandbox ran", {}, 1, ["no part of the suite ran"], []),
            ("every part skipped", dict(SANDBOX="skipped"), 1, ["member sandbox: skipped"], []),
        ]
        for name, env, want_rc, has, lacks in cases:
            with self.subTest(name):
                rc, out = self.run_result(**env)
                self.assertEqual(rc, want_rc, out)
                for line in has:
                    self.assertIn(line, out)
                for line in lacks:
                    self.assertNotIn(line, out)

    def test_the_result_job_passes_a_fast_tier_verdict_only_with_the_smoke_green(self):
        for r in ("success", "failure", "cancelled", "skipped", ""):
            for pr, suite, smoke in [(a, b, c) for a in (r, "skipped") for b in (r, "skipped") for c in (r, "skipped")]:
                for fast in ("true", "false"):
                    for carried, proof in (("", ""), ("true", ""), ("", "true"), ("true", "true")):
                        rc, out = self.run_result(PR=pr, SUITE=suite, SMOKE=smoke, FAST=fast, CARRIED=carried, SOURCE="https://example.invalid/runs/9",
                                                  PROOF=proof, PROOF_TREE="cd" * 20)
                        bad = {"failure", "cancelled"} & {pr, suite, smoke}
                        ok = not bad and (pr == "success" or suite == "success" or (fast == "true" and smoke == "success"))
                        self.assertEqual(rc == 0, ok, "%s %s %s fast=%s carried=%r proof=%r: %s" % (pr, suite, smoke, fast, carried, proof, out))
                        if ok and suite != "success" and pr != "success":
                            self.assertEqual("carried from https://example.invalid/runs/9" in out, carried == "true")
                            self.assertEqual("fast tier only" in out, proof == "true")

    def test_every_checkout_is_without_credentials_and_the_git_identity_is_set(self):
        for name, job in self.doc["jobs"].items():
            for s in job["steps"]:
                if str(s.get("uses", "")).startswith("actions/checkout@"):
                    self.assertIs(s["with"]["persist-credentials"], False, name)
        for name in ("pr", "suite", "smoke", "member-sandbox"):
            self.assertTrue(any("git config --global user.email" in s.get("run", "") for s in self.doc["jobs"][name]["steps"]), name)

    def test_every_job_has_a_timeout_not_below_the_budgets(self):
        totals = shard_totals()
        need = math.ceil((SLOW * max(totals) + SETUP) / 60)
        for name in ("pr", "suite"):
            self.assertGreaterEqual(self.doc["jobs"][name]["timeout-minutes"], need, "%s: the budgets ask for %d min" % (name, need))
        for name, job in self.doc["jobs"].items():
            self.assertIsInstance(job.get("timeout-minutes"), int, name)
        _, steps = plan("--tier", "fast")
        fast = sum(w for w, _ in steps)
        need_smoke = math.ceil((SLOW * fast + SETUP) / 60)
        self.assertGreaterEqual(self.doc["jobs"]["smoke"]["timeout-minutes"], need_smoke, "the fast tier asks for %d min" % need_smoke)
        budgets = {command: weight for weight, command in plan()[1]}
        sandbox = sum(budgets[command] for command in SANDBOX_TESTS)
        need_sandbox = math.ceil((SLOW * sandbox + SETUP) / 60)
        self.assertGreaterEqual(self.doc["jobs"]["member-sandbox"]["timeout-minutes"], need_sandbox,
                                "the member sandbox asks for %d min" % need_sandbox)

    def test_suite_timeout_covers_the_budgets_of_the_duration_selected_shards(self):
        whole, shards = suite_plans()
        budgets = {command: budget for budget, command in whole}
        totals = [sum(budgets[command] for command in shard) for shard in shards]
        seconds = SLOW * max(totals) + SETUP
        self.assertGreaterEqual(self.doc["jobs"]["suite"]["timeout-minutes"], math.ceil(seconds / 60),
                                "suite: shard budgets %s s require %g s (%.2f min)" % (totals, seconds, seconds / 60))


class Pins(unittest.TestCase):
    def test_every_action_is_pinned_to_a_full_commit_sha_with_a_version_comment(self):
        n = 0
        for f in ACTIONS:
            for line in text(f).splitlines():
                m = re.match(r"\s*(?:-\s+)?uses:\s*(\S+)(.*)$", line)
                if not m or m.group(1).startswith("./"):
                    continue
                n += 1
                self.assertRegex(m.group(1), r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", "%s: %s" % (f, line.strip()))
                self.assertRegex(m.group(2), r"^\s+#\s+v\d+(\.\d+)*\s*$", "%s: no version comment: %s" % (f, line.strip()))
        self.assertGreaterEqual(n, 3)

    def test_the_action_parses_and_caches_the_packages_by_their_list(self):
        need_yaml()
        a = yaml.safe_load(text(ACTIONS[1]))
        self.assertEqual(a["runs"]["using"], "composite")
        steps = a["runs"]["steps"]
        apt, release = [s for s in steps if s.get("uses", "").startswith("actions/cache@")]
        self.assertEqual(apt["uses"], release["uses"])
        self.assertEqual(apt["with"]["key"], "apt-ubuntu-24.04-${{ inputs.packages }}-v1")
        self.assertEqual(sorted(a["inputs"]["packages"]["default"].split()), ["bubblewrap", "jq", "python3-yaml", "shellcheck"])   # the tests that parse the workflow fail in CI without python3-yaml
        install, = [s for s in steps if "apt-get install" in s.get("run", "")]
        self.assertEqual(install["env"]["PACKAGES"], "${{ inputs.packages }}")
        self.assertNotIn("gitleaks", install["run"])

    def test_the_action_allows_user_namespaces_and_tries_bubblewrap(self):
        need_yaml()
        steps = yaml.safe_load(text(ACTIONS[1]))["runs"]["steps"]
        install, = [n for n, s in enumerate(steps) if "apt-get install" in s.get("run", "")]
        allow, = [n for n, s in enumerate(steps) if "sysctl" in s.get("run", "")]
        self.assertLess(install, allow)
        self.assertEqual(steps[allow]["shell"], "bash")
        self.assertNotIn("if", steps[allow])
        run = steps[allow]["run"]
        for line in ("sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0", "if [ -e /proc/sys/kernel/unprivileged_userns_clone ]; then",
                     "sudo sysctl -w kernel.unprivileged_userns_clone=1"):
            self.assertIn(line, [x.strip() for x in run.splitlines()])
        with tempfile.TemporaryDirectory() as d:                                                 # sudo and bwrap are stand-ins: nothing of the host changes
            for name, body in (("sudo", "exit 0"), ("bwrap", 'case $1 in --version) ;; *) echo TABLE; exit "$BWRAP_RC" ;; esac')):
                with open(os.path.join(d, name), "w") as f:
                    f.write("#!/bin/sh\n%s\n" % body)
                os.chmod(f.name, 0o755)
            for rc in (0, 1):
                with self.subTest(bwrap=rc):
                    p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run], capture_output=True, text=True,
                                       env=dict(os.environ, PATH=d + ":/usr/bin:/bin", BWRAP_RC=str(rc)))
                    self.assertEqual(p.returncode, rc, p.stderr)
                    self.assertIn("TABLE\n", p.stdout)

    def test_gitleaks_release_matches_the_secret_scan(self):
        need_yaml()
        steps = yaml.safe_load(text(ACTIONS[1]))["runs"]["steps"]
        release, = [s for s in steps if s.get("id") == "release"]
        scan = text(os.path.join(ROOT, "lib", "gitleaks.py"))
        required, = re.findall(r'^GITLEAKS_VERSION\s*=\s*"([^"]+)"', scan, re.M)
        self.assertEqual(release["env"]["GITLEAKS_VERSION"], required)
        sha, = re.findall(r'^    "x64": "([0-9a-f]{64})",$', scan, re.M)
        self.assertEqual(release["env"]["GITLEAKS_SHA256"], sha)

    def test_gitleaks_tarball_is_verified_even_on_a_cache_hit(self):
        need_yaml()
        steps = yaml.safe_load(text(ACTIONS[1]))["runs"]["steps"]
        cache, = [s for s in steps if s.get("with", {}).get("path") == "${{ runner.temp }}/gitleaks/gitleaks.tar.gz"]
        install, = [s for s in steps if "gitleaks version" in s.get("run", "")]
        for name in ("version", "sha256"):
            pin = "${{ steps.release.outputs.%s }}" % name
            self.assertIn(pin, cache["with"]["key"])
            self.assertEqual(install["env"]["GITLEAKS_" + name.upper()], pin)
        run = install["run"]
        download = run.index("curl --fail --location --proto '=https' --tlsv1.2")
        verify = run.index('"$GITLEAKS_SHA256" | sha256sum -c -')
        self.assertLess(run.index("\nfi\n", download), verify)
        self.assertLess(verify, run.index("tar -xzf gitleaks.tar.gz gitleaks\n"))
        self.assertIn("install -m 0755 gitleaks /usr/local/bin/gitleaks", run)


class NeedYaml(unittest.TestCase):
    def test_absent_pyyaml_skips_outside_ci_and_fails_in_ci(self):
        need_yaml(have=object(), ci=True)
        need_yaml(have=object(), ci=False)
        with self.assertRaises(unittest.SkipTest):
            need_yaml(have=False, ci=False)
        with self.assertRaises(AssertionError):
            need_yaml(have=False, ci=True)
        for var in ("CI", "GITHUB_ACTIONS"):
            with unittest.mock.patch.dict(os.environ, {"CI": "", "GITHUB_ACTIONS": "", var: "true"}):
                with self.assertRaises(AssertionError):
                    need_yaml(have=False)
        with unittest.mock.patch.dict(os.environ, {"CI": "", "GITHUB_ACTIONS": ""}):
            with self.assertRaises(unittest.SkipTest):
                need_yaml(have=False)

    def test_the_tools_action_installs_pyyaml(self):
        self.assertIn("python3-yaml", text(ACTIONS[1]))


def fast_gaps(steps):
    """The areas of FAST_AREAS that no step of tier fast covers; steps are (tier, command)."""
    return [area for area, rx in FAST_AREAS.items() if not any(tier == "fast" and re.search(rx, cmd) for tier, cmd in steps)]


class Manifest(unittest.TestCase):
    def test_every_area_that_decides_keeps_a_step_in_the_fast_tier(self):
        rows = [row.split("|") for row in text(os.path.join(ROOT, "tests/suite.txt")).splitlines() if row.count("|") >= 4 and not row.startswith("#")]
        steps = [(r[0].strip(), r[4].strip()) for r in rows]
        self.assertEqual(fast_gaps(steps), [], "no step of tier fast is left for these areas: tests/suite.txt")
        for area, rx in FAST_AREAS.items():
            with self.subTest(area=area):
                self.assertTrue(any(re.search(rx, cmd) for _, cmd in steps), "%s matches no step at all" % area)
                self.assertEqual(fast_gaps([("full" if re.search(rx, cmd) else tier, cmd) for tier, cmd in steps]), [area])

    def test_provider_steps_collect_each_test_id_exactly_once(self):
        import test_provider

        def ids(suite):
            for test in suite:
                if isinstance(test, unittest.TestSuite):
                    yield from ids(test)
                else:
                    yield test.id()

        manifest = text(os.path.join(ROOT, "tests/suite.txt"))
        steps = []
        for line in manifest.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            row = [field.strip() for field in line.split("|")]
            command = row[4].split()
            if command[:2] == ["python3", "tests/test_provider.py"]:
                self.assertEqual(row[:2], ["full", "par"])
                steps.append(command[2:])
        self.assertCountEqual(steps, [[name] for name in PROVIDER_PARTS])
        loader = unittest.TestLoader()
        whole = list(ids(loader.loadTestsFromModule(test_provider)))
        self.assertEqual(len(whole), len(set(whole)))
        selected, case_ids = [], []
        for (name,) in steps:
            part = list(ids(loader.loadTestsFromName(name, test_provider)))
            self.assertTrue(part, name)
            selected.extend(part)
            if name != "ExceptCases":
                case_ids.extend(part)
        self.assertCountEqual(case_ids, ids(loader.loadTestsFromName("Cases", test_provider)))
        self.assertCountEqual(selected, whole)
        self.assertFalse(loader.errors)

    def test_member_policy_changes_select_the_full_tier_regressions(self):
        provider = {"python3 tests/test_provider.py " + name for name in PROVIDER_PARTS}
        adapter, startup = ("python3 tests/test_%s.py" % name for name in ("provider_adapter", "startup"))
        manifest = text(os.path.join(ROOT, "tests/suite.txt"))
        guard, = [row.split("|")[4].strip() for row in manifest.splitlines() if re.match(r"full \|.*\| python3 tests/test_guard\.py( |$)", row)]
        policy = provider | {adapter, startup, guard}
        cases = {
            "lib/provider.sh": provider,
            "lib/provider.py": provider,
            "tests/dummy_signin.py": provider,
            "lib/gated_answers.py": provider,
            "lib/answers_lock.py": provider,
            "lib/member_policy.py": policy,
            "lib/providers/policy/member.json": policy,
            "lib/providers/claude-code.json": policy,
            "lib/providers/codex.json": policy,
            "lib/providers/claude-platform.json": policy,
            "lib/local_run.py": provider,
            "lib/conformance/cases.py": provider,
            "lib/conformance/run.sh": provider,
            "tests/providers/claude-code/stub": provider,
            "tests/providers/claude-code/fixtures/default.json": provider,
            "tests/test_provider.py": provider,
            "lib/agent.sh": {adapter},
            "lib/guard.py": {adapter, startup, guard},
            "lib/packs_mcp.py": {startup, guard},
            "lib/member_sandbox.py": {guard},
        }
        rows = [row for row in manifest.splitlines() if row.count("|") >= 4 and row.split("|")[4].strip() in policy]
        with tempfile.TemporaryDirectory() as scratch:
            os.mkdir(os.path.join(scratch, "tests"))
            for name in ["tests/run.sh"] + [command.split()[1] for command in policy]:
                shutil.copyfile(os.path.join(ROOT, name), os.path.join(scratch, name))
            with open(os.path.join(scratch, "tests/suite.txt"), "w") as stream:
                stream.write("\n".join(rows) + "\n")
            for path, expected in cases.items():
                with self.subTest(path=path):
                    with open(os.path.join(scratch, "changed.txt"), "w") as stream:
                        stream.write(path + "\n")
                    _, steps = plan("--tier", "fast", "--changed-files", "changed.txt", root=scratch)
                    self.assertFalse(expected.difference(c for _, c in steps))

    def test_a_change_of_the_member_sandbox_selects_every_attempt_group(self):
        """lib/attempts.py asks the sandbox for the allocation of a TMP."""
        rows = [row for row in text(os.path.join(ROOT, "tests/suite.txt")).splitlines()
                if row.count("|") >= 4 and row.split("|")[4].strip().startswith("python3 tests/test_attempts.py ")]
        commands = {row.split("|")[4].strip() for row in rows}
        self.assertEqual(len(commands), 5)
        with tempfile.TemporaryDirectory() as scratch:
            os.mkdir(os.path.join(scratch, "tests"))
            for name in ("tests/run.sh", "tests/test_attempts.py"):
                shutil.copyfile(os.path.join(ROOT, name), os.path.join(scratch, name))
            with open(os.path.join(scratch, "tests/suite.txt"), "w") as stream:
                stream.write("".join("full |" + row.split("|", 1)[1] + "\n" for row in rows))
            for path in ("lib/member_sandbox.py", "lib/member-sandbox.json", "lib/paths_doc.py", "tests/test_member_sandbox.py", "lib/unrelated.py"):
                with self.subTest(path=path):
                    with open(os.path.join(scratch, "changed.txt"), "w") as stream:
                        stream.write(path + "\n")
                    _, steps = plan("--tier", "fast", "--changed-files", "changed.txt", root=scratch)
                    self.assertEqual({c for _, c in steps}, set() if path == "lib/unrelated.py" else commands)

    def test_member_snapshots_select_all_selection_review_provider_and_path_inputs(self):
        command = 'python3 tests/test_member_skills.py'
        row = next(line for line in text(os.path.join(ROOT, 'tests/suite.txt')).splitlines() if command in line)
        cases = ['lib/member_skills.py', 'lib/attempts.py', 'lib/local_run.py', 'lib/local.sh',
                 'lib/gated_answers.py', 'lib/packs.sh', 'lib/project.sh', 'lib/provider.py',
                 'lib/providers/codex.json', 'lib/providers/codex/local-run.md',
                 'lib/packs_check.py', 'lib/packs_compat.py', 'lib/packs_mcp.py',
                 'lib/packs_render.py', 'lib/conformance/review.py', 'lib/prepared_request.py',
                 'lib/paths.py', 'lib/linker.py', 'lib/role.py', 'lib/agent.sh', 'lib/lib.sh',
                 'lib/model-defaults.json', 'lib/project_profile.py', 'lib/render.py', 'lib/procenv.py',
                 'roles/review/role.json', 'agents/member.body.md',
                 'contract/core.md', 'contract/write.md', 'tests/prepared_request_cases.py',
                 'tests/member_skills_fixture.py', 'tests/attempt_fixture.py',
                 'tests/hermetic.py', 'tests/hermetic.sh']
        with tempfile.TemporaryDirectory() as scratch:
            os.mkdir(os.path.join(scratch, 'tests'))
            for name in ('run.sh', 'test_member_skills.py'):
                shutil.copyfile(os.path.join(ROOT, 'tests', name), os.path.join(scratch, 'tests', name))
            suite, changed = (os.path.join(scratch, name) for name in ('tests/suite.txt', 'changed.txt'))
            with open(suite, 'w') as stream:
                stream.write(row + '\n')
            for path in cases + ['', 'README.md', 'lib/unrelated.py']:
                with self.subTest(path=path):
                    with open(changed, 'w') as stream:
                        stream.write(path + '\n' if path else '')
                    _, steps = plan('--tier', 'fast', '--manifest', suite, '--changed-files', changed, root=scratch)
                    self.assertEqual(command in [c for _, c in steps], path in cases)

    def test_skill_budget_changed_inputs_select_the_step(self):
        command = "bash tests/test_skill_budget.sh"
        manifest = text(os.path.join(ROOT, "tests", "suite.txt"))
        row = next(line for line in manifest.splitlines() if command in line)
        fields = [field.strip() for field in row.split("|")]
        self.assertEqual(fields[:2], ["fast", "par"])
        self.assertEqual(fields[4], command)
        with tempfile.TemporaryDirectory() as scratch:
            os.mkdir(os.path.join(scratch, "tests"))
            for name in ("run.sh", "test_skill_budget.sh"):
                shutil.copyfile(os.path.join(ROOT, "tests", name), os.path.join(scratch, "tests", name))
            suite = os.path.join(scratch, "tests", "suite.txt")
            changed = os.path.join(scratch, "changed.txt")
            with open(suite, "w") as stream:
                stream.write("full" + row[len("fast"):] + "\n")
            cases = [
                "skills/qargi-flow/SKILL.md", "skills/qargi-flow/marshal.md",
                "skills/example/data.txt", "skills/example/nested/reference.md",
                "packs/skills/review-findings/SKILL.md", "packs/skills/example/nested/reference.md",
                "contract/core.md", "contract/write.md", "contract/read-only.md", "contract/nested/addendum.md",
                "roles/build/ROLE.md", "agents/member.md", "agents/member.body.md",
                "provision/templates/provider-notes.md", "lib/providers/codex/local-run.md",
                "lib/providers/example/nested/addendum.md", "lib/providers/codex.json",
                "tests/skill-dup-allowlist.txt",
                "tests/skill-verbs-allowlist.txt", "lib/commands.py", "tests/test_skill_budget.sh",
            ]
            for path in cases + ["", "README.md", "lib/unrelated.py", "packs/baseline.json",
                                 "contract/manifest.example.json", "packs/skills/example/data.json"]:
                with self.subTest(path=path):
                    with open(changed, "w") as stream:
                        stream.write(path + "\n" if path else "")
                    _, steps = plan("--tier", "fast", "--manifest", suite, "--changed-files", changed, root=scratch)
                    self.assertEqual(command in [c for _, c in steps], path in cases)
        _, fast = plan("--tier", "fast")
        self.assertIn(command, [c for _, c in fast])

    def test_changelog_selects_the_full_tier_strict_converter_in_fast_plans(self):
        command = "python3 tests/test_site.py Converter.test_the_changelog_converts_with_the_literal_option"
        rows = [line.split("|") for line in text(os.path.join(ROOT, "tests", "suite.txt")).splitlines()
                if command in line]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0].strip(), "full")
        self.assertEqual(rows[0][-1].strip(), "CHANGELOG.md")
        with tempfile.NamedTemporaryFile(mode="w+") as changed:
            for content, selected in (("", False), ("CHANGELOG.md\n", True)):
                changed.seek(0)
                changed.truncate()
                changed.write(content)
                changed.flush()
                _, steps = plan("--tier", "fast", "--changed-files", changed.name)
                self.assertEqual(command in [c for _, c in steps], selected)
        _, whole = plan()
        self.assertIn(command, [c for _, c in whole])
        self.assertIn("python3 tests/test_site.py", [c for _, c in whole])

    def test_a_change_of_release_layout_selects_the_steps_whose_tests_run_it(self):
        manifest = text(os.path.join(ROOT, "tests", "suite.txt"))
        commands = ["bash tests/test_changelog_renumber.sh", "bash tests/test_attach.sh", "python3 tests/test_help.py", "python3 tests/test_discover.py",
                    "bash tests/test_packs_render.sh claude", "bash tests/test_packs_render.sh fake", "bash tests/test_packs_render.sh codex",
                    "bash tests/test_dry_run.sh", "bash tests/test_plan_record.sh", "bash tests/test_plan_record_sites.sh verbs",
                    "bash tests/test_plan_record_sites.sh release",
                    "bash tests/test_resume.sh", "bash tests/test_resume_push.sh", "bash tests/test_backlog.sh", "bash tests/test_flow.sh",
                    "bash tests/test_journal.sh"]
        rows = [next(l for l in manifest.splitlines() if l.count("|") >= 4 and l.split("|")[4].strip() == c) for c in commands]
        with tempfile.TemporaryDirectory() as scratch:
            os.mkdir(os.path.join(scratch, "tests"))
            shutil.copyfile(os.path.join(ROOT, "tests", "run.sh"), os.path.join(scratch, "tests", "run.sh"))
            for c in commands:
                name = c.split()[1]
                shutil.copyfile(os.path.join(ROOT, name), os.path.join(scratch, name))
            suite, changed = os.path.join(scratch, "tests", "suite.txt"), os.path.join(scratch, "changed.txt")
            with open(suite, "w") as stream:
                stream.write("".join("full |" + r.split("|", 1)[1] + "\n" for r in rows))
            for path, selected in (("lib/release_layout.py", set(commands)), ("lib/unrelated.py", set()), ("", set())):
                with self.subTest(path=path):
                    with open(changed, "w") as stream:
                        stream.write(path + "\n" if path else "")
                    _, steps = plan("--tier", "fast", "--manifest", suite, "--changed-files", changed, root=scratch)
                    self.assertEqual(set(c for _, c in steps), selected)

    def test_the_header_states_what_a_budget_is_and_not_that_it_only_shrinks(self):
        head = " ".join(l.lstrip("# ") for l in text(os.path.join(ROOT, "tests", "suite.txt")).splitlines() if l.startswith("#"))
        self.assertIn("a budget is the last recorded duration of the step on the reference machine, rounded up by a tenth; "
                      "the run reports a step that takes more than 1.5x its budget", head)
        self.assertNotIn("only shrinks", head)
        for f in ("CONTRIBUTING.md", os.path.join("tests", "run.sh")):
            self.assertNotRegex(text(os.path.join(ROOT, f)), r"[Bb]udgets? (only )?shrinks?\b", f)

    def test_every_step_is_well_formed_a_budget_of_a_second_and_a_timeout_that_covers_the_slow_limit(self):
        n = 0
        for l in text(os.path.join(ROOT, "tests", "suite.txt")).splitlines():
            if not l.strip() or l.lstrip().startswith("#"):
                continue
            f = [x.strip() for x in l.split("|")]
            self.assertGreaterEqual(len(f), 5, l)
            self.assertIn(f[0], ("fast", "full"), l)
            self.assertIn(f[1], ("par", "serial"), l)
            self.assertRegex(f[2] + f[3], r"^\d+$", l)
            self.assertGreaterEqual(int(f[3]), 1, l)
            self.assertGreaterEqual(int(f[2]), SLOW * int(f[3]), "the timeout is below the slow limit: " + l)
            n += 1
        self.assertGreater(n, 100)

    def test_a_file_run_in_parts_has_every_part_in_exactly_one_step(self):
        self.assertEqual(split_problems(text(os.path.join(ROOT, "tests", "suite.txt")), lambda p: text(os.path.join(ROOT, p))), [])

    def test_release_parts_reject_uppercase(self):
        # both scripts cd before setup: stop there if an invalid selector gets through
        probe = 'cd() { exit 99; }; source "$0"'
        for script, part in (("tests/test_release_ci.sh", "PR"), ("tests/test_release_tag_sign.sh", "RECOVERY")):
            for options in ([], ["-O", "nocasematch"]):
                with self.subTest(script=script, options=options):
                    result = subprocess.run(["bash", *options, "-c", probe, script, part], cwd=ROOT,
                                            env={"PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("usage: " + script, result.stderr)

    def test_the_parts_check_finds_a_part_left_out_named_twice_or_unknown(self):
        files = {
            "tests/test_u.py": "import unittest\nclass Fixture(unittest.TestCase):\n    def setUp(self): pass\n"
                               "class One(Fixture):\n    def test_a(self): pass\nclass Two(Fixture):\n    def test_b(self): pass\n"
                               "class Three(One):\n    pass\n",
            "tests/test_s.sh": 'PARTS="a b"\nPART=${1:-all}\n# if part c is a comment\nif part a; then :; fi\n[ x ] && part b && :\n',
            "tests/test_n.sh": 'PART=${1:-all}\n',
            # a typo in a block name or a declared part no block selects
            "tests/test_t.sh": 'PARTS="a b"\nif part a; then :; fi\nif part bb; then :; fi\n',
            "tests/test_m.sh": 'PARTS="main x-a x-b"\ncase $PART in all|x-a) f;; esac\nif [ "$PART" != main ]; then :; fi\n'
                               'if [ "$PART" = x-b ]; then :; fi\n',
            "tests/test_l.sh": 'if sec 1; then :; fi\nif sec 2; then :; fi\nif sec 3; then :; fi\n',
            "tests/test_pl.sh": 'PARTS="x y"\nif part x; then :; fi\nif part y; then\n  if sec a; then :; fi\n  if sec b; then :; fi\nfi\n',
        }
        row = "full | par | 60 | 1 | %s\n"
        check = lambda *cmds: split_problems("".join(row % c for c in cmds), files.__getitem__)
        self.assertEqual(case_classes(files["tests/test_u.py"]), ["One", "Three", "Two"])
        self.assertEqual(check("python3 tests/test_u.py One Three", "python3 tests/test_u.py Two", "bash tests/test_s.sh a",
                               "bash tests/test_s.sh b"), [])
        self.assertEqual(check("python3 tests/test_u.py One Two"), ["tests/test_u.py: the class Three is named by 0 steps, not exactly one"])
        self.assertEqual(check("python3 tests/test_u.py One Three", "python3 tests/test_u.py Two Three", "python3 tests/test_u.py Four"),
                         ["tests/test_u.py: a step names Four, which is no class of the file",
                          "tests/test_u.py: the class Three is named by 2 steps, not exactly one"])
        self.assertEqual(check("bash tests/test_s.sh a"), ["tests/test_s.sh: the part b is named by 0 steps, not exactly one"])
        self.assertEqual(check("bash tests/test_s.sh a b", "bash tests/test_s.sh c"),
                         ["tests/test_s.sh: a step names a b, not one part", "tests/test_s.sh: a step names c, which is no part of the file"])
        self.assertEqual(check("bash tests/test_n.sh a"), ['tests/test_n.sh is run in parts but declares no PARTS="..." line'])
        self.assertEqual(check("bash tests/test_t.sh a", "bash tests/test_t.sh b"),
                         ["tests/test_t.sh: the file selects the part bb, which PARTS does not declare (it runs in no step)",
                          "tests/test_t.sh: PARTS declares b, which the file never selects (its step would test nothing)"])
        self.assertEqual(check("bash tests/test_m.sh main", "bash tests/test_m.sh x-a", "bash tests/test_m.sh x-b"), [])
        self.assertEqual(check("bash tests/test_l.sh 1,3", "bash tests/test_l.sh 2"), [])
        self.assertEqual(check("bash tests/test_l.sh 1,2", "bash tests/test_l.sh 2,4"),
                         ["tests/test_l.sh: the section 2 is named by 2 steps, not exactly one",
                          "tests/test_l.sh: the section 3 is named by 0 steps, not exactly one", "tests/test_l.sh: a step names 4, which is no section of the file"])
        self.assertEqual(check("bash tests/test_l.sh 1,2,3", "bash tests/test_l.sh 1 2"), ["tests/test_l.sh: a step names 1 2, not one list of sections"])
        self.assertEqual(check("bash tests/test_pl.sh x", "bash tests/test_pl.sh y a", "bash tests/test_pl.sh y b"), [])
        self.assertEqual(check("bash tests/test_pl.sh y a"), ["tests/test_pl.sh: the section b is named by 0 steps, not exactly one",
                                                              "tests/test_pl.sh: the part x is named by 0 steps, not exactly one"])
        self.assertEqual(check("bash tests/test_pl.sh x a", "bash tests/test_pl.sh y b"), ["tests/test_pl.sh: sections are named for 2 parts, not one"])
        for form in ("if sec 9 ; then :; fi", 'if sec "9"; then :; fi', "sec 9 && {", "if sec 9 && true; then :; fi", "elif sec 9; then", "  ! sec 9 || :", ":; if sec 9; then :; fi"):
            with self.subTest(form=form):
                files["tests/test_f.sh"] = "sec() { :; }\n# sec 8 is a comment\nfor sec in a; do :; done\nif sec 1; then :; fi\n%s\n" % form
                self.assertEqual(check("bash tests/test_f.sh 1"), ["tests/test_f.sh: a section is not asked for as `if sec NAME;`: " + form.strip()])
        # a step with arguments repeats a selection of the file
        self.assertEqual(check("python3 tests/test_u.py", "python3 tests/test_u.py One", "bash tests/test_s.sh", "bash tests/test_s.sh a"), [])


class PreparedRun(unittest.TestCase):
    """The key that tests/prepared_run.py keeps a run under."""

    def test_the_key_changes_with_every_file_that_prepare_reads(self):
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        import prepared_run
        with tempfile.TemporaryDirectory() as t:
            repo, tool = os.path.join(t, "repo"), os.path.join(t, "tool")
            for d in ("repo", "home", "conf", "state", "tool/bin", "tool/lib", "tool/contract", "tool/roles/build"):
                os.makedirs(os.path.join(t, d))
            subprocess.run(["git", "init", "-q", repo], check=True)
            files = [os.path.join(t, f) for f in ("repo/tracked", "repo/new", "tool/bin/qargi", "tool/lib/a.py", "tool/contract/base.md", "tool/roles/build/ROLE.md")]
            for f in files:
                with open(f, "w") as out:
                    out.write("a\n")
            subprocess.run(["git", "-C", repo, "add", "tracked"], check=True)
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.net", "commit", "-q", "-m", "one"], check=True)
            with unittest.mock.patch.dict(os.environ, HOME=os.path.join(t, "home"), QARGI_CONF=os.path.join(t, "conf"), TMPDIR=t):
                key = lambda: prepared_run.fingerprint([os.path.join(tool, "bin", "qargi"), "local", "prepare"], repo, os.path.join(t, "state"))
                seen = [key()]
                self.assertEqual(key(), seen[0])
                for f in files:
                    for text_ in ("b\n", "c\n"):           # the second one changes the content alone: git status prints the same
                        st = os.stat(f)
                        with open(f, "w") as out:
                            out.write(text_)
                        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
                        self.assertNotIn(key(), seen, f)
                        seen.append(key())


SC = "shellcheck -x -S warning "
LINTED = ("lib/*.sh", "lib/conformance/*.sh", "bin/qargi", "install.sh", "tests/*.sh")


def run_sh_functions(*names):
    """The bodies of the named functions of tests/run.sh, as text for bash."""
    src = text(os.path.join(ROOT, "tests", "run.sh"))
    return "\n".join(m.group(0) for m in (re.search(r"(?ms)^%s\(\) \{.*?^\}$" % n, src) for n in names) if m)


def shellcheck_coverage(manifest, root):
    """Messages for the shellcheck steps of a manifest: an operand that names no file, and where their files together differ from LINTED."""
    problems, linted = [], set()
    fn = run_sh_functions("sc_parse")
    for l in manifest.splitlines():
        if not l.strip() or l.lstrip().startswith("#") or l.count("|") < 4:
            continue
        cmd = l.split("|")[4].strip()
        if cmd.split()[:1] != ["shellcheck"]:
            continue
        p = subprocess.run(["bash", "-c", fn + '\nsc_parse "$1" && printf "%s\\0" "${SC_FILES[@]}"', "_", cmd], cwd=root, capture_output=True, text=True)
        if p.returncode != 0:
            problems.append((p.stdout + p.stderr).strip())
            continue
        linted.update(os.path.normpath(n) for n in p.stdout.split("\0") if n)
    want = {n for pat in LINTED for n in glob.glob(pat, root_dir=root) if os.path.isfile(os.path.join(root, n))}
    problems += ["%s is linted by no shellcheck step" % n for n in sorted(want - linted)]
    problems += ["%s is linted by a shellcheck step but is not one of %s" % (n, " ".join(LINTED)) for n in sorted(linted - want)]
    return problems


class Lint(unittest.TestCase):
    def test_the_shellcheck_steps_lint_exactly_the_shell_files(self):
        self.assertEqual(shellcheck_coverage(text(os.path.join(ROOT, "tests", "suite.txt")), ROOT), [])

    def test_the_coverage_check_reads_the_steps_as_the_runner_does(self):
        rows = ["full | par | 10 | 1 | shellcheck -x -S warning lib/[[:alpha:]]*.sh lib/conformance/*.sh | lib/*.sh",
                "full | par | 10 | 1 | shellcheck -x -S warning bin/qargi",
                "full | par | 10 | 1 | shellcheck -x -S warning -- install.sh",
                "full | par | 10 | 1 | shellcheck -x -S warning tests/test_*.sh",
                "full | par | 10 | 1 | shellcheck -S warning -x tests/[!t]*.sh",
                "# full | par | 10 | 1 | shellcheck -x -S warning nothing/*.sh",
                "fast | par | 10 | 1 | bash tests/test_a.sh | tests/nothing.sh"]
        with tempfile.TemporaryDirectory() as t:
            for n in ("lib/a.sh", "lib/conformance/c.sh", "bin/qargi", "install.sh", "tests/test_a.sh", "tests/fixtures.sh", "tests/tool.sh", "README.md"):
                os.makedirs(os.path.dirname(os.path.join(t, n)), exist_ok=True)
                with open(os.path.join(t, n), "w") as f:
                    f.write("#!/bin/sh\n")
            self.assertEqual(shellcheck_coverage("\n".join(rows), t), ["tests/tool.sh is linted by no shellcheck step"])
            rows[4] = "full | par | 10 | 1 | shellcheck -S warning -x tests/[!t]*.sh tests/tool.sh"
            self.assertEqual(shellcheck_coverage("\n".join(rows), t), [])
            extra = rows + ["full | par | 10 | 1 | shellcheck -S warning -x README.md"]
            self.assertEqual(shellcheck_coverage("\n".join(extra), t), ["README.md is linted by a shellcheck step but is not one of " + " ".join(LINTED)])
            missing = rows + ["full | par | 10 | 1 | shellcheck -x -S warning lib/none*.sh"]
            self.assertEqual(shellcheck_coverage("\n".join(missing), t),
                             ["shellcheck: lib/none*.sh names no file (in the step: shellcheck -x -S warning lib/none*.sh)"])

    def run_shellcheck(self, cwd, step):
        """run_shellcheck of tests/run.sh, as the runner calls it for a step, in cwd: (exit status, output)."""
        fn = run_sh_functions("sc_parse", "run_shellcheck")
        p = subprocess.run(["bash", "-c", fn + '\nrun_shellcheck "$1"', "_", step], cwd=cwd, capture_output=True, text=True,
                           env=dict(os.environ, SC_JOBS="2", SC_DIR=tempfile.mkdtemp(dir=cwd)))
        return p.returncode, p.stdout + p.stderr

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_the_runner_fails_a_shellcheck_step_whose_word_names_no_file(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "lib"))
            with open(os.path.join(t, "lib", "a.sh"), "w") as f:
                f.write("#!/bin/sh\necho a\n")
            self.assertEqual(self.run_shellcheck(t, SC + "lib/*.sh"), (0, ""))
            for word in ("tests/t[!e]*.sh", "bin/qargi"):
                rc, out = self.run_shellcheck(t, SC + "lib/*.sh " + word)
                self.assertEqual(rc, 1, out)
                self.assertIn("shellcheck: %s names no file" % word, out)

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_the_runner_keeps_the_options_of_a_step_and_checks_only_its_operands(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "lib"))
            with open(os.path.join(t, "lib", "a.sh"), "w") as f:
                f.write("#!/bin/sh\necho a\n")
            with open(os.path.join(t, "install.sh"), "w") as f:
                f.write("#!/bin/sh\nunused=1\n")
            self.assertEqual(self.run_shellcheck(t, SC + "-- lib/*.sh"), (0, ""))
            self.assertEqual(self.run_shellcheck(t, "shellcheck -x -S warning -- install.sh")[0], 1)
            self.assertEqual(self.run_shellcheck(t, "shellcheck -x -S warning -e SC2034 -- install.sh"), (0, ""))
            self.assertEqual(self.run_shellcheck(t, "shellcheck -x -S error install.sh lib/a.sh"), (0, ""))
            rc, out = self.run_shellcheck(t, SC + "-- lib/*.sh -x")
            self.assertEqual(rc, 1, out)
            self.assertIn("shellcheck: -x names no file", out)


class Durations(unittest.TestCase):
    def test_the_file_is_in_the_format_of_save_durations(self):
        lines = text(os.path.join(ROOT, "tests", "durations.txt")).splitlines()
        self.assertGreater(len(lines), 50)
        for l in lines:
            self.assertRegex(l, r"^\d+ \S.*$")
        self.assertEqual(len(lines), len(set(l.split(" ", 1)[1] for l in lines)), "a command twice")

    def test_every_step_of_the_suite_has_a_row_and_every_row_a_step(self):
        # a step with no row counts as its budget, which unbalances the CI shards
        steps = set()
        for l in text(os.path.join(ROOT, "tests", "suite.txt")).splitlines():
            l = l.strip()
            if l and not l.startswith("#"):
                steps.add(l.split("|")[4].strip())
        rows = set(l.split(" ", 1)[1] for l in text(os.path.join(ROOT, "tests", "durations.txt")).splitlines() if l.strip())
        self.assertEqual(sorted(steps - rows), [], "steps of tests/suite.txt with no row in tests/durations.txt")
        self.assertEqual(sorted(rows - steps), [], "rows of tests/durations.txt with no step in tests/suite.txt")

    def test_the_shards_by_the_durations_are_balanced_within_1_3(self):
        t = shard_totals("--durations", "tests/durations.txt")
        self.assertTrue(all(t), t)
        self.assertLessEqual(max(t) / min(t), 1.3, "planned seconds per shard: %s" % t)

    def test_the_shards_by_the_budgets_are_balanced_within_1_3(self):
        t = shard_totals()
        self.assertLessEqual(max(t) / min(t), 1.3, "planned seconds per shard: %s" % t)

    def test_the_shards_together_are_the_whole_manifest(self):
        whole, shards = suite_plans()
        parts = [command for shard in shards for command in shard]
        self.assertEqual(sorted(parts), sorted(c for _, c in whole))


if __name__ == "__main__":
    unittest.main()
