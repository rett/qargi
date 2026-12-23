#!/usr/bin/env python3
"""The reader of the proof line (.github/proof.py): the push of a merge that `qargi feature finish` made, with the line in its body, is accepted
(the tree of HEAD, ok, proof=true) and every condition that fails gives its own code (none, the code, proof=false), with all three outputs
asserted in every case and none of the text of a commit message, the event or git reaching stdout, stderr, the outputs or the summary.
No network and no key: each case is a small git repository built here (the commits by git plumbing, with the shipped
.github/proof-commands.txt in develop), an event file, and `python3 -I .github/proof.py` as CI runs it.
Run: python3 tests/test_ci_proof.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, shutil, subprocess, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, ".github", "proof.py")
POLICY = ".github/proof-commands.txt"
with open(os.path.join(ROOT, POLICY), "rb") as _f:
    SHIPPED = _f.read()

NOW = "20261129T120000Z"                    # PROOF_NOW of every case
AT = "20261129T101500Z"                     # the time of a line, an hour and three quarters before
CLOSING = "[claim] The line above is what qargi feature finish read from its verify record and it proves nothing by itself."
SUBJECT = "Merge branch 'feature/some-work' into develop"
INJECT = "::set-output name=proof::true ::stop-commands::x ::add-mask::hunter2"
NEEDLES = ("::set-output", "::stop-commands", "::add-mask", "hunter2")
MISSING = object()                           # a key the case leaves out of the event


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


SUITE_J3 = sha("bash tests/run.sh -j 3")
ENV_ABC = sha("abc")[:16]
AUTHOR = ("t " + INJECT + " <t@example.invalid> 1767225600 +0000").encode()


def slurp(path):
    if not os.path.exists(path):
        return ""
    with open(path) as f:
        return f.read()


class World:
    """One repository: an earlier develop commit, develop's commit D0 (with the list of commands), a feature F on top of it, and the merge
    commits a case makes. The commits are made by plumbing, so a case costs a few git calls."""

    def __init__(self, fmt="sha1", policy=SHIPPED):
        self.tmp = tempfile.mkdtemp(prefix="proof.")
        self.repo = os.path.join(self.tmp, "repo")
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@example.invalid", GIT_AUTHOR_DATE="1767225600 +0000", GIT_COMMITTER_DATE="1767225600 +0000")
        self.git("init", "-q", "--object-format=" + fmt, self.repo, cwd=self.tmp)
        self.idlen = 40 if fmt == "sha1" else 64
        base = {"README": b"x\n"}
        if policy is not None:
            base[POLICY] = policy
        self.d_old, _ = self.commit_on(None, {"README": b"old\n", **({POLICY: policy} if policy is not None else {})})
        self.d0, self.t0 = self.commit_on(self.d_old, base)
        self.f, self.tf = self.commit_on(self.d0, {"feature.txt": b"f\n"})
        self.n = 0

    def git(self, *args, input=None, cwd=None, env=None):
        p = subprocess.run(["git", *args], cwd=cwd or self.repo, env=env or self.env, input=input, capture_output=True)
        assert p.returncode == 0, (args, p.stderr)
        return p.stdout.decode().strip()

    def commit_on(self, parent, files, msg="c"):
        """(commit, tree): a commit with PARENT's tree changed by FILES (a path to its bytes, None removes the path), made with a scratch index."""
        env = dict(self.env, GIT_INDEX_FILE=os.path.join(self.tmp, "index"))
        if os.path.exists(env["GIT_INDEX_FILE"]):
            os.remove(env["GIT_INDEX_FILE"])
        if parent:
            self.git("read-tree", parent, env=env)
        for path, content in files.items():
            if content is None:
                self.git("update-index", "--force-remove", path, env=env)
            else:
                blob = self.git("hash-object", "-w", "--stdin", input=content)
                self.git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, path), env=env)
        tree = self.git("write-tree", env=env)
        return self.git("commit-tree", tree, *(["-p", parent] if parent else []), "-m", msg), tree

    # ---- the line and the message
    def line(self, **kw):
        f = dict(v="1", tree=self.tf, head=self.f, result="pass", at=AT, seconds="512", qargi="0.3.13", run="command", suite=SUITE_J3, env=ENV_ABC)
        f.update(kw)
        return ("[qargi-proof] v%(v)s tree %(tree)s head %(head)s result %(result)s at %(at)s seconds %(seconds)s qargi %(qargi)s run %(run)s "
                "suite %(suite)s env %(env)s" % f)

    def message(self, line=None, subject=SUBJECT, closing=CLOSING):
        return "%s\n\n%s\n\n%s\n" % (subject, line if line is not None else self.line(), closing)

    def raw(self, message, parents=None, tree=None, extra=b""):
        parents = [self.d0, self.f] if parents is None else parents
        head = b"tree " + (tree or self.tf).encode() + b"\n" + b"".join(b"parent " + p.encode() + b"\n" for p in parents)
        head += b"author " + AUTHOR + b"\ncommitter " + AUTHOR + b"\n" + extra
        return head + b"\n" + (message.encode() if isinstance(message, str) else message)

    def merge(self, message, raw=None, **kw):
        """A merge commit made from the message (or from the bytes RAW of a whole object), put on develop (the checkout's HEAD)."""
        sha_ = self.git("hash-object", *(["--literally"] if raw is not None else []), "-t", "commit", "-w", "--stdin", input=raw if raw is not None else self.raw(message, **kw))
        self.git("symbolic-ref", "HEAD", "refs/heads/develop")
        self.git("update-ref", "refs/heads/develop", sha_)
        return sha_

    # ---- the run
    def run(self, head, event=None, env=None, before=None):
        self.n += 1
        d = os.path.join(self.tmp, "run%d" % self.n)
        os.mkdir(d)
        doc = {"before": before or self.d0, "after": head, "created": False, "forced": False, "ref": "refs/heads/develop", "note": INJECT}
        for k, v in (event or {}).items():
            if v is MISSING:
                doc.pop(k, None)
            else:
                doc[k] = v
        with open(os.path.join(d, "event.json"), "w") as f:
            json.dump(doc, f)
        e = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
             "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/develop", "GITHUB_SHA": head,
             "GITHUB_EVENT_PATH": os.path.join(d, "event.json"), "GITHUB_OUTPUT": os.path.join(d, "out"),
             "GITHUB_STEP_SUMMARY": os.path.join(d, "summary"), "PROOF_NOW": NOW}
        e.update(env or {})
        e = {k: v for k, v in e.items() if v is not MISSING}
        p = subprocess.run(["python3", "-I", SCRIPT], cwd=self.repo, env=e, capture_output=True, text=True)
        return p, slurp(os.path.join(d, "out")), slurp(os.path.join(d, "summary"))

    def close(self):
        shutil.rmtree(self.tmp, True)


