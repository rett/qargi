#!/usr/bin/env python3
"""The one fetcher of research and discovery: a GET over https to a host that a source of catalog/sources.json lists, from this
process (its own bounded HTTP/1.1 over ssl, standard library only), never by a program that reads a configuration of its own.

Rules, each before the request it guards:

- Who may: the network is reached only with a Grant, which online_grant() alone makes: it refuses a member run (member-lead-verb,
  exit 2; the test of lib/packs_origin.py require_lead) and writes the operation's audit line before any request. A Fetcher, the
  transport's lookup and its request each take the grant and check it again (research-online-needed without one, member-lead-verb
  in a member run), before any source is read, any name looked up or any connection opened.
- What may be sent: a URL is built from a template of its source, and each value put into it is checked against the strict
  pattern of its placeholder (PLACEHOLDERS) and percent-encoded whole. The values are the typed terms of a record and identifiers a
  source returned; nothing else has a placeholder, so a need, a project, a path or a branch cannot be put into a request. The only
  headers are Host, a fixed generic User-Agent that names no version, host, user or project, and Accept (and Connection: close). No
  cookie, no credential, no proxy: the client reads no proxy variable, no netrc and no curlrc. The CA locations it passes to
  load_verify_locations are the compiled defaults (the openssl_cafile and openssl_capath of ssl.get_default_verify_paths), never the
  paths SSL_CERT_FILE or SSL_CERT_DIR name, though python's ssl module looks at those variables when it reports the defaults. TLS runs
  in this process, so OpenSSL reads its own configuration when it starts here, under the caller's environment (OPENSSL_CONF
  included): research is the lead's verb, run in the lead's environment, and is not isolated from it.
- Per hop: the URL is https on port 443 with no user, password or fragment, and its host is one of the `hosts` of the source
  (exact names); else research-host-not-listed, and that host receives no request. The host is then looked up within what is left
  of the budget; every address it gives must be public (packs_origin.public_address), else research-address-refused, and nothing
  is sent to it. The connection goes to one of the addresses that were checked (no second lookup), with the host name for TLS.
- Redirects are followed here, never by the transport, at most REDIRECTS_MAX: a Location is read against the URL it answered,
  and the hop it names is judged by the same rules before a request is made to it.
- Budget per operation (Budget): REQUESTS_MAX requests, BYTES_MAX bytes in all and BODY_MAX per body, SECONDS from the first
  request. Bytes are counted as they are read, header and failed answers included, and one deadline (the operation's end, or
  REQUEST_SECONDS) bounds each request from its connect to its last byte. A request over the count, bytes or a body over their limit
  or a clock past the end raises OverBudget(limit) and nothing more is fetched; the caller marks what it did not reach unknown.
- State: every directory under STATE/research is opened from its parent's descriptor without following a link and must be a
  directory of this user (mode 700); every file there is opened without following a link and without blocking, and checked to be a
  regular file of this user before it is read, appended to, replaced or given its mode (StateError otherwise).
- Log: one JSON line per request in STATE/research/fetch.log (mode 600; ts, source, url, status, bytes, sha256 of the body), and a
  line without a URL for a hop that was refused before its request. The URL of a hop a redirect named is logged by its sha256 only
  (url_sha256, with the hop's number): a source chose it, and its query may carry a credential. A Location that does not parse is
  refused as a host that is not listed, and no text of it reaches a message.

A transport is injected by code (the tests pass a fake that logs every request): no environment variable selects a program or
relaxes a rule. The interface: addresses(host, port, timeout, *, grant) -> [address text] (TransportError when the name does not
resolve), and request(host, port, addresses, target, headers, deadline, limit, charge, *, grant) -> (status, location or None, body bytes of at most limit + 1)
(TransportError on a network or protocol failure): deadline is an absolute time.monotonic() that bounds the whole request, header and
body, and charge(n) is called with every count of bytes read as they arrive (it raises OverBudget past the budget), so a request that
fails is charged what it read. HttpsTransport is the transport of production: a small HTTP/1.1 client of its own (no http.client),
whose header block, lines, chunk sizes and trailers are bounded.

Library: load_sources, check_sources, build_url, online_grant, Grant, require_grant, Budget, Fetcher (url, get), HttpsTransport,
address_range; for the research state
open_dir, StateDir, check_file, read_file, write_new, write_replace, append_line. Errors: packs_origin.Refused (a rule,
rendered by lib/refusal.py), Failed (a page that did not answer), OverBudget (the budget is spent), SourcesError (catalog/sources.json is
not of its form), StateError (a place of the research state is a link, another's, or of the wrong type). Standard library
only."""
import hashlib
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
import sys  # noqa: E402
sys.path.insert(0, HERE)
import packs_origin as PO  # noqa: E402  the address check and the member test
import procenv as PE  # noqa: E402  the time stamp and the locked append

