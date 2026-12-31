#!/usr/bin/env python3
"""The step sandbox of check-record/1 (spec sections 6.3 and 6.4): sandbox profiles, the view a step runs in under bubblewrap, the runner of a
step under a sandboxed profile and under `none`, and the checks a run makes before its first step. Standard library, bwrap and python3.

Profiles (spec 6.4). A profile is the canonical JSON (spec 7, marshal_sign.canonical_json) of an object with exactly the
fields schema ("check-record-sandbox/1"), id, network, unshare, binds and env, and the optional fields expose (at most 16 paths that the
step sees read-only through the tmpfs over their roots) and terminal ("private": the step can make pseudo-terminals, on a
devpts of its own). Both are left out of the canonical form when unused (profile_bytes), so a profile without them keeps its bytes, its sha256
and its meaning. The sha256 is the sha256 of the canonical bytes, so it covers both. The network of every profile but `none` is loopback.
  parse_profile(data, file_id)   bytes -> profile (a dict), or Refused for every refusal rule of spec 6.4 that the bytes alone decide: not the
                                 canonical form of its own parse, other fields or types, pid not unshared, net and network that disagree, the
                                 host network under a sandbox, a bad bind or expose path, nested or equal binds and expose paths, an expose path
                                 that is a whole root, more than 16 expose paths, a bad env name or value, more than 16 pass names, a forbidden
                                 name.
  profile_bytes(obj)             the canonical bytes of a profile object (expose left out when empty).
  expose_paths(profile)          the profile's expose list, empty when it has none.
  load_profile(id, profiles_dir) the selected profile: `none` is the built-in (a file none.json is refused), ID.json in the profiles directory
                                 when there is one, else the built-in `default` or `terminal`; anything else is refused. Returns (profile, bytes, sha256).
  check_bind_paths(...)          the refusals that need the run: a bind or expose path that is $HOME or an ancestor of it, or that is, contains
                                 or lies inside a protected path, and an expose path not under /run, /var/run, /tmp or $XDG_RUNTIME_DIR (each
                                 compared as written and with symlinks resolved; an expose path may lie inside $XDG_RUNTIME_DIR).
  check_binds_exist(profile)     every bind's host path exists and is a directory, every expose path exists (spec 6.1 step 3).
  NONE_BYTES, DEFAULT_BYTES      the built-in profiles of the spec; their sha256 values are the spec's.
  TERMINAL_BYTES                 the built-in profile `terminal`: default with pseudo-terminals.

Checks of a run (spec 6.1 step 3), each raising Refused (the verb exits 2 and writes nothing):
  check_available(profile, ...)  under a profile other than `none`: bwrap is there and a sandbox of the profile's shape can be set up (a real
                                 probe: the in-namespace helper checks its own containment and reports it), and, when the profile has an overlay
                                 bind, that bwrap can overlay here (a real overlay bind, never a version string). A host without overlays refuses
                                 such a profile: no read-only, read-write or missing bind is used in its place.
  refuse_root(profile)           a caller of uid 0 under a profile other than `none`.

A step (spec 6.3):
  shell(path)                    the shell argv and its runner.shell string: bash -e -o pipefail -c when bash is on the step's PATH, else sh -e -c.
  step_env(...)                  the step's environment: PATH, HOME, TMPDIR, the profile's env.set and env.pass, the GATE_* variables, nothing else.
  View(...), prepare_overlays()  what the step sees: the clone, the private HOME and TMPDIR, the pins, the object directories, the protected paths.
  bwrap_argv(...)                the bwrap command line of the filesystem view, items 1 to 8 of spec 6.4, in that order.
  run_step(profile, view, ...)   runs one step and returns {"reason", "exit", "left", "detail"}: reason is None (the step passed), no-containment,
                                 exit, left-processes or error, the first that holds in the order of spec 6.3.

Under a sandboxed profile bwrap starts the helper (HELPER, run as `python3 -I -S -c`) as the first process after bwrap's own init in the new pid
namespace. The helper makes itself not dumpable (so a step cannot read its descriptors or memory through /proc or ptrace) and the child subreaper of
the namespace (so an orphan, after setsid or a double fork, is its child and not init's). It checks its own containment before anything runs: every
capability set empty, no_new_privs set, exactly the caller's uid and gid mapped and setgroups denied, the user, mount and pid namespaces (and those
the profile unshares) not the gate's, the network namespace never the gate's and holding only `lo`, up, no nested user namespace possible, `/`
read-only, a tmpfs at each hidden area (/run and /var/run included), each expose path a read-only mount, and no read-write mount outside the
view's writable parts that a path or a held file leads to. bubblewrap below 0.13, or a kernel below 5.12, leaves a host mount that lies under
another mount read-write. The helper passes such a mount over only when a mount that the view made (its new /proc, or the new tmpfs of a hidden
area) lies on its root or on the root of a mount above it, and no process of the view holds anything under there; every other one is refused by
name. A mount that came from the host does not count as a cover: the host can unmount it while the step runs. It then runs the step's shell with
the allowlisted environment, waits for it and collects each orphan that ends meanwhile, finds whether any process of the namespace remains
(its own children, and a scan of /proc), kills every process of the namespace, waits until each is gone, and reports on a private descriptor: one
line when contained, one when done. A killed process keeps its locks, ports and open files until it has ended, so the done line means that nothing
of the step holds any of them. The wait takes at most GONE_SECS: a process that is still there then (in an uninterruptible sleep, for example) is
named in the step's log and the helper ends without a done line. No contained line is no-containment; a contained line with no done line (that
deadline, or the helper was killed) is error. bwrap returns when the helper ends and waits for no other process. Its init dies with it and the
kernel kills whatever is left in the namespace, so after an error a process of the step can be there for a moment longer, or for as long as it
cannot be killed. bwrap runs with --die-with-parent, so the sandbox dies with the gate (the signal follows the death of the
thread that started bwrap: start it from the gate's main thread), and with --new-session, so a step has no controlling terminal to push input
into. The minimal /dev has no tty and no pts. A profile with a private terminal gets bwrap's own /dev with a new devpts, for
which bwrap maps the caller through id 0 in an outer user namespace. Nested user namespaces are disabled (--disable-userns, bwrap 0.8 or newer), so a step cannot gain
capabilities in a namespace of its own and mount there. No bwrap version is ever compared: the probes decide.

The profile `none` runs the step with setsid (a new session whose id is the leader's pid, held by the kernel while any process of the session
lives), finds what is left by session id (field 6 of /proc/PID/stat) and by process group, kills it with SIGKILL and looks again until
nothing is found, for about two seconds. A process that leaves the session escapes (spec 14).

Where the tools come from: bwrap is QARGI_BWRAP when set, else the first bwrap in /usr/bin:/bin (the caller's PATH never counts); the helper's python3
is the first in /usr/bin:/bin, else the running interpreter. A python3 that the view hides (under $HOME) fails the availability probe.

Switches:
  QARGI_GATE_TEST_NO_OVERLAY=1   test only, never in a real run: the overlay probe fails without running, as on a host where bwrap cannot
                                 overlay, so a profile with an overlay bind is refused (exit 2).
  QARGI_BWRAP=PATH               the bwrap to run (a host that keeps it elsewhere, or a test); a path that does not exist, or a program that
                                 fails, makes the sandbox unavailable (exit 2; the T19 way for qargi).

Command line: `gate_sandbox.py doctor` prints the `expected:` lines of `make doctor` for this host (namespaces that cannot be made, overlays that
cannot be made), found by probe, and one for a bwrap on PATH that the gate does not use; nothing when both work or bwrap is missing (the tool
loop says so). Exit 0."""
import fcntl, hashlib, json, os, pwd, re, select, shutil, signal, stat, subprocess, sys, tempfile, termios, threading, time  # noqa: E401
from string import Template
from textwrap import indent

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import marshal_sign as MS  # noqa: E402

SCHEMA = "check-record-sandbox/1"
FIELDS = ("binds", "env", "id", "network", "schema", "unshare")
OPTIONAL_FIELDS = ("expose", "terminal")   # absent from the canonical form when unused, so a profile without them keeps its sha256
NAMESPACES = ("cgroup", "ipc", "net", "pid", "uts")
NETWORKS = ("host", "loopback")
MODES = ("overlay", "ro")
ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
FORBIDDEN_NAMES = ("HOME", "TMPDIR", "GATE_LEDGER", "SSH_AUTH_SOCK", "XDG_RUNTIME_DIR")
FORBIDDEN_PREFIXES = ("GATE_", "GIT_", "CHECK_RECORD_")
MAX_PASS = 16
MAX_EXPOSE = 16
EXPOSE_ROOTS = ("/run", "/tmp", "/var/run")   # with $XDG_RUNTIME_DIR, the roots an expose path lies under
MAX_VALUE = 4096
MAX_PROFILE_BYTES = 1 << 20          # an implementation limit: a valid profile is far smaller
GATE_VARS = ("GATE_BASE", "GATE_COMMIT", "GATE_ENV", "GATE_FROM", "GATE_PINS", "GATE_STEP", "GATE_TREE")

NONE_BYTES = b'{"binds":[],"env":{"pass":[],"set":[]},"id":"none","network":"host","schema":"check-record-sandbox/1","unshare":[]}'
DEFAULT_BYTES = (b'{"binds":[],"env":{"pass":[],"set":[]},"id":"default","network":"loopback","schema":"check-record-sandbox/1",'
                 b'"unshare":["ipc","net","pid"]}')
