#!/usr/bin/env python3
"""The one fetcher of research and discovery: a GET over https to a host that a source of catalog/sources.json lists, from this
process (http.client over ssl, standard library only), never by a program that reads a configuration of its own.

Rules, each before the request it guards:

- Who may: a Fetcher refuses a member run when it is made (member-lead-verb, exit 2; the test of lib/packs_origin.py require_lead),
  before any source is read, any name looked up or any request made.
- What may be sent: a URL is built from a template of its source, and each value put into it is checked against the strict
  pattern of its placeholder (PLACEHOLDERS) and percent-encoded whole. The values are the typed terms of a record and identifiers a
  source returned; nothing else has a placeholder, so a need, a project, a path or a branch cannot be put into a request. The only
  headers are Host, a fixed generic User-Agent that names no version, host, user or project, and Accept. No cookie, no credential,
  no proxy: http.client reads no proxy variable, no netrc, no curlrc and no other file of the user, and the trust store is the
  system's compiled default (ssl.get_default_verify_paths, the openssl_* paths: SSL_CERT_FILE and SSL_CERT_DIR are not read).
- Per hop: the URL is https on port 443 with no user, password or fragment, and its host is one of the `hosts` of the source
  (exact names); else research-host-not-listed, and that host receives no request. The host is then looked up within what is left
  of the budget; every address it gives must be public (packs_origin.public_address), else research-address-refused, and nothing
  is sent to it. The connection goes to one of the addresses that were checked (no second lookup), with the host name for TLS.
- Redirects are followed here, never by the transport, at most REDIRECTS_MAX: a Location is read against the URL it answered,
  and the hop it names is judged by the same rules before a request is made to it.
- Budget per operation (Budget): REQUESTS_MAX requests, BYTES_MAX bytes in all and BODY_MAX per body, SECONDS from the first
  request. A request over the count, a body over its limit or a clock past the end raises OverBudget(limit) and nothing more is
  fetched; the caller marks what it did not reach unknown.
- Log: one JSON line per request in STATE/research/fetch.log (mode 600; ts, source, url, status, bytes, sha256 of the body), and a
  line without a URL for a hop that was refused before its request. The URL of a hop a redirect named is logged by its sha256 only
  (url_sha256, with the hop's number): a source chose it, and its query may carry a credential. A Location that does not parse is
  refused as a host that is not listed, and no text of it reaches a message.

A transport is injected by code (the tests pass a fake that logs every request): no environment variable selects a program or
relaxes a rule. The interface: addresses(host, port, timeout) -> [address text] (TransportError when the name does not resolve), and
request(host, port, addresses, target, headers, timeout, limit) -> (status, location or None, body bytes of at most limit + 1)
(TransportError on a network or protocol failure). HttpsTransport is the transport of production.

Library: load_sources, check_sources, build_url, Budget, Fetcher (url, get), HttpsTransport, address_range. Errors: packs_origin.Refused (a rule,
rendered by lib/refusal.py), Failed (a page that did not answer), OverBudget (the budget is spent), SourcesError (catalog/sources.json is
not of its form). Standard library only."""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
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


# ---------------------------------------------------------------------------------------------------------------- the transport

class _Pinned(http.client.HTTPConnection):
    """An HTTP connection over a socket that is already connected (to a checked address) and wrapped: it never connects by itself."""

    def connect(self):
        raise TransportError("connect")