ROOT = os.path.dirname(HERE)
SOURCES = os.path.join(ROOT, "catalog", "sources.json")

REQUESTS_MAX = 25                   # requests of one operation, a redirect hop included
BYTES_MAX = 8 * 1024 * 1024         # the bodies of one operation together
BODY_MAX = 2 * 1024 * 1024          # one body
SECONDS = 90                        # one operation, from its first request
REQUEST_SECONDS = 20                # one lookup, or one request with its body
REDIRECTS_MAX = 3
REDIRECTS = (301, 302, 303, 307, 308)
PORT = 443
CHUNK = 64 * 1024
USER_AGENT = "research-client"      # generic: no version, host, user or project
ACCEPT = "application/json"

KINDS = ("registry", "skills-index", "repository", "advisories")
SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
PAGE_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
PARSER_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
# the values a URL may carry, each percent-encoded whole: a typed term; an entry name a source returned; an owner and a repository
# name of a forge
PLACEHOLDERS = {
    "term": re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$"),
    "name": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})(?:/[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99}))?$"),
    "owner": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$"),
    "repo": re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$"),
}
PLACEHOLDER = re.compile(r"\{([a-z]+)\}")
TEMPLATE_RE = re.compile(r"^https://[a-z0-9.-]+/[A-Za-z0-9._~/?&=+:{}%-]*$")


class SourcesError(Exception):
    """catalog/sources.json cannot be read or is not of its form: a defect of the repository, never a refusal."""


class Failed(Exception):
    """A page that did not answer: reason is a label (lookup, connect, tls, protocol, timeout, redirect, status)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class OverBudget(Exception):
    """The budget of the operation is spent: limit is requests, bytes, body or seconds."""

    def __init__(self, limit):
        super().__init__(limit)
        self.limit = limit


class TransportError(Exception):
    """A transport could not look a name up, connect, speak TLS or HTTP, or finish in time (reason, as Failed)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------------------------------------------- the sources

def check_sources(data):
    """{id: source} of the document of catalog/sources.json, each source checked, else SourcesError naming what is wrong."""
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("sources"), list):
        raise SourcesError("not a sources document of format 1 with a list of sources")
    terms = data.get("issue_terms", [])
    if not isinstance(terms, list) or not all(isinstance(t, str) and PLACEHOLDERS["term"].fullmatch(t) for t in terms):
        raise SourcesError("issue_terms is not a list of terms")
    out = {}
    for s in data["sources"]:
        sid = s.get("id") if isinstance(s, dict) else None
        if not isinstance(sid, str) or not SOURCE_ID_RE.fullmatch(sid) or sid in out:
            raise SourcesError("a source has no id of the form, or a second source has its id")
        if s.get("kind") not in KINDS:
            raise SourcesError("%s: kind is not one of %s" % (sid, ", ".join(KINDS)))
        hosts = s.get("hosts")
        if not isinstance(hosts, list) or not hosts or not all(isinstance(h, str) and PO.HOST_RE.fullmatch(h) and "." in h for h in hosts):
            raise SourcesError("%s: hosts is not a list of exact host names" % sid)
        if not isinstance(s.get("parser"), str) or not PARSER_RE.fullmatch(s["parser"]):
            raise SourcesError("%s: parser is not a parser id" % sid)
        ttl = s.get("ttl_hours")
        if not isinstance(ttl, int) or isinstance(ttl, bool) or not 0 < ttl <= 24 * 30:
            raise SourcesError("%s: ttl_hours is not a number of hours from 1 to 720" % sid)
        urls = s.get("urls")
        if not isinstance(urls, dict) or not urls:
            raise SourcesError("%s: urls is not a map of page to template" % sid)
        for page, tpl in urls.items():
            if not PAGE_RE.fullmatch(page) or not isinstance(tpl, str) or not TEMPLATE_RE.fullmatch(tpl):
                raise SourcesError("%s: the page %s has no template of the form" % (sid, page))
            if any(p not in PLACEHOLDERS for p in PLACEHOLDER.findall(tpl)):
                raise SourcesError("%s: the template of %s names a placeholder that is not one of %s" % (sid, page, ", ".join(PLACEHOLDERS)))
            if urllib.parse.urlsplit(tpl).hostname not in hosts:
                raise SourcesError("%s: the template of %s names a host the source does not list" % (sid, page))
        for key in ("repository_hosts",):
            if key in s and not (isinstance(s[key], list) and all(isinstance(h, str) and PO.HOST_RE.fullmatch(h) for h in s[key])):
                raise SourcesError("%s: %s is not a list of host names" % (sid, key))
        if "repository" in s and not (isinstance(s["repository"], str) and s["repository"].startswith("https://")):
            raise SourcesError("%s: repository is not an https URL" % sid)
        out[sid] = s
    return out


