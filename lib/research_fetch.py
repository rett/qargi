#!/usr/bin/env python3
"""The one fetcher of research and discovery: a GET over https to a host that a source of catalog/sources.json lists. Standard library only.

Every rule is checked before the request it guards: a Grant (never in a member run), typed values only in a URL, a listed host and public addresses at
every hop, the budget. No cookie, credential, proxy variable or netrc. The connection goes to an address that was checked, with no second lookup.
A transport is given in code only: no environment variable selects one or relaxes a rule. It has addresses(host, port, timeout, *, grant) and
request(host, port, addresses, target, headers, deadline, limit, charge, *, grant) -> (status, location or None, at most limit + 1 body bytes).
Raises packs_origin.Refused (a rule), Failed (no answer), OverBudget, SourcesError, StateError."""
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
import sys
sys.path.insert(0, HERE)
import packs_origin as PO
import procenv as PE

ROOT = os.path.dirname(HERE)
SOURCES = os.path.join(ROOT, "catalog", "sources.json")

REQUESTS_MAX = 25                   # of one operation, a redirect hop included
BYTES_MAX = 8 * 1024 * 1024         # all that one operation receives, headers included
BODY_MAX = 2 * 1024 * 1024
SECONDS = 90                        # one operation, from its first lookup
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
# the only values a URL may carry, each percent-encoded whole
PLACEHOLDERS = {
    "term": re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$"),
    "name": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})(?:/[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99}))?$"),
    "owner": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$"),
    "repo": re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$"),
}
PLACEHOLDER = re.compile(r"\{([a-z]+)\}")
TEMPLATE_RE = re.compile(r"^https://[a-z0-9.-]+/[A-Za-z0-9._~/?&=+:{}%-]*$")


class SourcesError(Exception):
    """A defect of the repository, never a refusal."""


