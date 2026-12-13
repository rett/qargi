#!/usr/bin/env python3
"""The pack library's plans and its one transaction: import, seal, update and --set-origin of a skill or a tool, `new`, the shipped packs of
`packs seed`, the origin check of `packs outdated`, and the verified private copy the cloud render and `packs load` deliver from.

lib/packs.sh parses the options and calls this script for those verbs; the review is the canonical one (lib/packs_check.py review), the
acquisition the confined one (lib/packs_origin.py), the content hash the one of lib/packs_check.py (the executable files bound).

The record of a pack (.pack.json beside or inside it) keeps what approval stores (sha256: the content hash of the files, the declaration
compatible_providers, the tool_list of a tool and the sorted list `exec` of the executable files) and, outside that hash, where the pack comes from:

  origin    {type: git, url, ref, ref_kind, commit, path, tree, fetched, baseline}   imported from an https repository (packs_origin acquire)
            {type: dir, source, path, fetched, baseline}                             imported from a local directory or file
            {type: authored, run, generation, tip, branch, path, requested, observed, fetched, baseline}   a member's draft taken from its run
            (`import --from-run`, lib/packs_run_draft.py): requested and observed are the member, runtime and model asked for and seen, apart
            {type: registry, source, entry, id, version, remote_url, repository, fetched, entry_digest, draft, baseline}   a tool draft imported
            with --registry-entry ID --online: the entry as the gate read it again (research.registry_entry), not as the draft says, so an
            edit of the draft cannot change it; the draft's endpoint must be on the entry's server (scheme, host and port)
            {type: created} (`new`), {type: baseline, version} (`packs seed`), {type: unknown} or no field at all: a record made before origins
            were recorded is `origin unknown`; its `source` is shown as a hint and never contacted, parsed or used as a baseline until
            `update NAME --set-origin` binds it to a fetched tree
  baseline  {files_sha, files: {path: sha256}, exec}: the files as they were fetched; the approved files that differ from it are a local fork
  research  {report: DIGEST}: the research report selected for the import or the update
  capability  [CAP, ...]: the capabilities an import or update with --capability CAP served (capabilities_with), oldest first, at most
            CAPABILITIES_MAX; qargi capability close finds the pack by it, whatever became of the audit line that names it
  txn       the transaction that wrote this generation of the pack
  tool_list_endpoint  the endpoint a tool's listing was taken for: a seal or an update keeps the listing only while the endpoint is that one

Every rewrite keeps the fields it does not set (a seal keeps origin and research; its exec is the list of the files it approves).

Plans. A plan is one line per label (operation, kind, name, origin, origin-url, ref, ref-kind, path, commit, tree, baseline, old-approval,
old-origin (the digest of the origin record the pack had), new-content, declaration, tool-listing, exec, endpoint, vault-bindings, policies, write-ok, research, replace-local); its token is the first 12
hex digits of the sha256 of those lines, kept as the plan record `qargi plan show TOKEN` prints; an import from a run adds run, generation and tip (DRAFT_LABELS). Identical bytes under another name, origin, ref,
report or replace intent give another token. With --plan-out FILE (a file in a private directory of this user) the verb also writes one JSON
object {token, verb, state} there: the structured result a caller reads the token from, never the review text. Apply needs --plan TOKEN and the
owner's words (--approved); no environment variable stands in for the token.

The transaction. Every mutation takes the exclusive lock CONF/packs/.lock and first completes or rolls back an unfinished one it finds in
CONF/packs/.txn/. Under the lock the plan is made again from the library as it is, so an apply whose old approval moved is plan-stale.
A skill's new generation (content and record) is built in .txn/ID/ and published with one exchange rename (two renames where the file
system has no exchange); a tool is two sibling files, so an intent file .txn/ID.json names the staged pair and the pending audit line, then
the content and the record are renamed in, in that order: a reader between the two sees content that does not match its record, which is
drift and fails closed. Recovery goes forward while the staged generation is there and the library still holds the generation the plan was
made against (or the publication had begun), back otherwise, and writes the pending audit line once (the line names the transaction).

  packs_txn.py import KIND SOURCE --compat JSON [--name N] [--ref REF | --commit SHA] [--path SUB] [--tool-list-file F] [--research D|none]
                       [--capability CAP] [--draft] [OPTIONS]
                                                a member's draft is refused before anything is read (draft-live-source): a SOURCE or --path
                                                with a .qargi-drafts component, or a local SOURCE inside a run directory of the lead's
                                                registry of runs, comes in with --from-run only (lib/packs_run_draft.py); --draft (a tool)
                                                applies the draft rules (draft-binding, draft-write-ok, draft-policy) before any plan
  packs_txn.py import tool FILE --registry-entry ID --online --compat JSON [--research D|none] [--tool-list-file F] [OPTIONS]
                                                the registry entry gate: a member's run, then no --online (research-online-needed), then the
                                                draft rules (draft-binding, draft-write-ok, draft-policy) refuse before any request; the plan
                                                adds the lines registry-entry, entry-version and entry-digest
  packs_txn.py seal KIND NAME [--compat JSON] [--tool-list-file F] [OPTIONS]
  packs_txn.py update KIND NAME [--ref REF | --commit SHA] [--replace-local] [--research D|none] [--capability CAP] [OPTIONS]
  packs_txn.py update KIND NAME --set-origin URL (--ref REF | --commit SHA) [--path SUB] [OPTIONS]
  packs_txn.py update tool NAME --online [--replace-local] [--research D|none] [--capability CAP] [OPTIONS]
                                                a tool whose origin is a registry entry: the draft it was imported from read again (confined)
                                                and taken through the registry entry gate again (update_registry), with the import's plan lines
  packs_txn.py new KIND NAME --compat JSON [OPTIONS]
  packs_txn.py outdated [--project P] [--online] [--json] [OPTIONS]
                                                with --online each git origin is asked for its ref and each registry origin's entry is
                                                read again (registry_observation)
  packs_txn.py recover [--held] [OPTIONS]
  packs_txn.py seed-one NAME SHIPPED_DIR --compat JSON --source TEXT --version V --hash H [--kind skill|medium|generator] [--held] [OPTIONS]
                                                a medium (lib/medium.py) is a directory under media/ as a skill is under skills/, and a generator
                                                (lib/generator.py) one under generators/
  packs_txn.py hash PATH --compat JSON          the content hash a new approval of the pack at PATH (no record) stores: the executable files bound
  packs_txn.py snapshot KIND NAME --verb VERB [OPTIONS]
                                                the verified generation of the pack (cmd_snapshot): its path on standard output; exit 1
                                                (library-unapproved, library-drift, or the review) otherwise
  OPTIONS: --packs DIR --state DIR [--conf DIR] [--plan TOKEN] [--approved WORDS] [--asked WORDS] [--plan-out FILE]

The mutating and online verbs refuse a member's run (member-lead-verb) before anything is read, planned or fetched."""
import ctypes
import difflib
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import packs_check as C  # noqa: E402
import procenv  # noqa: E402
import refusal  # noqa: E402

SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
CAPABILITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
DIFF_MAX = 400                      # diff lines an update prints before it keeps the staged tree for reading instead
STAGED_DAYS = 7                     # how long a kept staged tree lives (the life of a plan)
NOFOLLOW_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
NOFOLLOW_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
RENAME_EXCHANGE = 2
AT_FDCWD = -100
LABELS = [("operation", "label"), ("kind", "label"), ("name", "name"), ("origin", "label"), ("origin-url", "name"), ("ref", "ref"),
          ("ref-kind", "label"), ("path", "path"), ("commit", "sha"), ("tree", "sha"), ("baseline", "sha"), ("old-approval", "sha"), ("old-origin", "sha"),
          ("new-content", "sha"), ("declaration", "name"), ("tool-listing", "sha"), ("exec", "name"), ("endpoint", "name"),
          ("vault-bindings", "name"), ("policies", "name"), ("write-ok", "label"), ("research", "sha"), ("replace-local", "label"), ("capability", "name")]
# the lines a plan of an import from a run (lib/packs_run_draft.py) adds after LABELS: the run, its verified generation and the tip its apply recorded
DRAFT_LABELS = [("run", "name"), ("generation", "name"), ("tip", "sha")]
# the lines a plan of an import with --registry-entry adds after LABELS: the entry's id, its version and the digest of its identity as read at the gate
REGISTRY_LABELS = [("registry-entry", "name"), ("entry-version", "name"), ("entry-digest", "sha")]
TEMPLATE_SKILL = "---\nname: %s\ndescription: <when to use this skill, in one or two sentences>\n---\n\n# %s\n\n<the instructions the agent follows>\n"
TEMPLATE_TOOL = {"name": "NAME", "url": "https://mcp.example.invalid/", "vault_ids": [], "tools": {"read_item": "always_allow"}}
DIR_KINDS = ("skill", "medium", "generator")                 # the kinds whose pack is a directory with its record inside (a tool is a file and its record beside it)
UNFETCHABLE = ("created", "dir", "authored")     # origin-none: nothing to fetch again
UNCONFIRMED = ("unknown", "restored")            # origin-unconfirmed: contacted only once --set-origin confirms it
CAPABILITIES_MAX = 32                            # the capability ids a pack record keeps, the newest


def _point(name):
    """A named point of the transaction (staged, between, published). Nothing happens here; the tests replace this function in their own
    process to stop the transaction at that point."""


class Stop(Exception):
    """The verb ends with this exit status; what it says is already printed."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def say(text=""):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def fail(msg, code=1):
    sys.stdout.flush()
    sys.stderr.write("qargi: %s\n" % msg)
    raise Stop(code)


def refuse(code, pairs, verb):
    sys.stdout.flush()
    raise Stop(refusal.refuse(code, pairs, verb=verb))


def esc(text):
    return C.esc(text if isinstance(text, str) else str(text))


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def canon(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def member_run():
    """True in a member's run (QARGI_MEMBER_RUN, else a working directory in a run directory); a test that cannot be made counts as one."""
    try:
        import marshal_refs
        return marshal_refs.in_member_run()
    except Exception:  # noqa: BLE001
        return True


def require_lead(verb):
    if member_run():
        refuse("member-lead-verb", [], verb)


# ------------------------------------------------------------------------------------------------------------------------------ the library

class Library:
    def __init__(self, packs, state, conf=None):
        self.packs, self.state = os.path.abspath(packs), os.path.abspath(state)
        self.conf = os.path.abspath(conf) if conf else os.path.dirname(self.packs)
        for d in ("skills", "tools"):
            os.makedirs(os.path.join(self.packs, d), exist_ok=True)
        self.lock_fd = None

    def item(self, kind, name):
        return C.item_path(self.packs, kind, name)

    def txn_root(self):
        d = os.path.join(self.packs, ".txn")
        try:
            st = os.lstat(d)
        except FileNotFoundError:
            os.mkdir(d, 0o700)
            st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            fail("%s is not a private directory of this user (mode 700): what it holds cannot be trusted; check it and set it right yourself "
                 "(chmod 700, or move it aside); nothing was changed" % esc(d))
        return d

    def lock(self):
        """The exclusive library lock, then the unfinished transaction of an earlier verb completed or rolled back."""
        path = os.path.join(self.packs, ".lock")
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except OSError as e:
            fail("cannot open the lock file %s (%s); nothing was changed" % (esc(path), e.strerror or e))
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as e:
            os.close(fd)
            fail("cannot lock %s (%s); nothing was changed" % (esc(path), e.strerror or e))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
            os.close(fd)
            fail("the lock file %s is not a regular file of this user with one name; nothing was changed" % esc(path))
        self.lock_fd = fd
        recover(self)

    def unlock(self):
        if self.lock_fd is not None:
            os.close(self.lock_fd)
            self.lock_fd = None


def record(p):
    d = C._record(p)
    return d if isinstance(d, dict) else {}


def txn_in(record_file):
    """The transaction named in a record file (None when it names none or cannot be read)."""
    try:
        with open(record_file, "rb") as f:
            d = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    return d.get("txn") if isinstance(d, dict) else None


def txn_of(p):
    return txn_in(C.record_of(p))


def files_of(p):
    """{path: sha256} of the pack's files: every regular file of a skill directory but its top-level record; the one file of a tool."""
    if not os.path.isdir(p):
        return {os.path.basename(p): sha_file(p)}
    out = {}
    for rel, st, _ in C.walk(C.to_b(p)):
        if stat.S_ISREG(st.st_mode) and rel != b".pack.json":
            out[C.to_s(rel)] = sha_file(os.path.join(p, C.to_s(rel)))
    return out


def baseline_of(files, execs):
    return {"files_sha": hashlib.sha256(canon(files).encode()).hexdigest()[:16], "files": files, "exec": sorted(execs)}


def fork_files(kind, cur, cur_exec, base):
    """The files of the library copy that differ from the baseline (added, removed, changed, or of another mode); [] when there is none."""
    if not isinstance(base, dict) or not isinstance(base.get("files"), dict):
        return []
    bf, bx = base["files"], set(base.get("exec") or [])
    if kind == "tool":
        a, b = list(cur.values()), list(bf.values())
        return [] if a == b else list(cur)
    out = sorted(set(cur) ^ set(bf)) + sorted(k for k in set(cur) & set(bf) if cur[k] != bf[k] or ((k in cur_exec) != (k in bx)))
    return sorted(set(out))


