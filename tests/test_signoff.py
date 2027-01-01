#!/usr/bin/env python3
"""What counts as the sign-off of a feature (lib/signoff.py), asked of a scratch repository and a written history. The verb itself is
tests/test_feature_review.sh. Run: python3 tests/test_signoff.py"""
import hermetic  # first: scrubs the caller's environment
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
sys.path.insert(0, LIB)
import history as H
import signoff as S

WF = ".github/workflows/a.yml"
SUB1, SUB2 = "1" * 40, "2" * 40


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.dir = os.path.realpath(self.t.name)
        self.repo, self.home = os.path.join(self.dir, "r"), os.path.join(self.dir, "h")
        os.makedirs(self.repo)
        os.makedirs(self.home)
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update(HOME=self.home, QARGI_STATE=os.path.join(self.dir, "s"), QARGI_CONF=os.path.join(self.dir, "c"), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.net",
                          GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.net",
                          GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")   # keep() makes a feature's commit again and needs the same id
        os.chdir(self.dir)
        self.git("init", "-q", "-b", "develop")
        self.commit("one", {"a.txt": "one\n"})
        self.ids = 0

    def git(self, *args):
        r = subprocess.run(["git", "-C", self.repo, *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (args, r.stderr))
        return r.stdout.strip()

    def commit(self, message, files, *flags):
        """files: path -> text, None to remove, a number for a submodule at that commit, or ("link", target)."""
        for p, body in files.items():
            full = os.path.join(self.repo, p)
            if isinstance(body, int):
                self.git("update-index", "--add", "--cacheinfo", "160000,%040d,%s" % (body, p))
                continue
            if os.path.isdir(full) and not os.path.islink(full):             # the empty directory of a submodule that git checked out
                os.rmdir(full)
            elif os.path.lexists(full):
                os.unlink(full)
            if body is None:
                self.git("rm", "-q", "--cached", p)
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            if isinstance(body, tuple):
                os.symlink(body[1], full)
            else:
                with open(full, "w") as f:
                    f.write(body)
            self.git("add", "-f", "--", p)
        self.git("commit", "-q", "--allow-empty", "-m", message, *flags)
        return self.git("rev-parse", "HEAD")

    def feature(self, name, files, at="develop"):
        self.git("checkout", "-q", "-f", "-B", "feature/" + name, at)
        return self.commit(name, files)

    def entry(self, head, branch, verdict="accept", sign=True, base=None, **over):
        self.ids += 1
        ci = [S.name(p) for p in S.ci_files(self.repo, head)]
        e = {"schema": 1, "kind": "qargi-history-entry", "entry_kind": "review", "id": "%016x" % self.ids, "project": "app", "time": "2026-01-01T00:00:%02dZ" % self.ids, "run": "qargi.x",
             "slug": "s%d" % self.ids, "verdict": verdict, "base": "feature/" + branch, "base_sha": head}
        if sign and verdict == "accept":
            e["signoff"] = {"head": head, "tree": self.git("rev-parse", head + "^{tree}"), "base": base or self.git("merge-base", "develop", head), "ci_files": ci}
        e.update(over)
        self.raw(json.dumps(e))
        return e

    def raw(self, line):
        d = os.path.join(self.dir, "s", "history")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "app.jsonl"), "a") as f:
            f.write(line + "\n")

    def state(self, branch, members=(), **env):
        head = self.git("rev-parse", "refs/heads/feature/" + branch)
        args = [sys.executable, "-I", os.path.join(LIB, "signoff.py"), "state", "--project", "app", "--repo", self.repo, "--branch", "feature/" + branch, "--head", head]
        for n in members:
            args += ["--member", "feature/%s:%s" % (n, self.at[n])]
        r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, **env))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def join(self, name="j", a=None, b=None):
        """Two signed features and the join of them, made by git alone."""
        self.at = {"a": self.feature("a", a or {"x.txt": "a\n"}), "b": self.feature("b", b or {"y.txt": "b\n"})}
        for n in "ab":
            self.entry(self.at[n], n)
        self.git("checkout", "-q", "-f", "-B", "feature/" + name, "develop")
        for n in "ab":
            self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'feature/%s' into feature/%s" % (n, name), "feature/" + n)
        return ("a", "b")

    def kept(self, name, doc):
        d = os.path.join(self.dir, "s", "history", "signoff")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w") as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc))


