#!/usr/bin/env python3
"""A whole-suite run made on one host for another (docs/reference/suite-serve.md): what `qargi suite serve` (lib/suite_serve.sh) reads, checks, builds and signs on the
host that runs, and what `qargi feature verify NAME --on DEST` (lib/suite_on.sh) sends, reads and judges on the host that asks.

Every subcommand prints one JSON object. The exit status is 0 when the object says how the question was answered, whatever the answer is, and 1 for a fault of the host.

  request                                 the request on standard input: {"ok": true, "request": {...}} or {"ok": false, "cause": CAUSE, "text": TEXT}
  bundle --out FILE --bytes N --sha256 H  the N bytes that follow a request on standard input, written to FILE when they have that digest
  code                                    {"version", "code"}: the version of this qargi and the digest of its code (code_digest)
  key --key FILE                          whether the key signs, shown on a constant text: {"ok", "principal", "key"}
  live --dir DIR                          {"live": true|false}: whether the run of the directory of a commit is alive
  ask --state DIR --tool-key FILE         the answer to `ask`: {"request", "project"} on standard input
  clone --repo REPO --dir DIR             the clone of a run, DIR/clone, for the request in DIR/request.new (with DIR/bundle when it has a bundle)
  doctor --repo DIR --answers FILE        the project's doctor command run in the checkout DIR: {"command", "exit", "lines"}; command is null when the project has none
  differs                                 {"asked", "found"} on standard input, two such objects: {"equal": true} or {"equal": false, "what", "asked", "found", "text"}
  reason --dir DIR [--code C --text T]    writes DIR/reason.json, why a run ended without a result: C and T, else what the messages in DIR/errors say. With --difference
                                          the answer of `differs` is read on standard input, and its text, `what`, `asked` and `found` are the reason of the code C
  document --dir DIR --key FILE [--log F] the document of a run, from its record on standard input, and its signature: DIR/document and DIR/signature
  record --file FILE --signers FILE       a record that holds a document (its member `remote`): whether it says what the signed text says and the signature verifies
  skips                                   {"report", "reference"} on standard input, two skip reports
  local --reference FILE                  see local_skips

  The asking side. What the other host wrote is checked member by member here, and its texts are printable when they leave this file.
  offer --repo REPO --commit H            what is asked about: {"commit", "tree", "refs", "candidates"}
  pack --repo REPO --feature N --out F    {"commit", "refs", "held"} on standard input: the git bundle of what the other host lacks: {"ok", "bundle": null or {"bytes",
                                          "sha256"}, "commits"}
  compose --out FILE                      a request on standard input, written to FILE as it is sent (its first line and the JSON)
  answer --file FILE                      an answer of the other host, checked: {"ok": true, "answer": {...}}
  meet --signers FILE                     {"answer", "command", "environment_id"} on standard input: whether the owner accepted the key that the other host names, and whether
                                          its project and its qargi are the ones of this host: {"ok"}, else {"ok": false, "code", "what", ...}
  judge --signers FILE                    {"answer", "want", "reference"} on standard input: the document of the answer against what this host asked for and what holds here:
                                          {"ok": true, "record", ...}, else {"ok": false, "code", "what", ...}

The directory of a commit is STATE/suite-remote/PROJECT/COMMIT (lib/suite_serve.sh makes and empties it). Standard library only."""
import argparse
import calendar
import collections
import glob
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time

LIB = os.path.dirname(os.path.realpath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)
import gates as G  # noqa: E402
import marshal_sign as S  # noqa: E402

NS = "qargi-suite-run/1"
TOOL = os.path.dirname(LIB)
PROTOCOL = 1
REQUEST_MAX = 1024 * 1024        # the JSON of a request
HEADER_RE = re.compile(rb"qargi-suite 1 ([1-9][0-9]{0,6})\n")
PROJECT_RE = re.compile(r"[a-z][a-z0-9]{0,23}")
NAME_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
OID_RE = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
VERSION_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,39}")
NONCE_RE = re.compile(r"[0-9a-f]{32}")
ENV_ID_RE = re.compile(r"[0-9a-f]{1,64}")
CODE_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+")
TRACKING = ("refs/remotes/origin/develop", "refs/remotes/origin/master")   # the refs besides the tags that a run's clone has
CANDIDATES_MAX = 256
LINES_SHOWN = 5
NAMES_MAX, NAME_CUT = 200, 300   # the failing tests a document names, as the entry of the history has them
DOCTOR_SECONDS = 900
KEY_CHECK = b"qargi suite serve: this key signs\n"
ASK_KEYS = {"op", "project", "commit", "candidates"}
RUN_KEYS = {"op", "project", "name", "commit", "tree", "command", "environment_id", "refs", "doctor", "qargi", "queue_wait", "again", "nonce", "bundle"}
RECORD_KEYS = {"sha", "result", "at", "command", "seconds", "mode", "tree", "run", "gates", "environment", "skips"}
DOCUMENT_KEYS = RECORD_KEYS | {"nonce", "project", "doctor", "host", "refs", "failing_tests", "failing_total"}
ANSWER_MAX = 16 * REQUEST_MAX     # an answer holds a document of at most 1 MiB as a JSON string
TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
AHEAD_SECONDS = 600              # how far the clock of the other host may be ahead


class Bad(Exception):
    """What was asked is refused: `cause` is a word of suite-serve-refused (lib/refusals.json), the text says what is wrong."""

    def __init__(self, cause, text):
        super().__init__(text)
        self.cause = cause


