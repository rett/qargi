#!/usr/bin/env python3
"""SECURITY.md: its five parts and its times, its links, and that each line of "What counts" names a promise a test checks. A new line
needs an entry in PROOF, so the list cannot grow past what is tested. Offline. Run: python3 tests/test_security_policy.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import os, re, subprocess, unittest

import test_docs_links as D

ROOT = D.ROOT
PAGE = os.path.join(ROOT, "SECURITY.md")

# the start of each line -> (test file, a case or words of it that check the promise)
PROOF = {
    "A way for an agent working on a task": [("tests/test_member_sandbox.py", '".ssh"'),
                                             ("tests/test_guard.py", "test_the_key_the_journals_and_the_held_chains_are_never_read")],
    "A way out of the sandbox": [("tests/test_gate_sandbox.py", "test_protected_and_shared_areas_are_hidden_private_ones_are_bound")],
    "A record that the independent verifier": [("tests/test_check_record_verifier.py", "def test_tampered"),
                                              ("tests/test_check_record_verifier.py", "def test_wrong_signer"),
                                              ("tests/test_check_record_verifier.py", "def test_subject_mismatch")],
    "A failed check that can be turned into a pass": [("tests/test_check_record.py", "def test_v12_fail_outranks")],
    "A change that needs a plan and an approval": [("tests/test_packs_link.sh", "apply refuses without the plan token"),
                                                   ("tests/test_project.sh", "project link: apply refuses without the plan token")],
    "A finding of the secret scan": [("tests/test_secret_scan.py", "test_the_repositorys_gitleaks_files_and_inline_allows_allow_nothing"),
                                     ("tests/test_secret_scan.py", "test_what_only_a_merge_commit_adds_is_scanned")],
    "The installer writing outside the paths `--dry-run` lists": [("tests/test_install_shows.sh", "lists exactly the paths"),
                                                          ("tests/test_install.sh", "files the install did not write are kept")],
}


def section(title):
    return D.read(PAGE).split("\n## %s\n" % title, 1)[1].split("\n## ", 1)[0]


class Policy(unittest.TestCase):
    def test_parts_and_times(self):
        self.assertEqual(re.findall(r"^## (.*)$", D.read(PAGE), re.M),
                         ["Reporting a problem", "What to expect", "Supported versions", "What counts", "Known limits, which are not reports"])
        for words in ("within 7 days", "within 30 days", "or 90 days"):
            self.assertIn(words, section("What to expect"))
        self.assertIn("Only the latest release", section("Supported versions"))

    def test_links_and_the_version_command(self):
        self.assertEqual(D.problems(PAGE, ROOT), [])
        self.assertIn("](SECURITY.md)", D.read(os.path.join(ROOT, "CONTRIBUTING.md")))
        self.assertIn("`qargi version`", D.read(PAGE))
        r = subprocess.run([os.path.join(ROOT, "bin", "qargi"), "version"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.split("\n")[0]), (0, D.read(os.path.join(ROOT, "VERSION")).strip()), r.stderr)

    def test_each_line_of_what_counts_is_checked_by_a_test(self):
        lines = [" ".join(x.split()) for x in re.split(r"^- ", section("What counts"), flags=re.M)[1:]]
        matched = [[k for k in PROOF if line.startswith(k)] for line in lines]
        self.assertEqual(sorted(k for m in matched for k in m), sorted(PROOF), "lines: %s" % lines)
        self.assertEqual([len(m) for m in matched], [1] * len(lines), "a line without a test: %s" % lines)
        for checks in PROOF.values():
            for path, words in checks:
                self.assertIn(words, D.read(os.path.join(ROOT, path)), path)


if __name__ == "__main__":
    unittest.main()
