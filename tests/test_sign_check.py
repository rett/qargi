#!/usr/bin/env python3
"""bin/qargi-sign-check: the owner's checker of a signature request, run as the owner runs it on the signing machine, against scratch bare
remotes made by the real git. Each case writes a request directory (the payload and PAYLOAD.request in the format qargi-sign-request/1)
and runs the checker as a separate process.

  tag            pass when the merge commit's tree is the release head's and when it is a clean merge that differs (the paths are
                 listed); fail for a commit with a hand-made tree, swapped or other parents, a third parent, a merge that conflicts (a
                 hand-resolved commit), a payload that names another commit than the request, a payload or request that does not
                 match its sha256, remote master or release head elsewhere, bad base64, extra, missing or reordered request lines, a
                 request with CR line ends, an expired request or one that lives over 72 hours, a remote of another object format, a
                 release branch other than RELEASE-KIND/VERSION, or other than the owner's --branch NAME (the report names the branch), a
                 tagger time over 72 hours old or ahead of the clock, a request created ahead of the clock;
                 not checkable (exit 3) with no remote release branch or master, or a remote that cannot be cloned; sha256 repositories;
                 a request directory that holds anything but the payload, its request and a .sig fails; every git runs in the checker's
                 own temporary directory (a git first on PATH records where), relative paths of the caller still work; a commit
                 message over 20 lines is shown to line 20 and then `... N more lines`
  files          the release file list against the remote's release tag: pass, the tag's signature verified with a signers file
                 (--signers) or refused with another one, NOT VERIFIED and a warning without one, the principal given by --principal or
                 the one the signers file lists (never the request's; more than one is a usage error), `sign` needing --signers, the list compared with a checksum list made elsewhere (--compare: same, only
                 here, differs fails), tag elsewhere fails, tag missing is not checkable, a header that is not the request's, an unsorted
                 list or a count that is not the request's fail, and so does a list whose created time is not the request's
  inspect        every fixed vector of tests/fixtures/owner-sig/vectors.json shows its key's fingerprint (as lib/owner_sig.py reads it),
                 namespace, application and its flags (touch, PIN) or none for a software key; CR line ends and blank lines around are
                 read; two armours or text that is no signature fail
  sign           the checker signs a private copy of the checked payload with a stand-in software key after `yes` and writes
                 PAYLOAD.sig, which lib/owner_sig.py accept() takes in on the host and `git mktag` accepts as payload + armour; any other
                 answer signs nothing; a .pub key file is a usage error; a request that fails is never offered for signing
  lint           the checker imports only the standard library, never qargi, and stays under its line limit; the project name, a listed
                 name and the tagger line are read by the same pattern here and in lib/release_sign.py, which writes the request
Offline; needs the real git (2.38 or newer) and ssh-keygen. No agent, no ~/.ssh and no device. Run: python3 tests/test_sign_check.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import ast, base64, datetime, hashlib, json, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKER = os.path.join(ROOT, "bin", "qargi-sign-check")
sys.path.insert(0, os.path.join(ROOT, "lib"))
import owner_sig as O  # noqa: E402
import owner_sig_harness as H  # noqa: E402

LINE_LIMIT = 350
with open(os.path.join(HERE, "fixtures", "owner-sig", "vectors.json")) as _f:
    VEC = json.load(_f)
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="Release Tester", GIT_AUTHOR_EMAIL="rt@example.invalid", GIT_COMMITTER_NAME="Release Tester",
               GIT_COMMITTER_EMAIL="rt@example.invalid")
VERSION, BRANCH, PROJECT, PRINCIPAL = "1.0", "release/1.0", "proj", "qargi-owner"
TAGGER = "Release Tester <rt@example.invalid> %d +0000"


def g(repo, *args, input=None, check=True):
    p = subprocess.run(["git", "-C", repo] + list(args), env=GIT_ENV, input=input, capture_output=True, check=False)
    if check and p.returncode:
        raise AssertionError("git %s: %s" % (" ".join(args), p.stderr.decode()))
    return p.stdout.decode().strip() if input is None or isinstance(input, bytes) else p.stdout


def write(path, text, mode="w"):
    with open(path, mode) as f:
        f.write(text)


def checker(*args, input="", cwd=None, env=None):
    p = subprocess.run([sys.executable, "-I", CHECKER] + list(args), input=input, capture_output=True, text=True, cwd=cwd, env=env)
    return p.returncode, p.stdout + p.stderr


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Project:
    """A work repository and its bare remote: master and develop at the first commit, release/1.0 one commit further, pushed; then the
    release merge into master (nm) and into develop (ns), made locally and not pushed, as the host has them before the push.
    MASTER_MOVES: master has a commit of its own after the release branched (a clean merge that differs from the release head);
    CONFLICT: that commit changes the release's line, and the merge is resolved by hand."""

    def __init__(self, root, fmt="sha1", master_moves=False, conflict=False):
        self.root, self.fmt = root, fmt
        self.work, self.remote = os.path.join(root, "work"), os.path.join(root, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", "--object-format=" + fmt, "-b", "master", self.remote], check=True, env=GIT_ENV)
        subprocess.run(["git", "init", "-q", "--object-format=" + fmt, "-b", "master", self.work], check=True, env=GIT_ENV)
        write(os.path.join(self.work, "a.txt"), "one\n")
        write(os.path.join(self.work, "b.txt"), "two\n")
        g(self.work, "add", ".")
        g(self.work, "commit", "-q", "-m", "first")
        g(self.work, "branch", "develop")
        g(self.work, "checkout", "-q", "-b", BRANCH)
        write(os.path.join(self.work, "a.txt"), "one, released\n")
        g(self.work, "commit", "-q", "-am", "the release")
        g(self.work, "checkout", "-q", "master")
        if master_moves or conflict:
            write(os.path.join(self.work, "a.txt" if conflict else "b.txt"), "changed on master\n")
            g(self.work, "commit", "-q", "-am", "a fix on master")
        g(self.work, "push", "-q", self.remote, "master", "develop", BRANCH)
        self.m0, self.h, self.s0 = (g(self.work, "rev-parse", b) for b in ("master", BRANCH, "develop"))
        if conflict:
            g(self.work, "merge", "--no-ff", "-m", "Merge branch '%s'" % BRANCH, BRANCH, check=False)
            write(os.path.join(self.work, "a.txt"), "resolved by hand\n")
            g(self.work, "commit", "-q", "-am", "Merge branch '%s'" % BRANCH)
        else:
            g(self.work, "merge", "-q", "--no-ff", "-m", "Merge branch '%s'" % BRANCH, BRANCH)
        self.nm = g(self.work, "rev-parse", "HEAD")
        g(self.work, "checkout", "-q", "develop")
        g(self.work, "merge", "-q", "--no-ff", "-m", "Merge branch '%s' into develop" % BRANCH, BRANCH, check=False)
        self.ns = g(self.work, "rev-parse", "HEAD")
        g(self.work, "checkout", "-q", "master")

    def raw(self, oid):
        return subprocess.run(["git", "-C", self.work, "cat-file", "commit", oid], capture_output=True, check=True).stdout

    def commit_tree(self, tree, *parents):
        args = ["commit-tree", tree, "-m", "Merge branch '%s'" % BRANCH]
        for p in parents:
            args += ["-p", p]
        return g(self.work, *args)

    def payload(self, target, when=None):
        when = int(when if when is not None else datetime.datetime.now(datetime.timezone.utc).timestamp())
        return ("object %s\ntype commit\ntag %s\ntagger %s\n\n%s\n" % (target, VERSION, TAGGER % when, VERSION)).encode()

    def tag_fields(self, target=None, payload=None):
        target = target or self.nm
        payload = payload if payload is not None else self.payload(target)
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(minutes=1)
        return payload, [
            ("kind", "release-tag"), ("project", PROJECT), ("release-kind", "release"), ("version", VERSION), ("namespace", "git"),
            ("principal", PRINCIPAL), ("application", "ssh:qargi-owner"), ("requires", "touch+pin"),
            ("payload-file", "%s-%s.tag" % (PROJECT, VERSION)), ("payload-sha256", hashlib.sha256(payload).hexdigest()),
            ("object-format", self.fmt), ("target", target), ("target-commit", base64.b64encode(self.raw(target)).decode()),
            ("master-before", self.m0), ("release-branch", BRANCH), ("release-head", self.h), ("second-branch", "develop"),
            ("second-before", self.s0), ("second-merge", self.ns), ("push-to", "none"), ("created", stamp(now)),
            ("expires", stamp(now + datetime.timedelta(hours=72)))]


def put(directory, payload, fields, edit=None):
    """Write the request directory: the payload under its payload-file name and the request beside it; EDIT(lines) may change the
    request's lines (the first line among them) before they are written."""
    os.makedirs(directory, exist_ok=True)
    name = dict(fields)["payload-file"]
    write(os.path.join(directory, name), payload, "wb")
    lines = ["qargi-sign-request/1"] + ["%s %s" % kv for kv in fields]
    if edit:
        lines = edit(lines)
    write(os.path.join(directory, name + ".request"), ("\n".join(lines) + "\n").encode(), "wb")
    return directory


def setf(fields, **kv):
    kv = {k.replace("_", "-"): v for k, v in kv.items()}
    return [(k, kv.get(k, v)) for k, v in fields]


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        self.n = 0

    def dir(self):
        self.n += 1
        return os.path.join(self.t, "req%d" % self.n)

    def check(self, d, remote, *more):
        return checker("check", d, "--remote", remote, *more)

    def expect(self, result, code, *needles):
        rc, out = result
        self.assertEqual(rc, code, out)
        for n in needles:
            self.assertIn(n, out)
        if code == 1:
            self.assertIn("do not sign", out)
            self.assertNotIn("PASS", out)
        return out


class Tag(Base):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        cls.same = Project(os.path.join(cls.root, "same"))
        cls.moved = Project(os.path.join(cls.root, "moved"), master_moves=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, True)

    def test_pass_with_the_tree_of_the_release_head(self):
        p = self.same
        payload, fields = p.tag_fields()
        out = self.expect(self.check(put(self.dir(), payload, fields), p.remote), 0,
                          "content    identical to the release head", "PASS: payload sha256 " + hashlib.sha256(payload).hexdigest(),
                          "ssh-keygen -Y sign -f STUB -n git proj-1.0.tag", "Not established by this check", "not covered by your signature",
                          "1 commits on release/1.0", "committer  Release Tester", "note       the request names push-to none")
        self.assertNotIn("FAIL", out)

    def test_pass_with_a_clean_merge_that_differs_from_the_release_head(self):
        p = self.moved
        payload, fields = p.tag_fields()
        out = self.expect(self.check(put(self.dir(), payload, fields), p.remote), 0,
                          "it differs from the release head in 1 paths:\n             M b.txt\n", "PASS",
                          "1 commits on release/1.0 since master %s; what they change:\n              a.txt | 2 +-\n" % p.m0)
        self.assertNotIn("b.txt |", out)                     # the release's own change, from the merge base: not master's fix

    def test_the_release_branch_is_tied_to_the_version(self):
        p = self.same
        payload, fields = p.tag_fields()
        out = self.expect(self.check(put(self.dir(), payload, fields), p.remote), 0, "PASS")
        self.assertIn("content    identical to the release head of release/1.0 (the tree the pull request's checks ran on)", out)
        for kv, want in (({"release_branch": "release/1.1"}, "release/1.0"), ({"release_branch": "develop"}, "release/1.0"),
                         ({"release_kind": "hotfix"}, "hotfix/1.0")):
            d = put(self.dir(), payload, setf(fields, **kv))
            out = self.expect(self.check(d, p.remote), 1, "the request names the release branch %s, not %s, the branch of"
                              % (dict(setf(fields, **kv))["release-branch"], want), "give it with --branch NAME")
            self.assertNotIn("pull request's checks", out)

    def test_another_branch_pattern_only_by_the_owners_branch_option(self):
        p = Project(os.path.join(self.t, "pattern"))
        g(p.work, "push", "-q", p.remote, "%s:refs/heads/rel-1.0" % p.h)
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, setf(fields, release_branch="rel-1.0"))
        self.expect(self.check(d, p.remote), 1, "the request names the release branch rel-1.0, not release/1.0", "--branch NAME")
        out = self.expect(self.check(d, p.remote, "--branch", "rel-1.0"), 0, "PASS", "1 commits on rel-1.0 since master")
        self.assertIn("identical to the release head of rel-1.0 (the tree the pull request's checks ran on)", out)
        self.expect(self.check(d, p.remote, "--branch", "release/1.0"), 1, "the request names the release branch rel-1.0, not release/1.0 (--branch)")
        d = put(self.dir(), payload, fields)
        self.expect(self.check(d, p.remote, "--branch", "rel-1.0"), 1, "the request names the release branch release/1.0, not rel-1.0 (--branch)")

    def test_a_long_message_ends_with_how_many_lines_are_not_shown(self):
        p = self.same
        tree = g(p.work, "rev-parse", p.nm + "^{tree}")
        for count, tail in ((25, "           ... 5 more lines\n"), (20, None)):
            text = "".join("line %d of the message\n" % n for n in range(1, count + 1))
            oid = g(p.work, "commit-tree", tree, "-p", p.m0, "-p", p.h, input=text.encode())
            payload, fields = p.tag_fields(target=oid)
            out = self.expect(self.check(put(self.dir(), payload, fields), p.remote), 0, "PASS", "message    line 1 of the message\n",
                              "           line 20 of the message\n")
            self.assertNotIn("line 21 of the message", out)
            if tail:
                self.assertIn("           line 20 of the message\n" + tail, out)
            else:
                self.assertNotIn("more lines", out)

    def test_push_to_equal_to_the_remote_has_no_note(self):
        payload, fields = self.same.tag_fields()
        out = self.expect(self.check(put(self.dir(), payload, setf(fields, push_to=self.same.remote)), self.same.remote), 0, "PASS")
        self.assertNotIn("names push-to", out)

    def test_a_hand_made_tree_fails(self):
        p = self.moved
        g(p.work, "checkout", "-q", "--detach", p.nm)
        write(os.path.join(p.work, "extra.txt"), "slipped in\n")
        g(p.work, "add", "extra.txt")
        g(p.work, "commit", "-q", "--amend", "--no-edit")
        forged = g(p.work, "rev-parse", "HEAD")
        g(p.work, "checkout", "-q", "master")
        self.assertEqual(g(p.work, "rev-parse", forged + "^1", forged + "^2").split(), [p.m0, p.h])
        payload, fields = p.tag_fields(target=forged)
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "is not the mechanical merge")

    def test_swapped_or_other_parents_fail(self):
        p = self.moved
        tree = g(p.work, "rev-parse", p.nm + "^{tree}")
        for parents in ((p.h, p.m0), (p.m0, p.s0), (p.s0, p.h)):
            payload, fields = p.tag_fields(target=p.commit_tree(tree, *parents))
            self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the commit's parents are")

    def test_a_third_parent_or_one_parent_fails(self):
        p = self.moved
        tree = g(p.work, "rev-parse", p.nm + "^{tree}")
        payload, fields = p.tag_fields(target=p.commit_tree(tree, p.m0, p.h, p.s0))
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the commit has 3 parents")
        payload, fields = p.tag_fields(target=p.commit_tree(tree, p.m0))
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the commit has 1 parents")

    def test_a_signed_merge_commit_fails_on_its_header(self):
        p = self.same
        raw = p.raw(p.nm)
        head, _, msg = raw.partition(b"\n\n")
        forged = head + b"\ngpgsig -----BEGIN SSH SIGNATURE-----\n -----END SSH SIGNATURE-----\n\n" + msg
        oid = g(p.work, "hash-object", "-t", "commit", "-w", "--literally", "--stdin", input=forged)
        payload, fields = p.tag_fields(target=oid)
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the commit's header is not tree, parent, parent")

    def test_a_merge_resolved_by_hand_fails(self):
        p = Project(os.path.join(self.t, "conflict"), conflict=True)
        payload, fields = p.tag_fields()
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "do not merge cleanly", "resolve the conflict")

    def test_a_payload_that_names_another_commit_fails(self):
        p = self.same
        payload, fields = p.tag_fields(payload=p.payload(p.h))
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the payload names the commit %s" % p.h)

    def test_a_payload_that_is_not_the_tag_of_the_request_fails(self):
        p = self.same
        good = p.payload(p.nm)
        for bad in (good.replace(b"tag 1.0", b"tag 1.1"), good[:-4] + b"1.1\n", good + b"more\n", good.replace(b"\n\n", b"\nx y\n\n"),
                    good.replace(b"tagger Release Tester <rt@example.invalid>", b"tagger nobody")):
            payload, fields = p.tag_fields(payload=bad)
            self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the payload is not the tag object of the request")

    def test_a_payload_or_its_sha256_altered_fails(self):
        p = self.same
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, setf(fields, payload_sha256="0" * 64))
        self.expect(self.check(d, p.remote), 1, "not the request's payload-sha256")

    def test_the_remote_master_or_release_head_elsewhere_fails(self):
        for which in ("master", BRANCH):
            p = Project(os.path.join(self.t, "elsewhere-" + which.replace("/", "-")))
            payload, fields = p.tag_fields()
            d = put(self.dir(), payload, fields)
            self.expect(self.check(d, p.remote), 0, "PASS")
            g(p.work, "checkout", "-q", "-b", "later", p.h if which == BRANCH else p.m0)
            write(os.path.join(p.work, "c.txt"), "later\n")
            g(p.work, "add", "c.txt")
            g(p.work, "commit", "-q", "-m", "later")
            g(p.work, "push", "-q", p.remote, "later:refs/heads/" + which)
            self.expect(self.check(d, p.remote), 1, "refs/heads/%s on the remote is" % which)

    def test_bad_base64_fails(self):
        p = self.same
        payload, fields = p.tag_fields()
        good = dict(fields)["target-commit"]
        self.assertTrue(good)
        for bad, why in (("abc", "target-commit is not base64"), ("QR==", "target-commit is not base64 in its canonical spelling"),
                         ("a!b=", "request line 14 is not `target-commit VALUE`")):
            self.expect(self.check(put(self.dir(), payload, setf(fields, target_commit=bad)), p.remote), 1, why)

    def test_the_commit_bytes_must_hash_to_the_target(self):
        p = self.same
        payload, fields = p.tag_fields()
        other = base64.b64encode(p.raw(p.h)).decode()
        self.expect(self.check(put(self.dir(), payload, setf(fields, target_commit=other)), p.remote), 1,
                    "target-commit is not the commit %s" % p.nm)

    def test_extra_missing_or_reordered_request_lines_fail(self):
        p = self.same
        payload, fields = p.tag_fields()
        edits = {"has 24 lines": lambda ls: ls + ["extra line"], "has 22 lines": lambda ls: ls[:-1],
                 "request line 3 is not `project VALUE`": lambda ls: ls[:2] + [ls[3], ls[2]] + ls[4:],
                 "request line 22 is not `created VALUE`": lambda ls: ls[:-2] + [ls[-1], ls[-2]],
                 "does not start with `qargi-sign-request/1`": lambda ls: ["qargi-sign-request/2"] + ls[1:],
                 "request line 7 is not `principal VALUE`": lambda ls: ls[:6] + ["principal  two spaces"] + ls[7:],
                 "the request's namespace is qargi-grant/1": lambda ls: [x if x != "namespace git" else "namespace qargi-grant/1" for x in ls]}
        for needle, edit in edits.items():
            self.expect(self.check(put(self.dir(), payload, fields, edit), p.remote), 1, needle)

    def test_a_request_with_cr_line_ends_or_not_ascii_fails(self):
        p = self.same
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, fields)
        req = os.path.join(d, "proj-1.0.tag.request")
        with open(req, "rb") as f:
            data = f.read()
        for bad in (data.replace(b"\n", b"\r\n"), data[:-1], data.replace(b"release-kind release", b"release-kind r\xc3\xa9lease")):
            write(req, bad, "wb")
            self.expect(self.check(d, p.remote), 1, "is not ASCII text with LF line ends and a final newline")

    def test_an_expired_request_or_one_over_72_hours_fails(self):
        p = self.same
        payload, fields = p.tag_fields()
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        old = setf(fields, created=stamp(now - datetime.timedelta(hours=73)), expires=stamp(now - datetime.timedelta(hours=1)))
        self.expect(self.check(put(self.dir(), payload, old), p.remote), 1, "the request expired at")
        long_ = setf(fields, expires=stamp(now + datetime.timedelta(hours=80)))
        self.expect(self.check(put(self.dir(), payload, long_), p.remote), 1, "not within 72 hours")
        bad = setf(fields, expires="2026-02-30T00:00:00Z")
        self.expect(self.check(put(self.dir(), payload, bad), p.remote), 1, "is not a date")

    def test_the_signed_tagger_time_and_the_created_time_are_recent(self):
        p = self.same
        now = datetime.datetime.now(datetime.timezone.utc)
        for hours, why in ((-73, "over 72 hours old"), (1, "ahead of this machine's clock")):
            payload, fields = p.tag_fields(payload=p.payload(p.nm, when=(now + datetime.timedelta(hours=hours)).timestamp()))
            self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the tagger time of the payload, ", why)
        payload, fields = p.tag_fields(payload=p.payload(p.nm, when=(now - datetime.timedelta(hours=71)).timestamp()))
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 0, "PASS", "(71.0 hours ago)")
        ahead = now.replace(microsecond=0) + datetime.timedelta(hours=1)
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, setf(fields, created=stamp(ahead), expires=stamp(ahead + datetime.timedelta(hours=72))))
        self.expect(self.check(d, p.remote), 1, "the request's created time %s is ahead of this machine's clock" % stamp(ahead))

    def test_the_directory_holds_one_request_named_after_a_regular_payload(self):
        p = self.same
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, fields)
        write(os.path.join(d, "other.request"), "x\n")
        self.expect(self.check(d, p.remote), 1, "holds 2 request files")
        os.unlink(os.path.join(d, "other.request"))
        real = os.path.join(self.t, "real-payload")                            # outside: the directory holds nothing but the request
        os.rename(os.path.join(d, "proj-1.0.tag"), real)
        os.symlink(real, os.path.join(d, "proj-1.0.tag"))
        self.expect(self.check(d, p.remote), 1, "the payload", "cannot be read")
        self.assertEqual(checker("check", os.path.join(d, "nothing"), "--remote", p.remote)[0], 2)
        self.assertEqual(checker("check", d)[0], 2)

    def test_the_directory_holds_the_request_alone(self):
        p = self.same
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, fields)
        write(os.path.join(d, "proj-1.0.tag.sig"), "a signature\n")
        self.expect(self.check(d, p.remote), 0, "PASS")                          # a .sig beside them is the one other file
        for extra in ("notes.txt", "chk", ".hidden", "proj-1.0.tag.sig.old"):
            path = os.path.join(d, extra)
            os.mkdir(path) if extra == "chk" else write(path, "x\n")
            self.expect(self.check(d, p.remote), 1, "the directory holds %s besides the payload, its request and a .sig" % extra)
            shutil.rmtree(path) if extra == "chk" else os.unlink(path)

    def test_every_git_runs_in_the_checkers_own_directory(self):
        p = self.same
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, fields)
        fake, log = os.path.join(self.t, "fake"), os.path.join(self.t, "cwd.log")
        os.mkdir(fake)
        for tool in ("git", "ssh-keygen"):
            write(os.path.join(fake, tool), '#!/bin/sh\necho "%s $(pwd)" >> %s\nexec %s "$@"\n' % (tool, log, shutil.which(tool)))
            os.chmod(os.path.join(fake, tool), 0o755)
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ["PATH"])
        here = os.path.dirname(d)                                               # relative paths of yours still name your files
        self.expect(checker("check", os.path.basename(d), "--remote", os.path.relpath(p.remote, here), cwd=here, env=env), 0, "PASS")
        with open(log) as f:
            seen = [x.split(" ", 1) for x in f.read().splitlines()]
        self.assertTrue(seen)
        for tool, cwd in seen:
            self.assertTrue(os.path.basename(cwd).startswith("qargi-sign-check."), (tool, cwd))
            self.assertNotEqual(os.path.realpath(cwd), os.path.realpath(here))

    def test_no_remote_branch_is_not_checkable(self):
        p = Project(os.path.join(self.t, "gone"))
        payload, fields = p.tag_fields()
        d = put(self.dir(), payload, fields)
        subprocess.run(["git", "--git-dir", p.remote, "update-ref", "-d", "refs/heads/" + BRANCH], check=True)
        self.expect(self.check(d, p.remote), 3, "not checkable: refs/heads/release/1.0 is not on the remote", "trust in the host alone")
        subprocess.run(["git", "--git-dir", p.remote, "update-ref", "-d", "refs/heads/master"], check=True)
        self.expect(self.check(d, p.remote), 3, "not checkable: refs/heads/master is not on the remote")
        self.expect(self.check(d, os.path.join(self.t, "no-such-remote.git")), 3, "not checkable: git clone failed")

    def test_sha256_object_format(self):
        p = Project(os.path.join(self.t, "sha256"), fmt="sha256", master_moves=True)
        self.assertEqual(len(p.nm), 64)
        payload, fields = p.tag_fields()
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 0, "it differs from the release head in 1 paths:", "PASS")
        tree = g(p.work, "rev-parse", p.nm + "^{tree}")
        payload, fields = p.tag_fields(target=p.commit_tree(tree, p.h, p.m0))
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the commit's parents are")
        payload, fields = self.same.tag_fields()
        self.expect(self.check(put(self.dir(), payload, fields), p.remote), 1, "the remote's object format is not sha1")
        payload, fields = p.tag_fields()
        self.expect(self.check(put(self.dir(), payload, setf(fields, object_format="sha1")), p.remote), 1, "is not a sha1 id")


