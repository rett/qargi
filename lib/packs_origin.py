#!/usr/bin/env python3
"""Confined acquisition of a pack source: the one way bytes of a git origin or of a local directory reach a stage, before any review.

Everything a source says is untrusted until the owner approves the review of what was staged, so nothing of it is acted on here:

- Who may: acquire_git, acquire_dir and ls_remote first refuse a member run (require_lead: member-lead-verb, exit 2), before anything
  is judged, looked up, started or made; so does the command line, before it reads its arguments.
- The inputs are judged before any process starts and before the host is looked up. URL: `https://HOST[:PORT]/PATH` only, with no
  user or password, query or fragment, a host name of the plain form (lower case); the path of the URL is plain characters with no
  `.` or `..` segment. Ref: a strict ref name (`main`, `v1.2`, `refs/heads/x`, `HEAD`), no component starting with `-` or `.`, no
  `..`, no `.lock`. Commit: 40 hex digits. Path in the source: relative, no `..`, no component starting with `-`, no control, bidi
  or non-UTF-8 character (`.` and empty components are dropped). A source that needs a credential is not supported. The parent of
  the stage must be a private directory of this user (mode 0700, not a link).
- The host must resolve, within the operation's deadline, to public unicast addresses only (not private, reserved, loopback,
  link-local, site-local or multicast, nor an IPv6 address that carries such an IPv4 address), and git is pinned to the addresses
  that were checked (http.curloptResolve), so a second lookup cannot lead it elsewhere; a git that cannot pin (older than 2.37, or
  without git-remote-https) is refused before it is asked anything of the origin. That is the transport of production
  (HttpsTransport); a caller may inject another one in code (the tests serve a local bare repository through one): there is no
  environment variable or file:// URL that does it.
- Every git process is the absolute git found on the trusted search path (procenv.DEFAULT_PATH, never the caller's PATH), with an
  environment built from nothing (procenv.child_env with inherit=False, and PATH the same trusted path: the caller's
  GIT_CONFIG_COUNT, GIT_DIR, GIT_EXEC_PATH, HOME, proxies and the rest do not reach it), no global or system configuration, no
  prompt or askpass, an empty HOME, the configuration of HARDENING on its command line (no protocol but https, no credential helper,
  no hooks, no fsmonitor, objects checked, no redirect, no submodule, no automatic maintenance), a fresh empty working directory
  with GIT_CEILING_DIRECTORIES above it, a file size limit and its own process group. One deadline bounds the operation (the
  lookup of the name included) besides each step's own time limit; the store is measured while it is fetched and the fetch
  stopped once the whole is over STORE_MAX; a timeout, that, or any exception (an interrupt included) kills and reaps the git's
  whole process group.
- No checkout. git fetches the one ref or commit (`fetch --depth 1 --no-tags`) into a bare store and checks the objects as it
  receives them (fetch.fsckObjects: git's own check parses some of their content, a .gitmodules among it; nothing of it reaches
  the stage or is acted on). Then the whole listing of the selected tree (`ls-tree -r -l -z`) is judged before qargi extracts any
  blob: only modes 100644 and 100755 (a symbolic link, a gitlink or any other entry refuses the source), no entry named `.git` or
  `..`, no control, bidi or non-UTF-8 character in a name, at most FILES_MAX files and BYTES_MAX bytes by the listed sizes.
  Only then is each blob extracted with `cat-file blob` (no filter, attribute or hook is ever acted on) and written to the stage,
  with the executable bit taken from the tree mode.
- A local directory goes through the same confinement. The directory that holds the source is opened as given; the source
  itself and every component of --path are opened from it without following a link, and none of them may be named `.git`. The
  walk opens nothing by following a link (lstat, O_NOFOLLOW, relative to the directory already opened) and accepts only
  directories and regular files of one link, no empty directory (the review refuses one, and a stage would not show it), the
  same limits and the same names, judged as the entries arrive (a directory is read as a stream, and the walk stops at the first
  entry over a limit). It reads a file only while it is still the one judged (device, inode, size, one link). A `.git` directory
  or file at the top of the source (the checkout of a repository the owner fetched) is skipped, unread, and named in `skipped`; a
  `.git` of any other type, or one further down, refuses the source.
- The stage is made in its private parent through the parent's descriptor and held by its own; every directory and file below it
  is made relative to that descriptor, and a cleanup empties it the same way.

Refusals (lib/refusals.json): member-lead-verb, import-url-form, import-path-form, import-tree-entry, import-too-large,
origin-unreachable (the catalogue names no part for the path of a URL, so a bad one is reported as part `host`; an entry named
`.git` is entry `gitlink`, another repository inside the source). A failure that is not a rule of the catalogue is an OriginError:
git missing or unable to pin, a ref or commit the origin does not hold, a stage that exists or whose parent is not private, an
empty directory in a local source, a source that changed while it was read. A refusal or a failure leaves no stage behind; the
private work directory is always removed.

Library: check_url, check_ref, check_commit, check_path, public_address, git_env, require_lead, acquire_git, acquire_dir, ls_remote
(each raises Refused or OriginError). Command line (python3 -I):

  packs_origin.py acquire --verb VERB --name NAME --url URL [--ref REF | --commit SHA] [--path SUB] --stage DIR
  packs_origin.py acquire-dir --verb VERB --source DIR [--path SUB] --stage DIR
  packs_origin.py ls-remote --verb VERB --name NAME --url URL [--ref REF]

DIR must not exist, and its parent must be a private directory of this user. The result is one JSON object on standard output:
for acquire {type: git, url, ref (as given; null with --commit), ref_name (the full name at the origin), ref_kind (branch, tag,
head, ref, or commit), commit, path, entry (tree or blob), tree (its object id), fetched, files {name: sha256}, exec [names],
bytes}; for acquire-dir {type: dir, path, files, exec, bytes, skipped}; for ls-remote {ref, ref_name, ref_kind, commit}, the last
three null when the origin does not hold the ref. Exit 0; a refusal prints its block and exits with its status; a failure says
`qargi: VERB: ...` and exits 1; a usage error exits 2."""
import collections
import hashlib
import ipaddress
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import procenv as PE  # noqa: E402