def origin_type(rec):
    o = rec.get("origin")
    if o is None:
        return "unknown"
    if not isinstance(o, dict) or not isinstance(o.get("type"), str) or not o["type"]:
        return "unknown"
    return "restored" if o.get("restored") else o["type"]


def tool_doc(p):
    d = C.read_tool(p)
    return d if isinstance(d, dict) else {}


def bindings_shown(d):
    v = d.get("vault_ids")
    if not isinstance(v, list):
        return [] if v in (None, False) else ["not a list"]
    return [x if isinstance(x, str) and re.match(C.VAULT_ID, x) else "binding %d (not a vault id; not shown)" % i for i, x in enumerate(v)]


# ------------------------------------------------------------------------------------------------------------------------------ copies

def plain_copy(src, dst, drop_record=True, file_mode=None):
    """Copy the pack at src (a directory, or one file) to dst, which this makes: only directories and regular files of one name, nothing
    followed, each file read through a descriptor that is still the entry judged. Returns None, or what is not plain (the review says more).
    A copy of one file gets FILE_MODE when it is given (a tool's file: 0644, so no executable bit comes in beside the approval)."""
    st = os.lstat(src)
    if stat.S_ISREG(st.st_mode):
        if st.st_nlink != 1:
            return "a file with a second name"
        fd = os.open(src, NOFOLLOW_FILE)
        try:
            data = _read_fd(fd, st)
        finally:
            os.close(fd)
        if data is None:
            return "a file that changed while it was read"
        _write(dst, data, file_mode if file_mode is not None else 0o755 if st.st_mode & 0o111 else 0o644)
        return None
    if not stat.S_ISDIR(st.st_mode):
        return "not a regular file or a directory"
    top = os.open(src, NOFOLLOW_DIR)
    try:
        os.mkdir(dst, 0o755)
        return _copy_dir(top, dst, drop_record, True)
    finally:
        os.close(top)


def _read_fd(fd, st):
    got = os.fstat(fd)
    if (got.st_dev, got.st_ino) != (st.st_dev, st.st_ino) or not stat.S_ISREG(got.st_mode):
        return None
    os.set_blocking(fd, True)
    chunks = []
    while True:
        b = os.read(fd, 1 << 20)
        if not b:
            break
        chunks.append(b)
    return b"".join(chunks)


def _write(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fchmod(fd, mode)
        os.fsync(fd)
    finally:
        os.close(fd)


def _copy_dir(dfd, dst, drop_record, top):
    names = sorted(os.listdir(dfd))
    if not names and not top:
        return "an empty directory"
    for n in names:
        if top and drop_record and n == ".pack.json":
            continue
        st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
        if stat.S_ISDIR(st.st_mode):
            sub = os.open(n, NOFOLLOW_DIR, dir_fd=dfd)
            try:
                os.mkdir(os.path.join(dst, n), 0o755)
                why = _copy_dir(sub, os.path.join(dst, n), drop_record, False)
            finally:
                os.close(sub)
            if why:
                return why
        elif stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
            fd = os.open(n, NOFOLLOW_FILE, dir_fd=dfd)
            try:
                data = _read_fd(fd, st)
            finally:
                os.close(fd)
            if data is None:
                return "a file that changed while it was read"
            _write(os.path.join(dst, n), data, 0o755 if st.st_mode & 0o111 else 0o644)
        elif stat.S_ISREG(st.st_mode):
            return "a file with a second name"
        elif stat.S_ISLNK(st.st_mode):
            return "a symbolic link"
        else:
            return "not a regular file or a directory"
    return None


def write_json(path, obj):
    """The record: written whole to a temporary file beside it, synced, renamed over the name."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    _write(tmp, (json.dumps(obj, indent=2, sort_keys=False) + "\n").encode(), 0o600)
    os.replace(tmp, path)


def sync_dir(d):
    try:
        fd = os.open(d, NOFOLLOW_DIR)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def private_dir(prefix):
    return tempfile.mkdtemp(prefix=prefix)


# ------------------------------------------------------------------------------------------------------------------------------ a generation

class Gen:
    """A new generation of a pack (its content and its record) built in a directory: path is the pack (a skill's directory, a tool's file)."""

    def __init__(self, where, kind, name, content, rec, txn=None, bind_exec=True):
        self.kind, self.name = kind, name
        self.path = os.path.join(where, name) if kind in DIR_KINDS else os.path.join(where, name + ".json")
        why = plain_copy(content, self.path, file_mode=0o644 if kind == "tool" else None)
        if why:
            raise NotPlain(why)
        rec = dict(rec)
        rec.pop("sha256", None)
        rec["kind"] = kind
        if bind_exec:
            rec["exec"] = C.exec_files(self.path)
        else:                                # a record approved before the bit was bound keeps its approval where nothing else changes
            rec.pop("exec", None)
        if txn:
            rec["txn"] = txn
        else:
            rec.pop("txn", None)
        write_json(C.record_of(self.path), rec)
        rec["sha256"] = C.content_hash(self.path)
        write_json(C.record_of(self.path), rec)
        self.rec, self.hash = rec, rec["sha256"]


class NotPlain(Exception):
    pass


def new_record(old, **fields):
    """The record a rewrite writes: every field of the old one, those given set, those given as None removed."""
    rec = dict(old)
    for k, v in fields.items():
        if v is None:
            rec.pop(k, None)
        else:
            rec[k] = v
    rec["stored"] = now()
    return rec


# ------------------------------------------------------------------------------------------------------------------------------ plans

def value_of(v):
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, str) and v and re.fullmatch(r"[\x21-\x7e]+", v):
        return v
    return canon(v)


def plan_text(labels=None, **kw):
    return "".join(value_of(kw.get(label.replace("-", "_"))) + "\n" for label, _ in (labels or LABELS))


class Plan:
    def __init__(self, opts, verb, kind, name, labels=None, **kw):
        self.verb, self.kind, self.name = verb, kind, name
        self.labels = labels or LABELS
        self.text = plan_text(self.labels, kind=kind, name=name, **kw)
        self.token = hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:12]
        self.opts = opts

    def show(self):
        say("plan of %s %s:" % (self.verb, self.name))
        for (label, _), value in zip(self.labels, self.text.split("\n")):
            say("  %s: %s" % (label, value))

    def keep(self):
        try:
            refusal.basis_store(self.token, self.labels, self.text, verb=self.verb, target=("library", "%s:%s" % (self.kind, self.name)),
                                state=self.opts.state)
        except (refusal.Defect, refusal.MemberRefused, OSError, ValueError):   # a member's run keeps no plan record (its verbs refuse it before they plan)
            sys.stderr.write("qargi: note: the plan was not kept, so a stale token will not say what moved\n")

    def gate(self, hint="apply it with"):
        """True when the verb applies: --approved with the token of this plan. Without --approved the token is printed (and written to
        --plan-out) and the verb ends; a missing or another token is refused, with the labels that moved."""
        o = self.opts
        if o.approved is not None and o.approved and not o.approved.strip():
            fail("--approved needs the owner's words; blanks are none (nothing was changed)", 2)
        self.keep()
        if not o.approved:
            say("plan token: %s   (%s: --plan %s --approved \"<the user's go-ahead after reading the review>\")" % (self.token, hint, self.token))
            plan_out(o, {"token": self.token, "verb": self.verb, "state": "planned"})
            return False
        if not o.plan:
            refuse("plan-missing", [("verb", self.verb), ("token", self.token)], self.verb)
        if o.plan != self.token:
            moved = None
            try:
                moved = refusal.basis_moved(o.plan, self.token, o.state)
            except (OSError, ValueError):
                pass
            refuse("plan-stale", [("verb", self.verb), ("moved", ",".join(moved) if moved else "unrecorded"), ("token", self.token)], self.verb)
        return True


def plan_out(o, obj):
    """The structured result of a plan: one JSON object in --plan-out FILE, a file in a private directory of this user (the caller made it)."""
    if not o.plan_out:
        return
    path = os.path.abspath(o.plan_out)
    d = os.path.dirname(path)
    try:
        st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            fail("--plan-out: %s is not a private directory of this user (mode 700); no result was written" % esc(d))
        if os.path.lexists(path):
            fs = os.lstat(path)
            if not stat.S_ISREG(fs.st_mode) or fs.st_uid != os.getuid() or fs.st_nlink != 1:
                fail("--plan-out: %s is not a plain file of this user; no result was written" % esc(path))
        tmp = os.path.join(d, ".plan-out.%d.%s" % (os.getpid(), secrets.token_hex(4)))
        _write(tmp, (json.dumps(obj, sort_keys=True) + "\n").encode(), 0o600)
        os.replace(tmp, path)
    except OSError as e:
        fail("--plan-out: %s cannot be written (%s)" % (esc(path), e.strerror or e))


def nothing_out(o, verb):
    plan_out(o, {"token": None, "verb": verb, "state": "nothing"})


# ------------------------------------------------------------------------------------------------------------------------------ publication

def exchange(a, b):
    """renameat2(RENAME_EXCHANGE): a and b swap names in one step. OSError (EINVAL, ENOSYS) where the system or the file system cannot."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        fn = libc.renameat2
    except (OSError, AttributeError):
        raise OSError(errno.ENOSYS, "renameat2 is not available")
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(AT_FDCWD, os.fsencode(a), AT_FDCWD, os.fsencode(b), RENAME_EXCHANGE) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def intent_path(lib, tid):
    return os.path.join(lib.txn_root(), tid + ".json")


def gen_paths(lib, it):
    d = os.path.join(lib.txn_root(), it["id"])
    if it["kind"] in DIR_KINDS:
        return {"dir": d, "gen": os.path.join(d, it["name"]), "aside": os.path.join(d, "old")}
    return {"dir": d, "content": os.path.join(d, it["name"] + ".json"), "record": os.path.join(d, it["name"] + ".pack.json"),
            "old_content": os.path.join(d, "old.json"), "old_record": os.path.join(d, "old.pack.json")}


def publish(lib, it):
    """Put the staged generation of the intent in place (the steps that are left: this is also the forward half of recovery)."""
    live = lib.item(it["kind"], it["name"])
    g = gen_paths(lib, it)
    parent = os.path.dirname(live)
    if it["kind"] in DIR_KINDS:
        if os.path.lexists(live):
            try:
                exchange(g["gen"], live)
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EPERM):
                    raise
                os.rename(live, g["aside"])
                sync_dir(parent)
                _point("between")
                os.rename(g["gen"], live)
        else:
            os.rename(g["gen"], live)
        sync_dir(parent)
        return
    lr = C.record_of(live)
    for src, dst in ((live, g["old_content"]), (lr, g["old_record"])):
        if os.path.lexists(src) and not os.path.lexists(dst):
            shutil.copyfile(src, dst, follow_symlinks=False)
    if os.path.lexists(g["content"]):
        os.rename(g["content"], live)
        sync_dir(parent)
    _point("between")
    os.rename(g["record"], lr)
    sync_dir(parent)


def audited(lib, tid):
    """True when the audit log already holds the line of the transaction."""
    mark = ("txn %s" % tid).encode()
    try:
        with open(os.path.join(lib.state, "audit.log"), "rb") as f:
            tail = b""
            for chunk in iter(lambda: f.read(1 << 20), b""):
                if mark in tail + chunk:
                    return True
                tail = chunk[-64:]
    except OSError:
        return False
    return False


def finish(lib, it):
    if not audited(lib, it["id"]):
        a = it["audit"]
        cap = a.get("capability")
        if isinstance(cap, str) and CAPABILITY.match(cap):
            # the capability the import or update serves, in a field of its own: qargi capability close matches it exactly, never a word of the
            # detail, which holds a source path (the line is the one procenv.audit writes, with that field beside the others)
            line = {"ts": procenv.now(), "verb": a["verb"], "detail": a["detail"], "asked": a.get("asked", ""), "approved": a.get("approved", ""),
                    "nested": False, "capability": cap, "pack": it["name"]}
            os.makedirs(lib.state, exist_ok=True)
            procenv.append_locked(os.path.join(lib.state, "audit.log"), (json.dumps(line) + "\n").encode())
        else:
            procenv.audit(a["verb"], a["detail"], asked=a.get("asked", ""), approved=a.get("approved", ""), state=lib.state)
    shutil.rmtree(gen_paths(lib, it)["dir"], ignore_errors=True)
    try:
        os.unlink(intent_path(lib, it["id"]))
    except FileNotFoundError:
        pass
    sync_dir(lib.txn_root())


def transact(lib, gen_where, it):
    """Publish the generation built in gen_where (the directory .txn/ID) for the intent it, under the lock the caller holds."""
    write_json(intent_path(lib, it["id"]), it)
    sync_dir(lib.txn_root())
    _point("staged")
    publish(lib, it)
    _point("published")
    finish(lib, it)