def shown(value, limit=80):
    """A value of a request in a message: printable ASCII of bounded length, so that nothing a caller sends reaches a terminal as it is."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=True, default=str)
    text = json.dumps(text, ensure_ascii=True)
    return text if len(text) <= limit else text[:limit] + '..."'


# ---- the request ----------------------------------------------------------------------------------------------------------------

def read_exactly(fd, count):
    """At most `count` bytes of the descriptor, fewer only at its end; never a byte more, since a bundle may follow."""
    parts = []
    while count:
        chunk = os.read(fd, min(count, 1 << 20))
        if not chunk:
            break
        parts.append(chunk)
        count -= len(chunk)
    return b"".join(parts)


def no_twice(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a member stands twice")
    return out


def no_float(text):
    raise ValueError("a number is not a whole number")


def parse_json(text):
    return json.loads(text, object_pairs_hook=no_twice, parse_float=no_float, parse_constant=no_float)


def read_request(fd):
    """The request: the line `qargi-suite 1 LEN` and LEN bytes of JSON."""
    head = b""
    while not head.endswith(b"\n") and len(head) < 32:
        byte = read_exactly(fd, 1)
        if not byte:
            break
        head += byte
    m = HEADER_RE.fullmatch(head)
    if not m or int(m.group(1)) > REQUEST_MAX:
        raise Bad("request-invalid", "the request does not start with the line `qargi-suite 1 LEN` with LEN from 1 to %d" % REQUEST_MAX)
    size = int(m.group(1))
    body = read_exactly(fd, size)
    if len(body) != size:
        raise Bad("request-invalid", "the request is cut off: %d of its %d bytes came" % (len(body), size))
    try:
        doc = parse_json(body.decode("utf-8"))
    except (ValueError, RecursionError) as e:
        raise Bad("request-invalid", "the request is not usable JSON: %s" % e)
    return checked(doc)


def need(ok, what, value):
    if not ok:
        raise Bad("request-invalid", "%s of the request is not valid: %s" % (what, shown(value)))


def whole(value, low, high):
    return type(value) is int and low <= value <= high


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def ref_ok(name):
    """One of the two remote-tracking refs, or a tag whose name git takes. The name is an argument here and later; no shell reads it."""
    if name in TRACKING:
        return True
    return name.startswith("refs/tags/") and "\0" not in name and subprocess.run(["git", "check-ref-format", name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                                                stderr=subprocess.DEVNULL).returncode == 0


def text_ok(value, limit):
    if not isinstance(value, str) or not 0 < len(value) <= limit or "\0" in value:
        return False
    try:
        value.encode("utf-8")        # a lone surrogate is no text and could not be handed to a program
    except UnicodeError:
        return False
    return True


def checked(doc):
    """The request with every member checked; a member that is missing or not known is refused, so that nothing asked for is passed over."""
    if not isinstance(doc, dict) or doc.get("op") not in ("ask", "run"):
        raise Bad("request-invalid", "the request is not an object whose op is ask or run")
    want = ASK_KEYS if doc["op"] == "ask" else RUN_KEYS
    if set(doc) != want:
        raise Bad("request-invalid", "the members of the request are not those of %s: missing %s, not known %s" % (
            doc["op"], ", ".join(sorted(want - set(doc))) or "none", ", ".join(shown(k, 40) for k in sorted(set(doc) - want)[:5]) or "none"))
    need(matches(PROJECT_RE, doc["project"]), "the project", doc["project"])
    need(matches(OID_RE, doc["commit"]), "the commit", doc["commit"])
    if doc["op"] == "ask":
        c = doc["candidates"]
        need(isinstance(c, list) and len(c) <= CANDIDATES_MAX and all(matches(OID_RE, x) for x in c), "candidates", c)
        return doc
    need(matches(NAME_RE, doc["name"]) and len(doc["name"]) <= 40, "the feature name", doc["name"])
    need(matches(OID_RE, doc["tree"]), "the tree", doc["tree"])
    need(text_ok(doc["command"], 65536), "the command", doc["command"])
    need(doc["environment_id"] is None or matches(ENV_ID_RE, doc["environment_id"]), "environment_id", doc["environment_id"])
    need(doc["queue_wait"] is None or whole(doc["queue_wait"], 0, 999999999), "queue_wait", doc["queue_wait"])
    need(type(doc["again"]) is bool, "again", doc["again"])
    need(matches(NONCE_RE, doc["nonce"]), "the nonce", doc["nonce"])
    q = doc["qargi"]
    need(isinstance(q, dict) and set(q) == {"version", "code"} and matches(VERSION_RE, q["version"]) and matches(SHA256_RE, q["code"]), "qargi", q)
    d = doc["doctor"]
    need(isinstance(d, dict) and set(d) == {"command", "exit", "lines"} and text_ok(d["command"], 65536) and whole(d["exit"], 0, 255) and isinstance(d["lines"], list)
         and all(isinstance(x, str) and "\n" not in x for x in d["lines"]), "doctor", d)
    b = doc["bundle"]
    need(b is None or isinstance(b, dict) and set(b) == {"bytes", "sha256"} and whole(b["bytes"], 1, 2 ** 40) and matches(SHA256_RE, b["sha256"]), "bundle", b)
    r = doc["refs"]
    need(isinstance(r, dict) and all(x in r for x in TRACKING), "refs (it names %s, each with an id or null)" % " and ".join(TRACKING), sorted(r)[:3] if isinstance(r, dict) else r)
    for name, oid in r.items():
        need(oid is None or matches(OID_RE, oid), "the value of a ref", oid)
        need(text_ok(name, 1024) and ref_ok(name), "the name of a ref", name)
    return doc


def read_bundle(fd, out, size, digest):
    """`size` bytes of the descriptor into the file `out`, which must have the digest."""
    h, left = hashlib.sha256(), size
    with os.fdopen(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
        while left:
            chunk = os.read(fd, min(left, 1 << 20))
            if not chunk:
                raise Bad("bundle-incomplete", "the bundle is cut off: %d of its %d bytes came" % (size - left, size))
            h.update(chunk)
            f.write(chunk)
            left -= len(chunk)
    if h.hexdigest() != digest:
        raise Bad("bundle-digest", "the bundle does not have the sha256 that the request names: %s, not %s" % (h.hexdigest(), digest))


# ---- this qargi and its key -----------------------------------------------------------------------------------------------------

def code_digest(tool=TOOL):
    """{"version", "code"}. `code` is the sha256 over one line `SHA256  PATH` for each file below bin/ and lib/ and for VERSION, in the order of the paths, without
    __pycache__ and *.pyc: two hosts with the same digest run the same code, which the version alone does not say of an install that is not released."""
    files = []
    for top in ("bin", "lib"):
        for base, dirs, names in os.walk(os.path.join(tool, top)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            files += [os.path.join(base, n) for n in names if not n.endswith(".pyc")]
    files.append(os.path.join(tool, "VERSION"))
    h = hashlib.sha256()
    for rel, path in sorted((os.fsencode(os.path.relpath(p, tool)), p) for p in files):
        with open(path, "rb") as f:
            h.update(hashlib.sha256(f.read()).hexdigest().encode() + b"  " + rel + b"\n")
    with open(os.path.join(tool, "VERSION"), encoding="utf-8") as f:
        return {"version": f.read().strip(), "code": h.hexdigest()}


def public_key(keyfile):
    """(principal, "ssh-ed25519 KEY") as the .pub file beside the key says, or (None, None)."""
    try:
        parts = S._read_regular(keyfile + ".pub", 4096).decode("ascii", "replace").split()
    except (S.SignError, OSError):
        return None, None
    if len(parts) < 3 or parts[0] != "ssh-ed25519" or not S.B64_RE.fullmatch(parts[1]) or not S.principal_ok(parts[2]):
        return None, None
    return parts[2], "%s %s" % (parts[0], parts[1])


def key_check(keyfile):
    """Signs a constant text and verifies it with the public half, before a run of an hour or more ends with a result that nobody can take."""
    principal, key = public_key(keyfile)
    if principal is None:
        raise Bad("key", "%s.pub is missing or holds no ssh-ed25519 key with a name: qargi marshal key init makes one" % keyfile)
    try:
        arm = S.sign(KEY_CHECK, keyfile, NS)
    except (S.SignError, OSError) as e:
        raise Bad("key", "the signing key of this host does not sign: %s" % e)
    with tempfile.TemporaryDirectory(prefix="suite-remote.") as d:
        signers = os.path.join(d, "signers")
        with open(signers, "w", encoding="ascii") as f:
            f.write('%s namespaces="%s" %s\n' % (principal, NS, key))
        ok, why = S.verify(KEY_CHECK, arm.encode("ascii"), signers, principal, NS)
    if not ok:
        raise Bad("key", "%s.pub is not the public half of the signing key of this host (%s)" % (keyfile, why))
    return {"ok": True, "principal": principal, "key": key}


# ---- the state of a run ---------------------------------------------------------------------------------------------------------

def start_token(pid):
    """The start time of the process (field 22 of /proc/PID/stat), as proc_token of lib/gitflow.sh reads it; None when it cannot be read."""
    try:
        with open("/proc/%d/stat" % pid, encoding="ascii", errors="replace") as f:
            return f.read().rpartition(") ")[2].split()[19]
    except (OSError, IndexError):
        return None


def live(d):
    """The process that holds the lock of the directory (pid_lock of lib/gitflow.sh): its pid, 0 when the lock is being taken, None when nobody holds it."""
    lock = os.path.join(d, "lock")
    try:
        with open(os.path.join(lock, "pid"), encoding="ascii", errors="replace") as f:
            words = f.read().split()
    except OSError:
        words = []
    if words and words[0].isdigit():
        pid = int(words[0])
        try:
            os.kill(pid, 0)
        except (OSError, OverflowError):
            return None
        token = start_token(pid)
        return None if token and len(words) > 1 and token != words[1] else pid
    try:
        return 0 if time.time() - os.stat(lock).st_mtime < 10 else None
    except OSError:
        return None


def read_text(path, limit=2 * REQUEST_MAX):
    try:
        return S._read_regular(path, limit).decode("utf-8")
    except (S.SignError, OSError, UnicodeError):
        return None


def queue_place(state, pid):
    """(word, place) of the process in the queue of the whole-suite runs: running, with the length that is expected, or queued, with its place when it has one."""
    import suite_queue as Q
    doc = Q.status_data(state)
    holder = doc["holder"]
    name = lambda r: " ".join(x for x in (r["project"], r["verb"], r["name"]) if x)   # noqa: E731
    if holder and holder["pid"] == pid:
        return "running", {"place": 0, "behind": None, "seconds": holder["age_seconds"], "expected_seconds": holder["expected_seconds"],
                           "expected_approximate": holder["expected_approximate"]}
    before = holder
    for w in doc["waiting"]:
        if w["pid"] == pid:
            return "queued", {"place": w["position"], "behind": name(before) if before else None, "seconds": w["waiting_seconds"], "expected_seconds": w["expected_seconds"],
                              "expected_approximate": w["expected_approximate"]}
        before = w
    return "queued", None


def run_state(state, project, commit):
    """What there is of a run of the commit: {"state": none | queued | running | done | gone, ...}. A run that is alive comes first; then a stored document; then a run
    that ended without one. Nothing is concluded from a log."""
    d = os.path.join(state, "suite-remote", project, commit)
    pid = live(d)
    if pid is not None:
        word, place = queue_place(state, pid) if pid else ("queued", None)
        return {"state": word, "queue": place}
    document = read_text(os.path.join(d, "document"))
    if document is not None:
        return {"state": "done", "document": document, "signature": read_text(os.path.join(d, "signature"))}
    if not os.path.lexists(os.path.join(d, "request.json")):
        return {"state": "none"}
    try:
        reason = json.loads(read_text(os.path.join(d, "reason.json")) or "null")
    except ValueError:
        reason = None
    return {"state": "gone", "reason": reason if isinstance(reason, dict) else None}


# ---- git ------------------------------------------------------------------------------------------------------------------------

LOCATORS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_SHALLOW_FILE",
            "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE")
QUIET = ("-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0", "-c", "maintenance.auto=false")   # no hook runs and no collection starts while the clone is built


def git(repo, *args, data=None):
    """git in the repository -> the finished process. Its words are arguments and never a command line; replace objects are off, so an id means the object itself."""
    env = {k: v for k, v in os.environ.items() if k not in LOCATORS}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    where = ["-C", repo] if repo else []
    feed = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
    return subprocess.run(["git", *QUIET, *where, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, **feed)


def said(done):
    lines = [x.strip() for x in done.stderr.decode("utf-8", "replace").splitlines() if x.strip()]
    return shown("; ".join(lines[:3]) or "git exited with %d" % done.returncode, 400)


def types_of(repo, oids):
    """{id: type} of the ids the repository has."""
    oids = list(dict.fromkeys(oids))
    if not oids:
        return {}
    done = git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype)", data=("\n".join(oids) + "\n").encode())
    out = {}
    for line in done.stdout.decode("ascii", "replace").splitlines():
        words = line.split()
        if len(words) == 2 and words[1] in ("commit", "tag", "tree", "blob"):
            out[words[0]] = words[1]
    return out


def held(repo, oids):
    """The commits of `oids` that a ref of the repository reaches, in the order asked: a commit no ref reaches may lack its history and may be collected."""
    types = types_of(repo, oids)
    have = [o for o in types if types[o] == "commit"]
    if not have:
        return []
    done = git(repo, "rev-list", "--stdin", "--not", "--all", data=("\n".join(have) + "\n").encode())
    if done.returncode:
        return []
    loose = set(done.stdout.decode("ascii", "replace").split())
    return [o for o in have if o not in loose]


def build_clone(repo, d, req):
    """DIR/clone: the objects of the repository and of the bundle, and of the refs only those the request names, at the values it names. The repository itself is read and
    never written."""
    bundle, clone = os.path.join(d, "bundle"), os.path.join(d, "clone")
    if req["bundle"] is not None:
        done = git(repo, "bundle", "verify", "-q", bundle)
        if done.returncode:
            raise Bad("bundle-invalid", "git does not accept the bundle here: %s" % said(done))
    # without --local: git links the objects either way, but with the option it stops where it cannot link (the state and the repository on two file systems) instead of copying
    done = git(None, "clone", "-q", "--no-checkout", "--template=", "--origin", "origin", "--", repo, clone)
    if done.returncode:
        raise Bad("clone", "the clone of the run could not be made: %s" % said(done))

    def step(cause, what, *args, data=None):
        done = git(clone, *args, data=data)
        if done.returncode:
            raise Bad(cause, "%s: %s" % (what, said(done)))
        return done.stdout

    def drop(*where):
        names = [n for n in step("clone", "the refs of the clone could not be read", "for-each-ref", "--format=%(refname)", *where).split(b"\n") if n]
        step("clone", "the refs of the clone could not be removed", "update-ref", "--no-deref", "--stdin", "-z", data=b"".join(b"delete %s\0\0" % n for n in names))

    step("clone", "the remote of the clone could not be removed", "remote", "remove", "origin")
    drop()
    if req["bundle"] is not None:
        step("bundle-invalid", "the bundle could not be read", "-c", "fetch.fsckObjects=true", "-c", "transfer.fsckObjects=true", "fetch", "-q", "--no-tags", "--no-write-fetch-head",
             "--no-recurse-submodules", bundle, "+refs/*:refs/qargi-in/*")
    named = {name: oid for name, oid in req["refs"].items() if oid is not None}
    types = types_of(clone, list(named.values()) + [req["commit"]])
    for name, oid in sorted(named.items()):
        if oid not in types or name in TRACKING and types[oid] != "commit":
            raise Bad("object-missing", "the object %s of %s is not here (neither in the repository nor in the bundle), or is of another type" % (oid, shown(name)))
    if types.get(req["commit"]) != "commit":
        raise Bad("object-missing", "the commit %s is not here (neither in the repository nor in the bundle)" % req["commit"])
    tree = step("object-missing", "the tree of %s cannot be read" % req["commit"], "rev-parse", "--verify", "-q", req["commit"] + "^{tree}").decode("ascii", "replace").strip()
    if tree != req["tree"]:
        raise Bad("tree-differs", "the tree of %s is %s here, and the request names %s" % (req["commit"], tree, req["tree"]))
    step("refs", "the refs that the request names could not be set", "update-ref", "--no-deref", "--stdin", "-z",
         data=b"".join(b"create %s\0%s\0" % (n.encode("utf-8"), o.encode()) for n, o in sorted(named.items())))
    step("refs", "HEAD of the clone could not be set", "update-ref", "--no-deref", "HEAD", req["commit"])
    drop("refs/qargi-in/")
    return {"ok": True, "clone": clone}


# ---- the doctor -----------------------------------------------------------------------------------------------------------------

def doctor(checkout, answers):
    """The project's own doctor command (env.effective) run in the checkout: the command, its exit status and the lines it prints, both streams in the order written.
    The caller starts it as the suite is started: without the project's cloud binding (run_clean of lib/lib.sh) and without git's replace objects."""
    import env as E
    command = (E.effective(checkout, answers)["commands"].get("doctor_command") or {}).get("command")
    if not command:
        return {"command": None, "exit": None, "lines": []}
    with tempfile.TemporaryFile() as out:      # a file and no pipe: something the command leaves running does not keep the reader waiting
        p = subprocess.Popen(["bash", "-c", command], cwd=checkout, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(DOCTOR_SECONDS)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            rc = 124
        out.seek(0)
        text = out.read(REQUEST_MAX).decode("utf-8", "backslashreplace")
    return {"command": command, "exit": rc if rc >= 0 else 128 - rc, "lines": text.split("\n")[:-1] if text.endswith("\n") else text.split("\n") if text else []}


def doctor_differs(asked, found):
    """The first difference between two doctor results, the command first, then the lines, then the exit status."""
    def no(what, a, b):
        say = lambda v: "nothing" if v is None else shown(v, 200)   # noqa: E731
        return {"equal": False, "what": what, "asked": a, "found": b, "text": "doctor (%s): the asking host has %s, this host has %s" % (what, say(a), say(b))}
    if found["command"] is None:
        return no("missing", asked["command"], None)
    if asked["command"] != found["command"]:
        return no("command", asked["command"], found["command"])
    if asked["lines"] != found["lines"]:
        a, b = asked["lines"], found["lines"]
        i = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
        return no("lines", a[i] if i < len(a) else None, b[i] if i < len(b) else None)
    if asked["exit"] != found["exit"]:
        return no("exit", asked["exit"], found["exit"])
    return {"equal": True}


# ---- the end of a run -----------------------------------------------------------------------------------------------------------

def put(path, data):
    """The file at once or not at all."""
    fd, tmp = tempfile.mkstemp(prefix=".new.", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.rename(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def reason_of(errors):
    """(code, text) from what a verb wrote on standard error: the code of the last refusal (its contract line, or the word before the first colon of a message) and its last lines."""
    code, lines = None, []
    for line in errors.splitlines():
        if line.startswith("qargi-refusal/"):
            try:
                code = json.loads(line.partition(" ")[2]).get("code") or code
            except (ValueError, AttributeError):
                pass
            continue
        m = re.match(r"qargi: (%s): " % CODE_RE.pattern, line)
        code = m.group(1) if m else code
        if line.strip():
            lines.append(line)
    return code, "\n".join(lines[-10:])[-4000:]


def write_reason(d, code, text, difference=None):
    if code is None:
        code, text = reason_of(read_text(os.path.join(d, "errors"), 64 * REQUEST_MAX) or "")
    reason = {"code": code, "text": text}
    if difference is not None:       # both values as they are: the text says `this host`, which is another one for the reader on the asking side
        reason.update({k: difference[k] for k in ("text", "what", "asked", "found")})
    put(os.path.join(d, "reason.json"), (json.dumps(reason, sort_keys=True) + "\n").encode())
    return {"ok": True, "code": code}


def failing(log):
    """What the log names as failed, as suite_failing_names of lib/gitflow.sh reads it."""
    names = {}
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            for line in f:
                if re.match(r"FAIL( |:)|--- FAIL: ", line):
                    names[line.rstrip("\n")] = None
    except OSError:
        pass
    return [n[:NAME_CUT] for n in names][:NAMES_MAX], len(names)


def canonical(doc):
    return json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def write_document(d, record, doctor_found, keyfile, log):
    """The document of the run and its signature. The signature is there before the document, so a document never stands without one that was to come."""
    req = parse_json(read_text(os.path.join(d, "request.json")))
    if not set(record) <= RECORD_KEYS or record["sha"] != req["commit"] or record.get("tree") != req["tree"]:
        raise Bad("record", "the record of the run is not one of the commit and tree asked")
    principal, _ = public_key(keyfile)
    names, total = failing(log) if record["result"] != "pass" and log else ([], 0)
    doc = dict(record, nonce=req["nonce"], project=req["project"], doctor=doctor_found, host={"principal": principal, "qargi": code_digest()}, refs=req["refs"], failing_tests=names, failing_total=total)
    text = (canonical(doc) + "\n").encode("ascii")
    if len(text) > S.max_payload(NS):
        raise Bad("document-size", "the document of the run has %d bytes and at most %d can be signed: the skip report or the lines of the doctor are too long" % (len(text), S.max_payload(NS)))
    if doc["host"]["qargi"] != req["qargi"]:
        raise Bad("qargi-differs", "the qargi of this host was changed while the run was going on: its result counts nowhere")
    try:
        signature = S.sign(text, keyfile, NS)
    except (S.SignError, OSError) as e:
        raise Bad("key", "the result could not be signed: %s" % e)
    put(os.path.join(d, "signature"), signature.encode("ascii"))
    put(os.path.join(d, "document"), text)
    return {"ok": True}


# ---- what the asking host decides from ------------------------------------------------------------------------------------------

def check_record(record, signers):
    """Whether a record that came from another host still says what the signed text says, member for member, and the signature verifies under the signers file as it is now."""
    def no(why):
        return {"ok": False, "why": why}
    remote = record.get("remote") if isinstance(record, dict) else None
    if not isinstance(remote, dict) or not all(isinstance(remote.get(k), str) for k in ("principal", "document", "signature")):
        return no("the record holds no signed document")
    try:
        doc = json.loads(remote["document"], object_pairs_hook=no_twice)
        same = isinstance(doc, dict) and canonical(doc) == canonical({k: v for k, v in record.items() if k != "remote"})
    except (ValueError, RecursionError) as e:
        return no("the document is not usable JSON: %s" % e)
    if not same:
        return no("the record does not say what the signed document says")
    if not isinstance(doc.get("host"), dict) or doc["host"].get("principal") != remote["principal"]:
        return no("the document names another signer than the record")
    ok, why = S.verify(remote["document"].encode("utf-8", "replace"), remote["signature"].encode("utf-8", "replace"), signers, remote["principal"], NS)
    return {"ok": True, "principal": remote["principal"]} if ok else no("the signature does not verify: %s" % why)


def compare_skips(report, reference):
    """Whether a pass with this skip report counts on a host whose own last pass has the reference. Lines are compared with their repeats. `what` is the first of: missing (no
    report), empty (the reference has lines), short (more than half of the lines of the reference are not in it), extra (a line that the reference does not have)."""
    ref = collections.Counter(reference)
    got = collections.Counter(report or [])
    extra, lacking = list((got - ref).elements()), list((ref - got).elements())
    what = None
    if report is None:
        what = "missing"
    elif reference and not report:
        what = "empty"
    elif 2 * len(lacking) > len(reference):
        what = "short"
    elif extra:
        what = "extra"
    return {"ok": what is None, "what": what, "there": len(report or []), "here": len(reference), "extra": extra, "lacking": lacking}


def some_lines(lines):
    return "; ".join(plain(x, 160) for x in lines[:LINES_SHOWN]) + ("; and %d more" % (len(lines) - LINES_SHOWN) if len(lines) > LINES_SHOWN else "")


def read_reference(path):
    """The skip reference in the file PATH, None when there is none. Raises Bad for one that cannot be read, a link that leads nowhere too."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            ref = json.load(f)
        if not matches(OID_RE, ref["sha"]) or not isinstance(ref["skips"], list) or not all(isinstance(x, str) for x in ref["skips"]):
            raise ValueError()
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise Bad("reference", "the list of the lines that develop did not run cannot be read (%s)" % path)
    return ref