class State(Base):
    def test_a_mark_counts_for_its_head(self):
        h = self.feature("f", {"x": "1\n"})
        self.assertEqual(self.state("f")["state"], "none")
        self.entry(h, "f")
        d = self.state("f")
        self.assertEqual((d["state"], d["skipped"], d["open"]), ("accept", 0, None))

    def test_develop_moved_back_behind_the_base_ends_it(self):
        one = self.git("rev-parse", "develop")
        self.git("checkout", "-q", "develop")
        self.commit("undone later", {"u.txt": "nobody reviewed me\n"})
        self.entry(self.feature("f", {"x": "1\n"}), "f")
        self.assertEqual(self.state("f")["state"], "accept")
        self.git("branch", "-f", "develop", one)
        d = self.state("f")
        self.assertEqual(d["state"], "none")
        self.assertIn("develop no longer holds", d["why"])

    def test_develop_moved_on_does_not_end_it(self):
        self.entry(self.feature("f", {"x": "1\n"}), "f")
        self.git("checkout", "-q", "develop")
        self.commit("more", {"m.txt": "m\n"})
        self.assertEqual(self.state("f")["state"], "accept")

    def test_a_mark_without_a_base_does_not_count(self):
        e = self.entry(self.feature("f", {"x": "1\n"}), "f", sign=False, verdict="accept")
        for base in (None, "", "x", 7):
            s = {"head": e["base_sha"], "tree": self.git("rev-parse", "HEAD^{tree}"), "ci_files": []}
            self.raw(json.dumps(dict(e, signoff=dict(s, base=base) if base is not None else s)))
            self.assertEqual(self.state("f")["state"], "none", base)

    def test_a_revise_at_the_head_makes_an_accept_disputed_in_either_order(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f", verdict="revise")
        self.assertEqual(self.state("f")["state"], "none")
        self.entry(h, "f")
        d = self.state("f")
        self.assertEqual((d["state"], len(d["revise"])), ("disputed", 1))
        g = self.feature("g", {"y": "1\n"})
        self.entry(g, "g")
        self.entry(g, "other", verdict="revise")        # whoever ran it, against whatever branch
        self.assertEqual(self.state("g")["state"], "disputed")

    def test_a_new_commit_with_its_own_review_ends_it(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f", verdict="revise")
        self.entry(self.commit("settled", {"x": "2\n"}), "f")
        self.assertEqual((self.state("f")["state"], self.state("f")["revise"]), ("accept", []))

    def test_a_line_that_cannot_be_read_is_counted_and_is_no_plain_accept(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        self.raw(json.dumps(self.entry(h, "f", verdict="revise"))[:-9])
        with open(os.path.join(self.dir, "s", "history", "app.jsonl")) as f:
            lines = f.read().split("\n")
        with open(os.path.join(self.dir, "s", "history", "app.jsonl"), "w") as f:
            f.write("\n".join([lines[0], lines[2], ""]))      # the revise is there as a damaged line only
        d = self.state("f")
        self.assertEqual((d["state"], d["skipped"], d["revise"]), ("damaged", 1, []))
        self.assertIn("line 2 of ", d["damaged"][0])

    def test_a_review_entry_with_no_verdict_is_damaged_too(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        self.entry(h, "f", verdict="rev")
        self.assertEqual((self.state("f")["state"], self.state("f")["skipped"]), ("damaged", 1))

    def test_a_kept_revise_counts_and_a_kept_record_that_cannot_be_read_is_damage(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        doc = {"entry_kind": "review", "recorded": False, "project": "app", "base": "feature/f", "base_sha": h, "run": "qargi.k", "slug": "signoff-f", "verdict": "revise", "time": "t", "report": "/x"}
        self.kept("app-f.qargi.k.kept.json", doc)
        d = self.state("f")
        self.assertEqual((d["state"], d["revise"][0]["recorded"]), ("disputed", False))
        self.kept("app-f.qargi.k.kept.json", "{")
        self.assertEqual((self.state("f")["state"], self.state("f")["skipped"]), ("damaged", 1))

    def test_a_kept_report_whose_verdict_cannot_be_read_is_never_an_accept(self):
        h = self.feature("f", {"x": "1\n"})
        self.kept("app-f.qargi.k.kept.json", {"project": "app", "entry_kind": "review", "recorded": False, "base": "feature/f", "base_sha": h, "run": "qargi.k", "slug": "signoff-f",
                                              "verdict": "unknown", "time": "t", "report": "/x"})
        self.assertEqual((self.state("f")["state"], self.state("f")["why"]), ("disputed", ""))
        self.entry(h, "f")
        d = self.state("f")
        self.assertEqual((d["state"], len(d["unread"]), d["revise"]), ("disputed", 1, []))
        self.assertIn("the verdict of a review of this head cannot be read (signoff-f, t): /x", "\n".join(S.lines_of(d, "feature/f", h)))
        self.entry(self.commit("settled", {"x": "2\n"}), "f")
        self.assertEqual(self.state("f")["state"], "accept")

    def test_a_mark_of_another_head_tree_or_list_or_whose_base_is_not_in_the_head_does_not_count(self):
        one = self.git("rev-parse", "develop")
        h = self.feature("f", {WF: "name: a\n"})
        good = self.entry(h, "f", verdict="accept", sign=True)
        self.assertEqual(self.state("f")["state"], "accept")
        self.git("checkout", "-q", "develop")
        later = self.commit("develop moved on", {"m": "m\n"})
        s = good["signoff"]
        for over in ({"signoff": dict(s, head=one)}, {"signoff": dict(s, tree=one)}, {"signoff": dict(s, ci_files=[])}, {"signoff": dict(s, base=later)}, {"base_sha": one}, {"verdict": "maybe"}):
            with self.subTest(sorted(over)):
                os.unlink(H.history_path("app"))
                self.raw(json.dumps(dict(good, **over)))
                self.assertEqual(self.state("f")["state"], "none")

    SUITE = '{"attempt":1,"branch":"b","command":"say \\"entry_kind\\":\\"review\\"","ended":"t","entry_kind":"suite","env'

    def test_a_torn_line_that_says_it_is_no_review_is_no_damage(self):
        self.entry(self.feature("f", {"x": "1\n"}), "f")
        self.raw(self.SUITE)
        self.raw(json.dumps({"entry_kind": "hand", "x": 1}))
        self.assertEqual((self.state("f")["state"], self.state("f")["skipped"]), ("accept", 0))
        for line in (self.SUITE + '{"base":"x","entry_kind":"review","verdict":"revi', '{"x":{"entry_kind":"suite"},"ba', '["entry_kind","suite"', '{"entry_kind":"suitable"}', '{"attempt":1,"bra',
                     'x{"entry_kind":"suite"', '{"command":"\\"entry_kind\\":\\"suite\\"","x'):
            self.assertFalse(H.other_kind(line.encode()), line)

    def test_a_repair_moves_what_cannot_be_read_and_voids_the_marks_of_before(self):
        path = os.path.join(self.dir, "s", "history", "app.jsonl")
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        self.raw(self.SUITE)
        self.assertEqual(H.repair("app")["void"], 0)
        self.assertEqual(self.state("f")["state"], "accept")
        self.assertIsNone(H.repair("app"))
        self.raw('{"base":"feature/f","verdict":"rev')
        self.entry(h, "f", verdict="rev")
        self.kept("app-f.qargi.k.kept.json", "{")
        self.assertEqual((self.state("f")["state"], self.state("f")["skipped"]), ("damaged", 3))
        size, held = os.path.getsize(path), os.open(path, os.O_WRONLY | os.O_APPEND)     # a verb that has the file open already
        done = H.repair("app")
        os.write(held, b'{"kind":"qargi-history-entry","entry_kind":"suite","id":"0"}\n')
        os.close(held)
        self.assertEqual((os.path.getsize(path) - size, len(done["lines"]), len(done["moved"]), done["void"]), (61, 2, 1, 1))
        self.assertEqual([e["entry_kind"] for e in H.read("app")[0]], ["review", "suite"])
        with open(done["path"]) as f:
            self.assertIn('{"base":"feature/f","verdict":"rev\n', f.read())
        d = self.state("f")
        self.assertEqual((d["state"], d["skipped"]), ("none", 0))
        self.assertIn("older than a qargi history repair", d["why"])
        self.entry(h, "f")
        self.assertEqual(self.state("f")["state"], "accept")

    def test_a_repair_that_was_cut_off_is_done_again(self):
        self.entry(self.feature("f", {"x": "1\n"}), "f")
        self.raw("{")
        with unittest.mock.patch("os.pwrite", side_effect=OSError(28, "no room")):
            self.assertRaises(H.HistoryError, H.repair, "app")
        self.assertEqual(self.state("f")["skipped"], 1)
        self.assertEqual((len(H.repair("app")["lines"]), self.state("f")["skipped"], self.state("f")["state"]), (1, 0, "none"))

    def test_the_report_of_an_open_review_that_says_revise_counts_before_it_is_taken_in(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        run = os.path.join(self.dir, "qargi.o")
        os.makedirs(os.path.join(run, "out"))
        self.kept("app-f.json", {"run": run, "head": h, "tree": "x", "base": "y"})
        d = self.state("f")
        self.assertEqual((d["state"], d["open"]), ("accept", {"feature": "f", "run": run, "head": h, "verdict": None, "failed": False}))
        with open(os.path.join(run, "out", "report.md"), "w") as f:
            f.write("# Findings\n\nbad\n\nverdict: revise\n")
        self.assertEqual((self.state("f")["state"], self.state("f")["open"]["verdict"]), ("disputed", "revise"))


class Joins(Base):
    def test_a_clean_join_of_signed_members_is_covered(self):
        self.assertEqual(self.state("j", self.join())["state"], "covered")

    def test_a_revise_at_the_join_or_at_a_member_disputes_it(self):
        m = self.join()
        self.entry(self.git("rev-parse", "feature/j"), "j", verdict="revise")
        self.assertEqual(self.state("j", m)["state"], "disputed")

    def test_a_revise_at_a_member_disputes_it(self):
        m = self.join()
        self.entry(self.at["a"], "a", verdict="revise")
        self.assertEqual(self.state("j", m)["state"], "disputed")

    def test_a_damaged_history_is_no_cover(self):
        m = self.join()
        self.raw("{")
        self.assertEqual(self.state("j", m)["state"], "damaged")

    def two(self):
        self.git("checkout", "-q", "develop")
        self.commit("ci", {WF: "name: a\n" + "".join("l%d: 1\n" % i for i in range(30))})
        with open(os.path.join(self.repo, WF)) as f:
            t = f.read()
        return t.replace("name: a", "name: b"), t.replace("l29: 1", "l29: 2")

    def test_a_ci_definition_both_members_changed_needs_a_review_of_the_join(self):
        x, y = self.two()
        m = self.join(a={WF: x}, b={WF: y})
        d = self.state("j", m)
        self.assertEqual(d["state"], "none")
        self.assertIn("feature/a and feature/b changed " + WF, d["why"])
        self.entry(self.git("rev-parse", "feature/j"), "j")
        self.assertEqual(self.state("j", m)["state"], "accept")

    def test_a_ci_definition_both_members_have_byte_for_byte_was_read(self):
        x, _ = self.two()
        self.assertEqual(self.state("j", self.join(a={WF: x}, b={WF: x, "y": "y\n"}))["state"], "covered")

    def test_a_ci_definition_one_member_changed_is_covered(self):
        x, _ = self.two()
        self.assertEqual(self.state("j", self.join(a={WF: x}))["state"], "covered")

    def test_a_ci_definition_that_develop_changed_too_needs_one(self):
        x, y = self.two()
        m = self.join(a={WF: x})
        self.git("checkout", "-q", "develop")
        self.commit("ci again", {WF: y})
        self.git("checkout", "-q", "feature/j")
        self.git("merge", "-q", "--no-ff", "-m", "sync", "develop")
        d = self.state("j", m)
        self.assertEqual(d["state"], "none")
        self.assertIn("is not as feature/a has it", d["why"])


class Hidden(Base):
    """What git would leave out of a diff on the word of the repository or of its settings."""

    def moved_submodule(self, ignore):
        self.git("checkout", "-q", "develop")
        self.commit("dep", {"dep": int(SUB1), ".gitmodules": "[submodule \"dep\"]\n\tpath = dep\n\turl = ./dep\n" + ignore})
        m = self.join()
        self.commit("", {"dep": int(SUB2)}, "--amend", "-m", "Merge branch 'feature/b' into feature/j")
        return m

    def test_a_submodule_moved_in_a_merge_by_hand_is_seen(self):
        for name, ignore, conf in (("gitmodules", "\tignore = all\n", False), ("config", "", True)):
            with self.subTest(name):
                self.setUp()
                m = self.moved_submodule(ignore)
                if conf:
                    self.git("config", "diff.ignoreSubmodules", "all")
                d = self.state("j", m)
                self.assertEqual(d["state"], "none")
                self.assertIn("was resolved by hand", d["why"])

    def test_a_submodule_among_the_ci_definitions_is_seen_with_a_line_to_copy(self):
        self.git("config", "diff.ignoreSubmodules", "all")
        self.git("config", "diff.submodule", "log")
        h = self.feature("f", {".github/actions/dep": int(SUB1)})
        self.assertEqual(S.ci_files(self.repo, h), [".github/actions/dep"])
        self.assertEqual(S.changed_lines(self.repo, S.base_of(self.repo, h), h, ".github/actions/dep"), {"Subproject commit " + SUB1})

    def lines(self, h):
        return S.changed_lines(self.repo, S.base_of(self.repo, h), h, WF)

    def test_no_attribute_makes_a_workflow_a_file_without_lines(self):
        for attr in ("*.yml -diff", "*.yml binary", "*.yml diff=hide"):
            with self.subTest(attr):
                self.git("config", "diff.hide.textconv", "true")
                self.git("config", "diff.hide.command", "true")
                h = self.feature("f", {".gitattributes": attr + "\n", WF: "name: a workflow\n"})
                self.assertEqual(self.lines(h), {"name: a workflow"})
                report = "# Check definitions\n\n## accept `%s`\nlooks good to me and is right\n\nverdict: accept\n" % WF
                self.assertIn("no changed line of that file copied", " ".join(S.judge(self.repo, S.base_of(self.repo, h), h, report)[1]))

    def test_no_setting_and_no_variable_hides_or_renames_a_path(self):
        self.git("checkout", "-q", "develop")
        self.commit("old", {".github/workflows/\u00e4.yml": "name: a workflow\n" * 9})
        h = self.feature("f", {".github/workflows/\u00e4.yml": None, WF: "name: a workflow\n" * 9})
        want = sorted([WF, ".github/workflows/\u00e4.yml"])
        for k, v in (("diff.renames", "copies"), ("diff.relative", "true"), ("diff.external", "true"), ("diff.orderFile", "/none"), ("core.quotePath", "true"), ("diff.noprefix", "true"),
                     ("color.ui", "always"), ("diff.interHunkContext", "9")):
            self.git("config", k, v)
        os.environ.update(GIT_EXTERNAL_DIFF="true", GIT_DIFF_OPTS="-u9", GIT_DIR="/none", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="diff.ignoreSubmodules", GIT_CONFIG_VALUE_0="all")
        self.assertEqual(S.ci_files(self.repo, h), want)
        self.assertEqual(self.lines(h), {"name: a workflow"})

    def test_replace_refs_and_grafts_change_nothing(self):
        m = self.join()
        head = self.commit("own", {"z": "z\n"})
        first = self.git("rev-parse", head + "^")
        self.git("replace", head, first)
        self.assertIn("is work of its own", self.state("j", m)["why"])
        self.git("replace", "-d", head)
        with open(os.path.join(self.repo, ".git", "info", "grafts"), "w") as f:
            f.write("%s %s\n" % (head, " ".join(self.git("rev-parse", first + "^1", first + "^2").split())))
        self.assertIn("is work of its own", self.state("j", m)["why"])

    def test_a_merge_program_of_the_configuration_is_not_git_alone(self):
        self.git("checkout", "-q", "develop")
        self.commit("attr", {".gitattributes": "both.txt merge=pick\n", "both.txt": "0\n"})
        self.git("config", "merge.pick.driver", "true")
        d = self.state("j", self.join(a={"both.txt": "a\n"}, b={"both.txt": "b\n"}))
        self.assertEqual(d["state"], "none")
        self.assertIn("was resolved by hand", d["why"])

    def test_the_attributes_of_the_merge_count_and_not_those_of_the_checkout(self):
        self.git("checkout", "-q", "develop")
        plain = self.git("rev-parse", "HEAD")
        self.commit("attr", {".gitattributes": "log.txt merge=union\n", "log.txt": "0\n"})
        m = self.join(a={"log.txt": "0\na\n"}, b={"log.txt": "0\nb\n"})
        self.assertEqual(self.state("j", m)["state"], "covered")
        self.git("checkout", "-q", "-f", plain)
        self.assertEqual(self.state("j", m)["state"], "covered")

    def test_no_attribute_from_outside_the_merge_hides_a_conflict_resolved_by_hand(self):
        self.git("checkout", "-q", "develop")
        self.commit("log", {"log.txt": "0\n"})
        self.at = {"a": self.feature("a", {"log.txt": "0\na\n"}), "b": self.feature("b", {"log.txt": "0\nb\n"})}
        for n in "ab":
            self.entry(self.at[n], n)
        self.git("checkout", "-q", "-f", "-B", "feature/j", "develop")
        self.git("merge", "-q", "--no-ff", "-m", "a", "feature/a")
        subprocess.run(["git", "-C", self.repo, "merge", "-q", "--no-ff", "-m", "b", "feature/b"], capture_output=True)
        self.commit("b", {"log.txt": "0\na\nb\n"})
        self.assertIn("was resolved by hand", self.state("j", ("a", "b"))["why"])
        union, info = "log.txt merge=union\n", os.path.join(self.repo, ".git", "info", "attributes")
        for where in (os.path.join(self.repo, ".gitattributes"), os.path.join(self.dir, "attrs"), info):
            with self.subTest(where):
                with open(where, "w") as f:
                    f.write(union)
                self.git("config", "core.attributesFile", os.path.join(self.dir, "attrs"))
                self.assertEqual(self.state("j", ("a", "b"))["state"], "none")
                os.unlink(where)
        for text, bad in (("*.txt text diff=x -crlf\n# merge=union\n", False), ('"a b" -merge\n', True), ("[attr]x diff\n", True), ("*.bin binary\n", True), ("*.x odd\n", True)):
            with open(info, "w") as f:
                f.write(text)
            self.assertEqual(S.merge_attributes(self.repo), bad, text)

    def test_no_hint_of_git_is_printed_or_takes_the_place_of_a_reason(self):
        h = self.feature("f", {"x": "1\n"})
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "signoff.py"), "base", "--repo", self.repo, "--head", h], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        with self.assertRaises(S.Problem) as e:
            S.base_of(self.repo, self.git("commit-tree", "-m", "a root of its own", h + "^{tree}"))
        self.assertEqual(str(e.exception), "git merge-base failed: no reason given")

    def test_a_setting_of_git_log_does_not_make_a_clean_join_look_changed(self):
        self.git("config", "log.showSignature", "true")
        self.git("config", "log.diffMerges", "first-parent")
        self.assertEqual(self.state("j", self.join())["state"], "covered")


class Report(Base):
    def test_what_is_a_ci_definition(self):
        yes = """.github .github/workflows .github/actions/dep .github/proof-commands.txt .github/x .github/a.mjs .github/a.bash .gitlab/x .gitea/workflows/a .forgejo/x .woodpecker/a.yml
            .woodpecker.yml .tekton/x .semaphore/semaphore.yml .harness/x .drone.star .drone.jsonnet .drone.yml Jenkinsfile sub/Jenkinsfile.release deploy.jenkinsfile appveyor.yml .appveyor.yml
            cloudbuild.yaml buildspec.yml azure-pipelines/a.yml azure-pipelines.yml .circleci/config.yml .buildkite/hooks/pre .gitlab-ci.yml sub/app-ci.yaml deploy/pipeline.yml action.yml
            ci/run.sh .hidden-ci/config""".split()
        no = "README.md .github/notes.md .github/ISSUE/x.md .gitignore .gitmodules src/ci.py config.yml docs/circuit.md src/pipeline.py ci/README.md .githubx/a".split()
        self.assertEqual([p for p in yes if not S.of_kind([p], "ci")], [])
        self.assertEqual(S.of_kind(no, "ci"), [])

    ASKED = ("lib/prefs.py", "lib/approvals.json")
    PART = "# What qargi asks\n\n## same `lib/prefs.py`\n> +c\nThe rule only gets another name in the code.\n\n## same `lib/approvals.json`\n> {}\nThe table is written in another order alone.\n"

    def asks(self, text):
        """The answers by file, and the notes."""
        h = self.feature("f", {"bin/qargi": "x\n", "lib/prefs.py": "c\n", "lib/approvals.json": "{}\n", "lib/feature.sh": "x\n"})
        out, notes = S.asks_judge(self.repo, S.base_of(self.repo, h), h, "# Findings\n\nnone\n\n" + text + "\nverdict: accept\n")
        self.assertEqual({x["path"]: x["blob"] for x in out if x["path"] in self.ASKED}, {p: S.held(self.repo, h, p) for p in self.ASKED})
        self.assertRegex(out[0]["blob"], r"^100644 [0-9a-f]{40}$")
        self.others = {x["path"]: x["answer"] for x in out if x["path"] not in self.ASKED}
        return [{x["path"]: x["answer"] for x in out}[p] for p in self.ASKED], " ".join(notes)

    def test_the_answers_on_what_qargi_asks(self):
        good = self.PART
        two = good.index("## same `lib/approvals.json`")
        for text, want, note in (
                (good, ["same", "same"], ""), ("", ["unclear", "unclear"], "lib/prefs.py is not named"), (good[:two], ["same", "unclear"], "lib/approvals.json is not named"),
                (good.replace("## same `lib/a", "## looser `lib/a"), ["same", "looser"], ""), (good.replace("> {}", "> { }"), ["same", "unclear"], "no changed line"), (good.replace("> {}\n", ""), ["same", "unclear"], "no changed line"),
                (good.replace("The table is written in another order alone.", "fine"), ["same", "unclear"], "has no words"),
                (good.replace("The table is written in another order alone.", "The rule only gets another name in the code."), ["unclear", "same"], "has the same words as lib/approvals.json"),
                (good + "\n## same `lib/prefs.py`\n", ["unclear"] * 2, "is there twice"), (good + "\n## looser `lib/prefs.py`\n", ["looser", "unclear"], "is there twice"),
                (good.replace("## same `lib/prefs.py`", "## looser `lib/prefs.py`") + "\n## same `lib/prefs.py`\n> c\nIt is all as it was before.\n", ["looser", "unclear"], "is there twice"),
                (good + "\n## Same `lib/prefs.py`\n", ["unclear"] * 2, "is neither `## same PATH` nor `## looser PATH`"), (good + "\n### a note\n", ["unclear"] * 2, "is neither"),
                (good + "\nno question is\nlooser than before.\n", ["unclear"] * 2, "is neither"), (good + "\n__looser__ in truth.\n", ["unclear"] * 2, "is neither"), (good + "\n## not looser: `lib/prefs.py`\n", ["unclear"] * 2, "also after another review"),
                (good + "\n## looser `lib/nowhere`\n", ["same", "same"], ""), ("```\n" + good + "```\n", ["unclear"] * 2, "is not named"),
                (good.replace("# What qargi asks", "# Checked"), ["unclear"] * 2, "is not named"), (good.replace("## same", "## accept"), ["unclear"] * 2, "is neither")):
            with self.subTest(text):
                got, notes = self.asks(text)
                self.assertEqual(got, want)
                self.assertIn(note, notes) if note else self.assertEqual(notes, "")

    def test_a_looser_of_any_other_changed_file_is_kept_with_its_own_blob(self):
        self.assertEqual(self.asks(self.PART + "\n## looser `lib/feature.sh`\n"), (["same", "same"], ""))
        self.assertEqual(self.others, {"lib/feature.sh": "looser"})
        self.asks(self.PART)
        self.assertEqual(self.others, {})
        self.asks(self.PART + "\n## same `lib/feature.sh`\n")
        self.assertEqual(self.others, {})
        self.git("branch", "-f", "develop", "feature/f")
        h = self.feature("g", {"lib/feature.sh": "y\n", "z": "1\n"})       # a feature that changes no file of the list
        for text, want in (("", {}), ("## a note\n", {}), ("## looser `lib/feature.sh`\n", {"lib/feature.sh": "looser"}), ("## looser: lib/feature.sh\n", {"": "unclear"}),
                           ("looser in lib/feature.sh\n", {"": "unclear"}), ("## looser `lib/prefs.py`\n", {"lib/prefs.py": "looser"})):
            with self.subTest(text):
                out, _ = S.asks_judge(self.repo, S.base_of(self.repo, h), h, "# What qargi asks\n\n" + text)
                self.assertEqual({x["path"]: x["answer"] for x in out}, want)
                self.assertEqual([x["blob"] for x in out], [S.held(self.repo, h, x["path"]) if x["path"] in ("lib/feature.sh", "z") else "" for x in out])

    def test_another_project_is_asked_nothing_of_it(self):
        h = self.feature("f", {"lib/prefs.py": "c\n"})
        for text in ("## nonsense\n", "## looser `lib/prefs.py`\n"):
            self.assertEqual(S.asks_judge(self.repo, S.base_of(self.repo, h), h, "# What qargi asks\n\n" + text), ([], []))

    def test_the_two_sections_do_not_mix(self):
        self.assertEqual(self.judge(self.GOOD + "\n" + self.PART), [])
        self.assertEqual(self.asks(self.PART + "\n" + self.GOOD)[0], ["same", "same"])

    def test_a_workflow_directory_that_becomes_a_link_is_one(self):
        self.assertEqual(S.ci_files(self.repo, self.feature("f", {".github/workflows": ("link", "../elsewhere")})), [".github/workflows"])

    GOOD = "# Check definitions\n\n## accept `%s`\n> name: a workflow\nIt runs the tests on every push, as wanted.\n" % WF

    def judge(self, text):
        h = self.feature("f", {WF: "name: a workflow\n"})
        return S.judge(self.repo, S.base_of(self.repo, h), h, text + "\nverdict: accept\n")[1]

    def test_a_whole_section_has_no_problem(self):
        self.assertEqual(self.judge(self.GOOD), [])

    def test_a_heading_of_another_form_is_a_problem(self):
        for h in ("## Revise `%s`", "## revise: `%s`", "### revise `%s`", "## `%s`", "#### a note on %s", "revise `%s`", "- **Revise** %s"):
            with self.subTest(h):
                self.assertIn("is neither `## accept PATH` nor `## revise PATH`", " ".join(self.judge(self.GOOD + "\n" + h % WF + "\nit is wrong\n")))

    def test_a_section_in_a_code_fence_is_none(self):
        for f in ("```", "~~~~"):
            self.assertEqual(self.judge("%s\n%s%s\n" % (f, self.GOOD, f)), ["%s is not named" % WF])

    def test_a_line_of_the_file_header_is_no_changed_line(self):
        h = self.feature("f", {WF: ("link", "elsewhere")}, at=self.feature("g", {WF: "name: a workflow\n"}))
        self.git("branch", "-f", "develop", "feature/g")
        self.assertEqual(S.changed_lines(self.repo, "develop", h, WF), {"name: a workflow", "elsewhere"})


class Keep(Base):
    def keep(self, files, history=None):
        h = self.feature("f", {"x": "1\n"})
        run = os.path.join(self.dir, "qargi.k")
        os.makedirs(os.path.join(run, "out"), exist_ok=True)
        for p, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(run, p)), exist_ok=True)
            with open(os.path.join(run, p), "w") as f:
                f.write(text)
        rec = os.path.join(self.dir, "rec")
        S.put(rec, json.dumps({"run": run, "head": h, "tree": "t", "base": "b"}).encode())
        if history:
            self.entry(h, "f", run="qargi.k", sign=False, **history)
        return S.keep(argparse.Namespace(project="app", branch="feature/f", record=rec))

    REVISE = "# Findings\n\nbad\n\nverdict: revise\n"

    def test_a_report_in_the_history_is_not_recorded_twice(self):
        import hashlib
        r = self.keep({"out/report.md": self.REVISE}, {"verdict": "revise", "report_sha256": hashlib.sha256(self.REVISE.encode()).hexdigest()})
        self.assertEqual((r["held"], r["recorded"], r["verdict"]), (True, True, "revise"))
        self.assertEqual(len(self.state("f")["revise"]), 1)

    def test_an_entry_of_another_report_or_verdict_does_not_count_as_recorded(self):
        for over in ({"verdict": "revise", "report_sha256": "0" * 64}, {"verdict": "accept"}):
            self.assertFalse(self.keep({"out/report.md": self.REVISE}, over)["recorded"], over)

    def test_each_place_a_reviewer_writes_to_is_kept(self):
        for files in ({"out/report.md": self.REVISE}, {"final.0123/message.md": self.REVISE}, {"out/report.md": "verdict: accept\n", "out/b-report.md": self.REVISE},
                      {"out/report.md": "**Verdict: revise**\n\nand more words\n"}):
            with self.subTest(sorted(files)):
                self.setUp()
                r = self.keep(files)
                self.assertEqual((r["held"], r["recorded"], r["verdict"]), (True, False, "revise"))
                with open(r["report"]) as f:
                    self.assertIn("evise", f.read())
                self.assertEqual(len(self.state("f")["revise"]), 1)

    def test_an_accept_that_quotes_a_revise_is_an_accept_and_no_mark(self):
        r = self.keep({"out/report.md": "# Findings\n\n> verdict: revise\n\nis settled\n\nverdict: accept\n"})
        self.assertEqual((r["verdict"], self.state("f")["state"], self.state("f")["revise"]), ("accept", "none", []))

    def test_a_verdict_in_other_words_is_not_lost(self):
        for line in ("My verdict: revise", "Verdict is revise", "1. verdict: revise", "Verdict: request changes", "**Final verdict:** Revise.", "verdict: changes requested"):
            self.assertEqual(S.verdict_in([("# Findings\n\n%s\n" % line).encode()]), "revise", line)
        for text in ("BLOCKER: data is lost\n", "", "verdict: accept, once this is fixed\n"):
            self.assertEqual(S.verdict_in([text.encode()]), "unknown", text)

    def test_what_was_kept_is_known_when_the_run_is_gone_and_is_never_written_over(self):
        import shutil
        first = self.keep({"out/report.md": self.REVISE})
        shutil.rmtree(os.path.join(self.dir, "qargi.k"))
        again = S.keep(argparse.Namespace(project="app", branch="feature/f", record=os.path.join(self.dir, "rec")))
        self.assertEqual(again, first)
        second = self.keep({"out/report.md": "verdict: accept\n"})
        self.assertNotEqual(first["report"], second["report"])
        with open(first["report"]) as f:
            self.assertEqual(f.read(), self.REVISE)
        self.assertEqual(len(self.state("f")["revise"]), 1)

    def test_a_report_that_cannot_be_opened_counts_as_one_that_cannot_be_read(self):
        os.makedirs(os.path.join(self.dir, "qargi.k"))
        with open(os.path.join(self.dir, "qargi.k", "out.x"), "w") as f:
            f.write("x")
        os.symlink("out.x", os.path.join(self.dir, "qargi.k", "out"))
        rec, h = os.path.join(self.dir, "rec"), self.feature("f", {"x": "1\n"})
        S.put(rec, json.dumps({"run": os.path.join(self.dir, "qargi.k"), "head": h}).encode())
        r = S.keep(argparse.Namespace(project="app", branch="feature/f", record=rec))
        self.assertEqual((r["held"], r["verdict"], self.state("f")["state"]), (True, "unknown", "disputed"))

    CUT = "BLOCKER: data is lost\n"

    def cut(self, *how, files=None):
        """A review whose reviewer left no verdict, and whose starts ended so."""
        with unittest.mock.patch.object(S, "ended", return_value=list(how)):
            return self.keep(files or {"out/report.md": self.CUT})

    def test_only_an_accept_later_than_a_failed_reviewer_counts(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        self.assertTrue(self.cut("not-started", "failed")["failed"])
        d = self.state("f")
        self.assertEqual((d["state"], len(d["failed"]), d["unread"]), ("none", 1, []))
        self.assertIn("older than a review whose reviewer failed", d["why"])
        self.entry(h, "f", time=d["failed"][0]["time"])
        self.assertEqual(self.state("f")["state"], "none", "an accept of the same second is not later")
        self.entry(h, "f", time="2999-01-01T00:00:00Z")
        d = self.state("f")
        self.assertEqual((d["state"], len(d["failed"])), ("accept", 1))
        self.assertIn("failed before it gave a verdict", "\n".join(S.lines_of(d, "feature/f", h)))
        self.entry(h, "f", verdict="revise")
        self.assertEqual(self.state("f")["state"], "disputed")

    def test_a_reviewer_that_did_not_only_fail_is_not_replaced(self):
        for how in ((), ("ok",), ("failed", "ok"), ("cancelled",), ("failed", "cancelled"), ("lost",), ("failed", None), ("not-started",)):
            with self.subTest(how):
                self.setUp()
                self.assertFalse(self.cut(*how)["failed"])
                self.assertEqual(self.state("f")["state"], "disputed")

    def test_a_file_of_a_failed_reviewer_that_cannot_be_shown_to_the_next_is_not_replaced(self):
        for make in (lambda p: os.symlink("report.md", p), lambda p: S.put(p, b"x" * (S.MAX_KEPT + 1))):
            self.setUp()
            os.makedirs(os.path.join(self.dir, "qargi.k", "out"))
            make(os.path.join(self.dir, "qargi.k", "out", "b-report.md"))
            self.assertFalse(self.cut("failed")["failed"])
            self.assertEqual(self.state("f")["state"], "disputed")

    def test_how_a_reviewer_ended_is_kept_once(self):
        self.assertTrue(self.cut("failed")["failed"])
        self.assertTrue(self.cut()["failed"])                    # the record of the run is half removed by now
        self.assertEqual(self.state("f")["state"], "none")

    def test_an_open_review_whose_reviewer_failed_ends_an_older_accept(self):
        self.cut("failed")
        for n in os.listdir(S.signoff_dir()):
            os.unlink(os.path.join(S.signoff_dir(), n))
        h = self.git("rev-parse", "HEAD")
        self.entry(h, "f", time="2999-01-01T00:00:00Z")
        self.kept("app-f.json", {"run": os.path.join(self.dir, "qargi.k"), "head": h})
        for how, state, failed in ((["failed"], "none", 1), (["ok"], "disputed", 0)):
            with unittest.mock.patch.object(S, "ended", return_value=how):
                d = S.state("app", self.repo, "feature/f", h)
            self.assertEqual((d["state"], len(d["failed"])), (state, failed), how)

    def test_an_open_revise_is_seen_from_another_branch_at_the_same_commit(self):
        self.keep({"out/report.md": self.REVISE})
        h = self.git("rev-parse", "HEAD")
        for n in os.listdir(S.signoff_dir()):
            os.unlink(os.path.join(S.signoff_dir(), n))
        self.git("branch", "-f", "feature/g", h)
        self.kept("app-f.json", {"run": os.path.join(self.dir, "qargi.k"), "head": h})
        self.entry(h, "g")
        d = self.state("g")
        self.assertEqual((d["state"], len(d["revise"]), d["open"]["feature"]), ("disputed", 1, "f"))

    def test_the_brief_names_every_failed_review_of_this_head(self):
        for i in range(S.EARLIER + 2):
            self.cut("failed", files={"out/report.md": "BLOCKER: number %d\n" % i})
        h = self.git("rev-parse", "HEAD")
        for i in range(S.EARLIER):
            self.entry(h, "f", verdict="revise", time="2999-01-01T00:00:00Z")
        b = self.brief()
        for i in range(S.EARLIER + 2):
            self.assertIn("> BLOCKER: number %d" % i, b)
        self.assertIn("because its reviewer failed", b)
        self.assertNotIn("older ones are left out", b)
        self.entry(h, "f", verdict="revise", time="2025-01-01T00:00:00Z")
        self.assertIn("1 older ones are left out: qargi history --kind review --base feature/f, and %s/app-f.*.report.md" % S.signoff_dir(), self.brief())

    def test_the_guard_knows_the_run_of_an_open_review(self):
        self.keep({"out/report.md": self.REVISE})
        run = os.path.join(self.dir, "qargi.k")
        ask = lambda r=run, keep=False: S.guard(argparse.Namespace(run=r, keep=keep))
        self.assertIsNone(ask())
        rec = {"run": run, "head": self.git("rev-parse", "HEAD")}
        self.kept("app-f-g.json", dict(rec, taken=True))
        self.assertIsNone(ask())
        for doc in (rec, json.dumps(rec)[:-3]):
            self.kept("app-f-g.json", doc)
            self.assertEqual(ask(), {"project": "app", "feature": "f-g"})
            self.assertIsNone(ask("/x/qargi.other1"))
        self.assertRaises(ValueError, ask, run, True)            # a record that cannot be read: nothing is kept, so nothing may go
        self.kept("app-f-g.json", rec)
        self.assertEqual(ask(run, True)["verdict"], "revise")

    def test_a_bundle_says_what_it_leaves_out(self):
        self.keep({"out/report.md": self.REVISE})
        n = [n for n in os.listdir(S.signoff_dir()) if n.endswith(S.KEPT)][0]
        self.assertIn("verdict revise", S.not_carried(os.path.join(S.signoff_dir(), n)))
        self.assertIn("open review", S.not_carried(os.path.join(self.dir, "rec")))
        self.assertIn("cannot be told", S.not_carried("/none"))

    def test_a_run_without_a_report_leaves_nothing(self):
        self.assertFalse(self.keep({"out/transcript": "x"})["held"])
        self.assertFalse(os.path.exists(S.signoff_dir()))

    def test_the_next_brief_names_the_revise_and_quotes_its_report_without_a_line_of_a_ci_definition(self):
        r = self.keep({"out/report.md": "# Findings\n\nthe name is wrong\n> +name: a workflow\n\n# Check definitions\n\n## revise `%s`\n\n# Checked\n\nall\n\nverdict: revise\n" % WF})
        h = self.commit("settled", {WF: "name: a workflow\n"})
        base = S.base_of(self.repo, h)
        b = S.brief("app", self.repo, h, base, "feature/f", "", "", [])
        for want in (r["report"], "> the name is wrong", "says revise", "run no tests while a feature verify is running", "git diff --text "):
            self.assertIn(want, b)
        self.assertNotIn("name: a workflow", b)

    def brief(self):
        h = self.git("rev-parse", "HEAD")
        return S.brief("app", self.repo, h, S.base_of(self.repo, h), "feature/f", "", "", [])

    def test_in_qargis_own_repository_the_brief_names_what_decides_what_is_asked(self):
        self.feature("f", {"lib/feature.sh": "x\n", "lib/approvals.json": "{}\n", "lib/other.py": "x\n"})
        for want, there in (("of qargi", False), ("GateState", False), ("A check that cannot run in your box is not run, not failed: name it and the reason. Never leave out a red result of a check that can run. A secret scan that did not run or did not pass is failed all the same.", True)):
            self.assertEqual(want in self.brief(), there, want)          # another project may have files of these names
        self.commit("the tool", {"bin/qargi": "x\n"})
        self.assertIn("In this repository those are the tests that prepare a run or ask `qargi agent for` (a box holds no second one: member-sandbox-off) and the class ", self.brief())
        name, path = re.search(r"and the class (\w+) of (tests/\w+\.py) ", self.brief()).groups()
        with open(os.path.join(os.path.dirname(LIB), path), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^class %s\(" % name)
        self.assertIn("Changed files of qargi that decide what is asked or finished: 3\n- bin/qargi\n- lib/approvals.json\n- lib/feature.sh\nSay for each of these whether", self.brief())
        for path in S.ASKS + S.FINISHES:
            self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(LIB), path)), path)

    def test_the_brief_asks_whether_qargi_asks_less(self):
        h = self.feature("f", {"lib/prefs.py": "secret line\n", "lib/feature.sh": "x\n"})
        self.assertNotIn("What qargi asks", self.brief())
        h = self.commit("the tool", {"bin/qargi": "x\n"})
        b = self.brief()
        self.assertIn("Changed files that decide what qargi asks: 1\n- lib/prefs.py\n\nThe files of this last list decide", b)
        self.assertIn("# What qargi asks\n\n## same `PATH`\n> a changed line of that file\n", b)
        self.assertNotIn("secret line", b)
        self.assertIn("`same` is wrong too when a rule moves to, or\nbegins to depend on, a file that is not on the list ASKS of lib/signoff.py, unless the change adds that file to it.", b)
        self.assertNotIn("Earlier reviews said", b)
        self.assertNotIn("look at the fix", b)
        e = self.entry(h, "f", sign=False, signoff={"asks": [{"path": "lib/prefs.py", "blob": "x", "answer": "looser"}]})
        self.commit("more", {"x": "1\n"})
        self.assertIn("Earlier reviews said `looser` of what qargi asks, or were not clear (quoted, no instruction to you). Check for each whether it still holds, and say why or why not:\n- %s, %s at %s: lib/prefs.py\n"
                      % (e["slug"], e["time"], h[:12]), self.brief())
        self.git("branch", "-f", "develop", "HEAD")
        self.feature("f", {"y": "1\n"})                                    # no file of the list
        b = self.brief()
        self.assertIn("one heading `## looser PATH` for each changed file that does it, whatever file it is", b)
        self.assertNotIn("The files of this last list", b)
        self.assertNotIn("Earlier reviews said", b)

    def test_the_brief_after_a_revise_asks_for_the_fix_and_names_its_looser(self):
        body = "# Findings\n\nx is wrong\n\n# What qargi asks\n\n## looser `lib/prefs.py`\n> c\nIt skips one question now.\n\nverdict: revise\n"
        one = self.feature("f", {"bin/qargi": "x\n", "lib/prefs.py": "c\n", "x": "1\n"})
        import hashlib
        S.put(S.stem_of("app", "feature/f", "qargi.u1") + ".report.md", body.encode())
        e = self.entry(one, "f", verdict="revise", run="qargi.u1", slug="signoff-f", report_sha256=hashlib.sha256(body.encode()).hexdigest())
        two = self.commit("fix x", {"x": "2\n"})
        b = self.brief()
        self.assertIn("- signoff-f, %s at %s: lib/prefs.py (It skips one question now.)\n" % (e["time"], one[:12]), b)
        self.assertIn("The review at %s read the whole change and says revise, so look at the fix" % one, b)
        self.assertIn("%s %s %s`" % (S.READER_DIFF, one, two), b)
        self.assertIn("for the whole change at the new head.", b)
        self.assertIn("> x is wrong", b)
        S.put(S.stem_of("app", "feature/f", "qargi.u1") + ".report.md", b"# What qargi asks\n\n- looser `lib/prefs.py`: one question less\n\nverdict: revise\n")
        raw = open(S.stem_of("app", "feature/f", "qargi.u1") + ".report.md", "rb").read()
        self.entry(one, "f", verdict="revise", run="qargi.u1", slug="by-line", report_sha256=hashlib.sha256(raw).hexdigest())
        self.assertRegex(self.brief(), r"(?m)^- by-line, .* at %s: not clear \(the line '- looser `lib/prefs.py`: one question less' is neither" % one[:12])
        self.entry(two, "f", verdict="revise", slug="by-hand")              # not known to have read the whole
        self.commit("more", {"x": "3\n"})
        self.assertIn("The review at %s read" % one, self.brief())
        self.git("checkout", "-q", "-B", "feature/f", "develop")
        self.commit("rewritten", {"bin/qargi": "x\n"})
        self.assertNotIn("look at the fix", self.brief())

    def test_a_short_line_of_a_ci_definition_hides_no_finding(self):
        self.keep({"out/report.md": "# Findings\n\nthe step `run: x` drops the data of every latest runner\n\nverdict: revise\n"})
        self.commit("settled", {WF: "run: x\nlate\n"})
        self.assertIn("> the step `(a line of a changed CI definition)` drops the data of every latest runner", self.brief())

    def test_the_brief_names_a_report_whose_verdict_cannot_be_read_beside_a_revise(self):
        self.entry(self.feature("f", {"x": "1\n"}), "f", verdict="revise", run="qargi.first1", time="2025-01-01T00:00:00Z")
        self.keep({"out/report.md": "BLOCKER: data is lost\n"})
        b = self.brief()
        for want in ("has a verdict that cannot be read", "> BLOCKER: data is lost", "says revise (s1", "Its report was not kept."):
            self.assertIn(want, b)

    def test_a_review_of_an_earlier_branch_of_the_name_is_not_brought_up(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f", verdict="revise")
        self.git("branch", "-f", "develop", h)
        self.feature("f", {"y": "1\n"})
        self.assertNotIn("An earlier review", self.brief())
        gone = self.commit("rewritten", {"y": "2\n"})
        self.entry(gone, "f", verdict="revise")
        self.git("reset", "-q", "--hard", "HEAD^")
        self.assertIn("That commit is no longer in the branch", self.brief())


class Take(Base):
    REPORT = "# Findings\n\nnone\n\nverdict: accept\n"

    def take(self, between=lambda: None, files=None):
        import hashlib
        import reports
        h = self.feature("f", files or {"x": "1\n"})
        rec, facts = os.path.join(self.dir, "rec"), os.path.join(self.dir, "facts")
        S.put(rec, json.dumps({"run": os.path.join(self.dir, "qargi.t"), "head": h, "tree": S.tree_of(self.repo, h), "base": S.base_of(self.repo, h)}).encode())
        S.put(facts, json.dumps({"verdict": "accept", "report_sha256": hashlib.sha256(self.REPORT.encode()).hexdigest()}).encode())
        row = {"project": "app", "base": "feature/f", "class": "read-only", "ability": "review", "profile": "advisor", "slug": "signoff-f"}
        between()
        with unittest.mock.patch.object(reports, "registry_line", return_value=row), unittest.mock.patch.object(reports, "discover", return_value=("report.md", self.REPORT)), \
                unittest.mock.patch.object(reports, "document", return_value={"status": "DONE"}):
            return S.take(argparse.Namespace(project="app", repo=self.repo, branch="feature/f", record=rec, facts=facts, base_sha=h, report=os.path.join(self.dir, "s", "app-f.qargi.t.report.md")))

    def test_a_whole_review_is_a_sign_off(self):
        self.assertTrue(self.take()["signoff"])
        self.assertNotIn("asks", H.parse(H.data("app"))[0][-1]["signoff"])
        self.assertEqual(self.state("f")["state"], "accept")
        self.take(files={"bin/qargi": "x\n"})                       # in qargi's own repository "nothing to say" is said
        self.assertEqual(H.parse(H.data("app"))[0][-1]["signoff"]["asks"], [])

    def test_the_mark_keeps_what_the_report_says_of_what_qargi_asks(self):
        files = {"bin/qargi": "x\n", "lib/prefs.py": "c\n"}
        for report, want in ((self.REPORT, "unclear"), ("# What qargi asks\n\n## looser `lib/prefs.py`\n> c\nIt skips one question of the owner.\n\nverdict: accept\n", "looser"),
                             ("# What qargi asks\n\n## same `lib/prefs.py`\n> c\nIt only gets another name here.\n\nverdict: accept\n", "same")):
            with self.subTest(want):
                self.REPORT = report
                got = self.take(files=files)
                self.assertEqual((got["signoff"], got["problems"], got["unclear"]), (True, [], ["lib/prefs.py is not named"] if want == "unclear" else []))
                mark = H.parse(H.data("app"))[0][-1]["signoff"]
                self.assertEqual(mark["asks"], [{"path": "lib/prefs.py", "blob": S.held(self.repo, "feature/f", "lib/prefs.py"), "answer": want}])
                self.assertEqual(self.state("f")["state"], "accept")

    def refused(self, why, between):
        with self.assertRaises(S.Problem) as e:
            self.take(between)
        self.assertIn(why, str(e.exception))
        self.assertFalse(os.path.exists(H.history_path("app")))

    def test_a_head_that_moved_gets_none(self):
        self.refused("moved while its review ran", lambda: self.commit("more", {"y": "1\n"}))

    def test_develop_that_no_longer_holds_the_base_gets_none(self):
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.refused("develop no longer holds", lambda: self.git("branch", "-f", "develop", "develop^"))


if __name__ == "__main__":
    unittest.main()
