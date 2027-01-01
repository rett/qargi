#!/usr/bin/env python3
"""What the conditions of a finish without the owner's words read (lib/finish_auto.py), asked of a scratch repository: the paths of a feature that are asked about (the
class table in qargi's own repository, submodules, the owner's ask_paths; renames, a change of mode and what was changed back), the patterns of ask_paths, what counts
as a run of the head, and the form of the output that lib/feature.sh takes. The verb itself is tests/test_finish_auto.sh. Run: python3 tests/test_finish_auto.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib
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
import history as H  # noqa: E402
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
        self.assertEqual(self.paths("g"), ("no", "it changes lib/approvals.json (it decides what qargi asks, and no sign-off says yet that qargi asks no less)"))
        self.feature("h", {TABLE: None, "bin/qargi": None, "lib/approvals.py": None})
        self.assertEqual(self.paths("h")[0], "no")                   # the files that show whose repository it is, removed with it
        for n, path in enumerate(S.ASKS):
            self.entry(self.feature("a%d" % n, {path: "y\n"}), "a%d" % n)      # a mark without answers
            why = "its list ASKS cannot be read" if path == "lib/signoff.py" else "its sign-off does not say whether qargi asks less"
            self.assertEqual(self.paths("a%d" % n), ("no", "it changes %s (it decides what qargi asks, and %s)" % (path, why)))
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


class Asks(Base):
    """A change of a file that decides what qargi asks goes without words only on a clear `same` for the very file."""
    P1, P2, LIST = "lib/prefs.py", "lib/approvals.json", "lib/signoff.py"

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "develop")
        self.commit("the tool", {"bin/qargi": "x\n", self.P1: "a\nb\n", self.P2: "{}\n", self.LIST: "ASKS = (%r, %r, %r)\n" % (self.P1, self.P2, self.LIST)})

    def signed(self, head, branch, answer="same", but=None, **over):
        """The sign-off whose report gives ANSWER for each file, or BUT[path]."""
        asks = [{"path": S.name(p), "blob": S.held(self.repo, head, p), "answer": (but or {}).get(p, answer)} for p in S.asks_files(self.repo, S.base_of(self.repo, head), head)]
        e = self.entry(head, branch, sign=False)
        self.replace(e, signoff={"head": head, "tree": S.tree_of(self.repo, head), "base": S.base_of(self.repo, head), "ci_files": [], "asks": asks}, **over)
        return asks

    def replace(self, e, **over):
        path = H.history_path("app")
        with open(path) as f:
            lines = f.read().splitlines()[:-1]
        with open(path, "w") as f:
            f.write("".join(x + "\n" for x in lines + [json.dumps(dict(e, **over))]))

    def words(self, why, branch="f", members=()):
        got = self.rows(branch, *members)["paths"]
        self.assertEqual(got[0], "no", got)
        self.assertIn("it decides what qargi asks, and ", got[1])
        self.assertIn(why, got[1])

    def free(self, branch="f", members=()):
        got = self.rows(branch, *members)
        self.assertEqual((got["review"][0], got["paths"][0]), ("ok", "ok"), got)

    def test_same_for_each_file_needs_no_words(self):
        self.signed(self.feature("f", {self.P1: "c\n", self.P2: "[]\n", "x": "1\n"}), "f")
        self.free()
        self.assertIn("qargi asks the owner no less, by the review of lib/approvals.json, lib/prefs.py", self.rows()["review"][1])
        self.ask("lib/prefs.py")
        self.assertIn("the owner's rule ask_paths", self.paths()[1])

    def test_any_other_answer_needs_them(self):
        h = self.feature("f", {self.P1: "c\n", self.P2: "[]\n"})
        for word, why in (("unclear", "gives no clear answer"), ("", "gives no clear answer"), ("Same", "gives no clear answer"), ("looser", "a review says that qargi would ask less or accept more")):
            self.signed(h, "f", but={self.P2: word})
            self.words(why)
            self.assertNotIn(self.P1, self.paths()[1])

    def test_a_mark_that_is_not_whole_answers_nothing(self):
        h = self.feature("f", {self.P1: "c\n"})
        good = self.signed(h, "f")
        self.free()
        self.assertEqual(S.answers({"signoff": {"asks": good}}), good)
        for asks in (None, [], {}, "same", {self.P1: "same"}, [self.P1], [dict(good[0], blob=None)], [{"path": self.P1, "answer": "same"}], [dict(good[0], path="lib/other")]):
            with self.subTest(asks):
                e = self.entry(h, "f")
                self.replace(e, signoff=dict(e["signoff"], asks=asks))
                self.words("does not say whether qargi asks less")
        e = self.entry(h, "f")
        self.replace(e, signoff=dict(e["signoff"], asks=[dict(good[0], blob="100644 " + "1" * 40)]))
        self.words("not as its review read it")

    def test_the_answers_of_another_head_do_not_count(self):
        self.signed(self.feature("f", {self.P1: "c\n"}), "f")
        self.commit("later", {"x": "1\n"})
        self.words("no sign-off says yet")

    def test_a_looser_is_not_outvoted(self):
        self.signed(self.feature("f", {self.P1: "c\n"}), "f", "looser")
        self.signed(self.git("rev-parse", "HEAD"), "f")
        self.words("a review says that qargi would ask less or accept more: s1, ")
        self.signed(self.commit("more", {"x": "1\n"}), "f")                 # the file as it was
        self.words("a review says")
        self.signed(self.feature("g", {self.P1: "c\n"}), "g")               # and on a branch of another name
        self.words("a review says", "g")
        self.signed(self.git("rev-parse", "feature/f"), "f")
        self.git("checkout", "-q", "-f", "feature/f")
        self.signed(self.commit("settled", {self.P1: "d\n"}), "f")
        self.free()

    def test_a_looser_in_a_report_without_a_mark_counts(self):
        h = self.feature("f", {self.P1: "c\n"})
        d = os.path.join(self.home, ".qargi", "state", "history", "signoff")
        os.makedirs(d)
        self.signed(h, "f")
        self.free()
        for n, (text, want) in enumerate((("## looser `lib/prefs.py`\n", True), ("## not looser\n", True), ("## looser `lib/feature.sh`\n", True), ("## same `lib/prefs.py`\n", False), ("", False))):
            with self.subTest(text):
                body = ("# Findings\n\nlooser\n\n# What qargi asks\n\n%s\nverdict: accept\n" % text).encode()
                for x in os.listdir(d):
                    os.unlink(os.path.join(d, x))
                S.put(os.path.join(d, "app-f.qargi.u%d.report.md" % n), body)
                e = self.entry(h, "f", sign=False, run="qargi.u%d" % n, report_sha256=hashlib.sha256(body).hexdigest())
                self.words("a review says") if want else self.free()
                self.replace(e, verdict="revise", base_sha="1" * 40)
        run = os.path.join(self.dir, "qargi.open")                           # an open review that nobody took in yet
        S.put(os.path.join(run, "out", "report.md"), b"# What qargi asks\n\n## looser `lib/prefs.py`\n\nverdict: accept\n")
        S.put(os.path.join(d, "app-f.json"), json.dumps({"run": run, "head": h}).encode())
        self.words("a review says that qargi would ask less or accept more: the open review of f")

    def report(self, head, text, run="qargi.u1", **over):
        """A review without a mark whose kept report has TEXT as its section."""
        body = ("# Findings\n\nx is wrong\n\n# What qargi asks\n\n%s\nverdict: %s\n" % (text, over.get("verdict", "accept"))).encode()
        S.put(os.path.join(self.home, ".qargi", "state", "history", "signoff", "app-f.%s.report.md" % run), body)
        return self.entry(head, "f", sign=False, run=run, report_sha256=hashlib.sha256(body).hexdigest(), **over)

    def test_a_looser_in_a_revise_holds_until_the_file_changes(self):
        for n, verdict in enumerate(("revise", "accept")):       # the accept: its mark was refused
            with self.subTest(verdict):
                branch = "f%d" % n
                one = self.feature(branch, {self.P1: "c%d\n" % n, "x": "1\n"})
                self.report(one, "## looser `lib/prefs.py`\n", "qargi.v%d" % n, verdict=verdict)
                self.signed(self.commit("fix x", {"x": "2\n"}), branch)
                self.words("a review says that qargi would ask less or accept more", branch)
                self.signed(self.commit("settled", {self.P1: "d\n"}), branch)
                self.free(branch)

    def test_a_looser_of_a_file_off_the_list(self):
        h = self.feature("f", {"lib/feature.sh": "weaker\n", "x": "1\n"})
        self.signed(h, "f")
        self.free()
        e = self.entry(h, "f", sign=False)
        mark = {"head": h, "tree": S.tree_of(self.repo, h), "base": S.base_of(self.repo, h), "ci_files": []}
        text = "# What qargi asks\n\n## looser `lib/feature.sh`\nOne question less.\n"
        self.replace(e, signoff=dict(mark, asks=S.asks_judge(self.repo, mark["base"], h, text)[0]))
        self.assertRegex(self.paths()[1], r"^it changes lib/feature.sh \(a review says that qargi would ask less or accept more: s\d, [^)]*\)$")
        self.signed(self.commit("more", {"x": "2\n"}), "f")
        self.assertIn("it changes lib/feature.sh (a review says", self.paths()[1])
        self.signed(self.commit("settled", {"lib/feature.sh": "as strict\n"}), "f")
        self.free()
        e = self.entry(self.git("rev-parse", "HEAD"), "f")
        self.replace(e, signoff=dict(e["signoff"], asks=[{"path": "x", "blob": S.held(self.repo, "HEAD", "x"), "answer": "unclear"}]))
        self.assertIn("it changes x (its review is not clear", self.paths()[1])

    def test_a_merge_takes_no_looser_back(self):
        """A merge makes a third version of the file, and no review need say a word of it."""
        lines, sh = ["%d\n" % i for i in range(20)], "lib/feature.sh"
        top, end, both = ("".join(x) for x in (["weak\n"] + lines[1:], lines[:-1] + ["y\n"], ["weak\n"] + lines[1:-1] + ["y\n"]))
        self.git("checkout", "-q", "develop")
        start = self.commit("long", {sh: "".join(lines)})
        says = "## looser `lib/feature.sh`\n"

        def member(how, name):
            one = self.feature(name, {sh: top, "t": "1\n"})
            if how == "revise":
                self.report(one, says, verdict="revise")
            else:                                                           # an accept, then another review of the same head
                e = self.entry(one, name, sign=False)
                base = S.base_of(self.repo, one)
                self.replace(e, signoff={"head": one, "tree": S.tree_of(self.repo, one), "base": base, "ci_files": [], "asks": S.asks_judge(self.repo, base, one, "# What qargi asks\n\n" + says)[0]})
            head = one if how == "again" else self.commit("fix t", {"t": "2\n"})
            self.signed(head, name)
            return head

        def merge(into, *names, at="develop"):
            self.git("checkout", "-q", "-f", "-B", "feature/" + into, at)
            for n in names:
                self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'feature/%s' into feature/%s" % (n, into), n if n == "develop" else "feature/" + n)
            self.assertEqual(self.git("show", "HEAD:" + sh) + "\n", both)
            return self.git("rev-parse", "HEAD")

        def asks(branch, *members):
            self.assertIn("it changes lib/feature.sh (a review says that qargi would ask less or accept more", self.rows(branch, *members)["paths"][1])

        for how in ("revise", "accept", "again"):
            with self.subTest(how):
                if os.path.exists(H.history_path("app")):
                    os.unlink(H.history_path("app"))
                self.git("checkout", "-q", "-f", "-B", "develop", start)
                a, b = member(how, "a"), self.feature("b", {sh: end})
                self.signed(b, "b")
                merge("j", "a", "b")
                m = ["--member", "feature/a:" + a, "--member", "feature/b:" + b]
                self.assertEqual(self.rows("j", *m)["review"][0], "ok")
                asks("j", *m)
                self.git("checkout", "-q", "-f", "develop")
                self.commit("develop changes the other end", {sh: end})
                merge("k", "a")
                asks("k", *m[:2])
                self.signed(merge("s", "develop", at="feature/a"), "s")     # a sync inside the feature, then a silent review
                asks("s")
                self.signed(self.commit("y", {"y": "1\n"}), "s")
                asks("s")
                self.git("checkout", "-q", "-f", "-b", "agent/t%s" % how, "feature/s")
                self.commit("settled by a task", {sh: "settled\n"})
                self.git("checkout", "-q", "-f", "feature/s")
                self.git("merge", "-q", "--no-ff", "-m", "task", "agent/t%s" % how)
                self.signed(self.commit("x", {"x": "1\n"}), "s")
                self.free("s")

    def test_a_looser_in_a_line_of_a_revise_holds_too(self):
        for n, line in enumerate(("- looser `lib/prefs.py`: one question less\n", "looser: `lib/prefs.py`\n")):
            branch = "f%d" % n
            self.report(self.feature(branch, {self.P1: "c%d\n" % n, "x": "1\n"}), line, "qargi.v%d" % n, verdict="revise")
            self.signed(self.commit("fix x", {"x": "2\n"}), branch)
            self.words("a review says that qargi would ask less or accept more", branch)

    def test_a_package_that_shadows_a_file_of_the_list(self):
        h = self.feature("f", {"lib/prefs/__init__.py": "x\n"})
        self.report(h, "## looser `lib/prefs/__init__.py`\n", verdict="revise")
        self.signed(self.commit("more", {"x": "1\n"}), "f")
        self.assertIn("it changes lib/prefs/__init__.py (a review says", self.paths()[1])

    def test_a_rule_that_left_the_list_is_caught_when_it_gets_weaker(self):
        self.signed(self.feature("f", {self.P1: "from rules2 import rule\n", "lib/rules2.py": "rule = 1\n"}), "f")
        self.git("checkout", "-q", "develop")
        self.git("merge", "-q", "--no-ff", "-m", "m", "feature/f")
        h = self.feature("g", {"lib/rules2.py": "rule = 0\n"})
        self.report(h, "## looser `lib/rules2.py`\n")
        self.signed(h, "g")
        self.assertIn("it changes lib/rules2.py (a review says", self.paths("g")[1])

    def test_a_review_whose_text_was_not_kept(self):
        h = self.feature("f", {self.P1: "c\n"})
        self.signed(h, "f")
        self.entry(h, "f", sign=False, run="qargi.hand", report_sha256="0" * 64)
        self.words("the text of another review of this commit was not kept: s2, ")
        g = self.feature("g", {"x": "1\n"})
        self.signed(g, "g")
        self.entry(g, "g", sign=False, run="qargi.hand", report_sha256="0" * 64)
        self.free("g")

    def test_a_file_that_is_removed_moved_or_a_link_needs_words_whatever_is_said(self):
        for n, files in (("f", {self.P1: None}), ("g", {self.P1: None, "lib/rules.py": "a\nb\n"}), ("h", {self.P1: ("link", "../x")}), ("i", {self.LIST: None})):
            self.signed(self.feature(n, files), n)
            self.words("it is removed, moved or no plain file any more", n)

    def test_the_list_itself(self):
        three = (self.P1, self.P2, self.LIST)
        self.signed(self.feature("f", {self.LIST: "ASKS = %r\n" % ((*three, "lib/new.py"),), "lib/new.py": "1\n"}), "f", but={"lib/new.py": "unclear"})
        self.words("gives no clear answer")
        self.assertIn("lib/new.py", self.paths()[1])
        self.signed(self.git("rev-parse", "HEAD"), "f")
        self.free()
        self.signed(self.feature("g", {self.LIST: "ASKS = %r\n" % ((self.LIST, self.P1),)}), "g")
        self.words("its list ASKS no longer names lib/approvals.json", "g")
        for n, text in enumerate(("ASKS = %r + ()\n" % (three,), "ASKS = %r\nASKS += ()\n" % (three,), "x = 1\n", "ASKS = (\n", "if 1:\n    ASKS = %r\n" % (three,), "ASKS = %r\nimport x as ASKS\n" % (three,), "ASKS = %r\ndef ASKS(): pass\n" % (three,),
                                   "ASKS = %r\nfrom x import *\n" % (three,), "ASKS = %r\ntry: x\nexcept Exception as ASKS: pass\n" % (three,), "ASKS = %r\n" % list(three))):
            with self.subTest(text):
                self.signed(self.feature("l%d" % n, {self.LIST: text}), "l%d" % n)
                self.words("its list ASKS cannot be read", "l%d" % n)
        self.git("checkout", "-q", "develop")                                # a file that only the list of develop names
        self.commit("longer", {self.LIST: "ASKS = %r\n" % ((*three, "lib/new.py"),), "lib/new.py": "1\n"})
        self.entry(self.feature("m", {"lib/new.py": "2\n"}), "m")
        self.words("does not say whether qargi asks less", "m")
        self.signed(self.feature("n", {"lib/new.py": "2\n", self.LIST: "ASKS = %r\n" % (three,)}), "n", but={"lib/new.py": "unclear"})
        self.words("its list ASKS no longer names lib/new.py", "n")
        self.assertIn("lib/new.py (it decides what qargi asks, and its review gives no clear answer", self.paths("n")[1])

    def joined(self, a, b, sa="same", sb="same"):
        self.at = {"a": self.feature("a", a), "b": self.feature("b", b)}
        for n, s in (("a", sa), ("b", sb)):
            self.signed(self.at[n], n, s) if s else self.entry(self.at[n], n)
        self.git("checkout", "-q", "-f", "-B", "feature/j", "develop")
        for n in "ab":
            self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'feature/%s' into feature/j" % n, "feature/" + n)
        return [x for n in "ab" for x in ("--member", "feature/%s:%s" % (n, self.at[n]))]

    def test_a_join_goes_by_its_members(self):
        self.free("j", self.joined({"x": "c\n"}, {self.P2: "[]\n"}))
        for sb, why in (("looser", "a review says"), ("unclear", "gives no clear answer"), (None, "does not say whether")):
            with self.subTest(sb):
                os.unlink(H.history_path("app"))
                self.words(why, "j", self.joined({"x": "c\n"}, {self.P2: "[]\n"}, sb=sb))
        os.unlink(H.history_path("app"))
        self.words("two members changed such files, and no review read the two together", "j", self.joined({self.P1: "c\n"}, {self.P2: "[]\n"}))

    def test_what_a_join_made_itself_needs_its_own_answer(self):
        m = self.joined({self.P1: "c\nb\n"}, {self.P2: "[]\n"})
        h = self.commit("work of the join", {self.P1: "d\nb\n"})
        self.words("no sign-off says yet", "j", m)
        self.signed(h, "j")
        self.free("j", m)

    def test_a_join_does_not_outvote_a_member(self):
        m = self.joined({self.P1: "c\n"}, {self.P2: "[]\n"}, sa="looser")
        self.signed(self.commit("work of the join", {"x": "1\n"}), "j")
        self.words("a review says", "j", m)

    def test_a_file_that_two_members_changed(self):
        self.git("checkout", "-q", "develop")
        self.commit("long", {self.P1: "".join("%d\n" % i for i in range(20))})
        lines = ["%d\n" % i for i in range(20)]
        m = self.joined({self.P1: "".join(["x\n"] + lines[1:])}, {self.P1: "".join(lines[:-1] + ["y\n"])})
        self.words("two members changed such files", "j", m)

    def test_a_file_that_develop_changed_too(self):
        lines = ["%d\n" % i for i in range(20)]
        self.git("checkout", "-q", "develop")
        self.commit("long", {self.P1: "".join(lines)})
        self.at = {"a": self.feature("a", {self.P1: "".join(["x\n"] + lines[1:])})}
        self.signed(self.at["a"], "a")
        self.git("checkout", "-q", "-f", "develop")
        self.commit("other end", {self.P1: "".join(lines[:-1] + ["y\n"])})
        self.git("checkout", "-q", "-f", "-B", "feature/j", "develop")
        self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'feature/a' into feature/j", "feature/a")
        self.words("not as its review read it", "j", ["--member", "feature/a:" + self.at["a"]])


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
