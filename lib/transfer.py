#!/usr/bin/env python3
"""qargi export / qargi import: move a project's qargi setup between machines, or keep a copy.

  transfer.py export [--project P[,P]] [--only LIST] [--out FILE] [--no-encrypt | --password-file F]
  transfer.py import FILE [--project P[,P]] [--only LIST] [--mode merge|overwrite|replace] [--password-file F] [--dry-run]

An archive is a gzip tar holding manifest.json (what is inside, with a sha256 of every file) and one folder per
component. With a password the whole archive is encrypted by gpg (symmetric AES-256, the passphrase goes over a pipe,
never into an argument). Import reads the archive as untrusted data: names are checked, everything is extracted into
memory, hashes must match, and nothing is written before the plan has been shown and you have said yes.
"""
import contextlib, datetime, getpass, hashlib, io, json, os, re, shutil, subprocess, sys, tarfile, termios, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gated_answers as GA  # noqa: E402  the answers of the attribution rule and what weakens it
import attach  # noqa: E402  what an address of a repository may hold
import answers_lock  # noqa: E402  the lock of the stored answers of a project (the one helper of the Python writers)
import prefs  # noqa: E402  the owner's lasting rules: what of them an archive may bring
import paths as P  # noqa: E402  where the data lives
import project_profile  # noqa: E402  repo_name: the one name of a project's profile
import procenv as PE  # noqa: E402  the locked append to the audit log
import refusal  # noqa: E402  the catalogue of refusals (lib/refusals.json): project-id-change and project-id-taken

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORMAT = 1
MAX_ARCHIVE = 256 * 1024 * 1024
CONF = P.conf()
STATE = P.state()
TTY_IN = os.environ.get("QARGI_TTY_IN", "/dev/tty")
TTY_OUT = os.environ.get("QARGI_TTY_OUT", "/dev/tty")

# component -> (archive folder, what it holds, selected by default)
COMPONENTS = {
    "config": ("config", "project answers, the instance registry, profiles and the skill and tool library", True),
    "definitions": ("definitions", "the cloud agents, deployments and environment as they are now (read from the cloud, secrets removed)", True),
    "memories": ("memories", "every note of the memory and reference stores (read from the cloud)", True),
    "state": ("state", "the session tracker and the audit log", False),
    "credentials": ("credentials", "token files (an archive that holds them must be encrypted)", False),
}
ORDER = list(COMPONENTS)
# One name inside a folder of the archive. A leading dot is allowed (the library's .pack.json records and the lock files are
# written that way), "." and ".." are not. valid_item() below is the one rule for a name: the reader applies it to what it
# reads, and the export applies it to what it writes.
SAFE = re.compile(r"^(?!\.\.?$)[A-Za-z0-9_.][A-Za-z0-9._@+=-]*$")
PROJECT = re.compile(r"^[a-z][a-z0-9]{0,23}$")
SECRET_KEY = re.compile(r"token|secret|password|authorization|credential", re.I)
MODES = ("merge", "overwrite", "replace")
MODE_TEXT = {"merge": "add what is missing, keep everything that exists",
             "overwrite": "add what is missing and replace what differs, keep the rest",
             "replace": "make it match the archive: also removes what the archive does not hold (after a backup)"}


def F(name):
    """An option of an external tool (ant, gpg), spelled out here so it is not mistaken for one of qargi's own."""
    return "--" + name


def value_of(args, i, verb):
    """The value of the option args[i]: a usage error (exit 2) when the option is the last word and has none."""
    if i + 1 >= len(args):
        die("%s needs a value (qargi help %s)" % (args[i], verb), 2)
    return args[i + 1]


class Stop(Exception):
    pass


def die(msg, code=1):
    print("qargi: " + msg, file=sys.stderr)
    raise SystemExit(code)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def version():
    try:
        with open(os.path.join(ROOT, "VERSION")) as f:
            return f.read().strip()
    except OSError:
        return "0"


# --- terminal ------------------------------------------------------------------------------------------------------
_tin = _tout = None


def tty():
    global _tin, _tout
    if _tin is None:
        try:
            _tin, _tout = open(TTY_IN), open(TTY_OUT, "w")
        except OSError:
            _tin = _tout = False
    return _tin, _tout


def interactive():
    return bool(tty()[0])


def ask(prompt, default=""):
    tin, tout = tty()
    if not tin:
        die("this needs a terminal: run it in a terminal (from Claude Code: ! qargi ...), or give every answer as an option")
    tout.write(prompt + (" [%s] " % default if default else " "))
    tout.flush()
    line = tin.readline()
    if line == "":
        raise Stop("no answer")
    return line.strip() or default


def ask_hidden(prompt):
    tin, tout = tty()
    if not tin:
        die("a password is needed: run it in a terminal or give --password-file")
    tout.write(prompt + " ")
    tout.flush()
    if tin.isatty():
        fd = tin.fileno()
        old = termios.tcgetattr(fd)
        new = termios.tcgetattr(fd)
        new[3] &= ~termios.ECHO
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, new)
            line = tin.readline()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            tout.write("\n")
    else:
        line = tin.readline()
    if line == "":
        raise Stop("no answer")
    return line.rstrip("\r\n")


def confirm(prompt):
    return ask(prompt + " [y/N]").lower() in ("y", "yes")


def pick(items, prompt, default):
    """Ask for a comma separated list of the given names or numbers; Enter takes the default list."""
    got = ask(prompt, ",".join(default))
    chosen = []
    for w in [x.strip() for x in got.replace(" ", ",").split(",") if x.strip()]:
        n = items[int(w) - 1] if w.isdigit() and 0 < int(w) <= len(items) else w
        if n not in items:
            die("'%s' is not one of: %s" % (w, ", ".join(items)))
        if n not in chosen:
            chosen.append(n)
    return chosen


def audit(verb, detail, approved=""):
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    line = json.dumps({"ts": now(), "verb": verb, "detail": detail, "asked": "", "approved": approved, "nested": False}) + "\n"
    PE.append_locked(os.path.join(STATE, "audit.log"), line.encode())


