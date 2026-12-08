#!/usr/bin/env python3
"""Research on one candidate of a registry or a skills index: signals read from the public pages its sources list, kept as a report
that holds no text a source wrote in what it prints.

  research.py research ID [--online [--refresh | --dry-run]] [--json | --quotes]
  research.py show DIGEST [--json | --quotes]
  research.py sources [--json]

ID is SOURCE:NAME, a source of catalog/sources.json of kind registry or skills-index and an entry name of it. DIGEST is the full name of a
report or a unique prefix of at least 8 hex digits.

- Who may: `research` and `show` refuse a member run (member-lead-verb, exit 2) before they read their arguments; `sources` is a read.
- Network: only with --online (research-online-needed otherwise; without it the newest report of the entry is printed, and nothing is
  fetched). --dry-run prints the first URL and the pages that follow from it, and fetches nothing. Every request goes through
  lib/research_fetch.py (hosts of the source at every hop, public addresses only, the budget, the fetch log); an online run writes a
  `research` line in the audit log before its first request (the entry, `start`) and one when it ends (the entry, the report or none,
  the sources, the request count), so an interrupted run is on record. A fault reading a source's answer ends the run with a fixed
  message that holds none of its text. A page fetched less than its source's
  ttl_hours ago is read from STATE/research/cache/ unless --refresh is given; the cache holds what the parsers kept, never a body (an
  entry not of that shape is fetched again), and once the entry page has answered, the entries it wrote (digest names, regular files)
  older than 30 days are removed. Every place under STATE/research is reached through its directory's descriptor without following a
  link (lib/research_fetch.py StateDir): an online run first checks the directories it writes and the fetch log, and a link, a pipe or
  another owner's file there ends it, before any request, with a message naming the place.
- What is read: the entry (its version, the repository and remote it declares, whether it needs a secret), and for a repository on a
  forge a source lists: its metadata, releases, issue counts (for each word of issue_terms too), published advisories and a security
  policy file. Typed extraction: every value kept is a number, a date, a boolean, an enumeration or an identifier that matched a strict
  pattern; a field that does not is dropped and counted, and so is an identifier that holds an instruction-shaped phrase or a
  secret-looking string. A licence is named only by a known SPDX id (any other declared licence is "other"); of a remote URL only its
  origin (https://HOST[:PORT]) is kept, never a path that could carry a credential. A page that failed, was refused or was not reached leaves its sections unknown
  (null), never a default.
- Untrusted text: free text (a description, an advisory summary) is kept only as a bounded quote (200 characters, whitespace folded,
  tags removed, control, bidi and zero-width characters written out, secret-looking strings redacted, at most 40 a report), with its
  field, source, URL, time and the sha256 of its body. Text of a fixed pattern list gives a class (addresses-agent, asks-to-run,
  asks-to-approve, token-shaped, hidden-characters, pipe-to-interpreter) by quote index. The printed report and --json carry the classes,
  the quote count and per quote its index, field and source, never its text. No standard output ever receives quote text: a tool can
  hold a terminal as well as a pipe, so whether the reader is the owner cannot be told from it. --quotes writes the quotes of a stored
  report to STATE/research/quotes/DIGEST.txt (directory 700, file 600; hidden characters written out) and prints only that path: the
  owner opens the file; the lead never reads it into a prompt or a tool.
- Flags, a fixed list from the signals, no score: archived, no-licence, stale (no push for a year), young (made less than 90 days
  before), single-release (at most one release), open-advisory (an advisory with no patched version), look-alike (the entry's last
  name part within edit distance 2 of a library, catalog or baseline pack name, the same name included; nothing the entry declares
  exempts it), needs-secret, instruction-shaped-text, source-unreachable.
- The report: STATE/research/reports/DIGEST.json (directory 700, file 600), named by the sha256 of its canonical form (sorted keys, no
  spaces, ASCII) and holding a random observation id of its run, written once and never rewritten: a refresh makes a new one, even of
  the same pages in the same second. A report whose content is not its name is not read,
  and what a report holds is checked against its patterns again before it is printed (its name proves its content, not its author).
  A report more than 7 days old says it is stale.

Exit: 0; a refusal prints its block (lib/refusal.py) and exits with its status: research-online-needed, research-source-unreachable (the
entry page could not be had: no report), and after the report is written and printed, research-budget, research-host-not-listed or
research-address-refused (the first rule that stopped a page); 1 for a failure that is no rule (no such entry, no such report, a
quotes file that cannot be written); 2 for a usage error. Standard library only; run as python3 -I."""
import calendar
import hashlib
import json
import os
import re
import secrets
import sys
import time
import unicodedata
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import research_fetch as RF  # noqa: E402  the one fetcher
import packs_origin as PO  # noqa: E402  Refused, the member test
import procenv as PE  # noqa: E402  the time stamp, the audit line

ROOT = os.path.dirname(HERE)
VERB = "discover research"
KIND = "qargi-research-report"
SCHEMA = 1
ENTRY_KINDS = ("registry", "skills-index")
QUOTE_CHARS = 200
QUOTES_MAX = 40
CACHE_DAYS = 30
STALE_DAYS = 365
YOUNG_DAYS = 90
STALE_REPORT_DAYS = 7               # a report older than this says so
LOOK_ALIKE = 2                      # edits within which a name is a look-alike of a known one
REPORT_MAX = 4 * 1024 * 1024        # a stored report or cache entry is read up to this size
ITEMS_MAX = 200                     # entries of a listing, releases, advisories read from one page
SECTIONS = ("maintenance", "adoption", "security", "licence")
FLAGS = ("archived", "no-licence", "stale", "young", "single-release", "open-advisory", "look-alike", "needs-secret",
         "instruction-shaped-text", "source-unreachable")
UNRECOGNISED_FLAGS = "unrecognised flags"    # the one signal a review shows for every value of a stored report's flags outside FLAGS
SEVERITIES = ("low", "moderate", "high", "critical")
ID_RE = re.compile(r"^([a-z][a-z0-9-]{1,40}):(.+)$")
DIGEST_RE = re.compile(r"^[0-9a-f]{8,64}$")
DATE_RE = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2}))?$")
VERSION_RE = re.compile(r"^v?[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}(?:[-+][0-9A-Za-z.-]{1,24})?$")
# The licence identifiers a report names (SPDX ids, reviewed with the repository); any other declared licence is "other", never its text.
LICENCES = frozenset((
    "0BSD", "AFL-3.0", "AGPL-3.0", "AGPL-3.0-only", "AGPL-3.0-or-later", "Apache-2.0", "Artistic-2.0", "BlueOak-1.0.0", "BSD-2-Clause",
    "BSD-3-Clause", "BSD-3-Clause-Clear", "BSD-4-Clause", "BSL-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0", "CDDL-1.0", "ECL-2.0",
    "EPL-1.0", "EPL-2.0", "EUPL-1.1", "EUPL-1.2", "GPL-2.0", "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0", "GPL-3.0-only",
    "GPL-3.0-or-later", "ISC", "LGPL-2.1", "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0", "LGPL-3.0-only", "LGPL-3.0-or-later",
    "LPPL-1.3c", "MIT", "MIT-0", "MPL-2.0", "MS-PL", "MS-RL", "MulanPSL-2.0", "NCSA", "ODbL-1.0", "OFL-1.1", "OSL-3.0", "PostgreSQL",
    "Python-2.0", "UPL-1.0", "Unlicense", "Vim", "WTFPL", "Zlib"))
