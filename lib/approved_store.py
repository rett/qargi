#!/usr/bin/env python3
"""What qargi last accepted of a project's answer, kept apart from the answers so that an edit of the answers file is never taken for an acceptance.
One JSON file {"version": 1, "projects": {NAME: ENTRY}}, mode 600, replaced whole under FILE.lock. A file that cannot be read is Damaged, never "no entry"."""
import fcntl, json, os, tempfile


class Damaged(Exception):
    pass


def _bad(path, what, why):
    return Damaged("%s cannot be read as %s (%s); restore it or remove it by hand" % (path, what, why))


def load(path, what):
    """WHAT names the store in the text of Damaged."""
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"version": 1, "projects": {}}
    except Exception as e:      # not only OSError and ValueError: a deeply nested file raises RecursionError
        raise _bad(path, what, e) from e
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        raise _bad(path, what, 'it has no "projects" object')
    return data


def get(path, name, what):
    """None when there is no entry; one that is not an object (null included) is Damaged."""
    projects = load(path, what)["projects"]
    if name not in projects:
        return None
    if not isinstance(projects[name], dict):
        raise _bad(path, what, "the entry of %s is not an object" % name)
    return projects[name]


def update(path, name, entry, what):
    """ENTRY None removes. True when the file was written, the same ENTRY again included."""
    if entry is None and not os.path.exists(path):
        return False
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    lock = os.open(path + ".lock", os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load(path, what)
        if entry is not None:
            data["projects"][name] = entry
        elif name in data["projects"]:
            del data["projects"][name]
        else:
            return False
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", dir=d)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=1, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    finally:
        os.close(lock)
    return True
