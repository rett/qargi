#!/usr/bin/env python3
"""What the conditions of a finish without the owner's words read (lib/finish_auto.py), asked of a scratch repository: the paths of a feature that are asked about (the
class table in qargi's own repository, submodules, the owner's ask_paths; renames, a change of mode and what was changed back), the patterns of ask_paths, what counts
as a run of the head, and the form of the output that lib/feature.sh takes. The verb itself is tests/test_finish_auto.sh. Run: python3 tests/test_finish_auto.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json
import os
import re
import socket
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
sys.path[:0] = [HERE, LIB]
import finish_auto as F  # noqa: E402
import gated_answers as G  # noqa: E402
import signoff as S  # noqa: E402
import test_signoff  # noqa: E402

TABLE = "lib/approvals.json"


class Base(test_signoff.Base):
    def setUp(self):
        super().setUp()
        self.conf = os.path.join(self.home, ".qargi", "config")
        os.environ.pop("QARGI_CONF")
        os.environ.pop("QARGI_STATE")
        os.makedirs(os.path.join(self.conf, "projects"))
        os.makedirs(os.path.join(self.conf, "preferences", "projects"))
        self.answers("app", self.repo, branches={"develop_deploys": False})

    def answers(self, name, path, **more):
        with open(os.path.join(self.conf, "projects", name + ".json"), "w") as f:
            json.dump(dict({"schema": 1, "project": name, "repo": {"path": path}, "test_command": "true"}, **more), f)

    def raw(self, line):
        d = os.path.join(self.home, ".qargi", "state", "history")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "app.jsonl"), "a") as f:
            f.write(line + "\n")

    def ask(self, *words):
        path = os.path.join(self.conf, "preferences", "person.json")
        with open(path, "w") as f:
            json.dump({"schema": 1, "values": {"ask_paths": {"value": list(words), "since": "2026-01-01T00:00:00Z"}}}, f)
        os.chmod(path, 0o600)

    def record(self, head, result="pass", **more):
        path = os.path.join(self.home, "record.json")
        with open(path, "w") as f:
            json.dump(dict({"sha": head, "result": result}, **more), f)
        return path

    def rows(self, branch="f", *more, develop=None, sent="", record=None, **env):
        """{id: (state, text)} of the program itself, and its two first lines."""
        head = self.git("rev-parse", "refs/heads/feature/" + branch)
        args = [sys.executable, "-I", os.path.join(LIB, "finish_auto.py"), "--project", "app", "--repo", self.repo, "--branch", "feature/" + branch, "--head", head,
                "--record", record or self.record(head), "--skips", os.path.join(self.home, "list.json"), "--develop", develop or self.git("rev-parse", "refs/heads/develop"), *more]
        r = subprocess.run(args, capture_output=True, text=True, input=sent, env=dict(os.environ, **env))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        lines = [x.split("\t") for x in r.stdout.splitlines()]
        self.assertEqual([x[0] for x in lines], ["run", "entry", *F.CHECKS, "end"], r.stdout)
        return {x[0]: tuple(x[1:]) for x in lines[2:-1]}

    def paths(self, branch="f"):
        return self.rows(branch)["paths"]


class Paths(Base):
    def test_a_plain_change_is_not_asked_about(self):
        self.feature("f", {"x": "1\n", "docs/y": "1\n", ".github/workflows/a.yml": "on: push\n"})
        self.assertEqual(self.paths(), ("ok", "none of the 3 changed path(s) is one the owner is asked about"))     # a CI definition is the sign-off's to name

    def test_a_submodule_is_asked_about_however_it_changes(self):
        self.git("checkout", "-q", "develop")
        self.commit("sub", {"lib": 7, "old": 8, ".gitmodules": "x\n"})
        for name, files in (("f", {"new": 9}), ("g", {"lib": 9}), ("h", {"old": None})):
            self.feature(name, files)
            state, text = self.paths(name)
            self.assertEqual((state, "(a submodule)" in text), ("no", True), (name, text))
        self.feature("i", {".gitmodules": "y\n"})
        self.assertEqual(self.paths("i"), ("no", "it changes .gitmodules (a submodule)"))
        self.feature("j", {"lib": None})
        self.commit("a directory in its place", {"lib/x": "1\n"})
        self.assertIn("lib (a submodule)", self.paths("j")[1])

    def test_no_setting_and_no_attribute_hides_a_submodule(self):
        self.feature("f", {"lib": 7, ".gitattributes": "* -diff\n"})
        self.git("config", "diff.ignoreSubmodules", "all")
        self.assertEqual(self.paths(), ("no", "it changes lib (a submodule)"))

    def test_the_class_table_of_qargis_own_repository(self):
        self.feature("f", {TABLE: "{}\n"})
        self.assertEqual(self.paths()[0], "ok")                      # another project may have a file of that name
        self.git("checkout", "-q", "develop")
        self.commit("the tool", {"bin/qargi": "x\n", "lib/approvals.py": "x\n", TABLE: "{}\n"})
        self.feature("g", {TABLE: '{"a": 1}\n'})
        self.assertEqual(self.paths("g"), ("no", "it changes lib/approvals.json (it decides what qargi asks)"))
        self.feature("h", {TABLE: None, "bin/qargi": None, "lib/approvals.py": None})
        self.assertEqual(self.paths("h")[0], "no")                   # the files that show whose repository it is, removed with it
        for n, path in enumerate(S.ASKS):
            self.feature("a%d" % n, {path: "y\n"})
            self.assertEqual(self.paths("a%d" % n), ("no", "it changes %s (it decides what qargi asks)" % path))
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(LIB), path)), path)
        self.assertEqual(len(S.ASKS), 8)
        self.feature("i", {"lib/feature.sh": "y\n", "bin/qargi": "y\n"})      # the brief of the sign-off names these
        self.assertEqual(self.paths("i")[0], "ok")

    def test_the_whole_feature_counts_and_what_was_changed_back_does_not(self):
        self.git("checkout", "-q", "develop")
        self.commit("files", {"ci/a": "a\nb\nc\nd\n", "ci/run": "x\n"})
        self.ask("ci")
        self.feature("f", {"ci/a": "other\n"})
        self.commit("later", {"z": "1\n"})
        self.assertEqual(self.paths(), ("no", "it changes ci/a (the owner's rule ask_paths 'ci')"))
        self.commit("back", {"ci/a": "a\nb\nc\nd\n"})
        self.assertEqual(self.paths()[0], "ok")
        self.feature("g", {"ci/a": None, "moved": "a\nb\nc\nd\n"})      # moved away: the old name counts
        self.assertEqual(self.paths("g")[0], "no")
        self.feature("h", {"z": "1\n"})
        self.git("update-index", "--chmod=+x", "ci/run")
        self.git("commit", "-q", "-m", "mode")
        self.assertEqual(self.paths("h"), ("no", "it changes ci/run (the owner's rule ask_paths 'ci')"))

    def test_a_path_with_a_line_feed_makes_no_line_of_its_own(self):
        self.ask("evil*")
        self.feature("f", {"evil\nreview\tok\tx": "1\n"})
        self.assertEqual(self.paths()[0], "no")

    def test_the_patterns(self):
        for pattern, yes, no in (("infra/", ["infra/a", "infra/a/b"], ["infra", "x/infrared"]), ("infra/**", ["infra/a", "infra/a/b"], ["other/a"]), ("*.tf", ["a.tf", "x/y/b.tf"], ["a.tfx"]),
                                 ("**/secret.yml", ["secret.yml", "a/b/secret.yml"], ["secret.yaml"]), ("./deploy/*.sh", ["deploy/a.sh"], ["x/deploy/a.sh"]), ("/Makefile", ["Makefile"], ["makefile"]),
                                 ("Makefile", ["sub/Makefile"], []), ("app/[id]/page.tsx", ["app/[id]/page.tsx", "app/i/page.tsx"], ["app/x/page.tsx"]), ("[slug].md", ["docs/[slug].md"], ["docs/x.md"]),
                                 ("app/[id]", ["app/[id]/a/b"], ["app/[ix]/a"]), ("a?c", ["abc", "x/abc"], ["ac"]), ("docs/**/x.md", ["docs/a/x.md"], ["docs/x.md"]), ("*", ["a", "a/b"], []), ("a/b", ["a/b", "a/b/c"], ["x/a/b", "a/bc"])):
            for path in yes:
                self.assertTrue(F.touches(pattern, path), (pattern, path))
            for path in [p for p in no if (pattern, p) != ("infra/", "infra")]:
                self.assertFalse(F.touches(pattern, path), (pattern, path))


class Origin(Base):
    URL = "https://github.com/example/app"

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "develop")
        self.old = self.git("rev-parse", "develop")
        self.commit("mine", {"mine": "1\n"})
        self.feature("f", {"x": "1\n"})
        self.answers("app", self.repo, repo={"path": self.repo, "url": self.URL}, branches={"develop_deploys": False})

    def origin(self, *more, to="git@github.com:example/app.git\n"):
        return self.rows("f", *more, sent=to)["origin"]

    def test_where_origins_develop_is(self):
        d = self.git("rev-parse", "develop")
        self.assertEqual(self.origin(to=""), ("ok", "nothing is sent to origin"))
        self.assertEqual(self.origin("--push", d)[0], "ok")
        self.assertRegex(self.origin("--push", self.old)[1], "develop here has 1 commit.s. that origin's develop lacks, and the push would send them too: [0-9a-f]+ mine$")
        head = self.git("rev-parse", "feature/f")
        for tip in ("absent", "no answer: gone", "", "1" * 40, head):
            if tip:
                self.assertEqual(self.origin("--push", tip)[0], "no", tip)
        self.assertEqual(self.origin("--push", head, "--landed", head)[0], "ok")            # the completion of a finish that was cut off after its push
        self.assertEqual(self.origin("--push", d, "--landed", head)[0], "no")

    def test_where_a_push_goes(self):
        d = self.git("rev-parse", "develop")
        for to, want in (("https://github.com/example/app\n", "ok"), ("ssh://git@github.com:22/example/app.git\n", "ok"), ("https://u:tok@github.com/example/app/\n", "ok"), ("", "no"),
                         ("https://github.com/example/app2\n", "no"), ("git@github-alias:example/app\n", "no"), ("https://github.com:8443/example/app\n", "no"), ("/srv/example/app\n", "no"),
                         ("git@github.com:example/app\nhttps://github.com/example/copy\n", "no")):
            self.assertEqual(self.origin("--push", d, to=to)[0], want, to)
        text = self.origin("--push", d, to="https://u:tok@github.com/example/copy\n")[1]
        self.assertNotIn("tok", text)
        for to in ("HTTPS://tok@h/copy", "https://h/copy?access_token=tok", "https://h?tok", "https://h/copy#tok", "https://u:tok@h?x=tok/y"):
            self.assertNotIn("tok", self.origin("--push", d, to=to + "\n")[1], to)
        self.assertIn("goes to https://github.com/example/copy, and the repository of the project is %s (repo.url)" % self.URL, text)
        self.answers("app", self.repo, repo={"path": self.repo, "url": "/srv/a"}, branches={"develop_deploys": False})
        for to, want in (("/srv/a\n", "ok"), ("/srv/a.git\n", "no")):                       # two directories, two repositories
            self.assertEqual(self.origin("--push", d, to=to)[0], want, to)

    def contacted(self, url):
        """(host, port) that git asks for URL, read from a stand-in for ssh, a stand-in for core.gitProxy and a proxy on this host; None when it asks nobody."""
        said = os.path.join(self.home, "said")
        prog = os.path.join(self.home, "stub")
        with open(prog, "w") as f:
            f.write('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\nexit 1\n' % said)
        os.chmod(prog, 0o755)
        asked = []
        with socket.create_server(("127.0.0.1", 0)) as srv:
            srv.settimeout(0.05)
            at = "http://127.0.0.1:%d" % srv.getsockname()[1]
            env = {"PATH": os.environ["PATH"], "HOME": self.home, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_SSH": prog, "GIT_SSH_VARIANT": "ssh", "GIT_PROXY_COMMAND": prog,
                   "GIT_ALLOW_PROTOCOL": "https:http:ssh:git:ftp", "http_proxy": at, "https_proxy": at, "ftp_proxy": at, "all_proxy": at, "no_proxy": ""}
            p = subprocess.Popen(["git", "ls-remote", url], env=env, cwd=self.home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while p.poll() is None:
                try:
                    c = srv.accept()[0]
                except TimeoutError:
                    continue
                with c:
                    asked.append(c.recv(4096).split(b"\r\n")[0].decode("latin-1").split()[1])
                    c.sendall(b"HTTP/1.1 502 no\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        if asked:
            m = re.fullmatch(r"(?:(\w+)://)?([^/]*?)(?::(\d+))?(/.*)?", asked[0])
            return m[2].lower(), int(m[3] or {"http": 80, "ftp": 21}[m[1]])
        if not os.path.exists(said):
            return None
        with open(said) as f:
            words = f.read().split("\n")
        os.unlink(said)
        if words[0].startswith("-"):                                  # ssh -o SendEnv=... [-p PORT] [USER@]HOST COMMAND
            at = next(i for i, w in enumerate(words) if w.startswith("git-upload-pack")) - 1
            return words[at].rsplit("@", 1)[-1].lower(), int(words[at - 1]) if words[at - 2] == "-p" else 22
        return words[0].lower(), int(words[1])

    def test_the_address_is_read_as_git_reads_it(self):
        own = {("github.com", 443), ("github.com", 22)}
        for to in ("https://github.com/example/app.git", "https://u:t@GitHub.com:443/example/app/", "ssh://git@github.com:22/example/app.git", "ssh://github.com/example/app",
                   "git@github.com:example/app.git", "github.com:/example/app"):
            self.assertTrue(F.same_repository(self.URL, to), to)
            self.assertIn(self.contacted(to), own, to)
        for to in ("https://evil.example?@github.com/example/app", "https://evil.example#@github.com/example/app", "https://github.com:443@evil.example/example/app",
                   "ssh://a@evil.example%2f@github.com/example/app", "https://github.com%2eevil.example/example/app", "ssh://[git@evil.example]/github.com/example/app",
                   "https:github.com/example/app", "http://github.com/example/app", "git://github.com/example/app", "ftp://github.com/example/app", "https://github.com./example/app"):
            self.assertFalse(F.same_repository(self.URL, to), to)
            self.assertNotIn(self.contacted(to), own | {None}, to)
        # git asks this host for some of these, some at another port, and refuses others
        for to in ("https://evil.example\\@github.com/example/app", "https://a@evil.example@github.com/example/app", "a@evil.example@github.com:example/app", "ssh://a@evil.example@github.com/example/app",
                   "[git@github.com:443]:example/app", "ssh://git@github.com:443/example/app", "https://github.com:22/example/app", "https://[github.com]/example/app", "https://github.com:/example/app", "https://github.com//example/app", "https://github.com/x/../example/app", "https://github.com/example/app ",
                   " https://github.com/example/app", "https://github.com/example/app\n", "https://github.com/example/app\x01", "https://github.com/ex%61mple/app", "https://git\u2024hub.com/example/app",
                   "SSH://github.com/example/app", "git+ssh://git@github.com/example/app", "ext::github.com:example/app", "github.com::example/app", "github.com://example/app",
                   "./github.com:example/app", "file://github.com/example/app"):
            self.assertFalse(F.same_repository(self.URL, to), to)
            self.assertTrue(F.same_repository(to, to), to)
            self.assertFalse(F.same_repository(to, to + "x"), to)

    def test_a_branch_deleted_on_origin_goes_with_a_push_of_develop(self):
        d = self.git("rev-parse", "develop")
        self.assertEqual(self.origin("--push", d, "--delete")[0], "ok")
        self.assertIn("a branch is deleted on origin while develop is not pushed", self.origin("--delete")[1])
        self.assertIn("the repository of the project is", self.origin("--delete", to="/x\n")[1])


class Runs(Base):
    def run_of(self, head, result, n, **more):
        self.raw(json.dumps(dict({"schema": 1, "kind": "qargi-history-entry", "entry_kind": "suite", "id": "%016x" % (900 + n), "project": "app", "head": head, "result": result,
                                  "started": "2026-01-01T00:00:%02dZ" % n}, **more)))

    def suite(self):
        return self.rows()["suite"]

    def test_what_counts_as_a_run_that_did_not_pass(self):
        h = self.feature("f", {"x": "1\n"})
        self.assertEqual(self.suite()[0], "no")
        self.run_of(h, "fail", 1)
        self.run_of(h, "pass", 2)
        self.assertEqual(self.suite(), ("ok", "a pass at this head, and one run of it that did not pass"))
        for n in range(3, 6):
            self.run_of("3" * 40, "fail", n)                          # another head
        self.raw('{"attempt":1,"entry_kind":"suite","head":"%s","res' % ("3" * 40))
        self.raw('{"attempt":1,"entry_kind":"check","head":"%s","res' % h)      # no whole-suite run
        self.assertEqual(self.suite()[0], "ok")

    def test_a_pass_of_another_host_alone_does_not_do(self):
        h = self.feature("f", {"x": "1\n"})
        self.run_of(h, "pass", 1, host="other-host")
        self.assertEqual(self.suite(), ("no", "the pass of this head is of a run on another host (other-host)"))
        self.run_of(h, "pass", 2)
        self.assertEqual(self.suite()[0], "ok")

    def test_a_cut_off_line_counts_unless_it_names_another_head(self):
        h = self.feature("f", {"x": "1\n"})
        self.run_of(h, "pass", 1)
        self.raw('{"attempt":1,"entry_kind":"suite","head":"%s","res' % ("3" * 40))
        self.assertEqual(self.suite()[0], "ok")
        self.raw('{"attempt":1,"entry_kind":"suite","he')
        state, text = self.suite()
        self.assertEqual((state, "qargi history repair" in text), ("no", True), text)

    def test_the_runs_of_every_project_of_the_repository_count(self):
        h = self.feature("f", {"x": "1\n"})
        self.run_of(h, "pass", 1)
        self.answers("two", self.repo)
        with open(os.path.join(self.home, ".qargi", "state", "history", "two.jsonl"), "w") as f:
            for n in (2, 3):
                f.write(json.dumps({"kind": "qargi-history-entry", "entry_kind": "suite", "id": "%016x" % n, "head": h, "result": "fail", "started": "x"}) + "\n")
        self.assertIn("2 whole-suite runs of this head did not pass", self.suite()[1])


class Skips(Base):
    def setUp(self):
        super().setUp()
        self.feature("f", {"x": "1\n"})
        self.head = self.git("rev-parse", "feature/f")

    def held(self, report, of=None, **more):
        """What the condition says of a pass with this report, where develop's list is `of` (None: no list)."""
        path = os.path.join(self.home, "list.json")
        if os.path.lexists(path):
            os.unlink(path)
        if of is not None:
            with open(path, "w") as f:
                json.dump({"sha": more.pop("sha", self.git("rev-parse", "develop")), "at": "2026-01-01T00:00:00Z", "skips": of}, f)
        skips = {} if report is None else {"skips": report}
        return self.rows(record=self.record(more.pop("head", self.head), more.pop("result", "pass"), **skips))["skips"]

    def test_a_pass_is_held_to_the_list_of_develop(self):
        for report, of, want in ((["a"], ["a", "b"], "ok"), (["a", "a"], ["a"], "no"), (["b"], ["a", "a"], "no"), ([], ["a"], "no"), (["a"], ["a", "b", "c"], "no"), (None, ["a"], "no"), (None, [], "no"),
                                 (None, None, "ok"), ([], None, "ok"), (["a"], None, "no"), ([], [], "ok")):
            self.assertEqual(self.held(report, of)[0], want, (report, of))
        self.assertEqual(self.held(["l%d" % i for i in range(9)], [])[1], "9 line(s) were not run that ran at develop %s: l0; l1; l2; l3; l4; and 4 more" % self.git("rev-parse", "develop")[:7])

    def test_what_is_no_pass_or_no_list_is_no(self):
        self.assertEqual(self.held([], [], result="fail")[0], "no")
        self.assertEqual(self.held([], [], head=self.git("rev-parse", "develop"))[0], "no")
        self.git("checkout", "-q", "develop")
        self.commit("later", {"later": "1\n"})
        self.assertIn("which this head does not hold", self.held(["a"], ["a"])[1])
        path = os.path.join(self.home, "list.json")
        for make in (lambda: open(path, "w").write("{"), lambda: open(path, "w").write('{"sha": "%s", "skips": [1]}' % self.head), lambda: os.symlink("gone", path), lambda: os.mkdir(path)):
            if os.path.lexists(path):
                os.unlink(path)
            make()
            self.assertEqual(self.rows()["skips"][0], "no")
        os.rmdir(path)
        self.assertEqual(self.rows(record=os.path.join(self.home, "none"))["skips"][0], "no")


