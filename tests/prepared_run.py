"""`qargi local prepare` as a setup step of a shell test: made once for one input, and written again for each later run that asks for the same.

  python3 tests/prepared_run.py KEEP [--also SCRIPT] QARGI local prepare ARGS...

Prints what the prepare printed and ends as it did. KEEP is a directory of the test. The input is everything but the slug: the arguments, the environment, the
files of HOME and QARGI_CONF, the lead's state without its runs, the refs, worktrees, changes and configuration of the repository, and the tool and the stand-ins on
PATH when they are the test's own. The first prepare of an input runs, and SCRIPT after it (RUN is set), as part of the step; what they made is kept as it was then. A later
one gets a run with a name, TMP, identity, generation and times of its own, made from the kept files: every path, slug and number a record holds names the new
run, its directories by their own inode and creation time, as attempts.py checks them. A prepare that fails, one of a URL or of a command runtime, and one that
changed anything else in the state is not kept. A case ABOUT prepare calls the verb.
"""
import fcntl
import hashlib
import json
import os
import pickle
import re
import secrets
import stat
import string
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "lib")]
REGISTRY = "local-runs.jsonl"


def listing(top, skip=()):
    """[(path, mode, content or link)] of the files below top; names in skip are left out at the first level."""
    found = []
    for base, dirs, files in os.walk(top):
        if base == str(top):
            dirs[:], files = [d for d in dirs if d not in skip], [f for f in files if f not in skip]
        dirs.sort()
        for name in sorted(files + [d for d in dirs if os.path.islink(os.path.join(base, d))]):
            path = os.path.join(base, name)
            st = os.lstat(path)
            body = os.readlink(path) if stat.S_ISLNK(st.st_mode) else Path(path).read_bytes() if stat.S_ISREG(st.st_mode) else st.st_ino
            found.append((path, st.st_mode, body))
    return found


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True).stdout


def state_rest(state):
    return listing(state, ("attempts", "runs", REGISTRY, REGISTRY + ".lock"))


def fingerprint(also, args, repo, state):
    env = sorted((k, v) for k, v in os.environ.items() if k not in ("_", "SHLVL", "OLDPWD"))
    test = os.environ.get("TMPDIR", "/nonexistent")
    own = [d for d in dict.fromkeys(os.environ["PATH"].split(":")) if d.startswith(("/tmp/", "/dev/shm/", test)) and os.path.isdir(d)]
    tool = Path(args[0]).resolve().parent.parent
    parts = [also, args[1:], [Path(a).read_bytes() for a in args[1:] if os.path.isfile(a)], os.getcwd(), env, listing(os.environ["HOME"]), listing(os.environ["QARGI_CONF"]), state_rest(state), [listing(d) for d in own],
             [(p, os.lstat(p).st_mtime_ns, os.lstat(p).st_size) for p, *_ in listing(tool / "lib")] if tool != HERE.parent else str(tool)]
    parts += [git(repo, "for-each-ref", "--format=%(refname) %(objectname) %(symref)"), git(repo, "rev-parse", "--absolute-git-dir", "HEAD"),
              git(repo, "worktree", "list", "--porcelain"), git(repo, "status", "--porcelain"), git(repo, "config", "--list")]
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def tree(top):
    """{path: (mode, mtime, content or link)} of top and all below it, a directory before what it holds; None when it is not there."""
    found = {}
    todo = [str(top)] if os.path.lexists(top) else []
    for path in todo:
        st = os.lstat(path)
        body = None
        if stat.S_ISDIR(st.st_mode):
            todo += sorted(e.path for e in os.scandir(path))
        elif stat.S_ISLNK(st.st_mode):
            body = os.readlink(path)
        elif stat.S_ISREG(st.st_mode):
            body = Path(path).read_bytes()
        else:
            return None
        found[path] = (st.st_mode, st.st_mtime_ns, body)
    return found


def rows(state, run):
    with open(os.path.join(state, REGISTRY), "rb") as f:
        return [line for line in f if json.loads(line).get("run") == run]


def keep(file, run, slug, state, out, err):
    name = os.path.basename(run)
    row, = rows(state, run)
    tmp = json.loads(row)["tmpdir"]
    attempts = os.path.join(state, "attempts")
    private = json.loads(Path(attempts, name, "state.json").read_text())
    work = json.loads(Path(attempts, name, "work.json").read_text())
    if not re.fullmatch(r"qargi\.\w{6}", name) or not re.fullmatch(r"qargi-run\.\w{6}", os.path.basename(tmp)) or private["attempts"][-1]["dispatch"] is not None \
            or "request" in private["prepared"]:
        return
    files = {}
    for top in (run, tmp, os.path.join(attempts, name), os.path.join(attempts, ".locks", name + ".lock"), os.path.join(state, "runs", name)):
        part = tree(top)
        if part is None:
            return
        files.update(part)
    kept = dict(run=run, tmp=tmp, slug=slug, row=row, out=out, err=err, files=files, identity=private["prepared"]["identity"],
                generation=work["tmp"]["generation"], epoch=private["prepared"]["epoch"], work=work)
    with open(file + ".new", "wb") as f:
        pickle.dump(kept, f)
    os.rename(file + ".new", file)