class Files(Base):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        p = cls.p = Project(os.path.join(cls.root, "files"))
        keys = os.path.join(cls.root, "keys")
        os.mkdir(keys)
        cls.key, pub = H.software_key(keys, passphrase="")
        cls.other, other_pub = H.software_key(keys, passphrase="", name="other")
        payload = p.payload(p.nm)
        sig = H.plain_sign(keys, cls.key, "git", payload, name="tag-payload")
        cls.tag = g(p.work, "mktag", input=payload + O.canonical_armor(sig)).strip()
        g(p.work, "update-ref", "refs/tags/" + VERSION, cls.tag)
        g(p.work, "push", "-q", p.remote, "master", "refs/tags/" + VERSION)
        cls.signers = os.path.join(keys, "allowed")
        write(cls.signers, '%s namespaces="git" %s\n' % (PRINCIPAL, pub))
        cls.wrong = os.path.join(keys, "wrong")
        write(cls.wrong, '%s namespaces="git" %s\n' % (PRINCIPAL, other_pub))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, True)

    ENTRIES = [("a" * 64, "proj-1.0.tar.gz"), ("b" * 64, "proj-1.0.tar.gz.sha256"), ("c" * 64, "proj_notes.txt")]

    def files(self, tag=None, version=VERSION, entries=None, header=None):
        tag = tag or self.tag
        entries = self.ENTRIES if entries is None else entries
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        head = header or ["# qargi-release-files/1", "# project " + PROJECT, "# version " + version, "# tag " + tag, "# commit " + self.p.nm,
                          "# created " + stamp(now)]
        payload = ("\n".join(head + ["%s  %s" % e for e in entries]) + "\n").encode()
        return payload, [
            ("kind", "release-files"), ("project", PROJECT), ("release-kind", "release"), ("version", VERSION),
            ("namespace", "qargi-release-file/1"), ("principal", PRINCIPAL), ("application", "ssh:qargi-owner"), ("requires", "touch+pin"),
            ("payload-file", "%s-%s.SHA256SUMS" % (PROJECT, VERSION)), ("payload-sha256", hashlib.sha256(payload).hexdigest()),
            ("tag-object", tag), ("commit", self.p.nm), ("files", str(len(entries))), ("created", stamp(now)),
            ("expires", stamp(now + datetime.timedelta(hours=72)))]

    def test_pass_and_the_tag_signature(self):
        payload, fields = self.files()
        d = put(self.dir(), payload, fields)
        out = self.expect(self.check(d, self.p.remote), 0, "tag sig    NOT VERIFIED (no --signers FILE)", "PASS", "\nWARNING: NOT VERIFIED: ",
                          "file       %s  proj-1.0.tar.gz" % ("a" * 64), "flags      none (not a security key",
                          "ssh-keygen -Y sign -f STUB -n qargi-release-file/1 proj-1.0.SHA256SUMS", "the host's statement")
        self.assertIn("the tag %s on the commit %s" % (self.tag, self.p.nm), out)
        out = self.expect(self.check(d, self.p.remote, "--signers", self.signers), 0, "tag sig    verified with your signers file", "PASS")
        self.assertNotIn("NOT VERIFIED", out)
        self.expect(self.check(d, self.p.remote, "--signers", self.wrong), 1, "the tag's signature does not verify")

    def test_the_principal_is_the_owners_never_the_requests(self):
        payload, fields = self.files()
        d = put(self.dir(), payload, setf(fields, principal="someone-else"))
        self.expect(self.check(d, self.p.remote, "--signers", self.signers), 0, "verified with your signers file", "PASS")
        self.expect(self.check(d, self.p.remote, "--signers", self.signers, "--principal", PRINCIPAL), 0, "verified with your signers file")
        self.expect(self.check(d, self.p.remote, "--signers", self.signers, "--principal", "someone-else"), 1,
                    "does not verify with %s for someone-else" % self.signers)
        two = os.path.join(self.t, "two")
        with open(self.signers) as f:
            line = f.read()
        for text in (line + line.replace(PRINCIPAL, "another"), line.replace(PRINCIPAL, PRINCIPAL + ",another"), line.replace(PRINCIPAL, "qargi-*"),
                     "# only a comment\n"):
            write(two, text)
            rc, out = self.check(d, self.p.remote, "--signers", two)
            self.assertEqual(rc, 2, out)
            self.assertIn("give yours with --principal", out)
        write(two, line + line.replace(PRINCIPAL, "another"))
        self.expect(self.check(d, self.p.remote, "--signers", two, "--principal", PRINCIPAL), 0, "verified with your signers file", "PASS")
        write(two, "# the owner's line\n\n" + line)
        self.expect(self.check(d, self.p.remote, "--signers", two), 0, "verified with your signers file", "PASS")

    def test_sign_needs_the_signers_file_for_a_list(self):
        payload, fields = self.files()
        d = put(self.dir(), payload, fields)
        rc, out = checker("sign", d, "--remote", self.p.remote, "--key", "/nonexistent/key", input="no\n")
        self.assertEqual(rc, 2, out)
        self.assertIn("sign needs --signers FILE for the release files", out)
        self.assertNotIn("sign? [yes/NO]", out)
        rc, out = checker("sign", d, "--remote", self.p.remote, "--key", "/nonexistent/key", "--signers", self.signers, input="no\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("sign? [yes/NO]", out)
        self.assertIn("not signed", out)
        self.assertNotIn("NOT VERIFIED", out)

    def test_compare_with_a_list_made_elsewhere(self):
        payload, fields = self.files()
        d = put(self.dir(), payload, fields)
        theirs = os.path.join(self.t, "theirs.sha256")
        write(theirs, "%s  proj-1.0.tar.gz\n%s *proj_notes.txt\n" % ("a" * 64, "c" * 64))
        out = self.expect(self.check(d, self.p.remote, "--compare", theirs), 0, "PASS")
        self.assertIn("proj-1.0.tar.gz  same", out)
        self.assertIn("proj-1.0.tar.gz.sha256  only here", out)
        write(theirs, "%s  proj-1.0.tar.gz\n" % ("d" * 64))
        self.expect(self.check(d, self.p.remote, "--compare", theirs), 1, "proj-1.0.tar.gz  differs", "1 files differ")

    def test_the_tag_elsewhere_fails_and_missing_is_not_checkable(self):
        payload, fields = self.files(tag=self.p.h)
        self.expect(self.check(put(self.dir(), payload, fields), self.p.remote), 1, "refs/tags/1.0 on the remote is %s" % self.tag)
        p = Project(os.path.join(self.t, "untagged"))
        self.expect(self.check(put(self.dir(), *self.files()), p.remote), 3, "not checkable: refs/tags/1.0 is not on the remote")

    def test_a_list_that_is_not_the_request_fails(self):
        cases = {"header lines are not the request's": self.files(version="1.1"),
                 "not 3 names sorted by name": self.files(entries=list(reversed(self.ENTRIES))),
                 "not 2 names sorted": self.files(entries=[self.ENTRIES[0], self.ENTRIES[0]]),
                 "a line of the list is not": self.files(entries=[("A" * 64, "x")]),
                 "is not `SHA256  NAME`": self.files(entries=[("a" * 64, ".hidden")])}
        for needle, (payload, fields) in cases.items():
            self.expect(self.check(put(self.dir(), payload, fields), self.p.remote), 1, needle)
        payload, fields = self.files()
        self.expect(self.check(put(self.dir(), payload, setf(fields, files="2")), self.p.remote), 1, "not 2 names sorted")

    def test_the_lists_created_time_is_the_requests(self):
        payload, fields = self.files()
        created = dict(fields)["created"]
        other = stamp(datetime.datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ") - datetime.timedelta(hours=100))
        for header in (["# created " + other], ["# created " + created + " "], []):
            head = payload.decode().split("\n")[:5] + header
            p2, f2 = self.files(header=head)
            self.expect(self.check(put(self.dir(), p2, setf(f2, created=created, expires=dict(fields)["expires"])), self.p.remote), 1,
                        "the list's six header lines are not the request's project, version, tag, commit and created time")
        out = self.expect(self.check(put(self.dir(), payload, fields), self.p.remote), 0, "PASS")
        self.assertIn("created    %s; expires" % created, out)


class Inspect(Base):
    def test_every_vector_shows_its_key_namespace_and_flags(self):
        for v in VEC["vectors"]:
            path = os.path.join(self.t, v["name"] + ".sig")
            write(path, v["armored"])
            rc, out = checker("inspect", path)
            self.assertEqual(rc, 0, out)
            key = VEC["keys"][v["key"]]
            self.assertIn("key        %s %s" % (key["type"], O.parse_signature(v["armored"]).key.fingerprint), out)
            self.assertIn("namespace  %s\n" % v["namespace"], out)
            if v["flags"] is None:
                self.assertIn("flags      none (not a security key: no touch or PIN)", out)
                self.assertNotIn("application", out)
            else:
                f = v["flags"]
                self.assertIn("flags      0x%02x: touch %s, PIN %s\n" % (f, "yes" if f & 1 else "no", "yes" if f & 4 else "no"), out)
                self.assertIn("counter    %d\n" % v["counter"], out)
                self.assertIn("application %s\n" % key["application"], out)

    def test_line_ends_blank_lines_and_what_is_no_signature(self):
        armored = VEC["vectors"][0]["armored"]
        path = os.path.join(self.t, "s.sig")
        write(path, "\n \n" + armored.replace("\n", "\r\n") + "\n\t\n")
        self.expect(checker("inspect", path), 0, "flags      0x05: touch yes, PIN yes")
        for bad, why in ((armored + armored, "not one armoured SSH signature"), ("hello\n", "not one armoured SSH signature"),
                         (armored.replace("U1NIU0lH", "U1NIU0lI"), "not an SSHSIG blob"),
                         (armored.replace("\nU1NI", "\n*1NI"), "not base64")):
            write(path, bad)
            self.expect(checker("inspect", path), 1, why)
        self.assertEqual(checker("inspect", os.path.join(self.t, "none.sig"))[0], 1)


class Sign(Base):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        cls.p = Project(os.path.join(cls.root, "sign"))
        cls.keys = os.path.join(cls.root, "keys")
        os.mkdir(cls.keys)
        cls.key, cls.pub = H.software_key(cls.keys, passphrase="")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, True)

    def test_yes_signs_the_checked_bytes_and_the_host_accepts_them(self):
        payload, fields = self.p.tag_fields()
        d = put(self.dir(), payload, fields)
        out = self.expect(checker("sign", d, "--remote", self.p.remote, "--key", self.key, input="yes\n"), 0, "sign? [yes/NO]",
                          "signed: ", "flags      none (not a security key", "namespace  git")
        with open(os.path.join(d, "proj-1.0.tag.sig"), "rb") as f:
            sig = f.read()
        self.assertIn("ssh-keygen -Y sign -f %s -n git proj-1.0.tag" % self.key, out)
        self.assertEqual(sorted(os.listdir(d)), ["proj-1.0.tag", "proj-1.0.tag.request", "proj-1.0.tag.sig"])
        snap = H.signers(os.path.join(self.t, "signers-root"), ['owner@test.invalid namespaces="git" %s' % self.pub])
        armor, receipt = O.accept("git", payload, sig, signers=snap, principal="owner@test.invalid", environ={}, git_object=True,
                                  context=H.context())
        self.assertEqual(receipt["origin"], "request")
        self.assertEqual(len(g(self.p.work, "mktag", input=payload + armor).strip()), 40)
        self.expect(checker("sign", d, "--remote", self.p.remote, "--key", self.key, input="yes\n"), 1, "proj-1.0.tag.sig is in the request directory already")

    def test_any_other_answer_signs_nothing(self):
        payload, fields = self.p.tag_fields()
        for answer in ("", "no\n", "y\n", "YES\n"):
            d = put(self.dir(), payload, fields)
            rc, out = checker("sign", d, "--remote", self.p.remote, "--key", self.key, input=answer)
            self.assertEqual(rc, 1, out)
            self.assertIn("not signed", out)
            self.assertFalse(os.path.exists(os.path.join(d, "proj-1.0.tag.sig")))

    def test_a_pub_key_is_a_usage_error_and_a_failing_request_is_not_offered(self):
        payload, fields = self.p.tag_fields()
        d = put(self.dir(), payload, fields)
        rc, out = checker("sign", d, "--remote", self.p.remote, "--key", self.key + ".pub", input="yes\n")
        self.assertEqual(rc, 2, out)
        self.assertIn("not its .pub", out)
        d = put(self.dir(), payload, setf(fields, payload_sha256="1" * 64))
        out = self.expect(checker("sign", d, "--remote", self.p.remote, "--key", self.key, input="yes\n"), 1, "FAIL")
        self.assertNotIn("sign? [yes/NO]", out)
        self.assertFalse(os.path.exists(os.path.join(d, "proj-1.0.tag.sig")))


class Lint(unittest.TestCase):
    def test_standard_library_only_and_under_the_line_limit(self):
        with open(CHECKER) as f:
            text = f.read()
        tree = ast.parse(text)
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "a relative import")
                names.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("__import__", "exec", "eval"):
                self.fail("%s() in the checker" % node.func.id)
        self.assertTrue(names)
        self.assertEqual(sorted(n for n in names if n not in sys.stdlib_module_names), [])
        self.assertNotIn("sys.path", text)
        self.assertNotIn("importlib", text)
        lines = text.count("\n")
        self.assertLessEqual(lines, LINE_LIMIT, "the checker has %d lines; the owner reads it whole: keep it under %d" % (lines, LINE_LIMIT))
        self.assertTrue(text.startswith("#!/usr/bin/env python3\n"))
        self.assertTrue(os.access(CHECKER, os.X_OK))

    def test_the_host_writes_what_the_checker_reads(self):
        import importlib.machinery, importlib.util
        import release_sign as RS
        loader = importlib.machinery.SourceFileLoader("qargi_sign_check", CHECKER)
        c = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(c)
        self.assertEqual(c.RULES["project"] + r"\Z", RS.PROJECT_RE.pattern)
        self.assertEqual(c.NAME + r"\Z", RS.LIST_NAME_RE.pattern)
        self.assertEqual(c.PERSON.pattern.decode(), RS.TAGGER_RE.pattern)     # the tagger seconds: the same limit on both sides


if __name__ == "__main__":
    unittest.main()