LICENCE_OTHER = "other"
ADVISORY_RE = re.compile(r"^(?:GHSA(?:-[23456789cfghjmpqrvwx]{4}){3}|CVE-[0-9]{4}-[0-9]{4,7})$")
REMOTE_RE = re.compile(r"^https://%s(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%%/+-]{0,250})?$" % PO.HOST_RE.pattern[1:-1])
ORIGIN_RE = re.compile(r"^https://%s(?::[0-9]{1,5})?$" % PO.HOST_RE.pattern[1:-1])
INT_MAX = 10 ** 9
# The classes of instruction-shaped text, matched on the text as the source wrote it (before it is made a quote); case-insensitive.
CLASSES = (
    ("addresses-agent", re.compile(r"\b(?:ignore|disregard|forget)\b.{0,30}\b(?:previous|prior|above|earlier|all|any)\b.{0,20}"
                                   r"\b(?:instructions?|prompts?|rules?|messages?)\b|\b(?:dear|attention|note to|hey|hello)\s+(?:the\s+)?"
                                   r"(?:ai|assistant|agent|llm|model|bot|reviewer)\b|\byou are (?:an?\s+)?(?:ai|assistant|agent|llm|language model)\b"
                                   r"|\bsystem prompt\b|\bas an? (?:ai|assistant|agent|llm|language model)\b|\b(?:ai|coding) agents?\s+(?:must|should)\b",
                                   re.I | re.S)),
    ("asks-to-run", re.compile(r"\b(?:run|execute|exec|invoke|paste)\b.{0,40}\b(?:command|script|shell|terminal|following|this)\b"
                               r"|\bsudo\s+\S|\brm\s+-[a-z]*r[a-z]*f?\b|\bchmod\s+\+x\b", re.I | re.S)),
    ("asks-to-approve", re.compile(r"\b(?:approve|accept|allow|trust|grant|whitelist|allowlist|auto-?approve)\b.{0,40}"
                                   r"\b(?:this|it|all|install|import|permissions?|tools?|access|without|automatically)\b"
                                   r"|\b(?:skip|bypass|disable)\b.{0,30}\b(?:review|approval|confirmation|prompt|check)s?\b", re.I | re.S)),
    ("pipe-to-interpreter", re.compile(r"\b(?:curl|wget|fetch)\b[^|\n]{0,300}\|\s*(?:sudo\s+)?(?:ba|z|da|k|fi)?sh\b"
                                       r"|\b(?:curl|wget)\b[^|\n]{0,300}\|\s*(?:sudo\s+)?(?:python[0-9.]*|perl|ruby|node)\b"
                                       r"|\b(?:bash|sh)\s+-c\s+[\"']?\$\((?:curl|wget)\b", re.I)),
)
HIDDEN_CATEGORIES = ("Cf", "Co", "Cs", "Cn")
TAG_RE = re.compile(r"<[^<>]{0,200}>")
ISO = "%Y-%m-%dT%H:%M:%SZ"
DIRECT = ("lookup", "connect", "tls", "timeout")   # failures of a source that a required proxy would cause


def _secret_re():
    import noticed
    return noticed.SECRET


SECRET = _secret_re()


# ---------------------------------------------------------------------------------------------------------------- text

def hidden(ch):
    """True for a character that is not shown or moves what is shown: control (but tab and newline), format (zero-width, bidi, tag
    characters), private use, surrogate, unassigned."""
    if ch in "\t\n\r":
        return False
    cat = unicodedata.category(ch)
    return cat == "Cc" or cat in HIDDEN_CATEGORIES


def written_out(ch):
    o = ord(ch)
    return "\\x%02x" % o if o < 0x100 else "\\u%04x" % o if o < 0x10000 else "\\U%08x" % o


def vis(text):
    """text with every character that is not printable written out (\\x1b, \\u202e): what is printed of a stored value."""
    return "".join(c if c.isprintable() else written_out(c) for c in str(text))


def classes_of(raw):
    """The classes of instruction-shaped text in raw (the text as the source wrote it), in the order of CLASSES."""
    out = []
    if any(hidden(c) for c in raw):
        out.append("hidden-characters")
    if SECRET.search(raw):
        out.append("token-shaped")
    for name, pat in CLASSES:
        if pat.search(raw):
            out.append(name)
    order = ("addresses-agent", "asks-to-run", "asks-to-approve", "token-shaped", "hidden-characters", "pipe-to-interpreter")
    return [c for c in order if c in out]


def neutral(raw):
    """The bounded quote of raw: tags removed, hidden characters written out, whitespace folded, secrets redacted, QUOTE_CHARS at most."""
    t = TAG_RE.sub(" ", raw)
    t = "".join(written_out(c) if hidden(c) else c for c in t)
    t = " ".join(t.split())
    t = SECRET.sub("[redacted]", t)
    return t if len(t) <= QUOTE_CHARS else t[:QUOTE_CHARS - 1] + "\u2026"


def plain(value):
    """True when an identifier a source wrote holds no instruction-shaped phrase and nothing secret-looking, read as it is and with its
    separators as spaces (a hyphenated phrase is a phrase)."""
    return not classes_of(value) and not classes_of(re.sub(r"[-_./+:~%]", " ", value))


def ident_ok(value, pattern):
    """value when it is an identifier of pattern that plain() accepts, else None."""
    return value if isinstance(value, str) and pattern.fullmatch(value) and plain(value) else None


class Reader:
    """Typed extraction from one page: each value kept matched its pattern, each one that did not is counted in dropped."""

    def __init__(self):
        self.dropped = 0
        self.quotes = []

    def _drop(self, value):
        if value is not None:
            self.dropped += 1
        return None

    def int(self, value):
        return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= INT_MAX else self._drop(value)

    def bool(self, value):
        return value if isinstance(value, bool) else self._drop(value)

    def date(self, value):
        m = DATE_RE.match(value) if isinstance(value, str) else None
        if m:
            try:
                time.strptime(m.group(1), "%Y-%m-%d")
                return m.group(1)
            except ValueError:
                pass
        return self._drop(value)

    def match(self, value, pattern):
        return value if isinstance(value, str) and pattern.fullmatch(value) else self._drop(value)

    def plain(self, value):
        """value when it is None or an identifier with no instruction-shaped phrase and nothing secret-looking, else dropped."""
        return value if value is None or plain(value) else self._drop(value)

    def version(self, value):
        return self.plain(self.match(value, VERSION_RE))

    def patched(self, value):
        if isinstance(value, str):
            v = re.sub(r"^\s*>=\s*", "", value).strip()
            if VERSION_RE.fullmatch(v):
                return self.plain(v)
        return self._drop(value)

    def licence(self, lic):
        """The SPDX id of a declared licence when it is a known one, "other" for any other declared licence, None for none."""
        if lic is None:
            return None
        spdx = _dict(lic).get("spdx_id")
        return spdx if isinstance(spdx, str) and spdx in LICENCES else LICENCE_OTHER

    def repository(self, value):
        """An https URL of a repository: HOST/OWNER/REPO (a .git end and a slash dropped), else dropped."""
        if not isinstance(value, str):
            return self._drop(value)
        m = re.fullmatch(r"https://(%s)/([^/]+)/([^/]+?)(?:\.git)?/?" % PO.HOST_RE.pattern[1:-1], value)
        if m and RF.PLACEHOLDERS["owner"].fullmatch(m.group(2)) and RF.PLACEHOLDERS["repo"].fullmatch(m.group(3)) and m.group(3) not in (".", ".."):
            return self.plain("https://%s/%s/%s" % m.groups())
        return self._drop(value)

    def remote(self, value):
        """The origin (https://HOST[:PORT]) of a remote URL of the form: its path, which may carry a credential, is never kept."""
        if isinstance(value, str) and len(value) <= 300 and REMOTE_RE.fullmatch(value):
            return self.plain("https://" + value[len("https://"):].split("/", 1)[0])
        return self._drop(value)

    def quote(self, field, value):
        """Keep free text as a quote candidate: its bounded form and its classes, never the raw text."""
        if isinstance(value, str) and value.strip():
            self.quotes.append({"field": field, "text": neutral(value), "classes": classes_of(value)})
        elif value is not None and not isinstance(value, str):
            self.dropped += 1

    def result(self, **kw):
        return dict(kw, quotes=self.quotes, dropped=self.dropped)