class Told(Base):
    def test_what_cannot_be_told_is_no(self):
        self.feature("f", {"x": "1\n"})
        rows = self.rows(develop=self.git("rev-parse", "feature/f"))      # develop is not where the plan says
        self.assertEqual(rows["data"][0], "no")
        self.answers("app", self.repo, branches={"develop_deploys": "no"})
        self.assertEqual(self.rows()["deploy"][0], "no")
        self.answers("app", self.repo, marshal={"seat": None})
        self.assertEqual(self.rows()["seat"][0], "no")

    def test_the_second_project_is_found_by_its_git_directory(self):
        self.feature("f", {"x": "1\n"})
        os.makedirs(os.path.join(self.repo, "part"))
        clone = os.path.join(self.dir, "clone")
        self.git("clone", "-q", self.repo, clone)
        for path, want in ((os.path.join(self.repo, "part"), "no"), (clone, "ok"), (os.path.join(self.dir, "gone"), "ok")):
            self.answers("two", path, test_command="false")
            self.assertEqual(self.rows()["checks"][0], want, path)
        for key in G.CHECK_ANSWERS:                                       # what counts as another check is said in one place
            head, _, leaf = key.rpartition(".")
            value = [{"name": "g", "command": "true"}] if key == "gates" else "false"
            self.answers("two", self.repo, **({head: {leaf: value}} if head else {key: value}))
            self.assertEqual(self.rows()["checks"], ("no", "another stored project of this repository has other checks: two (%s)" % key))


if __name__ == "__main__":
    unittest.main()