def start(lib, kind, name, old_exists, old, verb, detail, opts):
    tid = secrets.token_hex(8)
    where = os.path.join(lib.txn_root(), tid)
    os.mkdir(where, 0o700)
    it = {"schema": 1, "id": tid, "kind": kind, "name": name, "old_exists": old_exists, "old": old, "created": now(),
          "audit": {"verb": verb, "detail": "%s txn %s" % (detail, tid), "asked": opts.asked or "", "approved": opts.approved or ""}}
    if getattr(opts, "capability", None):
        it["audit"]["capability"] = opts.capability        # written as a field of the audit line (finish), for qargi capability close
    return it, where


def recover(lib):
    """Complete or roll back every transaction an earlier verb left (its intent in .txn/), and remove staging nobody owns."""
    root = lib.txn_root()
    names = sorted(os.listdir(root))
    for n in names:                          # nothing in the journal is followed: a link, a file with a second name or another's entry stops here
        st = os.lstat(os.path.join(root, n))
        plain = stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
        if not plain or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            fail("the journal %s holds %s, which is not a private file or directory of this user: it is not trusted; remove it once you "
                 "have looked at it; nothing was changed" % (esc(root), esc(n)))
    intents = [n[:-5] for n in names if n.endswith(".json") and re.fullmatch(r"[0-9a-f]{16}", n[:-5])]
    for tid in intents:
        try:
            fd = os.open(os.path.join(root, tid + ".json"), NOFOLLOW_FILE)
            try:
                it = json.loads(_read_fd(fd, os.fstat(fd)).decode("utf-8"))
            finally:
                os.close(fd)
            if not (isinstance(it, dict) and it.get("id") == tid and it.get("kind") in ("skill", "tool", "medium", "generator") and SLUG.match(str(it.get("name")))
                    and isinstance(it.get("new"), str) and re.fullmatch(r"[0-9a-f]{16}", it["new"])):
                raise ValueError("not an intent")
        except (OSError, ValueError, AttributeError):
            os.replace(os.path.join(root, tid + ".json"), os.path.join(root, tid + ".bad"))
            sys.stderr.write("qargi: note: %s is not a transaction this can read; it was set aside as %s.bad\n" % (esc(tid + ".json"), tid))
            continue
        recover_one(lib, it)
    for n in os.listdir(root):
        p = os.path.join(root, n)
        if re.fullmatch(r"[0-9a-f]{16}", n) and n not in intents and os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p, ignore_errors=True)        # staging of a verb that stopped before its intent was written: nothing was published


def staged_is_new(lib, it, live, g, begun):
    """True when what recovery would publish is the generation the intent names: its content hash and its record's approval are the intent's
    new hash (for a tool whose file was already renamed in, the live file read with the staged record)."""
    want = it["new"]
    if it["kind"] in DIR_KINDS:
        return C.approved_of(g["gen"]) == want and C.content_hash(g["gen"]) == want
    if not begun:
        return C.approved_of(g["content"]) == want and C.content_hash(g["content"]) == want
    work = tempfile.mkdtemp(prefix="qargi-recover.")
    try:
        pair = os.path.join(work, it["name"] + ".json")
        if plain_copy(live, pair, file_mode=0o644) or plain_copy(g["record"], C.record_of(pair)):
            return False
        return C.approved_of(pair) == want and C.content_hash(pair) == want
    finally:
        shutil.rmtree(work, ignore_errors=True)


def recover_one(lib, it):
    live = lib.item(it["kind"], it["name"])
    g = gen_paths(lib, it)
    tid = it["id"]
    if txn_of(live) == tid:
        finish(lib, it)
        sys.stderr.write("qargi: note: completed the unfinished %s of %s %s (transaction %s): it was published, its audit line is written\n"
                         % (it["audit"]["verb"], it["kind"], it["name"], tid))
        return
    staged = g["gen"] if it["kind"] in DIR_KINDS else g["content"]
    staged_rec = C.record_of(g["gen"]) if it["kind"] in DIR_KINDS else g["record"]
    begun = False
    if it["kind"] in DIR_KINDS:
        begun = not os.path.lexists(live) and os.path.lexists(g["aside"])
    else:
        begun = os.path.lexists(g["record"]) and not os.path.lexists(g["content"])
    as_planned = (os.path.lexists(live) == bool(it["old_exists"]) and (C.approved_of(live) if os.path.lexists(live) else "") == (it["old"] or ""))
    if txn_in(staged_rec) == tid and (begun or (os.path.lexists(staged) and as_planned)) and staged_is_new(lib, it, live, g, begun):
        publish(lib, it)
        sys.stderr.write("qargi: note: completed the unfinished %s of %s %s (transaction %s)\n" % (it["audit"]["verb"], it["kind"], it["name"], tid))
        finish(lib, it)
        return
    # back: the library keeps the generation it holds (an aside or a replaced content is put back)
    if it["kind"] in DIR_KINDS and not os.path.lexists(live) and os.path.lexists(g["aside"]):
        os.rename(g["aside"], live)
    if it["kind"] == "tool" and not os.path.lexists(g["content"]) and os.path.lexists(g["old_content"]):
        os.replace(g["old_content"], live)
        if os.path.lexists(g["old_record"]):
            os.replace(g["old_record"], C.record_of(live))
    shutil.rmtree(g["dir"], ignore_errors=True)
    os.unlink(intent_path(lib, tid))
    sync_dir(lib.txn_root())
    sys.stderr.write("qargi: note: rolled back the unfinished %s of %s %s (transaction %s); nothing of it was published\n"
                     % (it["audit"]["verb"], it["kind"], it["name"], tid))


# ------------------------------------------------------------------------------------------------------------------------------ the verbs

def taken(lib, name):
    return any(os.path.lexists(lib.item(k, name)) for k in ("skill", "tool", "medium", "generator"))


def check_research(o, verb):
    if o.research in (None, "none"):
        return None
    if not DIGEST.match(o.research):
        fail("--research takes the full digest of a research report (64 hex digits) or none", 2)
    try:
        import research
        doc = research.load_report(o.research)
    except Exception:  # noqa: BLE001
        doc = None
    if doc is None:
        fail("%s: there is no stored research report %s (qargi discover research ... --online makes one); nothing was planned" % (verb, o.research))
    o.research_doc = doc
    return o.research


def norm_url(u):
    return re.sub(r"(\.git)?/*$", "", u.strip().lower()) if isinstance(u, str) else None


def research_check(o, verb, name, url=None, endpoint=None, kind=None, path=None, registry=None):
    """The selected report must describe this candidate: its repository is the git origin acquired, its remote URL names the server of the
    tool's endpoint (scheme, host and port: research.same_origin; the report keeps no path, so the endpoint's path is printed for the owner
    and not compared), and where it names neither, its entry is the pack's name. For a skill (kind skill, acquired from path) its entry is
    bound too: every entry of a skills index shares its repository (research.skill_entry_moved). With --registry-entry (registry: the
    entry read at the gate) the report is of that entry as the gate read it now: its source and entry name, the repository it names (a
    report that names one must name the entry's, there being no git URL to compare with a local draft) and, where both give one, its
    version; the endpoint is still compared on its own. A tool without --registry-entry has no entry id, recorded or given, and its server
    alone cannot tell two entries of that server apart: a report that names an entry is refused for it (entry), and one that names none keeps
    the server rule. The report is of entries of the pack's kind too: an MCP server and a skill may share a repository and a name, so a report
    whose entry kind (its own, or its source's) is another than the pack's is refused (kind). A report of another entry is refused before any
    plan. A match prints the report's signals (flags), never its quote text."""
    doc = getattr(o, "research_doc", None)
    if not doc:
        return
    import research as R
    ident = doc.get("identity") if isinstance(doc.get("identity"), dict) else {}
    differs, checked = [], False
    if R.entry_kind_moved(doc, kind):
        differs.append("kind")
    if registry is not None:
        if ident.get("repository") and norm_url(ident["repository"]) != norm_url(registry.get("repository") or ""):
            differs.append("repository")
        if ident.get("version") and registry.get("version") and ident["version"] != registry["version"]:
            differs.append("version")
    elif ident.get("repository"):
        checked = True
        if not url or norm_url(ident["repository"]) != norm_url(url):
            differs.append("repository")
        if kind == "skill" and R.skill_entry_moved(ident, name, path):
            differs.append("entry")
    if endpoint is not None and ident.get("remote_url"):
        checked = True
        if not R.same_origin(ident["remote_url"], endpoint):
            differs.append("remote-url")
    if registry is not None and (ident.get("source"), ident.get("entry")) != (registry["source"], registry["entry"]) and "entry" not in differs:
        differs.append("entry")
    if registry is None and kind == "tool" and ident.get("entry") and "entry" not in differs:
        differs.append("entry")             # no entry id to hold the report's to: the gate of --registry-entry ID is what binds one
    if not checked and registry is None and ident.get("entry") != name and "entry" not in differs:
        differs.append("entry")
    if differs:
        refuse("research-entry-mismatch", [("verb", verb), ("report", o.research[:12]), ("name", name), ("moved", ",".join(differs))], verb)
    flags = R.review_flags(doc)          # the fixed vocabulary only: any other value is one signal, `unrecognised flags`, and no text
    entry, source = (v if isinstance(v, str) and rx.fullmatch(v) else "?"
                     for v, rx in ((ident.get("entry"), R.RF.PLACEHOLDERS["name"]), (ident.get("source"), R.RF.SOURCE_ID_RE)))
    say("research report %s: entry %s of %s; flags: %s" % (o.research[:16], esc(entry), esc(source), ", ".join(flags) if flags else "none"))
    rest = R.endpoint_path(endpoint) if endpoint is not None and ident.get("remote_url") else ""
    if rest:
        say("research report %s names the server %s only: the endpoint's path %s is not compared, it is yours to review"
            % (o.research[:16], esc(ident["remote_url"]), esc(rest)))


def check_capability(o):
    if o.capability is not None and not CAPABILITY.match(o.capability):
        fail("--capability takes a capability id", 2)


def select_research(o, verb):
    """--capability CAP without --research selects the research report the capability's record holds (the one its last interpretation
    recorded, lib/capability.py selected_research), as if --research named it: check_research loads it, research_check holds it to the
    candidate and prints its flags in the review, and the plan binds it. A capability that no record holds, or that records no report, selects
    none, and the review says so. An update --set-origin changes no content and takes no report: nothing is selected for it."""
    if o.research is not None or o.capability is None or o.set_origin or not o.state:
        return
    import capability as CAPS
    found, r = CAPS.selected_research(o.capability, os.path.abspath(o.state))
    if not found:
        say("research: none (capability %s is in no project's record)" % esc(o.capability))
    elif r is None:
        say("research: none (capability %s records no research report)" % esc(o.capability))
    else:
        o.research = r["report"]
        say("research: report %s, which capability %s records for %s, goes with this %s" % (o.research[:16], esc(o.capability), esc(r["candidate"]), verb))


def capabilities_with(rec, cap):
    """The capability field of a record after an import or update that served cap (None: none given): the ids the record holds, of the form of
    an id, then cap when it is not among them, the newest CAPABILITIES_MAX; None when there are none (the field is left out)."""
    old = rec.get("capability") if isinstance(rec, dict) else None
    caps = [c for c in (old if isinstance(old, list) else []) if isinstance(c, str) and CAPABILITY.match(c)]
    if cap is not None and cap not in caps:
        caps.append(cap)
    return caps[-CAPABILITIES_MAX:] or None


def compat_given(o):
    try:
        c = json.loads(o.compat)
    except (TypeError, ValueError):
        fail("--compat is the declaration as JSON", 2)
    return c


def review(kind, path, name, prefix_old=None):
    """Print the canonical review of the pack at path (its record's declaration, listing and origin); return its status. With prefix_old (the
    lines of the review of the approved content) each line is marked `new` when the approved content's review lacked it."""
    text, rc = C.review(kind, path, name=name)
    for ln in text.rstrip("\n").split("\n") if text else []:
        say(ln if prefix_old is None else ("     " if ln in prefix_old else "new  ") + ln)
    return rc


def refuse_nested(kind, path, name, verb):
    """For a skill at PATH holding a SKILL.md below its top folder (lib/packs_check.py nested_skill_md, the rule its review applies too): the
    refusal skill-md-nested, which ends the verb; nothing otherwise. Called where the review failed, after its lines named each path."""
    found = C.nested_skill_md_at(path) if kind == "skill" else []
    if found:
        refuse("skill-md-nested", [("verb", verb), ("name", name), ("paths", C.nested_skill_text(found))], verb)


def tool_fields(path):
    d = tool_doc(path)
    tools = d.get("tools") if isinstance(d.get("tools"), dict) else {}
    return {"endpoint": d.get("url") if isinstance(d.get("url"), str) else None, "vault_bindings": bindings_shown(d),
            "policies": {k: v for k, v in tools.items() if isinstance(k, str) and isinstance(v, str)},
            "write_ok": d.get("write_ok") is True or d.get("write_ok") == "true"}


def origin_fields(origin):
    o = origin if isinstance(origin, dict) else {}
    t = o.get("type") if isinstance(o.get("type"), str) else "unknown"
    url = o.get("remote_url") if t == "registry" else o.get("url") or o.get("source")    # a registry origin's source is the registry's id
    return {"origin": t, "origin_url": url, "ref": o.get("ref"), "ref_kind": o.get("ref_kind"),
            "path": o.get("path") or None, "commit": o.get("commit"), "tree": o.get("tree"),
            "baseline": (o.get("baseline") or {}).get("files_sha") if isinstance(o.get("baseline"), dict) else None}