def other_references(path):
    """The skip references of the project beside PATH (lib/gitflow.sh skips_reference names them)."""
    stem = re.sub(r"\.skips-[0-9a-f]+\.json\Z", "", os.path.basename(path))
    return glob.glob(os.path.join(glob.escape(os.path.dirname(path)), glob.escape(stem) + ".skips-*.json"))


def local_skips(record, path):
    """The same rule for a pass of this host, held to its skip reference in the file PATH: {ok, what, sha (of the reference), text}. Without a reference a pass that left lines
    out does not count (first); a suite that never reported any (silent) is not held to anything, or no project without skip reports could finish.
    Whether it ever did is asked of the lists of every identity of the project: another test command or environment has no list of its own yet."""
    report, ref = record.get("skips"), read_reference(path)
    if ref is None:
        if report is None and other_references(path):
            what, text = "missing", "the run left no complete skip report, and the suite of this project left one under another test command or environment, so what it did not run is not known"
        elif report is None:
            what, text = "silent", "the suite does not report lines that it did not run"
        elif report:
            what, text = "first", "%d line(s) were not run, and no list of develop says that they are not run here: %s" % (len(report), some_lines(report))
        else:
            what, text = None, "every line of the suite ran"
        return {"ok": what in (None, "silent"), "what": what, "sha": None, "text": text}
    s, at = compare_skips(report, ref["skips"]), ref["sha"][:7]
    if s["ok"]:
        text = "%d line(s) were not run, each also not run at develop %s" % (s["there"], at)
    elif s["what"] == "missing":
        text = "the run left no complete skip report, so what it did not run is not known"
    elif s["what"] == "extra":
        text = "%d line(s) were not run that ran at develop %s: %s" % (len(s["extra"]), at, some_lines(s["extra"]))
    else:
        text = "%d of the %d line(s) not run at develop %s are missing from the report of this run: one that lost its lines cannot show what was skipped" % (len(s["lacking"]), s["here"], at)
    return {"ok": s["ok"], "what": s["what"], "sha": ref["sha"], "text": text}