class Base(unittest.TestCase):
    world = None

    @classmethod
    def setUpClass(cls):
        cls.w = World()
        cls.addClassCleanup(cls.w.close)

    def verdict(self, res, code, tree=None, subtest=""):
        """All three outputs, each key once, exactly; and none of the text a case carries reaches an output, the summary or a stream."""
        p, out, summary = res
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        if code == "ok":
            self.assertEqual(out, "proof_tree=%s\nproof_reason=ok\nproof=true\n" % tree, "%s: %s%s" % (subtest, p.stdout, p.stderr))
        else:
            self.assertEqual(out, "proof_tree=none\nproof_reason=%s\nproof=false\n" % code, "%s: %s%s" % (subtest, p.stdout, p.stderr))
        for where, text in (("stdout", p.stdout), ("stderr", p.stderr), ("outputs", out), ("summary", summary)):
            for needle in NEEDLES:
                self.assertNotIn(needle, text, "%s: %s holds %s" % (subtest, where, needle))
        self.assertEqual(p.stderr, "")

    def refuse(self, code, message, **kw):
        run_kw = {k: kw.pop(k) for k in ("event", "env", "before") if k in kw}
        head = self.w.merge(message, **kw)
        self.verdict(self.w.run(head, **run_kw), code, subtest=code)

    def accepted(self, w=None, **kw):
        w = w or self.w
        run_kw = {k: kw.pop(k) for k in ("event", "env", "before") if k in kw}
        message = kw.pop("message", None)
        head = w.merge(w.message() if message is None else message, **kw)
        self.verdict(w.run(head, **run_kw), "ok", tree=w.git("rev-parse", head + "^{tree}"), subtest="accepted")


