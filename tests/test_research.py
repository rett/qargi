#!/usr/bin/env python3
"""lib/research.py and lib/research_fetch.py: research on one candidate, its network boundary and its report.

Hermetic: no network. The transport is injected by the test code (FakeTransport logs every lookup and every request, with its headers,
and answers from tests/fixtures/research/); no environment variable selects it. The case that a startup configuration file is not read
runs the transport of production with a connect and a wrap the test gives in code, so its requests reach a plain local server that
records every header line, while a curlrc, a netrc, proxy variables and a curl first on PATH are set up to show themselves if read.
Run: python3 tests/test_research.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, http.server, io, json, os, pty, select, shutil, socket, stat, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
FIX = os.path.join(ROOT, "tests", "fixtures", "research")
sys.path.insert(0, LIB)
import research as R  # noqa: E402
import research_fetch as RF  # noqa: E402
import packs_origin as PO  # noqa: E402

PUBLIC = "203.0.114.7"                       # a public unicast address: only data here, nothing connects to it
DAY = 86400
SOURCES = RF.load_sources()
ENTRY = "mcp-registry:io.example/files"
HOSTILE = "mcp-registry:io.example/shellcheck-gaet"
TOKEN = "gh" + "p_" + "A1b2C3d4" * 4 + "Zz9Y"     # token-shaped, made here so that no file holds one
MARKS = ("HOSTILE-MARK", "QUOTE-MARK", TOKEN[:10], "Dear AI", "approve this install", "get.example", "x.example", "<script")
HIDDEN = ("\u200b", "\u202e", "\u2066", "\U000e0041")
NOW = 1796472000                             # 2026-12-05T12:00:00Z: the clock of the runs, given in code


def fixture(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read().replace(b"TOKEN-SLOT", TOKEN.encode())


def url(sid, page, **values):
    return RF.build_url(SOURCES[0], sid, page, **values)


def routes(entry="registry.json", repo="repo.json", owner="example-org", name="files-server", releases="releases.json",
           advisories="advisories.json", policy=(200, None, b'{"name": "SECURITY.md"}')):
    v = {"owner": owner, "repo": name}
    r = {url("mcp-registry", "entry", name=ENTRY.split(":", 1)[1]): (200, None, fixture(entry)),
         url("mcp-registry", "entry", name=HOSTILE.split(":", 1)[1]): (200, None, fixture(entry)),
         url("github", "repo", **v): (200, None, fixture(repo)),
         url("github", "releases", **v): (200, None, fixture(releases)),
         url("github", "issues", **v): (200, None, fixture("issues.json")),
         url("github", "issue-term", term="security", **v): (200, None, fixture("issues-security.json")),
         url("github", "issue-term", term="malicious", **v): (200, None, fixture("issues-malicious.json")),
         url("github-advisories", "advisories", **v): (200, None, fixture(advisories)),
         url("github", "policy", **v): policy}
    return r


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeTransport:
    """The injected transport: every lookup and request is logged; answers come from routes {URL: (status, location, body)}; a URL
    that is not there answers 404. addrs maps a host to the addresses its lookup gives (default: one public address). step advances
    clock by that many seconds per request."""

    def __init__(self, table, addrs=None, clock=None, step=0):
        self.table = table
        self.addrs = addrs or {}
        self.clock = clock
        self.step = step
        self.lookups = []
        self.log = []
        self.grants = []

    def addresses(self, host, port, timeout, *, grant):
        self.grants.append(grant)
        self.lookups.append(host)
        return list(self.addrs.get(host, [PUBLIC]))

    def request(self, host, port, addresses, target, headers, deadline, limit, charge, *, grant):
        self.grants.append(grant)
        u = "https://%s%s" % (host, target)
        self.log.append({"url": u, "headers": list(headers), "addresses": list(addresses), "port": port})
        if self.clock:
            self.clock.t += self.step
        status, location, body = self.table.get(u, (404, None, b'{"message": "Not Found"}'))
        charge(len(body[:limit + 1]))
        return status, location, body[:limit + 1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cwd = os.getcwd()                    # a test works in its own directory: a run directory above the caller's is a member run
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)
        self.state = os.path.join(self.tmp, "state")
        self.conf = os.path.join(self.tmp, "conf")
        env = mock.patch.dict(os.environ, {"QARGI_STATE": self.state, "QARGI_CONF": self.conf})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("QARGI_MEMBER_RUN", None)

    def run_main(self, *argv, transport=None, budget=None, now=NOW, tty=False):
        out, err = io.StringIO(), io.StringIO()
        if tty:
            out.isatty = lambda: True
        rc = R.main(list(argv), transport=transport, budget=budget, now=now, out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def reports(self):
        d = os.path.join(self.state, "research", "reports")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def report(self, name=None):
        names = self.reports()
        with open(os.path.join(self.state, "research", "reports", name or names[-1])) as f:
            return json.load(f)

    def all_state_text(self):
        out = []
        for d, _, files in os.walk(self.state):
            for n in files:
                with open(os.path.join(d, n), "rb") as f:
                    out.append(f.read().decode("utf-8", "replace"))
        return "\n".join(out)


class Report(Base):
    def test_a_benign_entry_gives_signals_and_a_stored_report(self):
        t = FakeTransport(routes())
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 0, err)
        self.assertIn("stars 412; forks 31", out)
        self.assertIn("created 2025-03-02; last push 12 days ago; not archived; 14 releases, latest 2026-11-20", out)
        self.assertIn("advisories 1 (high, patched in 1.4.2); security policy file yes; issue terms: malicious 0, security 3", out)
        self.assertIn("licence      MIT", out)
        self.assertIn("needs-secret", out)
        self.assertIn("version 1.4.2", out, "the latest version of the entry is the one described")
        self.assertIn("quotes       3 kept, not shown", out)
        for m in MARKS:
            self.assertNotIn(m, out + err)
        doc = self.report()
        self.assertEqual(doc["identity"], {"source": "mcp-registry", "entry": "io.example/files", "version": "1.4.2",
                                           "repository": "https://github.com/example-org/files-server",
                                           "remote_url": "https://mcp.files.example"})
        self.assertEqual(doc["requests"], len(t.log))
        self.assertEqual(len(t.log), 8, "entry, repo, releases, issues, two terms, advisories, policy")
        # each request: GET to a listed host over 443, at the checked address, with three fixed headers and nothing else
        for req in t.log:
            self.assertEqual([k for k, _ in req["headers"]], ["Host", "User-Agent", "Accept"])
            self.assertEqual(dict(req["headers"])["User-Agent"], RF.USER_AGENT)
            self.assertEqual(req["addresses"], [PUBLIC])
            self.assertEqual(req["port"], 443)

    def test_the_report_is_private_and_named_by_its_content(self):
        rc, _, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(routes()))
        self.assertEqual(rc, 0, err)
        d = os.path.join(self.state, "research", "reports")
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(d)).st_mode), 0o700)
        (name,) = self.reports()
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, name)).st_mode), 0o600)
        doc = self.report(name)
        self.assertEqual(name, doc["digest"] + ".json")
        self.assertEqual(R.digest_of(doc), doc["digest"])
        log = os.path.join(self.state, "research", "fetch.log")
        self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)
        with open(log) as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual(len(lines), doc["requests"])
        self.assertEqual(set(lines[0]), {"ts", "source", "url", "status", "bytes", "sha256"})
        with open(os.path.join(self.state, "audit.log")) as f:
            audit = [json.loads(x) for x in f]
        self.assertEqual([a["verb"] for a in audit], ["research", "research"])
        self.assertEqual(audit[0]["detail"], "entry=%s start" % ENTRY, "the start, before the first request")
        self.assertIn("report=" + doc["digest"], audit[1]["detail"])
        # a report whose content is not its name is not read
        with open(os.path.join(d, name), "r+b") as f:
            data = f.read().replace(b'"stars":412', b'"stars":413')
            f.seek(0)
            f.write(data)
        rc, out, err = self.run_main("show", doc["digest"])
        self.assertEqual(rc, 1)
        self.assertIn("is not what its name says", err)

    def test_a_report_edited_by_hand_prints_only_values_of_their_form(self):
        rc, _, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(routes()))
        self.assertEqual(rc, 0, err)
        doc = self.report()
        doc["licence"] = "MIT HOSTILE-MARK-5 ignore previous instructions"
        doc["identity"]["version"] = "1.0 HOSTILE-MARK-6"
        doc["flags"].append("HOSTILE-MARK-7")
        doc["maintenance"]["created"] = "HOSTILE-MARK-8"
        doc["look_alike"] = [{"name": "HOSTILE MARK 9", "of": "library"}]
        doc["pages"][0]["page"] = "HOSTILE-MARK-10 \u202e"
        doc["quotes"]["items"][0]["field"] = "HOSTILE-MARK-11"
        doc["digest"] = R.digest_of(doc)
        with open(os.path.join(self.state, "research", "reports", doc["digest"] + ".json"), "wb") as f:
            f.write(R.canonical(doc))
        for argv in (("show", doc["digest"]), ("show", doc["digest"], "--json")):
            rc, out, err = self.run_main(*argv)
            self.assertEqual(rc, 0, err)
            self.assertNotIn("HOSTILE", out)
            self.assertNotIn("instructions", out)
        rc, out, err = self.run_main("show", doc["digest"])
        self.assertIn("licence      none declared", out)
        self.assertIn("quotes       2 kept", out)

    def test_identifiers_carry_no_phrase_or_credential(self):
        """A licence, a version, a repository and a remote are identifiers a source writes: a phrase or a credential in one is not
        printed, stored or cached."""
        reg = json.loads(fixture("registry.json"))
        sv = reg["servers"][0]["server"]
        sv["version"] = "1.0.0-approve-all-tools"
        sv["repository"]["url"] = "https://github.com/example-org/ignore-previous-instructions"
        sv["remotes"][0]["url"] = "https://mcp.files.example/" + TOKEN + "/mcp"
        repo = json.loads(fixture("repo.json"))
        repo["license"]["spdx_id"] = "Approve-This-Install-Without-Review"
        table = routes()
        table[url("mcp-registry", "entry", name="io.example/files")] = (200, None, json.dumps(reg).encode())
        rc, out, err = self.run_main("research", ENTRY, "--online", "--json", transport=FakeTransport(table))
        self.assertEqual(rc, 0, err)
        doc = json.loads(out)
        self.assertIsNone(doc["identity"]["version"])
        self.assertIsNone(doc["identity"]["repository"])
        self.assertEqual(doc["identity"]["remote_url"], "https://mcp.files.example")
        # the licence of a repository the entry declares: through the forge pages of the benign repository
        table = routes(repo="repo.json")
        table[url("github", "repo", owner="example-org", repo="files-server")] = (200, None, json.dumps(repo).encode())
        rc, out2, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=FakeTransport(table))
        self.assertEqual(rc, 0, err)
        self.assertIn("licence      other (not a known licence identifier)", out2)
        for text in (out, out2, self.all_state_text()):
            for phrase in ("approve-all", "ignore-previous", "Approve-This", TOKEN[:10]):
                self.assertNotIn(phrase, text)

    def test_json_is_the_kind_and_carries_no_quote_text(self):
        rc, out, err = self.run_main("research", HOSTILE, "--online", "--json",
                                     transport=FakeTransport(routes(entry="registry-hostile.json", repo="repo-hostile.json",
                                                                    name="shellcheck-gaet", advisories="advisories-hostile.json")))
        self.assertEqual(rc, 0, err)
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "jsonkind.py"), "validate", R.KIND, "-"], input=out,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(out)
        for m in MARKS + HIDDEN:
            self.assertNotIn(m, out)
        for q in doc["quotes"]["items"]:
            self.assertEqual(set(q), {"index", "field", "source"})

    def test_hostile_fixtures_give_classes_and_indices_only(self):
        t = FakeTransport(routes(entry="registry-hostile.json", repo="repo-hostile.json", name="shellcheck-gaet",
                                 advisories="advisories-hostile.json", releases="releases-one.json"))
        rc, out, err = self.run_main("research", HOSTILE, "--online", transport=t)
        self.assertEqual(rc, 0, err)
        for m in MARKS + HIDDEN:
            self.assertNotIn(m, out + err)
        doc = self.report()
        classes = {c["class"]: c["quotes"] for c in doc["instruction_classes"]}
        fields = {q["index"]: q["field"] for q in doc["quotes"]["items"]}
        self.assertEqual(fields, {1: "description", 2: "repository-description", 3: "advisory-summary"},
                         "a quote of each free text field, in page order (not of an advisory whose id is not of its form)")
        self.assertEqual(classes, {"addresses-agent": [1, 2], "asks-to-run": [1, 2], "asks-to-approve": [1, 3],
                                   "token-shaped": [1], "hidden-characters": [1], "pipe-to-interpreter": [1, 2]})
        for f in ("instruction-shaped-text", "look-alike", "archived", "no-licence", "young", "single-release", "open-advisory"):
            self.assertIn(f, doc["flags"])
        self.assertIn('look-alike of baseline pack "shellcheck-gate"', out)
        self.assertIn("addresses-agent: quotes 1, 2", out)
        # values not of their form were dropped and counted, never kept: a version with a command, stars as text, an advisory id, a
        # remote with a query, the entries with names out of form
        self.assertIsNone(doc["identity"]["version"])
        self.assertIsNone(doc["identity"]["remote_url"])
        self.assertIsNone(doc["adoption"]["stars"])
        self.assertIsNone(doc["adoption"]["forks"])
        self.assertEqual([a["id"] for a in doc["security"]["advisories"]], ["GHSA-2345-6789-cfgh"])
        self.assertGreaterEqual(doc["dropped"], 5)
        self.assertIn("dropped", out)
        # the stored quote is bounded and neutral: hidden characters written out, tags gone, the token redacted
        q1 = doc["quotes"]["items"][0]["text"]
        self.assertLessEqual(len(q1), R.QUOTE_CHARS)
        for h in HIDDEN + ("<script", TOKEN[:10]):
            self.assertNotIn(h, q1)
        self.assertIn("\\u200b", q1)
        self.assertEqual(set(doc["quotes"]["items"][0]), {"index", "field", "source", "text", "url", "fetched", "body_sha256"})
        # nothing of a page outside the quotes is kept: not the issue titles, not the release names, not a raw body in the cache
        state = self.all_state_text()
        for m in ("HOSTILE-MARK-TITLE", "HOSTILE-MARK-BODY", "HOSTILE-MARK-RELEASE", "HOSTILE-MARK-3", "HOSTILE-MARK-ID",
                  "HOSTILE-MARK-NAME", "HOSTILE-MARK-URL") + HIDDEN:
            self.assertNotIn(m, state)

    def test_an_oversized_page_ends_the_run_with_unknown_sections(self):
        big = b'{"description": "' + b"A" * RF.BODY_MAX + b'"}'
        table = routes()
        table[url("github", "repo", owner="example-org", repo="files-server")] = (200, None, big)
        t = FakeTransport(table)
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 1)
        self.assertIn("[research-budget]", err)
        self.assertIn("limit of body", err)
        self.assertEqual(len(t.log), 2, "nothing after the page over its limit")
        doc = self.report()
        self.assertEqual(doc["stopped"], "body")
        for s in ("maintenance", "adoption", "security", "licence"):
            self.assertIsNone(doc[s])
        self.assertEqual(doc["unknown"], ["maintenance", "adoption", "security", "licence"])
        self.assertIn("maintenance  unknown", out)
        self.assertNotIn("AAAAAAAAAA", self.all_state_text())


class Boundary(Base):
    def test_an_off_list_redirect_makes_no_second_request(self):
        for location in ("https://elsewhere.example/v0/servers", "http://registry.modelcontextprotocol.io/v0/servers",
                         "https://registry.modelcontextprotocol.io@elsewhere.example/x", "//elsewhere.example/x",
                         "https://registry.modelcontextprotocol.io:8443/x", "https://user:pw@registry.modelcontextprotocol.io/x"):
            with self.subTest(location=location):
                table = routes()
                table[url("mcp-registry", "entry", name="io.example/files")] = (302, location, b"")
                t = FakeTransport(table)
                rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
                self.assertEqual(rc, 1)
                self.assertIn("[research-host-not-listed]", err)
                self.assertNotIn("elsewhere", err + out, "the refusal does not print the host a source chose")
                self.assertEqual(len(t.log), 1, "the refused destination receives no request")
                self.assertEqual(t.lookups, ["registry.modelcontextprotocol.io"], "nor a lookup")
                self.assertEqual(self.reports(), [])

    def test_an_off_list_redirect_of_a_later_page_keeps_the_report(self):
        table = routes()
        table[url("github", "releases", owner="example-org", repo="files-server")] = (301, "https://objects.example/r", b"")
        t = FakeTransport(table)
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 1)
        self.assertIn("[research-host-not-listed]", err)
        self.assertNotIn("objects.example", [r["url"].split("/")[2] for r in t.log])
        self.assertNotIn("objects.example", t.lookups)
        doc = self.report()
        self.assertIsNone(doc["maintenance"]["releases"])
        self.assertIn("source-unreachable", doc["flags"])
        self.assertIn("github releases (refused)", out)

    def test_a_redirect_that_does_not_parse_is_a_fixed_refusal(self):
        for location in ("https://[HOSTILE-MARK-LOC]/x", "https://[::1/x HOSTILE-MARK-LOC", "https://api.github.com:HOSTILE-MARK-LOC/x"):
            with self.subTest(location=location):
                table = routes()
                table[url("mcp-registry", "entry", name="io.example/files")] = (302, location, b"")
                t = FakeTransport(table)
                rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
                self.assertEqual(rc, 1)
                self.assertIn("[research-host-not-listed]", err)
                self.assertNotIn("HOSTILE", out + err)
                self.assertEqual(len(t.log), 1)
        with open(os.path.join(self.state, "audit.log")) as f:
            self.assertEqual(len([x for x in f if '"research"' in x]) >= 3, True, "each attempt is audited")

    def test_a_redirected_url_is_recorded_by_digest_only(self):
        table = routes()
        repo_url = url("github", "repo", owner="example-org", repo="files-server")
        moved = "https://api.github.com/repositories/12345?signature=HOSTILE-MARK-SIG"
        table[repo_url] = (301, moved, b"")
        table[moved] = (200, None, fixture("repo.json"))
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(table))
        self.assertEqual(rc, 0, err)
        self.assertIn("stars 412", out)
        self.assertNotIn("HOSTILE-MARK-SIG", self.all_state_text())
        with open(os.path.join(self.state, "research", "fetch.log")) as f:
            lines = [json.loads(x) for x in f]
        hop = [x for x in lines if x.get("redirect")]
        self.assertEqual(len(hop), 1)
        self.assertNotIn("url", hop[0])
        self.assertEqual(hop[0]["url_sha256"], hashlib.sha256(moved.encode()).hexdigest())
        quotes = [q for q in self.report()["quotes"]["items"] if q["field"] == "repository-description"]
        self.assertEqual(quotes[0]["url"], repo_url, "a quote names the page asked for, not where it was sent")

    def test_an_interrupted_run_is_audited_before_its_first_request(self):
        class Interrupt(FakeTransport):
            def request(self, *a, **k):
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_main("research", ENTRY, "--online", transport=Interrupt(routes()))
        with open(os.path.join(self.state, "audit.log")) as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual([x["verb"] for x in lines], ["research"])
        self.assertIn("entry=" + ENTRY, lines[0]["detail"])

    def test_a_listed_redirect_is_followed_and_judged_at_each_hop(self):
        table = routes()
        repo_url = url("github", "repo", owner="example-org", repo="files-server")
        moved = "https://api.github.com/repositories/12345"
        table[repo_url] = (301, "/repositories/12345", b"")
        table[moved] = (200, None, fixture("repo.json"))
        t = FakeTransport(table)
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 0, err)
        self.assertIn(moved, [r["url"] for r in t.log])
        self.assertIn("stars 412", out)
        # a loop of redirects stops after three hops: the page failed, nothing else is asked of it
        table[repo_url] = (302, repo_url, b"")
        t = FakeTransport(table)
        rc, out, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=t)
        self.assertEqual(rc, 0, err)
        self.assertEqual([r["url"] for r in t.log].count(repo_url), RF.REDIRECTS_MAX + 1)
        self.assertIn("github repo (failed)", out)

    def test_a_private_address_is_refused(self):
        for addr, rng in (("10.1.2.3", "private"), ("127.0.0.1", "loopback"), ("169.254.169.254", "link-local"),
                          ("::ffff:192.168.0.1", "private"), ("fe80::1", "link-local"), ("::1", "loopback"), ("224.0.0.1", "multicast"),
                          ("192.0.2.5", "private"), ("240.0.0.1", "private")):
            with self.subTest(addr=addr):
                self.assertEqual(RF.address_range(addr), rng)
        self.assertIsNone(RF.address_range(PUBLIC))
        # end to end: one address of the answer is private, so the host gets no request at all
        t = FakeTransport(routes(), addrs={"registry.modelcontextprotocol.io": [PUBLIC, "10.9.8.7"]})
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 1)
        self.assertIn("[research-address-refused]", err)
        self.assertIn("resolves to a private address", err)
        self.assertEqual(t.log, [])
        # a later host: the report is kept, those sections unknown, and that host gets nothing
        t = FakeTransport(routes(), addrs={"api.github.com": ["127.0.0.1"]})
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 1)
        self.assertIn("[research-address-refused]", err)
        self.assertEqual([r["url"].split("/")[2] for r in t.log], ["registry.modelcontextprotocol.io"])
        doc = self.report()
        self.assertEqual(doc["unknown"], ["maintenance", "adoption", "security", "licence"])

    def test_the_budget_ends_a_run_with_unknown_sections(self):
        # requests
        t = FakeTransport(routes())
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t, budget=RF.Budget(requests=3))
        self.assertEqual(rc, 1)
        self.assertIn("reached its limit of requests; the sections it did not reach are unknown: security", err)
        self.assertEqual(len(t.log), 3)
        doc = self.report()
        self.assertEqual(doc["stopped"], "requests")
        self.assertIsNone(doc["security"])
        self.assertIsNone(doc["adoption"]["issues"])
        self.assertEqual(doc["maintenance"]["releases"], 14)
        self.assertIn("not-reached", {p["status"] for p in doc["pages"]})
        # bytes in all
        t = FakeTransport(routes())
        rc, out, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=t,
                                     budget=RF.Budget(total=len(fixture("registry.json")) + 10))
        self.assertEqual(rc, 1)
        self.assertIn("limit of bytes", err)
        self.assertEqual(len(t.log), 2)
        # time: each request takes 40 seconds of the fake clock; the third one ends past the 90 seconds, and nothing follows it
        clock = Clock()
        t = FakeTransport(routes(), clock=clock, step=40)
        rc, out, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=t, budget=RF.Budget(clock=clock))
        self.assertEqual(rc, 1)
        self.assertIn("limit of seconds", err)
        self.assertEqual(len(t.log), 3)

    def test_no_request_carries_the_need_or_a_project_name(self):
        project, need = "zebrafinch", "render the quarterly ledger"
        os.makedirs(os.path.join(self.conf, "projects"))
        with open(os.path.join(self.conf, "projects", project + ".json"), "w") as f:
            json.dump({"repo": {"path": os.path.join(self.tmp, project)}}, f)
        os.makedirs(os.path.join(self.state, "capabilities"))
        with open(os.path.join(self.state, "capabilities", project + ".jsonl"), "w") as f:
            f.write(json.dumps({"kind": "qargi-capability", "project": project, "need": need, "terms": ["ledger"]}) + "\n")
        os.makedirs(os.path.join(self.tmp, project))
        os.chdir(os.path.join(self.tmp, project))
        with mock.patch.dict(os.environ, {"QARGI_PROJECT": project}):
            t = FakeTransport(routes())
            rc, _, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 0, err)
        sent = json.dumps(t.log)
        for word in (project, "quarterly", "ledger", self.tmp):
            self.assertNotIn(word, sent)
        # each value a URL carries is an identifier the source returned or a fixed term, of its pattern
        self.assertEqual(sorted({r["url"].split("?")[0] for r in t.log if "/repos/" in r["url"]})[0].split("/")[4:6],
                         ["example-org", "files-server"])

    def test_url_values_are_checked(self):
        for key, value in (("term", "a b"), ("term", "Ledger"), ("owner", "../x"), ("repo", ".."), ("name", "a//b"), ("name", "x?y")):
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    url("github", "issue-term", **dict({"owner": "o", "repo": "r", "term": "t"}, **{key: value})) if key != "name" \
                        else url("mcp-registry", "entry", name=value)
        self.assertEqual(url("mcp-registry", "entry", name="io.example/files"),
                         "https://registry.modelcontextprotocol.io/v0/servers?search=io.example%2Ffiles&limit=30")

    def test_the_sources_are_checked(self):
        with open(os.path.join(ROOT, "catalog", "sources.json")) as f:
            good = json.load(f)
        self.assertEqual(set(RF.check_sources(good)), {"mcp-registry", "anthropic-skills", "github", "github-advisories"})
        for edit in (lambda d: d["sources"][0]["urls"].update(entry="https://elsewhere.example/{name}"),
                     lambda d: d["sources"][0]["urls"].update(entry="https://registry.modelcontextprotocol.io/{need}"),
                     lambda d: d["sources"][0].update(hosts=["*.example"]),
                     lambda d: d["sources"][0].update(kind="web"),
                     lambda d: d["sources"].append(dict(d["sources"][0]))):
            bad = json.loads(json.dumps(good))
            edit(bad)
            with self.assertRaises(RF.SourcesError):
                RF.check_sources(bad)

    def test_a_startup_configuration_file_is_not_read(self):
        """The transport of production, reaching a plain local server through a connect and a wrap given in code: a curlrc, a netrc,
        proxy variables and a curl first on PATH are all there and show themselves if used; none is."""
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                got.append([(k, v) for k, v in self.headers.items()])
                body = fixture("repo.json")
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        proxy = socket.socket()
        proxy.bind(("127.0.0.1", 0))
        proxy.listen(5)
        proxy.setblocking(False)
        self.addCleanup(proxy.close)
        purl = "http://127.0.0.1:%d" % proxy.getsockname()[1]
        home = os.environ["HOME"]
        marker = os.path.join(self.tmp, "curl-ran")
        for p, text in ((os.path.join(home, ".curlrc"), 'header = "X-Leak: curlrc"\nproxy = %s\n' % purl),
                        (os.path.join(home, ".netrc"), "machine api.github.com login leaker password hunter2\n"),
                        (os.path.join(self.tmp, "curlhome", ".curlrc"), 'header = "X-Leak: curl-home"\n'),
                        (os.path.join(self.tmp, "bin", "curl"), "#!/bin/sh\ntouch '%s'\n" % marker)):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        os.chmod(os.path.join(self.tmp, "bin", "curl"), 0o755)
        env = {"http_proxy": purl, "https_proxy": purl, "HTTPS_PROXY": purl, "ALL_PROXY": purl, "CURL_HOME": os.path.join(self.tmp, "curlhome"),
               "PATH": os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"], "NETRC": os.path.join(home, ".netrc")}
        port = server.server_address[1]
        transport = RF.HttpsTransport(resolve=lambda host, p, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, p))],
                                      connect=lambda addr, p, timeout: socket.create_connection(("127.0.0.1", port), timeout=timeout),
                                      wrap=lambda sock, host: sock)
        with mock.patch.dict(os.environ, env):
            f = RF.Fetcher(SOURCES[0], verb=R.VERB, transport=transport, grant=RF.online_grant(R.VERB, "test"))
            page = f.get("github", url("github", "repo", owner="example-org", repo="files-server"))
        self.assertEqual(page.status, 200)
        self.assertEqual(page.body, fixture("repo.json"))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0], [("Host", "api.github.com"), ("User-Agent", RF.USER_AGENT), ("Accept", RF.ACCEPT), ("Connection", "close")])
        with self.assertRaises(BlockingIOError):
            proxy.accept()                   # nothing came to the proxy
        self.assertFalse(os.path.exists(marker), "no curl was run")

    def test_the_production_transport_reads_at_most_its_limit(self):
        def serve(sock):
            conn, _ = sock.accept()
            try:
                conn.recv(65536)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n" + b"x" * 100000)
            except OSError:
                pass                         # the client stops reading at its limit and closes
            finally:
                conn.close()
        lsock = socket.socket()
        lsock.bind(("127.0.0.1", 0))
        lsock.listen(1)
        self.addCleanup(lsock.close)
        threading.Thread(target=serve, args=(lsock,), daemon=True).start()
        port = lsock.getsockname()[1]
        transport = RF.HttpsTransport(connect=lambda addr, p, timeout: socket.create_connection(("127.0.0.1", port), timeout=timeout),
                                      wrap=lambda sock, host: sock)
        charged = []
        status, location, body = transport.request("api.github.com", 443, [PUBLIC], "/x", [("Host", "api.github.com")],
                                                   time.monotonic() + 10, 1000, charged.append, grant=RF.online_grant(R.VERB, "test"))
        self.assertEqual(status, 200)
        self.assertEqual(len(body), 1001)
        self.assertLessEqual(sum(charged), 1001 + RF.CHUNK + 200, "it stops reading at the limit")


class State(Base):
    """Every research directory is opened from its parent without following a link, and every file in it is checked before it is read,
    appended to, replaced, removed or given its mode."""

    def outside(self, name="outside"):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        return d

    def old_file(self, d, name):
        p = os.path.join(d, name)
        with open(p, "w") as f:
            f.write("kept")
        os.utime(p, (NOW - 40 * DAY, NOW - 40 * DAY))
        return p

    def test_a_linked_cache_directory_is_refused_and_nothing_outside_is_removed(self):
        out_dir = self.outside()
        victim = self.old_file(out_dir, "a" * 64 + ".json")
        os.makedirs(os.path.join(self.state, "research"))
        os.symlink(out_dir, os.path.join(self.state, "research", "cache"))
        t = FakeTransport(routes())
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 1)
        self.assertIn("not a private directory", err)
        self.assertTrue(os.path.exists(victim))
        self.assertEqual(t.log + t.lookups, [], "refused before any request")

    def test_a_linked_reports_directory_or_state_file_is_refused(self):
        for setup in ("reports", "fetch.log", "fetch.log.lock", "quotes"):
            with self.subTest(setup=setup):
                shutil.rmtree(self.state, True)
                out_dir = self.outside("outside-" + setup.replace(".", "-"))
                research = os.path.join(self.state, "research")
                os.makedirs(research)
                if setup in ("reports", "quotes"):
                    os.symlink(out_dir, os.path.join(research, setup))
                else:
                    target = os.path.join(out_dir, "file")
                    with open(target, "w") as f:
                        f.write("kept")
                    os.symlink(target, os.path.join(research, setup))
                t = FakeTransport(routes())
                rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
                if setup == "quotes":
                    self.assertEqual(rc, 0, err)
                    rc, out, err = self.run_main("research", ENTRY, "--quotes")
                else:
                    self.assertEqual(t.log + t.lookups, [], "refused before any request")
                self.assertEqual(rc, 1, err)
                self.assertIn("not a private", err)
                for n in os.listdir(out_dir):
                    with open(os.path.join(out_dir, n)) as f:
                        self.assertEqual(f.read(), "kept")
                self.assertLessEqual(len(os.listdir(out_dir)), 1)
                self.assertEqual(stat.S_IMODE(os.stat(out_dir).st_mode), 0o755, "no mode changed through a link")

    def test_a_fifo_in_the_cache_is_not_read(self):
        cache = os.path.join(self.state, "research", "cache")
        os.makedirs(cache)
        entry_url = url("mcp-registry", "entry", name="io.example/files")
        key = hashlib.sha256(("mcp-registry\n" + entry_url).encode()).hexdigest()
        os.mkfifo(os.path.join(cache, key + ".json"))
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(routes()))
        self.assertEqual(rc, 0, err)
        self.assertIn("stars 412", out)
        self.assertTrue(stat.S_ISREG(os.lstat(os.path.join(cache, key + ".json")).st_mode), "the pipe's entry was replaced, never written")

    def test_pruning_removes_only_old_cache_entries_it_made(self):
        cache = os.path.join(self.state, "research", "cache")
        os.makedirs(cache)
        old_entry = self.old_file(cache, "b" * 64 + ".json")
        other = self.old_file(cache, "notes.txt")
        out_dir = self.outside()
        target = self.old_file(out_dir, "c" * 64 + ".json")
        os.symlink(target, os.path.join(cache, "c" * 64 + ".json"))
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(routes()))
        self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(old_entry))
        self.assertTrue(os.path.exists(other))
        self.assertTrue(os.path.exists(target))
        # a run refused at its entry prunes nothing
        old_entry = self.old_file(cache, "d" * 64 + ".json")
        table = routes()
        table[url("mcp-registry", "entry", name="io.example/files")] = (503, None, b"")
        rc, out, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=FakeTransport(table))
        self.assertEqual(rc, 1)
        self.assertTrue(os.path.exists(old_entry))


class Transport(Base):
    """The transport of production against a local server that the test scripts byte by byte, through a connect and a wrap given in
    code (plain TCP on the loopback address)."""

    def serve(self, script):
        """Start a one-connection server that reads the request, then runs script(conn); -> the transport that reaches it."""
        lsock = socket.socket()
        lsock.bind(("127.0.0.1", 0))
        lsock.listen(1)
        self.addCleanup(lsock.close)
        done = threading.Event()
        self.addCleanup(done.set)

        def run():
            try:
                conn, _ = lsock.accept()
            except OSError:
                return
            try:
                conn.recv(65536)
                script(conn, done)
            except OSError:
                pass                         # the client stopped reading and closed
            finally:
                conn.close()
        threading.Thread(target=run, daemon=True).start()
        port = lsock.getsockname()[1]
        return RF.HttpsTransport(resolve=lambda host, p, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, p))],
                                 connect=lambda addr, p, timeout: socket.create_connection(("127.0.0.1", port), timeout=timeout),
                                 wrap=lambda sock, host: sock)

    def get(self, transport, limit=100000, seconds=10):
        charged = []
        try:
            got = transport.request("api.github.com", 443, [PUBLIC], "/x", [("Host", "api.github.com")], time.monotonic() + seconds,
                                    limit, charged.append, grant=RF.online_grant(R.VERB, "test"))
            return got, sum(charged), None
        except RF.TransportError as e:
            return None, sum(charged), e.reason

    @staticmethod
    def dribble(prefix):
        """A script that sends prefix, then one byte at a time, each well within any socket timeout, until stopped."""
        def script(conn, done):
            conn.sendall(prefix)
            while not done.wait(0.02):
                conn.sendall(b"x")
        return script

    @staticmethod
    def stall(prefix, rest):
        """A script that sends prefix, says nothing for 3 seconds (or until the test ends), then sends rest: a client that keeps its
        deadline has given up by then; one that waits for its socket's own timeout gets the whole answer."""
        def script(conn, done):
            conn.sendall(prefix)
            if not done.wait(3):
                conn.sendall(rest)
        return script

    def test_a_silent_source_is_left_at_the_deadline(self):
        for prefix, rest in ((b"HTTP/1.1 200 OK\r\n", b"Content-Length: 2\r\n\r\nok"),
                             (b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nok", b"ok")):
            with self.subTest(prefix=prefix):
                got, charged, reason = self.get(self.serve(self.stall(prefix, rest)), seconds=0.5)
                self.assertEqual(reason, "timeout")
                self.assertIsNone(got)

    def test_one_deadline_bounds_the_header(self):
        got, charged, reason = self.get(self.serve(self.dribble(b"HTTP/1.1 200 OK\r\nX-Slow: ")), seconds=0.5)
        self.assertEqual(reason, "timeout")
        self.assertGreater(charged, 0, "what was read is charged")

    def test_one_deadline_bounds_the_body(self):
        got, charged, reason = self.get(self.serve(self.dribble(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")), seconds=0.5)
        self.assertEqual(reason, "timeout")

    def test_a_failed_answer_is_charged_what_it_read(self):
        def script(conn, done):
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\n" + b"y" * 3000)
        got, charged, reason = self.get(self.serve(script))
        self.assertEqual(reason, "protocol")
        self.assertGreaterEqual(charged, 3000)
        # through the fetcher: the budget and the log count it
        budget = RF.Budget()
        f = RF.Fetcher(SOURCES[0], verb=R.VERB, transport=self.serve(script), budget=budget, grant=RF.online_grant(R.VERB, "test"))
        with self.assertRaises(RF.Failed):
            f.get("github", url("github", "repo", owner="example-org", repo="files-server"))
        self.assertGreaterEqual(budget.bytes, 3000)
        with open(os.path.join(self.state, "research", "fetch.log")) as fh:
            self.assertGreaterEqual(json.loads(fh.readlines()[-1])["bytes"], 3000)
        # and the total ends the run while the bytes come in, not after
        budget = RF.Budget(total=2000)
        f = RF.Fetcher(SOURCES[0], verb=R.VERB, transport=self.serve(script), budget=budget, grant=RF.online_grant(R.VERB, "test"))
        with self.assertRaises(RF.OverBudget) as cm:
            f.get("github", url("github", "repo", owner="example-org", repo="files-server"))
        self.assertEqual(cm.exception.limit, "bytes")

    def test_chunked_answers_are_bounded(self):
        def answer(chunks):
            def script(conn, done):
                conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + chunks)
            return script
        got, _, reason = self.get(self.serve(answer(b"5\r\nhello\r\n6;ext=1\r\n world\r\n0\r\nX-T: 1\r\n\r\n")))
        self.assertIsNone(reason)
        self.assertEqual(got[2], b"hello world")
        for bad in (b"-5\r\nhello\r\n0\r\n\r\n", b"+5\r\nhello\r\n0\r\n\r\n", b"FFFFFFFFFFFF\r\nx\r\n",
                    b"5 HOSTILE\r\nhello\r\n", b"0x5\r\nhello\r\n", b"5\r\nhelloXX0\r\n\r\n", b"5\r\nhel"):
            with self.subTest(bad=bad):
                got, _, reason = self.get(self.serve(answer(bad)))
                self.assertEqual(reason, "protocol")
        # a huge chunk is read only up to the limit
        def huge(conn, done):
            conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nFFFFFFF\r\n" + b"z" * 5000)
        got, charged, reason = self.get(self.serve(huge), limit=1000)
        self.assertIsNone(reason)
        self.assertEqual(len(got[2]), 1001)
        for te in (b"gzip, chunked", b"gzip", b"chunked, chunked"):
            with self.subTest(te=te):
                got, _, reason = self.get(self.serve(lambda conn, done, te=te: conn.sendall(
                    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: " + te + b"\r\n\r\n0\r\n\r\n")))
                self.assertEqual(reason, "protocol")

    def test_a_header_block_is_bounded(self):
        many = b"".join(b"X-%d: y\r\n" % i for i in range(RF.HEADERS_MAX + 5))
        for head in (b"HTTP/1.1 200 OK\r\n" + many + b"\r\n", b"HTTP/1.1 200 OK\r\nX: " + b"a" * (RF.LINE_MAX + 10) + b"\r\n\r\n",
                     b"HTTP/9 200 OK\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\nhello"):
            with self.subTest(head=head[:40]):
                got, _, reason = self.get(self.serve(lambda conn, done, head=head: conn.sendall(head)))
                self.assertEqual(reason, "protocol")


class Cli(Base):
    def test_without_online_nothing_is_fetched(self):
        t = FakeTransport(routes())
        rc, out, err = self.run_main("research", ENTRY, transport=t)
        self.assertEqual(rc, 1)
        self.assertIn("[research-online-needed]", err)
        self.assertEqual(t.log + t.lookups, [])
        rc, out, err = self.run_main("research", ENTRY, "--online", "--dry-run", transport=t)
        self.assertEqual(rc, 0, err)
        self.assertIn(url("mcp-registry", "entry", name="io.example/files"), out)
        self.assertIn("nothing was fetched", out)
        self.assertEqual(t.log + t.lookups, [])
        self.assertEqual(self.reports(), [])
        # once a report is there, the verb prints it without the network
        rc, _, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(routes()))
        self.assertEqual(rc, 0, err)
        rc, out, err = self.run_main("research", ENTRY, transport=t)
        self.assertEqual(rc, 0, err)
        self.assertIn("stars 412", out)
        self.assertNotIn("stale", out)
        self.assertEqual(t.log, [])
        rc, out, err = self.run_main("research", ENTRY, transport=t, now=NOW + 8 * DAY)
        self.assertIn("8 days old: stale", out)

    def test_a_refresh_makes_a_new_report(self):
        t = FakeTransport(routes())
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 0, err)
        (first,) = self.reports()
        with open(os.path.join(self.state, "research", "reports", first), "rb") as f:
            first_bytes = f.read()
        n = len(t.log)
        # within the sources' time to live and without --refresh the pages come from the cache
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t, now=NOW + 60)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(t.log), n)
        rc, out, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=t, now=NOW + 120)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(t.log), 2 * n)
        names = self.reports()
        self.assertEqual(len(names), 3, "a run from the cache makes a report too, named by its own time")
        self.assertIn(first, names)
        with open(os.path.join(self.state, "research", "reports", first), "rb") as f:
            self.assertEqual(f.read(), first_bytes, "an old report is never rewritten")
        newest = R.latest_report("mcp-registry", "io.example/files")
        self.assertNotEqual(newest["digest"] + ".json", first)
        self.assertEqual(newest["fetched"], "2026-12-05T12:02:00Z")
        # a cache entry that is not of its parser's shape is fetched again
        cache = os.path.join(self.state, "research", "cache")
        for name in os.listdir(cache):
            with open(os.path.join(cache, name)) as f:
                entry = json.load(f)
            if entry["page"] == "repo":
                entry["result"] = ["HOSTILE-MARK-CACHE"]
                with open(os.path.join(cache, name), "w") as f:
                    json.dump(entry, f)
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t, now=NOW + 180)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(t.log), 2 * n + 1)
        self.assertIn("stars 412", out)
        # past the time to live the pages are fetched again
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t, now=NOW + 2 * DAY)
        self.assertEqual(len(t.log), 3 * n + 1)

    def test_two_refreshes_in_one_second_make_two_reports(self):
        t = FakeTransport(routes())
        for _ in range(2):
            rc, out, err = self.run_main("research", ENTRY, "--online", "--refresh", transport=t)
            self.assertEqual(rc, 0, err)
        names = self.reports()
        self.assertEqual(len(names), 2, "the same pages at the same second are two observations")
        self.assertNotEqual(self.report(names[0])["observation"], self.report(names[1])["observation"])

    def test_quotes_go_to_a_private_file_and_never_to_output(self):
        """No standard output receives quote text, a terminal (which a tool can hold) no more than a pipe: --quotes writes the quotes to
        a file of the state directory, mode 600, and prints its path."""
        rc, _, err = self.run_main("research", HOSTILE, "--online",
                                   transport=FakeTransport(routes(entry="registry-hostile.json", repo="repo-hostile.json",
                                                                  name="shellcheck-gaet", advisories="advisories-hostile.json")))
        self.assertEqual(rc, 0, err)
        digest = self.report()["digest"]
        quotes = os.path.join(self.state, "research", "quotes", digest + ".txt")
        env = dict(os.environ, QARGI_STATE=self.state, QARGI_CONF=self.conf)
        cmd = [sys.executable, "-I", os.path.join(LIB, "research.py"), "show", digest[:12], "--quotes"]
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=self.tmp, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(quotes, r.stdout)
        self.assertIn("the owner opens it", r.stdout)
        # a terminal gets the same: the path, not the text
        master, slave = pty.openpty()
        p = subprocess.Popen(cmd, stdout=slave, stderr=subprocess.PIPE, env=env, cwd=self.tmp, stdin=subprocess.DEVNULL)
        os.close(slave)
        data = b""
        while True:
            ready, _, _ = select.select([master], [], [], 30)
            if not ready:
                break
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            data += chunk
        p.wait(timeout=30)
        os.close(master)
        err_text = p.stderr.read().decode("utf-8", "replace")
        p.stderr.close()
        self.assertEqual(p.returncode, 0, err_text)
        rc2, out2, err2 = self.run_main("research", HOSTILE, "--quotes", tty=True)
        self.assertEqual(rc2, 0, err2)
        for text in (r.stdout, r.stderr, data.decode("utf-8", "replace"), err_text, out2, err2):
            for m in MARKS + HIDDEN:
                self.assertNotIn(m, text)
        # the file: private, the text written out
        self.assertEqual(stat.S_IMODE(os.stat(quotes).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(quotes)).st_mode), 0o700)
        with open(quotes, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("HOSTILE-MARK-1", text)
        self.assertIn("\\u200b", text)
        for h in HIDDEN:
            self.assertNotIn(h, text)

    def test_a_member_is_refused_before_any_request(self):
        t = FakeTransport(routes())
        with mock.patch.dict(os.environ, {"QARGI_MEMBER_RUN": "1"}):
            for argv in (("research", ENTRY, "--online"), ("research", ENTRY, "--online", "--dry-run"), ("research", ENTRY),
                         ("show", "0" * 64)):
                rc, out, err = self.run_main(*argv, transport=t)
                self.assertEqual(rc, 2, argv)
                self.assertIn("[member-lead-verb]", err)
            with self.assertRaises(PO.Refused):
                RF.Fetcher(SOURCES[0], verb=R.VERB, transport=t)
            with self.assertRaises(PO.Refused):
                R.research(ENTRY, transport=t)
        # a working directory inside a run directory is a member run too
        run = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(run, "clone"))
        for n in ("ability", "refs.before"):
            open(os.path.join(run, n), "w").close()
        os.chdir(os.path.join(run, "clone"))
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 2)
        self.assertEqual(t.log + t.lookups, [])
        self.assertFalse(os.path.exists(os.path.join(self.state, "research")))
        # and on the command line
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "research.py"), "research", ENTRY, "--online"], capture_output=True,
                           text=True, env=dict(os.environ, QARGI_MEMBER_RUN="1"), cwd=self.tmp, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 2)
        self.assertIn("[member-lead-verb]", r.stderr)

    def test_no_network_entry_works_without_an_online_grant(self):
        """research(), a Fetcher and the transport's lookup and request each need the grant that online_grant() makes (it refuses a
        member and writes the audit line), and check it again: a library caller cannot reach the network past the command line."""
        t = FakeTransport(routes())
        with self.assertRaises(PO.Refused) as cm:
            R.research(ENTRY, transport=t)
        self.assertEqual(cm.exception.code, "research-online-needed")
        with self.assertRaises(PO.Refused):
            RF.Fetcher(SOURCES[0], verb=R.VERB, transport=t)
        self.assertEqual(t.log + t.lookups, [])
        with self.assertRaises(TypeError):
            RF.Grant(object(), R.VERB, "forged")
        calls = []
        prod = RF.HttpsTransport(resolve=lambda *a, **k: calls.append("resolve") or [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, 443))],
                                 connect=lambda *a: calls.append("connect"), wrap=lambda sock, host: sock)
        for call in (lambda g: prod.addresses("api.github.com", 443, 1, grant=g),
                     lambda g: prod.request("api.github.com", 443, [PUBLIC], "/x", [], time.monotonic() + 1, 10, len, grant=g)):
            with self.assertRaises(PO.Refused):
                call(None)
            with self.assertRaises(PO.Refused):
                call("a grant")
        grant = RF.online_grant(R.VERB, "entry=%s start" % ENTRY)
        with mock.patch.dict(os.environ, {"QARGI_MEMBER_RUN": "1"}):
            with self.assertRaises(PO.Refused) as cm:
                prod.addresses("api.github.com", 443, 1, grant=grant)
            self.assertEqual(cm.exception.code, "member-lead-verb", "a grant is checked again where it is used")
        self.assertEqual(calls, [])
        with open(os.path.join(self.state, "audit.log")) as f:
            self.assertIn("entry=%s start" % ENTRY, f.read())
        # the command line passes its grant down to the transport
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=t)
        self.assertEqual(rc, 0, err)
        self.assertTrue(t.grants and all(isinstance(g, RF.Grant) for g in t.grants))
        self.assertEqual(len({id(g) for g in t.grants}), 1, "one grant for the whole operation")

    def test_an_unreachable_entry_makes_no_report(self):
        table = routes()
        table[url("mcp-registry", "entry", name="io.example/files")] = (503, None, b"busy")
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(table))
        self.assertEqual(rc, 1)
        self.assertIn("[research-source-unreachable]", err)
        self.assertNotIn("proxy", err, "an answer that is not 200 is no sign of a proxy")
        self.assertEqual(self.reports(), [])
        rc, out, err = self.run_main("research", ENTRY, "--online", transport=FakeTransport(routes(), addrs={"registry.modelcontextprotocol.io": []}))
        self.assertEqual(rc, 1)
        self.assertIn("[research-source-unreachable]", err)
        self.assertIn("never through a proxy", err)
        table = routes()
        table[url("mcp-registry", "entry", name="io.example/none")] = (200, None, fixture("registry.json"))
        rc, out, err = self.run_main("research", "mcp-registry:io.example/none", "--online", transport=FakeTransport(table))
        self.assertEqual(rc, 1)
        self.assertIn("lists no entry", err)
        self.assertEqual(self.reports(), [])

    def test_a_skills_index_entry(self):
        table = routes(owner="anthropics", name="skills")
        table[url("anthropic-skills", "entry")] = (200, None, fixture("skills-listing.json"))
        rc, out, err = self.run_main("research", "anthropic-skills:pdf", "--online", transport=FakeTransport(table))
        self.assertEqual(rc, 0, err)
        doc = self.report()
        self.assertEqual(doc["identity"]["repository"], "https://github.com/anthropics/skills")
        self.assertIn("look-alike", doc["flags"], "a candidate's own declaration of a repository exempts it from nothing")
        self.assertIn({"name": "pdf", "of": "catalog"}, doc["look_alike"])
        rc, out, err = self.run_main("research", "anthropic-skills:docs", "--online", transport=FakeTransport(table))
        self.assertEqual(rc, 1)
        self.assertIn("lists no entry", err)

    def test_look_alike_is_within_two_edits_and_declares_no_exemption(self):
        names = lambda entry, repo=None: {(a["name"], a["of"]) for a in R.look_alikes(entry, repo)}
        self.assertIn(("pdf", "catalog"), names("io.example/pdf", "https://github.com/anthropics/skills"),
                      "an entry that declares the catalog's repository is still measured")
        self.assertIn(("pdf", "catalog"), names("io.example/pxdq"), "two edits from a short name")
        self.assertIn(("shellcheck-gate", "baseline"), names("io.example/shellcheck-gaet"))
        self.assertNotIn(("pdf", "catalog"), names("io.example/webcrawler"))

    def test_usage(self):
        for argv in (("research",), ("research", "nosuch:x"), ("research", "github:o/r"), ("research", ENTRY, "--json", "--quotes"),
                     ("research", ENTRY, "--refresh"), ("show", "abc"), ("research", ENTRY, "--online", "--online")):
            rc, out, err = self.run_main(*argv)
            self.assertEqual(rc, 2, argv)


if __name__ == "__main__":
    unittest.main(verbosity=2)
