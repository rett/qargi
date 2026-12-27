#!/usr/bin/env python3
"""The shared refs backend of the marshal: git plumbing for refs/qargi/ on the project's remote.

One commit per update, on refs/qargi/r2/features/<name>; its tree holds the single file record.json. A finished feature moves to
refs/qargi/r2/done/<name> in the same atomic push that deletes features/<name>. The records of 0.3.11 live under refs/qargi/r2/ and
nothing of the namespace before (refs/qargi/features/ and done/) is read, written or pushed: a machine on 0.3.10 lists only the old one, so it
can neither read nor renew nor overwrite a record of this release (old_refs only names what is left there, to warn). The repository's own
refs/qargi/* is the cache of the remote's (fetched with +refs/qargi/*:refs/qargi/* --prune; a plain git fetch never brings it). Nothing here
touches the working tree or the index: only objects and refs under refs/qargi/ are written.

  refresh(repo, remote)        fetch the cache -> (ok, why)
  read(repo, check, verify)    the valid records of the cache -> (features, done, ignored); a ref or record that is not
                               valid (bad name, not a commit, other files in the tree, not a regular file, over 64 KiB, not a
                               JSON object, control characters, `feature` other than the ref name) is ignored and listed in
                               `ignored` as (ref, why): data from a remote is never trusted and never crashes a reader. verify
                               is called for each record that passed with the commit's real parents and message (the signature
                               is in the message) and may ignore it too
  write(repo, rec, parent, ..., sign) a commit holding rec as record.json -> its oid; with sign (a Signer) the record carries
                               sig_v and signer and the armored signature of lib/marshal_sign.py is the body of the commit message
  marshal_push(repo, remote, updates, atomic) the ONLY pusher: refs under refs/qargi/r2/features|done only, always with a
                               --force-with-lease=REF:EXPECT (40 zeros: the ref must not exist), GIT_TERMINAL_PROMPT=0 and a
                               timeout -> ("ok" | "rejected" | "unreachable", detail)
  finish(repo, remote, name, rec, features_oid, done_oid) the ONE atomic push that deletes features/<name> and creates
                               done/<name>
  observed(state, project, current) how long each oid has been unchanged on THIS machine's monotonic clock; a lead's wall
                               clock is never compared with another machine's

Environment: QARGI_REMOTE_TIMEOUT seconds for a fetch or push (default 10); QARGI_MARSHAL_MONO the monotonic clock in seconds
(tests inject it).

Command line (marshal.sh and the tests; python3 -I, standard library only):
  push-check REF               exit 0 when marshal_push may push REF, 2 otherwise; runs no git
  member-check VERB            exit 2 (and say so) inside a member run, else 0
  switch-write --state S --project P --remote R --words W [--integrity off|advisory|strict]   write $S/marshal/P.enabled
                               ({"switch": 2, backend, remote, enabled_at, words[, integrity]}); without --integrity the mode the
                               switch already has is kept
  switch-remove --state S --project P                       remove it

The remote stamp $S/marshal/P.remote {"remote": R, "fetched_at": ISO or null} is local, written by enable and by every successful
fetch, and kept by disable: it says which remote this machine's cache of the shared records came from and whether it was fetched
from it since the marshal was enabled (stamp_load, stamp_write, reset_cache)."""
import argparse, fcntl, json, os, re, signal, subprocess, sys, time

ZERO = "0" * 40
PUSH_RE = re.compile(r"refs/qargi/r2/(features|done)/[a-z0-9]+(-[a-z0-9]+)*")
FEATURES = "refs/qargi/r2/features/"      # the records of the open features (this release's shape); done/ holds the finished ones
DONE = "refs/qargi/r2/done/"
OLD_FEATURES = "refs/qargi/features/"     # the namespace before 0.3.11: only named, to warn that a machine on 0.3.10 may lead there
NAME_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
OID_RE = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
REMOTE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
MAX_RECORD = 64 * 1024
FETCH_SPEC = "+refs/qargi/*:refs/qargi/*"


def ref_ok(ref):
    """True for a ref marshal_push may push: refs/qargi/r2/features/NAME or refs/qargi/r2/done/NAME, nothing else."""
    return isinstance(ref, str) and len(ref) < 200 and PUSH_RE.fullmatch(ref) is not None


def name_ok(name):
    return isinstance(name, str) and 0 < len(name) <= 40 and NAME_RE.fullmatch(name) is not None


