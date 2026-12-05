#!/usr/bin/env python3
"""lib/skill_meta.py, the one strict reader of a skill's front matter: the fixtures of tests/fixtures/skill-meta/ (accept/ each passes, reject/ each
fails with its rule at its line), the cases written here (a tab, a control character, a line break other than LF, sizes, links), the staged
directory checked under the pack's name, every shipped SKILL.md of skills/ and packs/skills/ (argument-hint a NOTE), the command line (the text
lines, --json against the kind qargi-skill-check, the usage error) and, where PyYAML is importable, the values of every accepted file equal to
what it reads, also over generated values. Offline; a scratch home. Run: python3 tests/test_skill_meta.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import glob, json, os, random, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
FIX = os.path.join(ROOT, "tests", "fixtures", "skill-meta")
sys.path.insert(0, LIB)
import skill_meta as M  # noqa: E402

try:
    import yaml
except ImportError:      # the reference reader is optional: without it the comparisons skip
    yaml = None

PY = [sys.executable, "-B", "-I", os.path.join(LIB, "skill_meta.py")]

# Each refused fixture: the rule it fails with and the line of SKILL.md it names (None: about the whole file).
REJECT = {
    "alias": ("alias", 4),
    "anchor": ("anchor", 3),
    "body-only-description": ("empty-value", 3),
    "continued": ("continued", 4),
    "duplicate-key": ("duplicate-key", 4),
    "duplicate-metadata-key": ("duplicate-key", 6),
    "field-rule": ("field-rule", 3),
    "flow": ("flow", 4),
    "link-missing": ("link-missing", 6),
    "link-outside": ("link-outside", 6),
    "metadata-nested": ("nesting", 6),
    "name-mismatch": ("name-mismatch", 2),
    "nesting": ("nesting", 5),
    "no-front-matter": ("no-front-matter", 1),
    "plain-colon": ("plain-colon", 3),
    "plain-comment": ("plain-comment", 3),
    "quoted-unclosed": ("quoted-unclosed", 3),
    "tag": ("tag", 3),
    "typed-date": ("plain-typed", 4),
    "typed-number": ("plain-typed", 5),
    "typed-true": ("plain-typed", 3),
    "unclosed": ("unclosed", 1),
}


def fixtures(kind):
    return sorted(os.listdir(os.path.join(FIX, kind)))


def shipped():
    return sorted(glob.glob(os.path.join(glob.escape(ROOT), "skills", "*", "SKILL.md")) +
                  glob.glob(os.path.join(glob.escape(ROOT), "packs", "skills", "*", "SKILL.md")))


def fails(findings):
    return [(f["rule"], f["line"]) for f in findings if f["severity"] == "fail"]


def front_text(path):
    """The text between the two --- lines of a SKILL.md, as a reader of YAML is given it."""
    lines = open(path, encoding="utf-8").read().split("\n")
    end = lines.index("---", 1)
    return "".join(ln + "\n" for ln in lines[1:end])


def run(*args):
    p = subprocess.run(PY + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def skill(self, front, body="\n# Body\n", name="case", raw=None):
        d = os.path.join(self.tmp, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "wb") as f:
            f.write(raw if raw is not None else ("---\n" + front + "---\n" + body).encode("utf-8"))
        return d

    def front(self, text):
        """The values and the fail findings of a front matter TEXT given as its lines."""
        values, findings, _, _ = M.front_matter("---\n" + text + "---\n")
        return values, fails(findings)


class Fixtures(unittest.TestCase):
    def test_every_accepted_fixture_passes(self):
        names = fixtures("accept")
        self.assertGreaterEqual(len(names), 8)
        for n in names:
            found = M.check(os.path.join(FIX, "accept", n))
            self.assertEqual(fails(found), [], n)

    def test_every_refused_fixture_fails_with_its_rule_at_its_line(self):
        self.assertEqual(fixtures("reject"), sorted(REJECT))       # a fixture with no expectation, or an expectation with no fixture, fails
        for n, want in REJECT.items():
            got = fails(M.check(os.path.join(FIX, "reject", n)))
            self.assertIn(want, got, n)

    def test_the_acceptance_cases(self):
        def first(n):
            return fails(M.check(os.path.join(FIX, "reject", n)))[0]
        self.assertEqual(first("body-only-description"), ("empty-value", 3))      # description: with the text in the body only
        self.assertEqual(first("plain-colon"), ("plain-colon", 3))                # an unquoted ': ', with its line
        self.assertEqual(first("typed-true"), ("plain-typed", 3))                 # description: true
        self.assertEqual(first("duplicate-key"), ("duplicate-key", 4))
        self.assertEqual(first("anchor"), ("anchor", 3))
        self.assertEqual(fails(M.check(os.path.join(FIX, "accept", "quoted"))), [])   # the quoted ': ' passes

    def test_the_values_of_the_accepted_fixtures(self):
        v = M.front_matter(open(os.path.join(FIX, "accept", "quoted", "SKILL.md"), encoding="utf-8").read())[0]
        self.assertEqual(v["description"], 'Use when: a colon, a # hash and a "quote" are inside the quotes.')
        self.assertEqual(v["license"], "Free to share; it's quoted: once")
        self.assertEqual(v["compatibility"], "true")
        v = M.front_matter(open(os.path.join(FIX, "accept", "block-folded", "SKILL.md"), encoding="utf-8").read())[0]
        self.assertEqual(v["description"], "Folded lines are joined with one space,\na blank line stays a break,\n  and a more-indented line keeps its "
                                           "breaks.\nThe end.")
        v = M.front_matter(open(os.path.join(FIX, "accept", "metadata-map", "SKILL.md"), encoding="utf-8").read())[0]
        self.assertEqual(v["metadata"], {"author": "someone", "version": "1.0", "notes": "Kept\nas written.\n", "dotted.key": "plain text"})
        v = M.front_matter(open(os.path.join(FIX, "accept", "tools-list", "SKILL.md"), encoding="utf-8").read())[0]
        self.assertEqual(v["allowed-tools"], ["Read", "Bash(git status: *)", "Write"])

    def test_a_key_outside_the_portable_set_is_a_note(self):
        found = M.check(os.path.join(FIX, "accept", "note-key"))
        self.assertEqual([(f["severity"], f["rule"], f["line"]) for f in found],
                         [("note", "key-not-portable", 4), ("note", "key-not-portable", 5)])


class Stage(Scratch):
    def test_a_staged_directory_named_stage_passes_with_name(self):
        stage = os.path.join(self.tmp, "stage")
        shutil.copytree(os.path.join(FIX, "accept", "links"), stage)
        self.assertIn(("name-mismatch", 2), fails(M.check(stage)))          # without --name the directory's name is the pack's
        self.assertEqual(fails(M.check(stage, "links")), [])
        rc, out, _ = run("check", stage, "--name", "links")
        self.assertEqual((rc, out), (0, "skill links: 0 fail, 0 note\n"))
        rc, out, _ = run("check", stage)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL SKILL.md:2 [name-mismatch]", out)


class Shipped(unittest.TestCase):
    def test_every_shipped_skill_passes_and_argument_hint_is_a_note(self):
        files = shipped()
        self.assertEqual(len(files), 21)
        for f in files:
            d = os.path.dirname(f)
            found = M.check(d, os.path.basename(d))
            self.assertEqual(fails(found), [], f)
            notes = [(x["rule"], x["text"].split()[2]) for x in found if x["severity"] == "note"]
            lead = f.startswith(os.path.join(ROOT, "skills") + os.sep)
            self.assertEqual(notes, [("key-not-portable", "argument-hint")] if lead else [], f)     # lead skills carry argument-hint


class Generated(Scratch):
    def test_a_tab_fails(self):
        self.assertIn(("tab", 3), fails(M.check(self.skill("name: case\ndescription:\tA tab.\n"))))
        self.assertIn(("tab", 4), self.front("name: case\nmetadata:\n\ta: b\n")[1])
        self.assertIn(("tab", 3), self.front("name: case\ndescription: \"a\tb\"\n")[1])     # also inside quotes

    def test_characters_a_reader_cannot_share(self):
        self.assertIn(("control-char", 3), self.front("name: case\ndescription: a\x07b\n")[1])
        self.assertIn(("control-char", 3), self.front("name: case\ndescription: a\x7fb\n")[1])
        self.assertIn(("control-char", 3), self.front("name: case\ndescription: a\ufeffb\n")[1])
        self.assertIn(("line-break", 3), self.front("name: case\ndescription: a\rb\n")[1])
        self.assertIn(("line-break", 3), self.front("name: case\ndescription: a\u2028b\n")[1])
        self.assertIn(("line-break", 3), self.front("name: case\ndescription: a\x85b\n")[1])
        self.assertIn(("control-char", 3), self.front("name: case\ndescription: \"a\\x07b\"\n")[1])      # an escape gives one
        self.assertEqual(self.front("name: case\ndescription: \"a\\nb\\u00e9\"\n")[0]["description"], "a\nb\u00e9")
        self.assertIn(("no-front-matter", 1), fails(M.check(self.skill("", raw=b"---\r\nname: case\r\n---\r\n"))))
        self.assertIn(("encoding", 3), fails(M.check(self.skill("", raw=b"---\nname: case\ndescription: \xff\n---\n"))))

    def test_values_a_reader_types_must_be_quoted(self):
        for v in ("true", "False", "yes", "no", "on", "OFF", "y", "null", "~", "1", "-1", "+1", "1.5", ".5", "1e3", "0x1F", "0o17", "1_000",
                  ".inf", ".NaN", "12:30", "2026-12-05", "2026-12-05 10:00:00", "2026-12-05T10:00:00Z", "<<", "="):
            values, found = self.front("name: case\ndescription: %s\n" % v)
            self.assertTrue(found, v)
            self.assertNotIn("description", values, v)
            self.assertEqual(self.front("name: case\ndescription: \"%s\"\n" % v)[0]["description"], v)
        for v in ("1st place", "version 1.0", "2026 plans", "no more", "a ~ b", "C# code", "a:b", "Yes, and"):
            self.assertEqual(self.front("name: case\ndescription: %s\n" % v), ({"name": "case", "description": v}, []), v)

    def test_forms_outside_the_subset_fail(self):
        cases = {
            "name: case\ndescription: x\nname: case\n": ("duplicate-key", 4),
            "name: case\ndescription: [a, b]\n": ("flow", 3),
            "name: case\ndescription: {a: b}\n": ("flow", 3),
            "name: case\ndescription: |\n  a\nlicense: !x y\n": ("tag", 5),
            "name: case\ndescription: '- a'\nlicense: - a\n": ("nesting", 4),
            "name: case\ndescription:\n- a\n": ("nesting", 4),
            "name: case\ndescription: -a\n": ("indicator", 3),
            "name: case\ndescription: @a\n": ("indicator", 3),
            "name: case\ndescription: ends with:\n": ("plain-colon", 3),
            "name: case\ndescription: # a comment only\n": ("empty-value", 3),
            "name: case\ndescription: \"x\" y\n": ("quoted-trailing", 3),
            "name: case\ndescription: \"a \\q b\"\n": ("quoted-escape", 3),
            "name: case\ndescription: 'open\n": ("quoted-unclosed", 3),
            "name: case\ndescription: | # a comment\n  x\n": ("block-header", 3),
            "name: case\ndescription: |x\n  x\n": ("block-header", 3),
            "name: case\ndescription: x\n...\n": ("document-marker", 4),
            "name: case\ndescription: x\n--- \n": ("document-marker", 4),
            "%YAML 1.1\nname: case\n": ("directive", 2),
            "name: case\n\"description\": x\n": ("key-form", 3),
            "name: case\non: x\n": ("key-form", 3),
            "name: case\ndescription x\n": ("syntax", 3),
            "name: case\ndescription:x\n": ("syntax", 3),
            "name: case\nmetadata:\n  a: b\n   c: d\n": ("continued", 5),
            "name: case\nmetadata:\n    a: b\n  c: d\n": ("indent", 5),
            "name: case\nmetadata:\n  1: b\n": ("key-form", 4),
            "name: case\nmetadata:\n  a:\n": ("empty-value", 4),
            "name: case\nallowed-tools:\n  - a\n  b\n": ("syntax", 5),
            "name: case\nallowed-tools:\n  - a\n    b\n": ("continued", 5),
            "name: case\nallowed-tools:\n  - |\n    a\n": ("block-header", 4),
            "name: case\nallowed-tools:\n  -\n": ("empty-value", 4),
            "name: case\nallowed-tools:\n  - a: b\n": ("plain-colon", 4),
        }
        for text, want in cases.items():
            self.assertIn(want, self.front(text)[1], text)

    def test_the_values_are_checked(self):
        def rules(front, name="case"):
            return [r for r, _ in fails(M.check(self.skill(front, name=name), name))]
        self.assertEqual(rules("description: x\n"), ["name-missing"])
        self.assertEqual(rules("name: case\n"), ["description-missing"])
        self.assertEqual(rules("name: case\ndescription: \"  \"\n"), ["description-empty"])
        self.assertEqual(rules("name: case\ndescription: |\n"), ["description-empty"])
        self.assertEqual(rules("name: case\ndescription: %s\n" % ("x" * 1025)), ["description-long"])
        self.assertEqual(rules("name: case\ndescription: %s\n" % ("x" * 1024)), [])
        self.assertEqual(rules("name: Case\ndescription: x\n", "Case"), ["name-form"])
        self.assertEqual(rules("name: a--b\ndescription: x\n", "a--b"), ["name-form"])
        self.assertEqual(rules("name: %s\ndescription: x\n" % ("a" * 65), "a" * 65), ["name-form"])
        self.assertEqual(rules("name: case\ndescription: x\nmetadata: text\n"), ["metadata-form"])
        with open(M.RULES_FILE, encoding="utf-8") as f:     # a reserved word of the rules file in the name
            word = next(r["pattern"].split("|")[0] for r in json.load(f)["rules"] if r["field"] == "name" and "<" not in r["pattern"])
        self.assertEqual(rules("name: my-%s-skill\ndescription: x\n" % word, "my-%s-skill" % word), ["field-rule"])
        self.assertEqual(rules("name: case\ndescription: a < b and a <3\n"), [])         # a lone < is text

    def test_unreadable_rules_fail(self):
        self.addCleanup(setattr, M, "RULES_FILE", M.RULES_FILE)
        M.RULES_FILE = os.path.join(self.tmp, "missing.json")
        self.assertIn(("rules-unreadable", None), fails(M.check(self.skill("name: case\ndescription: x\n"))))

    def test_links_of_the_body(self):
        d = self.skill("name: case\ndescription: x\n", body="\n[abs](/etc/hosts)\n[up](../case/SKILL.md)\n[out](../other.md)\n")
        self.assertEqual(fails(M.check(d)), [("link-outside", 6), ("link-outside", 8)])
        open(os.path.join(self.tmp, "outside.md"), "w").close()
        os.symlink(self.tmp, os.path.join(d, "up"))
        d = self.skill("name: case\ndescription: x\n", body="\n[through a link](up/outside.md)\n[back in](up/case/SKILL.md)\n")
        self.assertEqual(fails(M.check(d)), [("link-outside", 6)])          # a symbolic link out of the pack is outside
        self.assertEqual(fails(M.check(os.path.join(FIX, "accept", "links"))), [])

    def test_size_limits(self):
        d = self.skill("name: case\ndescription: x\n")
        for k in range(M.MAX_FILES - 1):
            open(os.path.join(d, "f%d" % k), "w").close()
        with open(os.path.join(d, ".pack.json"), "w") as f:
            f.write("{}")                                   # qargi's own record is not counted
        self.assertEqual(fails(M.check(d)), [])
        open(os.path.join(d, "one-more"), "w").close()
        self.assertEqual(fails(M.check(d)), [("size", None)])
        d = self.skill("name: big\ndescription: x\n", name="big")
        with open(os.path.join(d, "blob"), "wb") as f:
            f.write(b"x" * M.MAX_BYTES)
        self.assertEqual(fails(M.check(d)), [("size", None)])

    def test_skill_md_must_be_a_regular_file(self):
        self.assertEqual(fails(M.check(os.path.join(self.tmp, "none"))), [("skill-md", None)])
        d = os.path.join(self.tmp, "linked")
        os.makedirs(d)
        os.symlink(os.path.join(FIX, "accept", "quoted", "SKILL.md"), os.path.join(d, "SKILL.md"))
        self.assertEqual(fails(M.check(d, "quoted")), [("skill-md", None)])


class CommandLine(Scratch):
    def test_text_lines_name_file_line_and_rule(self):
        rc, out, _ = run("check", os.path.join(FIX, "reject", "plain-colon"))
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("FAIL SKILL.md:3 [plain-colon] "), out)
        self.assertTrue(out.endswith("skill plain-colon: 1 fail, 0 note\n"), out)
        rc, out, _ = run("check", os.path.join(FIX, "accept", "note-key"))
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("NOTE SKILL.md:4 [key-not-portable] the key argument-hint "), out)

    def test_json_is_the_kind_skill_check(self):
        for d, name, ok in ((os.path.join(FIX, "reject", "plain-colon"), "plain-colon", False), (os.path.join(FIX, "accept", "note-key"), "note-key", True)):
            rc, out, _ = run("check", d, "--json")
            self.assertEqual(rc, 0 if ok else 1)
            doc = json.loads(out)
            self.assertEqual((doc["kind"], doc["name"], doc["ok"]), ("qargi-skill-check", name, ok))
            p = subprocess.run([sys.executable, "-B", "-I", os.path.join(LIB, "jsonkind.py"), "validate", "qargi-skill-check", "-"],
                               input=out, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_usage(self):
        for args in ((), ("lint", "x"), ("check",), ("check", "a", "b"), ("check", "a", "--bogus"), ("check", "a", "--name", "")):
            rc, out, err = run(*args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertIn("usage: skill_meta.py check DIR", err)


@unittest.skipIf(yaml is None, "PyYAML (the reference reader make doctor lists) is not importable")
class Reference(unittest.TestCase):
    """An accepted front matter reads the same in the reference reader, value for value."""

    def same(self, text, label):
        values, findings, _, _ = M.front_matter("---\n" + text + "---\n")
        if fails(findings):
            return False
        self.assertEqual(values, yaml.safe_load(text) or {}, "%s: %r" % (label, text))
        return True

    def test_accepted_fixtures_and_shipped_skills(self):
        files = [os.path.join(FIX, "accept", n, "SKILL.md") for n in fixtures("accept")] + shipped()
        for f in files:
            self.assertTrue(self.same(front_text(f), f), f)

    def test_generated_values(self):
        rnd = random.Random(20261205)
        alpha = ["a", "b", " ", "  ", ":", "#", "-", "'", '"', "\\", "|", ">", "[", "]", "{", "}", ",", "&", "*", "!", "%", "@", "`", "?", "1",
                 "0", ".", "e", "~", "x", "n", "o", "t", "rue", "2001-12-14", "\\n", "\\x41", "''", "<<", "=", "\u00e9"]
        lines = ["", " ", "  ", "   ", "    ", "  a", "   b", "    c d", "  # x", "  - y", " z", "k2: v", "a"]
        heads = ["|", ">", "|-", ">+", "|+", ">-", "|2", ">1-", "|+2", ">3"]
        items = ["- a", "  - b", "- 'c: d'", "-", "- x y", "  c", "- 1", "-a", "  - '#'", "k: v"]
        accepted = 0
        for _ in range(4000):
            accepted += self.same("k: %s\n" % "".join(rnd.choice(alpha) for _ in range(rnd.randint(1, 6))), "plain")
            body = [rnd.choice(lines) for _ in range(rnd.randint(0, 6))]
            head = rnd.choice(heads)
            accepted += self.same("k: %s\n%s" % (head, "".join(ln + "\n" for ln in body)), "block")
            accepted += self.same("metadata:\n  m: %s\n%s" % (head, "".join(("  " + ln if ln else ln) + "\n" for ln in body)), "metadata block")
            accepted += self.same("allowed-tools:\n" + "".join(rnd.choice(items) + "\n" for _ in range(rnd.randint(1, 4))), "list")
        self.assertGreater(accepted, 4000)


if __name__ == "__main__":
    unittest.main()