FILES_MAX = 100                     # files of a pack
BYTES_MAX = 2 * 1024 * 1024         # their listed sizes together
STORE_MAX = 50 * 1024 * 1024        # the fetched store, and the largest file a git child may write
FETCH_SECONDS = 300                 # a fetch
REMOTE_SECONDS = 60                 # an ls-remote
LOCAL_SECONDS = 60                  # init, ls-tree, rev-parse, cat-file
TOTAL_SECONDS = 600                 # one operation as a whole: the lookup of the name and every git it starts
WATCH_SECONDS = 0.1                 # how often the store is measured while it is fetched
WALK_MAX = 10000                    # entries a walk of a local directory looks at before it stops counting

Limits = collections.namedtuple("Limits", "files bytes store fetch_seconds remote_seconds local_seconds total_seconds")
LIMITS = Limits(FILES_MAX, BYTES_MAX, STORE_MAX, FETCH_SECONDS, REMOTE_SECONDS, LOCAL_SECONDS, TOTAL_SECONDS)

# The configuration every git process gets on its command line. With GIT_CONFIG_GLOBAL and GIT_CONFIG_SYSTEM at /dev/null and an
# environment built from nothing, these and git's defaults are all it reads (the store's own config is the one init wrote).
HARDENING = ("protocol.allow=never", "protocol.https.allow=always", "credential.helper=", "core.hooksPath=/dev/null",
             "core.fsmonitor=false", "core.attributesFile=/dev/null", "fetch.fsckObjects=true", "transfer.fsckObjects=true",
             "http.followRedirects=false", "http.lowSpeedLimit=1000", "http.lowSpeedTime=30", "submodule.recurse=false",
             "fetch.recurseSubmodules=false", "fetch.writeCommitGraph=false", "gc.auto=0", "maintenance.auto=false",
             "init.defaultBranch=main", "advice.defaultBranchName=false")
STORE_REF = "refs/qargi/acquired"

# a name or a path in a source: no control character, no bidi or line-separator character and no byte that is not UTF-8 (read as a
# surrogate), the characters the review (lib/conformance/review.py) refuses in a file name
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HOST_RE = re.compile(r"^%s(?:\.%s)*$" % (HOST_LABEL, HOST_LABEL))
URL_PATH_RE = re.compile(r"^(?:/[A-Za-z0-9_~+@-][A-Za-z0-9._~+@-]*)+/?$")
REF_PART = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
REF_RE = re.compile(r"^%s(?:/%s)*$" % (REF_PART, REF_PART))
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
REF_MAX = 200
URL_MAX = 2048
MODES = {"100644": 0o644, "100755": 0o755}
NOFOLLOW_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
NOFOLLOW_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
SPECIAL_MODES = {"120000": "symbolic-link", "160000": "gitlink"}


class Refused(Exception):
    """A rule refused the source: code and pairs as lib/refusal.py renders them."""

    def __init__(self, code, pairs):
        super().__init__(code)
        self.code = code
        self.pairs = list(pairs)


class OriginError(Exception):
    """The acquisition failed for a reason that is no rule: git is missing, the origin does not hold the ref or the commit, the
    source changed while it was read."""


Origin = collections.namedtuple("Origin", "url host port")


# ---------------------------------------------------------------------------------------------------------------- who may

def require_lead():
    """Refused member-lead-verb in a member run (QARGI_MEMBER_RUN, or a working directory inside a run directory: the test of
    marshal_refs.in_member_run that `packs member-skills` uses). A test that cannot be made refuses too. Every entry point of the
    library calls it first, before anything is judged, looked up, started or made."""
    try:
        import marshal_refs
        member = marshal_refs.in_member_run()
    except Exception:  # noqa: BLE001  a test that cannot be made refuses
        member = True
    if member:
        raise Refused("member-lead-verb", [])


# ---------------------------------------------------------------------------------------------------------------- the inputs

def _url_refused(verb, part):
    return Refused("import-url-form", [("verb", verb), ("part", part)])


def check_url(url, verb):
    """The Origin of an https URL of the accepted form, else Refused import-url-form naming the part. Runs nothing, resolves nothing."""
    if not isinstance(url, str) or not url.startswith("https://"):
        raise _url_refused(verb, "scheme")
    rest = url[len("https://"):]
    if "#" in rest:
        raise _url_refused(verb, "fragment")
    if "?" in rest:
        raise _url_refused(verb, "query")
    authority, slash, path = rest.partition("/")
    if "@" in authority:
        raise _url_refused(verb, "userinfo")
    host, colon, port = authority.partition(":")
    if colon:
        if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
            raise _url_refused(verb, "host")
        port = int(port)
    else:
        port = 443
    if len(url) > URL_MAX or len(host) > 253 or not HOST_RE.fullmatch(host) or not slash or not path:
        raise _url_refused(verb, "host")
    # the path of the URL: plain characters, no `.` or `..` segment (the URL as given is the one recorded and fetched again)
    if CONTROL.search(path) or not URL_PATH_RE.fullmatch("/" + path) or any(seg in (".", "..") for seg in path.split("/")):
        raise _url_refused(verb, "host")
    return Origin(url, host, port)


def check_ref(ref, verb):
    """ref when it is a strict ref name, else Refused import-url-form part ref. A ref never starts with `-` (git would read an option)."""
    if (not isinstance(ref, str) or len(ref) > REF_MAX or not REF_RE.fullmatch(ref) or ".." in ref
            or any(p.endswith((".lock", ".")) for p in ref.split("/"))):
        raise _url_refused(verb, "ref")
    return ref


