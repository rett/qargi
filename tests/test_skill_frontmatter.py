#!/usr/bin/env python3
"""Every shipped SKILL.md, the member packs in packs/skills/ and the lead skills in skills/ alike, has a front matter the one strict reader
(lib/skill_meta.py) accepts under the skill's directory name: the portable subset of YAML (a value that holds ": " or " #", or that a full reader
would type, is quoted), the name of its directory, a description, and the rules of packs/skill-rules.json (no XML-like tag in a name or a
description, no reserved word in a name). A pack is also uploaded to a cloud agent, whose API refuses the reserved words in a description too.
A second, plain reading of the flat `key: value` lines stays beside the strict one, so that the two agree on what the files hold."""
import glob, json, os, re, shutil, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hermetic  # noqa: F401  (first: scrubs the caller's environment)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import skill_meta  # noqa: E402


def skill_files(root):
    return sorted(glob.glob(os.path.join(glob.escape(root), "packs", "skills", "*", "SKILL.md")) + glob.glob(os.path.join(glob.escape(root), "skills", "*", "SKILL.md")))


def strict_problems(root):
    """One line per failing finding of the strict reader over every skill under ROOT/packs/skills and ROOT/skills: `DIR: FILE line N [RULE] text`."""
    out = []
    for f in skill_files(root):
        d = os.path.dirname(f)
        for x in skill_meta.check(d, os.path.basename(d)):
            if x["severity"] == "fail":
                out.append("%s: %s line %s [%s] %s" % (os.path.relpath(d, root), x["file"], x["line"], x["rule"], x["text"]))
    return out


def frontmatter(path):
    lines = open(path, encoding="utf-8").read().split("\n")
    assert lines[0] == "---", path
    end = lines.index("---", 1)
    return lines[1:end]


class Frontmatter(unittest.TestCase):
    def test_every_skill_passes_the_strict_reader_and_its_rules(self):
        self.assertTrue([f for f in skill_files(ROOT) if os.sep + "packs" + os.sep not in f], "no lead skill found under skills/")
        self.assertEqual(strict_problems(ROOT), [])

    def test_the_rules_reach_the_lead_skills(self):
        """A tag in the description of a lead skill (skills/) fails as it does in a pack, and so does a reserved word in its name."""
        d = tempfile.mkdtemp()
        try:
            for sub, name, desc in (("skills", "lead-skill", "Work on agent/<slug> from the base."), ("packs/skills", "member-pack", "Use for x."),
                                    ("skills", "claude-helper", "Use for x.")):
                os.makedirs(os.path.join(d, sub, name))
                with open(os.path.join(d, sub, name, "SKILL.md"), "w", encoding="utf-8") as f:
                    f.write("---\nname: %s\ndescription: %s\n---\nBody.\n" % (name, desc))
            self.assertEqual([re.sub(r"\] .*", "]", g) for g in strict_problems(d)],
                             ["skills/claude-helper: SKILL.md line 2 [field-rule]", "skills/lead-skill: SKILL.md line 3 [field-rule]"])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_every_skill_has_a_frontmatter_a_strict_reader_accepts(self):
        files = skill_files(ROOT)
        self.assertTrue(files)
        for f in files:
            keys = {}
            for line in frontmatter(f):
                k, _, v = line.partition(": ")
                self.assertTrue(k and (k.replace("-", "").replace("_", "").isalnum()) or line.startswith((" ", "-")), "%s: a line that is not key: value: %r" % (f, line))
                keys[k] = v
                if v[:1] in "\"'":
                    if v[0] == '"':
                        self.assertEqual(type(json.loads(v)), str, "%s: %s is not a YAML double-quoted string" % (f, k))
                    continue
                self.assertNotIn(": ", v, "%s: the unquoted %s holds ': ' (quote it)" % (f, k))
                self.assertNotIn(" #", v, "%s: the unquoted %s holds ' #' (quote it)" % (f, k))
            self.assertIn("name", keys, f)
            self.assertIn("description", keys, f)
            self.assertEqual(keys["name"], os.path.basename(os.path.dirname(f)), f)
            for k in ("name", "description"):     # every skill, lead skills too: the tag rule of packs/skill-rules.json, read plainly as well
                val = keys[k][1:-1] if keys[k][:1] == '"' else keys[k]
                self.assertIsNone(re.search(r"<[a-z/]", val, re.I), "%s: %s holds an XML-like tag (the skills API refuses it)" % (f, k))
            self.assertNotRegex(keys["name"].lower(), r"anthropic|claude", f)
            if os.sep + "packs" + os.sep in f:   # a pack is uploaded to a cloud agent: its description holds no reserved word either
                self.assertNotRegex(keys["description"].lower(), r"anthropic|claude", "%s: the description holds a reserved word (anthropic, claude)" % f)


if __name__ == "__main__":
    unittest.main()