def origin_digest(origin):
    """What the plan binds of the origin a pack had before: the digest of its whole record (none for a new pack)."""
    return None if origin is None else hashlib.sha256(canon(origin).encode()).hexdigest()[:16]


def plan_for(opts, op, verb, g, old_exists, old, origin, research, replace_local=False, old_origin=None, draft=None, registry=None):
    """The plan of op; DRAFT ({run, generation, tip}) for an import from a run, whose plan has the lines of DRAFT_LABELS too; REGISTRY (the
    entry research.registry_entry read) for an import with --registry-entry, whose plan has the lines of REGISTRY_LABELS too."""
    rec = g.rec
    fields = origin_fields(origin)
    tl = rec.get("tool_list")
    extra = tool_fields(g.path) if g.kind == "tool" else {}
    labels = None
    if draft:
        extra = dict(extra, run=draft["run"], generation=draft["generation"], tip=draft["tip"])
        labels = LABELS + DRAFT_LABELS
    if registry:
        extra = dict(extra, registry_entry=registry["id"], entry_version=registry["version"], entry_digest=registry["digest"])
        labels = LABELS + REGISTRY_LABELS
    return Plan(opts, verb, g.kind, g.name, labels=labels, operation=op, old_approval=old if old_exists else None,
                old_origin=origin_digest(old_origin), new_content=g.hash,
                declaration=rec.get("compatible_providers"), tool_listing=tl.get("sha256", "")[:16] if isinstance(tl, dict) else None,
                exec=rec.get("exec", []), research=research, replace_local=replace_local, capability=getattr(opts, "capability", None), **fields, **extra)


def acquire(o, verb, name, url=None, source=None, ref=None, commit=None, path=""):
    """(stage, result) of the confined acquisition into a new private directory; the refusals of lib/packs_origin.py end the verb."""
    import packs_origin as PO
    work = private_dir("qargi-packs.")
    stage = os.path.join(work, "stage")
    try:
        if url is not None:
            res = PO.acquire_git(url, ref=ref, commit=commit, path=path or "", stage=stage, verb=verb, name=name or "-")
        else:
            res = PO.acquire_dir(source, path=path or "", stage=stage, verb=verb)
    except PO.Refused as e:
        shutil.rmtree(work, ignore_errors=True)
        sys.stdout.flush()
        raise Stop(PO._refuse(e))
    except PO.OriginError as e:
        shutil.rmtree(work, ignore_errors=True)
        fail("%s: %s" % (verb, e))
    except OSError as e:
        shutil.rmtree(work, ignore_errors=True)
        fail("%s: %s" % (verb, e.strerror or e))
    o.cleanup.append(work)
    return stage, res


def content_of(kind, stage, res, verb):
    """The pack in the stage: a skill is the stage directory with SKILL.md; a tool is the one JSON file of it."""
    if kind == "skill":
        if res.get("entry") == "blob" or not os.path.isfile(os.path.join(stage, "SKILL.md")):
            fail("a skill source is a directory with SKILL.md")
        return stage
    names = os.listdir(stage)
    if res.get("entry") == "tree" or len(names) != 1 or not os.path.isfile(os.path.join(stage, names[0])):
        fail("a tool source is a JSON file")
    return os.path.join(stage, names[0])