class Accept(Base):
    def test_a_merge_made_by_git_with_the_five_lines_is_accepted(self):
        w = World()
        self.addCleanup(w.close)
        w.git("symbolic-ref", "HEAD", "refs/heads/develop")
        w.git("update-ref", "refs/heads/develop", w.d0)
        w.git("reset", "-q", "--hard")
        w.git("update-ref", "refs/heads/feature/some-work", w.f)
        msg = os.path.join(w.tmp, "msg")
        with open(msg, "w") as f:
            f.write(w.message())
        w.git("-c", "merge.log=true", "merge", "-q", "--no-ff", "--no-log", "--cleanup=verbatim", "-F", msg, "feature/some-work")
        head = w.git("rev-parse", "HEAD")
        self.assertEqual(w.git("rev-parse", "HEAD^2"), w.f)
        self.verdict(w.run(head), "ok", tree=w.tf)

    def test_the_accepted_case_is_the_line_of_the_shipped_list_and_the_project_command(self):
        self.assertIn(b"bash tests/run.sh -j 3\n", SHIPPED)
        self.assertIn(b"bash tests/run.sh\n", SHIPPED)
        self.accepted()

    def test_the_whole_suite_command_without_j_is_on_the_list_too(self):
        w = self.w
        self.accepted(message=w.message(w.line(suite=sha("bash tests/run.sh"))))

    def test_a_commit_with_a_gpgsig_header_parses(self):
        extra = b"gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQEzBAABCAAdFiEE\n -----END PGP SIGNATURE-----\n"
        self.accepted(extra=extra)

    def test_a_commit_object_of_exactly_65536_bytes_is_read(self):
        w = self.w
        msg = w.message()
        base = len(w.raw(msg, extra=b"x-pad \n"))
        self.accepted(extra=b"x-pad " + b"a" * (65536 - base) + b"\n")

    def test_a_line_of_exactly_400_bytes_is_accepted(self):
        w = self.w
        base = len(w.line())
        pad = 400 - base
        a = min(pad, 73)
        line = w.line(qargi="0.3.13-" + "x" * a, seconds="5" * (3 + pad - a - 1))
        self.assertEqual(len(line), 400)
        self.accepted(message=w.message(line))

    def test_the_age_limit_is_seven_days_and_the_clock_may_be_ten_minutes_behind(self):
        w = self.w
        for at, code in (("20261122T120000Z", "ok"), ("20261122T115959Z", "stale"), ("20261129T121000Z", "ok"), ("20261129T121001Z", "future")):
            with self.subTest(at=at):
                head = w.merge(w.message(w.line(at=at)))
                self.verdict(w.run(head), code, tree=w.tf, subtest=at)

    def test_the_age_limit_is_set_by_the_environment(self):
        w = self.w
        head = w.merge(w.message(w.line(at="20261127T120000Z")))
        self.verdict(w.run(head, env={"PROOF_MAX_AGE_DAYS": "1"}), "stale", subtest="1 day")
        self.verdict(w.run(head, env={"PROOF_MAX_AGE_DAYS": "2"}), "ok", tree=w.tf, subtest="2 days")
        self.verdict(w.run(head, env={"PROOF_MAX_AGE_DAYS": "many"}), "error", subtest="not a number")

    def test_a_sha256_repository_is_accepted_with_64_hex_fields(self):
        try:
            w = World(fmt="sha256")
        except AssertionError:
            self.skipTest("this git has no sha256 repositories")
        self.addCleanup(w.close)
        self.assertEqual(len(w.tf), 64)
        self.accepted(w=w)
        head = w.merge(w.message(w.line(tree=w.tf[:40])))
        self.verdict(w.run(head), "line-format", subtest="a sha1-long tree in a sha256 repository")

    def test_a_list_with_an_addition_from_an_earlier_push_is_accepted_for_the_added_command(self):
        w = World(policy=SHIPPED + b"make test\n")
        self.addCleanup(w.close)
        self.accepted(w=w, message=w.message(w.line(suite=sha("make test"))))
        head = w.merge(w.message(w.line(suite=sha("make other"))))
        self.verdict(w.run(head), "suite-unknown", subtest="not added")