TERMINAL_BYTES = (b'{"binds":[],"env":{"pass":[],"set":[]},"id":"terminal","network":"loopback","schema":"check-record-sandbox/1",'
                  b'"terminal":"private","unshare":["ipc","net","pid"]}')

SYSTEM_PATH = "/usr/bin:/bin"        # where bwrap and the helper's python3 are looked for; the caller's PATH never counts
PROBE_SECS = 30                      # a probe that does not answer in this time failed
GONE_SECS = 30                       # how long the helper waits for what it killed to be gone; past it the step is an error
REPORT_MAX = 65536                   # the helper's report is a few hundred bytes; more is an error
WHY_MAX = 1024                       # what is kept of the reason in a refusal, which can name several mounts
DEV_NODES = ("full", "null", "random", "urandom", "zero")
SHARED_TMP = ("/tmp", "/var/tmp", "/dev/shm", "/run", "/var/run", "/run/user")
NO_OVERLAY_SWITCH = "QARGI_GATE_TEST_NO_OVERLAY"


class Refused(Exception):
    """A refusal at configuration: the verb exits 2 and writes nothing."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------------------------------------------------------------------- profiles

def _ascii_ok(s, lo, hi):
    return isinstance(s, str) and all(lo <= ord(c) <= hi for c in s)


def _no_dup_pairs(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise Refused("the profile repeats a key")
    return dict(pairs)


def _check_path(p, kind="a bind path"):
    if not _ascii_ok(p, 0x21, 0x7E) or not p:
        return "%s holds a byte outside 0x21-0x7E" % kind
    if not p.startswith("/"):
        return "%s is not absolute: %s" % (kind, p)
    if p == "/":
        return "%s is /" % kind
    if p.endswith("/"):
        return "%s ends in /: %s" % (kind, p)
    if "//" in p:
        return "%s holds //: %s" % (kind, p)
    if any(c in (".", "..") for c in p.split("/")[1:]):
        return "%s holds a . or .. component: %s" % (kind, p)
    return None


def inside(child, parent):
    """True when child lies strictly inside parent (both absolute, normalised)."""
    parent = parent.rstrip("/") or "/"
    return child != parent and child.startswith(parent if parent == "/" else parent + "/")


def parse_profile(data, file_id=None):
    """The profile in data (bytes), checked against every rule of spec 6.4 that the bytes decide; file_id is the id its file name gives (None for a
    built-in). Raises Refused."""
    if not isinstance(data, bytes):
        raise Refused("a profile is bytes")
    if len(data) > MAX_PROFILE_BYTES:
        raise Refused("the profile is larger than %d bytes" % MAX_PROFILE_BYTES)
    try:
        text = data.decode("ascii")
        obj = json.loads(text, object_pairs_hook=_no_dup_pairs,
                         parse_float=lambda s: (_ for _ in ()).throw(Refused("the profile holds a number")),
                         parse_int=lambda s: (_ for _ in ()).throw(Refused("the profile holds a number")),
                         parse_constant=lambda s: (_ for _ in ()).throw(Refused("the profile holds a number")))
    except Refused:
        raise
    except (UnicodeDecodeError, ValueError) as e:
        raise Refused("the profile is not JSON: %s" % e.__class__.__name__)
    if not isinstance(obj, dict) or tuple(sorted(k for k in obj if k not in OPTIONAL_FIELDS)) != FIELDS:
        raise Refused("the profile's fields are not exactly %s, and optionally %s" % (", ".join(FIELDS), ", ".join(OPTIONAL_FIELDS)))
    try:
        canon = profile_bytes(obj)
    except ValueError as e:
        raise Refused("the profile has no canonical form: %s" % e)
    if canon != data:
        raise Refused("the profile file is not the canonical JSON of its own parse (an empty expose is left out)")
    if obj["schema"] != SCHEMA:
        raise Refused("the profile's schema is not %s" % SCHEMA)
    pid = obj["id"]
    if not isinstance(pid, str) or not ID_RE.match(pid):
        raise Refused("the profile's id does not match [A-Za-z0-9._-]{1,64}")
    if file_id is not None and pid != file_id:
        raise Refused("the profile's id %s is not its file name's %s" % (pid, file_id))
    if obj["network"] not in NETWORKS:
        raise Refused("the profile's network is not loopback or host")
    if pid != "none" and obj["network"] != "loopback":
        raise Refused("the profile asks for the host network: every sandboxed step runs in a network namespace of its own, loopback only")
    un = obj["unshare"]
    if not isinstance(un, list) or any(not isinstance(n, str) or n not in NAMESPACES for n in un):
        raise Refused("the profile's unshare is not a list of names from %s" % ", ".join(NAMESPACES))
    if len(set(un)) != len(un) or un != sorted(un):
        raise Refused("the profile's unshare is not distinct and sorted")
    if pid != "none" and "pid" not in un:
        raise Refused("the profile does not unshare pid")
    if obj["network"] == "host" and "net" in un:
        raise Refused("the profile unshares net with network host")
    if obj["network"] == "loopback" and "net" not in un:
        raise Refused("the profile's network is loopback and it does not unshare net")
    binds = obj["binds"]
    if not isinstance(binds, list):
        raise Refused("the profile's binds is not a list")
    paths = []
    for b in binds:
        if not isinstance(b, dict) or tuple(sorted(b)) != ("mode", "path"):
            raise Refused("a bind is not exactly {mode, path}")
        if b["mode"] not in MODES:
            raise Refused("a bind's mode is not ro or overlay")
        if not isinstance(b["path"], str):
            raise Refused("a bind's path is not a string")
        why = _check_path(b["path"])
        if why:
            raise Refused(why)
        paths.append(b["path"])
    if paths != sorted(paths):
        raise Refused("the profile's binds are not sorted by path")
    for i, a in enumerate(paths):
        for b in paths[i + 1:]:
            if a == b or inside(a, b) or inside(b, a):
                raise Refused("two bind paths are equal or nested: %s, %s" % (a, b))
    expose = obj.get("expose", [])
    if not isinstance(expose, list) or any(not isinstance(p, str) for p in expose):
        raise Refused("the profile's expose is not a list of paths")
    if pid == "none" and expose:
        raise Refused("the profile none exposes nothing: it hides nothing")
    if len(expose) > MAX_EXPOSE:
        raise Refused("expose holds more than %d paths" % MAX_EXPOSE)
    for p in expose:
        why = _check_path(p, "an expose path")
        if why:
            raise Refused(why)
        if p in EXPOSE_ROOTS:
            raise Refused("an expose path is a whole root, not a path under it: %s" % p)
    if expose != sorted(expose):
        raise Refused("the profile's expose is not sorted")
    for i, a in enumerate(expose):
        for b in expose[i + 1:] + paths:
            if a == b or inside(a, b) or inside(b, a):
                raise Refused("two paths of expose and binds are equal or nested: %s, %s" % (a, b))
    if "terminal" in obj and obj["terminal"] != "private":
        raise Refused("the profile's terminal is not private (a profile without pseudo-terminals leaves the field out)")
    if pid == "none" and "terminal" in obj:
        raise Refused("the profile none has no terminal of its own: it hides nothing")
    env = obj["env"]
    if not isinstance(env, dict) or tuple(sorted(env)) != ("pass", "set"):
        raise Refused("the profile's env is not exactly {pass, set}")
    passed, sets = env["pass"], env["set"]
    if not isinstance(passed, list) or any(not isinstance(n, str) for n in passed):
        raise Refused("env.pass is not a list of names")
    if not isinstance(sets, list) or any(not isinstance(e, dict) or tuple(sorted(e)) != ("name", "value") for e in sets):
        raise Refused("env.set is not a list of {name, value}")
    if passed != sorted(passed):
        raise Refused("env.pass is not sorted")
    set_names = [e["name"] for e in sets]
    if any(not isinstance(n, str) for n in set_names) or set_names != sorted(set_names):
        raise Refused("env.set is not sorted by name")
    if len(passed) > MAX_PASS:
        raise Refused("env.pass holds more than %d names" % MAX_PASS)
    names = passed + set_names
    for n in names:
        if not ENV_NAME_RE.match(n):
            raise Refused("an env name does not match [A-Za-z_][A-Za-z0-9_]{0,63}: %s" % n)
        if n in FORBIDDEN_NAMES or n.startswith(FORBIDDEN_PREFIXES):
            raise Refused("an env name is forbidden: %s" % n)
    if "PATH" in passed:
        raise Refused("env.pass names PATH (the caller's PATH is always passed; only env.set may replace it)")
    if len(set(names)) != len(names):
        raise Refused("an env name appears twice, or in both pass and set")
    for e in sets:
        v = e["value"]
        if not isinstance(v, str) or not _ascii_ok(v, 0x20, 0x7E):
            raise Refused("the value of %s holds a byte outside 0x20-0x7E" % e["name"])
        if len(v) > MAX_VALUE:
            raise Refused("the value of %s is longer than %d bytes" % (e["name"], MAX_VALUE))
    return obj


def profile_bytes(obj):
    """The canonical bytes of a profile object: canonical JSON (spec 7), with expose left out when it is absent or empty, so a profile that
    exposes nothing has the bytes and sha256 it had before expose existed."""
    if isinstance(obj, dict) and "expose" in obj and obj["expose"] == []:
        obj = {k: v for k, v in obj.items() if k != "expose"}
    return MS.canonical_json(obj)


def expose_paths(profile):
    """The profile's expose list (empty when it has none)."""
    return list(profile.get("expose", []))


