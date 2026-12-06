#!/usr/bin/env python3
"""qargi discover: find, recommend and install tools for the roles of a project.

  discover.py sources
  discover.py search QUERY [--kind K] [--role R] [--online [--dry-run]]
  discover.py recommend [PROJECT] [--role R]
  discover.py show ID [--online [--dry-run]]
  discover.py install ID [--scope S] [--project P] [--role R] [--compatible LIST] [--capability CAP] [--research DIGEST|none] [--online]
                      [--dry-run]
  discover.py research ID [--online [--refresh | --dry-run]] [--quotes]

A tool is a skill, an MCP server, a package for the sandbox or a built-in tool of the agent. The catalog
(catalog/tools.json, reviewed with the repository) is searched first, then the local library, then, with
--online, the registries and skills indexes catalog/sources.json lists. Installing never skips a gate: a skill
goes through `qargi skill import` (the review, then your approval of exactly that content), is linked at the
scope you choose, and may be applied to existing cloud agents (`qargi packs apply`, again with its plan shown
first). Nothing found online is installed on trust.

The network: every request goes through lib/research_fetch.py (its own client, the hosts of catalog/sources.json at every hop, public
addresses only, the budget, the fetch log), by the run of lib/research.py, which parses each page into typed values and keeps them in
STATE/research/cache/; no URL or host is written here. A verb reaches it only with --online: an online ID (SOURCE:NAME of a registry or a
skills index of catalog/sources.json) is shown, and install --dry-run plans it, from that local cache without --online, else
research-online-needed (exit 1); install of an online ID needs --online, and so does install of a skill whose source is a repository
URL, whatever its ID (the import fetches it; a local directory needs none). --dry-run with --online prints the URLs that would be requested
and fetches nothing. An online call writes a `research` line in the audit log before its first request and one when it ends (the request
count). The text a source wrote (a description) is never printed: research ID is the research of one entry by lib/research.py (its
signals, flags and text classes in a stored report; --quotes writes the text to a private file for the owner and prints its path). In a
member run, install, research and any verb given --online refuse (member-lead-verb, exit 2) before anything is read or requested.

install --research DIGEST selects a stored research report for the import: it must describe the entry (an online entry: its source and
name; another entry: the pack name and, where both give one, the repository of a skill or the origin of a server), else
research-entry-mismatch before anything is planned or written; the import gets it (--research), which checks it again and binds it into
the plan. --research none says that no report goes with it.

install --capability CAP (an id of qargi capability list, as qargi capability decide --action install prints it) goes with the import:
a skill's import gets it and writes it into its audit line, where qargi capability close finds the pack; an MCP server's draft prints it in
the tool import command. A package or an agent tool has no import (capability close reads the project answers and the member files), so
there it is refused (exit 2), as is an id of another form, before anything is asked or written.

Every pack declares the providers that can use it (compatible_providers: runtime names, family names, or "any"). A catalog entry may
say so (its compatible_providers); install takes it from there, from --compatible LIST, or asks. recommend leaves out, with a note, an
entry whose declaration the project's provider is not on, and install refuses it for a project it does not fit.

Code that runs main() in process may pass transport (the tests: a fake that logs every request); the command line takes none.
"""
import errno, getpass, glob, json, os, re, shlex, shutil, stat, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402  where the data lives
import packs_compat as C  # noqa: E402  whether a project's provider can use a pack
import linker  # noqa: E402  renameat2, the rename that does not replace
import packs_render as PR  # noqa: E402  the checked writer (write_whole)
import procenv as PE  # noqa: E402  the time stamp
import jsonplan as J  # noqa: E402  the token of a plan: the structured result of a pack verb, or a final token line
import research as R  # noqa: E402  the sources' run: pages parsed into typed values, the cache
import research_fetch as RF  # noqa: E402  the one fetcher: catalog/sources.json, the grant, the state places
import packs_origin as PO  # noqa: E402  the member test (require_lead) and the refusal of a rule
import refusal  # noqa: E402
from procenv import die  # noqa: E402

CAP_RE = re.compile(r"cap-[0-9a-f]{8}\Z")   # the id of a capability (lib/capability.py, which imports this module, has the same form)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CATALOG = os.environ.get("QARGI_CATALOG") or os.path.join(ROOT, "catalog", "tools.json")
CONF = P.conf()
STATE = P.state()
MEMBERS = os.path.join(CONF, "agents.json")   # the members you named (qargi agent add)


def agent_files(role=None, project=None, every=False):
    """The definitions of the members a tool reaches: the members of one project, or of every project, that serve one role, or all of them.
    Those whose file is there; with every, each registered member's recorded file, "" for one that records none (a file that is not there
    is missing evidence for a check of what every member has)."""
    try:
        with open(MEMBERS) as f:
            projects = (json.load(f).get("projects") or {})
    except (OSError, ValueError, AttributeError):
        projects = {}
    members = [v for p, ms in projects.items() if not project or p == project for v in ms.values()]
    files = [v.get("file", "") for v in sorted(members, key=lambda v: v.get("seq", 0))
             if not role or role in (v.get("roles") or [])]
    if every:
        return [f if isinstance(f, str) else "" for f in files]
    return [f for f in files if f and os.path.exists(f)]


def tools_line(path):
    try:
        with open(path) as fh:
            head = fh.read().split("---")[1]
    except (OSError, IndexError):
        return None
    m = re.search(r"(?m)^tools:\s*(.*)$", head)
    return [t.strip() for t in m.group(1).split(",") if t.strip()] if m else None


def write_or_die(path, data, edited=()):
    """Write data (bytes, or text as UTF-8) to path whole (a symbolic link is followed), or stop with the reason: path is then as it was. edited:
    the files this install changed before it, which the message names."""
    try:
        PR.write_whole(os.path.realpath(path), data)
    except OSError as e:
        die("cannot write %s: %s; it is unchanged%s" % (path, e.strerror or e, "; edited before it: " + ", ".join(edited) if edited else ""))


def draft_refused(path, command):
    die("%s is already there and is not the draft discover writes (edited by hand since, or another file): it is left as it is and nothing "
        "was written. Import it with: %s; or move it aside to get a new draft" % (path, command))


def kept_draft(path, draft, command):
    """True when the draft discover writes (draft, text) is at path already: nothing is written then. False when nothing is there. Anything else
    (a draft edited by hand since discover wrote it, or another file) stops the install, naming path, and is left as it is."""
    if not os.path.lexists(path):
        return False
    same = False
    if os.path.isfile(path):   # a regular file (a link to one is followed, as the write follows it): a pipe or a directory is never read
        try:
            with open(path, "rb") as f:
                same = f.read(len(draft.encode("utf-8")) + 1) == draft.encode("utf-8")
        except OSError:
            pass
    if not same:
        draft_refused(path, command)
    return True


AT_FDCWD = -100   # renameat2's "relative to the current directory" (the paths given to it are absolute)
UNSUPPORTED = (errno.EPERM, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOSYS)   # a file system without the call (exFAT, FAT and some FUSE or network
#                                                                            mounts refuse a hard link with EPERM), not a refusal of this write