def remote_ok(remote):
    return isinstance(remote, str) and REMOTE_RE.fullmatch(remote) is not None


def remote_exists(repo, remote):
    """Does the repository have a remote of this name (git remote get-url)? Nothing is contacted."""
    return remote_ok(remote) and bool(repo) and run_git(repo, ["remote", "get-url", remote], 30)[0] == 0


def clean(s):
    return CTRL_RE.sub("", s) if isinstance(s, str) else ""


def timeout_secs():
    try:
        t = float(os.environ.get("QARGI_REMOTE_TIMEOUT", "10"))
    except ValueError:
        return 10.0
    return t if t > 0 else 10.0


def in_member_run(path=None):
    """True when path (default: the current directory) is at or below a directory `qargi local prepare` made (it holds the
    files ability and refs.before): that is a member's run. Same rule as lib/guard.py run_dir. Without a path the environment counts too: the variable
    QARGI_MEMBER_RUN (put there when the member is started, and kept by the guard from being set or unset) marks a member that has changed to another directory."""
    if path is None and os.environ.get("QARGI_MEMBER_RUN"):
        return True
    p = os.path.realpath(path or os.getcwd())
    while p and p != os.path.dirname(p):
        if os.path.isfile(os.path.join(p, "ability")) and os.path.isfile(os.path.join(p, "refs.before")):
            return True
        p = os.path.dirname(p)
    return False


# ---- git -----------------------------------------------------------------------------------------------------------

def run_git(repo, args, timeout=None, data=None, extra_env=None):
    """git -C repo ARGS -> (returncode, stdout bytes, stderr text, timed_out). No terminal prompt; a timeout kills the whole
    process group (ssh and the helpers git starts)."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.update(extra_env or {})
    try:
        p = subprocess.Popen(["git", "-C", repo] + list(args), stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, start_new_session=True)
    except OSError as e:
        return 127, b"", "cannot run git: %s" % e, False
    try:
        out, err = p.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for f in (p.stdin, p.stdout, p.stderr):
            try:
                if f:
                    f.close()
            except OSError:
                pass
        return 124, b"", "timed out after %g s" % timeout, True
    return p.returncode, out, err.decode("utf-8", "replace"), False


def first_line(s):
    for ln in (s or "").splitlines():
        if ln.strip():
            return clean(ln.strip())[:200]
    return ""


def refresh(repo, remote):
    """Fetch the remote's refs/qargi/ into the repository's own (and drop the ones the remote no longer has).
    -> (True, "") or (False, why): the remote was not checked. FETCH_HEAD of the repository is left alone (a lead's own pull or merge
    reads it)."""
    if not remote_ok(remote):
        return False, "%r is not a remote name" % remote
    rc, _, err, _ = run_git(repo, ["fetch", '--prune', '--no-tags', '--quiet', '--no-write-fetch-head', '--no-recurse-submodules', remote, FETCH_SPEC], timeout_secs())
    return (True, "") if rc == 0 else (False, first_line(err) or "git fetch failed (status %d)" % rc)


def update_cache(repo, ref, oid):
    """Set (oid) or delete (None) one cache ref after our own successful push."""
    if not ref_ok(ref):
        return
    run_git(repo, ["update-ref", "-d", ref] if oid is None else ["update-ref", ref, oid], 30)


# ---- reading -------------------------------------------------------------------------------------------------------

def walk_ok(v, depth=0):
    """No control character in any string or key, and not nested deeper than 20 levels."""
    if depth > 20:
        return False
    if isinstance(v, str):
        return CTRL_RE.search(v) is None
    if isinstance(v, dict):
        return all(isinstance(k, str) and CTRL_RE.search(k) is None and walk_ok(x, depth + 1) for k, x in v.items())
    if isinstance(v, list):
        return all(walk_ok(x, depth + 1) for x in v)
    return True


def read_one(repo, oid, name):
    """-> (record dict, "") or (None, why)."""
    rc, out, _, _ = run_git(repo, ["ls-tree", "-l", "-z", oid], 30)
    if rc != 0:
        return None, "its tree cannot be read"
    entries = [e for e in out.split(b"\0") if e]
    if len(entries) != 1:
        return None, "its tree must hold record.json and nothing else"
    m = re.fullmatch(rb"(\d+) (\w+) ([0-9a-f]+) +(\d+|-)\t(.*)", entries[0], re.S)
    if not m or m.group(5) != b"record.json":
        return None, "its tree must hold record.json and nothing else"
    mode, typ, blob, size = m.group(1), m.group(2), m.group(3).decode(), m.group(4)
    if typ != b"blob" or mode not in (b"100644", b"100755"):
        return None, "record.json is not a regular file"
    if size == b"-" or int(size) > MAX_RECORD:
        return None, "record.json is over %d KiB" % (MAX_RECORD // 1024)
    rc, data, _, _ = run_git(repo, ["cat-file", "blob", blob], 30)
    if rc != 0 or len(data) > MAX_RECORD:
        return None, "record.json cannot be read"
    return record_of(data, name)


def record_of(data, name):
    """The record in the bytes of a record.json -> (record dict, "") or (None, why): valid JSON, an object, `feature` is the ref's name,
    no control character (the rules read_one and the batch read of read() share)."""
    try:
        rec = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None, "record.json is not valid JSON"
    if not isinstance(rec, dict):
        return None, "record.json is not a JSON object"
    if rec.get("feature") != name:
        return None, "its feature is not %s" % name
    if not walk_ok(rec):
        return None, "the record has control characters"
    return rec, ""


def commit_info(repo, oid):
    """The parents and the message of a commit -> ([parent oid, ...], message text) or None when it cannot be read."""
    rc, out, _, _ = run_git(repo, ["cat-file", "commit", oid], 30)
    if rc != 0:
        return None
    return commit_parts(out)


def commit_parts(out):
    """The parents and the message of the bytes of a commit object."""
    head, _, body = out.partition(b"\n\n")
    parents = [ln[7:].decode("ascii", "replace") for ln in head.split(b"\n") if ln.startswith(b"parent ")]
    return parents, body.decode("utf-8", "replace")


def is_ancestor(repo, old, new):
    """True when commit `old` is `new` or one of its ancestors."""
    if not (OID_RE.fullmatch(old or "") and OID_RE.fullmatch(new or "")):
        return False
    return run_git(repo, ["merge-base", '--is-ancestor', old, new], 30)[0] == 0


def chain(repo, oid, limit):
    """The first-parent chain from commit `oid` down: [(oid, first parent oid or None), ...], at most `limit` commits, [] when the commit
    cannot be walked. A commit's history is what its oid commits to, so what lies under a commit that is trusted is as trustworthy as it."""
    if not OID_RE.fullmatch(oid or "") or limit < 1:
        return []
    rc, out, _, _ = run_git(repo, ["rev-list", '--first-parent', '--parents', "-n", str(int(limit)), oid], 60)
    if rc != 0:
        return []
    res = []
    for ln in out.decode("ascii", "replace").splitlines():
        parts = ln.split()
        if parts and OID_RE.fullmatch(parts[0]):
            res.append((parts[0], parts[1] if len(parts) > 1 and OID_RE.fullmatch(parts[1]) else None))
    return res


