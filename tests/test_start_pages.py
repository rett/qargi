#!/usr/bin/env python3
"""The pages of docs/start/: their sh blocks run in order in a copy of the repository with no qargi on PATH and print what the
page shows, their outside links are the ones listed here, and what they quote from files is what the files say.
Run: python3 tests/test_start_pages.py"""
import hermetic  # first: scrubs the caller's environment
import glob, json, os, re, shutil, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import commands as C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD_PAGE = "docs/start/check-a-record.md"
FIRST_PAGE, OWN_PAGE = "docs/start/first-task.md", "docs/start/own-repository.md"
# a new outside link is added here only after somebody read the page it names
LINKS = {
    FIRST_PAGE: set(),
    OWN_PAGE: set(),
    RECORD_PAGE: {
        "https://slsa.dev/spec/",
        "https://slsa.dev/spec/v1.2/build-provenance",
        "https://slsa.dev/spec/v1.2/verification_summary",
        "https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md",
        "https://github.com/in-toto/attestation/blob/main/spec/v1/digest_set.md",
        "https://github.com/in-toto/attestation/blob/main/spec/v1/envelope.md",
        "https://github.com/in-toto/attestation/blob/main/spec/predicates/test-result.md",
        "https://github.com/secure-systems-lab/dsse/blob/master/protocol.md",
    },
}
# the programs a page's blocks may call
TOOLS = ("sh", "git", "ssh-keygen", "env", "sed", "ls", "cat", "cp", "rm", "mkdir", "mktemp", "find", "dirname")
FENCE = re.compile(r"^```(\w*)\n(.*?)^```$", re.M | re.S)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def blocks(text):
    return [(m.group(1), m.group(2)) for m in FENCE.finditer(text)]


def steps(text):
    out = []
    for lang, body in blocks(text):
        if lang == "sh":
            out.append([body, ""])
        elif lang == "text" and out:
            out[-1][1] += body
    return out


def outside_links(text):
    prose = re.sub(r"(`+)(?:(?!\1).)+?\1", "", FENCE.sub("", text))
    return set(re.findall(r"https?://[^\s)>\]]+", prose))


def commands_of(text):
    """The words of every qargi command in the code blocks of sh and the code spans of TEXT."""
    code = [b for lang, b in blocks(text) if lang == "sh"]
    code += [m.group(2) for m in re.finditer(r"(`+)((?:(?!\1).)+?)\1", FENCE.sub("", text), re.S)]
    out = []
    for chunk in code:
        for m in re.finditer(r"(?<![\w./~-])qargi[ \n]+([^|&;)\n#`]+)", chunk):
            words = re.sub(r"\"[^\"]*\"|'[^']*'", "VALUE", m.group(1)).split()
            if words:
                out.append(words)
    return out


def unknown(words):
    """What lib/commands.py does not know of one command, or None."""
    entry = C.COMMANDS.get(words[0])
    if entry is None:
        return "no command " + words[0]
    flags = {o["flag"] for o in entry.get("opts", [])}
    if isinstance(entry.get("verbs"), dict) and len(words) > 1:
        if words[1] not in entry["verbs"]:
            return "no verb %s of %s" % (words[1], words[0])
        flags |= {o["flag"] for o in entry["verbs"][words[1]]["opts"]}
    if entry.get("global_opts", True):
        flags |= {o["flag"] for o in C.GLOBAL_OPTS}
    bad = [w for w in words[1:] if w.startswith("--") and w.split("=")[0] not in flags]
    return "no option %s of %s" % (bad[0], " ".join(words[:2])) if bad else None


def without_ids(text):
    return re.sub(r"\b[0-9a-f]{40,}\b", "ID", text)


def cut_like(out, shown):
    """OUT with a key fingerprint cut as SHOWN cuts it, when it begins as the shown one does."""
    for start in re.findall(r"SHA256:([A-Za-z0-9+/]+)\.\.\.", shown):
        rest = r"[A-Za-z0-9+/]{%d}(?![A-Za-z0-9+/])" % (43 - len(start))
        out = re.sub("SHA256:" + re.escape(start) + rest, "SHA256:%s..." % start, out)
    return out


def sh(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw).stdout