# --- files and the cloud -------------------------------------------------------------------------------------------
def read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def write_file(path, data, mode=0o600):
    """Replace path with data whole: a temporary file beside it, written, flushed and synced, then renamed over path. A step that fails (a full disk, a
    file size limit) removes the temporary file and raises, so path is as it was."""
    d = os.path.dirname(path) or "."
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = "%s.tmp%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def jload(path, default):
    raw = read(path)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def jdump(obj):
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def ant(args, stdin=None):
    """Run the ant CLI; returns (returncode, stdout). stdin is None (closed) unless given."""
    try:
        r = subprocess.run(["ant"] + args, input=stdin if stdin is not None else b"", capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return r.returncode, r.stdout.decode("utf-8", "replace")


def ant_json(args):
    rc, out = ant(args)
    if rc != 0:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def scrub(obj, counter):
    """Remove the values of keys that look like secrets (a name is kept, a value never)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if SECRET_KEY.search(k) and v not in (None, "", False, [], {}) and not isinstance(v, (dict, list)):
                out[k] = "<removed>"
                counter[0] += 1
            else:
                out[k] = scrub(v, counter)
        return out
    if isinstance(obj, list):
        return [scrub(v, counter) for v in obj]
    return obj


def project_files():
    d = os.path.join(CONF, "projects")
    return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json") and PROJECT.match(f[:-5])) if os.path.isdir(d) else []


def project_answers(p):
    return jload(os.path.join(CONF, "projects", p + ".json"), {})


def stores_of(answers):
    m = answers.get("memory") or {}
    return {"memory": m.get("memory_store") or "", "reference": m.get("reference_store") or ""}


def profile_owner(fname, projects):
    """The project whose profile the file CONF/profiles/FNAME is: the one whose repository name (lib/project_profile.py repo_name, the name
    qargi local prepare looks a run's profile up by) is the file's stem; None when no project of the list has it."""
    stem = fname.rsplit(".", 1)[0]
    for p in projects:
        name = project_profile.repo_name(project_answers(p))
        if name and stem == name:
            return p
    return None


# --- what a component holds ----------------------------------------------------------------------------------------
def store_notes(store):
    """{path: bytes} of every note of a memory store, or None when it cannot be read."""
    rc, out = ant(["beta:memory-stores:memories", "list", F("memory-store-id"), store, F("path-prefix"), "/", F("view"), "full", F("max-items"), "-1"])
    if rc != 0:
        return None
    notes, dec, i = {}, json.JSONDecoder(), 0
    while True:   # ant prints the notes as a stream of JSON values (pretty-printed, or one per line)
        while i < len(out) and out[i] in " \t\r\n,[]":
            i += 1
        if i >= len(out):
            break
        try:
            m, i = dec.raw_decode(out, i)
        except ValueError:
            break
        if isinstance(m, dict) and "path" in m:
            notes[m["path"]] = (m.get("content") or "").encode()
            notes.setdefault("\0id", {})[m["path"]] = m.get("id")
    return notes


PACK_TMP = re.compile(r"\.tmp\.[0-9]+\Z")


def pack_internal(rel):
    """True for a path of the pack library (relative to CONF/packs) that is the library's transaction, not a pack: the lock .lock, the journal
    .txn/ with its intents and the generations staged in it, and a record's temporary file (NAME.tmp.PID). None of them is exported or restored:
    a staged record carries no restored mark, and recovery on the machine that restores it could publish it as if its origin were confirmed."""
    parts = rel.replace(os.sep, "/").split("/")
    return rel == ".lock" or parts[0] == ".txn" or bool(PACK_TMP.search(parts[-1]))


SEED_ONLY = ("media", "generators")


def pack_seed_only(rel):
    """True for a path of the pack library (relative to CONF/packs) under media/ or generators/. A medium or a generator enters a library only
    through the seed of the shipped packs (docs/skills-tools-and-memory/media.md and generators.md), which approves the content qargi ships. None
    of them is exported, restored or removed by an import: an archive's .pack.json would bring one in already approved, and a medium decides which
    spec fields leave the machine (render.request, egress.allowed)."""
    return rel.replace(os.sep, "/").split("/")[0] in SEED_ONLY


@contextlib.contextmanager
def library_locked(pk, lock):
    """With lock, the pack library at pk held under its lock (lib/packs_txn.py Library.lock: the exclusive CONF/packs/.lock, then the transaction a
    stopped verb left completed or rolled back) while the body reads it: an export takes one published generation of every pack, never a pack
    half replaced. Without lock, or with no library, nothing is taken."""
    if not lock or not os.path.isdir(pk) or os.path.islink(pk):
        yield
        return
    import packs_txn as T
    lib = None
    try:
        lib = T.Library(pk, STATE, CONF)
        lib.lock()
    except T.Stop:
        if lib is not None:
            lib.unlock()
        die("the pack library %s could not be locked and brought to one published generation (see above); nothing was written" % pk)
    try:
        yield
    finally:
        lib.unlock()


def gather_local(comp, projects, lock=False):
    """{archive path: (bytes, project or None)} of the local items of a component for the given projects. lock (the export): the pack library is read
    under its lock. Its transaction internals (pack_internal) and its media and generators (pack_seed_only) are never gathered; the export notes
    the media and generators it left out."""
    out, warn = {}, []
    if comp == "config":
        for p in projects:
            raw = read(os.path.join(CONF, "projects", p + ".json"))
            if raw is not None:
                out["config/projects/%s.json" % p] = (raw, p)
        for p in [None] + list(projects) if lock else []:       # the owner's rules: only the export gathers them, the import has a way of its own (RULES_PATH)
            raw = read(prefs.file_of(p))
            if raw is not None:
                out["config/preferences/projects/%s.json" % p if p else "config/preferences/person.json"] = (raw, p)
        inst = jload(os.path.join(CONF, "instances.json"), {})
        for name, v in sorted(inst.items()):
            if name.split("-")[0] in projects:
                out["config/instances/%s.json" % name] = (jdump(v), name.split("-")[0])
        pdir = os.path.join(CONF, "profiles")
        for f in sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []:
            owner = profile_owner(f, projects)
            if owner and os.path.isfile(os.path.join(pdir, f)):
                out["config/profiles/" + f] = (read(os.path.join(pdir, f)), owner)
        pk = os.path.join(CONF, "packs")
        with library_locked(pk, lock):
            seed_only = []   # the media and generators of the library, named in a note
            for d in SEED_ONLY:
                sub = os.path.join(pk, d)
                if os.path.isdir(sub) and not os.path.islink(sub):
                    seed_only += ["%s/%s" % (d, n) for n in sorted(os.listdir(sub))]
            for dp, ds, fs in os.walk(pk):
                ds[:] = [d for d in ds if not pack_internal(os.path.relpath(os.path.join(dp, d), pk)) and not pack_seed_only(os.path.relpath(os.path.join(dp, d), pk))]
                for f in sorted(fs):
                    full = os.path.join(dp, f)
                    if pack_internal(os.path.relpath(full, pk)) or pack_seed_only(os.path.relpath(full, pk)):
                        continue
                    if os.path.isfile(full) and not os.path.islink(full):
                        out["config/packs/" + os.path.relpath(full, pk)] = (read(full), None, bool(os.stat(full).st_mode & 0o100))
                    elif os.path.islink(full):
                        warn.append("%s is a symbolic link: left out of the archive" % full)
            if seed_only:
                warn.append("%d medium and generator pack(s) of the library (%s) are left out of the archive: a medium or a generator enters a "
                            "library only through qargi packs seed" % (len(seed_only), ", ".join(seed_only[:5]) + (", ..." if len(seed_only) > 5 else "")))
    elif comp == "definitions":
        inst = jload(os.path.join(CONF, "instances.json"), {})
        for name, v in sorted(inst.items()):
            if name.split("-")[0] not in projects or v.get("location") != "cloud":
                continue
            ids = {"agent": ("beta:agents", F("agent-id"), (v.get("agent") or {}).get("id")),
                   "deployment": ("beta:deployments", F("deployment-id"), v.get("deployment_id")),
                   "environment": ("beta:environments", F("environment-id"), v.get("environment_id"))}
            removed = [0]
            for kind, (cmd, flag, rid) in ids.items():
                if not rid:
                    continue
                data = ant_json([cmd, "retrieve", flag, rid])
                if data is None:
                    warn.append("could not read the %s of %s from the cloud (is ant logged in?)" % (kind, name))
                    continue
                out["definitions/%s/%s.json" % (name, kind)] = (jdump(scrub(data, removed)), name.split("-")[0])
            if removed[0]:
                warn.append("%s: %d secret value(s) removed from the definitions" % (name, removed[0]))
    elif comp == "memories":
        for p in projects:
            for kind, store in stores_of(project_answers(p)).items():
                if not store:
                    continue
                notes = store_notes(store)
                if notes is None:
                    warn.append("could not read the %s store of %s (%s)" % (kind, p, store))
                    continue
                for path, data in notes.items():
                    if path == "\0id":
                        continue
                    if not safe_name(path.lstrip("/")):
                        warn.append("the note %r of the %s store of %s has a name the reader would refuse: left out" % (path[:80], kind, p))
                        continue
                    out["memories/%s/%s/%s" % (p, kind, path.lstrip("/"))] = (data, p)
    elif comp == "state":
        sess = jload(os.path.join(STATE, "sessions.json"), {})
        for sid, v in sorted(sess.items()):
            if str(v.get("instance", "")).split("-")[0] in projects or not v.get("instance"):
                out["state/sessions/%s.json" % sid] = (jdump(v), str(v.get("instance", "-")).split("-")[0] or None)
        raw = read(os.path.join(STATE, "audit.log"))
        if raw is not None:
            out["state/audit.log"] = (raw, None)
    elif comp == "credentials":
        cdir = os.path.join(CONF, "credentials")
        for f in sorted(os.listdir(cdir)) if os.path.isdir(cdir) else []:
            full = os.path.join(cdir, f)
            if os.path.isfile(full) and f.split("-")[0] in projects:
                out["credentials/" + f] = (read(full), f.split("-")[0])
    return out, warn


# --- encryption ----------------------------------------------------------------------------------------------------
def gpg(args, data, password):
    if not shutil.which("gpg"):
        die("encryption needs gpg (install gnupg), or leave the password empty")
    r, w = os.pipe()
    os.write(w, (password + "\n").encode())
    os.close(w)
    try:
        p = subprocess.run(["gpg", F("batch"), F("yes"), F("quiet"), F("pinentry-mode"), "loopback", F("passphrase-fd"), str(r)] + args,
                           input=data, capture_output=True, pass_fds=(r,))
    finally:
        os.close(r)
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def encrypt(data, password):
    rc, out, err = gpg([F("symmetric"), F("cipher-algo"), "AES256", "--s2k-mode", "3", "--s2k-digest-algo", "SHA512", "--s2k-count", "65011712", "-o", "-"], data, password)
    if rc != 0:
        die("encryption failed" + (": " + err.strip().splitlines()[-1] if err.strip() else ""))
    return out


def is_encrypted(head):
    return not head.startswith(b"\x1f\x8b")


# --- export --------------------------------------------------------------------------------------------------------
def is_exec(item):
    """True when an item (data, project[, executable]) is a file whose owner may execute it: only the library's files carry the bit."""
    return len(item) > 2 and bool(item[2])


def build_archive(items, comps, projects):
    manifest = {"format": FORMAT, "qargi": version(), "created": now(), "projects": projects, "components": {}, "files": {}}
    for comp in comps:
        manifest["components"][comp] = sum(1 for k in items if k.startswith(COMPONENTS[comp][0] + "/"))
    for path, item in items.items():
        data, proj = item[0], item[1]
        manifest["files"][path] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "project": proj, "mode": "0700" if is_exec(item) else "0600"}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        def add(name, data, mode=0o600):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode, ti.mtime = len(data), mode, int(time.time())
            tf.addfile(ti, io.BytesIO(data))
        add("manifest.json", jdump(manifest))
        for path in sorted(items):
            add(path, items[path][0], 0o700 if is_exec(items[path]) else 0o600)
    return buf.getvalue(), manifest


def parse_list(text, allowed, what):
    got = [x for x in re.split(r"[,\s]+", text) if x]
    for g in got:
        if g not in allowed:
            die("unknown %s '%s'; choose from: %s" % (what, g, ", ".join(allowed)))
    return got


def cmd_export(args):
    projects_arg = only = out = pwfile = None
    noenc = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == F("project"): projects_arg = value_of(args, i, "export"); i += 2
        elif a == F("only"): only = value_of(args, i, "export"); i += 2
        elif a == F("out"): out = value_of(args, i, "export"); i += 2
        elif a == F("password-file"): pwfile = value_of(args, i, "export"); i += 2
        elif a == F("no-encrypt"): noenc = True; i += 1
        else: die("unknown option %s (qargi help export)" % a, 2)
    allp = project_files()
    if not allp:
        die("no project is stored yet: qargi help project")
    if projects_arg:
        projects = parse_list(projects_arg, allp, "project")
    elif len(allp) == 1 or not interactive():
        projects = allp
    else:
        tty()[1].write("Projects: %s\n" % ", ".join(allp))
        projects = pick(allp, "Which projects?", allp)
    if only:
        comps = parse_list(only, ORDER, "component")
    elif interactive():
        tout = tty()[1]
        tout.write("\nWhat to export:\n")
        for n, c in enumerate(ORDER, 1):
            tout.write("  %d) %-12s %s\n" % (n, c, COMPONENTS[c][1]))
        comps = pick(ORDER, "Which components? (numbers or names, comma separated)", [c for c in ORDER if COMPONENTS[c][2]])
    else:
        die("say what to export: --only %s" % ",".join(ORDER))
    if not comps:
        die("nothing selected")
    # password
    password = ""
    if pwfile:
        raw = read(pwfile)
        if raw is None: die("cannot read %s" % pwfile)
        password = raw.decode().rstrip("\r\n")
        if not password: die("%s is empty" % pwfile)
    elif noenc:
        password = ""
    elif not interactive():
        die("say how to protect the archive: --password-file FILE, or --no-encrypt")
    else:
        while True:
            password = ask_hidden("Password to encrypt the archive (empty = none):")
            if not password:
                break
            if ask_hidden("Again:") == password:
                break
            print("The two did not match.", file=sys.stderr)
    if "credentials" in comps and not password:
        die("the credentials component holds tokens: give a password (or leave the component out)")
    # gather
    items, warns = {}, []
    for comp in comps:
        got, w = gather_local(comp, projects, lock=True)
        items.update(got)
        warns += w
    if not items:
        die("nothing to export for %s in %s" % (", ".join(projects), ", ".join(comps)))
    bad = sorted(k for k in items if not valid_item(k))
    if bad:   # the rule the reader applies: an archive it would refuse is not written
        die("the reader would refuse %d name(s) in this archive, e.g. %r: rename the file (a name uses letters, digits and . _ @ + = -), or leave its part out with --only" % (len(bad), bad[0][:80]))
    data, manifest = build_archive(items, comps, projects)
    if len(data) > MAX_ARCHIVE:
        die("the archive would be larger than %d MB" % (MAX_ARCHIVE >> 20))
    if password:
        data = encrypt(data, password)
    name = out or "qargi-export-%s.tar.gz%s" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"), ".gpg" if password else "")
    if os.path.exists(name):
        die("%s exists: give another --out" % name)
    write_file(name, data, 0o600)
    for w in warns:
        print("note: " + w, file=sys.stderr)
    print("Wrote %s (%d bytes, %s)" % (name, len(data), "encrypted with the password" if password else "NOT encrypted"))
    for comp in comps:
        print("  %-12s %d file(s)" % (comp, manifest["components"][comp]))
    audit("export", "%s -> %s%s" % (",".join(comps), os.path.basename(name), " (encrypted)" if password else ""))
    return 0


# --- import --------------------------------------------------------------------------------------------------------
def load_archive(path, pwfile):
    raw = read(path)
    if raw is None:
        die("cannot read %s" % path)
    if len(raw) > MAX_ARCHIVE:
        die("%s is larger than %d MB" % (path, MAX_ARCHIVE >> 20))
    if is_encrypted(raw[:16]):
        if pwfile:
            pw = read(pwfile)
            if pw is None: die("cannot read %s" % pwfile)
            rc, data, err = gpg(["-d", "-o", "-"], raw, pw.decode().rstrip("\r\n"))
            if rc != 0: die("the password does not open %s" % path)
        else:
            for attempt in range(3):
                rc, data, err = gpg(["-d", "-o", "-"], raw, ask_hidden("Password for %s:" % os.path.basename(path)))
                if rc == 0:
                    break
                print("That password does not open it.", file=sys.stderr)
            else:
                die("giving up after three tries")
        raw = data
    return read_tar(raw)


def safe_name(name):
    parts = name.split("/")
    return bool(name) and not name.startswith("/") and all(p not in ("", ".", "..") and "\0" not in p for p in parts)


def read_tar(raw):
    files, total = {}, 0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
            for ti in tf:
                if not ti.isreg() or not safe_name(ti.name):
                    die("the archive holds an entry that is not a plain file with a plain name (%r): refusing it" % ti.name[:80])
                if ti.name != "manifest.json" and ti.name.split("/")[0] not in {c[0] for c in COMPONENTS.values()}:
                    die("the archive holds a file outside the known folders (%r): refusing it" % ti.name[:80])
                total += ti.size
                if total > MAX_ARCHIVE:
                    die("the archive unpacks to more than %d MB: refusing it" % (MAX_ARCHIVE >> 20))
                files[ti.name] = tf.extractfile(ti).read()
    except (tarfile.TarError, OSError, EOFError) as e:
        die("this is not a qargi archive (%s)" % e)
    if "manifest.json" not in files:
        die("this is not a qargi archive: no manifest.json")
    try:
        manifest = json.loads(files.pop("manifest.json"))
    except ValueError:
        die("the manifest is not valid JSON")
    if manifest.get("format") != FORMAT:
        die("this archive is format %s; this qargi reads format %d (update qargi)" % (manifest.get("format"), FORMAT))
    listed = manifest.get("files") or {}
    if set(listed) != set(files):
        die("the archive and its manifest disagree about the files: refusing it")
    for p, data in files.items():
        if hashlib.sha256(data).hexdigest() != listed[p].get("sha256"):
            die("%s does not match its checksum: the archive is damaged or was changed" % p)
    out = {}
    for p in files:
        mode = listed[p].get("mode")
        if mode is None:
            die("%s has no mode in the manifest: refusing the archive" % p)
        if not isinstance(mode, str) or not re.fullmatch(r"0[67]00", mode):
            die("%s has a mode that is not valid (%r): refusing the archive" % (p, str(mode)[:20]))
        out[p] = (files[p], listed[p].get("project"), mode == "0700" and p.startswith("config/packs/"))
    return out, manifest


def comp_of(path):
    folder = path.split("/")[0]
    return next(c for c, v in COMPONENTS.items() if v[0] == folder)


RULES_PATH = re.compile(r"config/preferences/(?:person|projects/([a-z][a-z0-9]{0,23}))\.json")   # the owner's rules (lib/prefs.py), which no mode writes as a file


def valid_item(path):
    rest = path.split("/", 1)[1] if "/" in path else ""
    comp = comp_of(path)
    parts = rest.split("/")
    if comp in ("config", "definitions", "state", "credentials"):
        if not all(SAFE.match(p) for p in parts):
            return False
    if comp == "config":
        if parts[0] == "projects": return len(parts) == 2 and parts[1].endswith(".json") and bool(PROJECT.match(parts[1][:-5]))
        if parts[0] == "preferences": return bool(RULES_PATH.fullmatch(path))
        if parts[0] == "instances": return len(parts) == 2 and parts[1].endswith(".json")
        return parts[0] in ("profiles", "packs") and len(parts) >= 2
    if comp == "definitions": return len(parts) == 2 and parts[1].split(".")[0] in ("agent", "deployment", "environment")
    if comp == "state": return rest == "audit.log" or (len(parts) == 2 and parts[0] == "sessions" and parts[1].endswith(".json"))
    if comp == "credentials": return len(parts) == 1
    if comp == "memories": return len(parts) >= 3 and parts[1] in ("memory", "reference") and bool(PROJECT.match(parts[0])) and safe_name(rest)
    return False


def local_scope(comp, projects, archive_items):
    """What exists locally for the same projects, to compare with and to find what 'replace' would remove."""
    got, _ = gather_local(comp, projects) if comp != "definitions" else (read_definitions(projects), [])
    if comp == "config":   # the library is global: compare only when the archive carries one
        if not any(k.startswith("config/packs/") for k in archive_items):
            got = {k: v for k, v in got.items() if not k.startswith("config/packs/")}
    return got


def read_definitions(projects):
    out = {}
    base = os.path.join(STATE, "definitions")
    for inst in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if inst.split("-")[0] in projects:
            for f in sorted(os.listdir(os.path.join(base, inst))):
                out["definitions/%s/%s" % (inst, f)] = (read(os.path.join(base, inst, f)), inst.split("-")[0])
    return out


PACK_RECORD = re.compile(r"config/packs/(?:skills/[^/]+/\.pack\.json|tools/[^/]+\.pack\.json)\Z")


def mark_restored(archive):
    """The archive with the origin of every pack record in it marked restored (origin.restored true, the rest kept as written): an origin that
    came back from an archive was confirmed by nobody here, so lib/packs_txn.py takes it for restored, and `update` and `outdated --online`
    contact nothing for it until `update --set-origin` writes a confirmed one. A record with no origin (unknown already) or one that does not
    parse is kept as it is. Returns (archive, the record paths marked)."""
    out, marked = dict(archive), []
    for k, v in archive.items():
        if not PACK_RECORD.match(k):
            continue
        try:
            d = json.loads(v[0].decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("origin"), dict):
            continue
        marked.append(k)
        if d["origin"].get("restored") is not True:
            d["origin"]["restored"] = True
            out[k] = ((json.dumps(d, indent=2) + "\n").encode(),) + tuple(v[1:])
    return out, marked


def record_doc(path, data):
    """The pack record PATH of the archive (its bytes DATA) as a dict. A record that is not one JSON object refuses the archive before anything
    is written: the library reads a record with a second parser where the first fails (lib/packs_check.py approved_from asks jq), so a record this
    reader cannot see into could still hold an approval the library would take."""
    try:
        d = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        d = None
    if not isinstance(d, dict):
        die("%s is not one JSON object: a pack record the import cannot read could carry an approval; refusing the archive, nothing was written" % path[:120])
    return d


def withhold_approvals(archive):
    """The archive with the approval taken out of every skill and tool record in it (the record's sha256, which `check`, provisioning, packs load
    and the cloud render compare with the content), the rest kept as written. An approval in an archive was made on another machine, or by whoever
    wrote the archive: an imported pack is unapproved here (library-unapproved) until the owner reviews it and approves it on this machine with
    `qargi skill|tool seal NAME` (a plan token and the owner's words). The one approval kept is the one this machine holds already: the stored record
    of the same pack carries the same sha256, so the content it covers is content approved here. A provider pack's record loses its seal the same
    way (unseal_provider). Returns (archive, the record paths whose approval or seal was withheld)."""
    out, withheld = dict(archive), []
    for k, v in archive.items():
        if PROVIDER_RECORD.match(k):
            d, changed, seal = unseal_provider(k, v[0])
            if changed:
                out[k] = ((json.dumps(d, indent=2) + "\n").encode(),) + tuple(v[1:])
            if seal:
                withheld.append(k)
            continue
        if not PACK_RECORD.match(k):
            continue
        d = record_doc(k, v[0])
        if "sha256" not in d:
            continue
        stored = jload(os.path.join(CONF, k[len("config/"):]), None)
        mine = stored.get("sha256") if isinstance(stored, dict) else None
        if isinstance(mine, str) and mine and d["sha256"] == mine:
            continue
        del d["sha256"]
        withheld.append(k)
        out[k] = ((json.dumps(d, indent=2) + "\n").encode(),) + tuple(v[1:])
    return out, withheld


NAMED_KINDS = {"skills": "skill", "tools": "tool", "media": "medium", "generators": "generator"}   # the library's folders whose names share one namespace


def library_item(sub, name):
    """The path in this machine's library of the pack NAME of the folder SUB (lib/packs_check.py item_path): a tool is NAME.json, the others a directory."""
    return os.path.join(CONF, "packs", sub, name + ".json" if sub == "tools" else name)


def archive_pack_names(archive):
    """{(folder, name)} of the skills and tools the archive's config part holds: config/packs/skills/NAME/... and config/packs/tools/NAME.json or
    NAME.pack.json (a record alone names its pack too)."""
    names = set()
    for k in archive:
        parts = k.split("/")
        if len(parts) < 4 or parts[:2] != ["config", "packs"]:
            continue
        if parts[2] == "skills":
            names.add(("skills", parts[3]))
        elif parts[2] == "tools" and len(parts) == 4:
            for suf in (".pack.json", ".json"):
                if parts[3].endswith(suf) and len(parts[3]) > len(suf):
                    names.add(("tools", parts[3][:-len(suf)]))
                    break
    return names


def name_clashes(archive):
    """The clashes of the archive's skill and tool names with the other kinds (lib/packs_txn.py taken: a name is unique across skills, tools,
    media and generators): ["the archive's skill X and the tool X of this library", ...]. A name the archive holds under two kinds clashes too."""
    held = archive_pack_names(archive)
    out = []
    for sub, name in sorted(held):
        for other in NAMED_KINDS:
            if other == sub:
                continue
            if (other, name) in held:
                if sub < other:
                    out.append("the archive's %s %s and its %s %s" % (NAMED_KINDS[sub], name, NAMED_KINDS[other], name))
            elif os.path.lexists(library_item(other, name)):
                out.append("the archive's %s %s and the %s %s of this library" % (NAMED_KINDS[sub], name, NAMED_KINDS[other], name))
    return out


def refuse_clashes(archive):
    """Stops the import, before anything is written, when the archive would put a skill or a tool in the library under a name another kind holds."""
    clashes = name_clashes(archive)
    if clashes:
        die("a pack name is unique across skills, tools, media and generators, and this archive would break that: %s%s. Nothing was imported; "
            "remove or rename one of each pair first (qargi skill|tool remove NAME), or leave the config part out with --only"
            % ("; ".join(clashes[:5]), "; and %d more" % (len(clashes) - 5) if len(clashes) > 5 else ""))


PROVIDER_RECORD = re.compile(r"config/packs/providers/[^/]+/\.pack\.json\Z")
SEAL_FIELDS = ("sealed", "sha256", "approved", "executables")   # what `qargi provider seal` writes into the record of a provider, catalog or extension pack


def unseal_provider(path, data):
    """(record, changed, withheld) for the record PATH of a provider pack (a runtime, a catalog or an extension under packs/providers/NAME/) in the archive.
    Its seal (SEAL_FIELDS: sealed, the content hash, the approval's words and the hashes of its executables) was made elsewhere: lib/provider.py
    uses a library pack only while seal_state calls it sealed, runs its executables only from a sealed copy, and binds every verification record to
    the sealed hash, so an imported seal would put the pack in use on arrival wherever a project names it. The record comes in unsealed (sealed
    false, as `provider new` leaves one), and the pack is Drift (not used) until `qargi provider seal NAME` with its plan token and the owner's words.
    The one seal kept is the one this machine holds already for the same content: the stored record is sealed with the same sha256, and its seal
    fields, not the archive's, are kept."""
    d = record_doc(path, data)
    stored = jload(os.path.join(CONF, path[len("config/"):]), None)
    new = {k: v for k, v in d.items() if k not in SEAL_FIELDS}
    sealed = d.get("sealed") is not False and isinstance(d.get("sha256"), str)     # sealed as lib/provider.py seal_state reads a record
    if (sealed and isinstance(stored, dict) and stored.get("sealed") is not False and isinstance(stored.get("sha256"), str)
            and stored["sha256"] == d["sha256"]):
        new.update({k: stored[k] for k in SEAL_FIELDS if k in stored})
        return new, new != d, False
    new["sealed"] = False
    return new, new != d, sealed


ACCEPTED = "config/packs/accepted.json"   # the owner's acceptances of skills qargi does not manage (lib/packs_audit.py store, `qargi skill accept`)


def withhold_acceptances(archive):
    """The archive with every acceptance of its accepted.json withheld that this machine does not hold already. An acceptance (`qargi skill accept
    PROJECT NAME`, a plan token and the owner's words) makes a skill a session loads, which qargi does not manage, count as the owner's
    (lib/packs_audit.py: accepted, never a finding) for the content hash it records; one in an archive was made on another machine, or by whoever
    wrote the archive. The one kept is the one this machine holds: the stored accepted.json has a record in the same table (user, or the same
    project) under the same key, for the same resource and provider, with the same sha256; the stored record, not the archive's, is written. The
    file is rewritten only when something is withheld or differs from the stored record; it is refused, before anything is written, when it is not
    one JSON object whose user and projects are objects (record_doc). Returns (archive, the number of acceptances withheld)."""
    if ACCEPTED not in archive:
        return archive, 0
    v = archive[ACCEPTED]
    d = record_doc(ACCEPTED, v[0])
    if not isinstance(d.get("user", {}), dict) or not isinstance(d.get("projects", {}), dict):
        die("%s does not hold a user object and a projects object: an acceptance the import cannot read could still count; refusing the archive, "
            "nothing was written" % ACCEPTED)
    stored = jload(os.path.join(CONF, ACCEPTED[len("config/"):]), None)
    stored = stored if isinstance(stored, dict) else {}

    def held(table):
        return table if isinstance(table, dict) else {}

    def keep(theirs, mine):
        """(the records kept, the number withheld) of one table of the archive, against the same table of the stored file."""
        if not isinstance(theirs, dict):
            return {}, 1
        out, n = {}, 0
        for k, r in theirs.items():
            m = mine.get(k)
            if (isinstance(r, dict) and isinstance(m, dict) and isinstance(r.get("sha256"), str) and r["sha256"] and m.get("sha256") == r["sha256"]
                    and m.get("resource") == r.get("resource") and m.get("provider") == r.get("provider")):
                out[k] = m
            else:
                n += 1
        return out, n

    new = {}
    new["user"], withheld = keep(d.get("user", {}), held(stored.get("user")))
    new["projects"] = {}
    for p, table in d.get("projects", {}).items():
        kept, n = keep(table, held(held(stored.get("projects")).get(p)))
        withheld += n
        if kept:
            new["projects"][p] = kept
    if (not withheld and set(d) <= {"user", "projects"} and new["user"] == d.get("user", {})
            and all(new["projects"].get(p, {}) == t for p, t in d.get("projects", {}).items())):
        return archive, 0
    out = dict(archive)
    out[ACCEPTED] = (jdump(new),) + tuple(v[1:])
    return out, withheld


def build_plan(archive, comps, projects, modes):
    """[(path, action, comp)] with action add|change|same|delete|append."""
    plan = []
    for comp in comps:
        mine = {k: v for k, v in archive.items() if comp_of(k) == comp and (v[1] in projects or v[1] is None or comp == "config" and k.startswith("config/packs/"))}
        if comp == "memories":   # memory notes of a project need the project's local stores
            mine = {k: v for k, v in mine.items() if k.split("/")[1] in projects}
        local = local_scope(comp, projects, mine)
        for k in sorted(mine):
            if k == "state/audit.log":
                have = set((local.get(k, (b"", 0))[0] or b"").decode("utf-8", "replace").splitlines())
                new = [l for l in mine[k][0].decode("utf-8", "replace").splitlines() if l not in have]
                plan.append((k, "append" if new else "same", comp))
            elif k not in local:
                plan.append((k, "add", comp))
            elif local[k][0] == mine[k][0] and is_exec(local[k]) == is_exec(mine[k]):
                plan.append((k, "same", comp))
            else:
                plan.append((k, "change" if modes[comp] != "merge" else "keep", comp))
        if modes[comp] == "replace":
            for k in sorted(local):
                if k not in mine and k != "state/audit.log":
                    plan.append((k, "delete", comp))
    return plan


GATED_KEYS = ("models.extensions", "models.accept_no_barrier", "models.accept_no_sandbox", "models.extra_runtimes", "models.run_options", "models.reads_ack",   # provider answers require a plan token and approval
              "models.runtime_exec",    # the program the owner pinned for a runtime's members (provider accept --executable|--clear): compared whole, below
              "ci.not_gates", "methodology_accepted", "review.reject_trailers", "backlog.archive", "backlog.section",   # the lead's answers, which a member's project set is refused
              "render",                 # render.owner (the key that signs the envelopes that authorize spend) and render.broker (the command the lead's gate runs): project set takes a plan token and the owner's words
              "packs.member_skills",    # whether members get the role's skill snapshots: only qargi packs member-skills stores it (lib/gated_answers.py, a plan token and an approval)
              "owner", "grants", "release.tag_sign",   # the owner answers (lib/gated_answers.py OWNER_ANSWERS): project set and unset take a plan token and the owner's words
              "lead.push", "branches.push_features", "branches.push_develop", "branches.develop_deploys",   # the push answers (lib/gated_answers.py PUSH_ANSWERS): a widening in project set or unset takes a plan token and the owner's words
              "push_request",           # REQUEST_HELD, below
              "review.trailer_policy", "repo.long_lived", "upstream",   # with review.reject_trailers the attribution rule (TRAILER_HELD, below)
              "test_command", "gates", "release.test_command")   # the checks (lib/gated_answers.py CHECK_ANSWERS): every change in project set or unset takes a plan token and the owner's words
OWNER_HELD = ("owner", "grants", "release.tag_sign")   # the ones above held to the stored value in both directions (_held_exact): dropping release.tag_sign, or grants.epoch, is the weakening
PIN_HELD = ("models.runtime_exec",)   # held whole the same way: without the pin a member is started with what PATH finds, which is wider than the one approved file
# the push answers, held whole the same way: what is pushed to origin without the owner being asked each time (lead.push.local, cloud, branch_pattern, merge and
# release, branches.push_features, push_develop and develop_deploys). The stored value stays in both directions, also where the archive lacks the key (an absent push_develop is
# true, wider than a stored false), and none stored means none is taken: a new machine gets no grant from an archive, the owner sets it again with words
PUSH_HELD = ("lead.push", "branches.push_features", "branches.push_develop", "branches.develop_deploys")
# held whole too: it names the directory whose files are read as the answers to a push request, and the paths that only the owner sends first
REQUEST_HELD = ("push_request",)
HELD_WHOLE = OWNER_HELD + PIN_HELD + PUSH_HELD + REQUEST_HELD
# The attribution rule (lib/gated_answers.py TRAILER_ANSWERS): while the stored rule is on, weakening it takes a plan token and the owner's words in project set
# and unset, so an archive never does. The stored review.trailer_policy and review.reject_trailers stay as they are, also where the archive lacks them; the
# stored repo.long_lived and upstream stay where the archive's would keep commits out of a finish's reading that are read now. While the stored rule is off, or
# nothing is stored, the archive's review.trailer_policy, repo.long_lived and upstream are taken, and review.reject_trailers is held as before (kept or narrowed)
TRAILER_HELD = ("review.trailer_policy", "review.reject_trailers", "repo.long_lived", "upstream")
# The checks of a project that is stored here are held whole, in both directions: what a whole-suite run runs changes only in project set and unset, with the owner's words. For a
# project that is not stored here the archive's are taken, as the first set-up of the project
CHECK_HELD = GA.CHECK_ANSWERS
PROVIDER_KEYS = tuple(k for k in GATED_KEYS if k.startswith("models."))   # only the provider verbs store these
OWN_VERB_KEYS = {"packs.member_skills": "qargi packs member-skills PROJECT --enable|--disable"}   # the others with a verb of their own, by the verb that stores them
# Not held, from the answers the lead's guard keeps from a member (lib/guard.py EXECUTED_ANSWERS): verify.environment is gated by its approved declaration,
# which lies in the state (lib/suite_env.py approved, STATE/verify-env.json) and never travels, so an imported one that differs is refused by every verify
# (lib/gitflow.sh suite_env_check, verify-env-change-unapproved); release (but release.tag_sign, an owner answer, and release.test_command, both held above), env,
# upstream (but see TRAILER_HELD) and site are the project's own setup, which the lead's project set stores with no plan token and no approval (lib/project.sh set), so an archive
# brings no approval with them that it could fake.


def _gated_narrower(new, old):
    """True when the imported value only keeps or drops entries of the stored one (none stored: an empty value only). An empty list or object
    counts as absent, and so does false (packs.member_skills off, as lib/project.sh reads an absent one). An object keeps its keys with their stored value, except that a list in it (models.extra_runtimes.local) may lose entries too, and so may
    a list in an object of objects (models.run_options.local.RUNTIME); an object of plain values (a record) is kept whole or not at all.
    (lib/project.sh gated_keys_changed asks for the stored list as it is there.)"""
    new = None if new is False or new in (None, [], {}) else new
    old = None if old is False or old in (None, [], {}) else old
    if new is None:
        return True
    if old is None:
        return False
    if isinstance(new, list):
        return isinstance(old, list) and all(i in old for i in new)
    if isinstance(new, dict):
        return isinstance(old, dict) and all(k in old and (old[k] == v or isinstance(v, list) and isinstance(old[k], list) and all(i in old[k] for i in v)
                                                           or isinstance(v, dict) and isinstance(old[k], dict) and all(isinstance(x, str) for x in v.values()) and all(old[k].get(i) == x for i, x in v.items())
                                                           or isinstance(v, dict) and v and all(isinstance(x, (list, dict)) for x in v.values()) and _gated_narrower(v, old[k]))
                                             for k, v in new.items())
    return new == old


def _held_exact(doc, names, held):
    """For a key of HELD_WHOLE (its dotted NAMES): True when the archive's answers DOC hold another value than the stored object HELD (the object that holds
    the key in the stored answers), counting a key one side lacks as a change; DOC then gets the stored value back (an object that holds it made where the
    archive lacks one, or replaces one that is no object) or loses the key when none is stored. Compared as canonical JSON, so true and 1 differ."""
    node = doc
    for n in names[:-1]:
        node = node.get(n) if isinstance(node, dict) else None
    have = isinstance(node, dict) and names[-1] in node
    if have == (names[-1] in held) and (not have or jdump(node[names[-1]]) == jdump(held[names[-1]])):
        return False
    if names[-1] in held:
        node = doc
        for n in names[:-1]:
            if not isinstance(node.get(n), dict):
                node[n] = {}
            node = node[n]
        node[names[-1]] = held[names[-1]]
    else:
        del node[names[-1]]
    return True


def _trailer_hold(doc, stored):
    """The attribution rule over an import: the keys of TRAILER_HELD whose stored value stays in the archive's answers DOC, which get it back, against
    the answers STORED, whose rule is on."""
    weakened = {p for p, _, _, kind in GA.trailer_changed(doc, stored) if kind == "weakened"}
    hit = []
    for key in TRAILER_HELD:
        if key.startswith("review.") or (key if key != "upstream" else "upstream.into") in weakened:
            names = key.split(".")
            held = stored if len(names) == 1 else stored.get(names[0])
            if _held_exact(doc, names, held if isinstance(held, dict) else {}):
                hit.append(key)
    return hit


REPO_PATH = "repo.path"


def rules_hold(project, stored):
    """Whether an import leaves the repository of PROJECT and its stored answers alone: the owner's rules of the project ask more (lib/prefs.py leftover), and a
    session in that repository would no longer read them."""
    got = prefs.leftover(project) if prefs.PROJECT.match(project) and isinstance(stored, dict) and isinstance(stored.get("repo"), dict) and isinstance(stored["repo"].get("path"), str) else None
    return bool(got and got[0])


def gate_answers(archive):
    """The project answers in the archive may not add or change the keys of GATED_KEYS: models.extensions, models.accept_no_barrier, models.accept_no_sandbox, models.extra_runtimes, models.run_options
    and models.reads_ack have verbs with a plan token and an approval (provider enable|disable|accept), and so has packs.member_skills (packs member-skills), the others are answers a member's project set is refused (render, the owner's key and
    the broker the lead's render gate trusts and runs, takes a plan token and the owner's words in project set too), and an archive is untrusted data. Where the file would, the stored value stays (or the key is left out when none is stored).
    The owner answers (OWNER_HELD: owner, grants, release.tag_sign) take a plan token and the owner's words in project set and unset, and narrowing them is no
    safe direction (an absent release.tag_sign is an unsigned release tag): they keep the stored value whatever the archive holds, also where it lacks the key or
    the object that holds it (_held_exact). models.runtime_exec (PIN_HELD: the program, and script, the owner pinned for a runtime's members, stored by provider
    accept --executable or removed by --clear) is held whole the same way: a dropped pin sends the launch back to PATH, which is wider than the approved file.
    So are the push answers (PUSH_HELD: lead.push, branches.push_features, branches.push_develop, branches.develop_deploys), which only qargi project set and unset change, a widening
    with a plan token and the owner's words: an archive brings no grant, and drops none either.
    The attribution rule (TRAILER_HELD) is not weakened by an archive while the stored one is on (_trailer_hold).
    The checks (CHECK_HELD: test_command, gates, release.test_command) of a project stored here stay as they are, also where the archive lacks them; a project that is not stored takes the archive's.
    Returns the paths changed and the keys, for a note."""
    changed = []
    for path in sorted(archive):
        m = re.fullmatch(r"config/projects/([^/]+)\.json", path)
        if not m:
            continue
        try:
            doc = json.loads(archive[path][0])
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        stored = project_answers(m.group(1))
        here = os.path.lexists(os.path.join(CONF, "projects", m.group(1) + ".json"))
        rule = isinstance(stored, dict) and GA.trailer_on(stored)
        hit = _trailer_hold(doc, stored) if rule else []
        for key in GATED_KEYS:
            if key in TRAILER_HELD and (rule or key != "review.reject_trailers"):
                continue
            names = key.split(".")
            node, held = doc, stored if isinstance(stored, dict) else {}
            for n in names[:-1]:                     # the object that holds the key, in the archive and in the stored file
                node = node.get(n) if isinstance(node, dict) else None
                held = held.get(n) if isinstance(held, dict) else None
            held = held if isinstance(held, dict) else {}
            if key in CHECK_HELD:
                if here and _held_exact(doc, names, held):
                    hit.append(key)
                continue
            if key in HELD_WHOLE:                    # both directions, also where the archive lacks the key
                if _held_exact(doc, names, held):
                    hit.append(key)
                continue
            if not isinstance(node, dict) or names[-1] not in node:
                continue
            if not _gated_narrower(node[names[-1]], held.get(names[-1])):
                if names[-1] in held:
                    node[names[-1]] = held[names[-1]]
                else:
                    del node[names[-1]]
                hit.append(key)
        if rules_hold(m.group(1), stored) and _held_exact(doc, ["repo", "path"], stored["repo"]):
            hit.append(REPO_PATH)
        if hit:
            archive[path] = (jdump(doc), archive[path][1])
            changed.append((path, hit))
    return changed


ANSWERS_PATH = re.compile(r"config/projects/([^/]+)\.json")


def trailer_rule_on(path):
    """Is the attribution rule on in the answers stored for the project of the archive's answers file PATH?"""
    m = ANSWERS_PATH.fullmatch(path)
    return m is not None and GA.trailer_on(project_answers(m.group(1)))


_ABSENT = object()


def owned_refs_changes(planned, plan):
    """The lines of the plan that name a change of runs.owned_refs: which changed refs verify and clean accept is the lead's answer, and a file named as changed does
    not say so. Nothing is held back for it: local clean uses an answer of today only while it equals the copy project set recorded (lib/owned_approval.py), and an
    import records none and removes the one there is (withdraw_owned_refs)."""
    def of(doc):
        runs = doc.get("runs") if isinstance(doc, dict) else None
        return runs.get("owned_refs") if isinstance(runs, dict) else None
    lines = []
    for p, a, c in plan:
        m = ANSWERS_PATH.fullmatch(p)
        if c != "config" or not m or a not in ("add", "change", "delete"):
            continue
        try:
            new = of(json.loads(planned[p][0])) if a != "delete" else None
        except ValueError:
            continue
        old = of(project_answers(m.group(1)))
        if (old or None) != (new or None):
            lines.append("runs.owned_refs of project %s: %s -> %s" % (m.group(1), json.dumps(old) if old else "none", json.dumps(new) if new else "none"))
    return lines


def withdraw_owned_refs(applied, plan):
    """Before the answers are stored: removes the approved copy of runs.owned_refs of each project whose answers the plan adds, deletes or changes in what the copy
    stands on (lib/owned_approval.py withdraw), and prints a line for each. When one cannot be removed the import stops with nothing stored."""
    import owned_approval
    for p, a, c in plan:
        m = ANSWERS_PATH.fullmatch(p)
        if c != "config" or not m or a not in ("add", "change", "delete"):
            continue
        raw, new = read(os.path.join(CONF, "projects", m.group(1) + ".json")), None
        try:
            old = json.loads(raw) if raw is not None else None
            new = json.loads(applied[p][0]) if a != "delete" else None
        except ValueError:
            old = None                      # answers that cannot be compared: the copy goes
        try:
            line = owned_approval.withdraw(m.group(1), old, new, STATE)
        except (owned_approval.approved_store.Damaged, OSError) as e:
            die("the approved copy of runs.owned_refs of %s could not be removed (%s); nothing was imported" % (m.group(1), e))
        if line:
            print(line)


def _gated_values(data):
    """The value of each key of GATED_KEYS in the project answers DATA (bytes) as canonical JSON text (so true and 1 differ), None where the key
    is not there; {} when DATA is not one JSON object."""
    try:
        doc = json.loads(data)
    except ValueError:
        return {}
    if not isinstance(doc, dict):
        return {}
    values = {}
    for key in GATED_KEYS + (REPO_PATH,):
        node = doc
        for n in key.split("."):
            node = node.get(n, _ABSENT) if isinstance(node, dict) else _ABSENT
        values[key] = None if node is _ABSENT else json.dumps(node, sort_keys=True)
    return values


def regate_moved(raw, planned, paths):
    """gate_answers again, on the archive's own project answers RAW ({path: item}), against the answers stored now: for each of PATHS whose gated
    keys would now be written otherwise than in PLANNED (the archive as the plan gated it), the path and those keys, [(path, [key])]. Run under the
    locks of the answers, before anything is written: a verb with a plan token and an approval that stored a gated answer after the plan was shown
    (packs member-skills, provider enable|disable|accept) is not undone by an import confirmed against the older value."""
    regated = {p: raw[p] for p in paths if p in raw}
    gate_answers(regated)
    moved = []
    for p in sorted(regated):
        now, then = _gated_values(regated[p][0]), _gated_values(planned[p][0])
        keys = [k for k in GATED_KEYS + (REPO_PATH,) if now.get(k) != then.get(k)]
        if keys:
            moved.append((p, keys))
    return moved


ID_RE = re.compile(r"[0-9a-f]{32}")


def check_ids(archive, comps, projects):
    """The project id of the answers an import would store (qargi project id NAME makes it, and no route changes it). Returns ({path: the entry with the
    id the file must carry}, None), or ({}, (code, pairs, project)) for the refusal that stops the import before anything is written. For each project answers
    file of the archive that the import takes (the config part, the selected projects):
      - an id is stored for the project: an archive file with another is refused (project-id-change), one without takes the stored id;
      - no id is stored (no stored project, or stored answers without one): the archive's id is kept, when it is 32 lower-case hex characters (else
        project-id-change) and no other stored project, and no other project of the archive, holds it (else project-id-taken); a file with no id stays without."""
    changed = {}
    if "config" not in comps:
        return changed, None
    stored = {}
    for n in project_files():
        a = project_answers(n)
        if isinstance(a, dict) and a.get("id") is not None:
            stored[n] = a["id"]
    held = {}
    for path in sorted(archive):
        m = re.fullmatch(r"config/projects/([^/]+)\.json", path)
        if not m or not (archive[path][1] in projects or archive[path][1] is None):
            continue
        n = m.group(1)
        try:
            doc = json.loads(archive[path][0])
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        theirs, mine = doc.get("id"), stored.get(n)
        if mine is not None:
            if theirs is not None and theirs != mine:
                return {}, ("project-id-change", [("name", n), ("why", "differs-from-stored")], n)
            if theirs is None:
                doc["id"] = mine
                changed[path] = (jdump(doc),) + tuple(archive[path][1:])
            held.setdefault(mine, n)
        elif theirs is not None:
            if not (isinstance(theirs, str) and ID_RE.fullmatch(theirs)):
                return {}, ("project-id-change", [("name", n), ("why", "not-an-id")], n)
            other = next((s for s, i in stored.items() if s != n and i == theirs), None) or held.get(theirs)
            if other:
                return {}, ("project-id-taken", [("name", n), ("holder", other)], n)
            held[theirs] = n
    return changed, None


def refuse_id(refused):
    """Prints the refusal check_ids returned; its exit status."""
    code, pairs, project = refused
    if code == "project-id-taken":
        return refusal.refuse("project-id-taken", pairs, verb="import", project=project)
    return refusal.refuse("project-id-change", pairs, verb="import", project=project)


def refuse_addresses(archive, comps, projects):
    """Prints the refusal of an address in the project answers the import takes that project attach would refuse too, and returns its exit status; 0 when there is none."""
    for path in sorted(archive) if "config" in comps else ():
        m = ANSWERS_PATH.fullmatch(path)
        if not m or not (archive[path][1] in projects or archive[path][1] is None):
            continue
        try:
            url = json.loads(archive[path][0])["repo"]["url"]
        except (ValueError, TypeError, KeyError):
            continue
        if not isinstance(url, str):
            continue
        if attach.holds_sign_in(url):
            return refusal.refuse("repo-url-sign-in", [("verb", "import"), ("from", "archive")], verb="import", project=m.group(1))
        if not url.isprintable():
            die("the address of the repository in the answers of project %s holds a line break or another character that is not printable, so it is not shown and nothing was imported. "
                "Correct it where the archive was made and export again, or name the other projects with --project" % m.group(1))
    return 0


def lock_answers(stack, names):
    """Takes the machine-wide lock of an import (lib/answers_lock.py import_held), then the lock of the answers of each project (the lock of lib/project.sh
    answers_lock) in name order, on the ExitStack stack: the locks are held until the stack is closed. The order cannot deadlock with the other writers: nothing
    else takes the import lock, and each of them takes one answers lock (then at most the lock of verify.environment). The import lock makes the check of the
    ids and the apply one step on the machine: two imports of one id under two names, neither stored, would each see no holder if each held only its own name.
    A lock that cannot be taken stops the import, and the ones taken are let go."""
    try:
        stack.enter_context(answers_lock.import_held(CONF))
        for n in sorted(names):
            stack.enter_context(answers_lock.held(CONF, n))
    except answers_lock.LockError as e:
        stack.close()
        die(str(e))


def memory_target(project, kind):
    return stores_of(project_answers(project)).get(kind) or ""


def backup_dir():
    d = os.path.join(STATE, "backups", "import-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def apply_plan(plan, archive, projects):
    bdir = backup_dir()
    done = {"add": 0, "change": 0, "delete": 0, "append": 0}
    inst_path = os.path.join(CONF, "instances.json")
    sess_path = os.path.join(STATE, "sessions.json")
    cache = {}   # store id -> notes

    def keep(path, data):
        if data is not None:
            write_file(os.path.join(bdir, path), data)

    for path, action, comp in plan:
        if action in ("same", "keep"):
            continue
        rest = path.split("/", 1)[1]
        parts = rest.split("/")
        if comp == "memories":
            proj, kind, notepath = parts[0], parts[1], "/" + "/".join(parts[2:])
            store = memory_target(proj, kind)
            if not store:
                print("skipped %s: %s has no %s store" % (path, proj, kind), file=sys.stderr)
                continue
            if store not in cache:
                cache[store] = store_notes(store)
                if cache[store] is None:
                    die("could not read the store %s, so what it holds could not be backed up; stopped (the backup is in %s)" % (store, bdir))
            ids = cache[store].get("\0id", {})
            old = cache[store].get(notepath)
            keep(path, old)
            if action == "delete":
                ant(["beta:memory-stores:memories", "delete", F("memory-store-id"), store, F("memory-id"), ids.get(notepath, "")])
            else:
                tmp = os.path.join(bdir, ".upload")
                write_file(tmp, archive[path][0])
                stdin = ('content: "@%s"\n' % tmp).encode()
                if notepath in cache[store]:
                    rc, _ = ant(["beta:memory-stores:memories", "update", F("memory-store-id"), store, F("memory-id"), ids.get(notepath, "")], stdin)
                else:
                    rc, _ = ant(["beta:memory-stores:memories", "create", F("memory-store-id"), store, F("path"), notepath], stdin)
                os.remove(tmp)
                if rc != 0:
                    die("could not write %s to the store; stopped (the backup is in %s)" % (notepath, bdir))
        elif comp == "config" and parts[0] == "instances":
            inst = jload(inst_path, {})
            name = parts[1][:-5]
            keep(path, jdump(inst[name]) if name in inst else None)
            if action == "delete": inst.pop(name, None)
            else: inst[name] = json.loads(archive[path][0])
            write_file(inst_path, jdump(inst))
        elif comp == "state" and parts[0] == "sessions":
            sess = jload(sess_path, {})
            sid = parts[1][:-5]
            keep(path, jdump(sess[sid]) if sid in sess else None)
            if action == "delete": sess.pop(sid, None)
            else: sess[sid] = json.loads(archive[path][0])
            write_file(sess_path, jdump(sess))
        elif path == "state/audit.log":
            have = set((read(os.path.join(STATE, "audit.log")) or b"").decode("utf-8", "replace").splitlines())
            new = [l for l in archive[path][0].decode("utf-8", "replace").splitlines() if l not in have]
            PE.append_locked(os.path.join(STATE, "audit.log"), "".join(l + "\n" for l in new).encode())
        else:
            target = {"config": CONF, "credentials": CONF, "definitions": os.path.join(STATE, "definitions"), "state": STATE}[comp]
            full = os.path.join(target, "credentials/" + rest if comp == "credentials" else rest)
            keep(path, read(full))
            if action == "delete":
                try: os.remove(full)
                except OSError: pass
            else:
                write_file(full, archive[path][0], 0o700 if is_exec(archive[path]) and path.startswith("config/packs/") else 0o600)
        done[action] += 1
    return done, bdir


def cmd_import(args):
    file = only = projects_arg = mode_arg = pwfile = None
    dry = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == F("only"): only = value_of(args, i, "import"); i += 2
        elif a == F("project"): projects_arg = value_of(args, i, "import"); i += 2
        elif a == F("mode"): mode_arg = value_of(args, i, "import"); i += 2
        elif a == F("password-file"): pwfile = value_of(args, i, "import"); i += 2
        elif a == F("dry-run"): dry = True; i += 1
        elif a.startswith("-"): die("unknown option %s (qargi help import)" % a, 2)
        elif file is None: file = a; i += 1
        else: die("one archive at a time")
    if not file:
        die("usage: qargi import FILE [--dry-run] (qargi help import)", 2)
    if mode_arg and mode_arg not in MODES:
        die("--mode is one of: %s" % ", ".join(MODES))
    if not dry and not interactive():
        die("import changes your configuration and the cloud memories, so it asks you at a terminal: run it in one, or use --dry-run to see the plan")
    archive, manifest = load_archive(file, pwfile)
    bad = [k for k in archive if not valid_item(k)]
    if bad:
        die("the archive holds a name that is not valid for its folder (%r): refusing it" % bad[0][:80])
    rules = {RULES_PATH.fullmatch(k).group(1): archive.pop(k)[0] for k in list(archive) if RULES_PATH.fullmatch(k)}   # project or None (the person) -> the file
    internal = sorted(k for k in archive if k.startswith("config/packs/") and pack_internal(k[len("config/packs/"):]))
    for k in internal:   # the pack library's transaction (its lock, intents and staged generations) is never restored: only published packs, marked restored
        del archive[k]
    if internal:
        print("note: %d file(s) of the pack library's transaction (its lock, .txn/ and staged records, such as %s) are left out: only published packs are restored"
              % (len(internal), internal[0][:80]), file=sys.stderr)
    seed_only = sorted(k for k in archive if k.startswith("config/packs/") and pack_seed_only(k[len("config/packs/"):]))
    for k in seed_only:   # a medium or a generator enters the library only through packs seed: an archive's record would bring it in approved
        del archive[k]
    if seed_only:
        print("note: %d file(s) of medium and generator packs (such as %s) are left out: a medium or a generator enters the library only through "
              "qargi packs seed, which approves the content qargi ships" % (len(seed_only), seed_only[0][:80]), file=sys.stderr)
    raw_answers = {k: v for k, v in archive.items() if ANSWERS_PATH.fullmatch(k)}   # the archive's own project answers, gated again under the locks
    for path, keys in gate_answers(archive):
        theirs = [k for k in keys if k in PROVIDER_KEYS and k not in PIN_HELD]
        lead = [k for k in keys if k != REPO_PATH and k not in PROVIDER_KEYS and k not in OWN_VERB_KEYS and k not in OWNER_HELD and k not in PUSH_HELD and k not in REQUEST_HELD and k not in CHECK_HELD and not (k in TRAILER_HELD and trailer_rule_on(path))]
        owner = [k for k in keys if k in OWNER_HELD]
        pinned = [k for k in keys if k in PIN_HELD]
        pushed = [k for k in keys if k in PUSH_HELD]
        asked = [k for k in keys if k in REQUEST_HELD]
        ruled = [k for k in keys if k in TRAILER_HELD and k not in lead]
        checks = [k for k in keys if k in CHECK_HELD]
        if checks:
            print("note: %s would add, change or remove %s, the checks of the project (what a whole-suite run runs), which only qargi project set and unset change (a plan "
                  "token and the owner's words); the stored value stays, also where the archive lacks it, and none is added" % (path, ", ".join(checks)), file=sys.stderr)
        if REPO_PATH in keys:
            print("note: %s would change or remove repo.path, the repository whose sessions read the owner's rules of the project, which ask more: only qargi project set "
                  "changes it then (a plan token and the owner's words); the stored value stays" % path, file=sys.stderr)
        if theirs:
            print("note: %s would add or change %s, which only qargi provider enable|disable|accept store (a plan token and an approval); the stored value stays, none is added" % (path, ", ".join(theirs)), file=sys.stderr)
        for k in (k for k in keys if k in OWN_VERB_KEYS):
            print("note: %s would add or change %s, which only %s stores (a plan token and an approval); the stored value stays, none is added" % (path, k, OWN_VERB_KEYS[k]), file=sys.stderr)
        if lead:
            print("note: %s would add or change %s, which are the lead's own answers (a member may not set them); the stored value stays, none is added" % (path, ", ".join(lead)), file=sys.stderr)
        if owner:
            print("note: %s would add, change or remove %s, the owner answers, which only qargi project set and unset change (a plan token and the owner's words); "
                  "the stored value stays, also where the archive lacks it, and none is added" % (path, ", ".join(owner)), file=sys.stderr)
        if pinned:
            print("note: %s would add, change or remove %s, the programs the owner pinned for the members of a runtime, which only qargi provider accept "
                  "NAME --surface local --executable PATH or --clear changes (a plan token and an approval); the stored value stays, also where the archive "
                  "lacks it, and none is added" % (path, ", ".join(pinned)), file=sys.stderr)
        if pushed:
            print("note: %s would add, change or remove %s, the push answers (what is pushed to origin without the owner being asked each time), which only qargi "
                  "project set and unset change, a widening with a plan token and the owner's words; the stored value stays, also where the archive lacks it, and "
                  "none is added" % (path, ", ".join(pushed)), file=sys.stderr)
        if asked:
            print("note: %s would add, change or remove %s, where the push requests of this machine go and where their answers are read, which only qargi project set and unset "
                  "change; the stored value stays, also where the archive lacks it, and none is added" % (path, ", ".join(asked)), file=sys.stderr)
        if ruled:
            print("note: %s would change %s, the answers of the attribution rule (which commits a finish refuses for an attribution line), which is on here: only "
                  "qargi project set and unset change it, a weakening with a plan token and the owner's words; the stored value stays, also where the archive "
                  "lacks it" % (path, ", ".join(ruled)), file=sys.stderr)
    out = tty()[1] or sys.stdout
    present = [c for c in ORDER if manifest["components"].get(c)]
    aprojects = manifest.get("projects") or []
    print("Archive from %s, qargi %s: projects %s" % (manifest.get("created", "?"), manifest.get("qargi", "?"), ", ".join(aprojects) or "none"))
    for c in present:
        print("  %-12s %d file(s)  %s" % (c, manifest["components"][c], COMPONENTS[c][1]))
    if only:
        comps = parse_list(only, present, "component in this archive")
    elif dry:
        comps = [c for c in present if c != "credentials"]
    else:
        comps = pick(present, "\nWhat to import? (names or numbers, comma separated)", [c for c in present if c != "credentials"])
    if not comps:
        die("nothing selected")
    if projects_arg:
        projects = parse_list(projects_arg, aprojects, "project in this archive")
    elif len(aprojects) <= 1 or dry:
        projects = aprojects
    else:
        projects = pick(aprojects, "Which projects? (%s)" % ", ".join(aprojects), aprojects)
    # the project id is kept in every mode: an archive that carries another id than the stored one, or an id another project holds, is refused whole; a file
    # without an id takes the stored one. Looked at again, under the locks of the answers, before anything is written
    ids, refused = check_ids(archive, comps, projects)
    if refused:
        return refuse_id(refused)
    if refuse_addresses(archive, comps, projects):
        return 1
    if "config" in comps:   # a skill or tool name another kind holds stops the import (looked at again under the library lock)
        refuse_clashes(archive)
    # the plan is shown for the archive with the stored ids, its pack origins marked restored and the approvals of its packs and the acceptances
    # this machine does not hold taken out; `archive` stays as it was read, for the check under the locks
    planned, marked = mark_restored(archive)
    planned, withheld = withhold_approvals(planned)
    planned, unaccepted = withhold_acceptances(planned)
    planned.update(ids)
    packs_w = [k for k in withheld if not PROVIDER_RECORD.match(k)]
    providers_w = [k for k in withheld if PROVIDER_RECORD.match(k)]
    if packs_w and "config" in comps:
        print("note: %d skill and tool record(s) of the archive carry an approval this machine did not make (such as %s): they are imported "
              "without it, and check, provisioning and packs load refuse those packs (library-unapproved) until you review and approve each "
              "here: qargi skill|tool seal NAME" % (len(packs_w), packs_w[0][:80]), file=sys.stderr)
    if providers_w and "config" in comps:
        print("note: %d provider pack record(s) of the archive carry a seal this machine did not make (such as %s): they are imported unsealed, "
              "and no project uses those packs, runs their executables or counts their verification until you review and seal each here: "
              "qargi provider seal NAME" % (len(providers_w), providers_w[0][:80]), file=sys.stderr)
    if unaccepted and "config" in comps:
        print("note: %d acceptance(s) of skills in %s were not made on this machine (only one this machine holds already, for the same content, "
              "is kept): they are imported without them, and those skills are not accepted here (unmanaged) until you review and accept each: "
              "qargi skill accept PROJECT NAME [--user]" % (unaccepted, ACCEPTED), file=sys.stderr)
    modes = {}
    for c in comps:
        if mode_arg:
            modes[c] = mode_arg
        elif dry:
            modes[c] = "merge"
        else:
            tout = tty()[1]
            tout.write("\n%s: how to treat what already exists?\n" % c)
            for n, m in enumerate(MODES, 1):
                tout.write("  %d) %-9s %s\n" % (n, m, MODE_TEXT[m]))
            modes[c] = pick(list(MODES), "Mode for %s?" % c, ["merge"])[0]
    plan = build_plan(planned, comps, projects, modes)
    kept = [p for p, a, c in plan if a == "delete" and ANSWERS_PATH.fullmatch(p) and rules_hold(ANSWERS_PATH.fullmatch(p).group(1), project_answers(ANSWERS_PATH.fullmatch(p).group(1)))]
    plan = [x for x in plan if x[0] not in kept]
    for p in kept:
        print("note: %s is not in the archive and stays: the owner's rules of the project ask more, and only qargi project remove takes the project away" % p, file=sys.stderr)
    counts = {}
    for p, a, c in plan:
        counts.setdefault(c, {}).setdefault(a, []).append(p)
    print("\nPlan (nothing is written until you confirm):")
    for c in comps:
        cc = counts.get(c, {})
        print("  %-12s mode %-9s add %d, change %d, keep %d, same %d, remove %d%s" % (
            c, modes[c], len(cc.get("add", [])), len(cc.get("change", [])), len(cc.get("keep", [])), len(cc.get("same", [])),
            len(cc.get("delete", [])), (", append %d line-set" % len(cc.get("append", []))) if cc.get("append") else ""))
        for a in ("change", "delete", "add"):
            names = cc.get(a, [])
            for n in names[:10]:
                print("      %-6s %s" % (a, n))
            if len(names) > 10:
                print("      ... and %d more %s" % (len(names) - 10, a))
    rules = {p: d for p, d in rules.items() if "config" in comps and (p is None or p in projects)}
    keep_rules, brought = modes.get("config") == "merge", False
    for p, d in sorted(rules.items(), key=lambda x: x[0] or ""):
        edits, commands, notes = prefs.incoming(p, d, keep_rules)
        brought = brought or bool(edits)
        for op, key, word in edits:
            print("  rule for %s: %s%s%s" % (prefs.label(p), key, "+=" if op == "add" else "=", word))
        for n in notes:
            print("  note: " + n)
        if commands:
            print("  left out of the rules for %s, as it can make qargi ask less; to have it, run in a terminal of your own:" % prefs.label(p))
            print("\n".join("      " + c for c in commands))
    owned = owned_refs_changes(planned, plan)
    if owned:
        print("  the refs that verify and clean accept as a tool's own change:")
        for line in owned:
            print("      " + line)
        print("      an import approves none, and one that changes the answer removes the approved copy: a plain local clean of a finished run uses the answer only after "
              "qargi project set NAME runs.owned_refs")
    todo = [x for x in plan if x[1] in ("add", "change", "delete", "append")]
    if dry:
        print("\n(dry run: nothing changed)")
        return 0
    if not todo and not brought:
        print("\nNothing to do.")
        return 0
    if any(a == "delete" for _, a, _ in plan):
        n = sum(1 for _, a, _ in plan if a == "delete")
        print("\n%d item(s) would be removed. A backup of everything replaced or removed is saved first." % n)
        if ask("Type 'replace' to allow the removals:") != "replace":
            print("Nothing changed.")
            return 1
    if not confirm("\nApply this plan?"):
        print("Nothing changed.")
        return 1
    approval = "interactive: confirmed at the terminal by %s at %s" % (getpass.getuser(), now())
    # the answers are written under the lock of project.sh (a project id made, or a set done, since the plan was shown is not lost), and the ids are checked again under it
    names = {re.fullmatch(r"config/projects/([^/]+)\.json", p).group(1) for p, a, c in plan if c == "config" and re.fullmatch(r"config/projects/([^/]+)\.json", p) and a in ("add", "change", "delete")}
    with contextlib.ExitStack() as locks:
        lock_answers(locks, names)
        # the check runs on the archive's own bytes: an id the first check filled in for a project stored then (and removed since) is not carried over
        ids, refused = check_ids(archive, comps, projects)
        if refused:
            return refuse_id(refused)
        # the gated answers were decided against the answers stored when the plan was made; a verb of theirs (packs member-skills, provider
        # enable|disable|accept) may have stored another value since, so they are decided again against the answers stored now, under their locks
        moved = regate_moved(raw_answers, archive, [p for p, a, c in plan if c == "config" and a in ("add", "change") and ANSWERS_PATH.fullmatch(p)])
        if moved:
            die("the stored answers changed since the plan was shown: %s; nothing was imported: run the import again to see the plan with the stored values"
                % "; ".join("project %s: %s" % (ANSWERS_PATH.fullmatch(p).group(1), ", ".join(keys)) for p, keys in moved))
        # every pack record written is marked restored and has its approval taken out before it is written (mark_restored, withhold_approvals),
        # and the library is written under its lock, after the transaction a stopped verb of this machine left is completed or rolled back: a reader
        # or a recovery never meets a record of the archive unmarked, and the approval kept is the one the library holds under that lock. The
        # acceptances of accepted.json are compared with the stored ones again here too (withhold_acceptances)
        if any(p.startswith("config/packs/") and a in ("add", "change", "delete") for p, a, c in plan):
            os.makedirs(os.path.join(CONF, "packs"), exist_ok=True)
            locks.enter_context(library_locked(os.path.join(CONF, "packs"), True))
            refuse_clashes(archive)
        applied, withheld = withhold_approvals(mark_restored(archive)[0])
        applied, unaccepted = withhold_acceptances(applied)
        applied.update(ids)
        withdraw_owned_refs(applied, plan)
        done, bdir = apply_plan(plan, applied, projects)
        for p, d in rules.items():
            old = prefs.take_in(p, d, keep_rules, approval)
            if old is not None:
                write_file(os.path.join(bdir, "config", "preferences", *(["projects", p + ".json"] if p else ["person.json"])), old)
    audit("import", "%s from %s: %d added, %d changed, %d removed, %d appended" % (",".join(comps), os.path.basename(file), done["add"], done["change"], done["delete"], done["append"]), approval)
    print("\nDone: %d added, %d changed, %d removed. Backup of what was replaced: %s" % (done["add"], done["change"], done["delete"], bdir))
    if "memories" in comps:
        print("Check the stores with: qargi memory lint STORE_ID")
    restored = [p for p, a, c in plan if a in ("add", "change") and p in marked]
    if restored:
        print("The origins of %d pack(s) were marked restored: update and outdated --online contact none of them until the owner confirms "
              "one with: qargi skill|tool update NAME --set-origin URL --ref REF" % len(restored))
    unapproved = [p for p, a, c in plan if a in ("add", "change") and p in withheld and not PROVIDER_RECORD.match(p)]
    if unapproved:
        print("%d pack(s) came without their approval: check, provisioning and packs load refuse them (library-unapproved) until you review and "
              "approve each here with: qargi skill|tool seal NAME (it prints the review and a plan token; then --plan TOKEN --approved WORDS)" % len(unapproved))
    unsealed = [p for p, a, c in plan if a in ("add", "change") and p in withheld and PROVIDER_RECORD.match(p)]
    if unsealed:
        print("%d provider pack(s) came unsealed: they are not used, their executables not run and their verification not counted until you review "
              "and seal each here with: qargi provider seal NAME (it prints the review and a plan token; then --plan TOKEN --approved WORDS), and "
              "qargi provider check NAME records what it verifies here" % len(unsealed))
    if unaccepted and any(p == ACCEPTED and a in ("add", "change") for p, a, c in plan):
        print("%d skill acceptance(s) of the archive were left out (one this machine held already, for the same content, was kept): those skills "
              "are not accepted here until you review and accept each with: qargi skill accept PROJECT NAME [--user] (it prints the review and a "
              "plan token; then --plan TOKEN --approved WORDS)" % unaccepted)
    if "config" in comps:
        print("The project answers were imported as they were (apart from models.extensions, models.accept_no_barrier, models.accept_no_sandbox, models.extra_runtimes, models.run_options, models.reads_ack, packs.member_skills and the other answers the notes named; the project id is the stored one, or the archive's where none was stored): check paths and ids with: qargi project show NAME")
    return 0


def main(argv):
    if not argv or argv[0] not in ("export", "import"):
        print("usage: transfer.py export|import ...", file=sys.stderr)
        return 2
    try:
        return cmd_export(argv[1:]) if argv[0] == "export" else cmd_import(argv[1:])
    except Stop as e:
        print("qargi: stopped (%s); nothing was changed by this step" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nqargi: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
