#!/usr/bin/env python3
"""What counts as the sign-off of a feature (lib/signoff.py), asked of a scratch repository and a written history: `state` for a plain feature and for a join (the
base the review began at, a revise beside an accept, a line that cannot be read, a CI definition two members changed), what counts as a CI definition, the check
of a report, what is kept of a run before it is dropped, and that no attribute, setting, replace ref or graft hides a change from it. The verb itself
is tests/test_feature_review.sh. Hermetic and fast. Run: python3 tests/test_signoff.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import argparse
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
sys.path.insert(0, LIB)
import history as H  # noqa: E402
import signoff as S  # noqa: E402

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
                          GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.net")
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
            if os.path.lexists(full):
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
        """The answer of the program itself, as another program reads it."""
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
        self.kept("app-f.qargi.k.kept.json", dict(doc, verdict="unknown"))
        self.assertEqual(self.state("f")["state"], "accept")
        self.kept("app-f.qargi.k.kept.json", doc)
        d = self.state("f")
        self.assertEqual((d["state"], d["revise"][0]["recorded"]), ("disputed", False))
        self.kept("app-f.qargi.k.kept.json", "{")
        self.assertEqual((self.state("f")["state"], self.state("f")["skipped"]), ("damaged", 1))

    def test_the_report_of_an_open_review_that_says_revise_counts_before_it_is_taken_in(self):
        h = self.feature("f", {"x": "1\n"})
        self.entry(h, "f")
        run = os.path.join(self.dir, "qargi.o")
        os.makedirs(os.path.join(run, "out"))
        self.kept("app-f.json", {"run": run, "head": h, "tree": "x", "base": "y"})
        d = self.state("f")
        self.assertEqual((d["state"], d["open"]), ("accept", {"run": run, "verdict": None}))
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


if __name__ == "__main__":
    unittest.main()
