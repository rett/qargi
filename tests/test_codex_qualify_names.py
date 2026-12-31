#!/usr/bin/env python3
"""No random part of a codex_qualify.py result may be flagged by the secret scan it runs on it."""
import hermetic
import json, os, random, re, secrets, stat, string, sys, tempfile, tomllib, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.join(ROOT, "tests", "live"))
import codex_qualify as Q
import run_evidence
import secret_scan

with open(os.path.join(ROOT, "lib", "secret-scan", "gitleaks.toml"), "rb") as _f:
    GENERIC = next(r for r in tomllib.load(_f)["rules"] if r["id"] == "generic-api-key")
PROBES = 1500
NAMES = 20000
ALNUM = string.ascii_letters + string.digits


def hexmax(n):
    digits = list("0123456789abcdef")
    random.shuffle(digits)
    return "".join(digits[:n])


def plan_output(project, name, skill_hash, token):
    return ("member skills for %s: false -> true\n" % project
            + "".join("  role %s: home/.codex/skills\n    %s %s (included: true)\n" % (role, name, skill_hash)
                      for role in ("build", "review", "test", "write"))
            + "plan token: %s   (apply with: --plan %s --approved \"<the user's go-ahead>\")\n" % (token, token))


def probe_lines(tag, work, run):
    p = Q.new_probe(tag)
    md = Q.skill_md(p["l1"], p["d"], p["l2"])
    desc = re.search(r"^description: (.*)$", md, re.M).group(1)
    catalog = ("<skills_instructions>\n### Skill roots\n- `r0` = `%s/home/.codex/skills`\n### Available skills\n- %s: %s (file: r0/%s/SKILL.md)\n"
               "</skills_instructions>" % (run, p["l1"], desc, p["l1"]))
    record = {k: p[k] for k in ("nonce", "l1", "d", "l2", "l3", "digest")}
    record.update(stated_path="r0/%s/SKILL.md" % p["l1"], catalog_entry={"name": p["l1"], "locator": "r0/%s/SKILL.md" % p["l1"]},
                  run={"dir": run, "identity": secrets.token_hex(16)}, delivered_root="%s/home/.codex/skills" % run)
    return [catalog, json.dumps([{"type": "input_text", "text": catalog}], indent=2), md, p["l3"], Q.task_text(p["nonce"]),
            json.dumps(record, sort_keys=True), json.dumps(record, sort_keys=True, indent=2),
            "printf %%s '%s:%s:%s:%s' | sha256sum" % (p["nonce"], p["l1"], p["l2"], p["l3"]),
            "listed: %s | r0/%s/SKILL.md | %s" % (p["l1"], p["l1"], p["d"]),
            "WORK=%s\nRUN=%s\nMEMBER_SKILLS_DIR=%s/home/.codex/skills" % (work, run, run)], p["l1"]


class Names(unittest.TestCase):
    def test_no_keyword_can_be_spelled(self):
        self.assertTrue(GENERIC["keywords"])
        for word in GENERIC["keywords"]:
            self.assertTrue(set(word.lower()) - set(Q.NAME_CHARS), "NAME_CHARS spells the keyword %r" % word)
        self.assertTrue(set(Q.NAME_CHARS) < set("abcdefghijklmnopqrstuvwxyz234567"))

    def test_drawn_names(self):
        names = [Q.new_name() for _ in range(NAMES)]
        for name in names:
            self.assertTrue(run_evidence.PROBE_NAME.fullmatch(name), name)
            self.assertFalse([w for w in GENERIC["keywords"] if w in name.lower()], name)
        self.assertEqual(len(set(names)), NAMES)

    def test_roots(self):
        parent = os.path.realpath(tempfile.mkdtemp())
        made = [Q.make_root(parent, prefix) for prefix in ("work.", "result.20261213T000000Z.", "qargi-qualify.") for _ in range(100)]
        self.assertEqual(len(set(made)), len(made))
        for path in made:
            base = os.path.basename(path)
            self.assertRegex(base, r"^(work|result\.20261213T000000Z|qargi-qualify)\.[%s]{8}$" % Q.NAME_CHARS)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o700)
            self.assertTrue(Q.made_here(path, parent, base.rsplit(".", 1)[0] + "."))

    def test_loggable(self):
        text = plan_output("qualifya1", Q.new_name(), hexmax(16), "0123456789ab")
        out = Q.loggable(text)
        self.assertIn("\nplan token 0123456789ab   (apply with: --plan 0123456789ab", out)
        self.assertEqual(out.replace("plan token 0123", "plan token: 0123"), text)
        self.assertEqual(Q.loggable("MEMBER_SKILLS=x:y\n  plan token: z\n"), "MEMBER_SKILLS=x:y\n  plan token: z\n")


class Scan(unittest.TestCase):
    def scan(self, d):
        empty = os.path.join(tempfile.mkdtemp(), "empty.allow")
        open(empty, "w").close()
        res = secret_scan.scan(ROOT, tree=d, allow_path=empty)
        self.assertIn(res.status, ("pass", "fail"), res.reason)
        self.assertTrue(res.status == "pass" or res.findings, "the scan did not run: %s" % res.reason)
        return res

    def test_harness_lines_pass(self):
        d = tempfile.mkdtemp()
        parent = os.path.realpath(tempfile.mkdtemp())
        h = Q.Harness({"hidden": []}, parent, parent)
        h.secret = d
        lines = []
        for i in range(PROBES):
            tag = "%s%d" % (random.choice("acbz"), i % 3 + 1)
            work = Q.make_root(parent, "work.")
            run = "%s/scratch/qargi.%s" % (work, "".join(random.choice(ALNUM) for _ in range(6)))
            more, l1 = probe_lines(tag, work, run)
            lines += more
            skill_hash = hexmax(16)
            h.log("qargi packs member-skills qualify%s --enable -> 0" % tag, plan_output("qualify" + tag, l1, skill_hash, hexmax(12)))
            h.log("qargi local run %s --dry-run --timeout 300 -> 0" % run, "RUNTIME=codex\nMEMBER_SKILLS=%s:%s\nHOME_DIR=%s/home/.codex\n"
                  % (l1, skill_hash, run))
        h.logf.close()
        with open(os.path.join(d, "lines.txt"), "w") as f:
            f.write("\n".join(lines) + "\n")
        with open(os.path.join(d, "log.txt")) as f:
            log = f.read()
        self.assertEqual(log.count("\nplan token "), PROBES)
        self.assertNotIn("plan token:", log)
        res = self.scan(d)
        self.assertEqual(res.status, "pass", "%s: %s" % (res.line(), ["%s:%d" % (x.file, x.line) for x in res.findings][:10]))

    def test_control_is_flagged(self):
        d = tempfile.mkdtemp()
        lines = []
        for word in GENERIC["keywords"]:
            # random letters before the word could spell a word the rule allows (pubkey, hotkey, rapid)
            name = "qprobe-" + "z" * (24 - len(word)) + word
            lines.append("MEMBER_SKILLS=%s:%s" % (name, hexmax(16)))
        for _ in range(len(GENERIC["keywords"])):
            lines.append(plan_output("qualifya1", Q.new_name(), hexmax(16), hexmax(12)).splitlines()[-1])
        with open(os.path.join(d, "control.txt"), "w") as f:
            f.write("\n".join(lines) + "\n")
        res = self.scan(d)
        self.assertEqual(sorted(x.line for x in res.findings), list(range(1, len(lines) + 1)), res.line())
        self.assertEqual({x.rule for x in res.findings}, {"generic-api-key"})


if __name__ == "__main__":
    unittest.main()