class Failed(Exception):
    """reason: lookup, connect, tls, protocol, timeout or redirect."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class OverBudget(Exception):
    """limit: requests, bytes, body or seconds."""

    def __init__(self, limit):
        super().__init__(limit)
        self.limit = limit


class TransportError(Exception):
    """reason: as Failed."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def check_sources(data):
    """{id: source}, or SourcesError."""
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
    """(sources {id: source}, issue terms)."""
    try:
        with open(path or SOURCES, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise SourcesError("cannot read %s: %s" % (os.path.basename(path or SOURCES), e))
    return check_sources(data), list(data.get("issue_terms", []))


def build_url(sources, source_id, page, **values):
    """ValueError for a value that is not of its placeholder's form or a placeholder without a value."""
    tpl = sources[source_id]["urls"][page]

    def one(m):
        key = m.group(1)
        value = values.get(key)
        if not isinstance(value, str) or not PLACEHOLDERS[key].fullmatch(value):
            raise ValueError("the %s of %s %s is not of its form" % (key, source_id, page))
        return urllib.parse.quote(value, safe="")
    return PLACEHOLDER.sub(one, tpl)


class Budget:
    """The budget of one operation. clock: monotonic seconds."""

    def __init__(self, requests=REQUESTS_MAX, total=BYTES_MAX, body=BODY_MAX, seconds=SECONDS, clock=None):
        self.requests, self.total, self.body, self.seconds = requests, total, body, seconds
        self.clock = clock or time.monotonic
        self.made = 0
        self.bytes = 0
        self.end = None

    def left(self):
        """The clock starts at the first call."""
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
        """In time.monotonic(), whatever the budget's clock is."""
        self.need_time()
        return time.monotonic() + min(self.left(), REQUEST_SECONDS)

    def charge(self, n):
        """Failed answers and headers count too."""
        self.bytes += n
        if self.bytes > self.total:
            raise OverBudget("bytes")

    def limit(self):
        """(the most bytes the next body may have, the limit it is held to: body or bytes)."""
        rest = self.total - self.bytes
        return (self.body, "body") if self.body <= rest else (max(rest, 0), "bytes")


def address_range(text):
    """The range as the refusal names it, None for a public address. An IPv6 address that carries an IPv4 address is judged by both."""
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


class Grant:
    """The authorization of one online operation: only online_grant() makes one, and every entry that reaches the network checks it again."""

    _KEY = object()

    def __init__(self, key, verb, detail):
        if key is not Grant._KEY:
            raise TypeError("a Grant is made by research_fetch.online_grant")
        self.verb, self.detail, self.pid = verb, detail, os.getpid()


def online_grant(verb, detail, audit_verb="research"):
    """Refuses a member run, then writes the audit line before anything is fetched."""
    PO.require_lead()
    PE.audit(audit_verb, detail)
    return Grant(Grant._KEY, verb, detail)


def require_grant(grant, verb="discover research"):
    """The member test is made again here."""
    if not isinstance(grant, Grant) or grant.pid != os.getpid():
        raise PO.Refused("research-online-needed", [("verb", verb)])
    PO.require_lead()


STATUS_RE = re.compile(rb"^HTTP/1\.[01] ([1-5][0-9][0-9])(?: [\x20-\x7e\t]*)?$")
CHUNK_RE = re.compile(rb"^[0-9A-Fa-f]{1,8}$")    # no sign, at most 8 digits
LENGTH_RE = re.compile(rb"^[0-9]{1,15}$")
LINE_MAX = 8192                     # a status, header, chunk size or trailer line
HEADERS_MAX = 100                   # header (or trailer) lines of one response
HEAD_MAX = 64 * 1024                # the header block of one response


class _Wire:
    """Reads under one absolute time.monotonic() deadline; every byte is charged as it arrives, whatever happens after."""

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
        """Without its CRLF or LF."""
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
        """Fewer than n bytes only at the end of the answer."""
        while len(self.buf) < n and not self.eof:
            self._fill()
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out


def _headers(wire):
    """A name seen twice keeps its first value, but a second Content-Length or Transfer-Encoding is a protocol failure."""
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
    """At most limit + 1 bytes; sizes and trailers are bounded."""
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
    """The transport of production, with a bounded HTTP/1.1 of its own. TLS uses the compiled default CA locations."""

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
            paths = ssl.get_default_verify_paths()   # openssl_cafile and openssl_capath, never the paths SSL_CERT_FILE or SSL_CERT_DIR name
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
        """The lookup runs in a thread of its own: getaddrinfo has no timeout, and one that does not answer is left to end."""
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
        """GET at the first address that connects. The deadline bounds connect, handshake, header and body: a timer shuts the connection down whatever step it is in."""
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


class StateError(Exception):
    """The message names the place relative to the state directory; nothing was read, written or removed through it."""


DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def open_dir(*parts):
    """A descriptor of STATE/research[/PART...], each part opened from its parent without following a link. The caller closes it."""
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
    """StateError when name is there and is not a regular file of this user."""
    try:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat_regular(st) or st.st_uid != os.getuid():
        raise StateError("%s is not a private regular file of this user" % rel)


def read_file(dfd, name, most):
    """At most most + 1 bytes; None when it is missing or no regular file. Never opened through a link, never blocks on a pipe."""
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
    """False when something is there, which is left as it is."""
    tmp = _temp(dfd, data)
    try:
        os.link(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
        return True
    except FileExistsError:
        return False
    finally:
        os.unlink(tmp, dir_fd=dfd)


def write_replace(dfd, name, data, rel):
    """The rename replaces a link or a pipe as an entry of the directory and never writes through it."""
    tmp = _temp(dfd, data)
    try:
        os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    except OSError:
        os.unlink(tmp, dir_fd=dfd)
        raise StateError("%s cannot be replaced (a directory is there)" % rel)


def append_line(dfd, name, data, rel):
    """Whole lines, under an exclusive flock of name.lock beside it."""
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


class Page:
    """url is the one asked for, never one a redirect named: the source chose that, and it may carry a credential."""

    def __init__(self, url, status, body, redirects=0):
        self.url, self.status, self.body, self.redirects = url, status, body, redirects
        self.sha256 = hashlib.sha256(body).hexdigest()


class Fetcher:
    def __init__(self, sources, *, verb, grant=None, transport=None, budget=None):
        require_grant(grant, verb)           # before anything else: no source read, no lookup, no request
        self.grant = grant
        self.sources = sources
        self.verb = verb
        self.transport = transport or HttpsTransport()
        self.budget = budget or Budget()

    def url(self, source_id, page, **values):
        return build_url(self.sources, source_id, page, **values)

    def _write_log(self, line):
        line = dict({"ts": PE.now()}, **line)
        with StateDir() as d:
            append_line(d, "fetch.log", (json.dumps(line, sort_keys=True) + "\n").encode("utf-8"), "STATE/research/fetch.log")

    def _refuse_hop(self, source_id):
        self._write_log({"source": source_id, "status": "refused", "reason": "host-not-listed"})
        return PO.Refused("research-host-not-listed", [("verb", self.verb), ("source", source_id)])

    def _redirect(self, source_id, url, location):
        """Refused for a Location that does not parse, with none of its text in the message, the log or a traceback."""
        try:
            nxt = urllib.parse.urljoin(url, str(location).strip()).split("#", 1)[0]
            urllib.parse.urlsplit(nxt).port     # a port or a bracketed host that does not parse raises here
            return nxt
        except (ValueError, TypeError, UnicodeError):
            raise self._refuse_hop(source_id) from None

    def _hop(self, source_id, url):
        """(host, target), or Refused when the source may not fetch it."""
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
        """Every address must be public, not only the one used."""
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
        """Raises Refused before the request it would make, Failed or OverBudget."""
        asked = url
        for hop in range(REDIRECTS_MAX + 1):
            # a redirect's URL by its digest only: a source chose it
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