class HttpsTransport:
    """The transport of production. resolve is socket.getaddrinfo, connect socket.create_connection and wrap the TLS of the system's
    default trust store with the host name checked, unless a caller gives others in code (the tests give a connect and a wrap that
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
            paths = ssl.get_default_verify_paths()   # the compiled defaults: openssl_cafile and openssl_capath, not SSL_CERT_FILE or SSL_CERT_DIR
            cafile = paths.openssl_cafile if paths.openssl_cafile and os.path.isfile(paths.openssl_cafile) else None
            capath = paths.openssl_capath if paths.openssl_capath and os.path.isdir(paths.openssl_capath) else None
            if not cafile and not capath:
                raise TransportError("tls")
            ctx.load_verify_locations(cafile=cafile, capath=capath)
            self._ctx = ctx
        return self._ctx

    def _tls(self, sock, host):
        return self._context().wrap_socket(sock, server_hostname=host)

    def addresses(self, host, port, timeout):
        """The sorted addresses host resolves to; TransportError("lookup") when it does not within timeout. The lookup runs in a thread
        of its own (a resolver that does not answer is left to end; it holds nothing)."""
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

    def request(self, host, port, addresses, target, headers, timeout, limit):
        """(status, Location or None, at most limit + 1 bytes of the body) of GET target at the first of addresses that connects."""
        end = time.monotonic() + timeout
        sock = None
        for addr in addresses:
            try:
                sock = self.connect(addr, port, max(end - time.monotonic(), 0.001))
                break
            except OSError:
                continue
        if sock is None:
            raise TransportError("connect")
        try:
            try:
                sock.settimeout(max(end - time.monotonic(), 0.001))
                sock = self.wrap(sock, host)
            except (OSError, ssl.SSLError):
                raise TransportError("tls")
            conn = _Pinned(host, port, timeout=timeout)
            conn.sock = sock
            try:
                conn.putrequest("GET", target, skip_host=True, skip_accept_encoding=True)
                for k, v in headers:
                    conn.putheader(k, v)
                conn.endheaders()
                resp = conn.getresponse()
                status = resp.status
                location = resp.getheader("Location")
                body = bytearray()
                while len(body) <= limit:         # each read is bounded by the socket's timeout, and the loop by the end
                    if time.monotonic() >= end:
                        raise TransportError("timeout")
                    chunk = resp.read(min(CHUNK, limit + 1 - len(body)))
                    if not chunk:
                        break
                    body += chunk
                return status, location, bytes(body)
            except socket.timeout:
                raise TransportError("timeout")
            except (OSError, http.client.HTTPException, ssl.SSLError):
                raise TransportError("protocol")
        finally:
            try:
                sock.close()
            except OSError:
                pass


# ---------------------------------------------------------------------------------------------------------------- the fetcher

class Page:
    """What a GET gave: the URL that was asked for (built from the source's template; never one a redirect named, which the source
    chose and may carry a credential), how many redirects led to the answer, its status, its body and the sha256 of the body."""

    def __init__(self, url, status, body, redirects=0):
        self.url, self.status, self.body, self.redirects = url, status, body, redirects
        self.sha256 = hashlib.sha256(body).hexdigest()


class Fetcher:
    """GET of the pages of the sources, by the rules of this module. verb names the verb in a refusal; log is the fetch log (default
    STATE/research/fetch.log); budget a Budget; transport an HttpsTransport unless code gives another."""

    def __init__(self, sources, *, verb, transport=None, budget=None, log=None):
        PO.require_lead()                    # before anything else: no source read, no lookup, no request
        self.sources = sources
        self.verb = verb
        self.transport = transport or HttpsTransport()
        self.budget = budget or Budget()
        self.log = log

    # the URL ---------------------------------------------------------------------------------------------------------------------

    def url(self, source_id, page, **values):
        """build_url with the sources of this fetcher."""
        return build_url(self.sources, source_id, page, **values)

    # one page --------------------------------------------------------------------------------------------------------------------

    def _write_log(self, line):
        path = self.log
        if path is None:
            import paths
            path = os.path.join(paths.state(), "research", "fetch.log")
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        line = dict({"ts": PE.now()}, **line)
        PE.append_locked(path, (json.dumps(line, sort_keys=True) + "\n").encode("utf-8"))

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
            addrs = self.transport.addresses(host, PORT, min(REQUEST_SECONDS, self.budget.left()))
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
            try:
                status, location, body = self.transport.request(host, PORT, addrs, target, headers,
                                                                min(REQUEST_SECONDS, max(self.budget.left(), 0.001)), most)
            except TransportError as e:
                self._write_log(dict(named, source=source_id, status="error", reason=e.reason, bytes=0))
                if self.budget.left() <= 0:
                    raise OverBudget("seconds")
                raise Failed(e.reason)
            body = bytes(body)
            self._write_log(dict(named, source=source_id, status=status, bytes=len(body), sha256=hashlib.sha256(body).hexdigest()))
            if len(body) > most:
                raise OverBudget(which)
            self.budget.bytes += len(body)
            self.budget.need_time()
            if status in REDIRECTS:
                if not location:
                    raise Failed("redirect")
                url = self._redirect(source_id, url, location)
                continue
            return Page(asked, status, body, hop)
        raise Failed("redirect")