# ---- the asking side: what is sent ----------------------------------------------------------------------------------------------

def lines_of(done):
    return done.stdout.decode("utf-8", "surrogateescape").split("\n")[:-1]


def offer(repo, commit):
    """The refs that a verify here resolves by name, at their values now (the tags and the two remote-tracking refs, null for one that is not here), and the commits the other
    host is asked about, so that the bundle leaves out what it has: the commit, the long-lived branches, the newest ancestors of develop on its own line, and the tags."""
    refs, tagged = dict.fromkeys(TRACKING), []
    done = git(repo, "for-each-ref", "--sort=-creatordate", "--format=%(objectname) %(objecttype) %(*objecttype) %(*objectname) %(refname)", "refs/tags/", *TRACKING)
    if done.returncode:
        raise Bad("refs", "the refs of %s could not be read: %s" % (repo, said(done)))
    for line in lines_of(done):
        oid, kind, inner, peeled, name = line.split(" ", 4)
        if not text_ok(name, 1024):
            raise Bad("refs", "the name of the ref %s is not UTF-8 text, or is too long: it cannot be named to another host" % plain(name))
        refs[name] = oid
        tagged += [oid] if kind == "commit" else [peeled] if inner == "commit" else []
    tree = git(repo, "rev-parse", "--verify", "-q", commit + "^{tree}").stdout.decode("ascii", "replace").strip()
    if not OID_RE.fullmatch(tree):
        raise Bad("refs", "the tree of %s could not be read" % commit)
    tips = [line for b in ("develop", "master") for line in lines_of(git(repo, "rev-parse", "--verify", "-q", "refs/heads/%s^{commit}" % b))]
    line = lines_of(git(repo, "rev-list", "--first-parent", "-n", str(CANDIDATES_MAX // 2), refs[TRACKING[0]] or (tips + [commit])[0]))
    first = [commit] + [refs[t] for t in TRACKING if refs[t]] + tips
    return {"commit": commit, "tree": tree, "refs": refs, "candidates": list(dict.fromkeys(first + line + tagged))[:CANDIDATES_MAX]}


def pack(repo, name, out, given):
    """The bundle of the feature branch and of the refs that are named, less the commits that the other host has; none when it has every object. The branch must still be at the
    commit: what is sent holds it under that name."""
    branch, commit = "refs/heads/feature/" + name, given["commit"]
    if git(repo, "rev-parse", "--verify", "-q", branch).stdout.decode("ascii", "replace").strip() != commit:
        raise Bad("moved", "feature/%s moved while the request was made: run the same command again" % name)
    want = "".join(w + "\n" for w in [branch] + sorted(n for n, oid in given["refs"].items() if oid) + ["^" + o for o in given["held"]]).encode()
    count = git(repo, "rev-list", "--count", "--stdin", data=want)
    if count.returncode:
        raise Bad("bundle", "the commits to send could not be counted: %s" % said(count))
    commits = int(count.stdout)
    # without a commit there may still be a tag object, or a tag of something that is no commit
    if not commits and not git(repo, "rev-list", "--objects", "--stdin", data=want).stdout:
        return {"ok": True, "bundle": None, "commits": 0}
    done = git(repo, "bundle", "create", "-q", out, "--stdin", data=want)
    if done.returncode:
        raise Bad("bundle", "the bundle could not be made: %s" % said(done))
    h, size = hashlib.sha256(), 0
    with open(out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return {"ok": True, "bundle": {"bytes": size, "sha256": h.hexdigest()}, "commits": commits}


def compose(out, req):
    body = json.dumps(checked(req), sort_keys=True).encode("ascii")
    if len(body) > REQUEST_MAX:
        raise Bad("request-size", "the request has %d bytes and at most %d can be sent: %d refs and %d lines of the doctor are named in it" % (
            len(body), REQUEST_MAX, len(req.get("refs", ())), len(req.get("doctor", {}).get("lines", ()))))
    put(out, b"qargi-suite %d %d\n" % (PROTOCOL, len(body)) + body)
    return {"ok": True}


# ---- the asking side: what came back --------------------------------------------------------------------------------------------

def plain(text, limit=300):
    """A text of the other host on one line of this terminal: what is not printable is a question mark (a tab stays: it parts the fields of a skip line)."""
    text = "".join(c if c.isprintable() or c == "\t" else "?" for c in str(text))
    return text if len(text) <= limit else text[:limit] + "..."


def plain_lines(text):
    """The last ten lines of it."""
    return "\n".join([plain(x, 1000) for x in str(text).split("\n") if x.strip()][-10:])


def qargi_ok(q):
    return isinstance(q, dict) and set(q) == {"version", "code"} and matches(VERSION_RE, q["version"]) and matches(SHA256_RE, q["code"])


def read_answer(path):
    """The answer in the file with every member checked, reduced to what the asking side reads. Anything else is Bad("no-answer")."""
    def fail(what):
        raise Bad("no-answer", "the answer is not one of qargi suite serve (%s)" % what)
    text = read_text(path, ANSWER_MAX)
    try:
        a = parse_json(text) if text else None
    except (ValueError, RecursionError):
        a = None
    if not isinstance(a, dict) or type(a.get("qargi-suite")) is not int:
        fail("no JSON object of it")
    if a["qargi-suite"] != PROTOCOL:
        fail("version %s, not %d" % (plain(a["qargi-suite"], 20), PROTOCOL))
    word = a.get("answer")
    if word in ("started", "running", "done"):
        return {"answer": word}
    if word == "refused":
        if not isinstance(a.get("code"), str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", a["code"]):
            fail("a refusal without a code")
        return {"answer": word, "code": a["code"], "text": plain_lines(a.get("text", ""))}
    if word != "ask":
        fail("no answer it knows")
    principal, key = a.get("principal"), a.get("key")
    if (principal, key) != (None, None) and not (S.principal_ok(principal) and isinstance(key, str) and re.fullmatch(r"ssh-ed25519 " + S.B64_RE.pattern, key)):
        fail("its key")
    p = a.get("project")
    if not qargi_ok(a.get("qargi")) or not isinstance(p, dict) or type(p.get("stored")) is not bool:
        fail("its qargi or its project")
    if p["stored"] and "problem" not in p and not (isinstance(p.get("command"), str) and (p.get("environment_id") is None or matches(ENV_ID_RE, p["environment_id"]))):
        fail("the identity of its project")
    if not isinstance(a.get("held"), list) or not all(matches(OID_RE, x) for x in a["held"]) or a.get("state") not in ("none", "queued", "running", "done", "gone"):
        fail("its state")
    out = {"answer": word, "principal": principal, "key": key, "qargi": a["qargi"], "held": a["held"], "state": a["state"], "queue": None, "reason": None, "document": None,
           "signature": None, "at": None, "nonce": None, "project": {"stored": p["stored"], "problem": plain_lines(p["problem"]) if "problem" in p else None, "command": p.get("command"),
                                                      "environment_id": p.get("environment_id")}}
    q, r = a.get("queue"), a.get("reason")
    if a["state"] in ("queued", "running") and isinstance(q, dict):
        out["queue"] = {k: q[k] if whole(q.get(k), 0, 10 ** 9) else None for k in ("place", "seconds", "expected_seconds")}
        out["queue"].update(behind=plain(q["behind"]) if isinstance(q.get("behind"), str) else None, approximate=q.get("expected_approximate") is True)
    if a["state"] == "gone" and isinstance(r, dict):
        out["reason"] = {"code": plain(r["code"], 60) if isinstance(r.get("code"), str) else None, "text": plain_lines(r.get("text", ""))}
        if "what" in r:
            out["reason"].update(what=plain(r["what"], 20), here=value(r.get("asked")), there=value(r.get("found")))
    if a["state"] == "done":
        if not isinstance(a.get("document"), str):
            fail("a result without its document")
        out.update(document=a["document"], signature=a["signature"] if isinstance(a.get("signature"), str) else "", **told(a["document"]))
    return out


def value(v):
    """A value of a comparison as it is shown: nothing for none."""
    return "nothing" if v is None else shown(plain(v), 200)


def told(document):
    """When a document says its run ended, and the nonce of the request it was started with, each None when it says none: what the newest run is decided from, before the
    document is judged."""
    try:
        doc = parse_json(document)
        at, nonce = doc.get("at"), doc.get("nonce")
    except (ValueError, RecursionError, AttributeError):
        at = nonce = None
    return {"at": at if stamp(at) is not None else None, "nonce": nonce if matches(NONCE_RE, nonce) else None}


def stamp(at):
    """The seconds since the epoch of a UTC time as a record writes it, None for any other text."""
    try:
        return calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%SZ")) if matches(TIME_RE, at) else None
    except ValueError:
        return None


def no(code, what, here=None, there=None, **more):
    return dict({"ok": False, "code": code, "what": what, "here": here, "there": there}, **more)


def differs_no(what, here, there):
    return no("differs", what, value(here), value(there))


def qargi_text(q):
    return "%s (code %s)" % (q["version"], q["code"][:12])


def meet(a, command, environment_id, signers):
    """The other host before anything is sent to it: its key must be one that the owner accepted for the whole-suite runs of the project, and its project and qargi the same."""
    who, key = a["principal"], a["key"]
    if who is None:
        return no("host-unknown", "no-key")
    listed = [k for p, _, k in S.signers_list(signers, NS) if p == who]
    if not listed:
        return no("host-unknown", "unknown", key=key)
    if key.split(" ")[1] not in listed:
        return no("host-unknown", "key-differs", key=key)
    mine, p = code_digest(), a["project"]
    if a["qargi"] != mine:
        return differs_no("qargi", qargi_text(mine), qargi_text(a["qargi"]))
    if not p["stored"]:
        return differs_no("project", "stored", "not stored")
    if p["problem"] is not None:
        return no("differs", "project", '"stored"', p["problem"])
    if p["command"] != command:
        return differs_no("command", command, p["command"])
    if p["environment_id"] != environment_id:
        return differs_no("environment", environment_id or "off", p["environment_id"] or "off")
    return {"ok": True}


def malformed(doc):
    """The first member of a document that this host shows and that does not have the form a run gives it, or None. A fail is taken without a signature, so its texts are those of
    anyone who answered: the names of the gates have no control character, and every other text is one of known words or of a narrow pattern."""
    if not isinstance(doc.get("mode"), str) or not re.fullmatch(r"[a-z0-9/, -]{0,200}", doc["mode"]):
        return "mode"
    if doc.get("run") not in ("command", "gates"):
        return "run"
    gates, env = doc.get("gates", []), doc.get("environment", {})
    if not isinstance(gates, list) or not all(
            isinstance(g, dict) and set(g) <= {"name", "tier", "result", "seconds"} and isinstance(g.get("name"), str) and g["name"] and not G.has_control(g["name"])
            and g.get("tier") in G.TIERS and g.get("result") in ("pass", "fail", "not run") and ("seconds" not in g or whole(g["seconds"], 0, 10 ** 9)) for g in gates):
        return "gates"
    parts, codes = (env.get("parts", {}), env.get("codes", [])) if isinstance(env, dict) else (None, None)
    if not isinstance(parts, dict) or not all(re.fullmatch(r"[a-z]{1,20}", k) and v in ("applied", "waived-failed", "off") for k, v in parts.items()) \
            or not isinstance(codes, list) or not all(matches(CODE_RE, c) and len(c) <= 80 for c in codes):
        return "environment"
    return None


def judge(a, want, reference, signers):
    """The document of an answer: is it a result of the commit under the identity asked for, and does a pass count here? A fail needs no signature: it refuses nothing."""
    try:
        doc = parse_json(a["document"])
    except (ValueError, RecursionError):
        doc = None
    if not isinstance(doc, dict) or not set(doc) <= DOCUMENT_KEYS or doc.get("result") not in ("pass", "fail") or not whole(doc.get("seconds"), 0, 10 ** 9) \
            or not matches(NONCE_RE, doc.get("nonce")):
        return no("invalid", "document")
    bad = malformed(doc)
    if bad:
        return no("invalid", "document", why="its member %s does not have the form that a run gives it" % bad)
    env = doc.get("environment", {})
    for what, here, there in (("project", want["project"], doc.get("project")), ("commit", want["commit"], doc.get("sha")), ("tree", want["tree"], doc.get("tree")),
                              ("command", want["command"], doc.get("command")), ("environment", want["environment_id"], env.get("id"))):
        if here != there:
            return no("invalid", what, value(here), value(there))
    at = stamp(doc.get("at"))
    if at is None or at > time.time() + AHEAD_SECONDS:
        return no("invalid", "time", value(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), value(doc.get("at")))
    failing = [x for x in doc.get("failing_tests") or [] if isinstance(x, str)] if isinstance(doc.get("failing_tests"), list) else []
    total = doc.get("failing_total")
    record = dict(doc, remote={"principal": a["principal"], "document": a["document"], "signature": a["signature"],
                               "reference": {"sha": reference["sha"], "at": reference["at"], "lines": len(reference["skips"])}})
    out = {"ok": True, "result": doc["result"], "record": record, "seconds": doc["seconds"], "at": doc["at"],
           "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at - doc["seconds"])), "failing": [plain(x) for x in failing[:NAMES_MAX]],
           "failing_total": max(total, len(failing)) if whole(total, 0, 10 ** 9) else len(failing)}
    if doc["result"] == "fail":
        return out
    signed = check_record(record, signers)
    if not signed["ok"]:
        return no("invalid", "signature", why=plain(signed["why"]))
    mine = code_digest()
    if doc["host"].get("qargi") != mine:
        q = doc["host"].get("qargi")
        return differs_no("qargi", qargi_text(mine), qargi_text(q) if qargi_ok(q) else None)
    waived = sorted(k for k, v in env.get("parts", {}).items() if v == "waived-failed")
    if waived:
        return no("invalid", "waived", why=plain(", ".join(waived)))
    found = doc.get("doctor")
    if not isinstance(found, dict) or set(found) != {"command", "exit", "lines"} or not isinstance(found["lines"], list):
        return no("invalid", "document")
    d = doctor_differs(want["doctor"], found)
    if not d["equal"]:
        return no("differs", "doctor", value(d["asked"]), value(d["found"]))
    report = doc.get("skips")
    if report is not None and not (isinstance(report, list) and all(isinstance(x, str) for x in report)):
        return no("invalid", "document")
    s = compare_skips(report, reference["skips"])
    lists = {"lines_there": s["there"], "lines_here": s["here"], "extra": [plain(x) for x in s["extra"]], "lacking": [plain(x) for x in s["lacking"]]}
    if not s["ok"]:
        return no("skips", s["what"], **lists)
    record["remote"]["reference"]["lacking"] = len(s["lacking"])
    return dict(out, **lists)


# ---- the command line -----------------------------------------------------------------------------------------------------------

def stdin_json():
    return json.load(sys.stdin)


def ask(a):
    """The answer to `ask`. It reads only."""
    given = stdin_json()
    req, project = given["request"], given["project"]
    principal, key = public_key(a.tool_key)
    repo = project.pop("repo", None)
    out = {"qargi-suite": PROTOCOL, "answer": "ask", "principal": principal, "key": key, "qargi": code_digest(), "project": project, "held": held(repo, req["candidates"]) if repo else []}
    out.update(run_state(a.state, req["project"], req["commit"]))
    return out


def main(argv):
    ap = argparse.ArgumentParser(prog="suite_remote.py", description="The runs of `qargi suite serve` (see the module text).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, **options):
        p = sub.add_parser(name)
        for o, kw in options.items():
            p.add_argument("--" + o.replace("_", "-"), **kw)
    must = {"required": True}
    cmd("request")
    cmd("bundle", out=must, bytes=dict(must, type=int), sha256=must)
    cmd("code")
    cmd("key", key=must)
    cmd("live", dir=must)
    cmd("ask", state=must, tool_key=must)
    cmd("clone", repo=must, dir=must)
    cmd("doctor", repo=must, answers=must)
    cmd("differs")
    cmd("reason", dir=must, code={}, text={"default": ""}, difference={"action": "store_true"})
    cmd("document", dir=must, key=must, log={"default": ""})
    cmd("record", file=must, signers=must)
    cmd("skips")
    cmd("local", reference=must)
    cmd("offer", repo=must, commit=must)
    cmd("pack", repo=must, feature=must, out=must)
    cmd("compose", out=must)
    cmd("answer", file=must)
    cmd("meet", signers=must)
    cmd("judge", signers=must)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "request":
            out = {"ok": True, "request": read_request(0)}
        elif a.cmd == "bundle":
            read_bundle(0, a.out, a.bytes, a.sha256)
            out = {"ok": True}
        elif a.cmd == "code":
            out = code_digest()
        elif a.cmd == "key":
            out = key_check(a.key)
        elif a.cmd == "live":
            out = {"live": live(a.dir) is not None}
        elif a.cmd == "ask":
            out = ask(a)
        elif a.cmd == "clone":
            out = build_clone(a.repo, a.dir, parse_json(read_text(os.path.join(a.dir, "request.new"))))
        elif a.cmd == "doctor":
            with open(a.answers, encoding="utf-8") as f:
                out = doctor(a.repo, json.load(f))
        elif a.cmd == "differs":
            given = stdin_json()
            out = doctor_differs(given["asked"], given["found"])
        elif a.cmd == "reason":
            out = write_reason(a.dir, a.code, a.text, stdin_json() if a.difference else None)
        elif a.cmd == "document":
            given = stdin_json()
            out = write_document(a.dir, given["record"], given["doctor"], a.key, a.log)
        elif a.cmd == "record":
            with open(a.file, encoding="utf-8") as f:
                out = check_record(json.load(f), a.signers)
        elif a.cmd == "local":
            out = local_skips(stdin_json(), a.reference)
        elif a.cmd == "offer":
            out = dict(offer(a.repo, a.commit), ok=True)
        elif a.cmd == "pack":
            out = pack(a.repo, a.feature, a.out, stdin_json())
        elif a.cmd == "compose":
            out = compose(a.out, stdin_json())
        elif a.cmd == "answer":
            out = {"ok": True, "answer": read_answer(a.file)}
        elif a.cmd == "meet":
            given = stdin_json()
            out = meet(given["answer"], given["command"], given["environment_id"], a.signers)
        elif a.cmd == "judge":
            given = stdin_json()
            out = judge(given["answer"], given["want"], given["reference"], a.signers)
        else:
            given = stdin_json()
            out = compare_skips(given["report"], given["reference"])
    except Bad as e:
        out = {"ok": False, "cause": e.cause, "text": str(e)}
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("qargi: suite serve: %s: %s" % (a.cmd, e), file=sys.stderr)
        return 1
    print(json.dumps(out, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