def batch_lines(repo, mode, specs):
    """One `git cat-file MODE` (--batch or --batch-check) over specs, an object name each -> a list in the order of specs: (type, the
    object's bytes | its size) or None for an object that is not there; None when git failed or its answer is not what the format says."""
    rc, out, _, _ = run_git(repo, ["cat-file", mode], 60, "".join(sp + "\n" for sp in specs).encode())
    if rc != 0:
        return None
    res, pos = [], 0
    for _ in specs:
        end = out.find(b"\n", pos)
        if end < 0:
            return None
        f, pos = out[pos:end].split(b" "), end + 1
        if len(f) == 2 and f[1] in (b"missing", b"ambiguous"):
            res.append(None)
        elif len(f) == 3 and f[1] in (b"commit", b"tree", b"blob", b"tag") and f[2].isdigit():
            size = int(f[2])
            if mode == '--batch-check':
                res.append((f[1], size))
                continue
            if out[pos + size:pos + size + 1] != b"\n":
                return None
            res.append((f[1], out[pos:pos + size]))
            pos += size + 1
        else:
            return None
    return res if pos == len(out) else None


def tree_record(tree, hlen):
    """The raw bytes of a tree object -> "" when it holds record.json as a regular file and nothing else, else why not (read_one's rules;
    hlen is the length of an object id in bytes)."""
    names, pos = [], 0
    while pos < len(tree):
        sp = tree.find(b" ", pos)
        nul = tree.find(b"\0", sp + 1) if sp >= 0 else -1
        if nul < 0 or nul + 1 + hlen > len(tree):
            return "its tree cannot be read"
        names.append((tree[pos:sp], tree[sp + 1:nul]))
        pos = nul + 1 + hlen
    if len(names) != 1 or names[0][1] != b"record.json":
        return "its tree must hold record.json and nothing else"
    if names[0][0] not in (b"100644", b"100755"):
        return "record.json is not a regular file"
    return ""