def check_commit(commit, verb):
    """commit when it is 40 hex digits, else Refused import-url-form part commit."""
    if not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit):
        raise _url_refused(verb, "commit")
    return commit


def _path_refused(verb, problem):
    return Refused("import-path-form", [("verb", verb), ("problem", problem)])


def check_path(path, verb):
    """The path of the pack in its source, normalised ("" for the top), else Refused import-path-form naming the problem: control,
    absolute, parent, leading-dash (any component)."""
    if path is None or path == "":
        return ""
    if not isinstance(path, str) or CONTROL.search(path):
        raise _path_refused(verb, "control")
    if path.startswith("/"):
        raise _path_refused(verb, "absolute")
    parts = path.split("/")
    if ".." in parts:
        raise _path_refused(verb, "parent")
    parts = [p for p in parts if p not in ("", ".")]
    if any(p.startswith("-") for p in parts):
        raise _path_refused(verb, "leading-dash")
    return "/".join(parts)


def _git_name(part):
    """True for a name git itself would take for its repository (`.git` in any case, with trailing dots or blanks)."""
    return part.rstrip(". ").lower() == ".git"


def check_entry(rel, verb):
    """Judge the name of one entry of a source, relative to the pack: no empty, `.` or `..` component, no control character, no `.git`."""
    if CONTROL.search(rel):
        raise _path_refused(verb, "control")
    parts = rel.split("/")
    if rel.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise _path_refused(verb, "parent")
    if any(_git_name(p) for p in parts):
        raise Refused("import-tree-entry", [("verb", verb), ("entry", "gitlink")])


def _too_large(verb, limit, found, most):
    return Refused("import-too-large", [("verb", verb), ("limit", limit), ("found", str(min(found, 999999999))), ("max", str(most))])


# ---------------------------------------------------------------------------------------------------------------- the transport

PIN_VERSION = (2, 37)                 # the first git whose http.curloptResolve reaches its transport


def version_pins(text):
    """True when the output of git's version command names a version of at least PIN_VERSION; a text that cannot be read is False."""
    m = re.match(r"^git version ([0-9]+)\.([0-9]+)(?:\.|$)", text.strip())
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= PIN_VERSION


def pin_config(host, port, addrs):
    """The configuration that makes git's https transport connect to addrs (and nothing else) for host:port."""
    return "http.curloptResolve=%s:%d:%s" % (host, port, ",".join("[%s]" % a if ":" in a else a for a in addrs))


class HttpsTransport:
    """The transport of production: the host resolves to public addresses only (addresses), and git is pinned to them (pinned).
    resolve is socket.getaddrinfo unless a caller gives another (the tests do). The interface of a transport:
    remote(origin, verb, name, run) -> (the URL git fetches, the configuration it adds to HARDENING); run is the _Git of the operation."""

    def __init__(self, resolve=None):
        self.resolve = resolve or socket.getaddrinfo

    def addresses(self, origin, verb, name, run=None):
        """The sorted addresses origin.host resolves to, each a public one; else Refused (unreachable, or the host's form). The lookup
        runs in a thread of its own and is given what is left of the operation's deadline (run's), at most its remote_seconds: a
        resolver that does not answer in time is an unreachable origin (the thread is left to end on its own; it holds nothing)."""
        unreachable = Refused("origin-unreachable", [("verb", verb), ("name", name)])
        wait = REMOTE_SECONDS if run is None else min(run.limits.remote_seconds, run.left())
        got = {}

        def look():
            try:
                got["infos"] = self.resolve(origin.host, origin.port, type=socket.SOCK_STREAM)
            except (OSError, UnicodeError):
                got["infos"] = None
        t = threading.Thread(target=look, name="qargi-origin-lookup", daemon=True)
        t.start()
        t.join(max(wait, 0))
        infos = got.get("infos")
        if t.is_alive() or infos is None:
            raise unreachable
        addrs = sorted({info[4][0] for info in infos})
        if not addrs:
            raise unreachable
        for a in addrs:
            if not public_address(a):
                raise _url_refused(verb, "host")
        return addrs

    def pinned(self, origin, addrs, verb, name, run):
        """(origin.url, [the pin]) once this git is shown to pin: version PIN_VERSION or later, with its https transport (git-remote-https
        in its exec path). A git that cannot pin would look the name up again and could connect elsewhere: OriginError, before it is
        asked anything of the origin."""
        rc, out, _ = run(["version"], run.limits.local_seconds, store=False)
        text = _read(out, 200).decode("utf-8", "replace") if rc == 0 else ""
        if not version_pins(text):
            raise OriginError("git %d.%d or newer is needed to keep it to the checked addresses (this one says: %s)"
                              % (PIN_VERSION + (text.strip()[:60] or "nothing",)))
        rc, out, _ = run(["--exec-path"], run.limits.local_seconds, store=False)
        exec_path = _read(out, 4096).decode("utf-8", "replace").strip() if rc == 0 else ""
        helper = os.path.join(exec_path, "git-remote-https")
        if not exec_path or not os.path.isabs(exec_path) or not (os.path.isfile(helper) and os.access(helper, os.X_OK)):
            raise OriginError("git has no https transport (git-remote-https) to pin to the checked addresses")
        return origin.url, [pin_config(origin.host, origin.port, addrs)]

    def remote(self, origin, verb, name, run):
        """(the URL git fetches, the configuration it adds to HARDENING): the checked addresses first, then the pin."""
        return self.pinned(origin, self.addresses(origin, verb, name, run), verb, name, run)


NAT64 = ipaddress.ip_network("64:ff9b::/96")         # the well-known prefix: the last 32 bits are an IPv4 address
COMPATIBLE = ipaddress.ip_network("::/96")           # the IPv4-compatible form (deprecated): the same