def load_profile(profile_id, profiles_dir):
    """The selected profile: -> (profile, bytes, sha256). `none` is always the built-in; ID.json in profiles_dir otherwise; the built-in `default`
    or `terminal` when there is no file of that name. Never another profile in place of the one selected. Raises Refused."""
    if not isinstance(profile_id, str) or not ID_RE.match(profile_id):
        raise Refused("the sandbox id does not match [A-Za-z0-9._-]{1,64}")
    path = os.path.join(profiles_dir, profile_id + ".json") if profiles_dir else None
    if profile_id == "none":
        if path and os.path.lexists(path):
            raise Refused("a profile file none.json is refused: none is built in")
        return parse_profile(NONE_BYTES), NONE_BYTES, sha256(NONE_BYTES)
    if path and os.path.lexists(path):
        try:
            st = os.stat(path)
            if not stat.S_ISREG(st.st_mode):
                raise Refused("the profile %s is not a regular file" % path)
            if st.st_size > MAX_PROFILE_BYTES:
                raise Refused("the profile %s is larger than %d bytes" % (path, MAX_PROFILE_BYTES))
            with open(path, "rb") as f:
                data = f.read(MAX_PROFILE_BYTES + 1)
        except OSError as e:
            raise Refused("the profile %s cannot be read: %s" % (path, e.strerror or e.__class__.__name__))
        return parse_profile(data, profile_id), data, sha256(data)
    builtin = {"default": DEFAULT_BYTES, "terminal": TERMINAL_BYTES}.get(profile_id)
    if builtin:
        return parse_profile(builtin), builtin, sha256(builtin)
    raise Refused("no sandbox profile %s (no file %s.json in the profiles directory)" % (profile_id, profile_id))


def overlay_binds(profile):
    return [b["path"] for b in profile["binds"] if b["mode"] == "overlay"]


def protected_paths(key_file=None, ledger=None, profiles_dir=None, private_dir=None, repo_worktree=None, common_git_dir=None,
                    xdg_runtime_dir=None, state_dirs=(), main_worktree=None, worktrees=()):
    """The protected paths of spec 6.4: the directory holding the signing key, the ledger, the profiles directory, the implementation's state and
    configuration directories, the private directory, the real repository's working tree and common git directory, $XDG_RUNTIME_DIR, and the
    main working tree (main_worktree) and every linked one (worktrees), wherever it lies (each protected path gets a tmpfs of its own in the view
    unless a hidden area holds it). Absolute, normalised; empty values are left out."""
    out = []
    for p in [os.path.dirname(os.path.abspath(key_file)) if key_file else None, ledger, profiles_dir, private_dir, repo_worktree, main_worktree,
              *worktrees, common_git_dir, xdg_runtime_dir, *state_dirs]:
        if p:
            p = os.path.normpath(os.path.abspath(p))
            if p not in out:
                out.append(p)
    return out


def qargi_state_dirs():
    """qargi's own configuration and state directories (lib/paths.py)."""
    import paths as PA
    return [PA.conf(), PA.state()]


def _forms(p):
    """A path as written and with its symlinks resolved."""
    p = os.path.normpath(p)
    return {p, os.path.realpath(p)}


def check_bind_paths(profile, home, protected, xdg_runtime_dir=None):
    """The refusals of spec 6.4 that need the run: a bind path that is $HOME or an ancestor of it, or that is, contains or lies inside a protected
    path. Each is compared as written and with symlinks resolved, on both sides. The same for every expose path, which must also lie strictly
    under /run, /var/run, /tmp or $XDG_RUNTIME_DIR in both forms; lying inside $XDG_RUNTIME_DIR (a protected path, and a root) is allowed to an
    expose path, being it or containing it is not. xdg_runtime_dir is the caller's $XDG_RUNTIME_DIR when None, none when "". Raises Refused."""
    if xdg_runtime_dir is None:
        xdg_runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    homes = _forms(home) if home else set()
    prot = set()
    for q in protected:
        prot |= _forms(q)
    xdg = _forms(xdg_runtime_dir) if xdg_runtime_dir and os.path.isabs(xdg_runtime_dir) else set()
    for b in profile["binds"]:
        for p in _forms(b["path"]):
            for h in homes:
                if p == h or inside(h, p):
                    raise Refused("the bind %s is $HOME or an ancestor of it" % b["path"])
            for q in prot:
                if p == q or inside(p, q) or inside(q, p):
                    raise Refused("the bind %s is, contains or lies inside the protected path %s" % (b["path"], q))
    roots = set(xdg)
    for r in EXPOSE_ROOTS:
        roots |= _forms(r)
    for e in expose_paths(profile):
        for p in _forms(e):
            if not any(inside(p, r) for r in roots):
                raise Refused("the expose path %s does not lie under /run, /var/run, /tmp or $XDG_RUNTIME_DIR (as %s)" % (e, p))
            for h in homes:
                if p == h or inside(h, p):
                    raise Refused("the expose path %s is $HOME or an ancestor of it" % e)
            for q in prot | xdg:
                if p == q or inside(q, p) or (inside(p, q) and q not in xdg):
                    raise Refused("the expose path %s is, contains or lies inside the protected path %s" % (e, q))


def check_binds_exist(profile):
    """Every bind's host path exists and is a directory; every expose path exists (a directory, a file or a socket; a symlink to nothing is
    refused)."""
    for b in profile["binds"]:
        if not os.path.isdir(b["path"]):
            raise Refused("the bind %s does not exist or is not a directory" % b["path"])
    for e in expose_paths(profile):
        if not os.path.exists(e):
            raise Refused("the expose path %s does not exist" % e)


def refuse_root(profile):
    if profile["id"] != "none" and (os.getuid() == 0 or os.geteuid() == 0):
        raise Refused("a sandboxed profile is refused to a caller of uid 0: the step would run as root in the user namespace")


# ------------------------------------------------------------------------------------------------------------------------------- environment

def _places(path):
    """Each link on the way to PATH, and the place PATH ends in, as a step's view has them (/dev/fd is a link there on every host). It stops at a
    place below /proc: what its links lead to depends on the process that looks."""
    cur, todo, links = "/", path.split("/")[::-1], 0
    while todo and links <= 40 and not inside(cur, "/proc"):
        name = todo.pop()
        if name in ("", "."):
            continue
        p = os.path.dirname(cur) if name == ".." else os.path.join(cur, name)
        try:
            to = "/proc/self/fd" if p == "/dev/fd" else os.readlink(p)
        except OSError:
            cur = p
            continue
        yield p
        links += 1
        todo += to.split("/")[::-1]
        cur = "/" if to.startswith("/") else cur
    if links <= 40:                        # else the kernel gives up too, and finds nothing
        yield cur


def path_fault(path_value, trees=(), private=(), overlays=()):
    """The first entry of PATH that lets the tree under test, or an earlier step, name the shell or a tool of a step, with the reason, or None.
    trees are directories that hold files of the repository, private is what the names of private clones start with, overlays the paths of
    the overlay binds, which keep for every later step what one step writes. An unset PATH (None) has no entry; an empty one is one empty entry."""
    trees = {q for p in trees if p for q in _forms(p)} - {"/"}
    overlays = {q for p in overlays for q in _forms(p)}
    for e in (path_value.split(":") if path_value is not None else ()):
        if not e.startswith("/"):
            return "%s (%s: it is looked up in the directory of the step)" % (ascii(e), "relative" if e else "empty")
        places = [os.path.normpath("/" + e.lstrip("/")), *_places(e)]
        for p in places:
            if p == "/proc" or inside(p, "/proc"):
                return "%s (it leads through /proc, which has links to the directory of the step)" % ascii(e)
            root = next((r for r in trees if p == r or inside(p, r)), None) or next((r + "*" for r in private if p.startswith(r)), None)
            if root:
                return "%s (inside %s, which holds files of the repository)" % (ascii(e), ascii(root))
            o = next((o for o in overlays if p == o or inside(p, o) or p in (places[0], places[-1]) and inside(o, p)), None)
            if o:
                return "%s (it is, contains or lies in the overlay bind %s, where a step can leave a tool for the next)" % (ascii(e), ascii(o))
    return None


def shell(path_value):
    """(argv prefix, the runner.shell string) of spec 4.3, decided on the step's PATH."""
    if path_value and shutil.which("bash", path=path_value):
        return ["bash", "-e", "-o", "pipefail", "-c"], "bash -e -o pipefail -c"
    return ["sh", "-e", "-c"], "sh -e -c"


def step_env(profile, caller_env, home, tmpdir, gate):
    """The step's environment (spec 6.3), the allowlist and nothing else: PATH (the caller's, unless env.set names it), every env.pass name the
    caller sets, every env.set entry, HOME and TMPDIR (the run's private ones) and the seven GATE_* variables (gate holds exactly those)."""
    if sorted(gate) != list(GATE_VARS) or any(not isinstance(v, str) for v in gate.values()):
        raise ValueError("gate holds exactly %s" % ", ".join(GATE_VARS))
    env = {}
    if caller_env.get("PATH") is not None:
        env["PATH"] = caller_env["PATH"]
    for n in profile["env"]["pass"]:
        if n in caller_env:
            env[n] = caller_env[n]
    for e in profile["env"]["set"]:
        env[e["name"]] = e["value"]
    env["HOME"], env["TMPDIR"] = home, tmpdir
    env.update(gate)
    return env