def load_sources(path=None):
    """(sources {id: source}, issue terms) of catalog/sources.json (or path)."""
    try:
        with open(path or SOURCES, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise SourcesError("cannot read %s: %s" % (os.path.basename(path or SOURCES), e))
    return check_sources(data), list(data.get("issue_terms", []))


def build_url(sources, source_id, page, **values):
    """The URL of page of the source with values put into its template, each checked against its placeholder's pattern and
    percent-encoded whole; ValueError for a value that is not of its form or a placeholder without a value."""
    tpl = sources[source_id]["urls"][page]

    def one(m):
        key = m.group(1)
        value = values.get(key)
        if not isinstance(value, str) or not PLACEHOLDERS[key].fullmatch(value):
            raise ValueError("the %s of %s %s is not of its form" % (key, source_id, page))
        return urllib.parse.quote(value, safe="")
    return PLACEHOLDER.sub(one, tpl)


# ---------------------------------------------------------------------------------------------------------------- the budget

class Budget:
    """The budget of one operation: requests, bytes in all, bytes per body and seconds from the first request (clock: monotonic
    seconds; a test passes its own)."""

    def __init__(self, requests=REQUESTS_MAX, total=BYTES_MAX, body=BODY_MAX, seconds=SECONDS, clock=None):
        self.requests, self.total, self.body, self.seconds = requests, total, body, seconds
        self.clock = clock or time.monotonic
        self.made = 0
        self.bytes = 0
        self.end = None

    def left(self):
        """The seconds left; the clock starts at the first call."""
        if self.end is None:
            self.end = self.clock() + self.seconds
        return self.end - self.clock()

    def need_time(self):
        if self.left() <= 0:
            raise OverBudget("seconds")

    def take_request(self):
        self.need_time()
        if self.made >= self.requests:
            raise OverBudget("requests")
        self.made += 1

    def deadline(self):
        """The time.monotonic() by which the next request must be done: the operation's end or REQUEST_SECONDS from now."""
        self.need_time()
        return time.monotonic() + min(self.left(), REQUEST_SECONDS)

    def charge(self, n):
        """Count n bytes read (a header, a body, or part of one that then failed); OverBudget once all of them pass the total."""
        self.bytes += n
        if self.bytes > self.total:
            raise OverBudget("bytes")

    def limit(self):
        """(the most bytes the next body may have, the limit it is held to: body or bytes)."""
        rest = self.total - self.bytes
        return (self.body, "body") if self.body <= rest else (max(rest, 0), "bytes")


# ---------------------------------------------------------------------------------------------------------------- addresses

def address_range(text):
    """The range of an address that is not public, as the refusal names it (loopback, private, link-local, multicast, reserved); None
    for a public one. An IPv6 address that carries an IPv4 address is judged by both."""
    if PO.public_address(text):
        return None
    try:
        ips = [ipaddress.ip_address(text.split("%", 1)[0])]
    except ValueError:
        return "reserved"
    if ips[0].version == 6:
        inner = PO._embedded_ipv4(ips[0])
        if inner is not None:
            ips.append(inner)
    for ip in ips:
        if ip.is_loopback:
            return "loopback"
        if ip.is_link_local:
            return "link-local"
        if ip.is_multicast:
            return "multicast"
    for ip in ips:
        if ip.is_private:
            return "private"
    return "reserved"


# ---------------------------------------------------------------------------------------------------------------- the grant

class Grant:
    """The authorization of one online operation. Only online_grant() makes one: it refuses a member run and writes the operation's
    audit line before any request. A Fetcher and the transport's lookup and request each take it and check it again (require_grant),
    so no entry of this module reaches the network without the decision and the record of the verb that asked for it."""

    _KEY = object()

    def __init__(self, key, verb, detail):
        if key is not Grant._KEY:
            raise TypeError("a Grant is made by research_fetch.online_grant")
        self.verb, self.detail, self.pid = verb, detail, os.getpid()


def online_grant(verb, detail, audit_verb="research"):
    """The Grant of an online operation of verb: refuses a member run (member-lead-verb), then writes the audit line (audit_verb,
    detail) before anything is fetched."""
    PO.require_lead()
    PE.audit(audit_verb, detail)
    return Grant(Grant._KEY, verb, detail)


def require_grant(grant, verb="discover research"):
    """Refused research-online-needed unless grant is a Grant of this process; then the member test again (member-lead-verb)."""
    if not isinstance(grant, Grant) or grant.pid != os.getpid():
        raise PO.Refused("research-online-needed", [("verb", verb)])
    PO.require_lead()


# ---------------------------------------------------------------------------------------------------------------- the transport

STATUS_RE = re.compile(rb"^HTTP/1\.[01] ([1-5][0-9][0-9])(?: [\x20-\x7e\t]*)?$")
CHUNK_RE = re.compile(rb"^[0-9A-Fa-f]{1,8}$")    # a chunk size: hex, no sign, at most 8 digits (under 4 GiB)
LENGTH_RE = re.compile(rb"^[0-9]{1,15}$")
LINE_MAX = 8192                     # a status, header, chunk size or trailer line
HEADERS_MAX = 100                   # header (or trailer) lines of one response
HEAD_MAX = 64 * 1024                # the header block of one response


class _Wire:
    """The reading side of one connection, under one absolute deadline (time.monotonic): before each recv the socket's timeout is set
    to what is left, and every byte read is charged (charge(n), which may raise OverBudget) as it arrives, whatever happens after."""

    def __init__(self, sock, deadline, charge):
        self.sock, self.deadline, self.charge = sock, deadline, charge
        self.buf = bytearray()
        self.eof = False
        self.read = 0

    def _fill(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TransportError("timeout")
        try:
            self.sock.settimeout(left)
            data = self.sock.recv(CHUNK)
        except socket.timeout:
            raise TransportError("timeout")
        except (OSError, ssl.SSLError):
            raise TransportError("timeout" if time.monotonic() >= self.deadline else "protocol")
        if not data:
            if time.monotonic() >= self.deadline:
                raise TransportError("timeout")    # the timer shut the connection at the deadline
            self.eof = True
            return
        self.read += len(data)
        self.charge(len(data))
        self.buf += data

    def line(self, most=LINE_MAX):
        """One line without its CRLF (or LF); TransportError when it is longer than most or the answer ends first."""
        while True:
            i = self.buf.find(b"\n")
            if i >= 0:
                if i > most:
                    raise TransportError("protocol")
                out = bytes(self.buf[:i])
                del self.buf[:i + 1]
                return out[:-1] if out.endswith(b"\r") else out
            if len(self.buf) > most:
                raise TransportError("protocol")
            if self.eof:
                raise TransportError("protocol")
            self._fill()

    def take(self, n):
        """Up to n bytes (fewer only at the end of the answer)."""
        while len(self.buf) < n and not self.eof:
            self._fill()
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out


def _headers(wire):
    """{lower-case name: value} of a header block, bounded in lines and bytes; a name seen twice keeps its first value, except that a
    second Content-Length or Transfer-Encoding is a protocol failure."""
    out, total = {}, 0
    for _ in range(HEADERS_MAX + 1):
        line = wire.line()
        total += len(line) + 2
        if total > HEAD_MAX:
            raise TransportError("protocol")
        if not line:
            return out
        name, sep, value = line.partition(b":")
        if not sep or not re.fullmatch(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
            raise TransportError("protocol")
        key = name.decode("ascii").lower()
        if key in out and key in ("content-length", "transfer-encoding"):
            raise TransportError("protocol")
        out.setdefault(key, value.strip())
    raise TransportError("protocol")


def _chunked(wire, limit):
    """The body of a chunked answer, at most limit + 1 bytes: a chunk size is hex of at most 8 digits (no sign, no space, extensions
    after ';' ignored), each chunk is read only up to what the limit leaves, and the trailers are bounded like headers."""
    body = bytearray()
    while True:
        size = wire.line(256).split(b";", 1)[0].strip()
        if not CHUNK_RE.fullmatch(size):
            raise TransportError("protocol")
        n = int(size, 16)
        if n == 0:
            _headers(wire)
            return bytes(body)
        want = min(n, limit + 1 - len(body))
        part = wire.take(want)
        if len(part) < want:
            raise TransportError("protocol")
        body += part
        if len(body) > limit:
            return bytes(body)
        if wire.line(2) != b"":
            raise TransportError("protocol")


class HttpsTransport:
    """The transport of production. resolve is socket.getaddrinfo, connect socket.create_connection and wrap TLS (1.2 or newer) with the
    compiled default CA locations and the host name checked, unless a caller gives others in code (the tests give a connect and a wrap that
    reach a plain local server, to see what is sent)."""

    def __init__(self, resolve=None, connect=None, wrap=None):
        self.resolve = resolve or socket.getaddrinfo
        self.connect = connect or (lambda addr, port, timeout: socket.create_connection((addr, port), timeout=timeout))
        self.wrap = wrap or self._tls
        self._ctx = None

    def _context(self):
        if self._ctx is None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.check_hostname = True
            ctx.verify_mode = ssl.CERT_REQUIRED
            paths = ssl.get_default_verify_paths()   # passed on: openssl_cafile and openssl_capath, never the paths SSL_CERT_FILE or SSL_CERT_DIR name
            cafile = paths.openssl_cafile if paths.openssl_cafile and os.path.isfile(paths.openssl_cafile) else None
            capath = paths.openssl_capath if paths.openssl_capath and os.path.isdir(paths.openssl_capath) else None
            if not cafile and not capath:
                raise TransportError("tls")
            ctx.load_verify_locations(cafile=cafile, capath=capath)
            self._ctx = ctx
        return self._ctx

    def _tls(self, sock, host):
        return self._context().wrap_socket(sock, server_hostname=host)

    def addresses(self, host, port, timeout, *, grant):
        """The sorted addresses host resolves to (grant: the operation's Grant, checked first); TransportError("lookup") when it does not within timeout. The lookup runs in a thread
        of its own (a resolver that does not answer is left to end; it holds nothing)."""
        require_grant(grant)
        got = {}

        def look():
            try:
                got["infos"] = self.resolve(host, port, type=socket.SOCK_STREAM)
            except (OSError, UnicodeError):
                got["infos"] = None
        t = threading.Thread(target=look, name="qargi-research-lookup", daemon=True)
        t.start()
        t.join(max(timeout, 0))
        infos = got.get("infos")
        if t.is_alive() or not infos:
            raise TransportError("lookup")
        return sorted({info[4][0] for info in infos})

    def request(self, host, port, addresses, target, headers, deadline, limit, charge, *, grant):
        """(status, Location or None, at most limit + 1 bytes of the body) of GET target at the first of addresses that connects. One
        absolute deadline (time.monotonic) bounds the connect, the TLS handshake, the header and the body: each step and each recv is
        given what is left of it, and a timer shuts the connection down at the deadline whatever step it is in. Every byte read is
        charged (charge(n)) as it arrives, also when the request then fails. HTTP/1.1 with Connection: close; a body is read by its
        Content-Length, by bounded chunks (Transfer-Encoding chunked, nothing else) or to the end. TransportError on a failure. grant is the operation's Grant, checked before anything is opened."""
        require_grant(grant)

        def left():
            rest = deadline - time.monotonic()
            if rest <= 0:
                raise TransportError("timeout")
            return rest
        sock = None
        for addr in addresses:
            try:
                sock = self.connect(addr, port, left())
                break
            except OSError:
                continue
        if sock is None:
            raise TransportError("timeout" if time.monotonic() >= deadline else "connect")
        guard = sock.dup()                    # the same connection: shutting it down ends a read in any step, TLS included
        timer = threading.Timer(max(deadline - time.monotonic(), 0), _shut, (guard,))
        timer.daemon = True
        timer.start()
        try:
            try:
                sock.settimeout(left())
                sock = self.wrap(sock, host)
            except TransportError:
                raise
            except (OSError, ssl.SSLError):
                raise TransportError("timeout" if time.monotonic() >= deadline else "tls")
            head = "GET %s HTTP/1.1\r\n%sConnection: close\r\n\r\n" % (target, "".join("%s: %s\r\n" % kv for kv in headers))
            try:
                sock.settimeout(left())
                sock.sendall(head.encode("ascii"))
            except (OSError, ssl.SSLError, UnicodeError):
                raise TransportError("timeout" if time.monotonic() >= deadline else "protocol")
            wire = _Wire(sock, deadline, charge)
            m = STATUS_RE.fullmatch(wire.line())
            if not m:
                raise TransportError("protocol")
            status = int(m.group(1))
            hdrs = _headers(wire)
            location = hdrs.get("location")
            location = location.decode("latin-1") if location is not None else None
            te, cl = hdrs.get("transfer-encoding"), hdrs.get("content-length")
            if status < 200 or status in (204, 304):
                body = b""
            elif te is not None:
                if te.lower() != b"chunked":
                    raise TransportError("protocol")
                body = _chunked(wire, limit)
            elif cl is not None:
                if not LENGTH_RE.fullmatch(cl):
                    raise TransportError("protocol")
                n = int(cl)
                body = wire.take(min(n, limit + 1))
                if len(body) < min(n, limit + 1):
                    raise TransportError("protocol")
            else:
                body = bytearray()
                while len(body) <= limit:
                    part = wire.take(min(CHUNK, limit + 1 - len(body)))
                    if not part:
                        break
                    body += part
                body = bytes(body)
            return status, location, body
        finally:
            timer.cancel()
            for s_ in (sock, guard):
                try:
                    s_.close()
                except OSError:
                    pass


def _shut(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------------------------- research state

class StateError(Exception):
    """A place of the research state is not what it must be (a link, another owner's, not a directory or not a regular file): the
    message names it relative to the state directory, and nothing was read, written or removed through it."""


DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def open_dir(*parts):
    """A descriptor of STATE/research[/PART...], each component opened from its parent's descriptor without following a link (made
    0700 when it is not there), each a directory of this user, given mode 0700 through its descriptor. The state directory itself is
    the one qargi uses (made when missing). StateError otherwise. The caller closes the descriptor."""
    import paths
    state = paths.state()
    os.makedirs(state, mode=0o700, exist_ok=True)
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    rel = "STATE"
    try:
        for part in ("research",) + tuple(parts):
            rel += "/" + part
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            try:
                nfd = os.open(part, DIR_FLAGS, dir_fd=fd)
            except OSError:
                raise StateError("%s is not a private directory of this user (a link, or not a directory)" % rel)
            os.close(fd)
            fd = nfd
            if os.fstat(fd).st_uid != os.getuid():
                raise StateError("%s is not a private directory of this user (another owner's)" % rel)
            os.fchmod(fd, 0o700)
        return fd
    except BaseException:
        os.close(fd)
        raise


class StateDir:
    """A context manager: the descriptor of a research directory (open_dir), closed at the end."""

    def __init__(self, *parts):
        self.parts = parts

    def __enter__(self):
        self.fd = open_dir(*self.parts)
        return self.fd

    def __exit__(self, *exc):
        os.close(self.fd)


def stat_regular(st):
    return stat.S_ISREG(st.st_mode)


def _regular(fd, rel):
    st = os.fstat(fd)
    if not stat_regular(st) or st.st_uid != os.getuid():
        os.close(fd)
        raise StateError("%s is not a private regular file of this user" % rel)


def check_file(dfd, name, rel):
    """StateError when name in the directory dfd is there and is not a regular file of this user (a link, a pipe, another's)."""
    try:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat_regular(st) or st.st_uid != os.getuid():
        raise StateError("%s is not a private regular file of this user" % rel)


def read_file(dfd, name, most):
    """The bytes of name in dfd, at most most + 1 of them, or None when it is not there or is not a regular file (a link or a pipe
    is never opened through: no-follow, non-blocking, and the type checked on the open descriptor)."""
    try:
        fd = os.open(name, os.O_RDONLY | FILE_FLAGS, dir_fd=dfd)
    except OSError:
        return None
    try:
        if not stat_regular(os.fstat(fd)):
            return None
        os.set_blocking(fd, True)
        out = bytearray()
        while len(out) <= most:
            part = os.read(fd, min(1 << 20, most + 1 - len(out)))
            if not part:
                break
            out += part
        return bytes(out)
    finally:
        os.close(fd)


def _temp(dfd, data):
    """A new temporary file in dfd (mode 600, never through a link) holding data, synced: its name."""
    import secrets
    name = ".tmp-" + secrets.token_hex(8)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FILE_FLAGS, 0o600, dir_fd=dfd)
    try:
        os.set_blocking(fd, True)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    return name


def write_new(dfd, name, data):
    """Publish data as name in dfd (mode 600) only where nothing is: False when something is there (it is left as it is)."""
    tmp = _temp(dfd, data)
    try:
        os.link(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
        return True
    except FileExistsError:
        return False
    finally:
        os.unlink(tmp, dir_fd=dfd)


def write_replace(dfd, name, data, rel):
    """Write data as name in dfd (mode 600), replacing whatever entry is there whole: a rename replaces a link or a pipe as an entry of
    the directory and never writes through it. StateError when it cannot (a directory is there)."""
    tmp = _temp(dfd, data)
    try:
        os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    except OSError:
        os.unlink(tmp, dir_fd=dfd)
        raise StateError("%s cannot be replaced (a directory is there)" % rel)


def append_line(dfd, name, data, rel):
    """Append data (whole lines) to name in dfd under an exclusive flock of name.lock beside it; both are opened without following a
    link, must be regular files of this user, and get mode 600 through their descriptors. StateError otherwise."""
    import fcntl
    try:
        lfd = os.open(name + ".lock", os.O_WRONLY | os.O_CREAT | FILE_FLAGS, 0o600, dir_fd=dfd)
    except OSError:
        raise StateError("%s.lock is not a private regular file of this user" % rel)
    _regular(lfd, rel + ".lock")
    try:
        os.fchmod(lfd, 0o600)
        fcntl.flock(lfd, fcntl.LOCK_EX)
        try:
            fd = os.open(name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | FILE_FLAGS, 0o600, dir_fd=dfd)
        except OSError:
            raise StateError("%s is not a private regular file of this user" % rel)
        _regular(fd, rel)
        try:
            os.fchmod(fd, 0o600)
            os.set_blocking(fd, True)
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
        finally:
            os.close(fd)
    finally:
        os.close(lfd)


# ---------------------------------------------------------------------------------------------------------------- the fetcher

class Page:
    """What a GET gave: the URL that was asked for (built from the source's template; never one a redirect named, which the source
    chose and may carry a credential), how many redirects led to the answer, its status, its body and the sha256 of the body."""

    def __init__(self, url, status, body, redirects=0):
        self.url, self.status, self.body, self.redirects = url, status, body, redirects
        self.sha256 = hashlib.sha256(body).hexdigest()


class Fetcher:
    """GET of the pages of the sources, by the rules of this module. verb names the verb in a refusal; budget a Budget; transport an
    HttpsTransport unless code gives another. The fetch log is STATE/research/fetch.log, appended through append_line."""

    def __init__(self, sources, *, verb, grant=None, transport=None, budget=None):
        require_grant(grant, verb)           # before anything else: no source read, no lookup, no request
        self.grant = grant
        self.sources = sources
        self.verb = verb
        self.transport = transport or HttpsTransport()
        self.budget = budget or Budget()

    # the URL ---------------------------------------------------------------------------------------------------------------------

    def url(self, source_id, page, **values):
        """build_url with the sources of this fetcher."""
        return build_url(self.sources, source_id, page, **values)

    # one page --------------------------------------------------------------------------------------------------------------------

    def _write_log(self, line):
        line = dict({"ts": PE.now()}, **line)
        with StateDir() as d:
            append_line(d, "fetch.log", (json.dumps(line, sort_keys=True) + "\n").encode("utf-8"), "STATE/research/fetch.log")

    def _refuse_hop(self, source_id):
        self._write_log({"source": source_id, "status": "refused", "reason": "host-not-listed"})
        return PO.Refused("research-host-not-listed", [("verb", self.verb), ("source", source_id)])

    def _redirect(self, source_id, url, location):
        """The URL a Location leads to from url, without its fragment. A Location that does not parse (a parser's error names the text
        the source wrote) is the fixed refusal research-host-not-listed, with nothing of it in the message, the log or a traceback."""
        try:
            nxt = urllib.parse.urljoin(url, str(location).strip()).split("#", 1)[0]
            urllib.parse.urlsplit(nxt).port     # a port or a bracketed host that does not parse raises here
            return nxt
        except (ValueError, TypeError, UnicodeError):
            raise self._refuse_hop(source_id) from None

    def _hop(self, source_id, url):
        """(host, target) of url when it may be fetched for the source, else Refused research-host-not-listed (a URL that is not
        https on port 443, has a user, or names another host)."""
        s = self.sources[source_id]
        try:
            parts = urllib.parse.urlsplit(url)
            port = parts.port
        except ValueError:
            parts, port = None, None
        host = (parts.hostname or "") if parts else ""
        ok = (parts is not None and parts.scheme == "https" and not parts.username and not parts.password and port in (None, PORT)
              and host in s["hosts"] and parts.netloc.lower() in (host, "%s:%d" % (host, PORT)))
        if not ok:
            raise self._refuse_hop(source_id)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        if any(ord(c) < 33 or ord(c) > 126 for c in target):
            target = urllib.parse.quote(target, safe="/?&=+:%~-._,!$'()*;@")
        return host, target

    def _addresses(self, source_id, host):
        """The checked addresses of host: every one public, else Refused research-address-refused; Failed("lookup") when it does not
        resolve in time."""
        self.budget.need_time()
        try:
            addrs = self.transport.addresses(host, PORT, min(REQUEST_SECONDS, self.budget.left()), grant=self.grant)
        except TransportError as e:
            if self.budget.left() <= 0:
                raise OverBudget("seconds")
            raise Failed(e.reason)
        if not addrs:
            raise Failed("lookup")
        for a in addrs:
            rng = address_range(a)
            if rng:
                self._write_log({"source": source_id, "status": "refused", "reason": "address-" + rng})
                raise PO.Refused("research-address-refused", [("verb", self.verb), ("host", host), ("range", rng)])
        return addrs

    def get(self, source_id, url):
        """The Page of url, a page of the source, after at most REDIRECTS_MAX redirects each judged before it is requested. Raises
        Refused (a hop to a host that is not listed or to an address that is not public: no request was made to it), Failed (no
        answer, a redirect without a Location or too many) or OverBudget."""
        asked = url
        for hop in range(REDIRECTS_MAX + 1):
            # the URL a record holds: the one asked for, or a redirect's by its digest only (a source chose it)
            named = {"url": url} if hop == 0 else {"redirect": hop, "url_sha256": hashlib.sha256(url.encode("utf-8", "replace")).hexdigest()}
            host, target = self._hop(source_id, url)
            addrs = self._addresses(source_id, host)
            self.budget.take_request()
            most, which = self.budget.limit()
            headers = [("Host", host), ("User-Agent", USER_AGENT), ("Accept", ACCEPT)]
            got = [0]

            def charge(n):
                got[0] += n
                self.budget.charge(n)
            try:
                status, location, body = self.transport.request(host, PORT, addrs, target, headers, self.budget.deadline(), most, charge,
                                                                grant=self.grant)
            except TransportError as e:
                self._write_log(dict(named, source=source_id, status="error", reason=e.reason, bytes=got[0]))
                if self.budget.left() <= 0:
                    raise OverBudget("seconds")
                raise Failed(e.reason)
            except OverBudget:
                self._write_log(dict(named, source=source_id, status="over-budget", bytes=got[0]))
                raise
            body = bytes(body)
            self._write_log(dict(named, source=source_id, status=status, bytes=got[0], sha256=hashlib.sha256(body).hexdigest()))
            if len(body) > most:
                raise OverBudget(which)
            self.budget.need_time()
            if status in REDIRECTS:
                if not location:
                    raise Failed("redirect")
                url = self._redirect(source_id, url, location)
                continue
            return Page(asked, status, body, hop)
        raise Failed("redirect")
