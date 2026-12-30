#!/usr/bin/env python3
"""README.md is the front page for a newcomer: short, without the words of tests/readme-terms.txt, its commands known and its links
resolving. tests/readme-old.txt holds what it said when it was longer: for each part the page that took it, a key sentence of that
page (= when the sentence is the part's own, ~ when the page says it in other words) and the part. Run: python3 tests/test_readme.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import os, re, unittest

import test_docs_links as DL
import test_start_pages as SP

MAX_LINES, MAX_WORDS = 50, 380
LINK_TARGET = re.compile(r"\]\([^)]*\)")


def used_terms(text, terms):
    """The words of TERMS that the visible text of TEXT holds, plurals included; a word in capitals counts only in capitals."""
    shown = " ".join(LINK_TARGET.sub("]", text).split())
    return [t for t in terms if re.search(r"(?<![\w-])%ss?(?![\w-])" % re.escape(t), shown, 0 if t.isupper() else re.I)]


def old_parts():
    """[(page, [(mark, sentence)], text)] of tests/readme-old.txt."""
    out = []
    for chunk in SP.read("tests/readme-old.txt").split("@@ ")[1:]:
        page, rest = chunk.split("\n", 1)
        lines = rest.split("\n")
        keys = []
        while lines[0][:2] in ("= ", "~ "):
            keys.append((lines[0][0], lines[0][2:]))
            del lines[0]
        out.append((page, keys, "\n".join(lines)))
    return out


def flat(text):
    return " ".join(text.split())


class FrontPage(unittest.TestCase):
    def test_it_is_short(self):
        text = SP.read("README.md")
        self.assertLessEqual(len(text.rstrip("\n").split("\n")), MAX_LINES)
        self.assertLessEqual(len(text.split()), MAX_WORDS)

    def test_no_word_a_newcomer_has_not_met(self):
        terms = SP.read("tests/readme-terms.txt").split("\n")
        self.assertEqual(used_terms(SP.read("README.md"), [t for t in terms if t]), [])

    def test_the_checker_of_words(self):
        terms = ["gate", "DONE", "plan token"]
        self.assertEqual(used_terms("Two Gates, a plan\ntoken and DONE.", terms), terms)
        self.assertEqual(used_terms("done, investigate [x](docs/gate.md)", terms), [])

    def test_every_command_is_known(self):
        found = SP.commands_of(SP.read("README.md"))
        self.assertTrue(found)
        for words in found:
            with self.subTest(" ".join(words)):
                self.assertIsNone(SP.unknown(words))

    def test_every_installer_option_is_known(self):
        text = SP.read("README.md")
        calls = re.findall(r"install\.sh((?: --[a-z-]+)+)", text)
        self.assertTrue(calls)
        known = set(re.findall(r"^\s*(--[a-z-]+)\)", SP.read("install.sh"), re.M))
        for flag in " ".join(calls).split():
            self.assertIn(flag, known)

    def test_every_link_resolves(self):
        self.assertEqual(DL.problems(os.path.join(SP.ROOT, "README.md"), SP.ROOT), [])


class WhatItSaidBefore(unittest.TestCase):
    def test_every_part_has_its_page(self):
        parts = old_parts()
        self.assertEqual(len(parts), 15)
        for page, keys, text in parts:
            target = flat(SP.read(page))
            self.assertTrue(keys, page)
            for mark, sentence in keys:
                with self.subTest(page=page, sentence=sentence):
                    self.assertIn(sentence, target)
                    if mark == "=":
                        self.assertIn(sentence, flat(text))


if __name__ == "__main__":
    unittest.main()