def _embedded_ipv4(ip):
    """The IPv4 address an IPv6 address carries (mapped, 6to4, Teredo server and client, NAT64, compatible), else None."""
    if ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip.sixtofour:
        return ip.sixtofour
    if ip.teredo:
        return ip.teredo[1]
    if ip in NAT64 or ip in COMPATIBLE:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _unicast_public(ip):
    return (ip.is_global and not (ip.is_multicast or ip.is_private or ip.is_reserved or ip.is_loopback or ip.is_link_local
                                  or ip.is_unspecified or getattr(ip, "is_site_local", False)))


def public_address(text):
    """True only for a public unicast address: python's is_global, and none of private, reserved, loopback, link-local,
    unspecified, multicast or site-local (fec0::/10, which python also calls global). An IPv6 address that carries an IPv4 address is
    judged as that address too (for Teredo, the server and the client)."""
    try:
        ip = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped         # some python versions call the whole ::ffff:0:0/96 range private: judge the IPv4 address it carries
    if not _unicast_public(ip):
        return False
    if ip.version == 6:
        if ip.teredo:
            return all(_unicast_public(a) for a in ip.teredo)
        inner = _embedded_ipv4(ip)
        if inner is not None:
            return _unicast_public(inner)
    return True


# ---------------------------------------------------------------------------------------------------------------- git

def trusted_git():
    """The absolute path of git on the trusted search path (procenv.DEFAULT_PATH, the system's directories), else OriginError. The
    caller's PATH is not read: an absolute directory on it (a checkout's bin, a tool's) is not where the git of an untrusted source comes
    from."""
    git = shutil.which("git", path=PE.DEFAULT_PATH)
    if not git or not os.path.isabs(git):
        raise OriginError("git is not in %s" % PE.DEFAULT_PATH)
    return git


def git_env(home, ceiling):
    """The environment of every git child: built from nothing (no name of the caller's environment; PATH is the trusted search path),
    no configuration of the user or the system, no prompt, an empty HOME, no discovery above ceiling."""
    env = PE.child_env(inherit=False)
    env.update(PATH=PE.DEFAULT_PATH, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_ASKPASS="false", SSH_ASKPASS="false", HOME=home, GIT_CEILING_DIRECTORIES=ceiling, GIT_LITERAL_PATHSPECS="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_PROTOCOL_FROM_USER="0", GIT_OPTIONAL_LOCKS="0",
               GIT_ATTR_NOSYSTEM="1")
    return env


class _Timeout(Exception):
    pass


class _TooLarge(Exception):
    """The store grew over its limit while git wrote it; size is what it measured."""

    def __init__(self, size):
        super().__init__(size)
        self.size = size


class _Git:
    """Runs git in the private work directory: output into files there, its own process group, a file size limit, a time limit that
    is the shorter of the step's and what is left of the operation's deadline (limits.total_seconds from the start), and, for a fetch,
    the store measured as it grows. A git that runs too long, a store over its limit and any exception while git runs (an interrupt
    included) kill the whole group and reap the git before anything else happens."""

    def __init__(self, work, limits):
        self.git = trusted_git()
        self.work = work
        self.home = os.path.join(work, "home")
        self.cwd = os.path.join(work, "cwd")
        self.store = os.path.join(work, "store.git")
        for d in (self.home, self.cwd):
            os.mkdir(d, 0o700)
        self.env = git_env(self.home, work)
        self.config = list(HARDENING)           # and what the transport adds
        self.limits = limits
        self.end = time.monotonic() + limits.total_seconds
        self.n = 0

    def left(self):
        """The seconds left of the operation's deadline."""
        return self.end - time.monotonic()

    def _limit(self):
        import resource
        # one byte over the store's limit: a file cut off at the limit makes the store measure over it, so it is refused as too large
        resource.setrlimit(resource.RLIMIT_FSIZE, (self.limits.store + 1, self.limits.store + 1))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    def __call__(self, args, timeout, store=True, watch=None):
        """(exit status, path of the standard output, standard error text) of git ARGS; _Timeout when it ran too long; with watch
        (path, most), _TooLarge as soon as the files under path hold more than most bytes."""
        left = min(timeout, self.left())
        if left <= 0:
            raise _Timeout()
        end = time.monotonic() + left
        self.n += 1
        out = os.path.join(self.work, "out.%d" % self.n)
        err = os.path.join(self.work, "err.%d" % self.n)
        cmd = [self.git]
        for c in self.config:
            cmd += ["-c", c]
        if store:
            cmd += ["--git-dir", self.store]
        cmd += list(args)
        with open(out, "wb") as fo, open(err, "wb") as fe:
            p = subprocess.Popen(cmd, cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe,
                                 start_new_session=True, preexec_fn=self._limit, close_fds=True)
            try:
                while True:
                    left = end - time.monotonic()
                    if left <= 0:
                        raise _Timeout()
                    try:
                        rc = p.wait(timeout=min(left, WATCH_SECONDS) if watch else left)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if watch:
                        size = _size_of(watch[0])
                        if size > watch[1]:
                            raise _TooLarge(size)
            except BaseException:
                _kill(p)
                raise
        with open(err, "rb") as fe:
            text = fe.read(4096).decode("utf-8", "replace")
        return rc, out, text


def _kill_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def _kill(p):
    _kill_group(p.pid)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _read(path, most):
    with open(path, "rb") as f:
        return f.read(most)


def _size_of(top):
    total = 0
    for d, dirs, files in os.walk(top):
        for n in files:
            try:
                total += os.lstat(os.path.join(d, n)).st_size
            except OSError:
                pass
    return total


