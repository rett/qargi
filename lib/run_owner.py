#!/usr/bin/env python3
"""Which agent of the lead's session works in which run (docs/members-and-providers/README.md, One agent, one run).

usage: run_owner.py reassign|forget RUN

Two files tie them, one named after each. link(2) makes a file whole and only once, so of two hooks one wins without a lock. The agent's comes first: a hook that
dies before the second leaves an agent that can finish its claim and a run that is still free."""
import json
import os
import re
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

AGENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:@+-]{0,199}\Z")
MAX = 32768
TEMP = ".new-"


class Taken(Exception):
    pass


class Unusable(Exception):
    pass


def base():
    return os.path.join(paths.state(), "run-owners")


def half(kind, name):
    import hashlib                                             # here and in write(), not at the top: the guard imports this module before every call
    return os.path.join(base(), kind, hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest() + ".json")


def words(e):
    return " ".join(str(getattr(e, "strerror", None) or e).split())[:120] or type(e).__name__


def directories(make=True):
    for d in (base(), os.path.join(base(), "agents"), os.path.join(base(), "runs")):
        try:
            if make:
                try:
                    os.mkdir(d, 0o700)
                except FileExistsError:
                    pass
            st = os.lstat(d)
        except FileNotFoundError:
            if not make:
                return False
            raise Unusable("%s cannot be made (No such file or directory)" % d)
        except OSError as e:
            raise Unusable("%s cannot be used (%s)" % (d, words(e)))
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
            raise Unusable("%s is no directory that only its owner writes" % d)
    return True


def read(path):
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid():
                raise ValueError("it is no regular file of this user")
            raw = f.read(MAX + 1)
        if len(raw) > MAX:
            raise ValueError("it is too long")
        doc = json.loads(raw)
        if not (isinstance(doc, dict) and doc.get("schema") == 1 and set(doc) in ({"schema", "agent", "run"}, {"schema", "agent", "run", "released"})
                and isinstance(doc["agent"], str) and AGENT.match(doc["agent"]) and isinstance(doc["run"], str) and doc.get("released", True) is True):
            raise ValueError("it is no record of an agent and its run")
        kind = os.path.basename(os.path.dirname(path))
        if path != half(kind, doc["agent" if kind == "agents" else "run"]):
            raise ValueError("it is the record of another one")
        return doc
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as e:
        raise Unusable("%s cannot be read (%s)" % (path, words(e)))


def write(path, doc, replace=False):
    import tempfile
    temp = None
    try:
        fd, temp = tempfile.mkstemp(prefix=TEMP, dir=os.path.dirname(path))
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f)
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(temp, path)
            temp = None
        else:
            os.link(temp, path)
        return True
    except FileExistsError:
        return False
    except (OSError, ValueError) as e:
        raise Unusable("%s cannot be written (%s)" % (path, words(e)))
    finally:
        if temp:
            remove(temp)


def remove(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise Unusable("%s cannot be removed (%s)" % (path, words(e)))


def held(path, agent, run):
    doc = read(path)
    if doc is None:
        return False
    if doc["run"] != run:
        raise Taken("this agent works in the run %s, and an agent works in one run" % doc["run"])
    if "released" in doc:
        raise Taken("the lead took the run %s from this agent (qargi local reassign)" % run)
    return True


def claim(agent, run):
    directories()
    mine, its = half("agents", agent), half("runs", run)
    record = {"schema": 1, "agent": agent, "run": run}

    def others():
        doc = read(its)
        if doc and doc["agent"] != agent:
            raise Taken("the run %s belongs to another agent" % run)
        return doc
    had = others()
    made = not held(mine, agent, run) and write(mine, record)
    if not made and not held(mine, agent, run):
        raise Taken("the run %s was just taken from this agent" % run)
    if had:
        return
    if not write(its, record):
        try:
            if others():
                return
        except Taken:
            if made:
                remove(mine)
            raise
        raise Taken("the run %s was just taken from this agent" % run)
    if not held(mine, agent, run):
        raise Taken("the run %s was just taken from this agent" % run)


def agents_of(run):
    out, d = {}, os.path.join(base(), "agents")
    try:
        names = os.listdir(d)
    except OSError as e:
        raise Unusable("%s cannot be read (%s)" % (d, words(e)))
    for name in names:
        if name.endswith(".json"):
            try:
                doc = read(os.path.join(d, name))
            except Unusable:                                   # it refuses its own agent and says nothing about this run
                continue
            if doc and doc["run"] == run:
                out[os.path.join(d, name)] = doc
    return out


def reassign(run):
    """The agents that let go now. Their files stay, marked, so that none comes back to this run or takes another."""
    if not directories(make=False):
        return []
    tied, its = agents_of(run), half("runs", run)
    try:
        doc = read(its)
    except Unusable:
        doc = None
    if doc:
        path = half("agents", doc["agent"])
        try:
            if read(path) is None:
                tied[path] = doc
        except Unusable:
            pass
    gone = []
    for path, doc in sorted(tied.items()):
        if "released" not in doc:
            write(path, dict(doc, released=True), replace=True)
            gone.append(doc["agent"])
    remove(its)                                                # last: nobody takes the run before
    return gone


def forget(run):
    if not directories(make=False):
        return
    for path in agents_of(run):
        remove(path)
    remove(half("runs", run))
    for d in ("agents", "runs"):
        d = os.path.join(base(), d)
        for name in os.listdir(d):
            path = os.path.join(d, name)
            try:
                if name.startswith(TEMP) and time.time() - os.lstat(path).st_mtime > 3600:
                    remove(path)
            except FileNotFoundError:
                pass


def main(argv):
    if len(argv) != 2 or argv[0] not in ("reassign", "forget") or not os.path.isabs(argv[1]):
        print("usage: run_owner.py reassign|forget RUN", file=sys.stderr)
        return 2
    verb, run = argv
    try:
        if verb == "forget":                                   # RUN as it is written: the directory may be gone, or a link to another run by now
            forget(run)
            return 0
        gone = reassign(os.path.realpath(run))
    except Unusable as e:
        print("the record of the agents and their runs: %s" % e, file=sys.stderr)
        return 1
    print("\n".join(gone), end="\n" if gone else "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