# ------------------------------------------------------------------------------------------------------------------------------- the view

def object_dirs(objdir):
    """The object directory and every alternate it names, transitively (objects/info/alternates: one path a line, relative to the object
    directory, `#` comments, C-quoted lines). Absolute, normalised, in the order found."""
    out, todo = [], [os.path.normpath(os.path.abspath(objdir))]
    while todo:
        d = todo.pop(0)
        if d in out:
            continue
        out.append(d)
        try:
            with open(os.path.join(d, "info", "alternates"), "rb") as f:
                lines = f.read().decode("utf-8", "surrogateescape").splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            if not line.strip() or line.startswith("#"):
                continue
            if line.startswith('"'):
                line = _c_unquote(line)
            todo.append(os.path.normpath(os.path.join(d, line)))
    return out


def _c_unquote(s):
    body = s[1:-1] if s.endswith('"') and len(s) > 1 else s[1:]
    out, i = bytearray(), 0
    raw = body.encode("utf-8", "surrogateescape")
    esc = {ord("n"): 10, ord("t"): 9, ord('"'): 34, ord("\\"): 92, ord("a"): 7, ord("b"): 8, ord("f"): 12, ord("r"): 13, ord("v"): 11}
    while i < len(raw):
        c = raw[i]
        if c == 92 and i + 1 < len(raw):
            n = raw[i + 1]
            if n in esc:
                out.append(esc[n])
                i += 2
                continue
            if 48 <= n <= 55 and i + 3 < len(raw) + 1:
                out.append(int(raw[i + 1:i + 4], 8) & 0xFF)
                i += 4
                continue
        out.append(c)
        i += 1
    return out.decode("utf-8", "surrogateescape")


class View:
    """What one step sees (spec 6.4, the filesystem view). Every path is absolute. clone is the private clone's working tree (its .git is
    clone/.git), private_home and private_tmp the run's HOME and TMPDIR, pins the pins directory (GATE_PINS), objects the real repository's
    object directory and its alternates (object_dirs()), protected the protected paths (protected_paths()), overlays {bind path: (upper, work)}
    from prepare_overlays(). home and xdg_runtime_dir default to the caller's $HOME and $XDG_RUNTIME_DIR."""

    def __init__(self, clone, private_home, private_tmp, pins, objects=(), protected=(), overlays=None, home=None, xdg_runtime_dir=None):
        self.clone, self.private_home, self.private_tmp, self.pins = clone, private_home, private_tmp, pins
        self.objects, self.protected, self.overlays = list(objects), list(protected), dict(overlays or {})
        self.home = home if home is not None else os.environ.get("HOME")
        self.xdg_runtime_dir = xdg_runtime_dir if xdg_runtime_dir is not None else os.environ.get("XDG_RUNTIME_DIR")


def prepare_overlays(profile, private_dir):
    """A new upper and work directory in the private directory for each overlay bind of the profile: {path: (upper, work)}. They serve every step
    of the run and go with the private directory (remove_tree)."""
    out = {}
    for i, p in enumerate(overlay_binds(profile)):
        d = os.path.join(private_dir, "overlay", str(i))
        os.makedirs(os.path.join(d, "upper"), mode=0o700)
        os.makedirs(os.path.join(d, "work"), mode=0o700)
        out[p] = (os.path.join(d, "upper"), os.path.join(d, "work"))
    return out


def remove_tree(path):
    """Remove a directory the run made, overlay work directories included (overlayfs leaves a directory of mode 000 in them). -> True when it
    is gone."""
    if os.path.isdir(path) and not os.path.islink(path):
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
        for d, ds, _ in os.walk(path):          # top-down: a directory is opened for writing before the walk enters it
            for n in ds:
                p = os.path.join(d, n)
                try:
                    if not os.path.islink(p):
                        os.chmod(p, 0o700)
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


