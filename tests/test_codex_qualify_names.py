#!/usr/bin/env python3
"""No random part of a codex_qualify.py result may be flagged by the secret scan it runs on it, and a result whose scan did not complete is not kept."""
import hermetic
import json, os, random, re, secrets, signal, stat, string, sys, tempfile, tomllib, unittest
from unittest import mock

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


class Unscanned(unittest.TestCase):
    """OUT keeps the result only once its scan has completed; no client and no qargi starts, the harness's calls are answered here."""

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.shm = os.path.join(self.t, "hidden")
        os.mkdir(self.shm)
        self.scans = 0
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            self.addCleanup(signal.signal, s, signal.getsignal(s))
        self.defn = {"hidden": [self.shm], "command": "codex", "pin": "1.0.0", "version_argv": ["--version"]}
        rec = {"version": "codex-cli 1.0.0", "path": "/x/codex", "sha256": "0" * 64}
        for p in (mock.patch.dict(os.environ), mock.patch.object(Q, "say"), mock.patch.object(Q, "guard_definition"),
                  mock.patch.object(Q, "load_definition", return_value=self.defn), mock.patch.object(Q, "reading", return_value=rec),
                  mock.patch.object(Q, "resolve", return_value={}), mock.patch.object(Q, "probe_done", return_value="true"),
                  mock.patch.object(Q.Harness, "plan")):
            p.start()
            self.addCleanup(p.stop)

    def run_harness(self, scan, step_only=False, stop=None, left=()):
        def q(h, *args, ok=(0,), timeout=600):
            if args[0] == "secret-scan":
                self.scans += 1
                if isinstance(scan, Exception):
                    raise scan
                return scan
            return 0, json.dumps({"runs": [{"run": os.path.join(h.scratch, r)} for r in left]}) if "--json" in args else "", ""

        def step_zero(h):
            Q.write_file(os.path.join(h.out, "step-zero", "raw.txt"), "unscanned\n")

        def arms(h, _):
            Q.write_file(os.path.join(h.bundle, "raw.txt"), "unscanned\n")
            h.log("an attempt")
            if stop:
                raise stop
        with mock.patch.object(Q.Harness, "q", q), mock.patch.object(Q.Harness, "step_zero", step_zero), \
                mock.patch.object(Q.Harness, "qualify", arms):
            code = Q.qualify([] if step_only else ["B"], self.t, self.shm, False, step_only)
        return code, self.out()

    def out(self):
        out, = [os.path.join(self.t, d) for d in os.listdir(self.t) if d.startswith("result.")]
        names = sorted(os.listdir(out))
        verdict = None
        if "verdict.json" in names:
            with open(os.path.join(out, "verdict.json")) as f:
                verdict = json.load(f)["verdict"]
        return names, verdict

    def test_a_scan_that_does_not_complete_leaves_only_the_verdict(self):
        for scan, verdict in ((Q.Stop(1, "qargi secret-scan --tree did not end in 3600 seconds"), "stopped"),
                              (Q.Interrupted("SIGTERM"), "interrupted")):
            for step_only in (True, False):
                with self.subTest(verdict=verdict, step_only=step_only):
                    self.setUp()
                    self.assertEqual(self.run_harness(scan, step_only), (1, (["verdict.json"], verdict)))
                    self.assertEqual(self.scans, 1)

    def test_the_result_of_a_stopped_qualification_goes_too(self):
        code, out = self.run_harness(Q.Stop(1, "no end"), stop=Q.Stop(1, "the member changed"))
        self.assertEqual((code, out, self.scans), (1, (["verdict.json"], "stopped"), 1))

    def test_a_completed_scan_keeps_the_result_or_its_own_verdict(self):
        code, (names, _) = self.run_harness((0, "secret-scan pass tree\n", ""), step_only=True)
        self.assertEqual((code, names), (0, ["step-zero"]))
        self.setUp()
        self.assertEqual(self.run_harness((1, "secret-scan fail tree\n", "")), (1, (["verdict.json"], "scan-failed")))

    def test_a_run_that_cannot_be_cleaned_does_not_keep_the_unscanned_result(self):
        code, out = self.run_harness(Q.Interrupted("SIGTERM"), left=["run.1"])
        self.assertEqual((code, out), (1, (["verdict.json"], "interrupted")))

    def test_recover_keeps_no_result_without_a_mark_of_the_scan(self):
        for mark, names in ((None, ["verdict.json"]), ("record.json", ["harness", "record.json"])):
            with self.subTest(mark=mark):
                self.setUp()
                h = Q.Harness(self.defn, self.t, self.shm)
                h.make_roots()
                Q.write_file(os.path.join(h.out, "harness", "log.txt"), "unscanned\n")
                if mark:
                    Q.write_json(os.path.join(h.out, mark), {})
                with mock.patch.object(Q.Harness, "q", lambda h, *a, **k: (0, '{"runs": []}' if "--json" in a else "", "")):
                    self.assertEqual(Q.recover(h.work, self.t), 0)
                self.assertEqual(self.out()[0], names)

    def test_the_pin_refusal_says_what_has_happened(self):
        self.defn["pin"] = "2.0.0"
        with self.assertRaises(Q.Stop) as first:
            Q.qualify(["B"], self.t, self.shm, False, False)
        self.assertIn("nothing was started", str(first.exception))
        with self.assertRaises(Q.Stop) as later:
            Q.Harness(self.defn, self.t, self.shm).client()
        self.assertNotIn("nothing was started", str(later.exception))
        self.assertIn("no further run is started", str(later.exception))


if __name__ == "__main__":
    unittest.main()