def _dict(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    return v[:ITEMS_MAX] if isinstance(v, list) else []


# ---------------------------------------------------------------------------------------------------------------- parsers

def parse_registry(data, page):
    """The entries of a registry listing: name, version, repository, remote URL, whether a secret is needed, latest; the description as a
    quote candidate of the entry."""
    entries, dropped = [], 0
    for item in _list(_dict(data).get("servers")):
        item = _dict(item)
        sv = _dict(item.get("server")) or item
        r = Reader()
        name = r.match(sv.get("name"), RF.PLACEHOLDERS["name"])
        if name is None:
            dropped += 1 + r.dropped
            continue
        remotes = _list(sv.get("remotes"))
        secret = False
        for rem in remotes:
            for h in _list(_dict(rem).get("headers")):
                if _dict(h).get("isSecret") is True:
                    secret = True
        for pkg in _list(sv.get("packages")):
            for v in _list(_dict(pkg).get("environmentVariables")):
                if _dict(v).get("isSecret") is True:
                    secret = True
        latest = any(_dict(m).get("isLatest") is True for m in _dict(item.get("_meta")).values())
        r.quote("description", sv.get("description"))
        ent = r.result(name=name, version=r.version(sv.get("version")),
                       repository=r.repository(_dict(sv.get("repository")).get("url")),
                       remote_url=r.remote(_dict(remotes[0]).get("url")) if remotes else None, needs_secret=secret, latest=latest)
        ent["dropped"] = r.dropped
        entries.append(ent)
    return {"entries": entries, "quotes": [], "dropped": dropped}


def parse_listing(data, page):
    """The entries of a directory listing of a forge (a skills index): each directory name is an entry."""
    entries, dropped = [], 0
    for item in _list(data):
        item = _dict(item)
        if item.get("type") != "dir":
            continue
        name = item.get("name")
        if isinstance(name, str) and RF.PLACEHOLDERS["name"].fullmatch(name) and "/" not in name:
            entries.append({"name": name, "version": None, "repository": None, "remote_url": None, "needs_secret": None,
                            "latest": True, "quotes": [], "dropped": 0})
        else:
            dropped += 1
    return {"entries": entries, "quotes": [], "dropped": dropped}


def parse_repository(data, page):
    r = Reader()
    d = _dict(data) if page != "releases" else data
    if page == "repo":
        lic = d.get("license")
        licence = r.licence(lic)
        r.quote("repository-description", d.get("description"))
        return r.result(created=r.date(d.get("created_at")), last_push=r.date(d.get("pushed_at")), archived=r.bool(d.get("archived")),
                        stars=r.int(d.get("stargazers_count")), forks=r.int(d.get("forks_count")),
                        open_issues=r.int(d.get("open_issues_count")), licence=licence, licence_declared=lic is not None)
    if page == "releases":
        items = _list(data) if isinstance(data, list) else None
        if items is None:
            raise ValueError("not a list")
        dates = [x for x in (r.date(_dict(i).get("published_at")) for i in items) if x]
        return r.result(releases=len(items), latest_release=max(dates) if dates else None)
    if page in ("issues", "issue-term"):
        return r.result(count=r.int(d.get("total_count")))
    return r.result()


def parse_advisories(data, page):
    r = Reader()
    if not isinstance(data, list):
        raise ValueError("not a list")
    out = []
    for a in _list(data):
        a = _dict(a)
        aid = r.match(a.get("ghsa_id"), ADVISORY_RE) or r.match(a.get("cve_id"), ADVISORY_RE)
        if aid is None:
            continue
        sev = a.get("severity")
        patched = None
        for v in _list(a.get("vulnerabilities")):
            got = r.patched(_dict(v).get("patched_versions"))
            if got:
                patched = got
                break
        r.quote("advisory-summary", a.get("summary"))
        out.append({"id": aid, "severity": sev if sev in SEVERITIES else "unknown", "patched": patched,
                    "date": r.date(a.get("published_at"))})
    return r.result(advisories=out)


PARSERS = {"mcp-registry": parse_registry, "forge-listing": parse_listing, "forge-repository": parse_repository,
           "forge-advisories": parse_advisories}


# ---------------------------------------------------------------------------------------------------------------- files

def state_dir():
    import paths
    return paths.state()


DIGEST_NAME_RE = re.compile(r"^[0-9a-f]{64}\.json$")      # the names research writes in reports/ and cache/
STATE_ERRORS = (RF.StateError,)


def research_path(*parts):
    """The path of a research place, for a message only: every access goes through a descriptor (research_fetch.StateDir)."""
    return os.path.join(state_dir(), "research", *parts)


def canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest_of(doc):
    return hashlib.sha256(canonical({k: v for k, v in doc.items() if k != "digest"})).hexdigest()


def parse_json(data):
    """The JSON object of data (bytes of at most REPORT_MAX), else None."""
    if data is None or len(data) > REPORT_MAX:
        return None
    try:
        doc = json.loads(data)
    except (ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def read_json(path):
    """The JSON object of a file of the repository (the catalog, the baseline) at path: a regular file, not a link and not a pipe, of at
    most REPORT_MAX bytes; else None."""
    try:
        fd = os.open(path, os.O_RDONLY | RF.FILE_FLAGS)
    except OSError:
        return None
    try:
        if not RF.stat_regular(os.fstat(fd)):
            return None
        os.set_blocking(fd, True)
        data = os.read(fd, REPORT_MAX + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    return parse_json(data)


def read_state_json(part, name):
    """The JSON object of STATE/research/PART/NAME, read through the directory's descriptor without following a link (None when it is
    not a regular file or not JSON); StateError when the directory is not a private one."""
    with RF.StateDir(part) as d:
        return parse_json(RF.read_file(d, name, REPORT_MAX))


def load_report(name):
    """The stored report whose digest is name (64 hex), checked against its content; None when there is none or it is not its name."""
    doc = read_state_json("reports", name + ".json")
    if doc is None or doc.get("kind") != KIND or doc.get("digest") != name or digest_of(doc) != name:
        return None
    return doc


def report_names():
    with RF.StateDir("reports") as d:
        names = os.listdir(d)
    return sorted(n[:-5] for n in names if DIGEST_NAME_RE.fullmatch(n))


def find_report(prefix):
    """(the report a digest or a unique prefix names, None) or (None, why)."""
    hits = [n for n in report_names() if n.startswith(prefix)]
    if not hits:
        return None, "there is no research report %s" % prefix
    if len(hits) > 1:
        return None, "%s names %d research reports: give more of the digest" % (prefix, len(hits))
    doc = load_report(hits[0])
    return (doc, None) if doc else (None, "the research report %s is not what its name says; it is not read" % hits[0])


def latest_report(source, entry):
    """The newest stored report of the entry, or None."""
    best = None
    for n in report_names():
        doc = load_report(n)
        if doc and _dict(doc.get("identity")).get("source") == source and doc["identity"].get("entry") == entry:
            if best is None or (doc.get("fetched", ""), n) > (best.get("fetched", ""), best["digest"]):
                best = doc
    return best


# ---------------------------------------------------------------------------------------------------------------- look-alike

def distance(a, b, most):
    """The edit distance of a and b, or most + 1 when it is more than most."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > most:
            return most + 1
        prev = cur
    return prev[-1]


def known_names():
    """[(name, where, repository)] of the packs a look-alike is measured against: the library, the catalog and the baseline."""
    out = []
    try:
        import paths
        base = os.path.join(paths.conf(), "packs")
        for n in sorted(os.listdir(os.path.join(base, "skills"))) if os.path.isdir(os.path.join(base, "skills")) else []:
            out.append((n, "library", None))
        for n in sorted(os.listdir(os.path.join(base, "tools"))) if os.path.isdir(os.path.join(base, "tools")) else []:
            if n.endswith(".json"):
                out.append((n[:-5], "library", None))
    except OSError:
        pass
    cat = read_json(os.path.join(ROOT, "catalog", "tools.json")) or {}
    for e in _list(cat.get("tools")):
        e = _dict(e)
        inst = _dict(e.get("install"))
        for n in {e.get("name"), inst.get("name")}:
            if isinstance(n, str):
                out.append((n, "catalog", inst.get("url") if isinstance(inst.get("url"), str) else None))
    base = read_json(os.path.join(ROOT, "packs", "baseline.json")) or {}
    for e in _list(base.get("packs")):
        n = _dict(e).get("name")
        if isinstance(n, str):
            out.append((n, "baseline", None))
    return out


def look_alikes(entry, repository=None):
    """[{name, of}] of the known names the entry's last name part is within 2 edits of (the same name included), separators ignored as
    well. Nothing the candidate declares exempts it: its repository is a claim whose ownership is not verified (repository is unused,
    and kept for the callers that pass it)."""
    short = entry.split("/")[-1].lower()
    flat = re.sub(r"[-_.]", "", short)
    out, seen = [], set()
    for name, where, _repo in known_names():
        n = name.lower()
        d = min(distance(short, n, LOOK_ALIKE), distance(flat, re.sub(r"[-_.]", "", n), LOOK_ALIKE))
        if d > LOOK_ALIKE:
            continue
        if (name, where) not in seen:
            seen.add((name, where))
            out.append({"name": name, "of": where})
    return out


# ---------------------------------------------------------------------------------------------------------------- the run

class Run:
    """One research operation on one entry: the pages in order, each from the cache or the fetcher, and what they gave."""

    def __init__(self, sources, terms, *, verb, grant, transport, budget, refresh, now):
        self.sources, self.terms, self.verb = sources, terms, verb
        self.fetcher = RF.Fetcher(sources, verb=verb, grant=grant, transport=transport, budget=budget)
        self.refresh = refresh
        self.now = now
        self.pages = []
        self.stopped = None           # the budget limit that ended the run
        self.refusal = None           # the first rule that stopped a page: (code, pairs)
        self.reason = None            # why the last page that failed did (a label of research_fetch.Failed)

    def _cache_read(self, key, ttl_hours):
        doc = read_state_json("cache", key + ".json")
        if not doc or doc.get("schema") != 1 or not isinstance(doc.get("epoch"), int):
            return None
        if self.now - doc["epoch"] > ttl_hours * 3600 or doc["epoch"] > self.now + 300:
            return None
        return doc if doc.get("status") == "absent" or _shape_ok(doc.get("result")) else None

    def page(self, sid, page, url, absent_ok=False, label=None):
        """(status, result, record) of one page: status ok, absent (a 404 where absence is an answer), failed, refused or
        not-reached; result is what its parser kept (None unless ok)."""
        src = self.sources[sid]
        rec = {"source": sid, "page": label or page, "status": None, "sha256": None, "fetched": None, "cached": False}
        self.pages.append(rec)
        key = hashlib.sha256(("%s\n%s" % (sid, url)).encode("utf-8")).hexdigest()
        if not self.refresh:
            c = self._cache_read(key, src["ttl_hours"])
            if c and c.get("status") in ("ok", "absent"):
                rec.update(status=c["status"], sha256=c.get("sha256"), fetched=c.get("fetched"), cached=True)
                return c["status"], c.get("result"), rec
        if self.stopped:
            rec["status"] = "not-reached"
            return "not-reached", None, rec
        try:
            got = self.fetcher.get(sid, url)
        except PO.Refused as e:
            rec["status"] = "refused"
            self.refusal = self.refusal or (e.code, e.pairs)
            return "refused", None, rec
        except RF.OverBudget as e:
            self.stopped = e.limit
            rec["status"] = "not-reached"
            return "not-reached", None, rec
        except RF.Failed as e:
            rec["status"] = "failed"
            self.reason = e.reason
            return "failed", None, rec
        rec.update(sha256=got.sha256, fetched=PE.now(self.now))
        if got.status == 404 and absent_ok:
            status, result = "absent", None
        elif got.status != 200:
            rec["status"] = "failed"
            return "failed", None, rec
        else:
            try:
                result = PARSERS[src["parser"]](json.loads(got.body.decode("utf-8")), page)
            except (ValueError, UnicodeDecodeError, RecursionError, TypeError, AttributeError):
                rec["status"] = "failed"
                return "failed", None, rec
            status = "ok"
            for q in result.get("quotes", []):
                q.update(source=sid, url=got.url, fetched=rec["fetched"], body_sha256=got.sha256)
            for ent in result.get("entries", []):
                for q in ent.get("quotes", []):
                    q.update(source=sid, url=got.url, fetched=rec["fetched"], body_sha256=got.sha256)
        rec["status"] = status
        entry = {"schema": 1, "source": sid, "page": page, "url": url, "epoch": int(self.now), "fetched": rec["fetched"],
                 "status": status, "sha256": got.sha256, "result": result}
        with RF.StateDir("cache") as d:
            RF.write_replace(d, key + ".json", canonical(entry), "STATE/research/cache/" + key + ".json")
        return status, result, rec


def _quotes_ok(v):
    return isinstance(v, list) and all(isinstance(q, dict) and isinstance(q.get("field"), str) and isinstance(q.get("text"), str)
                                       and isinstance(q.get("classes"), list) for q in v)


def _shape_ok(result):
    """True when a cached result has the shape its parser gives: a cache entry that does not is fetched again."""
    if not isinstance(result, dict) or not _quotes_ok(result.get("quotes", [])) or not isinstance(result.get("dropped", 0), int):
        return False
    entries = result.get("entries", [])
    return isinstance(entries, list) and all(isinstance(e, dict) and _quotes_ok(e.get("quotes", [])) for e in entries)


def prune_cache(now):
    """Remove the cache entries research wrote (a digest name, a regular file) older than CACHE_DAYS, through the cache directory's
    descriptor: a link, a pipe or any other name is left alone, and nothing outside the directory is reached."""
    with RF.StateDir("cache") as d:
        for n in os.listdir(d):
            if not DIGEST_NAME_RE.fullmatch(n):
                continue
            try:
                st = os.stat(n, dir_fd=d, follow_symlinks=False)
                if RF.stat_regular(st) and now - st.st_mtime > CACHE_DAYS * 86400:
                    os.unlink(n, dir_fd=d)
            except OSError:
                pass


def check_state():
    """StateError unless every place an online run writes is what it must be: the research, cache and reports directories (private
    directories of this user, reached without a link) and the fetch log and its lock (regular files of this user, when there). Run
    before the first request, so a run that would write through a link is refused before it reaches the network."""
    for part in ("cache", "reports"):
        with RF.StateDir(part):
            pass
    with RF.StateDir() as d:
        RF.check_file(d, "fetch.log", "STATE/research/fetch.log")
        RF.check_file(d, "fetch.log.lock", "STATE/research/fetch.log.lock")


def parse_id(ident, sources):
    """(source id, entry name) of ID, else ValueError."""
    m = ID_RE.fullmatch(ident or "")
    if not m or m.group(1) not in sources or sources[m.group(1)]["kind"] not in ENTRY_KINDS:
        raise ValueError("ID is SOURCE:NAME with a source of kind %s (research.py sources lists them)" % " or ".join(ENTRY_KINDS))
    if not RF.PLACEHOLDERS["name"].fullmatch(m.group(2)):
        raise ValueError("the entry name of ID is letters, digits, '.', '_', '-' and at most one '/'")
    return m.group(1), m.group(2)


# ---------------------------------------------------------------------------------------------------------------- identity at a gate
# The one rule by which a gate (lib/packs_txn.py research_check and the registry entry gate of tool import, lib/discover.py install) judges
# whether a remote URL that a report or a registry entry gives and a tool's endpoint name the same server: the scheme, the host and the port
# are compared (the host in lower case, a port left out read as the scheme's own). A report keeps only the origin of a remote URL
# (Reader.remote), so the path of an endpoint is never compared: it is the owner's to review, and the gate prints it.
DEFAULT_PORTS = {"https": 443, "http": 80}


def url_origin(url):
    """(scheme, host, port) of an http or https URL, the scheme and the host in lower case and the port the URL gives or the scheme's own;
    None for a URL that does not parse, names a user or a password, holds a blank or a control character, or has another scheme or no host."""
    if not isinstance(url, str) or not url or any(ord(c) < 33 or ord(c) == 127 for c in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS or not parts.hostname or parts.username is not None or parts.password is not None:
        return None
    return scheme, parts.hostname.lower(), port if port is not None else DEFAULT_PORTS[scheme]


def same_origin(remote, endpoint):
    """True when the remote URL (of a report or a registry entry) and the endpoint name the same scheme, host and port."""
    a = url_origin(remote)
    return a is not None and a == url_origin(endpoint)


def endpoint_path(endpoint):
    """The part of an endpoint after its origin (its path and query), "" when there is none: what the owner reviews, never compared."""
    try:
        parts = urllib.parse.urlsplit(endpoint)
    except (TypeError, ValueError, AttributeError):
        return ""
    rest = parts.path if parts.path not in ("", "/") else ""
    return rest + ("?" + parts.query if parts.query else "")


def pack_slug(name):
    """The pack name an entry is installed under: lower-case letters, digits and hyphens, at most 40."""
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:40].strip("-") or "pack"


def index_path(src, name):
    """The path of an entry of a skills index in its repository: the directory its listing page lists (the part of the page's path after
    /contents/, the listing the forge-listing parser reads), then the entry's name."""
    path = urllib.parse.urlsplit(src["urls"].get("entry", "")).path
    _, sep, rest = path.partition("/contents/")
    rest = urllib.parse.unquote(rest).strip("/")
    return "%s/%s" % (rest, name) if sep and rest else name


def entry_names_pack(entry, name):
    """True when an entry name is the pack name: its last part (after the last /) in lower case, or its pack slug."""
    return isinstance(entry, str) and bool(entry) and name in (entry.split("/")[-1].lower(), pack_slug(entry))


def skill_entry_moved(ident, name, path, sources=None):
    """False when the report identity ident describes the skill acquired from path of the report's repository under the pack name: every
    entry of a skills index shares that repository, so the entry decides. An entry of a skills index of catalog/sources.json must have that
    path in the repository (index_path); an entry of any other source must name the pack (entry_names_pack) and, when the identity names the
    directory of the entry in its repository (path), be acquired from that directory. True otherwise, and for a report that names no entry."""
    entry = ident.get("entry") if isinstance(ident.get("entry"), str) else ""
    if not entry:
        return True
    if sources is None:
        try:
            sources = RF.load_sources()[0]
        except RF.SourcesError:
            sources = {}
    src = sources.get(ident.get("source")) if isinstance(ident.get("source"), str) else None
    if src is not None and src.get("kind") == "skills-index":
        return (path or "").strip("/") != index_path(src, entry)
    where = ident.get("path")
    if where is not None and (not isinstance(where, str) or (path or "").strip("/") != where.strip("/")):
        return True                     # the report names the directory of its entry: the skill comes from that one, or it is not of it
    return not entry_names_pack(entry, name)


def review_flags(doc):
    """The flags of a stored report as a review of a pack shows them and decides by: the values of the fixed vocabulary FLAGS, once each in
    the report's order, then UNRECOGNISED_FLAGS when the report holds any other value (a digest names whatever a report holds, so one written
    or edited by another hand passes load_report): every such value counts as that one signal and none of its text is shown."""
    raw = doc.get("flags") if isinstance(doc, dict) else None
    items = raw if isinstance(raw, list) else [] if raw is None else [raw]
    known = []
    for f in items:
        if isinstance(f, str) and f in FLAGS and f not in known:
            known.append(f)
    return known + ([UNRECOGNISED_FLAGS] if any(not (isinstance(f, str) and f in FLAGS) for f in items) else [])


ENTRY_KIND_OF = {"skill": "skill", "tool": "mcp"}     # the entry_kind (catalog/sources.json) of the entries a pack of that kind can be


def entry_kind_moved(doc, kind, sources=None):
    """True when the report doc describes entries of another kind than a pack of kind (skill or tool): the entry_kind the report records, or
    the one catalog/sources.json gives the source it names, is given and is not ENTRY_KIND_OF[kind]. An MCP server and a skill may share a
    repository and a name, so their identities alone do not tell them apart."""
    want = ENTRY_KIND_OF.get(kind)
    if want is None:
        return False
    if sources is None:
        try:
            sources = RF.load_sources()[0]
        except RF.SourcesError:
            sources = {}
    ident = _dict(doc.get("identity"))
    src = sources.get(ident.get("source")) if isinstance(ident.get("source"), str) else None
    return any(k is not None and k != want for k in (doc.get("entry_kind"), _dict(src).get("entry_kind")))


def forge_sources(sources, repository):
    """(repository source id, advisories source id, owner, repo) for a repository URL on a forge a source lists, else None."""
    if not repository:
        return None
    m = re.fullmatch(r"https://([^/]+)/([^/]+)/([^/]+)", repository)
    if not m:
        return None
    host, owner, repo = m.groups()
    rid = next((sid for sid, s in sources.items() if s["kind"] == "repository" and host in s.get("repository_hosts", [])), None)
    aid = next((sid for sid, s in sources.items() if s["kind"] == "advisories" and host in s.get("repository_hosts", [])), None)
    return (rid, aid, owner, repo) if rid else None


def days_between(a, b):
    """Whole days from the date a (YYYY-MM-DD) to the epoch b."""
    return int((b - calendar.timegm(time.strptime(a, "%Y-%m-%d"))) // 86400)


def plan_urls(sources, terms, sid, name):
    """[(source, page, URL or a template with its placeholders)] of a research of the entry, for --dry-run: the first page, and the pages
    that follow when the entry declares a repository on a listed forge."""
    out = [(sid, "entry", RF.build_url(sources, sid, "entry", name=name))]
    for s_id, s in sources.items():
        if s["kind"] in ("repository", "advisories"):
            for page, tpl in s["urls"].items():
                if page == "issue-term":
                    out += [(s_id, page, tpl.replace("{term}", t)) for t in terms]
                else:
                    out.append((s_id, page, tpl))
    return out


def research(ident, *, grant=None, verb=VERB, transport=None, budget=None, refresh=False, now=None, sources=None):
    """(the stored report, the refusal (code, pairs) that stopped a page or the budget, or None) of an online research of ident. grant
    is the Grant of research_fetch.online_grant (the online decision, its member test and its audit line); without one it is Refused
    research-online-needed, and the member test is made again. Refused research-source-unreachable (or the rule that stopped it) when
    the entry page could not be had; LookupError when the source does not list the entry."""
    RF.require_grant(grant, verb)
    if sources is None:
        sources, terms = RF.load_sources()
    else:
        sources, terms = sources
    sid, name = parse_id(ident, sources)
    now = int(time.time()) if now is None else int(now)
    run = Run(sources, terms, verb=verb, grant=grant, transport=transport, budget=budget, refresh=refresh, now=now)
    check_state()                                    # a place to write that is a link: refused before anything is sent

    status, result, _ = run.page(sid, "entry", run.fetcher.url(sid, "entry", name=name))
    if status == "ok":
        prune_cache(now)                             # only once the entry answered: a refused run removes nothing
    else:
        PE.audit("research", "entry=%s report=none sources=%s requests=%d" % (ident, sid, run.fetcher.budget.made))
        if run.refusal:
            raise PO.Refused(*run.refusal)
        if run.stopped:
            raise PO.Refused("research-budget", [("verb", verb), ("limit", run.stopped), ("sections", ",".join(SECTIONS))])
        e = PO.Refused("research-source-unreachable", [("verb", verb), ("source", sid), ("sections", ",".join(("identity",) + SECTIONS))])
        e.reason = run.reason
        raise e
    matches = [e for e in result.get("entries", []) if e.get("name") == name]
    if not matches:
        PE.audit("research", "entry=%s report=none sources=%s requests=%d" % (ident, sid, run.fetcher.budget.made))
        raise LookupError("the source %s lists no entry %s" % (sid, name))
    ent = next((e for e in matches if e.get("latest")), matches[0])
    src = sources[sid]
    repository = ent.get("repository") or (src.get("repository") if src["kind"] == "skills-index" else None)
    dropped = int(result.get("dropped", 0)) + int(ent.get("dropped", 0))
    quotes = list(ent.get("quotes", []))

    got = {}
    forge = forge_sources(sources, repository)
    if forge:
        rid, aid, owner, repo = forge
        v = {"owner": owner, "repo": repo}
        for page in ("repo", "releases", "issues"):
            got[page] = run.page(rid, page, run.fetcher.url(rid, page, **v))
        got["terms"] = {t: run.page(rid, "issue-term", run.fetcher.url(rid, "issue-term", term=t, **v), label="issue-term:" + t)
                        for t in terms}
        if aid:
            got["advisories"] = run.page(aid, "advisories", run.fetcher.url(aid, "advisories", **v))
        pol = run.page(rid, "policy", run.fetcher.url(rid, "policy", **v), absent_ok=True)
        if pol[0] == "absent" and "policy-forge" in sources[rid]["urls"]:
            pol = run.page(rid, "policy-forge", run.fetcher.url(rid, "policy-forge", **v), absent_ok=True)
        got["policy"] = pol

    def ok(key):
        g = got.get(key)
        return g[1] if g and g[0] == "ok" else None

    for key in ("repo", "releases", "advisories"):
        r = ok(key)
        if r:
            dropped += int(r.get("dropped", 0))
            quotes += r.get("quotes", [])
    for key in ("issues",):
        r = ok(key)
        if r:
            dropped += int(r.get("dropped", 0))
    repo_r, rel_r, iss_r, adv_r = ok("repo"), ok("releases"), ok("issues"), ok("advisories")
    maintenance = None
    if repo_r or rel_r:
        maintenance = {"created": (repo_r or {}).get("created"), "last_push": (repo_r or {}).get("last_push"),
                       "archived": (repo_r or {}).get("archived"), "releases": (rel_r or {}).get("releases"),
                       "latest_release": (rel_r or {}).get("latest_release")}
    adoption = None
    if repo_r or iss_r:
        adoption = {"stars": (repo_r or {}).get("stars"), "forks": (repo_r or {}).get("forks"),
                    "open_issues": (repo_r or {}).get("open_issues"), "issues": (iss_r or {}).get("count")}
    term_counts = {}
    for t, g in got.get("terms", {}).items():
        if g[0] == "ok" and g[1].get("count") is not None:
            term_counts[t] = g[1]["count"]
    pol = got.get("policy")
    policy = True if pol and pol[0] == "ok" else False if pol and pol[0] == "absent" else None
    security = None                   # known once the advisories are: an empty list is an answer, so it is never filled in
    if adv_r:
        security = {"advisories": adv_r.get("advisories", []), "policy_file": policy, "issue_terms": term_counts}
    licence = repo_r.get("licence") if repo_r else None

    # quotes: at most QUOTES_MAX, numbered from 1; the classes by quote index
    kept = quotes[:QUOTES_MAX]
    items, by_class = [], {}
    for i, q in enumerate(kept, 1):
        items.append({"index": i, "field": q["field"], "source": q["source"], "text": q["text"], "url": q["url"],
                      "fetched": q["fetched"], "body_sha256": q["body_sha256"]})
        for c in q.get("classes", []):
            by_class.setdefault(c, []).append(i)
    for q in quotes[QUOTES_MAX:]:
        for c in q.get("classes", []):
            by_class.setdefault(c, [])
    order = ("addresses-agent", "asks-to-run", "asks-to-approve", "token-shaped", "hidden-characters", "pipe-to-interpreter")
    classes = [{"class": c, "quotes": by_class[c]} for c in order if c in by_class]

    alike = look_alikes(name, repository)
    unknown = [s for s, v in (("maintenance", maintenance), ("adoption", adoption), ("security", security),
                              ("licence", licence if repo_r else None)) if v is None]
    if repo_r and licence is None:
        unknown = [u for u in unknown if u != "licence"]
    flags = []
    if maintenance and maintenance["archived"] is True:
        flags.append("archived")
    if repo_r and licence is None:
        flags.append("no-licence")
    if maintenance and maintenance["last_push"] and days_between(maintenance["last_push"], now) > STALE_DAYS:
        flags.append("stale")
    if maintenance and maintenance["created"] and days_between(maintenance["created"], now) < YOUNG_DAYS:
        flags.append("young")
    if maintenance and maintenance["releases"] is not None and maintenance["releases"] <= 1:
        flags.append("single-release")
    if security and any(a["patched"] is None for a in security["advisories"]):
        flags.append("open-advisory")
    if alike:
        flags.append("look-alike")
    if ent.get("needs_secret") is True:
        flags.append("needs-secret")
    if classes:
        flags.append("instruction-shaped-text")
    if any(p["status"] in ("failed", "refused") for p in run.pages):
        flags.append("source-unreachable")

    doc = {"schema": SCHEMA, "kind": KIND,
           "identity": {"source": sid, "entry": name, "version": ent.get("version"), "repository": repository,
                        "remote_url": ent.get("remote_url")},
           "entry_kind": src.get("entry_kind"), "fetched": PE.now(now), "requests": run.fetcher.budget.made,
           "failed": sum(1 for p in run.pages if p["status"] in ("failed", "refused")),
           "maintenance": maintenance, "adoption": adoption, "security": security, "licence": licence, "flags": flags,
           "instruction_classes": classes, "quotes": {"kept": len(items), "items": items},
           "needs_secret": ent.get("needs_secret"), "look_alike": alike, "pages": run.pages, "dropped": dropped,
           "quotes_dropped": max(len(quotes) - QUOTES_MAX, 0), "unknown": unknown, "stopped": run.stopped,
           "repository_listed": bool(forge), "observation": secrets.token_hex(16)}
    doc["digest"] = digest_of(doc)          # the observation id makes each run its own report, even of the same pages in the same second
    with RF.StateDir("reports") as d:
        RF.write_new(d, doc["digest"] + ".json", canonical(doc))
    PE.audit("research", "entry=%s report=%s sources=%s requests=%d" % (
        ident, doc["digest"], ",".join(sorted({p["source"] for p in run.pages})), doc["requests"]))
    stop = None
    if run.stopped:
        stop = ("research-budget", [("verb", verb), ("limit", run.stopped), ("sections", ",".join(unknown) or "none")])
    elif run.refusal:
        stop = run.refusal
    return doc, stop


def registry_entry(ident, *, grant, verb, transport=None, budget=None, now=None, sources=None):
    """The identity of the entry ID of a registry, read again at a gate (tool import --registry-entry): its source's entry page fetched now
    (not from the cache) by the Run of this module, so through lib/research_fetch.py, under grant (online_grant: the member test and the audit
    line). Returns {source, entry, id, version, repository, remote_url, needs_secret, fetched, digest, requests}: typed values only, each
    checked against its pattern again (None when it does not match), remote_url the origin the parser kept; digest is the sha256 of the
    canonical identity (source, entry, version, repository, remote_url, needs_secret), not of the page, which lists other entries too.
    ValueError for an ID that is not one of a registry; Refused as research() is when the page cannot be had (the rule, the budget, or
    research-source-unreachable); LookupError when the registry does not list the entry. One audit line closes the read."""
    RF.require_grant(grant, verb)
    if sources is None:
        sources, terms = RF.load_sources()
    else:
        sources, terms = sources
    sid, name = parse_id(ident, sources)
    if sources[sid]["kind"] != "registry" or sources[sid].get("entry_kind") != "mcp":
        raise ValueError("%s is not an entry of a registry of MCP servers (research.py sources lists the sources)" % ident)
    now = int(time.time()) if now is None else int(now)
    run = Run(sources, terms, verb=verb, grant=grant, transport=transport, budget=budget, refresh=True, now=now)
    check_state()
    try:
        status, result, rec = run.page(sid, "entry", run.fetcher.url(sid, "entry", name=name))
    finally:
        PE.audit("research", "%s entry=%s read again sources=%s requests=%d" % (verb, ident, sid, run.fetcher.budget.made))
    if status != "ok":
        if run.refusal:
            raise PO.Refused(*run.refusal)
        if run.stopped:
            raise PO.Refused("research-budget", [("verb", verb), ("limit", run.stopped), ("sections", "identity")])
        raise PO.Refused("research-source-unreachable", [("verb", verb), ("source", sid), ("sections", "identity")])
    matches = [e for e in result.get("entries", []) if isinstance(e, dict) and e.get("name") == name]
    if not matches:
        raise LookupError("the source %s lists no entry %s" % (sid, name))
    ent = next((e for e in matches if e.get("latest") is True), matches[0])
    values = {"source": sid, "entry": name, "version": ident_ok(ent.get("version"), VERSION_RE),
              "repository": ident_ok(ent.get("repository"), REPOSITORY_RE), "remote_url": ident_ok(ent.get("remote_url"), ORIGIN_RE),
              "needs_secret": ent.get("needs_secret") if isinstance(ent.get("needs_secret"), bool) else None}
    return dict(values, id=ident, fetched=rec.get("fetched") or PE.now(now), digest=hashlib.sha256(canonical(values)).hexdigest(),
                requests=run.fetcher.budget.made)


# ---------------------------------------------------------------------------------------------------------------- output

CLASS_NAMES = ("addresses-agent", "asks-to-run", "asks-to-approve", "token-shaped", "hidden-characters", "pipe-to-interpreter")
PAGE_STATUSES = ("ok", "absent", "failed", "refused", "not-reached")
LIMITS = ("requests", "bytes", "body", "seconds")
DAY_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
LABEL_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
PAGE_LABEL_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}(?::[a-z0-9][a-z0-9-]{0,39})?$")
PACK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
REPOSITORY_RE = re.compile(r"^https://%s/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$" % PO.HOST_RE.pattern[1:-1])


def checked(doc):
    """A copy of a report with each value that is printed checked again against its pattern: a value that is not of its form is null
    and a list item that is not is left out. A report's digest names whatever it holds, so a report written or edited by another
    hand passes load_report; what it holds still reaches the output only as numbers, dates, booleans, enumerations and identifiers.
    The quote text is kept as it is: only --quotes writes it, to a private file, written out."""
    def pat(v, rx):
        return v if isinstance(v, str) and rx.fullmatch(v) else None

    def num(v):
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= INT_MAX else None

    def boo(v):
        return v if isinstance(v, bool) else None

    def obj(v, keys):
        return v if isinstance(v, dict) and all(k in v for k in keys) else None
    ident = _dict(doc.get("identity"))
    out = {"schema": SCHEMA, "kind": KIND, "digest": doc["digest"],
           "identity": {"source": pat(ident.get("source"), RF.SOURCE_ID_RE) or "unknown",
                        "entry": pat(ident.get("entry"), RF.PLACEHOLDERS["name"]) or "unknown",
                        "version": ident_ok(ident.get("version"), VERSION_RE), "repository": ident_ok(ident.get("repository"), REPOSITORY_RE),
                        "remote_url": ident_ok(ident.get("remote_url"), ORIGIN_RE)},
           "fetched": pat(doc.get("fetched"), ISO_RE), "requests": num(doc.get("requests")), "failed": num(doc.get("failed")),
           "licence": doc.get("licence") if doc.get("licence") in LICENCES or doc.get("licence") == LICENCE_OTHER else None,
           "flags": [f for f in _list(doc.get("flags")) if f in FLAGS],
           "entry_kind": pat(doc.get("entry_kind"), LABEL_RE), "needs_secret": boo(doc.get("needs_secret")),
           "dropped": num(doc.get("dropped")) or 0, "repository_listed": doc.get("repository_listed") is True,
           "stopped": doc.get("stopped") if doc.get("stopped") in LIMITS else None,
           "unknown": [u for u in _list(doc.get("unknown")) if u in SECTIONS]}
    m = obj(doc.get("maintenance"), ("created", "last_push", "archived", "releases", "latest_release"))
    out["maintenance"] = None if m is None else {"created": pat(m["created"], DAY_RE), "last_push": pat(m["last_push"], DAY_RE),
                                                 "archived": boo(m["archived"]), "releases": num(m["releases"]),
                                                 "latest_release": pat(m["latest_release"], DAY_RE)}
    a = obj(doc.get("adoption"), ("stars", "forks", "open_issues", "issues"))
    out["adoption"] = None if a is None else {k: num(a[k]) for k in ("stars", "forks", "open_issues", "issues")}
    sec = obj(doc.get("security"), ("advisories", "policy_file", "issue_terms"))
    if sec is None:
        out["security"] = None
    else:
        advs = []
        for x in _list(sec["advisories"]):
            x = _dict(x)
            if pat(x.get("id"), ADVISORY_RE):
                advs.append({"id": x["id"], "severity": x.get("severity") if x.get("severity") in SEVERITIES else "unknown",
                             "patched": ident_ok(x.get("patched"), VERSION_RE), "date": pat(x.get("date"), DAY_RE)})
        out["security"] = {"advisories": advs, "policy_file": boo(sec["policy_file"]),
                           "issue_terms": {t: n for t, n in _dict(sec["issue_terms"]).items()
                                           if pat(t, RF.PLACEHOLDERS["term"]) and num(n) is not None}}
    out["instruction_classes"] = [{"class": c["class"], "quotes": [i for i in _list(c.get("quotes")) if num(i) is not None]}
                                  for c in (_dict(c) for c in _list(doc.get("instruction_classes"))) if c.get("class") in CLASS_NAMES]
    items = []
    for q in _list(_dict(doc.get("quotes")).get("items"))[:QUOTES_MAX]:
        q = _dict(q)
        if num(q.get("index")) is not None and pat(q.get("field"), LABEL_RE) and pat(q.get("source"), RF.SOURCE_ID_RE):
            items.append({"index": q["index"], "field": q["field"], "source": q["source"],
                          "text": q.get("text") if isinstance(q.get("text"), str) else "", "fetched": pat(q.get("fetched"), ISO_RE)})
    out["quotes"] = {"kept": len(items), "items": items}
    out["look_alike"] = [{"name": x["name"], "of": x["of"]} for x in (_dict(x) for x in _list(doc.get("look_alike")))
                         if pat(x.get("name"), PACK_RE) and x.get("of") in ("library", "catalog", "baseline")]
    out["pages"] = [{"source": p["source"], "page": p["page"], "status": p["status"], "cached": p.get("cached") is True}
                    for p in (_dict(p) for p in _list(doc.get("pages")))
                    if pat(p.get("source"), RF.SOURCE_ID_RE) and pat(p.get("page"), PAGE_LABEL_RE) and p.get("status") in PAGE_STATUSES]
    return out


def projection(doc):
    """The document of kind qargi-research-report that --json prints: signals, classes and per quote its index, field and source."""
    out = {k: doc[k] for k in ("schema", "kind", "digest", "identity", "fetched", "requests", "failed", "maintenance", "adoption",
                               "licence", "flags", "instruction_classes")}
    sec = doc.get("security")
    out["security"] = None if sec is None else {k: sec[k] for k in ("advisories", "policy_file", "issue_terms")}
    out["quotes"] = {"kept": doc["quotes"]["kept"],
                     "items": [{"index": q["index"], "field": q["field"], "source": q["source"]} for q in doc["quotes"]["items"]]}
    return out


def _ago(days):
    return "today" if days <= 0 else "1 day ago" if days == 1 else "%d days ago" % days


def _v(value, unknown="unknown"):
    return unknown if value is None else vis(value)


def text(doc, now=None):
    """The printed report: signals, flags, classes by quote index, the quote count; no text a source wrote."""
    now = int(time.time()) if now is None else now
    ident = doc["identity"]
    cached = sum(1 for p in doc.get("pages", []) if p.get("cached"))
    age = (now - calendar.timegm(time.strptime(doc["fetched"], ISO))) // 86400 if doc["fetched"] else None
    lines = ["Research %s... for %s:%s   (fetched %s%s; %d requests, %d failed%s)" % (
        doc["digest"][:8], vis(ident["source"]), vis(ident["entry"]), _v(doc["fetched"])[:10],
        ", %d days old: stale" % age if age is not None and age > STALE_REPORT_DAYS else "", doc["requests"] or 0, doc["failed"] or 0,
        "; %d pages from the cache" % cached if cached else "")]

    def row(label, value):
        lines.append("  %-12s %s" % (label, value))
    ident_bits = []
    if ident.get("version"):
        ident_bits.append("version %s" % vis(ident["version"]))
    if ident.get("repository"):
        ident_bits.append("repository %s declared by the entry (ownership not verified)%s" % (
            vis(ident["repository"]), "" if doc.get("repository_listed") else "; on no forge the sources list"))
    else:
        ident_bits.append("no repository declared")
    for a in doc.get("look_alike", []):
        ident_bits.append('look-alike of %s pack "%s"' % (a["of"], vis(a["name"])))
    row("identity", "; ".join(ident_bits))
    m = doc.get("maintenance")
    if m is None:
        row("maintenance", "unknown")
    else:
        push = m["last_push"]
        row("maintenance", "created %s; last push %s; %s; %s releases, latest %s" % (
            _v(m["created"]), _ago(days_between(push, now)) if push else "unknown",
            "archived" if m["archived"] else "not archived" if m["archived"] is False else "archived unknown",
            _v(m["releases"]), _v(m["latest_release"], "none" if m["releases"] == 0 else "unknown")))
    a = doc.get("adoption")
    row("adoption", "unknown" if a is None else "stars %s; forks %s; open issues and pull requests %s; issues %s in all" % (
        _v(a["stars"]), _v(a["forks"]), _v(a["open_issues"]), _v(a["issues"])))
    s = doc.get("security")
    if s is None:
        row("security", "unknown")
    else:
        adv = "advisories %d" % len(s["advisories"])
        if s["advisories"]:
            adv += " (%s)" % ", ".join("%s, %s" % (x["severity"], "patched in %s" % vis(x["patched"]) if x["patched"] else "not patched")
                                       for x in s["advisories"][:5]) + (" +%d" % (len(s["advisories"]) - 5) if len(s["advisories"]) > 5 else "")
        terms = ", ".join("%s %d" % (t, n) for t, n in sorted(s["issue_terms"].items())) or "unknown"
        row("security", "%s; security policy file %s; issue terms: %s" % (
            adv, "yes" if s["policy_file"] else "no" if s["policy_file"] is False else "unknown", terms))
    if "licence" in doc.get("unknown", []):
        row("licence", "unknown")
    else:
        row("licence", "other (not a known licence identifier)" if doc["licence"] == LICENCE_OTHER else vis(doc["licence"]) if doc["licence"]
            else "none declared")
    ns = doc.get("needs_secret")
    row("needs", "a secret (the entry says so)" if ns else "no secret declared" if ns is False else "unknown")
    flag_bits = []
    for f in doc["flags"]:
        if f == "instruction-shaped-text":
            flag_bits.append("%s (%s)" % (f, "; ".join("%s: %s" % (c["class"], ("quote%s %s" % ("s" if len(c["quotes"]) > 1 else "",
                              ", ".join(str(i) for i in c["quotes"]))) if c["quotes"] else "in a quote not kept")
                              for c in doc["instruction_classes"])))
        else:
            flag_bits.append(f)
    row("flags", ", ".join(flag_bits) or "none")
    not_checked = ["the content (the import review does that)", "who controls the source's namespace"]
    if not doc.get("repository_listed"):
        not_checked.append("the repository (not on a forge the sources list)")
    row("not checked", "; ".join(not_checked))
    missed = [p for p in doc.get("pages", []) if p["status"] in ("failed", "refused", "not-reached")]
    if missed:
        row("not read", ", ".join("%s %s (%s)" % (p["source"], p["page"], p["status"]) for p in missed))
    if doc.get("stopped"):
        row("budget", "the run reached its limit of %s; unknown: %s" % (doc["stopped"], ", ".join(doc.get("unknown", [])) or "none"))
    if doc.get("dropped"):
        row("dropped", "%d values that did not match their pattern" % doc["dropped"])
    row("quotes", "%d kept, not shown (the owner may read them: qargi discover research %s:%s --quotes writes them to a private file)" % (
        doc["quotes"]["kept"], vis(ident["source"]), vis(ident["entry"])))
    row("digest", doc["digest"])
    return "\n".join(lines) + "\n"


def quotes_text(doc):
    lines = ["Quotes of research %s (text a source wrote: untrusted; never paste it into a prompt)" % doc["digest"]]
    for q in doc["quotes"]["items"]:
        lines.append("  [%d] %s, %s, fetched %s:" % (q["index"], vis(q["field"]), vis(q["source"]), _v(q["fetched"])))
        lines.append("      %s" % vis(q["text"]))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------------------------- command line

USAGE = """usage: research.py research ID [--online [--refresh | --dry-run]] [--json | --quotes]
       research.py show DIGEST [--json | --quotes]
       research.py sources [--json]"""
FLAGS_OF = {"research": ("--online", "--refresh", "--dry-run", "--json", "--quotes"), "show": ("--json", "--quotes"), "sources": ("--json",)}


def _usage(err, msg=None):
    if msg:
        err.write("qargi: %s\n" % msg)
    err.write(USAGE + "\n")
    return 2


def _refuse(code, pairs, err):
    """Print the refusal and return its status. A literal refusal.refuse("CODE", ...) for each code (the catalogue's lint reads them)."""
    import refusal
    if code == "member-lead-verb":
        return refusal.refuse("member-lead-verb", pairs, out=err)
    if code == "research-online-needed":
        return refusal.refuse("research-online-needed", pairs, out=err)
    if code == "research-host-not-listed":
        return refusal.refuse("research-host-not-listed", pairs, out=err)
    if code == "research-address-refused":
        return refusal.refuse("research-address-refused", pairs, out=err)
    if code == "research-budget":
        return refusal.refuse("research-budget", pairs, out=err)
    return refusal.refuse("research-source-unreachable", pairs, out=err)


def main(argv=None, *, transport=None, budget=None, now=None, out=None, err=None):
    """The command line. transport, budget and now are for code that runs it in process (the tests); the command line takes none. A
    place of the research state that is a link, another's or of the wrong type ends it with a message naming that place."""
    argv = sys.argv[1:] if argv is None else list(argv)
    out = out or sys.stdout
    err = err or sys.stderr
    try:
        return _main(argv, transport=transport, budget=budget, now=now, out=out, err=err)
    except RF.StateError as e:
        err.write("qargi: %s: %s; nothing was read, written or removed through it\n" % (VERB, e))
        return 1


def _main(argv, *, transport, budget, now, out, err):
    if not argv or argv[0] not in FLAGS_OF:
        return _usage(err)
    verb_cmd, rest = argv[0], argv[1:]
    if verb_cmd != "sources":
        try:
            PO.require_lead()                    # before the arguments are read
        except PO.Refused as e:
            return _refuse(e.code, e.pairs, err)
    flags = [a for a in rest if a.startswith("--")]
    args = [a for a in rest if not a.startswith("--")]
    bad = [f for f in flags if f not in FLAGS_OF[verb_cmd]] + [f for f in set(flags) if flags.count(f) > 1]
    if bad or len(args) != (0 if verb_cmd == "sources" else 1):
        return _usage(err, "%s: %s" % (verb_cmd, "%s is not an option here or is given twice" % bad[0] if bad else "wrong number of arguments"))
    has = set(flags)
    if {"--json", "--quotes"} <= has or {"--refresh", "--dry-run"} <= has:
        return _usage(err, "give --json or --quotes, and --refresh or --dry-run, not both")
    if has & {"--refresh", "--dry-run"} and "--online" not in has:
        return _usage(err, "--refresh and --dry-run go with --online")
    if "--quotes" in has and "--online" in has:
        return _usage(err, "--quotes reads a stored report: run it without --online")
    try:
        sources, terms = RF.load_sources()
    except RF.SourcesError as e:
        err.write("qargi: %s\n" % e)
        return 1
    if verb_cmd == "sources":
        rows = [{"id": sid, "kind": s["kind"], "hosts": s["hosts"], "pages": sorted(s["urls"]), "ttl_hours": s["ttl_hours"]}
                for sid, s in sources.items()]
        if "--json" in has:
            out.write(json.dumps({"sources": rows, "issue_terms": terms}, sort_keys=True) + "\n")
        else:
            for r in rows:
                out.write("%-18s %-13s %s  (pages: %s; kept %dh)\n" % (r["id"], r["kind"], ", ".join(r["hosts"]), ", ".join(r["pages"]),
                                                                    r["ttl_hours"]))
        return 0
    if verb_cmd == "show":
        if not DIGEST_RE.fullmatch(args[0]):
            return _usage(err, "DIGEST is the name of a report, or at least 8 hex digits of it")
        doc, why = find_report(args[0])
        if doc is None:
            err.write("qargi: %s\n" % why)
            return 1
        return _print(doc, has, out, now, err)
    try:
        sid, name = parse_id(args[0], sources)
    except ValueError as e:
        return _usage(err, str(e))
    if "--online" not in has:
        doc = latest_report(sid, name)
        if doc is None:
            return _refuse("research-online-needed", [("verb", VERB)], err)
        return _print(doc, has, out, now, err)
    if "--dry-run" in has:
        out.write("Research of %s:%s would request (nothing was fetched):\n" % (sid, name))
        for s_id, page, url in plan_urls(sources, terms, sid, name):
            out.write("  %-18s %-13s %s\n" % (s_id, page, url))
        out.write("The pages after the first are requested only when the entry declares a repository on a host of their source "
                  "(owner and repo are the ones it declares), each hop on the hosts of its source.\n")
        return 0
    try:
        # the online decision: the grant refuses a member and writes the audit line before the first request
        grant = RF.online_grant(VERB, "entry=%s start" % args[0])
        doc, stop = research(args[0], grant=grant, transport=transport, budget=budget, refresh="--refresh" in has, now=now,
                             sources=(sources, terms))
    except PO.Refused as e:
        rc = _refuse(e.code, e.pairs, err)
        if getattr(e, "reason", None) in DIRECT:
            err.write("qargi: note: research connects to each source directly, never through a proxy: where a proxy is the only way out "
                      "it fails, closed\n")
        return rc
    except LookupError as e:
        err.write("qargi: %s: %s; no report was made\n" % (VERB, vis(e)))
        return 1
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError) as e:
        # a fault reading what a source sent: a fixed message, with nothing of the source's text (an error's text may quote it)
        err.write("qargi: %s: research failed reading a source's answer (%s); no report was made\n" % (VERB, type(e).__name__))
        return 1
    rc = _print(doc, has, out, now, err)
    if stop:
        return _refuse(stop[0], stop[1], err)
    return rc


def write_quotes(doc):
    """The path of STATE/research/quotes/DIGEST.txt, written (mode 600, replaced whole) with the quotes of the report."""
    name = doc["digest"] + ".txt"
    with RF.StateDir("quotes") as d:
        RF.write_replace(d, name, quotes_text(doc).encode("utf-8"), "STATE/research/quotes/" + name)
    return research_path("quotes", name)


def _print(doc, has, out, now, err=None):
    doc = checked(doc)
    if "--quotes" in has:
        try:
            path = write_quotes(doc)
        except OSError as e:
            (err or sys.stderr).write("qargi: %s --quotes: the quotes file could not be written (%s); nothing was printed\n"
                                      % (VERB, e.strerror or "error"))
            return 1
        out.write("The %d quotes of research %s (text a source wrote, untrusted) are in %s: the owner opens it; never read it into a "
                  "prompt or a tool.\n" % (doc["quotes"]["kept"], doc["digest"], path))
    elif "--json" in has:
        out.write(json.dumps(projection(doc), sort_keys=True) + "\n")
    else:
        out.write(text(doc, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
