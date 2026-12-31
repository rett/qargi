#!/usr/bin/env python3
"""The tools a role declares: roles.<role>.tools in a project's answers (go, binary, submodule). The lead installs and runs what it names, so a member may not set it.

  tools.py checkout --answers FILE --role ROLE --clone DIR --copies DIR [--source REPO]
      check the role's submodules out in the clone from the lead's copies, never from a remote; prints SUBMODULES=path,...; a missing one is a note.
      Exit 0 (2: usage)"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import procenv as PE
from procenv import clean_path  # T.clean_path: the PATH a tool is looked up on

KINDS = ("go", "binary", "submodule")
KEYS = {"go": ("kind", "name", "version"), "binary": ("kind", "name", "version", "url", "sha256"), "submodule": ("kind", "name", "path")}
GO_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._~/-]{0,200}")
GO_VERSION = re.compile(r"v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]*)?")
BIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,40}")
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,40}")
SUB_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,120}")
SHA256 = re.compile(r"[0-9a-f]{64}")
URL = re.compile(r"https?://[^\s'\"<>]{1,500}")
BIN_DIR = "~/.local/bin"
GO_KEEP = ("GOPATH", "GOBIN", "GOPROXY", "GOFLAGS", "GOTOOLCHAIN", "GONOSUMDB", "GONOSUMCHECK", "GOPRIVATE", "GOINSECURE")
DOWNLOAD_CAP = 512 * 1024 * 1024
DOWNLOAD_TIMEOUT = 120
GIT_TIMEOUT = 300


def problems(prefix, tools):
    if tools is None:
        return []
    if not isinstance(tools, list):
        return ["%s.tools: a list of {kind: go|binary|submodule, name, ...}" % prefix]
    bad, seen = [], set()
    for i, t in enumerate(tools):
        p = "%s.tools[%d]" % (prefix, i)
        if not isinstance(t, dict) or t.get("kind") not in KINDS:
            bad.append("%s: an object with kind go, binary or submodule" % p)
            continue
        kind = t["kind"]
        extra = sorted(set(t) - set(KEYS[kind]))
        missing = [k for k in KEYS[kind] if not (isinstance(t.get(k), str) and t[k].strip())]
        if extra:
            bad.append("%s: unknown key %s (a %s entry has %s)" % (p, ", ".join(extra), kind, ", ".join(KEYS[kind])))
        if missing:
            bad.append("%s: %s needs %s, each a non-empty string" % (p, kind, ", ".join(missing)))
            continue
        name = t["name"]
        if kind == "go":
            if not GO_PATH.fullmatch(name) or "@" in name or ".." in name:
                bad.append("%s.name: a Go package path such as github.com/acme/lint/cmd/acme-lint (no @version: that is version)" % p)
            if not GO_VERSION.fullmatch(t["version"]):
                bad.append("%s.version: a tagged version such as v1.2.0 (never latest: the install is pinned)" % p)
        elif kind == "binary":
            if not BIN_NAME.fullmatch(name):
                bad.append("%s.name: the file name the binary gets in %s (letters, digits, . _ + -)" % (p, BIN_DIR))
            if not VERSION.fullmatch(t["version"]):
                bad.append("%s.version: a version text of at most 41 characters" % p)
            if not URL.fullmatch(t["url"]):
                bad.append("%s.url: an http(s) URL of the file itself (not an archive)" % p)
            if not SHA256.fullmatch(t["sha256"]):
                bad.append("%s.sha256: the 64 hex digits of the file's sha256 (lower case)" % p)
        else:
            if not SUB_NAME.fullmatch(name):
                bad.append("%s.name: the submodule's name in .gitmodules" % p)
            path = t["path"]
            if not (SUB_NAME.fullmatch(path) and not path.startswith("/") and ".." not in path.split("/") and not path.endswith("/") and "//" not in path):
                bad.append("%s.path: the submodule's path in the repository, relative, no .. segment" % p)
        key = (kind, t["path"] if kind == "submodule" else name)
        if key in seen:
            bad.append("%s: %s %s is listed twice" % (p, kind, key[1]))
        seen.add(key)
    return bad


def key_of(t):
    return (t["kind"], t["path"] if t["kind"] == "submodule" else t["name"])


def conflicts(roles):
    """The lead installs one copy of each tool on a host."""
    first, bad = {}, []
    for rn, cfg in sorted((roles or {}).items()):
        tl = cfg.get("tools") if isinstance(cfg, dict) else None
        if not isinstance(tl, list) or problems("roles.%s" % rn, tl):
            continue
        for t in tl:
            k = key_of(t)
            if k in first and first[k][1] != t:
                bad.append("roles.%s.tools and roles.%s.tools declare %s %s differently; one entry per tool, the same in every role"
                           % (first[k][0], rn, k[0], k[1]))
            first.setdefault(k, (rn, t))
    return bad


def declared(answers, role=None):
    """The same tool once, with a roles list; a role whose list is not valid contributes nothing."""
    out, order = {}, []
    roles = (answers or {}).get("roles") if isinstance(answers, dict) else None
    for rn, cfg in sorted((roles or {}).items()):
        if role is not None and rn != role:
            continue
        tl = cfg.get("tools") if isinstance(cfg, dict) else None
        if not isinstance(tl, list) or problems("roles.%s" % rn, tl):
            continue
        for t in tl:
            k = key_of(t)
            if k not in out:
                out[k] = dict(t, roles=[])
                order.append(k)
            if rn not in out[k]["roles"]:
                out[k]["roles"].append(rn)
    return [out[k] for k in order]


def binary_name(t):
    if t["kind"] == "binary":
        return t["name"]
    parts = [p for p in t["name"].split("/") if p]
    if len(parts) > 1 and re.fullmatch(r"v\d+", parts[-1]):
        parts.pop()
    return parts[-1] if parts else t["name"]


def label(t):
    if t["kind"] == "go":
        return "go %s@%s" % (t["name"], t["version"])
    if t["kind"] == "binary":
        return "binary %s %s" % (t["name"], t["version"])
    return "submodule %s" % t["path"]


def go_bin_dir():
    if os.environ.get("GOBIN"):
        return os.environ["GOBIN"]
    gp = (os.environ.get("GOPATH") or "").split(os.pathsep)[0]
    return os.path.join(gp or os.path.expanduser("~/go"), "bin")


def find(t):
    """(file, on_path)."""
    name = binary_name(t)
    hit = shutil.which(name, path=clean_path())
    if hit:
        return hit, True
    d = go_bin_dir() if t["kind"] == "go" else os.path.expanduser(BIN_DIR)
    f = os.path.join(d, name)
    return (f, False) if os.path.isfile(f) and os.access(f, os.X_OK) else (None, False)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def go_version_of(file, go=None):
    """None when go is absent, (False, text) when it is not a go build."""
    go = go or shutil.which("go", path=clean_path())
    if not go:
        return None
    try:
        r = subprocess.run([go, "version", "-m", file], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30, env=child_env())
    except (OSError, subprocess.SubprocessError):
        return (False, "go version -m failed")
    if r.returncode != 0:
        return (False, (r.stderr.strip().splitlines() or ["not a go build"])[-1][:120])
    for ln in r.stdout.splitlines():
        w = ln.strip().split("\t")
        if len(w) >= 3 and w[0] == "mod":
            return w[2]
    return (False, "go version -m names no module")


def child_env():
    return PE.child_env(GO_KEEP)


def submodule_state(repo, path):
    """' ' (at the recorded commit), '+' (another commit), '-' (not initialised), 'U' (conflicts), None (no such submodule), or False (not a work tree)."""
    rc, out, err = PE.git("submodule", "status", "--", path, repo=repo, timeout=60, env=dict(child_env(), GIT_OPTIONAL_LOCKS="0"))
    if rc is None:
        return False
    if rc != 0:
        return False if "not a git repository" in err else None
    for ln in out.splitlines():
        m = re.match(r"^([ +\-U])[0-9a-f]{40,64} (.+?)(?: \(.*\))?$", ln)
        if m and m.group(2) == path:
            return m.group(1)
    return None


def status(t, repo=None):
    """(state, text): ok, missing, wrong (there, but not what is declared), path (in a directory PATH lacks) or note (cannot be checked here)."""
    where = "roles %s" % ", ".join(t.get("roles") or []) if t.get("roles") else "roles.<role>.tools"
    if t["kind"] == "submodule":
        if not repo:
            return "note", "%s: no repository to look in" % label(t)
        s = submodule_state(repo, t["path"])
        if s is False:
            return "note", "%s: %s is not a git work tree" % (label(t), repo)
        if s is None:
            return "missing", "no submodule at %s in the repository (%s; .gitmodules and HEAD name none)" % (t["path"], where)
        if s == "-":
            return "missing", "submodule %s is not initialised (git submodule update --init -- %s; a member clone gets it from qargi local prepare)" % (t["path"], t["path"])
        if s == " ":
            return "ok", "submodule %s is at the commit HEAD records" % t["path"]
        return "wrong", "submodule %s is %s (git submodule update -- %s)" % (t["path"], "at another commit than HEAD records" if s == "+" else "in a merge conflict", t["path"])
    name = binary_name(t)
    file, on_path = find(t)
    if file is None:
        return "missing", "%s is not installed (%s: %s; qargi env apply installs it)" % (name, where, label(t))
    if t["kind"] == "binary":
        if sha256_of(file) != t["sha256"]:
            return "wrong", "%s at %s is not the file %s pins (sha256 differs; version %s)" % (name, file, where, t["version"])
    else:
        v = go_version_of(file)
        if v is None:
            return "note", "%s is at %s; its version cannot be read: go is not on PATH" % (name, file)
        if isinstance(v, tuple):
            return "wrong", "%s at %s is not a go build of %s (%s)" % (name, file, t["name"], v[1])
        if v != t["version"]:
            return "wrong", "%s at %s is %s; %s pins %s" % (name, file, v, where, t["version"])
    if not on_path:
        return "path", "%s %s is installed in %s, which is not on PATH" % (name, t["version"], os.path.dirname(file))
    return "ok", "%s %s at %s" % (name, t["version"], file)


def install_go(t, go, cwd):
    """(exit status, last lines of output)."""
    env = child_env()
    try:
        r = subprocess.run([go, "install", "%s@%s" % (t["name"], t["version"])], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return 1, "go install did not finish in 1800 s"
    except OSError as e:
        return 1, "could not run %s: %s" % (go, e.strerror or "error")
    return r.returncode, "\n".join((r.stdout + r.stderr).strip().splitlines()[-5:])


def install_binary(t):
    """(exit status, text). A file whose sha256 differs is removed and never installed."""
    import tempfile
    import urllib.request
    d = os.path.expanduser(BIN_DIR)
    os.makedirs(d, mode=0o755, exist_ok=True)
    dest = os.path.join(d, t["name"])
    fd, tmp = tempfile.mkstemp(prefix=".%s." % t["name"], dir=d)
    h, size = hashlib.sha256(), 0
    try:
        with os.fdopen(fd, "wb") as out:
            req = urllib.request.Request(t["url"], headers={"User-Agent": "qargi"})
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
                for block in iter(lambda: resp.read(1 << 20), b""):
                    size += len(block)
                    if size > DOWNLOAD_CAP:
                        raise ValueError("more than %d MB" % (DOWNLOAD_CAP >> 20))
                    h.update(block)
                    out.write(block)
        got = h.hexdigest()
        if got != t["sha256"]:
            return 1, "the file at %s has sha256 %s, not the declared %s; not installed" % (t["url"], got, t["sha256"])
        os.chmod(tmp, 0o755)
        os.replace(tmp, dest)
    except (OSError, ValueError) as e:
        return 1, "could not download %s: %s" % (t["url"], getattr(e, "reason", None) or str(e) or e.__class__.__name__)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return 0, dest


def git(*args, cwd=None, git_dir=None):
    """(exit, stdout, stderr)."""
    rc, out, err = PE.git(*args, cwd=cwd, git_dir=git_dir, config=("protocol.file.allow=always",), timeout=GIT_TIMEOUT,
                          env=dict(child_env(), GIT_OPTIONAL_LOCKS="0"))
    return (1 if rc is None else rc), out.strip(), (err if rc is None else err.strip())


def gitmodules_names(clone):
    """{path: name}."""
    rc, out, _ = git("config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$", cwd=clone)
    names = {}
    for ln in out.splitlines() if rc == 0 else []:
        k, _, v = ln.partition(" ")
        m = re.fullmatch(r"submodule\.(.+)\.path", k)
        if m and v:
            names[v] = m.group(1)
    return names


def source_git_dir(source, path, name):
    """The checkout at REPO/PATH, else the modules directory of its name; None when neither is one."""
    sub = os.path.join(source, path)
    if os.path.isdir(sub):
        rc, top, _ = git("rev-parse", "--show-toplevel", cwd=sub)
        if rc == 0 and os.path.realpath(top) == os.path.realpath(sub):
            rc, gd, _ = git("rev-parse", "--absolute-git-dir", cwd=sub)
            if rc == 0:
                return gd
    for flag in ("--absolute-git-dir", "--git-common-dir"):
        rc, gd, _ = git("rev-parse", "--path-format=absolute", flag, cwd=source)
        cand = os.path.join(gd, "modules", name) if rc == 0 and gd else ""
        if cand and os.path.isfile(os.path.join(cand, "HEAD")):
            return cand
    return None


def checkout(entries, clone, copies, source=None):
    """(paths checked out, notes)."""
    done, notes = [], []
    names = gitmodules_names(clone)
    for t in entries:
        path, declared_name = t["path"], t["name"]
        gname = names.get(path)
        if gname is None:
            notes.append("submodule %s (%s) is not in the .gitmodules of the base branch; not checked out" % (path, declared_name))
            continue
        rc, out, _ = git("ls-tree", "-d", "HEAD", "--", path, cwd=clone)
        m = re.match(r"^160000 commit ([0-9a-f]{40,64})\t", out) if rc == 0 else None
        if not m:
            notes.append("submodule %s: HEAD of the base branch records no submodule commit at that path; not checked out" % path)
            continue
        sha = m.group(1)
        if not source:
            notes.append("submodule %s: the run was cloned from a URL, so its objects are not on this host and are not fetched; not checked out" % path)
            continue
        src = source_git_dir(source, path, gname)
        if src is None:
            notes.append("submodule %s is not initialised in %s; nothing is fetched: git -C %s submodule update --init -- %s, then prepare again" % (path, source, source, path))
            continue
        rc, _, _ = git("cat-file", "-e", sha + "^{commit}", git_dir=src)
        if rc != 0:
            notes.append("submodule %s: the commit HEAD records (%s) is not in %s; nothing is fetched: git -C %s/%s fetch, then prepare again" % (path, sha[:12], src, source, path))
            continue
        copy = os.path.join(copies, gname + ".git")
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        steps = (("clone", "-q", "--mirror", "--no-hardlinks", src, copy), ("--git-dir", copy, "update-ref", "refs/heads/qargi-pin", sha),
                 ("--git-dir", copy, "remote", "remove", "origin"), ("-C", clone, "config", "submodule.%s.url" % gname, copy),
                 ("-C", clone, "submodule", "update", "-q", "--init", "--", path), ("-C", os.path.join(clone, path), "remote", "set-url", "--push", "origin", "DISABLED"))
        failed = None
        for step in steps:
            rc, _, err = git(*step)
            if rc != 0:
                failed = (step, err)
                break
        if failed:
            notes.append("submodule %s: git %s failed (%s); not checked out" % (path, " ".join(failed[0][:3]), (failed[1].splitlines() or ["no message"])[-1][:160]))
            continue
        done.append(path)
    return done, notes


def main(argv):
    if argv[:1] != ["checkout"]:
        print("usage: tools.py checkout --answers FILE --role ROLE --clone DIR --copies DIR [--source REPO]", file=sys.stderr)
        return 2
    opts, i = {}, 1
    while i < len(argv):
        if argv[i] in ("--answers", "--role", "--clone", "--copies", "--source") and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            print("usage: tools.py checkout --answers FILE --role ROLE --clone DIR --copies DIR [--source REPO]", file=sys.stderr)
            return 2
    if any(k not in opts for k in ("--answers", "--role", "--clone", "--copies")):
        print("usage: tools.py checkout --answers FILE --role ROLE --clone DIR --copies DIR [--source REPO]", file=sys.stderr)
        return 2
    try:
        with open(opts["--answers"]) as f:
            answers = json.load(f)
    except (OSError, ValueError) as e:
        print("qargi: note: the answers could not be read (%s); no submodule checked out" % e, file=sys.stderr)
        return 0
    entries = [t for t in declared(answers, opts["--role"]) if t["kind"] == "submodule"]
    if not entries:
        return 0
    done, notes = checkout(entries, opts["--clone"], opts["--copies"], opts.get("--source"))
    for n in notes:
        print("qargi: note: " + n, file=sys.stderr)
    if done:
        print("SUBMODULES=" + ",".join(done))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