def _remote_ref(run, remote, ref, timeout):
    """(True, (full ref name, kind, commit)) of ref at the remote, (True, None) when the remote does not hold it, (False, its error)
    when it did not answer; _Timeout when it took too long. kind: branch, tag, head or ref. The remote is asked for the exact names
    only (a branch before a tag of the same name); a peeled tag gives its commit."""
    if ref == "HEAD" or ref.startswith("refs/"):
        names = [ref]
    else:
        names = ["refs/heads/" + ref, "refs/tags/" + ref]
    peeled = [n + "^{}" for n in names if n != "HEAD"]      # a peeled tag is listed only when its own name is asked for
    rc, out, err = run(["ls-remote", remote] + names + peeled, timeout)
    if rc != 0:
        return False, err
    found = {}
    for line in _read(out, 1 << 20).decode("utf-8", "replace").splitlines():
        oid, _, name = line.partition("\t")
        if COMMIT_RE.fullmatch(oid):
            found[name] = oid
    for name in names:
        if name in found:
            commit = found.get(name + "^{}", found[name])
            kind = ("head" if name == "HEAD" else "branch" if name.startswith("refs/heads/")
                    else "tag" if name.startswith("refs/tags/") else "ref")
            return True, (name, kind, commit)
    return True, None


def ls_remote(url, ref, *, verb, name, transport=None, limits=LIMITS, work_parent=None):
    """{ref, ref_name, ref_kind, commit} of ref (default HEAD) at the origin: ref as given, ref_name the full name the origin holds;
    ref_name, ref_kind and commit are None when it does not hold it. Refused origin-unreachable when it does not answer. The inputs are
    judged first, as for acquire_git."""
    require_lead()
    origin = check_url(url, verb)
    ref = check_ref("HEAD" if ref is None else ref, verb)
    transport = transport or HttpsTransport()
    work = tempfile.mkdtemp(prefix="qargi-origin.", dir=work_parent)
    try:
        run = _Git(work, limits)
        remote, extra = transport.remote(origin, verb, name, run)
        run.config += list(extra)
        try:
            ok, got = _remote_ref(lambda a, t: run(a, t, store=False), remote, ref, limits.remote_seconds)
        except _Timeout:
            ok, got = False, "timed out"
        if not ok:
            raise Refused("origin-unreachable", [("verb", verb), ("name", name)])
        if got is None:
            return {"ref": ref, "ref_name": None, "ref_kind": None, "commit": None}
        return {"ref": ref, "ref_name": got[0], "ref_kind": got[1], "commit": got[2]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _parse_listing(data):
    """[(mode, type, oid, size or None, path)] of `ls-tree -l -z` output."""
    out = []
    for rec in data.split(b"\0"):
        if not rec:
            continue
        meta, tab, path = rec.partition(b"\t")
        fields = meta.split()
        if not tab or len(fields) != 4:
            raise OriginError("git printed a tree listing that could not be read")
        mode, typ, oid, size = (f.decode("ascii", "replace") for f in fields)
        out.append((mode, typ, oid, int(size) if size.isdigit() else None, path.decode("utf-8", "surrogateescape")))
    return out


def _judge_listing(entries, verb, limits):
    """Refuse a listing with an entry that is not a regular file of mode 100644 or 100755, a bad name, or over the limits."""
    total = 0
    for mode, typ, oid, size, rel in entries:
        if mode not in MODES or typ != "blob" or size is None:
            raise Refused("import-tree-entry", [("verb", verb), ("entry", SPECIAL_MODES.get(mode, "other-mode"))])
        check_entry(rel, verb)
        total += size
    if len(entries) > limits.files:
        raise _too_large(verb, "files", len(entries), limits.files)
    if total > limits.bytes:
        raise _too_large(verb, "bytes", total, limits.bytes)


def _count_records(path):
    n = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            n += chunk.count(b"\0")
    return n


def acquire_git(url, *, ref=None, commit=None, path="", stage, verb, name, transport=None, limits=LIMITS, work_parent=None):
    """Fetch ref (default HEAD) or the pinned commit of the origin into a private bare store, judge the listing of path, then write
    its files into stage (a directory this makes; it must not exist). The result: see the module's text. Refused or OriginError
    otherwise, with no stage left behind."""
    require_lead()
    if ref is not None and commit is not None:
        raise ValueError("give a ref or a commit, not both")
    origin = check_url(url, verb)
    if commit is not None:
        check_commit(commit, verb)
    else:
        ref = check_ref("HEAD" if ref is None else ref, verb)
    sub = check_path(path, verb)
    out_stage = _Stage(stage)                   # its parent is judged before anything starts
    transport = transport or HttpsTransport()
    try:
        work = tempfile.mkdtemp(prefix="qargi-origin.", dir=work_parent)
    except BaseException:
        out_stage.close()
        raise
    made = False
    try:
        run = _Git(work, limits)
        remote, extra = transport.remote(origin, verb, name, run)
        run.config += list(extra)
        unreachable = Refused("origin-unreachable", [("verb", verb), ("name", name)])
        rc, _, err = run(["init", "--bare", "--quiet", "--template=", run.store], limits.local_seconds, store=False)
        if rc != 0:
            raise OriginError("git could not make a store: %s" % err.strip()[:200])
        try:
            if commit is not None:
                full, kind, want = None, "commit", commit
            else:
                ok, got = _remote_ref(run, remote, ref, limits.remote_seconds)
                if not ok:
                    raise unreachable
                if got is None:
                    raise OriginError("the origin holds no ref %s" % ref)
                full, kind, want = got
            src = want if full is None else "+%s" % full
            rc, _, err = run(["fetch", "--quiet", "--depth", "1", "--no-tags", "--no-recurse-submodules", remote,
                              "%s:%s" % (src, STORE_REF)], limits.fetch_seconds, watch=(run.store, limits.store))
        except _Timeout:
            raise unreachable
        except _TooLarge as e:
            raise _too_large(verb, "store", e.size, limits.store)
        size = _size_of(run.store)
        if size > limits.store or rc == -signal.SIGXFSZ:
            raise _too_large(verb, "store", max(size, limits.store + 1), limits.store)
        if rc != 0:
            if commit is not None:
                try:
                    ok, _ = _remote_ref(run, remote, "HEAD", limits.remote_seconds)
                except _Timeout:
                    ok = False
                if ok:
                    raise OriginError("the origin does not serve commit %s" % commit)
            raise unreachable
        rc, out, err = run(["rev-parse", "--verify", "--quiet", STORE_REF + "^{commit}"], limits.local_seconds)
        got_commit = _read(out, 100).decode("ascii", "replace").strip()
        if rc != 0 or not COMMIT_RE.fullmatch(got_commit) or (commit is not None and got_commit != commit):
            raise OriginError("the origin did not give the commit it was asked for")
        if sub:
            rc, out, err = run(["ls-tree", "-l", "-z", "--full-tree", got_commit, "--", sub], limits.local_seconds)
            top = [e for e in _parse_listing(_read(out, 1 << 16)) if e[4] == sub] if rc == 0 else []
            if not top:
                raise OriginError("the commit holds no path %s" % sub)
            mode, typ, oid, size, _ = top[0]
            if typ == "tree" and mode == "040000":
                entry = "tree"
            else:
                _judge_listing([(mode, typ, oid, size, os.path.basename(sub))], verb, limits)
                entry = "blob"
        else:
            rc, out, err = run(["rev-parse", "--verify", "--quiet", got_commit + "^{tree}"], limits.local_seconds)
            oid = _read(out, 100).decode("ascii", "replace").strip()
            if rc != 0 or not COMMIT_RE.fullmatch(oid):
                raise OriginError("the commit has no tree that could be read")
            entry = "tree"
        if entry == "tree":
            rc, out, err = run(["ls-tree", "-r", "-l", "-z", "--full-tree", oid], limits.local_seconds)
            if rc != 0:
                raise OriginError("git could not list the tree: %s" % err.strip()[:200])
            found = _count_records(out)
            if found > limits.files:          # judged before the listing is parsed: its size is bounded only by the store
                raise _too_large(verb, "files", found, limits.files)
            entries = _parse_listing(_read(out, os.path.getsize(out)))
            _judge_listing(entries, verb, limits)
        else:
            entries = [(mode, typ, oid, size, os.path.basename(sub))]
        # the listing passed: now, and only now, the blobs are read
        out_stage.make()
        made = True
        files, execs, total = {}, [], 0
        for mode, typ, boid, bsize, rel in sorted(entries, key=lambda e: e[4]):
            rc, out, err = run(["cat-file", "blob", boid], limits.local_seconds)
            if rc != 0 or os.path.getsize(out) != bsize:
                raise OriginError("git could not read the content of %s" % rel)
            data = _read(out, bsize)
            files[rel] = out_stage.write(rel, data, MODES[mode])
            total += bsize
            if mode == "100755":
                execs.append(rel)
        result = {"type": "git", "url": origin.url, "ref": ref if commit is None else None, "ref_name": full, "ref_kind": kind,
                  "commit": got_commit, "path": sub, "entry": entry, "tree": oid, "fetched": PE.now(), "files": files,
                  "exec": sorted(execs), "bytes": total}
        made = False
        return result
    except BaseException as e:
        if made:
            out_stage.remove()
        if isinstance(e, _Timeout):           # a git of the store (init, rev-parse, ls-tree, cat-file) ran too long
            raise OriginError("git did not finish in time") from None
        raise
    finally:
        out_stage.close()
        shutil.rmtree(work, ignore_errors=True)


class _Stage:
    """The stage, made in a private parent and held by descriptors. The parent must be a directory of this user that no one else may
    change (not a link, mode 0700 or narrower), opened once; the stage is made in it, opened without following a link, and every
    directory and file below is made relative to the stage's descriptor (nothing followed, nothing overwritten). remove() empties the
    stage through its descriptor and removes its name from the parent only while that name is still the stage."""

    def __init__(self, stage):
        top = os.path.abspath(stage)
        parent, self.name = os.path.split(top)
        if not self.name:
            raise OriginError("the stage is a directory of its own, not /")
        try:
            self.pfd = os.open(parent, NOFOLLOW_DIR)
        except OSError as e:
            raise OriginError("the parent of the stage %s cannot be opened as a directory that is not a link: %s" % (parent, e.strerror or e))
        self.fd = None
        st = os.fstat(self.pfd)
        if st.st_uid != os.geteuid() or st.st_mode & 0o077:
            self.close()
            raise OriginError("the parent of the stage %s must be a private directory of this user (mode 0700)" % parent)
        try:
            os.stat(self.name, dir_fd=self.pfd, follow_symlinks=False)
        except FileNotFoundError:
            return
        self.close()
        raise OriginError("the stage %s exists already" % top)

    def make(self):
        try:
            os.mkdir(self.name, 0o755, dir_fd=self.pfd)
        except FileExistsError:
            raise OriginError("the stage %s exists already" % self.name)
        self.fd = os.open(self.name, NOFOLLOW_DIR, dir_fd=self.pfd)
        self.ino = os.fstat(self.fd)[stat.ST_DEV], os.fstat(self.fd)[stat.ST_INO]

    def write(self, rel, data, mode):
        """Write data at rel below the stage with mode exactly; its sha256."""
        parts = rel.split("/")
        opened = []
        try:
            d = self.fd
            for p in parts[:-1]:
                try:
                    os.mkdir(p, 0o755, dir_fd=d)
                except FileExistsError:
                    pass
                try:
                    d = os.open(p, NOFOLLOW_DIR, dir_fd=d)
                except OSError:
                    raise OriginError("the stage holds %s twice" % rel)
                opened.append(d)
            fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=d)
        finally:
            for f in opened:
                os.close(f)
        try:
            rest = memoryview(data)
            while rest:
                rest = rest[os.write(fd, rest):]
            os.fchmod(fd, mode)
        finally:
            os.close(fd)
        return hashlib.sha256(data).hexdigest()

    def remove(self):
        """Empty the stage through its descriptor, then remove its name while the name is still the stage."""
        if self.fd is None:
            return
        for n in os.listdir(self.fd):
            try:
                if stat.S_ISDIR(os.stat(n, dir_fd=self.fd, follow_symlinks=False).st_mode):
                    shutil.rmtree(n, dir_fd=self.fd)
                else:
                    os.unlink(n, dir_fd=self.fd)
            except OSError:
                pass
        try:
            st = os.stat(self.name, dir_fd=self.pfd, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode) and (st.st_dev, st.st_ino) == self.ino:
                os.rmdir(self.name, dir_fd=self.pfd)
        except OSError:
            pass

    def close(self):
        for f in (self.fd, self.pfd):
            if f is not None:
                os.close(f)
        self.fd = self.pfd = None