def fresh(parent, prefix):
    while True:
        path = os.path.join(parent, prefix + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(6)))
        if not os.path.lexists(path):
            return path


def make(kept, slug, state):
    from attempts import Store
    run, tmp = fresh(os.path.dirname(kept["run"]), "qargi."), fresh(os.path.dirname(kept["tmp"]), "qargi-run.")
    now, utc = int(time.time()), lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)).encode()
    swap = {os.path.basename(kept["run"]): os.path.basename(run), os.path.basename(kept["tmp"]): os.path.basename(tmp),
            "agent/" + kept["slug"]: "agent/" + slug, '"slug":' + json.dumps(kept["slug"]): '"slug":' + json.dumps(slug),
            kept["identity"]: secrets.token_hex(16), kept["generation"]: secrets.token_hex(16)}
    swap = {a.encode(): b.encode() for a, b in swap.items()}
    for back in range(0, 60):                             # the step's own seconds: the epoch and the seconds that followed it
        swap[b"%d" % (kept["epoch"] + back)] = b"%d" % now
        swap[utc(kept["epoch"] + back)] = utc(now)
    pattern = re.compile(b"|".join(re.escape(a) + (rb"(?![\w-])" if a.startswith(b"agent/") else b"") for a in swap))
    renew = lambda data: pattern.sub(lambda m: swap[m[0]], data)
    name = lambda path: os.fsdecode(renew(os.fsencode(path)))
    times = []
    for path, (mode, mtime, body) in kept["files"].items():
        new = name(path)
        if stat.S_ISDIR(mode):
            os.mkdir(new)
            times.append((new, mtime))
        elif stat.S_ISLNK(mode):
            os.symlink(name(body), new)
            continue
        else:
            raw = "/objects/" in path or path.endswith("/.git/index")
            with open(new, "xb") as f:
                f.write(body if raw else renew(body))
            os.utime(new, ns=(mtime, mtime))
        os.chmod(new, stat.S_IMODE(mode))
    work = json.loads(renew(json.dumps(kept["work"]).encode()))
    for item in work.values():
        st, up = os.lstat(item["path"]), os.lstat(os.path.dirname(item["path"]))
        item.update(inode=[st.st_dev, st.st_ino], parent=[up.st_dev, up.st_ino], fs=Store._dir_fs(item["path"]))
    record = os.path.join(state, "attempts", os.path.basename(run), "work.json")
    text = Path(record).read_text()
    Path(record).write_text(json.dumps(work, sort_keys=True, separators=(",", ":")) + ("\n" if text.endswith("\n") else ""))
    for path, mtime in reversed(times):
        os.utime(path, ns=(mtime, mtime))
    subprocess.run(["git", "-C", run + "/clone", "update-index", "-q", "--refresh"], check=True, stdout=subprocess.DEVNULL)
    with open(os.path.join(state, REGISTRY + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(os.path.join(state, REGISTRY), "ab") as f:
            f.write(renew(kept["row"]))
    return renew(kept["out"]), renew(kept["err"])


def main(argv):
    top, argv = argv[0], argv[1:]
    also = ""
    if argv[0] == "--also":
        also, argv = argv[1], argv[2:]
    value = lambda flag: next((b for a, b in zip(argv, argv[1:]) if a == flag), "")
    slug, repo, state = value("--slug"), value("--repo"), os.environ["QARGI_STATE"]
    plain = argv[1:3] == ["local", "prepare"] and argv.count("--slug") == 1 and argv.count("--scratch") == 1 and re.fullmatch(r"[a-z0-9-]+", slug)
    if plain:
        at = argv.index("--slug")
        same = argv[:at] + argv[at + 2:]
        plain = bool(repo) and not git(repo, "for-each-ref", "refs/heads/agent/" + slug, "refs/remotes/origin/agent/" + slug)
    if plain:
        os.makedirs(top, exist_ok=True)
        file = os.path.join(top, fingerprint(also, same, repo, state))
        if os.path.exists(file):
            with open(file, "rb") as f:
                out, err = make(pickle.load(f), slug, state)
            sys.stdout.buffer.write(out)
            sys.stderr.buffer.write(err)
            return 0
        before = state_rest(state) if os.path.isdir(state) else None
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    run = os.fsdecode(next((l[4:] for l in p.stdout.splitlines() if l.startswith(b"RUN=")), b""))
    rc = p.returncode
    if rc == 0 and run and also:
        rc = subprocess.run(["bash", "-c", also], env=dict(os.environ, RUN=run), stdout=sys.stderr).returncode
    if plain and rc == 0 and run and before == state_rest(state):
        keep(file, run, slug, state, p.stdout, p.stderr)
    sys.stdout.buffer.write(p.stdout)
    sys.stderr.buffer.write(p.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