def hidden_areas(view):
    """Item 3 of the view: an empty tmpfs over each of $HOME, /tmp, /var/tmp, /dev/shm, /run, /var/run, /run/user and $XDG_RUNTIME_DIR that
    exists, and every protected path that is not already under one of them. The caller's home of the password
    database is hidden as well when it differs from $HOME. Real paths (/var/run, a link to /run on most hosts, is /run once); /dev/shm is
    handled with /dev (see bwrap_argv)."""
    want = []
    homes = [view.home]
    try:
        homes.append(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        pass
    for p in homes + list(SHARED_TMP) + [view.xdg_runtime_dir] + list(view.protected):
        if not p or not os.path.isabs(p) or not os.path.isdir(p):
            continue
        r = os.path.realpath(p)
        if r == "/":
            continue
        if r not in want:
            want.append(r)
    out = []
    for r in sorted(want, key=lambda x: (x.count("/"), x)):
        if not any(r == o or inside(r, o) for o in out):
            out.append(r)
    return out


def _bind_dests(p):
    """A path to bind at: as written (normalised) and, when it differs, its real path."""
    p = os.path.normpath(p)
    r = os.path.realpath(p)
    return [p] if r == p else [p, r]


_MODES = {"userns": ("disabled", "nested-allowed"), "net": ("private", "host"), "stdin": ("null", "inherit"),
          "terminal": ("none", "private")}


def _overrides(exp):
    """Validate the helper modes and omit defaults so the gate's spec keeps its bytes."""
    out = {}
    for key, (default, other) in _MODES.items():
        value = exp.get(key, default)
        if value == other:
            out[key] = value
        elif value != default:
            raise ValueError("unknown %s expectation" % key)
    return out


def bwrap_prefix(bwrap, profile, cwd="/", *, expect=None):
    """Namespace and privilege options. The gate always gets a private network and disables nested user namespaces.
    Other callers can pass the same expect dict to bwrap_prefix, helper_command and launch (in spec)."""
    modes = _overrides(expect or {})
    argv = [bwrap, "--unshare-user", "--uid", str(os.getuid()), "--gid", str(os.getgid())]
    if modes.get("userns") != "nested-allowed":
        argv.append("--disable-userns")
    names = list(profile["unshare"])
    for n in ("pid", "net"):
        if n not in names:
            names.append(n)
    for name in names:
        if name == "net" and modes.get("net") == "host":
            continue
        argv.append("--unshare-" + name)
    argv += ["--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv", "--chdir", cwd]
    return argv


def view_base(view, profile):
    """Items 1 to 3: / read-only, a new /proc and a minimal /dev (bwrap's own when the profile has a private terminal), the hidden areas,
    and over them the profile's expose paths read-only."""
    argv = ["--ro-bind", "/", "/", "--proc", "/proc"]
    if "terminal" in profile:
        argv += ["--dev", "/dev", "--remount-ro", "/dev"]
    else:
        argv += ["--tmpfs", "/dev"]
        for n in DEV_NODES:
            argv += ["--dev-bind", "/dev/" + n, "/dev/" + n]
        argv += ["--symlink", "/proc/self/fd", "/dev/fd", "--symlink", "/proc/self/fd/0", "/dev/stdin", "--symlink", "/proc/self/fd/1",
                 "/dev/stdout", "--symlink", "/proc/self/fd/2", "/dev/stderr", "--dir", "/dev/shm", "--remount-ro", "/dev"]
    for p in _tmpfs_targets(view):
        argv += ["--tmpfs", p]
    for e in expose_paths(profile):
        src = os.path.realpath(e)
        for dest in _bind_dests(e):
            argv += ["--ro-bind", src, dest]
    return argv


def _tmpfs_targets(view):
    """The mount points of item 3, /dev/shm first (it lives in the minimal /dev)."""
    return ["/dev/shm"] + [p for p in hidden_areas(view) if not (p == "/dev/shm" or inside(p, "/dev") or inside(p, "/proc"))]


def _writable_mounts(view, profile, step=True):
    """The only mount points of the view that may be read-write: /proc, the device nodes, the private devpts, the tmpfs of item 3, and for a step
    the clone's working tree, the private HOME and TMPDIR and the overlay binds."""
    w = ["/proc"] + ["/dev/" + n for n in DEV_NODES] + _tmpfs_targets(view)
    if "terminal" in profile:
        w += ["/dev/pts", "/dev/tty"]
    if step:
        w += _bind_dests(view.clone) + [os.path.realpath(view.clone)]
        for d in (view.private_home, view.private_tmp):
            w += _bind_dests(d)
        w += [os.path.realpath(p) for p in overlay_binds(profile)]
    return sorted(set(w))


def bwrap_argv(bwrap, profile, view, command, *, expect=None):
    """The bwrap command line for one step: the options of bwrap_prefix, then the view of spec 6.4, each item over the ones before:
    1 / read-only; 2 a new /proc and a minimal /dev (null, zero, full, random, urandom, the fd links; no tty, no pts); 3 the hidden areas, and
    the profile's expose paths read-only over them; 4 the object directories read-only at their own paths; 5 the clone's working
    tree read-write and its .git read-only; 6 the private HOME and TMPDIR read-write; 7 the pins read-only; 8 the profile's binds (ro read-only
    at their own path, overlay with this run's upper directory).
    command is the argv run inside."""
    argv = bwrap_prefix(bwrap, profile, cwd=view.clone, expect=expect)
    argv += view_base(view, profile)
    for d in view.objects:
        src = os.path.realpath(d)
        for dest in _bind_dests(d):
            argv += ["--ro-bind", src, dest]
    clone = os.path.realpath(view.clone)
    argv += ["--bind", clone, clone, "--ro-bind", os.path.join(clone, ".git"), os.path.join(clone, ".git")]
    if clone != os.path.normpath(view.clone):
        argv += ["--bind", clone, view.clone, "--ro-bind", os.path.join(clone, ".git"), os.path.join(view.clone, ".git")]
    for d in (view.private_home, view.private_tmp):
        for dest in _bind_dests(d):
            argv += ["--bind", os.path.realpath(d), dest]
    for dest in _bind_dests(view.pins):
        argv += ["--ro-bind", os.path.realpath(view.pins), dest]
    for b in profile["binds"]:
        src = os.path.realpath(b["path"])
        if b["mode"] == "ro":
            for dest in _bind_dests(b["path"]):
                argv += ["--ro-bind", src, dest]
        else:
            if b["path"] not in view.overlays:
                raise ValueError("no upper directory for the overlay %s (prepare_overlays)" % b["path"])
            upper, work = view.overlays[b["path"]]
            argv += ["--overlay-src", src, "--overlay", upper, work, src]
    return argv + ["--"] + list(command)


# ------------------------------------------------------------------------------------------------------------------------------- the helper

# The helper source is itself an argv element. Share the checks, keeping the gate's literal command unchanged.
_HELPER_START = r'''
import ctypes, fcntl, json, os, re, signal, socket, struct, sys, time
REPORT, SPEC = int(sys.argv[1]), int(sys.argv[2])
signal.signal(signal.SIGCHLD, signal.SIG_DFL)   # ignored, it would leave no child to wait for
def say(obj):
    os.write(REPORT, (json.dumps(obj, sort_keys=True) + "\n").encode("ascii"))
def refuse(why):
    say({"phase": "refused", "why": why})
    os._exit(0)
try:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(4, 0, 0, 0, 0) != 0:
        refuse("prctl PR_SET_DUMPABLE failed")
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        refuse("prctl PR_SET_CHILD_SUBREAPER failed")
except Exception as e:
    refuse("prctl cannot be called: %s" % e.__class__.__name__)
data = b""
while True:
    chunk = os.read(SPEC, 65536)
    if not chunk:
        break
    data += chunk
os.close(SPEC)
spec = json.loads(data.decode("ascii"))
exp = spec["expect"]
status = {}
with open("/proc/self/status") as f:
    for line in f:
        k, _, v = line.partition(":")
        status[k] = v.strip()
for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
    try:
        if int(status.get(k, "x"), 16) != 0:
            refuse("%s is not empty: %s" % (k, status[k]))
    except ValueError:
        refuse("%s cannot be read" % k)
if status.get("NoNewPrivs") != "1":
    refuse("no_new_privs is not set")
if os.getuid() != exp["uid"] or os.geteuid() != exp["uid"] or os.getgid() != exp["gid"] or os.getegid() != exp["gid"] or exp["uid"] == 0:
    refuse("the ids are not the caller's own")
for name, want in (("uid_map", exp["uid"]), ("gid_map", exp["gid"])):
    with open("/proc/self/" + name) as f:
        rows = [r.split() for r in f.read().splitlines() if r.strip()]
    if rows != [[str(want), str(want), "1"]]:
        refuse("%s maps more or other than the caller's own id: %r" % (name, rows))
with open("/proc/self/setgroups") as f:
    if f.read().strip() != "deny":
        refuse("setgroups is not denied")
'''

_CHECK_NAMESPACES = r'''for name, host in sorted(exp["ns"].items()):
    if os.readlink("/proc/self/ns/" + name) == host:
        refuse("the %s namespace is the gate's" % name)
'''

_CHECK_USERNS = r'''pid = os.fork()
if pid == 0:
    try:
        os._exit(0 if libc.unshare(0x10000000) != 0 else 1)
    except BaseException:
        os._exit(2)
_, st = os.waitpid(pid, 0)
if not os.WIFEXITED(st) or os.WEXITSTATUS(st) != 0:
    refuse("a nested user namespace can be made")
'''

_CHECK_ROOT = r'''if not os.statvfs("/").f_flag & os.ST_RDONLY:
    refuse("/ is not read-only")
'''

_CHECK_LOOPBACK = r'''with open("/proc/net/dev") as f:
    names = sorted(l.split(":")[0].strip() for l in f.read().splitlines()[2:] if ":" in l)
if names != ["lo"]:
    refuse("the network namespace holds other interfaces than lo: %s" % ",".join(names))
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    flags = struct.unpack("H", fcntl.ioctl(s.fileno(), 0x8913, struct.pack("256s", b"lo"))[16:18])[0]
finally:
    s.close()
if not flags & 1:
    refuse("lo is not up")
'''

# The mount table. _MOUNT_TABLE is a pure function and _CHECK_MOUNTS needs only exp and refuse, so the tests run both on their own. Neither may
# hold a $ (they go through the Template below).
_MOUNT_TABLE = r'''def mount_table(text, new):
    # -> (mounts, hidden) of a mountinfo text; a mount is (place, options, type, device, id, parent). hidden has the ids of the mounts that no
    # path leads into while the view lives: a mount that the view made lies on the root of the mount or of one of its ancestors. new says which
    # those are: {place: (type, the device that the host has there)}, and the view's own mount has the type, another device and no propagation.
    # A copy of a host mount never counts, not even one without propagation: an unmount on the host goes by the propagation of the mount below
    # and takes the copy away. Nor does a cover on a directory of a mount: a rename moves what is below out from under it. A table that is not a
    # plain tree hides nothing; a line that cannot be read is a ValueError or an IndexError.
    mounts, row, kids, made = [], {}, {}, set()
    if not text.endswith("\n"):
        raise ValueError("no final newline")
    for line in text[:-1].split("\n"):
        parts = line.split(" ")
        sep = parts.index("-", 6)
        if not (re.fullmatch("[0-9]+", parts[0]) and re.fullmatch("[0-9]+", parts[1]) and parts[sep + 1]):
            raise ValueError(line)
        mid, parent = int(parts[0]), int(parts[1])
        place = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[4])
        if mid in row or not place.startswith("/"):
            raise ValueError(line)
        row[mid] = (place, parent)
        kids.setdefault(parent, []).append(mid)
        if sep == 6 and place in new and parts[sep + 1] == new[place][0] and parts[2] != new[place][1]:      # sep 6: no optional field, no propagation
            made.add(mid)
        mounts.append((place, parts[5].split(","), parts[sep + 1], parts[2], mid, parent))
    roots = [m for m in row if row[m][1] not in row or row[m][1] == m]
    if len(roots) != 1 or row[roots[0]][0] != "/":
        return mounts, set()
    root, cover = roots[0], {}
    for m in row:
        place, parent = row[m]
        if m != root and place != row[parent][0] and not place.startswith(row[parent][0].rstrip("/") + "/"):
            return mounts, set()
        below = [k for k in kids.get(m, ()) if k != m]
        if len(set(row[k][0] for k in below)) != len(below):
            return mounts, set()
        for k in below:
            if k in made and row[k][0] == place:
                cover[m] = k
    hidden = set()
    for m in row:
        at, via, steps = m, None, 0
        while True:
            if at in cover and cover[at] != via:
                hidden.add(m)
            if at == root:
                break
            at, via, steps = row[at][1], at, steps + 1
            if steps > len(row):                  # a loop that never reaches the root
                return mounts, set()
    return mounts, hidden
'''

_CHECK_MOUNTS = r'''def read_mounts():
    # One read may see the table in the middle of a change on the host, so two reads in a row must agree.
    last = None
    for _ in range(5):
        with open("/proc/self/mountinfo", "rb") as f:
            data = f.read()
        if data == last:
            return data.decode("utf-8", "surrogateescape")
        last = data
    raise ValueError("the table changes at every read")
def mount_id(f):
    ids = [int(line.split()[1]) for line in f if line.startswith("mnt_id:")]
    if len(ids) != 1:
        raise ValueError("not one mnt_id")
    return ids[0]
def mount_of(path, flags=0):
    # The id of the mount that the kernel finds at path, None when path cannot be opened. O_PATH reads, writes and mounts nothing.
    try:
        fd = os.open(path.encode("utf-8", "surrogateescape"), os.O_PATH | os.O_CLOEXEC | flags)
    except OSError:
        return None
    try:
        with open("/proc/self/fdinfo/%d" % fd) as f:
            return mount_id(f)
    except (OSError, ValueError, IndexError):
        refuse("the mount of an open file cannot be read")
    finally:
        os.close(fd)
def held_mounts():
    # The ids of the mounts that the processes of the view hold by working directory, root, program or open file. What the helper cannot read
    # of another process, a step cannot read either: it has the same credentials.
    held, me, pids = set(), str(os.getpid()), [n for n in os.listdir("/proc") if n.isdigit()]
    if me not in pids:
        refuse("the open files of the helper cannot be listed")
    for n in pids:
        links = [mount_of("/proc/%s/%s" % (n, link)) for link in ("cwd", "root", "exe")]
        try:
            fds = os.listdir("/proc/%s/fdinfo" % n)
        except OSError:
            fds = None
        if n == me and (fds is None or None in links):
            refuse("the open files of the helper cannot be listed")
        held.update(links)
        for fd in fds or ():
            try:
                with open("/proc/%s/fdinfo/%s" % (n, fd)) as f:
                    held.add(mount_id(f))
            except OSError as e:                  # closed since the listing, or another process's that cannot be read
                if n == me and not isinstance(e, FileNotFoundError):
                    refuse("the open files of the helper cannot be listed")
            except (ValueError, IndexError):
                refuse("the mount of an open file cannot be read")
    return held
# Where the view makes a mount of its own. A place whose device on the host is not known is left out, so a mount there hides nothing.
new = {p: ("proc" if p == "/proc" else "tmpfs", exp["host_dev"][p]) for p in ["/proc"] + exp["tmpfs"] if p in exp["host_dev"]}
try:
    mounts, hidden = mount_table(read_mounts(), new)
except (OSError, ValueError, IndexError):
    mounts = None
if mounts is None:
    refuse("the mount table of the view cannot be read")
for point in exp["tmpfs"]:
    top = [m for m in mounts if m[0] == point]
    if not top or top[-1][2] != "tmpfs" or top[-1][3] == exp["host_dev"].get(point):
        refuse("%s is not hidden under a new tmpfs" % point)
for point in exp["expose"]:
    top = [m for m in mounts if m[0] == point]
    if not top or "ro" not in top[-1][1]:
        refuse("the expose path %s is not a read-only mount" % point)
# A read-write mount outside the writable parts is passed over only when the table shows it hidden, the kernel does not lead to a hidden mount
# at its place, and no process of the view holds any hidden mount, a read-only one included: from one of them the others can be walked to.
writable = set(exp["writable"])
open_rw, under = [], []
for point, opts, fstype, _, mid, _ in mounts:
    if "rw" in opts and point not in writable:
        name = "%s (%s)" % (point.encode("utf-8", "backslashreplace").decode("utf-8"), fstype)
        if mid in hidden and mount_of(point, os.O_NOFOLLOW) not in hidden:
            under.append(name)
        else:
            open_rw.append(name)
if open_rw:
    more, room = [], 800                          # the report is short; what does not fit is counted
    for name in open_rw[1:]:
        room -= len(name) + 2
        if room < 0:
            more.append("%d more" % (len(open_rw) - 1 - len(more)))
            break
        more.append(name)
    refuse(open_rw[0] + " is mounted read-write and is not a writable part of the view" + ("; the same holds for " + ", ".join(more) if more else ""))
if under and held_mounts() & hidden:
    refuse(under[0] + " is mounted read-write under another mount and a process of the view holds a file under that mount")
'''

_HELPER_END = Template(_MOUNT_TABLE + _CHECK_MOUNTS + r'''try:
    os.chdir(spec["cwd"])
except OSError as e:
    refuse("the working directory cannot be entered: %s" % e.strerror)
say({"phase": "contained"})
code = 0
if spec["argv"] is not None:
    import subprocess
    try:
        p = subprocess.Popen(spec["argv"], env=spec["env"], stdin=$stdin, close_fds=True)
    except OSError as e:
        os.write(2, ("gate: the step's shell cannot be started: %s\n" % (e.strerror or e.__class__.__name__)).encode("ascii", "replace"))
        code = 127 if isinstance(e, FileNotFoundError) else 126
    else:
        # An orphan is a child of this process: collect each as it ends, or it stays a zombie for the rest of the step.
        cpid = 0
        while cpid != p.pid:
            cpid, st = os.wait()
        # The exit status, else 128 + the signal that ended it or stopped it (a main process that asked to be traced).
        code = os.WEXITSTATUS(st) if os.WIFEXITED(st) else 128 + (os.WSTOPSIG(st) if os.WIFSTOPPED(st) else os.WTERMSIG(st))
left = []
while True:
    try:
        cpid, _ = os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        break
    if cpid == 0:
        left.append("a child of the helper")
        break
me = os.getpid()
for n in os.listdir("/proc"):
    if not n.isdigit() or int(n) in (1, me):
        continue
    try:
        with open("/proc/%s/stat" % n) as f:
            st = f.read()
    except OSError:
        continue
    if st[st.rfind(")") + 2:].split(" ", 1)[0] != "Z":
        left.append(n)
try:
    os.kill(-1, signal.SIGKILL)
except ProcessLookupError:
    pass
# A killed process keeps its files, locks and ports until it has ended. This process is the child subreaper: a process is handed to it before the
# parent of that process can be collected. So no child left means that no process is left. A child that is still there at the deadline (in an
# uninterruptible sleep, or held by a debugger on the host) ends the helper without a done line, which is an error and never a pass.
signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGCHLD])      # kept for sigtimedwait, so an end between the two calls is not missed
end = time.monotonic() + $wait
while True:
    try:
        if os.waitpid(-1, os.WNOHANG)[0]:
            continue
    except ChildProcessError:
        break
    rest = end - time.monotonic()
    if rest <= 0:
        os.write(2, b"sandbox: a process that was left behind is still there $wait seconds after SIGKILL\n")
        os._exit(1)
    signal.sigtimedwait([signal.SIGCHLD], min(rest, 0.1))
say({"phase": "done", "exit": code, "left": bool(left)})
os._exit(0)
''')

HELPER = (_HELPER_START + _CHECK_NAMESPACES + _CHECK_USERNS + _CHECK_ROOT + _CHECK_LOOPBACK
          + _HELPER_END.substitute(wait=GONE_SECS, stdin="subprocess.DEVNULL"))

_CHECK_OPTIONAL_NAMESPACES = r'''host_net = exp.get("net", "private") == "host"
for name, host in sorted(exp["ns"].items()):
    shared = os.readlink("/proc/self/ns/" + name) == host
    if name == "net" and host_net:
        if not shared:
            refuse("the net namespace is not the host's")
    elif shared:
        refuse("the %s namespace is the gate's" % name)
if host_net and "net" not in exp["ns"]:
    refuse("the host net namespace is missing")
'''

_OPTIONAL_HELPER = (_HELPER_START + _CHECK_OPTIONAL_NAMESPACES
                    + 'if exp.get("userns") != "nested-allowed":\n' + indent(_CHECK_USERNS, "    ")
                    + _CHECK_ROOT + 'if not host_net:\n' + indent(_CHECK_LOOPBACK, "    ")
                    + _HELPER_END.substitute(wait=GONE_SECS, stdin='None if exp.get("stdin", "null") == "inherit" else subprocess.DEVNULL'))


# With a devpts of its own bwrap maps the caller through id 0 in an intermediate namespace, and /proc/self/uid_map shows only the last hop. The
# owner of the report pipe, which the caller made, crosses both hops.
ID_CHECK = 'if rows != [[str(want), str(want), "1"]]:'
TWO_HOP_ID_CHECK = '''owner = os.fstat(REPORT)
    if ((owner.st_uid, owner.st_gid) != (exp["uid"], exp["gid"]) or
            rows not in ([[str(want), str(want), "1"]], [[str(want), "0", "1"]])):'''

_CHECK_TERMINAL = r'''top = [m for m in mounts if m[0] == "/dev/pts"]
if not top or top[-1][2] != "devpts" or top[-1][3] == exp["host_dev"].get("/dev/pts") or os.listdir("/dev/pts") != ["ptmx"]:
    refuse("/dev/pts is not a new and empty devpts")
'''


def _with_terminal(source):
    for old, new in ((ID_CHECK, TWO_HOP_ID_CHECK), ("try:\n    os.chdir(spec", _CHECK_TERMINAL + "try:\n    os.chdir(spec")):
        if source.count(old) != 1:
            raise ValueError("the helper has no single place for %r" % old)
        source = source.replace(old, new)
    return source


def find_bwrap():
    """bwrap: QARGI_BWRAP when set (a test or an unusual host; a path that is not there is no bwrap), else the first in /usr/bin:/bin."""
    over = os.environ.get("QARGI_BWRAP")
    if over:
        return over if os.path.isfile(over) and os.access(over, os.X_OK) else None
    return shutil.which("bwrap", path=SYSTEM_PATH)


def find_python():
    return shutil.which("python3", path=SYSTEM_PATH) or sys.executable


def helper_command(python, *, expect=None):
    """The helper as bwrap runs it; the report and spec descriptors follow."""
    modes = _overrides(expect or {})
    terminal = modes.pop("terminal", None)
    source = _OPTIONAL_HELPER if modes else HELPER
    return [python, "-I", "-S", "-c", _with_terminal(source) if terminal else source]


def _ns_of_gate(profile):
    names = ["mnt", "net", "pid", "user"] + list(profile["unshare"])
    return {n: os.readlink("/proc/self/ns/" + n) for n in sorted(set(names))}


def launch(argv_for, spec, stdout, stderr, timeout=None):
    """Start bwrap with the helper, hand it the spec on a memfd, wait, and read the report. argv_for(report_fd, spec_fd) is the full argv.
    -> (report lines, bwrap's exit status, stderr text when captured, an OSError text or None)."""
    stdin = None if _overrides(spec["expect"]).get("stdin") == "inherit" else subprocess.DEVNULL
    r, w = os.pipe()
    m = os.memfd_create("gate-step", os.MFD_CLOEXEC)
    try:
        os.write(m, json.dumps(spec, sort_keys=True).encode("ascii"))
        os.lseek(m, 0, os.SEEK_SET)
        try:
            p = subprocess.Popen(argv_for(w, m), env={}, stdin=stdin, stdout=stdout, stderr=stderr, pass_fds=(w, m), close_fds=True)
        except OSError as e:
            return [], None, "", "%s: %s" % (argv_for(w, m)[0], e.strerror or e.__class__.__name__)
        os.close(w)
        w = -1
        os.close(m)
        m = -1
        err = ""
        try:
            if stderr is subprocess.PIPE:
                _, err = p.communicate(timeout=timeout)
                err = (err or b"").decode("utf-8", "replace")
            else:
                p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            return [], p.returncode, err, "no answer within %d seconds" % timeout
        data = b""
        os.set_blocking(r, False)
        while len(data) <= REPORT_MAX:
            try:
                chunk = os.read(r, 65536)
            except BlockingIOError:
                break
            if not chunk:
                break
            data += chunk
        if len(data) > REPORT_MAX:
            return ["<too long>"], p.returncode, err, None
        return data.decode("ascii", "replace").splitlines(), p.returncode, err, None
    finally:
        for fd in (r, w, m):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass


def parse(lines):
    """The helper's report: -> (contained, refused why or None, done object or None, error text or None)."""
    objs = []
    for line in lines:
        try:
            o = json.loads(line)
        except ValueError:
            return False, None, None, "the helper's report is not JSON"
        if not isinstance(o, dict):
            return False, None, None, "the helper's report is not an object"
        objs.append(o)
    if not objs:
        return False, None, None, None
    if objs[0].get("phase") == "refused":
        return False, str(objs[0].get("why", ""))[:WHY_MAX], None, None if len(objs) == 1 else "the helper wrote after a refusal"
    if objs[0].get("phase") != "contained":
        return False, None, None, "the helper's first line is not contained"
    if len(objs) == 1:
        return True, None, None, "the helper did not report the step's end"
    done = objs[1]
    if len(objs) > 2 or done.get("phase") != "done" or not isinstance(done.get("exit"), int) or isinstance(done.get("exit"), bool) \
            or not isinstance(done.get("left"), bool):
        return True, None, None, "the helper's report is not one contained and one done line"
    return True, None, done, None


def expect(profile, view, step=True, *, userns="disabled", net="private", stdin="null"):
    """What the helper checks from inside: the caller's ids, the gate's namespaces (private unless net is host), the
    tmpfs over each hidden area (/run and /var/run among them), each expose path a read-only mount, and the only mounts that may be read-write
    where a path or a held file leads to them (submounts of / included). A private network must have only lo, up. host_dev holds the device of each hidden
    area and of /proc on the host: a tmpfs there must be a new one, not the host's own (/run, /tmp and /dev/shm are tmpfs mounts on most hosts, and
    the recursive bind of / brings them in), and only a new one hides what lies under it."""
    modes = _overrides({"userns": userns, "net": net, "stdin": stdin, "terminal": profile.get("terminal", "none")})
    tmpfs = _tmpfs_targets(view)
    own = ["/proc"] + tmpfs + (["/dev/pts"] if "terminal" in profile else [])
    return {"uid": os.getuid(), "gid": os.getgid(), "ns": _ns_of_gate(profile), "tmpfs": tmpfs, "host_dev": _host_devs(own),
            "expose": sorted({os.path.realpath(e) for e in expose_paths(profile)}), "writable": _writable_mounts(view, profile, step),
            **modes}


def _host_devs(paths):
    """{path: "major:minor"} of each path's device on the host, as /proc/self/mountinfo writes it; a path that cannot be read is left out."""
    out = {}
    for p in paths:
        try:
            d = os.stat(p).st_dev
        except OSError:
            continue
        out[p] = "%d:%d" % (os.major(d), os.minor(d))
    return out


def run_sandboxed(profile, view, argv, env, log_fd, bwrap=None, python=None):
    """One step under a sandboxed profile. -> {"reason", "exit", "left", "detail"}."""
    bwrap = bwrap or find_bwrap()
    if not bwrap:
        return {"reason": "no-containment", "exit": None, "left": False, "detail": "bwrap is not there"}
    try:
        exp = expect(profile, view)
        spec = {"argv": list(argv), "env": dict(env), "cwd": view.clone, "expect": exp}
        cmd = helper_command(python or find_python(), expect=exp)
        lines, rc, _, oserr = launch(lambda w, m: bwrap_argv(bwrap, profile, view, cmd + [str(w), str(m)], expect=exp), spec, log_fd, log_fd)
    except (OSError, ValueError) as e:
        return {"reason": "no-containment", "exit": None, "left": False, "detail": "the sandbox cannot be set up: %s" % e}
    if oserr:
        return {"reason": "no-containment", "exit": None, "left": False, "detail": oserr}
    contained, why, done, err = parse(lines)
    if not contained:
        if err:
            return {"reason": "error", "exit": None, "left": False, "detail": err}
        return {"reason": "no-containment", "exit": None, "left": False,
                "detail": why or "bwrap exit status %s before the step started (its message is in the log)" % rc}
    if err:
        return {"reason": "error", "exit": None, "left": False, "detail": err}
    code, left = done["exit"], done["left"]
    reason = "exit" if code != 0 else "left-processes" if left else None
    return {"reason": reason, "exit": code, "left": left, "detail": ""}


# ------------------------------------------------------------------------------------------------------------------------------- none

def _session_members(sid):
    """The pids whose session id (field 6 of /proc/PID/stat) or process group is sid, the caller excluded. A zombie has ended and is left out,
    unless it has other threads (field 20): then only its first thread has ended, and the others run or still hold its files."""
    out, me = [], os.getpid()
    for n in os.listdir("/proc"):
        if not n.isdigit() or int(n) == me:
            continue
        try:
            with open("/proc/%s/stat" % n) as f:
                st = f.read()
        except OSError:
            continue
        rest = st[st.rfind(")") + 2:].split()
        if len(rest) < 18 or (rest[0] == "Z" and int(rest[17]) < 2):
            continue
        if rest[3] == str(sid) or rest[2] == str(sid):
            out.append(int(n))
    return out


def kill_session(sid, rounds=200):
    """SIGKILL every process of session sid until none is found, for about two seconds. -> True when one was found at the first look, which is
    a failure of the step, so one that is still there at the end never goes with a pass."""
    first = _session_members(sid)
    found = first
    for _ in range(rounds):
        if not found:
            break
        for p in found:
            try:
                os.kill(p, signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(0.01)
        found = _session_members(sid)
    return bool(first)


def run_none(argv, env, cwd, log_fd):
    """One step under `none`: a new session (setsid; its id is the leader's pid), the allowlisted environment, stdin from /dev/null, output to
    the log. After the leader exits, what is left of the session is found by session id and killed with SIGKILL."""
    try:
        p = subprocess.Popen(list(argv), env=dict(env), cwd=cwd, stdin=subprocess.DEVNULL, stdout=log_fd, stderr=log_fd, close_fds=True,
                             start_new_session=True)
    except FileNotFoundError as e:
        os.write(log_fd, ("gate: the step's shell cannot be started: %s\n" % (e.strerror or "not found")).encode("ascii", "replace"))
        return {"reason": "exit", "exit": 127, "left": False, "detail": ""}
    except OSError as e:
        return {"reason": "no-containment", "exit": None, "left": False, "detail": "the session cannot be made: %s" % (e.strerror or e)}
    sid = p.pid
    try:
        if os.getsid(p.pid) != sid:
            p.kill()
            p.wait()
            return {"reason": "no-containment", "exit": None, "left": False, "detail": "the step is not in a session of its own"}
    except ProcessLookupError:
        pass
    code = p.wait()
    if code < 0:
        code = 128 - code
    left = kill_session(sid)
    reason = "exit" if code != 0 else "left-processes" if left else None
    return {"reason": reason, "exit": code, "left": left, "detail": ""}


class StepOutput:
    """What a step gets as its output: the write end of a pipe (.fd), which a thread copies to the log. With the log itself as its output a
    step could open it again and empty it (`: > /proc/self/fd/1`; `> /dev/stdout` does so unmeant), the output of earlier steps included.
    Leaving the block takes in what the pipe holds then and waits for no writer: a process that escaped `none` may hold the other end."""

    def __init__(self, log_fd):
        self.log_fd, self.error = log_fd, None

    def __enter__(self):
        self.r, self.fd = os.pipe()
        self.over_r, self.over_w = os.pipe()
        os.set_blocking(self.r, False)
        self.thread = threading.Thread(target=self._copy, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        os.close(self.over_w)
        self.thread.join()
        for fd in (self.r, self.fd, self.over_r):
            os.close(fd)

    def _take(self, n):
        """Up to n bytes from the pipe to the log. -> how many (0 when a step's process read them first)"""
        try:
            data = os.read(self.r, n)
        except BlockingIOError:
            return 0
        left = data
        while left and not self.error:   # after an error the pipe is still emptied, or the step would hang on a full one
            try:
                left = left[os.write(self.log_fd, left):]
            except OSError as e:
                self.error = e.strerror or str(e)
        return len(data)

    def _copy(self):
        poll = select.poll()
        poll.register(self.r, select.POLLIN)
        poll.register(self.over_r, select.POLLIN)
        while self.over_r not in dict(poll.poll()):
            self._take(65536)
        left = int.from_bytes(fcntl.ioctl(self.r, termios.FIONREAD, bytes(4)), sys.byteorder)
        while left > 0:
            n = self._take(left)
            if not n:
                break
            left -= n


def run_step(profile, view, argv, env, log_fd, bwrap=None, python=None):
    """One step under the profile (spec 6.3): -> {"reason": None | "no-containment" | "exit" | "left-processes" | "error", "exit": int or None,
    "left": bool, "detail": text}, and "log_error" when output is lost. Whatever the step's status, what it left behind is killed. The clean and snapshot checks are the caller's."""
    with StepOutput(log_fd) as out:
        if profile["id"] == "none":
            res = run_none(argv, env, view.clone, out.fd)
        else:
            res = run_sandboxed(profile, view, argv, env, out.fd, bwrap=bwrap, python=python)
    if out.error:
        lost = "the step's output cannot be written to the log: %s" % out.error
        res = dict(res, log_error=out.error, reason=res["reason"] or "error", detail="; ".join(filter(None, (res["detail"], lost))))
    return res


# ------------------------------------------------------------------------------------------------------------------------------- probes

def probe_namespaces(profile=None, home=None, xdg_runtime_dir=None, bwrap=None, python=None):
    """Can a sandbox of the profile's shape be set up here? bwrap runs the helper with the view's hidden areas and the profile's namespaces, and
    the helper checks its containment and reports it. -> (ok, why)."""
    profile = profile or parse_profile(DEFAULT_BYTES)
    bwrap = bwrap or find_bwrap()
    if not bwrap:
        return False, "bwrap is not installed (the package bubblewrap)"
    view = View("/", "/", "/", "/", home=home if home is not None else os.environ.get("HOME"),
                xdg_runtime_dir=xdg_runtime_dir if xdg_runtime_dir is not None else os.environ.get("XDG_RUNTIME_DIR"))
    exp = expect(profile, view, step=False)
    cmd = helper_command(python or find_python(), expect=exp)
    spec = {"argv": None, "env": {}, "cwd": "/", "expect": exp}
    try:
        lines, rc, err, oserr = launch(lambda w, m: bwrap_prefix(bwrap, profile) + view_base(view, profile) + ["--"] + cmd + [str(w), str(m)],
                                       spec, subprocess.DEVNULL, subprocess.PIPE, timeout=PROBE_SECS)
    except OSError as e:
        return False, str(e)
    if oserr:
        return False, oserr
    contained, why, done, perr = parse(lines)
    if contained and done and done["exit"] == 0 and not perr:
        return True, ""
    return False, why or perr or _first_line(err) or "bwrap exit status %s" % rc


def probe_overlay(scratch, bwrap=None, python=None):
    """Can bwrap overlay here? A real overlay bind: a lower directory with one file, an upper and a work directory in a new directory under
    scratch (the private directory, so on the filesystem the run's upper directories use), the overlay at the lower's own path; the step writes a
    file through it. Holds when the write lands in the upper directory, the lower is unchanged and the old file reads through. -> (ok, why).
    QARGI_GATE_TEST_NO_OVERLAY=1 makes it fail without running (test only)."""
    if os.environ.get(NO_OVERLAY_SWITCH) == "1":
        return False, "forced off by %s=1 (test only)" % NO_OVERLAY_SWITCH
    bwrap = bwrap or find_bwrap()
    if not bwrap:
        return False, "bwrap is not installed (the package bubblewrap)"
    d = tempfile.mkdtemp(prefix="overlay-probe.", dir=scratch)
    try:
        low, up, work = (os.path.join(d, n) for n in ("lower", "upper", "work"))
        for x in (low, up, work):
            os.mkdir(x, 0o700)
        with open(os.path.join(low, "old"), "w") as f:
            f.write("old\n")
        code = ("import sys\nd=sys.argv[1]\nopen(d+'/new','w').write('new\\n')\n"
                "sys.exit(0 if open(d+'/old').read()=='old\\n' and open(d+'/new').read()=='new\\n' else 3)\n")
        argv = bwrap_prefix(bwrap, parse_profile(DEFAULT_BYTES)) + ["--ro-bind", "/", "/", "--proc", "/proc", "--overlay-src", low,
                                                                     "--overlay", up, work, low, "--", python or find_python(), "-I", "-S",
                                                                     "-c", code, low]
        try:
            r = subprocess.run(argv, env={}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=PROBE_SECS)
        except subprocess.TimeoutExpired:
            return False, "no answer within %d seconds" % PROBE_SECS
        except OSError as e:
            return False, "%s: %s" % (bwrap, e.strerror or e)
        if r.returncode != 0:
            return False, _first_line(r.stderr.decode("utf-8", "replace")) or "exit status %d" % r.returncode
        if sorted(os.listdir(low)) != ["old"]:
            return False, "the overlay wrote to its lower directory"
        if not os.path.isfile(os.path.join(up, "new")):
            return False, "the write did not land in the upper directory"
        return True, ""
    finally:
        remove_tree(d)


def _first_line(text):
    for line in str(text).splitlines():
        if line.strip():
            return "".join(c if c.isprintable() else "?" for c in line.strip())[:300]
    return ""


def check_available(profile, scratch, home=None, xdg_runtime_dir=None):
    """Spec 6.1 step 3, availability: for a profile other than `none`, the sandbox can be set up here, and when it has an overlay bind, bwrap can
    overlay (probed under scratch, the run's private directory). Raises Refused; never names another profile."""
    if profile["id"] == "none":
        return
    ok, why = probe_namespaces(profile, home=home, xdg_runtime_dir=xdg_runtime_dir)
    if not ok:
        raise Refused("the sandbox %s cannot be set up on this machine (probe: %s)" % (profile["id"], why))
    if overlay_binds(profile):
        ok, why = probe_overlay(scratch)
        if not ok:
            raise Refused("the sandbox %s has an overlay bind and bwrap cannot overlay on this machine (probe: %s); no other bind is used in its place"
                          % (profile["id"], why))


# ------------------------------------------------------------------------------------------------------------------------------- the host

RESTRICT_SYSCTLS = (("kernel/apparmor_restrict_unprivileged_userns", "1", "AppArmor restricts unprivileged user namespaces "
                                                                            "(kernel.apparmor_restrict_unprivileged_userns = 1)"),
                    ("kernel/unprivileged_userns_clone", "0", "unprivileged user namespaces are off (kernel.unprivileged_userns_clone = 0)"),
                    ("user/max_user_namespaces", "0", "user namespaces are off (user.max_user_namespaces = 0)"))


def restriction_hints(proc_sys="/proc/sys"):
    """What the kernel settings say about unprivileged user namespaces: the reasons that apply (an explanation only; the probe decides)."""
    out = []
    for rel, bad, said in RESTRICT_SYSCTLS:
        try:
            with open(os.path.join(proc_sys, rel)) as f:
                if f.read().strip() == bad:
                    out.append(said)
        except OSError:
            pass
    return out


def bwrap_version(bwrap):
    try:
        r = subprocess.run([bwrap, "--version"], env={}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=PROBE_SECS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"[0-9]+(?:\.[0-9]+)+", r.stdout + r.stderr)
    return m.group(0) if m else None


def host_report(scratch=None, proc_sys="/proc/sys"):
    """The facts the doctors print: {"bwrap": path or None, "version", "namespaces": (ok, why), "hints": [...], "overlay": (ok, why) or None
    when not probed}. The overlay probe makes and removes a directory under scratch (a new temporary directory when None)."""
    bwrap = find_bwrap()
    rep = {"bwrap": bwrap, "version": None, "namespaces": (False, "bwrap is not installed"), "hints": [], "overlay": None}
    if not bwrap:
        return rep
    rep["version"] = bwrap_version(bwrap)
    rep["namespaces"] = probe_namespaces(bwrap=bwrap)
    if not rep["namespaces"][0]:
        rep["hints"] = restriction_hints(proc_sys)
        return rep
    own = scratch is None
    d = tempfile.mkdtemp(prefix="gate-doctor.") if own else scratch
    try:
        rep["overlay"] = probe_overlay(d, bwrap=bwrap)
    finally:
        if own:
            remove_tree(d)
    return rep


def doctor_lines(rep):
    """The `expected:` lines of make doctor: namespaces that cannot be made, overlays that cannot be made."""
    out = []
    if not rep["bwrap"]:
        elsewhere = shutil.which("bwrap")
        if elsewhere:
            out.append("expected: bwrap is at %s, outside /usr/bin and /bin where qargi gate looks for it; QARGI_BWRAP=%s names it, else the gate "
                       "refuses every profile but none" % (elsewhere, elsewhere))
        return out
    ok, why = rep["namespaces"]
    if not ok:
        hint = "; " + "; ".join(rep["hints"]) if rep["hints"] else ""
        out.append("expected: bwrap cannot make the step sandbox's namespaces here (probe: %s)%s; qargi gate refuses every profile but none" % (why, hint))
    elif rep["overlay"] and not rep["overlay"][0]:
        out.append("expected: bwrap cannot overlay here (probe: %s); qargi gate refuses a profile with an overlay bind" % rep["overlay"][1])
    return out


def main(argv):
    if argv == ["doctor"]:
        for line in doctor_lines(host_report()):
            print(line)
        return 0
    print("usage: gate_sandbox.py doctor", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