# ---------------------------------------------------------------------------------------------------------------- a local directory

def _entry_kind(st):
    if stat.S_ISLNK(st.st_mode):
        return "symbolic-link"
    if stat.S_ISREG(st.st_mode):
        return "hard-link" if st.st_nlink != 1 else None
    return "special-file"


def acquire_dir(source, *, path="", stage, verb, limits=LIMITS):
    """Judge the directory (or file) source/path as a whole, then copy its files into stage (a directory this makes; it must not
    exist). The result: see the module's text. Refused or OriginError otherwise, with no stage left behind."""
    require_lead()
    sub = check_path(path, verb)
    out_stage = _Stage(stage)
    top = os.path.abspath(source)
    base = os.path.basename(top)
    if not base:
        out_stage.close()
        raise OriginError("the source is a directory of its own, not /")
    try:   # the directory that holds the source is the trusted descriptor: the source and everything below it are opened from it, nothing followed
        fd = os.open(os.path.dirname(top), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as e:
        out_stage.close()
        raise OriginError("cannot open the directory of the source: %s" % (e.strerror or e))
    fds = [fd]
    made = False
    try:
        parts = [base] + (sub.split("/") if sub else [])
        for i, p in enumerate(parts):              # the source, then the path in it, one component at a time, nothing followed
            if _git_name(p):                       # a repository's own directory is never what is selected
                raise Refused("import-tree-entry", [("verb", verb), ("entry", "gitlink")])
            try:
                st = os.stat(p, dir_fd=fds[-1], follow_symlinks=False)
            except FileNotFoundError:
                raise OriginError("the source holds no path %s" % sub if i else "no such source")
            if stat.S_ISLNK(st.st_mode):
                raise Refused("import-tree-entry", [("verb", verb), ("entry", "symbolic-link")])
            if stat.S_ISDIR(st.st_mode):
                fds.append(os.open(p, NOFOLLOW_DIR, dir_fd=fds[-1]))
                if (os.fstat(fds[-1]).st_dev, os.fstat(fds[-1]).st_ino) != (st.st_dev, st.st_ino):
                    raise OriginError("the source changed while it was read")
            elif i != len(parts) - 1:
                raise OriginError("the source holds no path %s" % sub)
        name = parts[-1]
        plan, skipped = [], []
        if stat.S_ISDIR(st.st_mode):
            _walk(fds[-1], "", plan, skipped, verb, limits, [0, 0])
        else:                                      # a source that is one file (a tool's JSON): judged as an entry of its own
            kind = _entry_kind(st)
            if kind:
                raise Refused("import-tree-entry", [("verb", verb), ("entry", kind)])
            check_entry(name, verb)
            plan.append((name, st.st_dev, st.st_ino, st.st_size, bool(st.st_mode & 0o100)))
        opener = fds[-1]                           # the directory the plan's paths are relative to
        total = sum(e[3] for e in plan)
        if total > limits.bytes:                   # a source of one file: the walk judged the limits of a directory as it went
            raise _too_large(verb, "bytes", total, limits.bytes)
        # judged as a whole: now the files are read, each only while it is still the file that was judged
        out_stage.make()
        made = True
        files, execs = {}, []
        for rel, dev, ino, size, exe in sorted(plan):
            data = _read_below(opener, rel, dev, ino, size)
            files[rel] = out_stage.write(rel, data, 0o755 if exe else 0o644)
            if exe:
                execs.append(rel)
        result = {"type": "dir", "path": sub, "files": files, "exec": sorted(execs), "bytes": total, "skipped": skipped}
        made = False
        return result
    except BaseException:
        if made:
            out_stage.remove()
        raise
    finally:
        out_stage.close()
        for f in fds:
            os.close(f)


def _walk(dfd, rel, plan, skipped, verb, limits, seen):
    """Judge every entry below the open directory dfd (rel: its path in the pack) into plan [(rel, dev, ino, size, exec)], as the
    entries arrive: the directory is read as a stream, never listed whole, and the walk stops at the first entry over a limit (seen:
    [entries looked at, bytes of the files so far]). A directory with nothing in it is refused, as the review refuses it."""
    empty = True
    with os.scandir(dfd) as entries:
        for entry in entries:
            empty = False
            _walk_one(dfd, entry.name, rel, plan, skipped, verb, limits, seen)
    if empty and rel:
        raise OriginError("the source holds an empty directory (%s), which a pack may not hold" % rel)


def _walk_one(dfd, n, rel, plan, skipped, verb, limits, seen):
    """Judge the entry n of the open directory dfd (see _walk)."""
    seen[0] += 1
    if seen[0] > WALK_MAX:
        raise _too_large(verb, "files", max(len(plan), limits.files + 1), limits.files)
    r = rel + "/" + n if rel else n
    st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
    if not rel and _git_name(n) and (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
        skipped.append(n)               # the repository (or gitdir file) of a checkout the owner fetched: not in the pack, never read
        return
    kind = None if stat.S_ISDIR(st.st_mode) else _entry_kind(st)
    if kind:                            # the type first: a link named .git is a link
        raise Refused("import-tree-entry", [("verb", verb), ("entry", kind)])
    check_entry(r, verb)
    if stat.S_ISDIR(st.st_mode):
        sub = os.open(n, NOFOLLOW_DIR, dir_fd=dfd)
        try:
            if (os.fstat(sub).st_dev, os.fstat(sub).st_ino) != (st.st_dev, st.st_ino):
                raise OriginError("the source changed while it was read")
            _walk(sub, r, plan, skipped, verb, limits, seen)
        finally:
            os.close(sub)
        return
    plan.append((r, st.st_dev, st.st_ino, st.st_size, bool(st.st_mode & 0o100)))
    seen[1] += st.st_size
    if len(plan) > limits.files:
        raise _too_large(verb, "files", len(plan), limits.files)
    if seen[1] > limits.bytes:
        raise _too_large(verb, "bytes", seen[1], limits.bytes)


def _read_open(fd, dev, ino, size):
    """The bytes of the open file fd when it is still the regular file of one link judged (device, inode, size)."""
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or (st.st_dev, st.st_ino, st.st_size) != (dev, ino, size):
        raise OriginError("the source changed while it was read")
    chunks, left = [], size + 1
    while left > 0:
        b = os.pread(fd, min(left, 1 << 16), size + 1 - left)
        if not b:
            break
        chunks.append(b)
        left -= len(b)
    data = b"".join(chunks)
    if len(data) != size:
        raise OriginError("the source changed while it was read")
    return data


def _read_below(base_fd, rel, dev, ino, size):
    """The bytes of base_fd/rel, opened component by component without following a link, when it is still the file judged."""
    parts = rel.split("/")
    opened = []
    try:
        d = base_fd
        try:
            for p in parts[:-1]:
                d = os.open(p, NOFOLLOW_DIR, dir_fd=d)
                opened.append(d)
            f = os.open(parts[-1], NOFOLLOW_FILE, dir_fd=d)
        except OSError:
            raise OriginError("the source changed while it was read")
        try:
            return _read_open(f, dev, ino, size)
        finally:
            os.close(f)
    finally:
        for d in opened:
            os.close(d)


# ---------------------------------------------------------------------------------------------------------------- command line

USAGE = """usage: packs_origin.py acquire --verb VERB --name NAME --url URL [--ref REF | --commit SHA] [--path SUB] --stage DIR
       packs_origin.py acquire-dir --verb VERB --source DIR [--path SUB] --stage DIR
       packs_origin.py ls-remote --verb VERB --name NAME --url URL [--ref REF]"""
OPTIONS = {"acquire": ("verb", "name", "url", "ref", "commit", "path", "stage"),
           "acquire-dir": ("verb", "source", "path", "stage"),
           "ls-remote": ("verb", "name", "url", "ref")}
NEEDED = {"acquire": ("verb", "name", "url", "stage"), "acquire-dir": ("verb", "source", "stage"), "ls-remote": ("verb", "name", "url")}


def _usage(msg=None):
    if msg:
        sys.stderr.write("qargi: %s\n" % msg)
    sys.stderr.write(USAGE + "\n")
    return 2


def _refuse(e):
    """Print the refusal e and return its exit status. A literal refusal.refuse("CODE", ...) for each code (the catalogue's lint reads them)."""
    import refusal
    if e.code == "member-lead-verb":
        return refusal.refuse("member-lead-verb", e.pairs)
    if e.code == "import-url-form":
        return refusal.refuse("import-url-form", e.pairs)
    if e.code == "import-path-form":
        return refusal.refuse("import-path-form", e.pairs)
    if e.code == "import-tree-entry":
        return refusal.refuse("import-tree-entry", e.pairs)
    if e.code == "import-too-large":
        return refusal.refuse("import-too-large", e.pairs)
    return refusal.refuse("origin-unreachable", e.pairs)


def main(argv=None):
    import json
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in OPTIONS:
        return _usage()
    verb_cmd, rest = argv[0], argv[1:]
    try:
        require_lead()                       # before the arguments are read
    except Refused as e:
        return _refuse(e)
    opts = {}
    while rest:
        flag = rest.pop(0)
        key = flag[2:] if flag.startswith("--") else None
        if key not in OPTIONS[verb_cmd] or not rest or key in opts:
            return _usage("%s: %s is not an option here, is given twice or has no value" % (verb_cmd, flag))
        opts[key] = rest.pop(0)
    missing = [k for k in NEEDED[verb_cmd] if k not in opts]
    if missing:
        return _usage("%s needs --%s" % (verb_cmd, " --".join(missing)))
    if "ref" in opts and "commit" in opts:
        return _usage("give --ref or --commit, not both")
    import refusal
    verb = opts["verb"]
    if len(verb) > 80 or not refusal.VERB_RE.fullmatch(verb):
        return _usage("--verb is a verb such as 'skill import'")
    name = opts.get("name", "-")
    if not refusal.clean_text(name):
        return _usage("--name is one line of at most %d characters" % refusal.VALUE_MAX)
    try:
        if verb_cmd == "acquire":
            out = acquire_git(opts["url"], ref=opts.get("ref"), commit=opts.get("commit"), path=opts.get("path", ""),
                              stage=opts["stage"], verb=verb, name=name)
        elif verb_cmd == "acquire-dir":
            out = acquire_dir(opts["source"], path=opts.get("path", ""), stage=opts["stage"], verb=verb)
        else:
            out = ls_remote(opts["url"], opts.get("ref"), verb=verb, name=name)
    except Refused as e:
        return _refuse(e)
    except OriginError as e:
        sys.stderr.write("qargi: %s: %s\n" % (verb, e))
        return 1
    except OSError as e:
        sys.stderr.write("qargi: %s: %s\n" % (verb, e.strerror or e))
        return 1
    sys.stdout.write(json.dumps(out, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