class Scratch:
    def __init__(self):
        self.dir = tempfile.mkdtemp()
        self.repo, self.path, self.tmp = (os.path.join(self.dir, n) for n in ("clone", "path", "tmp"))
        for d in (self.repo, self.path, self.tmp):
            os.mkdir(d)
        for rel in sh(["git", "-C", ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"]).split("\0"):
            src, dst = os.path.join(ROOT, rel), os.path.join(self.repo, rel)
            if rel and os.path.lexists(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst, follow_symlinks=False)
        for tool in TOOLS:
            os.symlink(shutil.which(tool), os.path.join(self.path, tool))
        os.symlink(sys.executable, os.path.join(self.path, "python3"))
        sh(["git", "init", "-q", self.repo])
        sh(["git", "-C", self.repo, "add", "-A", "-f"])
        sh(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "copy"])
        self.env = {"PATH": self.path, "HOME": os.environ["HOME"], "TMPDIR": self.tmp}

    def changes(self):
        return sh(["git", "-C", self.repo, "status", "--porcelain", "--ignored"])

    def run(self, bodies):
        """(exit status, output of each block) of the blocks run in one sh, stopping at the first failure."""
        script = "set -eu\nexec 2>&1\n" + "".join(b + "echo '@@end of block'\n" for b in bodies)
        p = subprocess.run(["sh", "-c", script], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=200)
        return p.returncode, p.stdout.split("@@end of block\n")


class Pages(unittest.TestCase):
    def test_every_page_is_listed(self):
        found = {os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(glob.escape(ROOT), "docs", "start", "*.md"))}
        self.assertEqual(found, set(LINKS))

    def test_outside_links_are_the_listed_ones(self):
        for page, want in LINKS.items():
            with self.subTest(page):
                self.assertEqual(outside_links(read(page)), want)


    def test_every_qargi_command_is_known(self):
        for page in (FIRST_PAGE, OWN_PAGE):
            found = commands_of(read(page))
            self.assertTrue(found, page)
            for words in found:
                with self.subTest(page=page, command=" ".join(words)):
                    self.assertIsNone(unknown(words))

    def test_the_checker_of_commands(self):
        self.assertEqual(commands_of('`qargi a --x "y z"` and\n```sh\nR=$(qargi b c | sed)\n```\n'), [["b", "c"], ["a", "--x", "VALUE"]])
        self.assertIsNone(unknown(["setup", "--agent", "codex"]))
        for words in (["nothing"], ["local", "walk"], ["local", "run", "--fast"], ["setup", "--fast"]):
            self.assertIsNotNone(unknown(words), words)


class FirstTask(unittest.TestCase):
    def test_the_output_of_qargi_try_is_the_golden_one(self):
        golden = read("tests/golden/try.txt")
        self.assertIn(golden, [b for lang, b in blocks(read(FIRST_PAGE)) if lang == "text"])


class CheckARecord(unittest.TestCase):
    def test_the_blocks_run_and_print_what_the_page_shows(self):
        work = Scratch()
        self.addCleanup(shutil.rmtree, work.dir)
        self.assertNotIn("qargi", os.listdir(work.path))
        page = steps(read(RECORD_PAGE))
        self.assertGreaterEqual(len(page), 6)
        rc, got = work.run([body for body, _ in page])
        self.assertEqual(rc, 0, "\n".join(got))
        for (body, want), out in zip(page, got):
            self.assertEqual(without_ids(cut_like(out, want)), without_ids(want), body)
        self.assertEqual(work.changes(), "", "the blocks changed the clone")
        self.assertEqual(os.listdir(work.tmp), [], "the blocks left temporary files")

    def test_no_command_holds_an_id(self):
        for body, _ in steps(read(RECORD_PAGE)):
            self.assertIsNone(re.search(r"[0-9a-f]{40}", body), body)

    def test_the_sample_is_the_passing_record(self):
        [sample] = [b for lang, b in blocks(read(RECORD_PAGE)) if lang == "json"]
        [path] = glob.glob(os.path.join(ROOT, "examples", "check-record", "records", "**", "*.pass.json"), recursive=True)
        with open(path, "rb") as f:
            self.shortens(json.loads(sample), json.load(f), "record")

    def shortens(self, short, full, where):
        """SHORT says what FULL says: a subset of its fields, a string that ends in ... a beginning of the value."""
        if isinstance(short, dict):
            for k, v in short.items():
                self.assertIn(k, full, where)
                self.shortens(v, full[k], where + "." + k)
        elif isinstance(short, list):
            self.assertEqual(len(short), len(full), where)
            for i, v in enumerate(short):
                self.shortens(v, full[i], "%s[%d]" % (where, i))
        elif isinstance(short, str) and short.endswith("..."):
            self.assertTrue(full.startswith(short[:-3]), "%s: the page has %s, the file %s" % (where, short, full))
        else:
            self.assertEqual(short, full, where)

    def test_what_the_page_says_of_the_verifier(self):
        source = read("tests/conformance/check-record/verify-record.py")
        said = int(re.search(r"about ([\d,]+) lines", read(RECORD_PAGE)).group(1).replace(",", ""))
        self.assertLess(abs(source.count("\n") - said), said / 10, "verify-record.py has %d lines" % source.count("\n"))
        for name in re.findall(r"^(?:import|from) (\w+)", source, re.M):
            self.assertIn(name, sys.stdlib_module_names)


if __name__ == "__main__":
    unittest.main()