def name_in(kind, content):
    if kind == "skill":
        try:
            with open(os.path.join(content, "SKILL.md"), encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = re.match(r"name: *(.*)$", line.rstrip("\n"))
                    if m:
                        return m.group(1)
        except OSError:
            return ""
        return ""
    v = tool_doc(content).get("name")
    return v if isinstance(v, str) else ""


def tool_listing(o, content):
    if not o.tool_list_file:
        return None
    try:
        tl, notes = C.read_listing(o.tool_list_file, content)
    except C.ListingError as e:
        fail(C.R.vis(str(e)))
    for n in notes:
        sys.stderr.write("note: %s\n" % n)
    return tl


def git_origin(res, baseline):
    return {"type": "git", "url": res["url"], "ref": res.get("ref"), "ref_kind": res.get("ref_kind"), "commit": res["commit"],
            "path": res.get("path") or "", "tree": res.get("tree"), "fetched": res.get("fetched") or now(), "baseline": baseline}


def registry_usage(o, kind, src, verb):
    """The rules of --registry-entry ID before anything is read: a tool import of a draft file, ID an entry of a registry of MCP servers that
    catalog/sources.json lists (exit 2 otherwise), and --online (research-online-needed otherwise: the gate reads the entry again)."""
    if kind != "tool":
        fail("--registry-entry goes with qargi tool import FILE (the draft discover install wrote)", 2)
    if o.url_like(src) or o.ref or o.commit or o.path:
        fail("--registry-entry takes the draft file as SOURCE, with no --ref, --commit or --path", 2)
    import research as R
    import research_fetch as RF
    try:
        sources = RF.load_sources()[0]
        sid = R.parse_id(o.registry_entry, sources)[0]
    except RF.SourcesError as e:
        fail("%s: %s" % (verb, e))
    except ValueError as e:
        fail("--registry-entry %s: %s" % (esc(o.registry_entry), e), 2)
    if sources[sid]["kind"] != "registry" or sources[sid].get("entry_kind") != "mcp":
        fail("--registry-entry %s: the source %s is not a registry of MCP servers" % (esc(o.registry_entry), sid), 2)
    if not o.online:
        refuse("research-online-needed", [("verb", verb)], verb)


def draft_refused(verb, code, tool):
    """The first draft rule a tool draft breaks; a literal refusal.refuse("CODE", ...) for each code (the lint of lib/refusal.py reads them)."""
    sys.stdout.flush()
    pairs = [("verb", verb), ("tool", tool)]
    if code == "draft-binding":
        raise Stop(refusal.refuse("draft-binding", pairs))
    if code == "draft-write-ok":
        raise Stop(refusal.refuse("draft-write-ok", pairs))
    raise Stop(refusal.refuse("draft-policy", pairs))


def draft_rules(verb, content):
    """The rules every tool draft starts with (lib/tool_lint.py draft_problems: no vault binding, no write_ok, every policy always_ask) on the
    tool file at content, before any plan or request: the first one it breaks ends the verb (draft-binding, draft-write-ok, draft-policy)."""
    import tool_lint
    doc = C.read_tool(content)
    broken = tool_lint.draft_problems(doc)
    if broken:
        name = tool_lint.tool_name(content, doc)
        draft_refused(verb, broken[0], name if refusal.clean_text(name) else "?")


def live_draft(o, verb, src):
    """A member's draft is refused before anything is read (draft-live-source): an ordinary import reads a working copy as it is now, so a SOURCE
    or --path with a .qargi-drafts component, or a local SOURCE inside a run directory that the lead's registry of runs names, is taken in with
    --from-run RUN only, from the tip its verified apply recorded (lib/packs_run_draft.py live_source decides, from that registry)."""
    import packs_run_draft as D
    problem = D.live_source(None if o.url_like(src) else src, o.path, o.state, verb)
    if problem:
        refuse("draft-live-source", [("verb", verb), ("problem", problem)], verb)


def registry_origin(entry, draft, base):
    """The origin record of a tool taken in through the registry gate: the entry as the gate read it, the draft file it was read from, the baseline."""
    return {"type": "registry", "source": entry["source"], "entry": entry["entry"], "id": entry["id"], "version": entry["version"],
            "remote_url": entry["remote_url"], "repository": entry["repository"], "fetched": entry["fetched"],
            "entry_digest": entry["digest"], "draft": draft, "baseline": base}


def registry_gate(o, verb, content, ident=None):
    """The gate of --registry-entry ID (or of ident, the entry of a recorded registry origin that an update reads again), on the tool draft at
    content: the draft rules (lib/tool_lint.py draft_problems) before any request, then the entry read again (research.registry_entry,
    through lib/research_fetch.py, under online_grant: the member test and the audit line), and its remote URL compared with the draft's
    endpoint by scheme, host and port (research.same_origin; the path is printed, not compared). Returns the entry; a draft rule, a refused
    or failed read, an entry that is not listed or another server ends the verb."""
    import packs_origin as PO
    import research as R
    import research_fetch as RF
    ident = o.registry_entry if ident is None else ident
    draft_rules(verb, content)
    endpoint = tool_fields(content)["endpoint"]
    try:
        grant = RF.online_grant(verb, "%s entry=%s start" % (verb, ident))
        ent = R.registry_entry(ident, grant=grant, verb=verb, transport=o.transport)
    except PO.Refused as e:
        sys.stdout.flush()
        raise Stop(refuse_rule(e))
    except (RF.StateError, RF.SourcesError) as e:
        fail("%s: %s; nothing was planned" % (verb, e))
    except (LookupError, ValueError) as e:
        fail("%s: %s; nothing was planned" % (verb, e))
    say("registry entry %s: version %s, server %s (read now: %s; entry digest %s)"
        % (ident, ent["version"] or "unknown", ent["remote_url"] or "none", ent["fetched"], ent["digest"][:16]))
    if not ent["remote_url"] or not R.same_origin(ent["remote_url"], endpoint):
        say("the draft's endpoint %s is not on the server the entry gives (%s): scheme, host and port are compared"
            % (esc(endpoint or "none"), ent["remote_url"] or "the entry gives no remote URL"))
        refuse("research-entry-mismatch", [("verb", verb), ("report", ent["digest"][:12]), ("name", ident), ("moved", "remote-url")], verb)
    rest = R.endpoint_path(endpoint)
    if rest:
        say("the endpoint's path %s is not compared, it is yours to review (the entry gives the server only)" % esc(rest))
    return ent


def refuse_rule(e):
    """Print the refusal of a rule of the network boundary that stopped the read of an entry and return its exit status. A literal
    refusal.refuse("CODE", ...) for each code (the catalogue's lint reads them)."""
    if e.code == "member-lead-verb":
        return refusal.refuse("member-lead-verb", e.pairs)
    if e.code == "research-online-needed":
        return refusal.refuse("research-online-needed", e.pairs)
    if e.code == "research-host-not-listed":
        return refusal.refuse("research-host-not-listed", e.pairs)
    if e.code == "research-address-refused":
        return refusal.refuse("research-address-refused", e.pairs)
    if e.code == "research-budget":
        return refusal.refuse("research-budget", e.pairs)
    return refusal.refuse("research-source-unreachable", e.pairs)


def cmd_import(o):
    kind, src = o.args
    verb = "%s import" % kind
    require_lead(verb)
    if o.registry_entry is not None:
        registry_usage(o, kind, src, verb)       # before anything is read: the form, then --online
    if o.draft and kind != "tool":
        fail("--draft goes with qargi tool import FILE (a tool draft, as qargi discover install prints it)", 2)
    live_draft(o, verb, src)                     # before anything is read: a member's draft comes from its run, never from a working copy
    compat = compat_given(o)
    check_capability(o)
    select_research(o, verb)                     # --capability CAP without --research: the report its record holds
    research = check_research(o, verb)
    if o.url_like(src):
        stage, res = acquire(o, verb, o.name, url=src, ref=o.ref, commit=o.commit, path=o.path)
        srcrec = "%s@%s%s" % (res["url"], res["commit"], " path %s" % res["path"] if res.get("path") else "")
    else:
        if o.ref or o.commit:
            fail("--ref and --commit go with an https source", 2)
        stage, res = acquire(o, verb, o.name, source=src, path=o.path)
        srcrec = src + (" path %s" % o.path if o.path else "")
    content = content_of(kind, stage, res, verb)
    if o.draft:
        draft_rules(verb, content)               # a tool draft that discover wrote: no binding, no write_ok, every policy always_ask
    entry = registry_gate(o, verb, content) if o.registry_entry is not None else None

    def origin_for(base):
        if entry is not None:            # the identity the gate read, not what the draft says: an edit of the draft cannot change it
            return registry_origin(entry, os.path.abspath(src), base)
        if res.get("type") == "git":
            return git_origin(res, base)
        return {"type": "dir", "source": os.path.abspath(src), "path": res.get("path") or "", "fetched": now(), "baseline": base}
    return import_content(o, kind, verb, content, res, compat, research, srcrec, origin_for, registry=entry)


def import_content(o, kind, verb, content, res, compat, research, srcrec, origin_for, draft=None, registry=None):
    """Review, plan and (with the token and the owner's words) store the pack at content, acquired as res says (its files and exec). origin_for
    makes the origin record from the baseline of what was acquired; draft ({run, generation, tip}) names the run an import from a run read it
    from (lib/packs_run_draft.py), and its plan binds those too; registry, the entry the gate of --registry-entry read, is bound the same way."""
    ignored = False
    if kind == "skill" and os.path.lexists(os.path.join(content, ".pack.json")):
        ignored = True                       # qargi's own record of a library pack: not copied
    name = o.name or name_in(kind, content)
    if not SLUG.match(name or ""):
        fail("cannot work out a valid name; pass --name", 2)
    lib = o.lib()
    tl = tool_listing(o, content)
    if kind == "skill" and ignored:
        os.unlink(os.path.join(content, ".pack.json"))
    files = res.get("files") or {}
    if kind == "skill":
        files = {k: v for k, v in files.items() if k != ".pack.json"}
    execs = [x for x in (res.get("exec") or []) if x != ".pack.json"]
    base = baseline_of(files, execs)
    origin = origin_for(base)
    research_check(o, verb, name, url=res.get("url") if res.get("type") == "git" else None,
                   endpoint=tool_fields(content)["endpoint"] if kind == "tool" else None, kind=kind, path=res.get("path") or "", registry=registry)
    rec = new_record({}, source=srcrec, compatible_providers=compat, tool_list=tl, origin=origin,
                     tool_list_endpoint=tool_fields(content)["endpoint"] if tl is not None else None,
                     research={"report": research} if research else None, capability=capabilities_with({}, o.capability))
    lib.lock()
    try:
        if taken(lib, name):
            fail("%s already exists in the library (names are unique; pass --name or remove the old one)" % name)
        work = private_dir("qargi-packs-plan.")
        o.cleanup.append(work)
        try:
            g = Gen(work, kind, name, content, rec)
        except NotPlain as e:
            fail("%s: the staged source holds %s; nothing was stored" % (verb, e))
        say("== review of %s %s from %s" % (kind, name, esc(srcrec)))
        if ignored:
            say("note: the source's top-level .pack.json is qargi's own record of a library pack: it is ignored and not copied (the pack gets a new record from this import)")
        if review(kind, g.path, name):
            refuse_nested(kind, g.path, name, verb)
            sys.stderr.write("refused: fix the source first\n")
            raise Stop(1)
        plan = plan_for(o, "import", verb, g, False, None, origin, research, draft=draft, registry=registry)
        flags = research_flags(o)
        scripts = scripts_in(g.path) if kind == "skill" else []
        if flags and scripts and not o.approved:
            # Q2: a first import of a skill with scripts whose research report has a flag; the owner decides, so the exact bytes acquired stay
            # readable until the plan is applied or expires (the kept copy of the plan, as for a long update diff)
            kept = kept_for_reading(lib, plan.token, g.path, verb)
            say("research flags %s and %d script(s): the exact content is kept for reading at %s until the plan is applied or expires; read the "
                "scripts there before you approve" % (esc(", ".join(flags)), len(scripts), esc(kept)))
        elif not o.approved:
            drop_staged(lib, os.path.basename(g.path))  # a new plan with nothing to keep: the copy of an earlier plan of this pack goes
        plan.show()
        if not plan.gate("store it with"):
            return 0
        it, where = start(lib, kind, name, False, None, "%s-import" % kind,
                          "%s from %s token %s%s%s" % (name, srcrec, plan.token, " research %s" % research if research else "",
                                                     " capability %s" % o.capability if o.capability else ""), o)
        g2 = Gen(where, kind, name, content, rec, txn=it["id"])
        if g2.hash != g.hash:
            refuse("plan-stale", [("verb", verb), ("moved", "new-content"), ("token", plan.token)], verb)
        it["new"] = g2.hash
        transact(lib, where, it)
        drop_staged(lib, os.path.basename(g.path))      # the copies kept for reading the plans of this pack: applied, they go
        say("stored %s %s (content %s); link it to a scope to attach it" % (kind, name, g2.hash))
        return 0
    finally:
        lib.unlock()


def live_state(lib, kind, name, verb):
    p = lib.item(kind, name)
    if not os.path.lexists(p):
        fail("no such %s in the library" % kind)
    rec = record(p)
    return p, rec, C.approved_of(p), C.content_hash(p)


def cmd_seal(o):
    kind, name = o.args
    verb = "%s seal" % kind
    require_lead(verb)
    lib = o.lib()
    lib.lock()
    try:
        p, rec, old, have = live_state(lib, kind, name, verb)
        old_exists = True
        if o.compat is not None:
            compat = compat_given(o)
        else:
            cur = C.compat_of(p)
            if not cur:
                fail("%s declares no compatible_providers; seal it with --compatible LIST (the providers that can use it: runtime or family names "
                     "separated by commas, or any)" % name)
            compat = json.loads(cur)
        curtl = rec.get("tool_list") if kind == "tool" else None
        tl, tle, dropped = listing_for(o, kind, rec, p)
        work = private_dir("qargi-packs-plan.")
        o.cleanup.append(work)
        say("== review of %s %s" % (kind, name))
        if dropped:
            say(dropped)
        try:
            g = Gen(work, kind, name, p, new_record(rec, compatible_providers=compat, tool_list=tl, tool_list_endpoint=tle))
        except NotPlain:
            review(kind, p, name)                     # the review of the library copy says what is not a plain file
            refuse_nested(kind, p, name, verb)
            sys.stderr.write("refused: fix it first\n")
            raise Stop(1)
        if review(kind, g.path, name):
            refuse_nested(kind, g.path, name, verb)
            sys.stderr.write("refused: fix it first\n")
            raise Stop(1)
        curc = C.compat_of(p)
        newc = canon(sorted(set(compat))) if isinstance(compat, list) else canon(compat)
        if o.compat is not None and newc != curc:
            say("compatible_providers changes: %s -> %s" % (curc or "(none)", newc))
        if o.tool_list_file and tl != curtl:
            was = curtl.get("sha256", "")[:16] if isinstance(curtl, dict) else "(none)"
            say("tool listing changes: %s -> %s" % (was, tl.get("sha256", "")[:16]))
        if kind == "tool":
            tool_changes(p, g.path, curtl, tl)
        plan = plan_for(o, "seal", verb, g, old_exists, old, rec.get("origin"), (rec.get("research") or {}).get("report") if isinstance(rec.get("research"), dict) else None,
                        old_origin=rec.get("origin"))
        plan.show()
        if not plan.gate("approve this content with"):
            return 0
        it, where = start(lib, kind, name, True, old, "%s-seal" % kind, "%s %s token %s" % (name, g.hash, plan.token), o)
        try:
            g2 = Gen(where, kind, name, p, new_record(rec, compatible_providers=compat, tool_list=tl, tool_list_endpoint=tle), txn=it["id"])
        except NotPlain:
            refuse("plan-stale", [("verb", verb), ("moved", "new-content"), ("token", plan.token)], verb)
        if g2.hash != g.hash:
            refuse("plan-stale", [("verb", verb), ("moved", "new-content"), ("token", plan.token)], verb)
        it["new"] = g2.hash
        transact(lib, where, it)
        say("sealed %s %s (content %s)" % (kind, name, g2.hash))
        return 0
    finally:
        lib.unlock()


def listing_for(o, kind, rec, content):
    """(tool_list, the endpoint it was taken for, a line saying it was dropped or ""): a listing given with --tool-list FILE is taken for the
    content's endpoint; the record's is kept only while the endpoint is the one it was recorded for (a record that does not say is not
    trusted), since what a server's listing says of its tools is no evidence about another server."""
    if kind != "tool":
        return None, None, ""
    ep = tool_fields(content)["endpoint"]
    if o.tool_list_file:
        return tool_listing(o, content), ep, ""
    tl, tle = rec.get("tool_list"), rec.get("tool_list_endpoint")
    if tl is None:
        return None, None, ""
    if tle == ep:
        return tl, tle, ""
    return None, None, ("tool listing: dropped: it was recorded for the endpoint %s and the endpoint is %s; a tool that runs unattended needs "
                        "a listing of this server (--tool-list FILE)" % (esc(tle or "(not recorded)"), esc(ep or "none")))


def take_copy(lib, kind, name, where, verb):
    """A private copy of the live pack and its record in where, read once; its approval must be present and match its content hash. The old
    side of an update is reviewed and compared from it, never from the live library."""
    p = lib.item(kind, name)
    copy = os.path.join(where, name) if kind == "skill" else os.path.join(where, name + ".json")
    if not os.path.lexists(C.record_of(p)):
        refuse("library-unapproved", [("verb", verb), ("name", name)], verb)
    try:
        why = plain_copy(p, copy, file_mode=0o644 if kind == "tool" else None) or plain_copy_record(C.record_of(p), C.record_of(copy))
    except OSError as e:
        why = e.strerror or str(e)
    if why:
        fail("%s: the library copy of %s holds %s; nothing was changed" % (verb, name, why))
    want = C.approved_of(copy)
    if not want:
        refuse("library-unapproved", [("verb", verb), ("name", name)], verb)
    if C.content_hash(copy) != want:
        refuse("library-drift", [("verb", verb), ("name", name)], verb)
    return copy, record(copy), want


def tool_changes(old_path, new_path, old_tl=None, new_tl=None):
    """Every change of the endpoint, a binding, a policy, a hint of the listing or the listing itself, one line each."""
    a, b = tool_fields(old_path), tool_fields(new_path)
    lines = []
    if a["endpoint"] != b["endpoint"]:
        lines.append("endpoint: %s -> %s" % (esc(a["endpoint"] or "none"), esc(b["endpoint"] or "none")))
    if a["vault_bindings"] != b["vault_bindings"]:
        lines.append("vault bindings: %s -> %s" % (esc(", ".join(a["vault_bindings"]) or "none"), esc(", ".join(b["vault_bindings"]) or "none")))
    for k in sorted(set(a["policies"]) | set(b["policies"])):
        if a["policies"].get(k) != b["policies"].get(k):
            lines.append("policy %s: %s -> %s" % (esc(k), esc(a["policies"].get(k) or "none"), esc(b["policies"].get(k) or "none")))
    if a["write_ok"] != b["write_ok"]:
        lines.append("write_ok: %s -> %s" % (a["write_ok"], b["write_ok"]))
    ta = (old_tl or {}).get("tools") if isinstance(old_tl, dict) else None
    tb = (new_tl or {}).get("tools") if isinstance(new_tl, dict) else None
    if ta != tb:
        for k in sorted(set(ta or {}) | set(tb or {})):
            if (ta or {}).get(k) != (tb or {}).get(k):
                lines.append("listing hints of %s: %s -> %s" % (esc(k), esc(canon((ta or {}).get(k))), esc(canon((tb or {}).get(k)))))
    if lines:
        say("tool changes:")
        for ln in lines:
            say("  " + ln)


def update_refusals(lib, kind, name, verb, o, set_origin=False):
    """The refusals of an update, before anything is fetched: drift, an origin that cannot be fetched or is not confirmed, a local fork."""
    p, rec, old, have = live_state(lib, kind, name, verb)
    if not old:
        refuse("library-unapproved", [("verb", verb), ("name", name)], verb)
    if old != have:
        refuse("library-drift", [("verb", verb), ("name", name)], verb)
    if set_origin:
        return p, rec, old, []
    t = origin_type(rec)
    if t in UNFETCHABLE:
        refuse("origin-none", [("verb", verb), ("name", name), ("origin", t)], verb)
    if t in UNCONFIRMED:
        refuse("origin-unconfirmed", [("verb", verb), ("name", name), ("origin", t)], verb)
    if t == "baseline":
        fail("%s: %s is a pack qargi ships; qargi packs seed updates it" % (verb, name))
    if t == "registry" and (kind != "tool" or not isinstance(rec["origin"].get("id"), str)):
        fail("%s: the registry origin of %s names no entry of a tool; nothing was changed" % (verb, name))
    if t not in ("git", "registry") or (t == "git" and not isinstance(rec["origin"].get("url"), str)):
        fail("%s: an origin of type %s is not updated by this verb; nothing was changed" % (verb, esc(t)))
    fork = fork_files(kind, files_of(p), C.exec_files(p), rec["origin"].get("baseline"))
    if fork and not o.replace_local:
        refuse("library-local-fork", [("verb", verb), ("name", name), ("files", ",".join(fork))], verb)
    return p, rec, old, fork


def text_diff(old_path, new_path, kind):
    """Unified diff lines of the text files that differ, scripts first; every line escaped."""
    def files(p):
        if kind == "tool":
            return {"(the tool)": p}
        return {C.to_s(r): os.path.join(p, C.to_s(r)) for r, st, _ in C.walk(C.to_b(p)) if stat.S_ISREG(st.st_mode) and r != b".pack.json"}
    a, b = files(old_path), files(new_path)
    scripts = set(C.exec_files(new_path)) | {k for k in b if k.endswith((".sh", ".py", ".js", ".rb"))}
    out = []

    def read(path):
        with open(path, "rb") as f:
            return f.read()
    for k in sorted(set(a) | set(b), key=lambda k: (k not in scripts, k)):
        x = read(a[k]) if k in a else b""
        y = read(b[k]) if k in b else b""
        if x == y:
            continue
        xs = x.decode("utf-8", "replace").splitlines()
        ys = y.decode("utf-8", "replace").splitlines()
        for ln in difflib.unified_diff(xs, ys, "a/" + k if k in a else "/dev/null", "b/" + k if k in b else "/dev/null", lineterm=""):
            out.append("  " + esc(ln))
    return out


def file_changes(kind, old_path, new_path):
    a, b = files_of(old_path), files_of(new_path)
    if kind == "tool":
        a, b = {"(the tool)": list(a.values())[0]}, {"(the tool)": list(b.values())[0]}
    ax, bx = set(C.exec_files(old_path)), set(C.exec_files(new_path))
    lines = []
    scripts = bx | {k for k in b if k.endswith((".sh", ".py", ".js", ".rb"))}
    for k in sorted(set(a) | set(b), key=lambda k: (k not in scripts, k)):
        if k not in a:
            lines.append("added    %s%s" % (esc(k), " (executable)" if k in bx else ""))
        elif k not in b:
            lines.append("removed  %s" % esc(k))
        else:
            if a[k] != b[k]:
                lines.append("changed  %s" % esc(k))
            if (k in ax) != (k in bx):
                lines.append("mode     %s: %s" % (esc(k), "now executable" if k in bx else "no longer executable"))
    return lines


def staged_root(lib):
    return os.path.join(lib.state, "packs", "staged")


def drop_staged(lib, base, keep=None):
    """Remove the kept copies of the plans of one pack (base: the name of its kept tree, NAME for a skill, NAME.json for a tool), but keep's: a new
    plan replaces the copy of an earlier one, and an apply removes them all."""
    root = staged_root(lib)
    try:
        names = os.listdir(root)
    except OSError:
        return
    for n in names:
        q = os.path.join(root, n)
        try:
            if n != keep and not os.path.islink(q) and os.path.isdir(q) and os.listdir(q) == [base]:
                shutil.rmtree(q, ignore_errors=True)
        except OSError:
            pass


def keep_staged(lib, token, path):
    """The staged tree, kept for reading at a private path until the plan is applied or expires; older ones are removed, and so are the copies of
    earlier plans of the same pack (a new plan)."""
    root = staged_root(lib)
    os.makedirs(root, mode=0o700, exist_ok=True)
    st = os.lstat(root)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
        fail("%s is not a private directory of this user; the review copy is not kept there" % esc(root))
    cutoff = time.time() - STAGED_DAYS * 86400
    for n in os.listdir(root):
        q = os.path.join(root, n)
        try:
            if os.lstat(q).st_mtime < cutoff:
                shutil.rmtree(q, ignore_errors=True)
        except OSError:
            pass
    dest = os.path.join(root, token)
    kept = os.path.join(dest, os.path.basename(path))
    try:
        st = os.lstat(dest)
        same = (stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not stat.S_IMODE(st.st_mode) & 0o077 and os.path.lexists(kept)
                and not os.path.islink(kept) and files_of(kept) == files_of(path) and C.exec_files(kept) == C.exec_files(path)
                and sorted(os.listdir(dest)) == [os.path.basename(path)])
    except OSError:
        same = False
    if not same:                             # absent, or not what this plan stages: made again from the staged tree
        if os.path.lexists(dest):
            if os.path.isdir(dest) and not os.path.islink(dest):
                shutil.rmtree(dest)
            else:
                os.unlink(dest)
        os.mkdir(dest, 0o700)
        plain_copy(path, kept)
    drop_staged(lib, os.path.basename(path), keep=token)
    return dest


def kept_for_reading(lib, token, path, verb):
    """keep_staged, then the kept copy verified again against the staged tree the review read (every file's bytes and the executable files): the
    path returned is the one the review names. A copy that is not those bytes ends the verb, and no token is printed."""
    dest = keep_staged(lib, token, path)
    kept = os.path.join(dest, os.path.basename(path))
    if os.path.islink(kept) or files_of(kept) != files_of(path) or C.exec_files(kept) != C.exec_files(path):
        fail("%s: the copy kept for reading at %s is not the content the review read; nothing was planned" % (verb, esc(kept)))
    return kept


def scripts_in(path):
    """The files of a skill the review calls scripts (executable, or of a script suffix: lib/packs_check.py skill_review)."""
    out = []
    for rel, st, _ in C.walk(C.to_b(path)):
        if stat.S_ISREG(st.st_mode) and rel != b".pack.json" and (st.st_mode & 0o111 or os.path.basename(rel).endswith(C.SCRIPT_SUFFIX)):
            out.append(C.to_s(rel))
    return sorted(out)


def research_flags(o):
    """The flags of the selected report a script review decides by: those of the research module's vocabulary, and `unrecognised flags`
    for any other value (research.review_flags), so a report holding only text it should not still counts as flagged."""
    doc = getattr(o, "research_doc", None)
    if not doc:
        return []
    import research as R
    return R.review_flags(doc)


def cmd_update(o):
    kind, name = o.args
    verb = "%s update" % kind
    require_lead(verb)
    if not SLUG.match(name):
        fail("not a pack name: %s" % esc(name), 2)
    check_capability(o)
    select_research(o, verb)                     # --capability CAP without --research: the report its record holds
    research = check_research(o, verb)
    if o.set_origin:
        return set_origin(o, kind, name, verb)
    if o.path:
        fail("--path goes with --set-origin (an update keeps the path of its origin)", 2)
    lib = o.lib()
    oldwork = private_dir("qargi-packs-old.")
    o.cleanup.append(oldwork)
    lib.lock()                               # an unfinished transaction is completed or rolled back before the library is judged
    try:                                     # the old generation, its approval and its origin are taken together, under the lock
        p, rec, old, fork = update_refusals(lib, kind, name, verb, o)
        oldp, oldrec, _ = take_copy(lib, kind, name, oldwork, verb)
    finally:
        lib.unlock()
    origin = oldrec["origin"]
    if origin.get("type") == "registry":
        return update_registry(o, lib, kind, name, verb, old, origin, oldp, oldrec, research)
    if o.online:
        fail("%s: --online goes with the update of a tool whose origin is a registry entry (its gate reads the entry again); %s %s has a git "
             "origin, which is fetched without it" % (verb, kind, name), 2)
    ref = o.ref if o.ref else (None if o.commit else origin.get("ref"))
    if not o.commit and not ref and not origin.get("ref") and origin.get("commit"):
        fail("%s: %s is pinned to commit %s; give --ref REF or --commit SHA" % (verb, name, origin["commit"]), 2)
    if o.ref and o.ref != origin.get("ref"):
        say("ref: %s -> %s" % (esc(origin.get("ref") or "none"), esc(o.ref)))
    stage, res = acquire(o, verb, name, url=origin["url"], ref=ref, commit=o.commit, path=origin.get("path") or "")
    content = content_of(kind, stage, res, verb)
    _point("acquired")
    base = baseline_of(res.get("files") or {}, res.get("exec") or [])
    neworigin = dict(origin)
    neworigin.update(git_origin(res, base))
    if not o.ref and not o.commit:
        neworigin["ref"] = origin.get("ref")
    return update_apply(o, lib, kind, name, verb, old, origin, oldp, oldrec, content, research, neworigin,
                        at_origin=res["commit"] == origin.get("commit"),
                        nothing="nothing to update: %s %s is at commit %s of its origin, with the same content" % (kind, name, res["commit"]),
                        source="%s@%s%s" % (res["url"], res["commit"], " path %s" % res["path"] if res.get("path") else ""),
                        origin_line="origin: %s ref %s (%s) commit %s -> %s" % (esc(origin["url"]), esc(neworigin.get("ref") or "none"),
                                                                               esc(res.get("ref_kind") or "commit"), esc(origin.get("commit") or "none"), res["commit"]),
                        detail="%s commit %s" % (name, res["commit"]), done="to commit %s" % res["commit"],
                        research_args={"url": res["url"], "path": res.get("path") or ""})


def update_registry(o, lib, kind, name, verb, old, origin, oldp, oldrec, research):
    """The update of a tool whose origin is a registry entry (imported with --registry-entry ID --online): the draft file it was imported
    from is read again, confined, and goes through the gate of the import again (the draft rules, the entry read again with --online, its
    server compared with the draft's endpoint); the plan binds the entry as the import's does, and the review and the diff are the git
    origin's."""
    if o.ref or o.commit:
        fail("%s: %s %s comes from the registry entry %s: --ref and --commit go with a git origin" % (verb, kind, name, esc(origin["id"])), 2)
    if not o.online:
        refuse("research-online-needed", [("verb", verb)], verb)
    draft = origin.get("draft")
    if not isinstance(draft, str) or not os.path.isabs(draft) or not os.path.isfile(draft):
        fail("%s: the draft %s that %s %s was imported from is not there; nothing was changed (qargi discover install %s --online writes one)"
             % (verb, esc(draft if isinstance(draft, str) else "(not recorded)"), kind, name, esc(origin["id"])))
    live_draft(o, verb, draft)                   # a member's draft comes from its run, never from a working copy
    stage, res = acquire(o, verb, name, source=draft)
    content = content_of(kind, stage, res, verb)
    entry = registry_gate(o, verb, content, origin["id"])
    _point("acquired")
    neworigin = dict(origin)
    neworigin.update(registry_origin(entry, draft, baseline_of(res.get("files") or {}, res.get("exec") or [])))
    return update_apply(o, lib, kind, name, verb, old, origin, oldp, oldrec, content, research, neworigin,
                        at_origin=entry["digest"] == origin.get("entry_digest"),
                        nothing="nothing to update: %s %s is at version %s of its entry %s, with the same content" % (
                            kind, name, entry["version"] or "unknown", entry["id"]),
                        source=draft,
                        origin_line="origin: registry entry %s version %s -> %s (entry digest %s -> %s)" % (
                            esc(origin["id"]), esc(origin.get("version") or "unknown"), entry["version"] or "unknown",
                            esc((origin.get("entry_digest") or "none")[:16]), entry["digest"][:16]),
                        detail="%s entry %s version %s" % (name, entry["id"], entry["version"] or "unknown"),
                        done="to version %s of its entry" % (entry["version"] or "unknown"), registry=entry)


def update_apply(o, lib, kind, name, verb, old, origin, oldp, oldrec, content, research, neworigin, at_origin, nothing, source, origin_line,
                 detail, done, registry=None, research_args=None):
    """Under the lock: the library is judged again (it must be the generation the update was planned against), then the new content is
    reviewed, diffed, planned and, with the token and the owner's words, published. at_origin: the origin gave what the record holds."""
    lib.lock()
    try:
        p, rec, now_old, fork = update_refusals(lib, kind, name, verb, o)
        moved = [lbl for lbl, same in (("old-approval", now_old == old), ("old-origin", canon(rec.get("origin")) == canon(origin))) if not same]
        if moved:                            # the library moved while the origin was fetched: this is no longer the update that was planned
            refuse("plan-stale", [("verb", verb), ("moved", ",".join(moved))], verb)
        same = files_of(content) == files_of(oldp) if kind == "skill" else list(files_of(content).values()) == list(files_of(oldp).values())
        if at_origin and same and C.exec_files(content) == C.exec_files(oldp):
            say(nothing)
            nothing_out(o, verb)
            return 0
        research_check(o, verb, name, endpoint=tool_fields(content)["endpoint"] if kind == "tool" else None, kind=kind, registry=registry,
                       **(research_args or {}))
        tl, tle, dropped = listing_for(o, kind, oldrec, content)
        rec2 = new_record(oldrec, source=source, origin=neworigin, research={"report": research} if research else None, tool_list=tl, tool_list_endpoint=tle,
                          capability=capabilities_with(oldrec, o.capability))
        work = private_dir("qargi-packs-plan.")
        o.cleanup.append(work)
        try:
            g = Gen(work, kind, name, content, rec2)
        except NotPlain as e:
            fail("%s: the staged source holds %s; nothing was changed" % (verb, e))
        say("== update of %s %s" % (kind, name))
        say(origin_line)
        if fork:
            say("local changes replaced (--replace-local): %s" % ", ".join(esc(f) for f in fork))
        changes = file_changes(kind, oldp, g.path)
        say("files:" if changes else "files: none changed")
        for ln in changes:
            say("  " + ln)
        if kind == "tool":
            if dropped:
                say(dropped)
            tool_changes(oldp, g.path, oldrec.get("tool_list"), g.rec.get("tool_list"))
        say("== review of the new content (new: what the review of the approved content did not say)")
        oldtext, _ = C.review(kind, oldp, name=name)
        if review(kind, g.path, name, prefix_old=set(oldtext.split("\n"))):
            refuse_nested(kind, g.path, name, verb)
            sys.stderr.write("refused: the new content fails its review; nothing was changed\n")
            raise Stop(1)
        diff = text_diff(oldp, g.path, kind)
        plan = plan_for(o, "update", verb, g, True, old, neworigin, research, replace_local=bool(o.replace_local), old_origin=origin, registry=registry)
        if len(diff) > DIFF_MAX:
            where = kept_for_reading(lib, plan.token, g.path, verb)
            say("diff: %d lines, more than %d: not printed; the new content is kept for reading at %s until the plan is applied or expires" % (len(diff), DIFF_MAX, esc(where)))
        elif diff:
            say("diff:")
            for ln in diff:
                say(ln)
        plan.show()
        if not plan.gate():
            return 0
        it, where = start(lib, kind, name, True, old, "%s-update" % kind,
                          "%s token %s%s%s" % (detail, plan.token, " research %s" % research if research else "",
                                               " capability %s" % o.capability if o.capability else ""), o)
        g2 = Gen(where, kind, name, content, rec2, txn=it["id"])
        if g2.hash != g.hash:
            refuse("plan-stale", [("verb", verb), ("moved", "new-content"), ("token", plan.token)], verb)
        it["new"] = g2.hash
        transact(lib, where, it)
        drop_staged(lib, os.path.basename(g.path))
        say("updated %s %s %s (content %s); its links are kept" % (kind, name, done, g2.hash))
        follow_ups(lib, kind, name)
        return 0
    finally:
        lib.unlock()


def set_origin(o, kind, name, verb):
    if not (o.ref or o.commit):
        fail("--set-origin needs --ref REF or --commit SHA", 2)
    if o.replace_local or o.research not in (None, "none"):
        fail("--set-origin changes no content: it takes no --replace-local or --research", 2)
    lib = o.lib()
    lib.lock()
    try:
        _, rec0, old0, _ = update_refusals(lib, kind, name, verb, o, set_origin=True)
    finally:
        lib.unlock()
    stage, res = acquire(o, verb, name, url=o.set_origin, ref=o.ref, commit=o.commit, path=o.path)
    content = content_of(kind, stage, res, verb)
    lib.lock()
    try:
        p, rec, old, _ = update_refusals(lib, kind, name, verb, o, set_origin=True)
        moved = [lbl for lbl, same in (("old-approval", old == old0), ("old-origin", canon(rec.get("origin")) == canon(rec0.get("origin")))) if not same]
        if moved:
            refuse("plan-stale", [("verb", verb), ("moved", ",".join(moved))], verb)
        files = res.get("files") or {}
        base = baseline_of(files, res.get("exec") or [])
        origin = git_origin(res, base)
        differs = fork_files(kind, files_of(p), C.exec_files(p), base)
        work = private_dir("qargi-packs-plan.")
        o.cleanup.append(work)
        g = Gen(work, kind, name, p, new_record(rec, origin=origin), bind_exec="exec" in rec)
        if g.hash != old:
            refuse("library-drift", [("verb", verb), ("name", name)], verb)
        say("== origin of %s %s" % (kind, name))
        hint = rec.get("source")
        say("was: %s%s" % (origin_type(rec), " (source hint: %s)" % esc(hint) if hint and origin_type(rec) in UNCONFIRMED else ""))
        say("origin: %s ref %s (%s) commit %s path %s" % (esc(res["url"]), esc(res.get("ref") or "none"), esc(res.get("ref_kind") or "commit"),
                                                       res["commit"], esc(res.get("path") or "(top)")))
        if differs:
            say("comparison: differs: the library copy is a local fork of that tree in %s" % ", ".join(esc(f) for f in differs))
        else:
            say("comparison: matches: the library copy is that tree; the baseline is established")
        say("content: unchanged (%s)" % old)
        plan = plan_for(o, "set-origin", verb, g, True, old, origin, (rec.get("research") or {}).get("report") if isinstance(rec.get("research"), dict) else None,
                        old_origin=rec.get("origin"))
        plan.show()
        if not plan.gate():
            return 0
        it, where = start(lib, kind, name, True, old, "%s-set-origin" % kind, "%s %s commit %s token %s" % (name, res["url"], res["commit"], plan.token), o)
        g2 = Gen(where, kind, name, p, new_record(rec, origin=origin), txn=it["id"], bind_exec="exec" in rec)
        if g2.hash != old:
            refuse("plan-stale", [("verb", verb), ("moved", "new-content"), ("token", plan.token)], verb)
        it["new"] = g2.hash
        transact(lib, where, it)
        say("origin of %s %s set (%s)" % (kind, name, "a local fork" if differs else "matches"))
        return 0
    finally:
        lib.unlock()


def follow_ups(lib, kind, name):
    """The projects whose roles the pack reaches by a link, and what renders them again (as packs seed prints it)."""
    try:
        with open(os.path.join(lib.packs, "links.json"), encoding="utf-8") as f:
            links = json.load(f).get("links", [])
    except (OSError, ValueError, AttributeError):
        return
    try:
        allp = sorted(n[:-5] for n in os.listdir(os.path.join(lib.conf, "projects")) if n.endswith(".json"))
    except OSError:
        allp = []
    reached = set()
    for ln in links if isinstance(links, list) else []:
        if isinstance(ln, dict) and ln.get("pack") == "%s:%s" % (kind, name):
            reached.update([ln["project"]] if ln.get("project") else allp)
    for prj in sorted(reached):
        try:
            import provider
            rt = provider.layout(provider.provider_of_project(prj, lib.conf, "local")).get("render_target")
        except Exception:  # noqa: BLE001
            rt = None
        if rt:
            say("next: qargi packs apply --target %s %s" % (rt, prj))


def cmd_new(o):
    kind, name = o.args
    verb = "%s new" % kind
    require_lead(verb)
    compat = compat_given(o)
    lib = o.lib()
    lib.lock()
    try:
        if os.path.lexists(lib.item(kind, name)):
            fail("%s already exists in the library (names are unique)" % name)
        if taken(lib, name):
            fail("%s is already used by another pack (skills, tools, media and generators share one namespace)" % name)
        work = private_dir("qargi-packs-new.")
        o.cleanup.append(work)
        if kind == "skill":
            src = os.path.join(work, "src")
            os.mkdir(src, 0o755)
            _write(os.path.join(src, "SKILL.md"), (TEMPLATE_SKILL % (name, name)).encode(), 0o644)
        else:
            src = os.path.join(work, "src.json")
            _write(src, (json.dumps(dict(TEMPLATE_TOOL, name=name), indent=2) + "\n").encode(), 0o644)
        it, where = start(lib, kind, name, False, None, "%s-new" % kind, name, o)
        g = Gen(where, kind, name, src, new_record({}, source="created", compatible_providers=compat, origin={"type": "created"}), txn=it["id"])
        it["new"] = g.hash
        transact(lib, where, it)
        say("created %s %s: %s (compatible_providers: %s)" % (kind, name, lib.item(kind, name), ", ".join(compat) if isinstance(compat, list) else compat))
        say("edit it, then link it: qargi %s link %s --scope S ..." % (kind, name))
        return 0
    finally:
        lib.unlock()


def cmd_seed_one(o):
    name, shipped = o.args
    require_lead("packs seed")
    compat = compat_given(o)
    kind = o.kind or "skill"
    if kind not in DIR_KINDS:
        fail("--kind is skill, medium or generator (the kinds qargi ships)", 2)
    lib = o.lib()
    if not o.held:
        lib.lock()
    try:
        live = lib.item(kind, name)
        if kind in ("medium", "generator"):
            os.makedirs(os.path.dirname(live), mode=0o755, exist_ok=True)    # media/ and generators/ are made by the first pack of the kind the library gets
        old_exists = os.path.lexists(live)
        old = C.approved_of(live) if old_exists else None
        detail = "%s %s%s (content %s)" % (o.detail or "seed", "" if kind == "skill" else kind + " ", name, o.hash)
        it, where = start(lib, kind, name, old_exists, old, "packs-seed", detail, o)
        rec = new_record(record(live) if old_exists else {}, source=o.source, compatible_providers=compat,
                         origin={"type": "baseline", "version": o.version}, shipped=o.hash, research=None)
        rec = {k: v for k, v in rec.items() if k in ("kind", "source", "compatible_providers", "origin", "shipped", "stored")}
        try:
            g = Gen(where, kind, name, shipped, rec, txn=it["id"])
        except NotPlain as e:
            shutil.rmtree(where, ignore_errors=True)
            fail("the shipped pack %s holds %s" % (name, e))
        if g.hash != o.hash:
            shutil.rmtree(where, ignore_errors=True)
            fail("the shipped pack %s hashes as %s, not as its plan said (%s); nothing was stored" % (name, g.hash, o.hash))
        it["new"] = g.hash
        transact(lib, where, it)
        return 0
    finally:
        if not o.held:
            lib.unlock()


def cmd_hash(o):
    path, = o.args
    compat = o.compat if o.compat is not None else None
    say(C.content_hash(path, compat=compat, bind_exec=True))
    return 0


def cmd_recover(o):
    require_lead("packs recover")
    lib = o.lib()
    if o.held:
        recover(lib)
    else:
        lib.lock()
        lib.unlock()
    return 0


def verified_root(lib):
    """STATE/packs/verified: the private directory the verified generations of the delivery paths live in."""
    root = os.path.join(lib.state, "packs", "verified")
    os.makedirs(root, mode=0o700, exist_ok=True)
    st = os.lstat(root)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
        fail("%s is not a private directory of this user; nothing is delivered from it" % esc(root))
    return root


def generation_ok(final, kind, name, want):
    """True when the directory final holds exactly the pack (and its record) whose approval is want, matching it, with a passing review."""
    try:
        st = os.lstat(final)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            return False
        names = sorted(os.listdir(final))
    except OSError:
        return False
    copy = os.path.join(final, name) if kind == "skill" else os.path.join(final, name + ".json")
    if names != ([name] if kind == "skill" else sorted([name + ".json", name + ".pack.json"])) or os.path.islink(copy):
        return False
    return C.approved_of(copy) == want and C.content_hash(copy) == want and C.review(kind, copy, name=name)[1] == 0


def cmd_snapshot(o):
    """The verified generation of a pack: a copy read once into scratch storage of this verb, whose approval is present and matches it and
    whose review passes, then (and only then) published as STATE/packs/verified/KIND-NAME-APPROVAL, which the cloud render copies from and
    `packs load` points at; its path is printed. A change of the library after the check reaches nothing, and a copy that fails is
    discarded. A generation that is there already is used only when it verifies again, also one another snapshot of the pack published
    meanwhile (a rename that meets one that does not verify is refused cleanly); others of the pack (KIND-NAME-APPROVAL, the approval alone
    after the name, so never a generation of a pack whose name begins like this one) older than a week are removed."""
    kind, name = o.args
    verb = o.verb or "packs render"
    lib = o.lib()
    p = lib.item(kind, name)
    if not os.path.lexists(p):
        fail("attached pack %s:%s is not in the library" % (kind, name))
    root = verified_root(lib)
    scratch = tempfile.mkdtemp(prefix=".scratch.", dir=root)
    o.cleanup.append(scratch)
    copy, _, want = take_copy(lib, kind, name, scratch, verb)
    if C.review(kind, copy, name=name)[1]:
        refuse_nested(kind, copy, name, verb)
        fail("attached pack %s:%s fails its review (qargi %s show %s); it is not delivered" % (kind, name, kind, name))
    final = os.path.join(root, "%s-%s-%s" % (kind, name, want))
    # final is printed only after one of two things: generation_ok verified what is there, or this verified copy was renamed there. A generation that
    # does not verify is removed first; whatever appears at the name after that (another snapshot's, or a damaged or incomplete directory) meets the
    # rename, which replaces only an empty directory, and is used only when it verifies.
    if not generation_ok(final, kind, name, want):
        if os.path.lexists(final):
            try:
                if os.path.isdir(final) and not os.path.islink(final):
                    shutil.rmtree(final)
                else:
                    os.unlink(final)
            except OSError:
                pass                    # gone meanwhile, or not removable: the rename below meets it and verifies it
        os.chmod(scratch, 0o700)
        try:
            os.rename(scratch, final)
        except OSError as e:
            # another snapshot of the pack published its generation first: the same content, used when it verifies, else refused (nothing delivered)
            if not generation_ok(final, kind, name, want):
                fail("attached pack %s:%s: its verified generation could not be published at %s (%s), and what is there does not verify; "
                     "it is not delivered" % (kind, name, esc(final), esc(e.strerror or str(e))))
    cutoff = time.time() - STAGED_DAYS * 86400
    prefix = "%s-%s-" % (kind, name)
    for n in os.listdir(root):
        q = os.path.join(root, n)
        if n.startswith(prefix) and re.fullmatch(r"[0-9a-f]+", n[len(prefix):]) and q != final:
            try:
                if os.lstat(q).st_mtime < cutoff:
                    shutil.rmtree(q, ignore_errors=True)
            except OSError:
                pass
    say(final)
    return 0


def plain_copy_record(src, dst):
    st = os.lstat(src)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        return "a record that is not a plain file"
    return plain_copy(src, dst)


# ------------------------------------------------------------------------------------------------------------------------------ outdated

def library_packs(lib):
    out = []
    for n in sorted(os.listdir(os.path.join(lib.packs, "skills"))):
        if SLUG.match(n) and os.path.isdir(os.path.join(lib.packs, "skills", n)):
            out.append(("skill", n))
    for n in sorted(os.listdir(os.path.join(lib.packs, "tools"))):
        if n.endswith(".json") and not n.endswith(".pack.json") and SLUG.match(n[:-5]):
            out.append(("tool", n[:-5]))
    return out


def project_packs(lib, project):
    try:
        with open(os.path.join(lib.packs, "links.json"), encoding="utf-8") as f:
            links = json.load(f).get("links", [])
    except (OSError, ValueError, AttributeError):
        links = []
    keys = set()
    for ln in links if isinstance(links, list) else []:
        if isinstance(ln, dict) and isinstance(ln.get("pack"), str) and (ln.get("project") in (None, project)):
            keys.add(ln["pack"])
    return keys


def local_state(lib, kind, name):
    """(state, detail) known without the network: drift, origin unknown, restored or none, a local fork; else None and the origin."""
    p = lib.item(kind, name)
    rec = record(p)
    want, have = C.approved_of(p), C.content_hash(p)
    if not want or want != have:
        return "drift", "the content is not the approved content (qargi %s check)" % kind
    t = origin_type(rec)
    if t == "restored":     # came back through qargi import: the archive's origin is a hint, never contacted until --set-origin confirms one
        url = rec["origin"].get("url")
        return "restored", "restored from an archive, not contacted until confirmed: qargi %s update %s --set-origin URL --ref REF%s" % (
            kind, name, " (the archive's origin, a hint only: %s)" % esc(url) if isinstance(url, str) and url else "")
    if t in UNCONFIRMED:
        hint = rec.get("source")
        return "origin-unknown", "confirm it with qargi %s update %s --set-origin URL --ref REF%s" % (kind, name, " (source hint: %s)" % esc(hint) if hint else "")
    if t != "git" and not (t == "registry" and kind == "tool" and isinstance(rec["origin"].get("id"), str)):
        return "origin-%s" % ("none" if t in UNFETCHABLE else t), "origin %s: nothing to fetch again" % esc(t)
    fork = fork_files(kind, files_of(p), C.exec_files(p), rec["origin"].get("baseline"))
    if fork:
        return "local-fork", "local changes to %s" % ", ".join(esc(f) for f in fork)
    return None, rec["origin"]


def observed_keys(origin):
    """What an observation of the origin is made of: of a git origin its URL, ref and local commit; of a registry origin its entry, the version
    and the digest of the entry's identity the record holds."""
    return ("id", "version", "entry_digest") if origin.get("type") == "registry" else ("url", "ref", "commit")


def observed_for(r, origin):
    """True when the stored observation r was made of this origin: the same values of observed_keys (an origin set or updated since makes it
    say nothing of the pack)."""
    return isinstance(r, dict) and all(r.get(k) == origin.get(k) for k in observed_keys(origin))


BUDGET_DETAIL = ("research-budget: the one research budget of this check reached its limit of %s before this entry was read "
                 "(qargi packs outdated --online again later, or with --project)")


def registry_observation(o, verb, kind, name, origin, budget=None, spent=None):
    """The observation of a registry origin, online: the entry read again through lib/research.py (its source's entry page, by the one
    fetcher, under online_grant), its digest compared with the one the record holds. current, behind (with the version now), ref-gone (the
    registry lists no such entry), origin-unreachable or origin-refused (the rule that stopped the read). budget is the one research budget
    (research_fetch.Budget) of the invocation, shared by every entry it reads; spent, a list, gets the limit that ran out, and once it holds
    one an entry is not read at all: it and every one the budget did not reach are not-checked, with the reason research-budget."""
    import packs_origin as PO
    import research as R
    import research_fetch as RF
    obs = {k: origin.get(k) for k in observed_keys(origin)}
    if spent:
        return dict(obs, state="not-checked", detail=BUDGET_DETAIL % spent[0])
    try:
        grant = RF.online_grant(verb, "%s entry=%s start" % (verb, origin["id"]))
        ent = R.registry_entry(origin["id"], grant=grant, verb=verb, transport=o.transport, budget=budget)
    except PO.Refused as e:
        if e.code == "research-budget":
            limit = dict(e.pairs).get("limit") or "requests"
            if spent is not None:
                spent.append(limit)
            return dict(obs, state="not-checked", detail=BUDGET_DETAIL % limit)
        return dict(obs, state="origin-unreachable" if e.code == "research-source-unreachable" else "origin-refused", detail=e.code)
    except LookupError:
        return dict(obs, state="ref-gone", detail="the registry lists no entry %s" % esc(origin["id"]))
    except (ValueError, RF.StateError, RF.SourcesError) as e:
        return dict(obs, state="origin-refused", detail=esc(str(e))[:200])
    if ent["digest"] == origin.get("entry_digest"):
        return dict(obs, state="current", detail="entry %s version %s" % (ent["id"], ent["version"] or "unknown"))
    return dict(obs, state="behind", remote=ent["version"],
                detail="entry %s version %s -> %s (qargi %s update %s --online)" % (ent["id"], esc(origin.get("version") or "unknown"),
                                                                                  ent["version"] or "unknown", kind, name))


def age_of(when):
    try:
        return max(0, int(time.time() - __import__("calendar").timegm(time.strptime(when, "%Y-%m-%dT%H:%M:%SZ"))))
    except (TypeError, ValueError):
        return None


def cmd_outdated(o):
    """Each pack's state against its origin. Online (--online, audited) each confirmed git origin of the packs (of PROJECT, when it is given)
    is asked for its ref, and the registry entry of each tool imported with --registry-entry is read again (registry_observation), all of
    them under one research budget (research_fetch.Budget: 25 requests, 8 MB, 90 seconds), the entries it does not reach not-checked; each
    observation is kept in STATE/packs/origin-check.json with what it was made of (observed_keys) and its own time; the others are kept as
    they were. Offline the last observation is shown with its age, and only while the pack's origin
    is still the one it was made of; otherwise the pack is `not-checked`."""
    verb = "packs outdated"
    if o.online:
        require_lead(verb)
    lib = o.lib()
    path = os.path.join(lib.state, "packs", "origin-check.json")
    keys = project_packs(lib, o.project) if o.project else None
    packs = [(k, n) for k, n in library_packs(lib) if keys is None or "%s:%s" % (k, n) in keys]
    try:
        with open(path, encoding="utf-8") as f:
            last = json.load(f)
        if not isinstance(last, dict):
            last = {}
    except (OSError, ValueError):
        last = {}
    stored = last.get("packs") if isinstance(last.get("packs"), dict) else {}
    if o.online:
        import packs_origin as PO
        import research_fetch as RF
        checked = {}
        budget, spent = RF.Budget(), []          # one research budget for every registry entry this invocation reads
        for kind, name in packs:
            st, origin = local_state(lib, kind, name)
            if st is not None and st != "local-fork":
                continue
            if st == "local-fork":
                origin = record(lib.item(kind, name))["origin"]
            if origin.get("type") == "registry":
                checked["%s:%s" % (kind, name)] = dict(registry_observation(o, verb, kind, name, origin, budget, spent), checked_at=now())
                continue
            obs = {"url": origin.get("url"), "ref": origin.get("ref"), "commit": origin.get("commit"), "checked_at": now()}
            ref = origin.get("ref")
            if not ref:
                obs.update(state="current", detail="pinned to commit %s" % origin.get("commit"))
            else:
                try:
                    got = PO.ls_remote(origin["url"], ref, verb=verb, name=name)
                    if got["commit"] is None:
                        obs.update(state="ref-gone", detail="the origin holds no ref %s" % ref)
                    elif got["commit"] == origin.get("commit"):
                        obs.update(state="current", detail="commit %s" % got["commit"])
                    else:
                        obs.update(state="behind", detail="%s -> %s (qargi %s update %s)" % (origin.get("commit"), got["commit"], kind, name), remote=got["commit"])
                except PO.Refused as e:
                    obs.update(state="origin-unreachable" if e.code == "origin-unreachable" else "origin-refused", detail=e.code)
                except PO.OriginError as e:
                    obs.update(state="origin-unreachable", detail=str(e)[:200])
            checked["%s:%s" % (kind, name)] = obs
        stored = dict(stored)
        stored.update(checked)
        last = {"schema": 2, "checked_at": now(), "packs": stored}
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        write_json(path, last)
        procenv.audit("packs-outdated", "online %d origin(s)%s" % (len(checked), " of %s" % o.project if o.project else ""), state=lib.state)
    rows, rc, times = [], 0, []
    for kind, name in packs:
        st, detail = local_state(lib, kind, name)
        when = None
        if st is None:
            r = stored.get("%s:%s" % (kind, name))
            if observed_for(r, detail) and isinstance(r.get("state"), str):
                st, when = r["state"], r.get("checked_at")
                detail = str(r.get("detail") or "")
                if age_of(when) is not None:
                    times.append(when)
                    detail += " (checked %d seconds ago)" % age_of(when)
            elif isinstance(r, dict):
                st, detail = "not-checked", "its origin changed since the last check: qargi packs outdated --online"
            else:
                st, detail = "not-checked", "no online check yet: qargi packs outdated --online"
        rows.append((kind, name, st, detail))
        if st == "origin-unreachable":
            rc = 3
        elif st == "behind" and rc == 0:
            rc = 1
    oldest = min(times) if times else None
    if o.json:
        say(json.dumps({"schema": 1, "kind": "qargi-packs-outdated", "checked_at": oldest, "age_seconds": age_of(oldest) if oldest else None,
                        "packs": [{"name": n, "pack_kind": k, "state": s, "advisories": []} for k, n, s, _ in rows]}, indent=1))
        return rc
    run = last.get("checked_at") if isinstance(last.get("checked_at"), str) else None
    say("origin check: %s" % ("last online run %s; each result below has its own age" % run if run else "no online check has run (qargi packs outdated --online)"))
    for kind, name, st, detail in rows:
        say("%s %s %s: %s" % (st.replace("-", " "), kind, name, detail))
    if not rows:
        say("no packs")
    return rc


# ------------------------------------------------------------------------------------------------------------------------------ the command line

class Opts:
    VALUED = ("packs", "state", "conf", "plan", "approved", "asked", "plan-out", "compat", "name", "ref", "commit", "path", "tool-list-file",
              "research", "capability", "set-origin", "project", "source", "version", "hash", "verb", "detail", "registry-entry", "kind")
    FLAGS = ("replace-local", "online", "json", "held", "draft")

    def __init__(self, argv):
        self.args, self.cleanup, self.research_doc, self.transport = [], [], None, None
        for k in self.VALUED + self.FLAGS:
            setattr(self, k.replace("-", "_"), None)
        i = 0
        while i < len(argv):
            a = argv[i]
            if a.startswith("--") and a[2:] in self.VALUED:
                if i + 1 >= len(argv) or getattr(self, a[2:].replace("-", "_")) is not None:
                    fail("%s needs a value, once" % a, 2)
                setattr(self, a[2:].replace("-", "_"), argv[i + 1])
                i += 2
            elif a.startswith("--") and a[2:] in self.FLAGS:
                setattr(self, a[2:].replace("-", "_"), True)
                i += 1
            elif a.startswith("--"):
                fail("unknown option %s" % a, 2)
            else:
                self.args.append(a)
                i += 1
        if self.ref and self.commit:
            fail("give --ref or --commit, not both", 2)

    @staticmethod
    def url_like(src):
        return src.startswith("https://") or "://" in src or src.startswith("git@")

    def lib(self):
        if not self.packs or not self.state:
            fail("internal: --packs and --state are needed", 70)
        return Library(self.packs, self.state, self.conf)


def _verb_of(argv):
    """The verb a refusal names, before the arguments are judged."""
    kind = argv[1] if len(argv) > 1 and argv[1] in ("skill", "tool") else None
    if argv[0] in ("import", "seal", "update", "new") and kind:
        return "%s %s" % (kind, argv[0])
    if argv[0] == "snapshot":
        i = argv.index("--verb") if "--verb" in argv else -1
        return argv[i + 1] if 0 <= i < len(argv) - 1 and refusal.VERB_RE.fullmatch(argv[i + 1] or "") else "packs render"
    return {"seed-one": "packs seed", "recover": "packs recover"}.get(argv[0], "packs " + argv[0])


VERBS = {"import": (cmd_import, 2), "seal": (cmd_seal, 2), "update": (cmd_update, 2), "new": (cmd_new, 2), "outdated": (cmd_outdated, 0),
         "recover": (cmd_recover, 0), "seed-one": (cmd_seed_one, 2), "hash": (cmd_hash, 1), "snapshot": (cmd_snapshot, 2)}


def main(argv=None, transport=None):
    """The command line. transport is for code that runs it in process (the tests: a fake that logs every request); the command line takes none."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in VERBS:
        sys.stderr.write(__doc__.split("\n\n")[-2] + "\n")
        return 2
    fn, n = VERBS[argv[0]]
    o = None
    try:
        if argv[0] not in ("outdated", "hash"):  # a member's run is refused before the arguments are read (outdated checks --online itself)
            require_lead(_verb_of(argv))
        o = Opts(argv[1:])
        o.transport = transport
        if o.registry_entry is not None and argv[0] != "import":
            fail("--registry-entry goes with qargi tool import", 2)
        if len(o.args) != n:
            fail("%s takes %d argument(s)" % (argv[0], n), 2)
        if argv[0] in ("import", "seal", "update", "new", "snapshot") and o.args[0] not in ("skill", "tool"):
            fail("KIND is skill or tool", 2)
        if argv[0] in ("seal", "update", "new", "snapshot") and not SLUG.match(o.args[1]):
            fail("not a pack name: %s" % esc(o.args[1]), 2)
        if argv[0] == "seed-one" and not SLUG.match(o.args[0]):
            fail("not a pack name: %s" % esc(o.args[0]), 2)
        return fn(o)
    except Stop as e:
        return e.code
    finally:
        for d in (o.cleanup if o else []):
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.exit(code)
