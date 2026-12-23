#!/usr/bin/env python3
"""lib/release_pr.py, the GitHub evidence adapter of the release verbs, as a unit: repository() (which URLs name which github.com repository, and
which are no repository of the adapter) and checks() (the verdict of a `gh pr checks` answer from its rows and its exit status: a rejection, which was read and is no evidence of a pass, gives its
counts and its reason; `unreadable` gave nothing to read). The shell that
calls them is tested through the release tests; this file asserts what the two functions return and what the command line prints.
Offline; no project; no gh. Run: python3 tests/test_release_pr.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, os, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import release_pr as P  # noqa: E402


def unsupported(url):
    return "unsupported-" + hashlib.sha256(url.encode()).hexdigest()


class TheRepository(unittest.TestCase):
    def test_the_forms_of_github_com_give_one_lower_case_name(self):
        for url in ("https://github.com/acme/app", "https://GitHub.com/Acme/App.git/", "https://github.com/Acme/App", "https://github.com/acme/app.git",
                    "https://github.com/acme/app/", "HTTPS://GITHUB.COM/ACME/APP", "git@github.com:Acme/app", "git@github.com:acme/app.git",
                    "git@github.com:acme/app/", "ssh://git@github.com/acme/app", "ssh://git@github.com/Acme/App.git"):
            with self.subTest(url=url):
                self.assertEqual(P.repository(url), "github.com/acme/app")

    def test_a_name_keeps_its_dots_hyphens_and_digits_and_loses_one_dot_git(self):
        self.assertEqual(P.repository("https://github.com/Acme-Co/my_app.v2"), "github.com/acme-co/my_app.v2")
        self.assertEqual(P.repository("https://github.com/acme/app.git.git"), "github.com/acme/app.git")

    def test_another_host_a_longer_host_a_local_path_and_a_port_like_colon_are_unsupported(self):
        for url in ("https://github.com.example.net/acme/app", "https://example.net/acme/app", "https://gitlab.com/acme/app", "/srv/git/acme/app",
                    "../acme/app", "https://github.com:acme/app", "http://github.com/acme/app", "git://github.com/acme/app", "ssh://git@example.net/acme/app",
                    "git@example.net:acme/app", "https://user@github.com/acme/app", "https://github.com/acme", "https://github.com/acme/app/extra", "",
                    "https://github.com/acme/app\n", "https://github.com/ac me/app"):
            with self.subTest(url=url):
                answer = P.repository(url)
                self.assertEqual(answer, unsupported(url))
                self.assertTrue(answer.startswith("unsupported-"))
                self.assertNotIn("github", answer.split("-", 1)[1], "the answer does not show the URL, only its hash")
        self.assertNotEqual(unsupported("https://example.net/acme/app"), unsupported("https://example.net/acme/App"),
                            "each URL has its own scope, so an override for one is none for another")

    def test_a_name_that_is_only_dots_is_an_error_not_a_repository(self):
        for url in ("https://github.com/acme/.git", "https://github.com/acme/..", "https://github.com/acme/.", "git@github.com:acme/.git"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "invalid repository name"):
                P.repository(url)

    def test_the_command_prints_the_name_or_the_reason(self):
        def run(*args):
            return subprocess.run([sys.executable, "-B", "-I", os.path.join(LIB, "release_pr.py"), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True)
        r = run("repository", "git@github.com:Acme/App.git")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "github.com/acme/app\n", ""))
        r = run("repository", "https://example.net/acme/app")
        self.assertEqual((r.returncode, r.stdout), (0, unsupported("https://example.net/acme/app") + "\n"))
        r = run("repository", "https://github.com/acme/.git")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "invalid repository name\n", ""))
        self.assertEqual(run("nonsense").returncode, 2)


def row(name, bucket):
    return {"name": name, "bucket": bucket}


class TheChecks(unittest.TestCase):
    def verdict(self, rows, rc):
        """The first word of the answer: the verdict."""
        return P.checks(rows, rc).split("\n")[0].split(" ")[0]

    def test_the_verdict_from_the_rows_and_the_exit_status_of_gh(self):
        for name, rows, rc, want in (
                ("pass, and gh exited 1", [row("a", "pass")], "1", "rejected 1 0 0 the exit status 1 of gh does not fit the checks it lists\na: pass"),
                ("pass and fail, and gh exited 1", [row("a", "pass"), row("b", "fail")], "1", "failing 1 1 0\na: pass\nb: fail"),
                ("pass and cancel, and gh exited 1: a cancel is a failure", [row("a", "pass"), row("b", "cancel")], "1", "failing 1 1 0\na: pass\nb: fail"),
                ("skipping alone", [row("a", "skipping")], "0", "rejected 0 0 0 no check of the pull request passed\na: skipped"),
                ("pass and pending, and gh exited 0", [row("a", "pass"), row("b", "pending")], "0", "pending 1 0 1\na: pass\nb: pending"),
                ("pass and skipping, and gh exited 0", [row("a", "pass"), row("b", "skipping")], "0", "candidate 1 0 0\na: pass\nb: skipped"),
                ("pass, and gh exited 0", [row("a", "pass")], "0", "candidate 1 0 0\na: pass"),
                ("pass, and gh exited 8: pending checks it did not list", [row("a", "pass")], "8", "pending 1 0 0\na: pass"),
                ("pass and pending, and gh exited 8", [row("a", "pass"), row("b", "pending")], "8", "pending 1 0 1\na: pass\nb: pending"),
                ("pass and skipping, and gh exited 1", [row("a", "pass"), row("b", "skipping")], "1", "rejected 1 0 0 the exit status 1 of gh does not fit the checks it lists\na: pass\nb: skipped"),
                ("fail, and gh exited 0", [row("a", "fail")], "0", "failing 0 1 0\na: fail"),
                ("fail and pending, and gh exited 1", [row("a", "fail"), row("b", "pending")], "1", "failing 0 1 1\na: fail\nb: pending")):
            with self.subTest(name):
                self.assertEqual(P.checks(rows, rc), want)

    def test_an_exit_status_that_does_not_fit_the_rows_is_unreadable_or_rejected(self):
        for name, rows, rc, want in (
                ("an exit status that is not 0, 1 or 8", [row("a", "pass")], "2", "unreadable"),
                ("an exit status that is empty", [row("a", "pass")], "", "unreadable"),
                ("the rows are complete but gh exited 124", [row("a", "pass")], "124", "unreadable"),
                ("gh exited 124 with a failing row: it was read", [row("a", "pass"), row("b", "fail")], "124",
                 "rejected 1 1 0 the check list shows a failed or pending check"),
                ("gh exited 8 with a failing row", [row("a", "pass"), row("b", "fail")], "8", "rejected 1 1 0 the exit status 8 of gh does not fit the checks it lists"),
                ("gh exited 1 with a pending row and no failing one", [row("a", "pass"), row("b", "pending")], "1",
                 "rejected 1 0 1 the exit status 1 of gh does not fit the checks it lists")):
            with self.subTest(name):
                self.assertEqual(P.checks(rows, rc), want)

    def test_no_rows_are_nochecks_when_gh_succeeded_rejected_when_it_said_pending_and_unreadable_else(self):
        for rows in ([], None, {}, "none"):
            with self.subTest(rows=rows):
                self.assertEqual((P.checks(rows, "0"), P.checks(rows, "1"), P.checks(rows, "8")),
                                 ("nochecks", "unreadable", "rejected 0 0 0 gh says that checks are pending (exit 8), but lists none"))
                self.assertEqual(P.checks(rows, "2"), "unreadable")

    def test_a_row_that_is_not_a_check_is_an_error(self):
        for name, rows in (("a bucket that is not known", [row("a", "weird")]), ("no bucket", [{"name": "a"}]), ("no name", [{"bucket": "pass"}]),
                           ("a name that is not text", [row(1, "pass")]), ("a name of blanks", [row("  ", "pass")]),
                           ("a name with a control character", [row("a\x07b", "pass")]), ("a row that is not an object", ["pass"]),
                           ("a good row and a bad one", [row("a", "pass"), row("b", "weird")])):
            with self.subTest(name), self.assertRaises(ValueError):
                P.checks(rows, "0")

    def test_the_name_of_a_check_is_one_line_with_single_blanks(self):
        self.assertEqual(P.checks([row("  build \t (linux)\n", "pass")], "0"), "candidate 1 0 0\nbuild (linux): pass")

    def test_the_command_prints_the_answer_or_the_reason(self):
        def run(text, *args):
            return subprocess.run([sys.executable, "-B", "-I", os.path.join(LIB, "release_pr.py"), "checks", *args], input=text, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, universal_newlines=True)
        r = run('[{"name":"a","bucket":"pass"},{"name":"b","bucket":"skipping"}]', "0")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "candidate 1 0 0\na: pass\nb: skipped\n", ""))
        r = run('[{"name":"a","bucket":"weird"}]', "0")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, 'rejected 0 0 0 the check "a" has a result that qargi does not know\n', ""),
                         "a row with a result that is not known was read: a rejection with its reason, not an error")
        r = run('[{"name":"a","bucket":"pass","bucket":"pass"}]', "0")
        self.assertEqual((r.returncode, r.stdout), (1, "duplicate response field\n"), "an object with a field twice is no evidence")
        r = run('[{"name":"a","bucket":"pass","bucket":"fail"}]', "0")
        self.assertEqual((r.returncode, r.stdout),
                         (0, "rejected 0 0 0 the check list shows a failed or pending check, but it is cut off or mixed with other text\n"),
                         "an answer that is no evidence but shows a failed check is a rejection, never unreadable")
        r = run("not json", "8")
        self.assertEqual((r.returncode, r.stdout), (0, "rejected 0 0 0 gh says that checks are pending (exit 8), but its output is no check list\n"))
        r = run("[NaN]", "0")
        self.assertEqual((r.returncode, r.stdout), (1, "invalid JSON constant\n"))
        r = run("not json", "0")
        self.assertEqual((r.returncode, r.stdout), (1, "invalid response\n"), "a reason that is not a ValueError of the adapter is not shown")


if __name__ == "__main__":
    unittest.main()