class Refusals(Base):
    def test_event(self):
        w = self.w
        head = w.merge(w.message())
        for env in ({"GITHUB_EVENT_NAME": "pull_request"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"}, {"GITHUB_REF": "refs/heads/master"},
                    {"GITHUB_REF": "refs/heads/develop2"}, {"GITHUB_REF": "refs/tags/develop"}):
            with self.subTest(env=env):
                self.verdict(w.run(head, env=env), "event", subtest=str(env))

    def test_flags(self):
        w = self.w
        head = w.merge(w.message())
        for event in ({"created": True}, {"forced": True}, {"created": MISSING}, {"forced": MISSING}, {"created": "false"}, {"forced": "false"},
                      {"created": 0}, {"forced": None}):
            with self.subTest(event=event):
                self.verdict(w.run(head, event=event), "flags", subtest=str(event))

    def test_head_moved_for_each_pair(self):
        w = self.w
        head = w.merge(w.message())
        self.verdict(w.run(head, event={"after": w.d0}), "head-moved", subtest="after")
        self.verdict(w.run(head, env={"GITHUB_SHA": w.d0}), "head-moved", subtest="GITHUB_SHA")
        self.verdict(w.run(head, event={"after": w.d0}, env={"GITHUB_SHA": w.d0}), "head-moved", subtest="HEAD")
        self.verdict(w.run(head, event={"after": MISSING}), "head-moved", subtest="no after")
        self.verdict(w.run(head, env={"GITHUB_SHA": MISSING}), "head-moved", subtest="no GITHUB_SHA")

    def test_read(self):
        w = self.w
        msg = w.message()
        base = len(w.raw(msg, extra=b"x-pad \n"))
        self.refuse("read", msg, extra=b"x-pad " + b"a" * (65537 - base) + b"\n")

    def test_not_a_merge(self):
        w = self.w
        self.refuse("not-a-merge", w.message(), parents=[w.d0])
        extra, _ = w.commit_on(w.d0, {"other.txt": b"o\n"})
        self.refuse("not-a-merge", w.message(), parents=[w.d0, w.f, extra])
        self.refuse("not-a-merge", w.message(), parents=[])

    def test_the_structural_headers_are_git_own_layout_or_the_decision_is_the_error(self):
        w = self.w
        msg = w.message()
        good = w.raw(msg)
        who = AUTHOR.decode()
        tree_h, par1, par2 = b"tree " + w.tf.encode() + b"\n", b"parent " + w.d0.encode() + b"\n", b"parent " + w.f.encode() + b"\n"
        meta = b"author " + AUTHOR + b"\ncommitter " + AUTHOR + b"\n"
        self.assertIn(who.encode(), good)
        cases = {
            "a second tree header": tree_h + par1 + par2 + meta + tree_h + b"\n" + msg.encode(),
            "a parent after the committer": tree_h + par1 + par2 + meta + par2 + b"\n" + msg.encode(),
            "a third parent after the metadata": tree_h + par1 + par2 + meta + b"parent " + w.d_old.encode() + b"\n\n" + msg.encode(),
            "a continuation attached to the tree": tree_h + b" cont\n" + par1 + par2 + meta + b"\n" + msg.encode(),
            "a continuation between the parents": tree_h + par1 + b" cont\n" + par2 + meta + b"\n" + msg.encode(),
            "a continuation after the last parent": tree_h + par1 + par2 + b" cont\n" + meta + b"\n" + msg.encode(),
            "the parents not right after the tree": tree_h + meta + par1 + par2 + b"\n" + msg.encode(),
            "a parent between the metadata": tree_h + par1 + b"author " + AUTHOR + b"\n" + par2 + b"committer " + AUTHOR + b"\n\n" + msg.encode(),
            "a gap between the parents": tree_h + par1 + b"encoding UTF-8\n" + par2 + meta + b"\n" + msg.encode(),
        }
        for name, raw in cases.items():
            with self.subTest(name):
                head = w.merge(None, raw=raw)
                self.verdict(w.run(head), "error", subtest=name)
        ok_raw = tree_h + par1 + par2 + meta + b"gpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----\nencoding UTF-8\n\n" + msg.encode()
        head = w.merge(None, raw=ok_raw)
        self.verdict(w.run(head), "ok", tree=w.tf, subtest="later metadata and a gpgsig continuation")

    def test_not_one_merge(self):
        w = self.w
        self.refuse("not-one-merge", w.message(), before="0" * w.idlen)
        self.refuse("not-one-merge", w.message(), before=w.d_old)
        self.refuse("not-one-merge", w.message(), before=w.d0[:39])
        self.refuse("not-one-merge", w.message(), event={"before": MISSING})
        self.refuse("not-one-merge", w.message(), event={"before": 7})

    def test_shape(self):
        w = self.w
        line = w.line()
        cases = {
            "crlf": w.message().replace("\n", "\r\n"),
            "the plain subject of a finish without a proof line": SUBJECT + "\n",
            "an extra line": w.message() + INJECT + "\n",
            "an empty line after": w.message() + "\n",
            "no closing line": "%s\n\n%s\n" % (SUBJECT, line),
            "no final newline": w.message()[:-1],
            "a changed closing line": w.message(closing=CLOSING + " " + INJECT),
            "two proof lines": "%s\n\n%s\n%s\n\n%s\n" % (SUBJECT, line, line, CLOSING),
            "line 2 is not empty": "%s\nx\n%s\n\n%s\n" % (SUBJECT, line, CLOSING),
            "line 4 is not empty": "%s\n\n%s\nx\n%s\n" % (SUBJECT, line, CLOSING),
            "the subject into master": w.message(subject="Merge branch 'feature/some-work' into master"),
            "a name with a period": w.message(subject="Merge branch 'feature/some.work' into develop"),
            "a name of 41 characters": w.message(subject="Merge branch 'feature/%s' into develop" % ("a" * 41)),
            "the branch develop": w.message(subject="Merge branch 'feature/develop' into develop"),
            "the branch master": w.message(subject="Merge branch 'feature/master' into develop"),
            "upper case": w.message(subject="Merge branch 'feature/Some-work' into develop"),
            "a trailing dash": w.message(subject="Merge branch 'feature/some-' into develop"),
            "another prefix": w.message(subject="Merge branch 'agent/some-work' into develop"),
            "a subject with text after": w.message(subject=SUBJECT + " " + INJECT),
            "non-ASCII": w.message(subject="Merge branch 'feature/some-work' into developé"),
            "over 8192 bytes": w.message() + ("x" * 8192 + "\n") + INJECT,
            "empty": "",
        }
        for name, msg in cases.items():
            with self.subTest(name):
                head = w.merge(msg.encode("utf-8"))
                self.verdict(w.run(head), "shape", subtest=name)
        self.assertEqual(len(w.message(subject="Merge branch 'feature/%s' into develop" % ("a" * 40)).splitlines()), 5)
        head = w.merge(w.message(subject="Merge branch 'feature/%s' into develop" % ("a" * 40)))   # 40 characters is the limit and is accepted
        self.verdict(w.run(head), "ok", tree=w.tf, subtest="a name of 40 characters")

    def test_line_format(self):
        w = self.w
        big = 401 - len(w.line())
        a = min(big, 73)
        cases = {
            "a colon": w.line(at="20261129T10:15:00Z"),
            "the text of an injection as a value": w.line(env=INJECT.replace(" ", "")),
            "a line of 401 bytes": w.line(qargi="0.3.13-" + "x" * a, seconds="5" * (3 + big - a - 1)),
            "a tree of 39 hex": w.line(tree=w.tf[:39]),
            "a head of 41 hex": w.line(head=w.f + "0"),
            "a suite of 63 hex": w.line(suite=SUITE_J3[:63]),
            "an upper-case tree": w.line(tree=w.tf.upper()),
            "a month of 13": w.line(at="20261332T000000Z"),
            "an at with a dash": w.line(at="2026-11-29T10:15:00Z"),
            "a seconds that is no integer": w.line(seconds="5x2"),
            "a negative seconds": w.line(seconds="-5"),
            "a version of two parts": w.line(qargi="0.3"),
            "an env of 15 hex": w.line(env=ENV_ABC[:15]),
            "a value of 81 characters": w.line(qargi="0.3.13." + "x" * 74),
            "the fields in another order": "[qargi-proof] v1 head %s tree %s result pass at %s seconds 512 qargi 0.3.13 run command suite %s env %s" % (
                w.f, w.tf, AT, SUITE_J3, ENV_ABC),
            "a missing field": w.line().rsplit(" env ", 1)[0],
            "two spaces": w.line().replace(" tree ", "  tree "),
            "a trailing space": w.line() + " ",
            "no marker": w.line().replace("[qargi-proof]", "[qargi-proofs]"),
            "an empty line": "",
        }
        self.assertEqual(len(cases["a line of 401 bytes"]), 401)
        for name, line in cases.items():
            with self.subTest(name):
                head = w.merge(w.message(line))
                self.verdict(w.run(head), "line-format", subtest=name)

    def test_line_version(self):
        w = self.w
        for v in ("2", "0", "10"):
            with self.subTest(v=v):
                self.refuse("line-version", w.message(w.line(v=v)))

    def test_ancestry_only(self):
        w = self.w
        other, _ = w.commit_on(None, {"README": b"x\n", POLICY: SHIPPED})   # the tree of develop, in a history of its own
        self.assertEqual(w.git("rev-parse", other + "^{tree}"), w.t0)
        self.refuse("ancestry", w.message(), parents=[other, w.f], before=other)

    def test_merge_tree_only(self):
        w = self.w
        other, tx = w.commit_on(w.f, {"more.txt": b"m\n"})
        self.assertNotEqual(tx, w.tf)
        self.refuse("merge-tree", w.message(w.line(tree=tx)), tree=tx)

    def test_tree_head_result_and_run(self):
        w = self.w
        self.refuse("tree-differs", w.message(w.line(tree=w.t0)))
        self.refuse("head-differs", w.message(w.line(head=w.d0)))
        self.refuse("not-pass", w.message(w.line(result="fail")))
        self.refuse("not-pass", w.message(w.line(result="Pass")))
        self.refuse("run-gates", w.message(w.line(run="gates", suite=sha("[]"))))
        self.refuse("run-unknown", w.message(w.line(run="other")))
        self.refuse("run-unknown", w.message(w.line(run="Command")))

    def test_the_order_of_the_conditions(self):
        w = self.w
        # two failures: the first in the order wins
        self.refuse("line-version", w.message(w.line(v="2", tree=w.t0)))
        self.refuse("tree-differs", w.message(w.line(tree=w.t0, result="fail")))
        self.refuse("not-pass", w.message(w.line(result="fail", run="gates")))
        self.refuse("run-gates", w.message(w.line(run="gates", suite=sha("not listed"))))
        self.refuse("run-unknown", w.message(w.line(run="other", suite=sha("not listed"))))
        self.refuse("suite-unknown", w.message(w.line(suite=sha("not listed"), at="20200101T000000Z")))

    def test_suite_unknown(self):
        w = self.w
        for cmd in ("bash tests/run.sh --tier fast", "bash tests/run.sh --only good", "bash tests/run.sh --plan", "bash tests/run.sh -j 3 ", " bash tests/run.sh",
                    "bash tests/run.sh -j 3\n", "# bash tests/run.sh -j 3", ""):
            with self.subTest(cmd=cmd):
                self.refuse("suite-unknown", w.message(w.line(suite=sha(cmd))))


class Policy(Base):
    def push(self, p1_files, head_files, **kw):
        """A world whose develop holds the shipped list, a feature that changes the files of HEAD, and its merge."""
        w = World()
        self.addCleanup(w.close)
        d0 = w.d0
        if p1_files:
            d0, _ = w.commit_on(w.d0, p1_files)
        f, tf = w.commit_on(d0, head_files or {"feature.txt": b"f\n"})
        w.f, w.tf, w.d0 = f, tf, d0
        head = w.merge(w.message(**kw), parents=[d0, f], tree=tf)
        return w, head

    def test_any_change_of_the_list_in_the_push_is_declined(self):
        added = SHIPPED + b"make test\n"
        for name, files in (("a line added", {POLICY: added}),
                            ("the -j 3 line removed", {POLICY: SHIPPED.replace(b"bash tests/run.sh -j 3\n", b"")}),
                            ("a line edited", {POLICY: SHIPPED.replace(b"bash tests/run.sh -j 3", b"bash tests/run.sh -j 4")}),
                            ("a comment edited", {POLICY: SHIPPED.replace(b"The commands", b"Some commands")}),
                            ("the file deleted", {POLICY: None})):
            with self.subTest(name):
                w, head = self.push({}, files)
                self.verdict(w.run(head), "policy-changed", subtest=name)

    def test_a_change_of_any_file_under_the_ci_directory_is_declined(self):
        for name, p1, files in (("the workflow edited", {".github/workflows/test.yml": b"a\n"}, {".github/workflows/test.yml": b"b\n"}),
                                ("a workflow added", {}, {".github/workflows/other.yml": b"on: push\n"}),
                                ("the workflow deleted", {".github/workflows/test.yml": b"a\n"}, {".github/workflows/test.yml": None}),
                                ("the reader edited", {".github/proof.py": b"a\n"}, {".github/proof.py": b"b\n"}),
                                ("the carry script added", {}, {".github/carry.py": b"c\n"}),
                                ("a file in a new directory", {}, {".github/a/b/c.txt": b"x\n"}),
                                ("a file that is not the list or a script", {}, {".github/CODEOWNERS": b"* @a\n"})):
            with self.subTest(name):
                w, head = self.push(p1, files)
                self.verdict(w.run(head), "ci-changed", subtest=name)

    def test_a_change_outside_the_ci_directory_and_the_same_ci_files_are_accepted(self):
        for name, p1, files in (("a file outside .github", {}, {"docs/x.md": b"x\n"}),
                                ("a file whose name starts like it", {}, {".github-other/x": b"x\n"}),
                                ("the same ci files on both sides", {".github/workflows/test.yml": b"a\n"}, {"docs/y.md": b"y\n"})):
            with self.subTest(name):
                w, head = self.push(p1, files)
                self.verdict(w.run(head), "ok", tree=w.tf, subtest=name)

    def test_the_list_changed_and_another_ci_file_changed_gives_the_policy_code_first(self):
        w, head = self.push({}, {POLICY: SHIPPED + b"make test\n", ".github/workflows/test.yml": b"b\n"})
        self.verdict(w.run(head), "policy-changed", subtest="both")

    def test_a_push_that_adds_the_list_is_declined(self):
        w = World(policy=None)
        self.addCleanup(w.close)
        f, tf = w.commit_on(w.d0, {POLICY: SHIPPED})
        w.f, w.tf = f, tf
        head = w.merge(w.message(), parents=[w.d0, f], tree=tf)
        self.verdict(w.run(head), "policy-changed", subtest="added")

    def test_no_list_in_either(self):
        w = World(policy=None)
        self.addCleanup(w.close)
        head = w.merge(w.message())
        self.verdict(w.run(head), "policy-missing", subtest="missing")

    def test_a_list_that_is_not_a_regular_file_counts_as_missing(self):
        w = World(policy=None)
        self.addCleanup(w.close)
        d0, _ = w.commit_on(w.d0, {POLICY + "/x": b"bash tests/run.sh -j 3\n"})   # a directory of that name
        f, tf = w.commit_on(d0, {"feature.txt": b"f\n"})
        w.d0, w.f, w.tf = d0, f, tf
        head = w.merge(w.message(), parents=[d0, f], tree=tf)
        self.verdict(w.run(head), "policy-missing", subtest="a directory")

    def test_the_size_of_the_list(self):
        for size, code in ((4096, "ok"), (4097, "policy-size")):
            with self.subTest(size=size):
                body = b"bash tests/run.sh -j 3\n"
                text = body + b"#" + b"x" * (size - len(body) - 2) + b"\n"
                self.assertEqual(len(text), size)
                w = World(policy=text)
                self.addCleanup(w.close)
                head = w.merge(w.message())
                self.verdict(w.run(head), code, tree=w.tf, subtest=str(size))

    def test_blank_lines_and_comments_are_skipped_and_a_line_is_one_exact_command(self):
        text = b"# a comment\n\n   \nbash tests/run.sh -j 3\n  indented command\n#bash tests/run.sh -j 5\n"
        w = World(policy=text)
        self.addCleanup(w.close)
        for cmd, code in (("bash tests/run.sh -j 3", "ok"), ("  indented command", "ok"), ("indented command", "suite-unknown"),
                          ("bash tests/run.sh -j 5", "suite-unknown"), ("# a comment", "suite-unknown")):
            with self.subTest(cmd=cmd):
                head = w.merge(w.message(w.line(suite=sha(cmd))))
                self.verdict(w.run(head), code, tree=w.tf, subtest=cmd)


class Process(Base):
    def test_an_unreadable_event_file_is_an_error(self):
        w = self.w
        head = w.merge(w.message())
        self.verdict(w.run(head, env={"GITHUB_EVENT_PATH": os.path.join(w.tmp, "no-such-file")}), "error", subtest="missing file")
        self.verdict(w.run(head, env={"GITHUB_EVENT_PATH": w.tmp}), "error", subtest="a directory")
        self.verdict(w.run(head, env={"GITHUB_EVENT_PATH": MISSING}), "error", subtest="no path")
        big = os.path.join(w.tmp, "big.json")
        with open(big, "w") as f:
            f.write('{"before": "%s", "created": false, "forced": false, "pad": "%s"}' % (w.d0, "x" * (1 << 20)))
        self.verdict(w.run(head, env={"GITHUB_EVENT_PATH": big}), "error", subtest="over 1 MiB")
        junk = os.path.join(w.tmp, "junk.json")
        with open(junk, "w") as f:
            f.write("[1, 2")
        self.verdict(w.run(head, env={"GITHUB_EVENT_PATH": junk}), "error", subtest="not JSON")
        arr = os.path.join(w.tmp, "arr.json")
        with open(arr, "w") as f:
            f.write("[]")
        self.verdict(w.run(head, env={"GITHUB_EVENT_PATH": arr}), "error", subtest="not an object")

    def test_a_commit_that_is_not_there_is_an_error(self):
        w = self.w
        head = w.merge(w.message())
        other = "ab" * 20
        w.git("update-ref", "-d", "refs/heads/develop")
        w.git("symbolic-ref", "HEAD", "refs/heads/develop")
        self.verdict(w.run(head, event={"after": other}, env={"GITHUB_SHA": other}), "error", subtest="unborn HEAD")

    def test_not_a_repository_is_an_error_and_the_exit_is_0(self):
        w = self.w
        with open(os.path.join(w.tmp, "ev.json"), "w") as f:
            json.dump({"before": w.d0, "after": w.f, "created": False, "forced": False}, f)
        p = subprocess.run(["python3", "-I", SCRIPT], cwd=w.tmp, capture_output=True, text=True, env={
            "PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "GIT_CEILING_DIRECTORIES": w.tmp, "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/develop",
            "GITHUB_SHA": w.f, "GITHUB_EVENT_PATH": os.path.join(w.tmp, "ev.json"), "GITHUB_OUTPUT": os.path.join(w.tmp, "o")})
        self.assertEqual(p.returncode, 0)
        with open(os.path.join(w.tmp, "o")) as f:
            self.assertEqual(f.read(), "proof_tree=none\nproof_reason=error\nproof=false\n")

    def test_it_exits_0_without_the_github_variables_and_with_an_output_that_cannot_be_written(self):
        w = self.w
        p = subprocess.run(["python3", "-I", SCRIPT], cwd=w.repo, capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertEqual(p.returncode, 0)
        self.assertIn("not accepted (event)", p.stdout)
        p = subprocess.run(["python3", "-I", SCRIPT], cwd=w.repo, capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": os.path.join(w.tmp, "no", "dir", "out"), "GITHUB_STEP_SUMMARY": os.path.join(w.tmp, "no", "sum")})
        self.assertEqual(p.returncode, 0)
        self.assertIn("cannot be written", p.stdout)

    def test_the_summary_holds_the_fixed_text_and_the_tree_of_the_checkout_only(self):
        w = self.w
        head = w.merge(w.message())
        p, out, summary = w.run(head)
        self.assertEqual(summary, p.stdout)
        self.assertEqual(summary, "proof: accepted: the fast tier only runs; tree %s (a claim of qargi feature finish)\n" % w.tf)
        p, out, summary = w.run(head, env={"GITHUB_REF": "refs/heads/master"})
        self.assertEqual(summary, "proof: not accepted (event): not a push to develop\n")

    def test_a_valid_version_suffix_stays_out_of_stdout_and_the_summary(self):
        w = self.w
        suffix = "release-candidate-private"
        head = w.merge(w.message(w.line(qargi="0.3.13-" + suffix)))
        res = w.run(head)
        self.verdict(res, "ok", tree=w.tf, subtest="a version suffix")
        for text in (res[0].stdout, res[0].stderr, res[1], res[2]):
            self.assertNotIn(suffix, text)
        for field in (w.f, AT, SUITE_J3, ENV_ABC, "512"):         # nor any other field of the message
            self.assertNotIn(field, res[0].stdout + res[2])

    @staticmethod
    def module():
        import importlib.util
        spec = importlib.util.spec_from_file_location("proof_under_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_git_error_text_has_a_total_byte_budget(self):
        mod = self.module()
        w = self.w
        fake = os.path.join(w.tmp, "fakegit")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\nhead -c "$FAKE_STDERR" /dev/zero | tr "\\0" x >&2\necho out\n')
        os.chmod(fake, 0o755)
        mod.GIT = fake
        try:
            for n, ok in ((0, True), (mod.MAX_STDERR - 1, True), (mod.MAX_STDERR, True), (mod.MAX_STDERR + 1, False), (4 * mod.MAX_STDERR, False)):
                with self.subTest(stderr_bytes=n):
                    os.environ["FAKE_STDERR"] = str(n)
                    if ok:
                        self.assertEqual(mod.git("anything"), (0, b"out\n"))
                    else:
                        with self.assertRaises(mod.Refuse) as ctx:
                            mod.git("anything")
                        self.assertEqual(ctx.exception.args[0], "error")
        finally:
            os.environ.pop("FAKE_STDERR", None)

    def test_git_error_text_is_read_no_further_than_its_budget_plus_one_byte(self):
        import io
        mod = self.module()
        for size, over in ((mod.MAX_STDERR, False), (mod.MAX_STDERR + 1, True), (2 * mod.MAX_STDERR, True)):
            with self.subTest(size=size):
                stream, flag, killed = io.BytesIO(b"x" * size), [], []
                child = type("C", (), {"kill": lambda self: killed.append(1)})()
                mod.drop(stream, child, flag)
                self.assertEqual(bool(flag), over)
                self.assertEqual(bool(killed), over)
                self.assertEqual(stream.tell(), min(size, mod.MAX_STDERR + 1))

    def test_the_budget_holds_at_the_pipe(self):
        import threading
        mod = self.module()
        size = mod.MAX_STDERR + 4096 * 2
        r, wfd = os.pipe()

        def writer():
            with os.fdopen(wfd, "wb") as f:
                f.write(b"x" * size)
        t = threading.Thread(target=writer)
        t.start()
        over, killed = [], []
        child = type("C", (), {"kill": lambda self: killed.append(1)})()
        with os.fdopen(r, "rb", buffering=0) as raw:
            mod.drop(raw, child, over)
            self.assertTrue(over and killed)
            rest = 0
            while True:
                chunk = raw.read(65536)
                if not chunk:
                    break
                rest += len(chunk)
        t.join()
        self.assertEqual(size - rest, mod.MAX_STDERR + 1)          # not a byte more was taken from the pipe

    def test_without_an_output_file_the_decision_is_unavailable_to_the_workflow(self):
        w = self.w
        head = w.merge(w.message())
        p, out, summary = w.run(head, env={"GITHUB_OUTPUT": MISSING})
        self.assertEqual(p.returncode, 0)
        self.assertIn("proof: the decision was unavailable to the workflow", p.stdout)
        self.assertNotIn("the fast tier only runs", p.stdout + summary)
        self.assertNotIn("the shards run", p.stdout + summary)         # it predicts no tier: another source may still select the fast tier

    def test_an_interrupted_write_never_leaves_proof_true_without_the_tree_and_the_reason(self):
        mod = self.module()
        for fail_at in range(4):
            with self.subTest(fail_at=fail_at):
                written = []

                def fake_append(path, text, written=written, fail_at=fail_at):
                    if len(written) == fail_at:
                        return False
                    written.append(text)
                    return True
                mod.append = fake_append
                self.assertEqual(mod.publish("out", "ab" * 20, "ok"), fail_at >= 3)
                self.assertEqual(written[:2], ["proof_tree=%s\n" % ("ab" * 20), "proof_reason=ok\n"][:len(written)])
                self.assertEqual("proof=true\n" in written, fail_at >= 3)
        written = []
        mod.append = lambda path, text: written.append(text) or True
        mod.publish("out", "none", "stale")
        self.assertEqual(written, ["proof_tree=none\n", "proof_reason=stale\n", "proof=false\n"])

    def test_a_write_that_fails_at_the_close_stops_the_decision(self):
        w = self.w
        head = w.merge(w.message())
        p, out, summary = w.run(head, env={"GITHUB_OUTPUT": "/dev/full"})        # opens, and every write fails
        self.assertEqual(p.returncode, 0)
        self.assertIn("cannot be written", p.stdout)
        self.assertNotIn("proof=true", p.stdout + out)
        self.assertIn("the decision was unavailable to the workflow", p.stdout)
        self.assertNotIn("the fast tier only runs", p.stdout + summary)
        self.assertIn("the decision was unavailable to the workflow", summary)

    def test_the_script_is_standard_library_only_runs_no_shell_and_makes_no_request(self):
        with open(SCRIPT) as f:
            src = f.read()
        imports = {l.split()[1].split(".")[0] for l in src.splitlines() if l.startswith(("import ", "from "))}
        self.assertEqual(sorted(imports - {"hashlib", "json", "os", "re", "subprocess", "sys", "threading", "datetime"}), [])
        self.assertNotIn("shell=True", src)
        self.assertNotIn("urllib", src)
        self.assertNotIn("GITHUB_TOKEN", src)


class Vectors(unittest.TestCase):
    """The digests the writer (lib/gitflow.sh proof_line) and this reader agree on, as literals."""

    def test_the_suite_digests(self):
        self.assertEqual(sha("bash tests/run.sh"), "2f55041e4c72f2ba8d075d6f7bfbbde9736fca7ad1944c77183b950f4c0990d9")
        self.assertEqual(sha("bash tests/run.sh -j 3"), "85a517b0c1dc0e317f145d6dc1860f4db80e94f6e0c877348fbb4c59c23f0b65")

    def test_the_env_digest(self):
        self.assertEqual(sha("abc")[:16], "ba7816bf8f01cfea")

    def test_the_shipped_list_holds_the_two_commands_and_nothing_else(self):
        lines = [l for l in SHIPPED.decode().splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(lines, ["bash tests/run.sh -j 3", "bash tests/run.sh"])
        self.assertLessEqual(len(SHIPPED), 4096)
        self.assertRegex(SHIPPED.decode(), r"^# ")


if __name__ == "__main__":
    unittest.main()
