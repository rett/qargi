#!/usr/bin/env python3
"""The store of what qargi last accepted of a project's answer, kept in the lead's state apart from the answers, so that an edit of the answers file is never
taken for an acceptance: one JSON file {"version": 1, "projects": {NAME: ENTRY}}, mode 600, replaced whole under a lock beside it (FILE.lock).
Used by lib/suite_env.py (verify.environment, STATE/verify-env.json) and lib/owned_approval.py (runs.owned_refs, STATE/approved/owned-refs.json); what an
entry holds is theirs. A file that cannot be read is Damaged, never "no entry". Standard library only; no command line."""
import fcntl, json, os, tempfile


class Damaged(Exception):
    """The file is there and cannot be read as a store: the text says which and why."""


def _bad(path, what, why):
    return Damaged("%s cannot be read as %s (%s); restore it or remove it by hand" % (path, what, why))


def load(path, what):
    """The whole store at PATH (an empty one when there is no file); WHAT names it in the text of Damaged."""
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"version": 1, "projects": {}}
    except Exception as e:      # not only OSError and ValueError: a deeply nested file raises RecursionError, and any load failure is a damaged file, never "no entry"
        raise _bad(path, what, e) from e
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        raise _bad(path, what, 'it has no "projects" object')
    return data


def get(path, name, what):
    """The entry of project NAME, or None when it has none. An entry that is not an object (null included) is a damaged file, never "no entry"."""
    projects = load(path, what)["projects"]
    if name not in projects:
        return None
    if not isinstance(projects[name], dict):
        raise _bad(path, what, "the entry of %s is not an object" % name)
    return projects[name]


def update(path, name, entry, what):
    """Store ENTRY as the one of project NAME, or remove NAME's when ENTRY is None; True when the file was changed (removing an entry that is not there leaves
    it untouched). Written to a temporary file in the same directory (mode 600) and renamed, under an exclusive lock, so two writers do not lose each other's entry."""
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
