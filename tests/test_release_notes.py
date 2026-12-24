#!/usr/bin/env python3
"""lib/release_notes.py, the notes of a GitHub release made to fit the page: notes at or under the limit pass byte for byte; a longer
changelog section is shortened at an entry boundary, the "**Action" entries first and whole, a heading with no entry left dropped, a last line
with the count of what is not shown; characters, not bytes; the edge cases (an entry longer than the limit, action entries that alone exceed
it, a limit that cannot hold the notice); a section of a custom released-heading template; random sections never over the limit.
Offline; a scratch home. Run: python3 tests/test_release_notes.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import importlib.util, os, random, re, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RN = os.path.join(ROOT, "lib", "release_notes.py")
SECTION = os.path.join(ROOT, "lib", "changelog_section.sh")
URL = "https://example.test/acme/widget"


def entry(cat, i, size=60, extra=""):
    body = ("%s %d " % (cat, i)) * (size // 4 + 1)
    return "- %s%s\n" % (extra, body[:size])


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="rn.")

    def write(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return p

    def run_rn(self, *args):
        return subprocess.run([sys.executable, "-I", RN] + list(args), capture_output=True, text=True)

    def fit(self, text, limit, *extra, version="1.2.3"):
        src = self.write("in.md", text)
        out = os.path.join(self.d, "out.md")
        if os.path.exists(out):
            os.remove(out)
        r = self.run_rn("fit", src, out, "--version", version, "--limit", str(limit), *extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, "rb") as f:
            data = f.read()
        return r.stdout.split(), data.decode("utf-8")


class PassThrough(Base):
    def test_at_and_under_the_limit_the_notes_are_the_same_bytes(self):
        text = "### Fixed\r\n- caf\u00e9 \u2014 \u00fcber\n\n\n- two  \n"
        raw = text.encode("utf-8") + b"\xff trailing invalid byte\n"
        n = len(raw.decode("utf-8", "surrogateescape"))
        src = self.write("raw.md", raw)
        for limit in (n, n + 1, 125000):
            out = os.path.join(self.d, "o%d" % limit)
            r = self.run_rn("fit", src, out, "--version", "1.2.3", "--limit", str(limit))
            self.assertEqual((r.returncode, r.stdout.split()), (0, ["whole", str(limit), str(n)]), r.stderr)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), raw)

    def test_characters_not_bytes(self):
        # 100 characters, 97 of them of three bytes: 294 bytes; at a limit of 100 characters they pass whole
        text = "- " + "\u20ac" * 97 + "\n"
        self.assertEqual(len(text), 100)
        self.assertEqual(len(text.encode("utf-8")), 294)
        st, out = self.fit(text, 100)
        self.assertEqual(st, ["whole", "100", "100"])
        self.assertEqual(out, text)
        src = self.write("e.md", text)
        self.assertEqual(self.run_rn("size", src).stdout.split(), ["100", "125000"])

    def test_the_default_limit_is_that_of_github(self):
        r = self.run_rn("size", self.write("x.md", "x"))
        self.assertEqual(r.stdout.split(), ["1", "125000"])


class Shortened(Base):
    def section(self):
        text = "### Added\n"
        text += "".join(entry("added", i) for i in range(10))
        text += "\n### Changed\n- **Action for everyone:** do this first,\n  then that.\n"
        text += "".join(entry("changed", i) for i in range(10))
        text += "\n### Fixed\n" + "".join(entry("fixed", i) for i in range(10))
        return text

    def test_cut_after_the_last_whole_entry_that_fits(self):
        text = "### Added\n- one\n  a continuation line\n\n  ```\n  - not an item\n  # not a heading\n  ```\n" \
               + "".join(entry("added", i, 200) for i in range(30))
        st, out = self.fit(text, 2000, "--repo-url", URL)
        self.assertEqual(st[0], "shortened")
        self.assertLessEqual(len(out), 2000)
        self.assertEqual(int(st[2]), len(out))
        lines = out.splitlines()
        # the first entry is whole with its continuation and its fenced block
        self.assertIn("- one\n  a continuation line\n\n  ```\n  - not an item\n  # not a heading\n  ```\n", out)
        body = [l for l in lines if l.startswith("- added")]
        self.assertTrue(body)
        for l in body:                        # never cut inside one
            self.assertIn(l + "\n", text)
        shown, hidden, total = int(st[4]), int(st[5]), int(st[6])
        self.assertEqual((total, shown + hidden), (31, 31))
        self.assertEqual(shown, 1 + len(body))
        self.assertEqual(lines[-1], "%d of 31 entries are not shown here: see [CHANGELOG.md at 1.2.3](%s/blob/1.2.3/CHANGELOG.md)." % (hidden, URL))
        # the entries shown are the first ones, in order: the next one would not have fit
        self.assertEqual(body, [entry("added", i, 200).rstrip("\n") for i in range(len(body))])

    def test_the_paragraph_says_it_is_shortened_and_where_the_full_list_is(self):
        text = self.section()
        st, out = self.fit(text, 900, "--repo-url", URL + ".git/")
        first = out.split("\n\n")[0]
        self.assertEqual(first, "This list is shortened: a release page on GitHub holds at most 900 characters, and the changes of 1.2.3 take %d. "
                                "The full list is the section 1.2.3 of [CHANGELOG.md at 1.2.3](%s/blob/1.2.3/CHANGELOG.md)." % (len(text), URL))
        st, out = self.fit(text, 900)
        self.assertIn("The full list is the section 1.2.3 of `CHANGELOG.md` at the tag 1.2.3.", out)
        self.assertNotIn("](", out)
        st, out = self.fit(text, 900, "--repo-url", "https://user:secret@example.test/acme/widget?x=1#y", "--tag", "v1.2.3", "--file", "NEWS.md")
        self.assertIn("[NEWS.md at v1.2.3](https://example.test/acme/widget/blob/v1.2.3/NEWS.md)", out)
        self.assertNotIn("secret", out)
        # an address that is no https://SERVER/OWNER/REPO costs only the link: under the limit it is not read, over it the notes name the file
        # and the tag, with a warning
        for bad in ("http://example.test/a/b", "https://example.test/onlyone", "ssh://git@example.test/a/b", "git@example.test:a/b.git",
                    "https://example.test:x/a/b", "https://example.test:99999/a/b", "https://[::1/a/b"):
            st, out = self.fit(text, len(text), "--repo-url", bad)
            self.assertEqual((st[0], out), ("whole", text), bad)
            r = self.run_rn("fit", self.write("b.md", text), os.path.join(self.d, "b.out"), "--version", "1", "--limit", "900", "--repo-url", bad)
            self.assertEqual(r.returncode, 0, (bad, r.stderr))
            self.assertIn("--repo-url is not https://SERVER/OWNER/REPO", r.stderr)
            with open(os.path.join(self.d, "b.out"), encoding="utf-8") as f:
                got = f.read()
            self.assertIn("The full list is the section 1 of `CHANGELOG.md` at the tag 1.", got)
            self.assertNotIn("](", got)
            self.assertLessEqual(len(got), 900)

    def test_action_entries_first_whole_and_once(self):
        text = self.section()
        st, out = self.fit(text, 1200)
        parts = out.split("\n\n")
        self.assertEqual(parts[1], "### Action needed\n- **Action for everyone:** do this first,\n  then that.")
        self.assertEqual(out.count("**Action"), 1)
        self.assertTrue(parts[2].startswith("### Added\n- added 0"))
        self.assertLessEqual(len(out), 1200)

    def test_a_heading_with_no_entry_left_is_dropped(self):
        # Changed holds only the action entry (shown above), Empty holds nothing, Fixed is past the cut
        text = "### Added\n" + "".join(entry("added", i) for i in range(5)) + "\n### Changed\n- **Action: now.**\n\n### Empty\n\n### Fixed\n" \
               + "".join(entry("fixed", i, 300) for i in range(20))
        st, out = self.fit(text, 1200)
        heads = [l for l in out.splitlines() if l.startswith("#")]
        self.assertEqual(heads[:2], ["### Action needed", "### Added"])
        self.assertNotIn("### Changed", out)
        self.assertNotIn("### Empty", out)
        st, out = self.fit(text, 1000 + 5 * 63 + 300)
        self.assertNotIn("### Empty", out)
        self.assertIn("### Fixed\n- fixed 0", out)

    def test_one_entry_longer_than_the_limit(self):
        text = "### Fixed\n" + entry("huge", 0, 5000) + entry("small", 1)
        st, out = self.fit(text, 1000)
        self.assertLessEqual(len(out), 1000)
        self.assertNotIn("huge", out)
        self.assertNotIn("small", out)            # the cut is after the last whole entry that fits: none
        self.assertNotIn("### Fixed", out)
        self.assertEqual(st[4:], ["0", "2", "2"])
        self.assertTrue(out.endswith("2 of 2 entries are not shown here: see `CHANGELOG.md` at the tag 1.2.3.\n"))

    def test_action_entries_that_alone_exceed_the_limit(self):
        acts = "".join("- **Action %d:** %s\n" % (i, "x" * 300) for i in range(10))
        text = "### Changed\n" + acts + "".join(entry("changed", i) for i in range(5))
        st, out = self.fit(text, 1500)
        self.assertLessEqual(len(out), 1500)
        shown = re.findall(r"^- \*\*Action (\d+)", out, re.M)
        self.assertTrue(shown)
        self.assertEqual(shown, [str(i) for i in range(len(shown))])   # in order, while they fit
        self.assertNotIn("- changed", out)                              # no room left for the rest
        hidden = 15 - len(shown)
        self.assertEqual(st[4:], [str(len(shown)), str(hidden), "15"])
        self.assertIn("%d of 15 entries are not shown here, %d of them asking the reader to act:" % (hidden, 10 - len(shown)), out)
        # an action entry longer than the limit is not shown at all, and no empty heading stands for it
        text = "### Changed\n- **Action:** " + "y" * 3000 + "\n" + entry("changed", 0)
        st, out = self.fit(text, 1000)
        self.assertNotIn("Action needed", out)
        self.assertNotIn("y" * 10, out)
        self.assertIn("2 of 2 entries are not shown here, 1 of them asking the reader to act:", out)
        self.assertLessEqual(len(out), 1000)

    def test_every_entry_shown_and_the_rest_left_out_fills_the_page(self):
        # every entry fits but the prose of a trailing heading does not: the last line is then the one without counts, longer than the
        # counted one. A body that fills the room to the character still leaves the notes at or under the limit: swept over the size of the
        # last entry (in process, so that one case of each is exact), and through the command at the real limit
        spec = importlib.util.spec_from_file_location("release_notes", RN)
        rn = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rn)

        def section(n, size, last, prose):
            return "### Fixed\n" + "".join("- entry %d %s\n" % (i, "x" * (size + (last if i == n - 1 else 0))) for i in range(n)) \
                   + "### Notes\nThe notes of this release.\n" + "p" * prose + "\n"
        full = 0
        for limit, n, size, prose in ((552, 1, 0, 600), (1000, 1, 0, 1000), (1400, 3, 100, 1000)):
            for url in ("", URL):
                for last in range(limit):
                    text = section(n, size, last, prose)
                    try:
                        out, shown, hidden, total = rn.fit(text, "1.0.0", "1.0.0", url, "CHANGELOG.md", limit)
                    except ValueError:
                        continue
                    self.assertLessEqual(len(out), limit, (limit, last, url))
                    if hidden == 0:
                        self.assertIn("The rest of the section is not shown here", out)
                        self.assertNotIn("### Notes", out)
                        full += len(out) >= limit - 1
        self.assertGreater(full, 0)   # some case shows every entry, leaves the prose out and fills the page
        src = self.write("t.md", section(10, 12360, 928, 6000))
        out = os.path.join(self.d, "t.out")
        r = self.run_rn("fit", src, out, "--version", "1.0.0", "--repo-url", "https://github.com/o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split()[:2], ["shortened", "125000"])   # the last entry, which filled the page, now waits for the longer line
        with open(out, encoding="utf-8") as f:
            self.assertLessEqual(len(f.read()), 125000)

    def test_a_limit_that_cannot_hold_the_notice_is_refused(self):
        src = self.write("s.md", self.section())
        out = os.path.join(self.d, "small.out")
        r = self.run_rn("fit", src, out, "--version", "1.2.3", "--limit", "100")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot hold the notice", r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_characters_count_in_the_shortened_notes(self):
        text = "### Fixed\n" + "".join("- %d %s\n" % (i, "\u00e9" * 100) for i in range(40))
        st, out = self.fit(text, 2000)
        self.assertLessEqual(len(out), 2000)
        self.assertGreater(len(out.encode("utf-8")), 2000)   # counted as characters, more entries fit than bytes would allow
        self.assertEqual(int(st[2]), len(out))

    def test_numbered_entries_are_entries(self):
        text = "### Fixed\n" + "".join("%d. item %s\n" % (i, "z" * 80) for i in range(1, 30)) + "12. **Action:** last\n"
        st, out = self.fit(text, 1200)
        self.assertIn("### Action needed\n12. **Action:** last\n", out)
        self.assertEqual(st[6], "30")

    def test_a_section_of_a_custom_released_heading(self):
        log = "# Changes\n\n# 2.0.0 (2026-02-02)\n\n## Fixed\n" + "".join(entry("fixed", i) for i in range(30)) \
              + "\n## Security\n- **Action required:** rotate the keys.\n\n# 1.0.0 (2026-01-01)\n\n## Fixed\n- old\n"
        path = self.write("log.md", log)
        sect = subprocess.run(["bash", SECTION, "2.0.0", path, "# {version} ({date})"], capture_output=True, text=True, check=True).stdout
        self.assertTrue(sect.startswith("## Fixed\n"))
        st, out = self.fit(sect, 1200, version="2.0.0")
        self.assertIn("## Action needed\n- **Action required:** rotate the keys.\n", out)
        self.assertNotIn("## Security", out)
        self.assertNotIn("- old", out)
        self.assertLessEqual(len(out), 1200)


class Random(Base):
    def test_random_sections_are_never_over_the_limit_and_keep_entries_whole(self):
        rnd = random.Random(7)
        ran = 0
        for case in range(60):
            lines = []
            for h in range(rnd.randint(0, 4)):
                lines.append("#" * rnd.randint(2, 4) + " Head %d\n" % h)
                for e in range(rnd.randint(0, 12)):
                    act = "**Action %d-%d:** " % (h, e) if rnd.random() < 0.15 else ""
                    lines.append("- %s%d-%d %s\n" % (act, h, e, "\u00e4b" * rnd.randint(1, 400)))
                    if rnd.random() < 0.3:
                        lines.append("  continued %d-%d\n" % (h, e))
                lines.append("\n")
            text = "".join(lines) or "- only\n"
            limit = rnd.randint(500, 3000)
            src = self.write("r.md", text)
            out = os.path.join(self.d, "r.out")
            r = self.run_rn("fit", src, out, "--version", "9.9.9", "--limit", str(limit))
            if r.returncode == 2 and "cannot hold the notice" in r.stderr:
                continue
            self.assertEqual(r.returncode, 0, r.stderr)
            ran += 1
            with open(out, encoding="utf-8") as f:
                got = f.read()
            self.assertLessEqual(len(got), limit, case)
            # every entry shown is whole (with its continuation line when it has one)
            for m in re.finditer(r"^- (?:\*\*Action [^*]*\*\* )?(\d+-\d+) ", got, re.M):
                k = m.group(1)
                orig = re.search(r"^- .*?%s .*\n(  continued %s\n)?" % (re.escape(k), re.escape(k)), text, re.M).group(0)
                self.assertIn(orig.rstrip("\n"), got, case)
        self.assertGreater(ran, 50)


if __name__ == "__main__":
    unittest.main()