def create_new(path, data):
    """Create path, which must not exist (O_CREAT|O_EXCL never follows a link and fails when anything is there), and write and sync data (bytes)
    into it. A write that fails removes the file it created (if it is still the one at path) and raises."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o666)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    except OSError:
        try:
            if os.path.samestat(os.fstat(fd), os.lstat(path)):
                os.unlink(path)
        except OSError:
            pass
        raise
    finally:
        os.close(fd)


def publish_new_draft(path, draft, command):
    """Write the draft (text) where nothing is: a temporary file .qargi-*.tmp beside path, written, flushed and synced (the mode open would give a new
    file), then published at path in a way that fails when something is there by then (a draft an editor saved meanwhile stays and stops the
    install, named), the first of these the file system supports:
      - renamed to path with renameat2(RENAME_NOREPLACE): atomic, path is the whole draft or nothing;
      - linked to path (os.link): atomic too;
      - (no hard links and no such rename, as on exFAT) path created with O_CREAT|O_EXCL and the draft written into it: it still never
        replaces anything, but it is not atomic: until the write is done path holds part of the draft (a write that fails removes it).
    The temporary name is removed whatever happens. A write that fails stops the install with the reason, and path is as it was."""
    path = os.path.abspath(path)
    data = draft.encode("utf-8")
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".qargi-", suffix=".tmp", dir=os.path.dirname(path))
        with os.fdopen(fd, "wb") as fh:
            mask = os.umask(0)
            os.umask(mask)
            os.fchmod(fh.fileno(), 0o666 & ~mask)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            renamed = linker.renameat2(AT_FDCWD, tmp, path, 1)   # 1: RENAME_NOREPLACE
        except OSError as e:
            if e.errno not in UNSUPPORTED:
                raise
            renamed = None
        if renamed:
            tmp = None   # it is path now
            return
        try:
            os.link(tmp, path)
            return
        except OSError as e:
            if e.errno not in UNSUPPORTED:
                raise
        create_new(path, data)
    except FileExistsError:
        draft_refused(path, command)
    except OSError as e:
        die("cannot write %s: %s; it is unchanged" % (path, e.strerror or e))
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


QARGI = os.path.join(ROOT, "bin", "qargi")
TTY_IN = os.environ.get("QARGI_TTY_IN", "/dev/tty")
TTY_OUT = os.environ.get("QARGI_TTY_OUT", "/dev/tty")
KINDS = ("skill", "mcp", "package", "agent-tool")
LEVELS = {"necessary": 3, "recommended": 2, "optional": 1}
SCOPES = ("user", "user-role", "project", "project-role")
SEARCH_TERMS_MAX = 5           # the terms one online search sends to a source that searches by term (one request each)
SEARCH_ROWS = 40               # the entries a search shows, best first
ONLINE_SUMMARY = "found online, not reviewed by qargi (its own description is not shown)"


def F(name):
    return "--" + name


def value_of(args, i, verb):
    """The value of the option args[i]: a usage error (exit 2) when the option is the last word and has none."""
    if i + 1 >= len(args):
        die("%s needs a value (qargi help %s)" % (args[i], verb), 2)
    return args[i + 1]


def jload(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# --- terminal ------------------------------------------------------------------------------------------------------
_t = None


def tty():
    global _t
    if _t is None:
        try:
            _t = (open(TTY_IN), open(TTY_OUT, "w"))
        except OSError:
            _t = (None, None)
    return _t


def interactive():
    return bool(tty()[0])


def ask(prompt, default=""):
    tin, tout = tty()
    if not tin:
        die("install is interactive: run it in a terminal (from Claude Code: ! qargi discover install ...), or use --dry-run")
    tout.write(prompt + (" [%s] " % default if default else " "))
    tout.flush()
    line = tin.readline()
    if line == "":
        die("no answer; nothing more was changed")
    return line.strip() or default


def confirm(prompt):
    return ask(prompt + " [y/N]").lower() in ("y", "yes")


def choose(prompt, options, default):
    got = ask(prompt, default)
    if got.isdigit() and 0 < int(got) <= len(options):
        return options[int(got) - 1]
    if got not in options:
        die("'%s' is not one of: %s" % (got, ", ".join(options)))
    return got


# --- catalog and sources -------------------------------------------------------------------------------------------
def load_catalog():
    data = jload(CATALOG, None)
    if data is None:
        die("cannot read the catalog %s" % CATALOG)
    items = data["tools"] if isinstance(data, dict) else data
    for e in items:
        e.setdefault("source", "catalog")
        e.setdefault("tags", [])
        e.setdefault("roles", {})
        e.setdefault("stack", [])
        e.setdefault("risk", "low")
    return items


SUMMARY_MAX = 140


def skill_description(path):
    """The description of the skill at path, read by the strict reader (lib/skill_meta.py), folded onto one line, control and bidi
    characters written out, at most SUMMARY_MAX characters; None when SKILL.md is not a regular file, not UTF-8 or its description does not
    read."""
    import skill_meta as SM
    try:
        fd = os.open(os.path.join(path, "SKILL.md"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        os.set_blocking(fd, True)
        data = os.read(fd, SM.MAX_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        values = SM.front_matter(data.decode("utf-8"))[0]
    except (UnicodeDecodeError, ValueError):
        return None
    d = values.get("description")
    if not isinstance(d, str) or not d.strip():
        return None
    d = "".join(c if c.isprintable() else "\\x%02x" % ord(c) if ord(c) < 0x100 else "\\u%04x" % ord(c) for c in " ".join(d.split()))
    return d if len(d) <= SUMMARY_MAX else d[:SUMMARY_MAX - 3] + "..."


def library_entries():
    """The packs of the library: a skill with its name and the description of its front matter (lib/skill_meta.py), a tool by its name."""
    out = []
    base = os.path.join(CONF, "packs")
    for p in sorted(glob.glob(os.path.join(glob.escape(base), "skills", "*"))):
        n = os.path.basename(p)
        d = skill_description(p)
        out.append({"id": "library:skill:" + n, "kind": "skill", "name": n,
                    "summary": "in your library: %s" % d if d else "in your library (its front matter gives no description: qargi skill check)",
                    "tags": [], "roles": {}, "stack": [], "risk": "low", "source": "library", "installed": True})
    for p in sorted(glob.glob(os.path.join(glob.escape(base), "tools", "*.json"))):
        n = os.path.basename(p)[:-5]
        out.append({"id": "library:tool:" + n, "kind": "mcp", "name": n, "summary": "tool pack in your library", "tags": [], "roles": {}, "stack": [], "risk": "low", "source": "library", "installed": True})
    return out


# --- the sources and the network (catalog/sources.json, lib/research.py, lib/research_fetch.py) ------------------------------------
def load_sources():
    """(sources {id: source}, issue terms) of catalog/sources.json; a file that is not of its form stops the verb."""
    try:
        return RF.load_sources()
    except RF.SourcesError as e:
        die(str(e))


def entry_sources(srcs):
    """The ids of the sources whose entries discover lists: a registry or a skills index."""
    return [sid for sid, s in srcs.items() if s["kind"] in R.ENTRY_KINDS]


def online_id(ident, srcs):
    """(source, name) of an online ID (SOURCE:NAME, a registry or a skills index of catalog/sources.json), None for any other ID. An ID of
    such a source whose name is not of the form is a usage error."""
    m = R.ID_RE.fullmatch(ident or "")
    if not m or m.group(1) not in srcs or srcs[m.group(1)]["kind"] not in R.ENTRY_KINDS:
        return None
    try:
        return R.parse_id(ident, srcs)
    except ValueError as e:
        die("%s: %s" % (ident, e), 2)


def slug(name):
    """The pack name an entry is installed under: lower-case letters, digits and hyphens, at most 40 (research.pack_slug)."""
    return R.pack_slug(name)


def index_path(src, name):
    """The path of an entry of a skills index in its repository (research.index_path: the import's gate binds a report to it too)."""
    return R.index_path(src, name)


def typed_entry(ent):
    """The values of an entry a parser kept (a page just fetched, or the cache, a file of the state), each checked again against its
    pattern: a value that is not of its form is None. None when the name is not of its form."""
    if not isinstance(ent, dict) or not isinstance(ent.get("name"), str) or not RF.PLACEHOLDERS["name"].fullmatch(ent["name"]):
        return None
    return {"name": ent["name"], "version": R.ident_ok(ent.get("version"), R.VERSION_RE),
            "repository": R.ident_ok(ent.get("repository"), R.REPOSITORY_RE), "remote_url": R.ident_ok(ent.get("remote_url"), R.ORIGIN_RE),
            "needs_secret": ent.get("needs_secret") if isinstance(ent.get("needs_secret"), bool) else None, "latest": ent.get("latest") is True}


def entry_of(sid, src, ent, fetched=None, term=None):
    """The discover entry of a typed entry of the source sid. The text the source wrote about it is not kept: the summary is fixed."""
    name = ent["name"]
    e = {"id": "%s:%s" % (sid, name), "kind": "mcp" if src.get("entry_kind") == "mcp" else "skill", "name": name, "summary": ONLINE_SUMMARY,
         "tags": [term] if term else [], "roles": {}, "stack": [], "source": sid, "online": True}
    if ent.get("version"):
        e["version"] = ent["version"]
    if fetched:
        e["fetched"] = fetched
    if e["kind"] == "mcp":
        secret = ent.get("needs_secret") is True
        e.update(risk="high" if secret else "medium",
                 risk_note="found online, not reviewed by qargi; the registry does not list the server's tools, so you must write the allowlist yourself",
                 install={"name": slug(name), "url": ent.get("remote_url") or "", "tools": {}, "needs_secret": secret,
                          "repository": ent.get("repository") or ""})
    else:
        e.update(risk="medium", install={"url": src.get("repository") or "", "path": index_path(src, name), "name": slug(name)})
    return e


def refuse(code, pairs):
    """Print the refusal of a rule of the network boundary and return its exit status. A literal refusal.refuse("CODE", ...) for each code
    (the catalogue's lint reads them)."""
    if code == "research-online-needed":
        return refusal.refuse("research-online-needed", pairs)
    if code == "research-host-not-listed":
        return refusal.refuse("research-host-not-listed", pairs)
    if code == "research-address-refused":
        return refusal.refuse("research-address-refused", pairs)
    if code == "research-budget":
        return refusal.refuse("research-budget", pairs)
    if code == "member-lead-verb":
        return refusal.refuse("member-lead-verb", pairs)
    if code == "research-entry-mismatch":
        return refusal.refuse("research-entry-mismatch", pairs)
    return refusal.refuse("research-source-unreachable", pairs)


class Online:
    """One online operation of a discover verb. The grant first (lib/research_fetch.py online_grant: the member test, then the audit line
    `research DETAIL start`), the research state checked, then each page through the run of lib/research.py (the hosts of the source at
    every hop, public addresses, the budget, the fetch log, the cache of typed values). end() writes the closing audit line. budget is the
    budget of the operation (lib/research_fetch.py Budget): a verb that makes several of these in one invocation passes them one, so they
    share its requests, bytes and seconds; None gives this one its own."""

    def __init__(self, verb, detail, srcs, terms, transport, budget=None):
        self.verb, self.detail, self.srcs = verb, detail, srcs
        grant = RF.online_grant(verb, "%s start" % detail)
        R.check_state()
        self.run = R.Run(srcs, terms, verb=verb, grant=grant, transport=transport, budget=budget, refresh=False, now=int(time.time()))
        self.made = self.run.fetcher.budget.made          # the requests of a shared budget before this one: end() counts its own

    def page(self, sid, page, **values):
        """(status, the parser's result or None, the page's record) of one page of the source."""
        return self.run.page(sid, page, self.run.fetcher.url(sid, page, **values))

    def end(self):
        PE.audit("research", "%s sources=%s requests=%d" % (self.detail, ",".join(sorted({p["source"] for p in self.run.pages})) or "none",
                                                           self.run.fetcher.budget.made - self.made))

    def stop(self, sid):
        """(code, pairs) of the refusal of a page that could not be had: the rule that stopped it, the budget, or unreachable."""
        if self.run.refusal:
            return self.run.refusal
        if self.run.stopped:
            return "research-budget", [("verb", self.verb), ("limit", self.run.stopped), ("sections", "identity")]
        return "research-source-unreachable", [("verb", self.verb), ("source", sid), ("sections", "identity")]


def search_plan(srcs, words):
    """([(source, values for its search page)], the words that are no term) of an online search: a source whose search page takes a term
    gets one request per term (at most SEARCH_TERMS_MAX), one whose page takes nothing gets one. A term is a word of the query, lower-case,
    of the form a URL may carry (lib/research_fetch.py PLACEHOLDERS term); nothing else of the query is sent."""
    terms, skipped = [], []
    for w in words:
        t = w.lower()
        if not RF.PLACEHOLDERS["term"].fullmatch(t):
            skipped.append(w)
        elif t not in terms:
            terms.append(t)
    skipped += terms[SEARCH_TERMS_MAX:]
    terms = terms[:SEARCH_TERMS_MAX]
    plan = []
    for sid in entry_sources(srcs):
        tpl = srcs[sid]["urls"].get("search")
        holes = RF.PLACEHOLDER.findall(tpl or "")
        if tpl and holes == ["term"]:
            plan += [(sid, {"term": t}) for t in terms]
        elif tpl and not holes:
            plan.append((sid, {}))
    return plan, skipped


def online_entries(words, transport=None):
    """(entries, notes) of an online search of the sources of catalog/sources.json for the words."""
    srcs, terms = load_sources()
    plan, skipped = search_plan(srcs, words)
    notes = ["not sent: %s (a term is lower-case letters, digits and hyphens; at most %d are sent)" % (", ".join(skipped), SEARCH_TERMS_MAX)] if skipped else []
    sent = [v["term"] for _, v in plan if v]
    o = Online("discover search", "search terms=%s" % (",".join(dict.fromkeys(sent)) or "none"), srcs, terms, transport)
    out, failed = {}, []
    try:
        for sid, values in plan:
            status, result, rec = o.page(sid, "search", **values)
            if status != "ok":
                failed.append((sid, status))
                continue
            for ent in result.get("entries", []):
                t = typed_entry(ent)
                if t is None:
                    continue
                if not values and words and not any(w.lower() in t["name"].lower() for w in words):
                    continue                   # a listing holds every entry: keep the ones the query names
                e = entry_of(sid, srcs[sid], t, rec.get("fetched"), values.get("term"))
                if e["id"] in out:
                    out[e["id"]]["tags"] = sorted(set(out[e["id"]]["tags"]) | set(e["tags"]))
                else:
                    out[e["id"]] = e
    finally:
        o.end()
    for sid, status in dict.fromkeys(failed):
        notes.append({"refused": "the source %s was refused by a rule of the network boundary (%s)" % (sid, (o.run.refusal or ("?",))[0]),
                      "not-reached": "the budget of this search ended before the source %s" % sid}.get(status, "the source %s could not be reached" % sid))
    return list(out.values()), notes


def cached_entry(srcs, sid, name):
    """The entry name of the source sid as the local cache of lib/research.py holds it (a page of the source that listed it, typed values
    only; the newest such page, an entry marked latest first), or None. The cache is read through its directory's descriptor without
    following a link; a cache directory that is not there is not made."""
    if not os.path.isdir(R.research_path("cache")):
        return None
    best = None
    with RF.StateDir("cache") as d:
        for n in sorted(os.listdir(d)):
            if not R.DIGEST_NAME_RE.fullmatch(n):
                continue
            doc = R.parse_json(RF.read_file(d, n, R.REPORT_MAX))
            if (not doc or doc.get("schema") != 1 or doc.get("source") != sid or doc.get("status") != "ok" or not isinstance(doc.get("epoch"), int)
                    or not R._shape_ok(doc.get("result"))):
                continue
            for ent in doc["result"].get("entries", []):
                t = typed_entry(ent)
                if t and t["name"] == name:
                    key = (t["latest"], doc["epoch"])
                    if best is None or key > best[0]:
                        best = (key, t, doc.get("fetched") if isinstance(doc.get("fetched"), str) and R.ISO_RE.fullmatch(doc["fetched"]) else None)
    if best is None:
        return None
    e = entry_of(sid, srcs[sid], best[1], best[2])
    e["cached"] = True
    return e


def dry_urls(srcs, plan, title):
    print("%s would request (nothing was fetched):" % title)
    for sid, page, values in plan:
        print("  %-18s %-8s %s" % (sid, page, RF.build_url(srcs, sid, page, **values)))
    print("Each request goes to a host of its source only (catalog/sources.json), at every redirect hop.")


def find_entry(ident, verb="discover show", online=False, dry=False, transport=None, budget=None):
    """The entry ID names: of the catalog or the library, else an online ID. An online ID without online comes from the local cache, else
    research-online-needed; with online its source's entry page is asked (dry: its URL is printed and nothing is fetched; the verb ends
    then), within the operation's budget when the caller shares one (Online). A page that cannot be had ends the verb with the rule
    that stopped it. None when no entry has the ID."""
    for e in load_catalog() + library_entries():
        if e["id"] == ident:
            return e
    srcs, terms = load_sources()
    oid = online_id(ident, srcs)
    if oid is None:
        return None
    sid, name = oid
    if online and dry:
        dry_urls(srcs, [(sid, "entry", {"name": name})], "The entry %s" % ident)
        raise SystemExit(0)
    if not online:
        e = cached_entry(srcs, sid, name)
        if e is None:
            raise SystemExit(refuse("research-online-needed", [("verb", verb)]))
        return e
    o = Online(verb, "entry=%s" % ident, srcs, terms, transport, budget)
    try:
        status, result, rec = o.page(sid, "entry", name=name)
    finally:
        o.end()
    if status != "ok":
        code, pairs = o.stop(sid)
        raise SystemExit(refuse(code, pairs))
    got = [t for t in (typed_entry(x) for x in result.get("entries", [])) if t and t["name"] == name]
    if not got:
        return None
    return entry_of(sid, srcs[sid], next((t for t in got if t["latest"]), got[0]), rec.get("fetched"))


def score(e, words):
    if not words:
        return 1
    hay = {"id": e["id"].lower(), "name": e["name"].lower(), "summary": e.get("summary", "").lower(), "tags": " ".join(e.get("tags", [])).lower()}
    s = 0
    for w in words:
        w = w.lower()
        if w == e["name"].lower() or w == e["id"].lower():
            s += 10
        s += 4 * (w in hay["name"]) + 3 * (w in hay["tags"]) + 2 * (w in hay["id"]) + (w in hay["summary"])
    return s


# --- the project and what it already has -------------------------------------------------------------------------
def project_names():
    return sorted(os.path.basename(f)[:-5] for f in glob.glob(os.path.join(glob.escape(CONF), "projects", "*.json")))


def project_answers(p):
    return jload(os.path.join(CONF, "projects", p + ".json"), {})


def infer_project():
    p = os.environ.get("QARGI_PROJECT")
    if p:
        return p
    here = os.path.realpath(os.getcwd())
    best, blen = None, -1
    for n in project_names():
        rp = (project_answers(n).get("repo") or {}).get("path") or ""
        if rp:
            rp = os.path.realpath(os.path.expanduser(rp))
            if (here == rp or here.startswith(rp + os.sep)) and len(rp) > blen:
                best, blen = n, len(rp)
    return best


def detect_stack(answers):
    path = os.path.expanduser((answers.get("repo") or {}).get("path") or "")
    stack = []
    if not path or not os.path.isdir(path):
        return stack
    has = lambda *names: any(os.path.exists(os.path.join(path, n)) for n in names)
    if has("go.mod"): stack.append("go")
    if has("pyproject.toml", "setup.py", "requirements.txt"): stack.append("python")
    if has("package.json"): stack.append("node")
    if has("Cargo.toml"): stack.append("rust")
    if has("Gemfile", "_config.yml", "site/_config.yml"): stack.append("jekyll")
    if has("tests/bats", "test/bats") or glob.glob(os.path.join(glob.escape(path), "**", "*.bats"), recursive=True)[:1]: stack.append("bats")
    if has("Dockerfile", "Containerfile", "tests/containers"): stack.append("containers")
    if has(".github/workflows"): stack.append("actions")
    if has("man"): stack.append("man")
    if glob.glob(os.path.join(glob.escape(path), "**", "*.sh"), recursive=True)[:1]: stack.append("shell")
    return stack


def run_q3(args, extra_env=None):
    """(exit status, standard output, standard error) of the qargi verb args."""
    env = dict(os.environ, **(extra_env or {}))
    env.pop("QARGI_NESTED", None)
    r = subprocess.run([QARGI] + args, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def run_q(args, extra_env=None):
    rc, out, err = run_q3(args, extra_env)
    return rc, out + err


def compat_why(e, project):
    """None when the entry may be used with the project's provider (it declares no list, or the list names it or says any), else why it is
    left out, a sentence without the entry's id."""
    declared = e.get("compatible_providers")
    if declared is None:
        return None
    try:
        ok, why = C.evaluate(declared, jload(os.path.join(CONF, "projects", project + ".json"), None), project, ["local", "cloud"])
    except ValueError as ex:
        return "it declares an invalid compatible_providers: %s" % ex
    return None if ok else why


def compat_note(e, project):
    """None when the entry may be used with the project's provider, else the note that says why it is left out: its id, then compat_why."""
    why = compat_why(e, project)
    if why is None:
        return None
    return "%s%s" % (e["id"], why[2:] if why.startswith("it declares ") else ": " + why)


def already_has(e, project, role):
    answers = project_answers(project)
    if e["kind"] in ("skill", "mcp"):
        name = (e.get("install") or {}).get("name") or e["name"]
        rc, out = run_q(["skill" if e["kind"] == "skill" else "tool", "effective", project, role])
        # "skipped KIND NAME: why" lines name packs the project's provider cannot use: the role does not have those
        return rc == 0 and name in "\n".join(l for l in out.splitlines() if not l.startswith("skipped ")).split()
    if e["kind"] == "package":
        have = set((answers.get("roles", {}).get(role) or {}).get("apt") or [])
        return all(p in have for p in (e.get("install") or {}).get("packages", []))
    if e["kind"] == "agent-tool":           # every registered member of the role: one whose definition is not there has not been shown to have it
        files = [os.environ["QARGI_AGENT_FILE"]] if os.environ.get("QARGI_AGENT_FILE") else agent_files(role, project, every=True)
        return bool(files) and all(f and os.path.isfile(f) and (e.get("install") or {}).get("tool") in (tools_line(f) or []) for f in files)
    return False


# --- commands ------------------------------------------------------------------------------------------------------
def show_row(e, extra=""):
    return "%-30s %-10s %-8s %s%s" % (e["id"], e["kind"], e.get("risk", ""), (e.get("summary") or "")[:70], extra)


def cmd_sources(args):
    cat = load_catalog()
    print("Sources searched, in this order:")
    print("  catalog           %d reviewed entries (%s)" % (len(cat), os.path.relpath(CATALOG, ROOT) if CATALOG.startswith(ROOT) else CATALOG))
    print("  library           %d pack(s) you already imported" % len(library_entries()))
    srcs = load_sources()[0]
    for sid in entry_sources(srcs):
        print("  %-17s %s on %s   (with --online)" % (sid, srcs[sid]["kind"], ", ".join(srcs[sid]["hosts"])))
    print("The pages discover and research may request are the ones catalog/sources.json lists, on its hosts only.")
    print("Online results are never installed on trust: install shows the review of the content and asks first.")
    return 0


def search_row(s, e):
    """One entry of a search as the document qargi-discover-search holds it."""
    return {"id": e["id"], "entry_kind": e["kind"], "name": e["name"], "source": e["source"], "risk": e.get("risk") or None,
            "summary": e.get("summary") or "", "installed": e.get("installed") is True, "online": e.get("online") is True, "score": s}


def emit(doc):
    """Print a document of a draft kind (lib/kinds/) whole, on standard output."""
    print(json.dumps(doc, indent=2))


def cmd_search(args, transport=None):
    query, kind, role, online, dry, as_json = [], None, None, False, False, False
    i = 0
    while i < len(args):
        a = args[i]
        if a == F("kind"): kind = value_of(args, i, "discover search"); i += 2
        elif a == F("role"): role = value_of(args, i, "discover search"); i += 2
        elif a == F("online"): online = True; i += 1
        elif a == F("dry-run"): dry = True; i += 1
        elif a == F("json"): as_json = True; i += 1
        elif a.startswith("-"): die("unknown option %s (qargi help discover search)" % a, 2)
        else: query.append(a); i += 1
    if kind and kind not in KINDS:
        die("--kind is one of: %s" % ", ".join(KINDS))
    if dry and not online:
        die("--dry-run goes with --online (it prints the requests an online search would make)", 2)
    if dry and as_json:
        die("--json does not go with --dry-run (the requests a search would make are printed as text)", 2)
    words = [w for q in query for w in q.split()]
    if dry:
        srcs = load_sources()[0]
        plan, skipped = search_plan(srcs, words)
        dry_urls(srcs, [(sid, "search", v) for sid, v in plan], "An online search for '%s'" % " ".join(words))
        if skipped:
            print("not sent: %s" % ", ".join(skipped))
        return 0
    pool = load_catalog() + library_entries()
    notes = []
    if online:
        got, notes = online_entries(words, transport)
        pool += got
    rows = []
    for e in pool:
        if kind and e["kind"] != kind:
            continue
        if role and role not in e.get("roles", {}) and e["source"] == "catalog":
            continue
        s = score(e, words)
        if s > 0:
            rows.append((s, e))
    rows.sort(key=lambda r: (-r[0], r[1]["id"]))
    if as_json:
        emit({"schema": 1, "kind": "qargi-discover-search", "query": words, "entry_kind": kind, "role": role, "online": online,
              "entries": [search_row(s, e) for s, e in rows[:SEARCH_ROWS]], "notes": notes})
        return 0
    if not rows:
        print("Nothing found for '%s'.%s" % (" ".join(words), "" if online else " Try --online to search the sources qargi discover sources lists."))
    for s, e in rows[:SEARCH_ROWS]:
        print(show_row(e, "  [installed]" if e.get("installed") else ""))
    for n in notes:
        print("note: " + n, file=sys.stderr)
    if rows:
        print("\nDetails: qargi discover show ID    Install: qargi discover install ID")
    return 0


def cmd_recommend(args):
    project, role, as_json = None, None, False
    i = 0
    while i < len(args):
        a = args[i]
        if a == F("role"): role = value_of(args, i, "discover recommend"); i += 2
        elif a == F("json"): as_json = True; i += 1
        elif a.startswith("-"): die("unknown option %s (qargi help discover recommend)" % a, 2)
        else: project = a; i += 1
    project = project or infer_project()
    if not project or project not in project_names():
        die("which project? Give its name or run this inside its repository (projects: %s)" % (", ".join(project_names()) or "none stored"))
    answers = project_answers(project)
    roles = [role] if role else [r for r in list((answers.get("roles") or {})) + (["lead"] if answers.get("teams") else [])]
    stack = detect_stack(answers)
    cat = load_catalog()
    found = []
    for r in roles:
        rows, skipped = [], []
        for e in cat:
            lv = e.get("roles", {}).get(r)
            if not lv:
                continue
            if e.get("stack") and not set(e["stack"]) & set(stack):
                continue   # fits other repositories than this one
            why = compat_why(e, project)
            if why:
                skipped.append((e, why))   # the project's provider cannot use it: said, not offered
                continue
            s = LEVELS.get(lv, 1) * 10 + 3 * len(set(e.get("stack", [])) & set(stack))
            rows.append((s, lv, e, already_has(e, project, r)))
        rows.sort(key=lambda x: (-x[0], x[2]["id"]))
        found.append((r, rows, skipped))
    if as_json:
        emit({"schema": 1, "kind": "qargi-discover-recommend", "project": project, "stack": stack,
              "roles": [{"role": r, "entries": [{"id": e["id"], "entry_kind": e["kind"], "level": lv, "have": bool(have), "risk": e.get("risk") or None,
                                                 "summary": e.get("summary") or "", "score": s} for s, lv, e, have in rows],
                         "skipped": [{"id": e["id"], "why": why} for e, why in skipped]} for r, rows, skipped in found]})
        return 0
    print("Project %s; stack seen in the repository: %s" % (project, ", ".join(stack) or "nothing detected"))
    shown = 0
    for r, rows, skipped in found:
        print("\n== %s" % r)
        for s, lv, e, have in rows:
            print("  %-18s %s" % (lv + (" (have)" if have else ""), show_row(e)))
            shown += 1
        for e, why in skipped:
            print("  skipped %s" % (e["id"] + why[2:] if why.startswith("it declares ") else "%s: %s" % (e["id"], why)))
        if not rows:
            print("  nothing to add")
    if shown:
        print("\nInstall one: qargi discover install ID --project %s --role ROLE" % project)
    return 0


def entry_doc(e):
    """The document qargi-discover-entry of one entry: what show prints of it, typed; the text of a summary, a risk note or a verify line is
    for reading, never parsed."""
    online = e.get("online") is True
    roles = e.get("roles") if isinstance(e.get("roles"), dict) else {}
    return {"schema": 1, "kind": "qargi-discover-entry", "id": e["id"], "entry_kind": e["kind"], "name": e["name"], "source": e["source"],
            "summary": e.get("summary") or "", "online": online, "cached": e.get("cached") is True,
            "fetched": e.get("fetched") if online and isinstance(e.get("fetched"), str) else None,
            "version": e.get("version") if isinstance(e.get("version"), str) else None,
            "roles": {k: v for k, v in sorted(roles.items()) if isinstance(k, str) and isinstance(v, str)},
            "stack": [x for x in e.get("stack") or [] if isinstance(x, str)],
            "compatible_providers": e.get("compatible_providers") if isinstance(e.get("compatible_providers"), list) else None,
            "risk": e.get("risk") or None, "risk_note": e.get("risk_note") if isinstance(e.get("risk_note"), str) else None,
            "install": e.get("install") if isinstance(e.get("install"), dict) else {},
            "verify": e.get("verify") if isinstance(e.get("verify"), str) else None,
            "scope_hint": e.get("scope_hint") if isinstance(e.get("scope_hint"), str) else None}


def cmd_show(args, transport=None):
    ident, online, dry, as_json = None, False, False, False
    for a in args:
        if a == F("online"): online = True
        elif a == F("dry-run"): dry = True
        elif a == F("json"): as_json = True
        elif a.startswith("-"): die("unknown option %s (qargi help discover show)" % a, 2)
        elif ident is None: ident = a
        else: die("one ID at a time", 2)
    if not ident:
        die("show needs an ID (qargi discover search ...)", 2)
    if dry and not online:
        die("--dry-run goes with --online (it prints the request show --online would make)", 2)
    if dry and as_json:
        die("--json does not go with --dry-run (the request show would make is printed as text)", 2)
    e = find_entry(ident, "discover show", online, dry, transport)
    if not e:
        die("no entry '%s' (search the catalog, or --online, first)" % ident)
    if as_json:
        emit(entry_doc(e))
        return 0
    print("%s  (%s, from %s)" % (e["id"], e["kind"], e["source"]))
    print("  %s" % e.get("summary", ""))
    if e.get("online"):
        print("  %s %s" % ("from the local cache: fetched" if e.get("cached") else "fetched", e.get("fetched") or "at an unknown time"))
        if e.get("version"):
            print("  version: %s" % e["version"])
        print("  research: qargi discover research %s --online   (signals and flags; the text the source wrote is not shown)" % e["id"])
    if e.get("roles"):
        print("  roles: " + ", ".join("%s=%s" % kv for kv in sorted(e["roles"].items())))
    if e.get("stack"):
        print("  fits: " + ", ".join(e["stack"]))
    if e.get("compatible_providers") is not None:
        print("  compatible_providers: " + json.dumps(e["compatible_providers"]))
    print("  risk: %s%s" % (e.get("risk", "?"), (" - " + e["risk_note"]) if e.get("risk_note") else ""))
    for k, v in sorted((e.get("install") or {}).items()):
        print("  install.%s: %s" % (k, json.dumps(v) if not isinstance(v, str) else v))
    if e.get("verify"):
        print("  verify: " + e["verify"])
    if e.get("scope_hint"):
        print("  suggested scope: %s" % e["scope_hint"])
    return 0


# --- install -------------------------------------------------------------------------------------------------------
def pick_scope(e, opts, project, role):
    hint = e.get("scope_hint") or ("project-role" if role else "project")
    scope = opts.get("scope")
    if not scope:
        tout = tty()[1]
        tout.write("\nWhere should it reach?\n  1) user          every role of every project\n  2) user-role     this role of every project\n"
                   "  3) project       every role of one project\n  4) project-role  one role of one project\n")
        scope = choose("Scope? (name or number)", list(SCOPES), hint)
    if scope in ("project", "project-role") and not project:
        project = choose("Which project? (%s)" % ", ".join(project_names()), project_names(), infer_project() or (project_names() or [""])[0])
    if scope in ("user-role", "project-role") and not role:
        answers = project_answers(project) if project else {}
        roles = list((answers.get("roles") or {})) or ["build", "write", "review", "test"]
        role = choose("Which role? (%s)" % ", ".join(roles), roles, "build")
    return scope, project, role


def approval():
    return "interactive: confirmed at the terminal by %s at %s" % (getpass.getuser(), PE.now())


def step_import(kind, source_args, name):
    """Run the import verb of kind, show the review, ask, then store exactly that content. The token is the one of the structured result
    the import writes (--plan-out, a file in a private directory made for it), never one read out of the review, whose lines a pack's files
    supply."""
    work = J.plan_out_dir()
    try:
        result = os.path.join(work, "plan.json")
        rc, out = run_q([kind, "import"] + source_args + [F("plan-out"), result])
        token = J.read_plan_out(result, kind + " import")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(out.rstrip())
    if rc != 0 or not token:
        die("the import was refused or failed; nothing was stored")
    if not confirm("\nI read the review above. Store exactly this content in your library?"):
        print("Not stored. Nothing changed.")
        return False
    rc, out = run_q([kind, "import"] + source_args + [F("plan"), token, F("approved"), approval()])
    print(out.rstrip())
    return rc == 0


def pick_compat(e, opts, asking=True):
    """The compatible_providers the pack is stored with, as the text --compatible takes: --compatible LIST, else the catalog entry's own,
    else the person is asked (there is no default: a pack that does not say which providers can use it is not stored). With asking
    False a missing one is None."""
    given = opts.get("compatible")
    if given is None and e.get("compatible_providers") is not None:
        given = ",".join(e["compatible_providers"]) if isinstance(e["compatible_providers"], list) else json.dumps(e["compatible_providers"])
    if given is None and not asking:
        return None
    if given is None:
        given = ask("\nWhich providers can use this pack? Runtime or family names separated by commas, or any")
    bad = C.problem([x.strip() for x in given.split(",")])
    if bad:
        die("compatible_providers: " + bad)
    return given


def remote_source(e):
    """True when installing the entry would contact a remote: a skill whose install names a URL, which its import acquires (any URL, whatever
    the ID looks like). A local directory, the draft of an MCP server, a package and an agent tool reach no network here."""
    inst = e.get("install") or {}
    return e["kind"] == "skill" and bool(inst.get("url"))


def cmd_install(args, transport=None):
    ident, opts, dry, online = None, {}, False, False
    i = 0
    while i < len(args):
        a = args[i]
        if a in (F("scope"), F("project"), F("role"), F("compatible"), F("research"), F("capability")): opts[a[2:]] = value_of(args, i, "discover install"); i += 2
        elif a == F("dry-run"): dry = True; i += 1
        elif a == F("online"): online = True; i += 1
        elif a.startswith("-"): die("unknown option %s (qargi help discover install)" % a, 2)
        elif ident is None: ident = a; i += 1
        else: die("one ID at a time")
    if not ident:
        die("install needs an ID (qargi discover search ...)", 2)
    if opts.get("research") is not None and opts["research"] != "none" and not re.fullmatch(r"[0-9a-f]{64}", opts["research"]):
        die("--research takes the full digest of a research report (64 hex digits) or none", 2)
    if opts.get("capability") is not None and not CAP_RE.fullmatch(opts["capability"]):
        die("--capability takes the id of a capability (qargi capability list)", 2)
    if not online and not dry and online_id(ident, load_sources()[0]):
        return refuse("research-online-needed", [("verb", "discover install")])   # it fetches the entry, and a skill's import its source
    e = find_entry(ident, "discover install", online, dry, transport)
    if not e:
        die("no entry '%s' (search first; online entries are found with: qargi discover search QUERY --online)" % ident)
    if e.get("installed"):
        die("%s is in your library already: link it with: qargi skill|tool link NAME --scope S" % ident)
    if not online and not dry and remote_source(e):
        return refuse("research-online-needed", [("verb", "discover install")])   # the import would fetch its repository: decided by the source, not by the ID
    if opts.get("capability") and e["kind"] not in ("skill", "mcp"):
        die("--capability goes with a skill or an MCP server, whose import records it; a %s has no import "
            "(qargi capability close %s reads where it is installed)" % (e["kind"], opts["capability"]), 2)
    report = opts.get("research")
    if report is None and opts.get("capability"):
        report = opts["research"] = capability_report(opts["capability"])    # the report the capability records, given to the import as --research
    if report and report != "none":
        rc = check_research(e, report)
        if rc:
            return rc
    inst = e.get("install") or {}
    print("Install %s (%s, risk %s)" % (e["id"], e["kind"], e.get("risk", "?")))
    print("  " + (e.get("summary") or ""))
    if e.get("risk_note"):
        print("  risk: " + e["risk_note"])
    if dry:
        print("\nPlan: %s" % {"skill": "import the skill (review, your approval), link it at the scope you choose, offer to apply it to the cloud agents it reaches",
                              "mcp": "write a draft tool record here (no vault_ids, no write_ok, every policy always_ask) and print the qargi tool import "
                                     "command that takes it in, with its review and your approval",
                              "package": "add the package(s) to the role's apt list in the project answers (the environment is rebuilt by qargi provision)",
                              "agent-tool": "add the tool to the tools line of the local agent definition"}[e["kind"]])
        if report:
            print("Research: %s goes with the import (--research)" % ("no report" if report == "none" else "report %s, which describes this entry," % report))
        if opts.get("capability"):
            print("Capability: %s is recorded with the import (--capability)" % opts["capability"])
        print("(dry run: nothing changed)")
        return 0
    if not interactive():
        die("install is interactive: run it in a terminal (from Claude Code: ! qargi discover install %s), or use --dry-run" % ident)
    if opts.get("project") and e["kind"] in ("skill", "mcp"):
        why = compat_note(e, opts["project"])
        if why:
            die("not installed for project %s: %s" % (opts["project"], why))
    if not confirm("\nContinue?"):
        print("Nothing changed.")
        return 1
    kind = e["kind"]
    if kind == "mcp":
        return tool_draft(e, opts)
    if kind == "skill":
        name = inst.get("name") or e["name"]
        if not (inst.get("url") or inst.get("dir")):
            die("%s names no repository or directory to import from; nothing was changed" % e["id"])
        src = [inst["url"]] if inst.get("url") else [inst["dir"]]
        if inst.get("path"): src += [F("path"), inst["path"]]
        if inst.get("ref"): src += [F("ref"), inst["ref"]]
        src += [F("name"), name]
        if report:
            src += [F("research"), report]
        if opts.get("capability"):
            src += [F("capability"), opts["capability"]]
        compat = pick_compat(e, opts)
        if not step_import("skill", src + [F("compatible"), compat], name):
            return 1
        scope, project, role = pick_scope(e, opts, opts.get("project"), opts.get("role"))
        largs = ["skill", "link", name, F("scope"), scope] + ([F("project"), project] if scope in ("project", "project-role") else []) + ([F("role"), role] if scope in ("user-role", "project-role") else [])
        rc, out = run_q(largs)
        print(out.rstrip())
        if rc != 0:
            return 1
        if project and role:
            apply_to_cloud(project, role, scope)
        return 0
    if kind == "package":
        project = opts.get("project") or choose("Which project? (%s)" % ", ".join(project_names()), project_names(), infer_project() or (project_names() or [""])[0])
        answers = project_answers(project)
        roles = list((answers.get("roles") or {}))
        role = opts.get("role") or choose("Which role's sandbox? (%s)" % ", ".join(roles), roles, "build")
        cur = list(((answers.get("roles") or {}).get(role) or {}).get("apt") or [])
        new = cur + [p for p in inst.get("packages", []) if p not in cur]
        print("\nroles.%s.apt: %s -> %s" % (role, json.dumps(cur), json.dumps(new)))
        if new == cur:
            print("Already there. Nothing changed.")
            return 0
        if not confirm("Write it to the project answers?"):
            print("Nothing changed.")
            return 1
        rc, out = run_q(["project", "set", project, "roles.%s.apt" % role, json.dumps(new)])
        print(out.rstrip())
        if rc == 0:
            print("The sandbox is rebuilt when the instance is provisioned or its environment changed: qargi provision plan %s-%s" % (project, role))
        return rc
    if kind == "agent-tool":
        tool = inst["tool"]
        files = [os.environ["QARGI_AGENT_FILE"]] if os.environ.get("QARGI_AGENT_FILE") else agent_files(opts.get("role"), opts.get("project"))
        if not files:
            die("no member serves that ability yet: qargi agent add NAME --project P first")
        todo = [f for f in files if tool not in (tools_line(f) or [tool])]
        if not todo:
            print("Every local agent in scope has %s already. Nothing changed." % tool)
            return 0
        print("")
        for f in todo:
            cur = tools_line(f)
            print("%s\n  tools: %s\n       -> %s" % (f, ", ".join(cur), ", ".join(cur + [tool])))
        print("This changes what those members may call (the git wrapper, the guard hook and `qargi local verify` still apply).")
        if not confirm("Edit %d file(s)?" % len(todo)):
            print("Nothing changed.")
            return 1
        for i, f in enumerate(todo):
            with open(f) as fh:
                text = fh.read()
                encoding = fh.encoding   # written back in the encoding it was read in (the locale's), so only the tools line changes
            m = re.search(r"(?m)^(tools:\s*)(.*)$", text)
            cur = [t.strip() for t in m.group(2).split(",") if t.strip()]
            write_or_die(f, (text[:m.start(2)] + ", ".join(cur + [tool]) + text[m.end(2):]).encode(encoding), todo[:i])
        print("Done. A member you add later starts from the shipped definition, which already has the tools qargi relies on.")
        return 0
    die("cannot install a '%s' entry" % kind)


def norm_url(u):
    return re.sub(r"(\.git)?/*$", "", u.strip().lower()) if isinstance(u, str) else None


def research_mismatch(e, doc):
    """The labels of what the identity of a research report says otherwise than the entry: for an online entry its source, its name and, where both
    give one, its version; for
    another entry the pack name (the last part of the report's entry name) and, where both give one, the repository of a skill or the origin
    of an MCP server's endpoint. An MCP server of the catalog is imported without --registry-entry, so it has no entry id to hold a report's
    entry to, and its server alone cannot tell two entries of that server apart: a report that names an entry is not of it (entry), as the
    import's gate refuses it too. Empty when the report describes the entry."""
    ident = doc.get("identity") if isinstance(doc.get("identity"), dict) else {}
    if e.get("online"):
        moved = [k for k, want in (("source", e["source"]), ("entry", e["name"])) if ident.get(k) != want]
        if e.get("version") and ident.get("version") and ident["version"] != e["version"]:
            moved.append("version")
        return moved
    inst = e.get("install") or {}
    moved = []
    entry = ident.get("entry") if isinstance(ident.get("entry"), str) else ""
    if not R.entry_names_pack(entry, inst.get("name", e["name"])) or (e["kind"] == "mcp" and entry):
        moved.append("entry")
    if e["kind"] == "skill" and ident.get("repository") and inst.get("url") and norm_url(ident["repository"]) != norm_url(inst["url"]):
        moved.append("repository")
    if e["kind"] == "mcp" and ident.get("remote_url") and inst.get("url") and not R.same_origin(ident["remote_url"], inst["url"]):
        moved.append("remote-url")      # the one rule of the gates: the scheme, the host and the port (research.same_origin)
    return moved


def capability_report(cap):
    """The digest of the research report the capability cap records (its last interpretation's, lib/capability.py selected_research), or
    None; says which, or that there is none. The install holds it to the entry (check_research) and gives it to the import as --research."""
    import capability as CAPS        # here, not at the top: lib/capability.py imports this module
    found, r = CAPS.selected_research(cap, STATE)
    if r is None:
        print("Research: none (capability %s %s)" % (cap, "records no research report" if found else "is in no project's record"))
        return None
    print("Research: report %s, which capability %s records for %s, goes with the import" % (r["report"], cap, R.vis(r["candidate"])))
    return r["report"]


def check_research(e, digest):
    """0 when the stored report digest describes the entry, else the exit status of research-entry-mismatch (printed); a report that is not
    stored, or not what its name says, stops the verb."""
    doc = R.load_report(digest)
    if doc is None:
        die("there is no stored research report %s (qargi discover research ID --online makes one); nothing was planned" % digest)
    moved = research_mismatch(e, doc)
    if moved:
        return refuse("research-entry-mismatch", [("verb", "discover install"), ("report", digest[:12]), ("name", e["id"]),
                                                  ("moved", ",".join(moved))])
    return 0


def tool_draft(e, opts):
    """Write the draft tool record of an MCP-server entry here (never over another file: kept_draft, publish_new_draft) and print the command
    that imports it. A draft carries no vault_ids, no write_ok and every policy always_ask, whatever the entry says (of a catalog's allowlist
    it keeps the tool names): the owner adds a binding or raises a policy after the import, by an edit and a seal whose review shows the
    change. The draft is the owner's own file, so the command is an ordinary import that holds it to those rules: for a catalog entry
    --draft, for an online entry --registry-entry ID --online, whose gate applies them too and reads the entry again, so its identity goes with
    the draft whatever the edit."""
    inst = e.get("install") or {}
    name = inst.get("name") or e["name"]
    named = [k for k in (inst.get("tools") or {}) if isinstance(k, str)]
    path = os.path.join(os.getcwd(), name + ".tool.json")
    draft = json.dumps({"name": name, "url": inst.get("url", ""), "tools": {k: "always_ask" for k in named} or {"REPLACE_WITH_A_TOOL_NAME": "always_ask"}},
                       indent=2)
    compat = pick_compat(e, opts, asking=False) or "LIST"
    command = " ".join(shlex.quote(w) for w in ["qargi", "tool", "import", path] + (["--registry-entry", e["id"], "--online"] if e.get("online") else ["--draft"])
                       + (["--research", opts["research"]] if opts.get("research") else []) + ["--compatible", compat]
                       + (["--capability", opts["capability"]] if opts.get("capability") else []))
    kept = kept_draft(path, draft, command)
    if not kept:
        publish_new_draft(path, draft, command)
    if not named:
        print("\nqargi does not know which tools this server exposes, and a tool pack must list them, each with a policy.")
    print(("Kept the draft already there (the one discover writes, unchanged): %s" if kept else "Wrote a draft: %s") % path)
    print("It has no vault_ids, no write_ok and every policy always_ask: add a binding or raise a policy after the import, by an edit and "
          "qargi tool seal, whose review shows the change.")
    if e.get("online"):
        print("The endpoint is the origin the registry gives (a path it names is not kept: it may carry a credential); complete it from the "
              "server's own documentation.")
    print("Edit it (%sno vault_ids, no write_ok and no policy but always_ask yet: the import refuses a draft with one), then:"
          % ("the server's tool names; " if not named else ""))
    print("  " + command)
    scope = opts.get("scope")
    if scope:
        print("  " + " ".join(shlex.quote(w) for w in ["qargi", "tool", "link", name, "--scope", scope]
                              + (["--project", opts.get("project") or "P"] if scope in ("project", "project-role") else [])
                              + (["--role", opts.get("role") or "R"] if scope in ("user-role", "project-role") else [])))
    else:
        print("  qargi tool link %s --scope S [--project P] [--role R]" % name)
    if inst.get("needs_secret"):
        print("It needs a credential: create a vault credential for it first (qargi help credential).")
    return 0


def cmd_research(args, transport=None):
    """research ID ...: the research of one entry, lib/research.py research with the same options (--online, --refresh, --dry-run,
    --quotes): its online decision, member test, fetcher, audit lines, report and refusals are research's."""
    return R.main(["research"] + list(args), transport=transport)


def apply_to_cloud(project, role, scope):
    """Offer `qargi packs apply` for the cloud instances the link reaches (plan shown first, then asked)."""
    inst = jload(os.path.join(CONF, "instances.json"), {})
    names = sorted(n for n, v in inst.items() if v.get("location") == "cloud" and n.endswith("-" + role) and (scope in ("user", "user-role") or n.startswith(project + "-")))
    for n in names:
        if not confirm("\nApply it to the existing cloud agent %s now? (shows the plan first)" % n):
            print("Later: qargi packs apply %s --asked \"...\"" % n)
            continue
        asked = "interactive: qargi discover install, confirmed at the terminal"
        rc, out, err = run_q3(["packs", "apply", n, F("asked"), asked])
        print((out + err).rstrip())
        token = J.token_line(out)          # packs apply writes no structured result: only a last line that is the token line in full
        if rc == 0 and token and confirm("Apply exactly this plan?"):
            rc, out = run_q(["packs", "apply", n, F("asked"), asked, F("plan"), token, F("approved"), approval()])
            print(out.rstrip())
        elif rc == 0 and not token:
            print("No plan token ended the plan above, so nothing was applied. Later: qargi packs apply %s --asked \"...\"" % n)


def main(argv, transport=None):
    """The command line. transport is for code that runs it in process (the tests); the command line takes none."""
    if not argv:
        print("usage: discover.py sources|search|recommend|show|install|research ...", file=sys.stderr)
        return 2
    v, rest = argv[0], argv[1:]
    fn = {"sources": cmd_sources, "search": cmd_search, "recommend": cmd_recommend, "show": cmd_show, "install": cmd_install,
          "research": cmd_research}.get(v)
    if not fn:
        print("qargi: unknown discover verb '%s' (qargi help discover)" % v, file=sys.stderr)
        return 2
    if v in ("install", "research") or F("online") in rest:
        try:
            PO.require_lead()                  # a member's run: refused before anything is read or requested
        except PO.Refused as e:
            return refusal.refuse("member-lead-verb", e.pairs, verb="discover " + v)
    try:
        if v in ("search", "show", "install", "research"):
            return fn(rest, transport)
        return fn(rest)
    except RF.StateError as e:
        print("qargi: discover %s: %s; nothing was read, written or removed through it" % (v, e), file=sys.stderr)
        return 1
    except PO.Refused as e:                    # a rule the grant or the fetcher refused before a page
        return refuse(e.code, e.pairs)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