def batch_records(repo, oids):
    """The record.json bytes and the commit of every commit in oids, from two cat-file processes however many there are (the sizes of the
    record.json files first, so that one over MAX_RECORD is never read; then the commits, trees and record.json files)
    -> {oid: (record.json bytes or None, why it is none, (parents, message) or None)}, or None when git could not answer (the caller
    reads one commit at a time). The reasons are the ones read_one gives."""
    oids = list(dict.fromkeys(oids))
    if not oids:
        return {}
    sizes = batch_lines(repo, '--batch-check', [o + ":record.json" for o in oids])
    if sizes is None:
        return None
    small = [bool(z) and z[0] == b"blob" and z[1] <= MAX_RECORD for z in sizes]
    objs = batch_lines(repo, '--batch', [sp for o, ok in zip(oids, small) for sp in ([o, o + "^{tree}"] + ([o + ":record.json"] if ok else []))])
    if objs is None:
        return None
    res, i = {}, 0
    for o, z, ok in zip(oids, sizes, small):
        commit, tree = objs[i], objs[i + 1]
        blob = objs[i + 2] if ok else None
        i += 3 if ok else 2
        why = "its tree cannot be read" if tree is None or tree[0] != b"tree" else tree_record(tree[1], len(o) // 2)
        if not why and z is None:
            why = "its tree must hold record.json and nothing else"                       # what read_one says of a tree whose blob is not there
        if not why and not ok:
            why = "record.json is over %d KiB" % (MAX_RECORD // 1024)
        if not why and (blob is None or blob[0] != b"blob"):
            why = "record.json cannot be read"
        res[o] = (None if why else blob[1], why, commit_parts(commit[1]) if commit and commit[0] == b"commit" else None)
    return res


class CacheUnreadable(Exception):
    """git could not list the refs of the cache: read() and old_refs() raise it, so that a failure is never read as an empty store."""


def read(repo, check=None, verify=None, heads=None, prefetch=None):
    """The valid records of the cache -> (features {name: (oid, rec)}, done {name: (oid, rec)}, ignored [(ref, why)]).
    check(rec) -> a reason or None adds the caller's own rules (status values, the shape of the lead).
    verify(kind, name, oid, rec, parents, message) -> a reason or None adds the signature rules (kind is features or done).
    heads, when given, is filled with {ref: oid} for every ref of the cache, valid or not.
    prefetch(items), when given, is called once before the first verify with [(kind, name, oid, rec, parents, message)] for the records
    verify is going to be called with (the ones that passed check), so that the work verify does can be done for all of them at once;
    verify is still called for each, and decides.
    The refs are listed with one for-each-ref and the objects of all of them read with two cat-file processes (batch_records), so the time
    does not grow with the processes per ref; verify is still called for every record, on every read.
    A git that fails to list the refs raises CacheUnreadable: an empty store is only a store with no refs."""
    feats, done, ignored = {}, {}, []
    rc, out, err, _ = run_git(repo, ["for-each-ref", "--format=%(objectname) %(objecttype) %(refname)", "refs/qargi/r2/features", "refs/qargi/r2/done"], 30)
    if rc != 0:
        raise CacheUnreadable("git for-each-ref failed (exit %s): %s" % (rc, clean(err).strip()[:200]))
    refs = []
    for ln in out.decode("utf-8", "replace").splitlines():
        parts = ln.split(" ", 2)
        if len(parts) != 3:
            continue
        oid, typ, ref = parts
        kind, _, name = ref[len("refs/qargi/r2/"):].partition("/")
        if kind in ("features", "done"):
            refs.append((oid, typ, ref, kind, name))
    got = batch_records(repo, [oid for oid, typ, _, _, name in refs if typ == "commit" and name_ok(name) and OID_RE.fullmatch(oid)])
    if prefetch is not None and verify is not None and got is not None:
        items = []
        for oid, typ, ref, kind, name in refs:
            g = got.get(oid) if typ == "commit" and name_ok(name) else None
            rec = record_of(g[0], name)[0] if g is not None and g[0] is not None and g[2] else None
            if rec is not None and (check is None or not check(rec)):
                items.append((kind, name, oid, rec, g[2][0], g[2][1]))
        if items:
            prefetch(items)
    for oid, typ, ref, kind, name in refs:
        if heads is not None:
            heads[ref] = oid
        why = None
        if not name_ok(name):
            why = "not a feature name"
        elif typ != "commit":
            why = "not a commit"
        else:
            g = got.get(oid) if got is not None else None
            if g is None:
                rec, why = read_one(repo, oid, name)
            else:
                rec, why = record_of(g[0], name) if g[0] is not None else (None, g[1])
            if rec is not None and check is not None:
                why = check(rec)
            if rec is not None and not why and verify is not None:
                info = (g[2] if g is not None else commit_info(repo, oid))
                why = verify(kind, name, oid, rec, info[0], info[1]) if info else "its commit cannot be read"
            if rec is not None and not why:
                (feats if kind == "features" else done)[name] = (oid, rec)
        if why:
            ignored.append((clean(ref), why))
    return feats, done, ignored


# ---- writing -------------------------------------------------------------------------------------------------------

def sign_mod():
    """lib/marshal_sign.py, loaded by path (python -I does not put this directory on sys.path)."""
    global SIGN_MOD
    if SIGN_MOD is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("marshal_sign", os.path.join(os.path.dirname(os.path.realpath(__file__)), "marshal_sign.py"))
        SIGN_MOD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(SIGN_MOD)
    return SIGN_MOD


SIGN_MOD = None


KEY_FILE = "marshal_ed25519"


def key_path(conf):
    """Where the private signing key of this machine is (its public half is beside it)."""
    return os.path.join(conf, "credentials", KEY_FILE)


class Signer:
    """Signs a record on its way into a commit: sign(rec, parent, kind) -> (rec with sig_v and signer, armored signature)."""

    def __init__(self, project, keyfile, principal):
        self.project, self.keyfile, self.principal = project, keyfile, principal

    def __call__(self, rec, parent, kind):
        S = sign_mod()
        rec = dict(rec, sig_v=1, signer=self.principal)
        lead = rec.get("lead")
        if kind == "done":
            parent = rec.get("features_oid")      # a done commit is a root: the features record it ends is named in the record and signed as the parent
        try:
            payload = S.signed_payload(self.project, rec.get("feature"), kind, rec.get("rev"), parent, lead.get("id") if isinstance(lead, dict) else None, rec)
            return rec, S.sign(payload, self.keyfile)
        except (S.SignError, ValueError) as e:
            raise OSError("cannot sign the record: %s" % first_line(str(e)))


def signer_for(conf, project):
    """The Signer of this machine, or None when it has no key (a record is then written unsigned). The principal is the comment of the
    public key beside the private one (key init puts it there) when that is a valid principal, else the one 0.3.10 gave a key made without
    one (marshal_sign.old_default_principal): no other is substituted, and the store refuses to sign with that one (marshal-key-old)."""
    keyfile = key_path(conf) if conf else ""
    if not keyfile or not os.path.lexists(keyfile):
        return None
    S = sign_mod()
    principal = None
    try:
        parts = S._read_regular(keyfile + ".pub", 4096).decode("ascii", "replace").split()
        if len(parts) >= 3 and S.principal_ok(parts[2]):
            principal = parts[2]
    except S.SignError:
        pass
    return Signer(project, keyfile, principal or S.old_default_principal())


def write(repo, rec, parent, message, sign=None, kind="features"):
    """A commit whose tree holds rec as record.json, child of parent (an oid or None) -> its oid, or raises OSError. With sign (a
    Signer) the record gets sig_v and signer and the signature of its payload, which names parent and kind, goes below the message."""
    if sign is not None:
        rec, armor = sign(rec, parent, kind)
        message = "%s\n\n%s" % (message, armor)
    data = (json.dumps(rec, indent=1) + "\n").encode()
    rc, out, err, _ = run_git(repo, ["hash-object", "-w", '--stdin'], 30, data)
    if rc != 0:
        raise OSError("git hash-object failed: " + first_line(err))
    blob = out.decode().strip()
    rc, out, err, _ = run_git(repo, ["mktree"], 30, ("100644 blob %s\trecord.json\n" % blob).encode())
    if rc != 0:
        raise OSError("git mktree failed: " + first_line(err))
    tree = out.decode().strip()
    ident = {"GIT_AUTHOR_NAME": "qargi marshal", "GIT_AUTHOR_EMAIL": "marshal@qargi.invalid",
             "GIT_COMMITTER_NAME": "qargi marshal", "GIT_COMMITTER_EMAIL": "marshal@qargi.invalid"}
    rc, out, err, _ = run_git(repo, ["-c", "commit.gpgsign=false", "commit-tree", "-m", message] + (["-p", parent] if parent else []) + [tree], 30, None, ident)
    if rc != 0:
        raise OSError("git commit-tree failed: " + first_line(err))
    return out.decode().strip()


def marshal_push(repo, remote, updates, atomic=False):
    """updates: [(new oid or "" to delete, ref, expected oid)], expected = ZERO when the ref must not exist yet.
    -> ("ok", "") | ("rejected", why): the remote has another value or refused | ("unreachable", why): remote not checked."""
    if not remote_ok(remote) or not updates:
        return "unreachable", "no valid remote"
    leases, specs = [], []
    for new, ref, expect in updates:
        if not ref_ok(ref) or not (new == "" or OID_RE.fullmatch(new or "")) or not (OID_RE.fullmatch(expect or "") or expect == ZERO):
            return "unreachable", "refused to push %r" % clean(str(ref))
        leases.append("--force-with-lease=%s:%s" % (ref, expect))
        specs.append("%s:%s" % (new, ref))
    args = ["push", '--porcelain', '--no-verify', '--no-follow-tags', '--recurse-submodules=no'] + (['--atomic'] if atomic else []) + leases + [remote] + specs
    rc, out, err, timed_out = run_git(repo, args, timeout_secs())
    if rc == 0:
        return "ok", ""
    if timed_out:
        return "unreachable", err
    rejected = [ln for ln in out.decode("utf-8", "replace").splitlines() if ln.startswith("!")]
    if rejected:
        return "rejected", first_line(rejected[0].replace("\t", " "))
    return "unreachable", first_line(err) or "git push failed (status %d)" % rc


def finish(repo, remote, name, rec, features_oid, done_oid, sign=None, parent=None):
    """Move a feature to done: one commit (child of the last feature commit, or of `parent` when that is not the ref's head), pushed with
    ONE atomic push that creates done/<name> and deletes features/<name>, each under its own lease. -> (status, why, new oid).
    A signed done commit is a root: the commits below it were signed as kind features, and a done record is checked on its own. Its record
    carries features_oid, the last features record (the one it builds on, else the head it replaces; null when there was none), and the
    signature covers that oid as the parent of the payload, so a reader can tell which feature record this done ended and an old done
    cannot be replayed for a feature that was claimed again."""
    if sign is not None:
        rec = dict(rec, features_oid=parent or features_oid or None)
    commit = write(repo, rec, None if sign is not None else (parent or features_oid), "marshal: finish %s" % name, sign, "done")
    ups = [(commit, DONE + name, done_oid or ZERO)]
    if features_oid:
        ups.append(("", FEATURES + name, features_oid))
    st, why = marshal_push(repo, remote, ups, atomic=True)
    if st == "ok":
        update_cache(repo, FEATURES + name, None)
        update_cache(repo, DONE + name, commit)
    return st, why, commit


# ---- the clock: how long has this oid been unchanged, as THIS machine sees it ----------------------------------------

def mono():
    v = os.environ.get("QARGI_MARSHAL_MONO")
    if v:
        try:
            return float(v)
        except ValueError:
            pass
    return time.monotonic()


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or "unknown"
    except OSError:
        return "unknown"


def observed_path(state, project):
    return os.path.join(state, "features", ".observed-%s.json" % project)


def load_observed(state, project):
    try:
        with open(observed_path(state, project)) as f:
            c = json.load(f)
    except (OSError, ValueError):
        return {}
    return c if isinstance(c, dict) else {}


def save_observed(state, project, cache):
    p = observed_path(state, project)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.tmp.%d" % (p, os.getpid())
    with open(tmp, "w") as f:
        json.dump(cache, f)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def observed(state, project, current, persist=True, used=None):
    """current {name: oid} of every valid record in the cache -> {name: seconds this oid has been unchanged on this machine's
    monotonic clock}. The cache {name: [oid, first_seen_mono, boot_id]} in $STATE/features/.observed-<project>.json starts a
    timer when an oid is first seen and restarts it when the oid changes, when the boot id changed (the clock restarted) or when
    the clock went backwards: a timer is never made longer than the time really observed. persist=False (a member's read)
    computes without writing. used, when given, is filled with the cache as it was used (the `new` dict below), which the snapshot of a status or a check digests."""
    now, boot = mono(), boot_id()
    cache = load_observed(state, project)
    new, ages = {}, {}
    for name, oid in current.items():
        e = cache.get(name)
        first = now
        if isinstance(e, list) and len(e) == 3 and e[0] == oid and e[2] == boot and isinstance(e[1], (int, float)) \
                and not isinstance(e[1], bool) and e[1] <= now:
            first = e[1]
        new[name] = [oid, first, boot]
        ages[name] = now - first
    if used is not None:
        used.update(new)
    if persist and new != cache:
        save_observed(state, project, new)
    return ages


def observe_own(state, project, name, oid):
    """Our own push: the new oid is first seen now (None: the feature is finished, forget it)."""
    cache = load_observed(state, project)
    if oid is None:
        cache.pop(name, None)
    else:
        cache[name] = [oid, mono(), boot_id()]
    save_observed(state, project, cache)


# ---- the switch ----------------------------------------------------------------------------------------------------

def switch_path(state, project):
    return os.path.join(state, "marshal", "%s.enabled" % project)


MODES = ("off", "advisory", "strict")
SWITCH_V = 2          # the shape of the switch file; one without "switch": 2 was written before 0.3.11 and is refused until enable is run again


def switch_load(state, project):
    """The switch file as a dict, {} when there is none or it is unusable."""
    try:
        with open(switch_path(state, project)) as f:
            sw = json.load(f)
    except (OSError, ValueError):
        return {}
    return sw if isinstance(sw, dict) else {}


def switch_write(state, project, remote, words, integrity=None):
    """integrity None keeps the mode a switch already has, of any shape (enabling again never lowers it); the mode is never kept in refs."""
    p = switch_path(state, project)
    old = switch_load(state, project)
    sw = {"switch": SWITCH_V, "backend": "refs", "remote": remote, "enabled_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "words": words}
    if integrity is None and old.get("integrity") in MODES:
        integrity = old["integrity"]
    if integrity is not None:
        sw["integrity"] = integrity
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    tmp = "%s.tmp.%d" % (p, os.getpid())
    with open(tmp, "w") as f:
        json.dump(sw, f, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


# ---- the remote stamp ----------------------------------------------------------------------------------------------

def stamp_path(state, project):
    return os.path.join(state, "marshal", "%s.remote" % project)


def stamp_load(state, project):
    """The stamp {remote, fetched_at} as a dict, None when there is none or it is not usable (a stamp that cannot be read says nothing was fetched)."""
    try:
        with open(stamp_path(state, project)) as f:
            st = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict) or not remote_ok(st.get("remote")) or not (st.get("fetched_at") is None or isinstance(st.get("fetched_at"), str)):
        return None
    return st


def write_json_atomic(path, doc):
    """A new file of mode 600 renamed over the name, in a directory of mode 700 (made when missing)."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def stamp_write(state, project, remote, fetched_at=None):
    write_json_atomic(stamp_path(state, project), {"remote": remote, "fetched_at": fetched_at})


def stamp_fetched(state, project, remote):
    """Has this machine fetched the shared records from `remote` since the marshal was enabled on it (the stamp names it and has a time)?"""
    st = stamp_load(state, project)
    return bool(st) and st["remote"] == remote and st.get("fetched_at") is not None


def old_refs(repo):
    """The names under refs/qargi/features/ in the cache (the records of the shape before 0.3.11, which 0.3.10 machines still lead), sorted; nothing of them is read: no
    object, no oid, no record. [] when there are none; a git that fails raises CacheUnreadable (an empty list is never read from a failure)."""
    rc, out, err, _ = run_git(repo, ["for-each-ref", "--format=%(refname)", "refs/qargi/features"], 30)
    if rc != 0:
        raise CacheUnreadable("git for-each-ref failed (exit %s): %s" % (rc, clean(err).strip()[:200]))
    names = [r[len(OLD_FEATURES):] for r in out.decode("utf-8", "replace").splitlines() if r.startswith(OLD_FEATURES)]
    return sorted(names)


def marks_path(state, project):
    """The acceptance marks of this release's records, {name: [rev, oid]}: a file of their own, since a chain of r2 records starts at rev 1 and a mark of the old chain at a higher rev
    would read it as a rollback (0.3.11 never reads or writes .accepted-P.json)."""
    return os.path.join(state, "features", ".accepted-r2-%s.json" % project)


def cache_refs(repo):
    """Every ref of the repository's own refs/qargi/ (the cache of the shared records, and anything else a tool put there), [] when none or git failed."""
    rc, out, _, _ = run_git(repo, ["for-each-ref", "--format=%(refname)", "refs/qargi"], 30)
    return [r for r in out.decode("utf-8", "replace").splitlines() if r.startswith("refs/qargi/")] if rc == 0 else []


MIRROR_KEY = "mirrored"      # the mark the refs backend writes into a local copy of a shared record (marshal_store.RefsBackend.mirror); the local backend drops it on a rewrite


def mirror_files(state, project):
    """The local copies of the shared records of this project that a claim, a take or a settling of the refs backend wrote under features/ (P-NAME.json of this release's shape
    with "mirrored": true, and not a provisional claim, which is this machine's own and is claimed again). They show what the remote of the stamp held: another remote's are
    not read. A file the local backend wrote (while the marshal was disabled) has no mark and stays, and so does a copy written before 0.3.12, which had none."""
    out, prefix, d = [], project + "-", os.path.join(state, "features")
    try:
        entries = sorted(os.listdir(d))
    except OSError:
        return out
    for f in entries:
        if not (f.startswith(prefix) and f.endswith(".json") and NAME_RE.fullmatch(f[len(prefix):-5])):
            continue
        try:
            with open(os.path.join(d, f)) as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and type(rec.get("record")) is int and rec["record"] == 2 and rec.get("state") != "provisional" and rec.get(MIRROR_KEY) is True:
            out.append(os.path.join(d, f))
    return out


def cache_files(state, project, moved=False):
    """The local files that belong to the cache of one remote's records and that a change of remote empties: the observation cache and the r2 acceptance marks (those that exist),
    and, when the remote changes (`moved`: a stamp names another one), the local copies of its records (those the refs backend marked)."""
    files = [p for p in (observed_path(state, project), marks_path(state, project)) if os.path.lexists(p)]
    return files + (mirror_files(state, project) if moved else [])


def reset_cache(repo, state, project, remote):
    """The reset of an enable that changes the remote of the shared records (or the first one of this release): every local ref under refs/qargi/ is deleted (local
    only; nothing is pushed), then the observation cache and the r2 acceptance marks, and, when the stamp named another remote, the local copies of that remote's records
    (the files marked "mirrored"; a handoff that cannot read the new remote shows the local files, and must not show those), then the stamp is written naming `remote` with no fetch yet, so this
    machine trusts the first signed records it sees there. Held under the lock of the cache. -> (refs deleted, files deleted)."""
    os.makedirs(os.path.join(state, "features"), mode=0o700, exist_ok=True)
    with open(os.path.join(state, "features", ".refs-%s.lock" % project), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        refs = cache_refs(repo)
        for ref in refs:
            run_git(repo, ["update-ref", "-d", ref], 30)
        st = stamp_load(state, project)
        files = cache_files(state, project, moved=bool(st) and st["remote"] != remote)
        for path in files:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
        stamp_write(state, project, remote, None)
    return len(refs), len(files)


def main(argv):
    if len(argv) == 2 and argv[0] == "push-check":
        return 0 if ref_ok(argv[1]) else 2
    p = argparse.ArgumentParser(prog="marshal_refs.py")
    p.add_argument('cmd', choices=["member-check", "switch-write", "switch-remove"])
    p.add_argument('verb', nargs="?", default="")
    p.add_argument('--state', default="")
    p.add_argument('--project', default="")
    p.add_argument('--remote', default="")
    p.add_argument('--words', default="")
    p.add_argument('--integrity', choices=MODES)
    a = p.parse_intermixed_args(argv)   # the optional verb may follow the options (Python before 3.13 needs this)
    if a.cmd == "member-check":
        if in_member_run():
            print("qargi: marshal %s is not available in a member run: a member never changes the marshal, enables or disables it or pushes; the lead does" % clean(a.verb), file=sys.stderr)
            return 2
        return 0
    if not a.state or not re.fullmatch(r"[A-Za-z0-9._-]+", a.project):
        print("qargi: %s needs --state and a valid --project" % a.cmd, file=sys.stderr)
        return 2
    if a.cmd == "switch-write":
        if not remote_ok(a.remote) or not a.words.strip():
            print("qargi: switch-write needs a remote name and the words", file=sys.stderr)
            return 2
        switch_write(a.state, a.project, a.remote, a.words, a.integrity)
        return 0
    try:
        os.unlink(switch_path(a.state, a.project))
    except FileNotFoundError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
