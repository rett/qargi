"""Publication and discovery of a single report directly under OUT."""
import json
import os
import re
import stat
import sys

MAX_REPORT = 1 << 20
STATUS = re.compile(r"[#*_>\x60\s]*(?:(?i:status)[*_\x60]*\s*:[#*_>\x60\s]*)?(BLOCKED|DONE)(?![A-Za-z0-9])")


def status(text):
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    match = STATUS.match(first)
    return match[1] if match else None


def consistent(text, man):
    stated = status(text)
    if not isinstance(man, dict) or man.get("status") not in ("DONE", "BLOCKED"):
        raise ValueError("a report manifest needs status DONE or BLOCKED")
    if stated and man["status"] != stated:
        raise ValueError("report status %s conflicts with manifest status %s" % (stated, man["status"]))


def manifest(text, branch, sha, role, slug, name, source):
    result = status(text) or "DONE"
    return dict(status=result, blocked_reason="the member's report begins with BLOCKED" if result == "BLOCKED" else "",
                task="read-only run %s %s: %s" % (role, slug, source), base=dict(branch=branch, sha=sha),
                branch="", scope=[], done=dict(command="", exit_code=None, output_tail=""), gates=[],
                commits=[], touched_paths=[], artifacts=[dict(path=name, kind="report")])


def read(path, limit, *, parent=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("expected a regular file with a single name")
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("file too large (over %d bytes)" % limit)
        return data


def document(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON field")
        return obj
    try:
        doc = json.loads(read(path, 8 << 20), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("excessive JSON nesting") from exc
    if not isinstance(doc, dict):
        raise ValueError("expected a JSON object")
    return doc


def decode(raw):
    if b"\0" in raw:
        raise ValueError("report contains NUL")
    return raw.decode("utf-8")


def registry_line(out):
    """The lead's registry line of the run beside OUT (STATE/local-runs.jsonl, the last line that names it), found by the real path of the run directory, or
    for a saved copy (STATE/runs/ID) by its id; {} when there is none or the registry cannot be read. It is only read, never written, in a member's check too."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import paths
    rd = os.path.realpath(os.path.dirname(os.path.abspath(out)))
    st = paths.state()
    saved = os.path.dirname(rd) == os.path.realpath(os.path.join(st, "runs"))
    found = {}
    try:
        with open(os.path.join(st, "local-runs.jsonl"), errors="replace") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                r = o.get("run") if isinstance(o, dict) else None
                if isinstance(r, str) and r and (os.path.realpath(r) == rd or (saved and os.path.basename(r.rstrip("/")) == os.path.basename(rd))):
                    found = o
    except OSError:
        return {}
    return found


def output(path):
    """A prepared run owns RUN/out, even when a competing product exists."""
    path = os.path.abspath(path)
    if os.path.islink(path):
        raise ValueError("linked output directory")
    if os.path.basename(path) == "out":
        return path  # Never descend into OUT/out, even if OUT lost its manifest.
    child = os.path.join(path, "out")
    prepared = os.path.lexists(os.path.join(path, "refs.before")) or registry_line(child)
    if not prepared and any(os.path.lexists(os.path.join(path, name)) for name in ("patches", "manifest.json")):
        return path
    if os.path.islink(child):
        raise ValueError("linked output directory")
    if os.path.isdir(child):
        return child
    if prepared:
        raise ValueError("missing output directory")
    return path


def discover(out):
    """Return (name, text) or None. Never pick a winner from multiple candidates."""
    fd = os.open(os.path.abspath(out), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        name = None
        with os.scandir(fd) as entries:
            for entry in entries:
                n = entry.name
                if n == "report.md" or (n.endswith("-report.md") and n[0] != "." and n != "-report.md"):
                    if name:
                        raise ValueError("multiple reports in OUT")
                    name = n
        if name:
            return name, decode(read(name, MAX_REPORT, parent=fd))
    finally:
        os.close(fd)


def require_report(out):
    selected = discover(out)
    if not selected or not selected[1].strip():
        raise ValueError("missing or empty read-only report")
    return selected


def present(out):
    try:
        require_report(out)
        return True
    except (OSError, ValueError):
        return False


def publish(out, temp, name, branch, sha, role, slug, source):
    """Check the staged text and any existing manifest before replacing a report."""
    text = decode(read(temp, MAX_REPORT))
    if not text.strip():
        raise ValueError("empty report")
    if name == "report.md":
        found = discover(out)
        if found and found[0] != name:
            raise ValueError("another report already exists in OUT")
    target = os.path.join(out, name)
    path = os.path.join(out, "manifest.json")
    exists = os.path.lexists(path)
    if exists:
        consistent(text, document(path))
    else:
        man = manifest(text, branch, sha, role, slug, name, source)
    os.chmod(temp, 0o644)
    os.replace(temp, target)
    print("wrote %s (%d bytes)" % (target, len(text.encode())))
    if exists:
        print("kept %s (the member wrote one)" % path)
    else:
        import tempfile
        fd, stage = tempfile.mkstemp(prefix=".manifest.", dir=out)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(man, f, indent=2)
                f.write("\n")
                os.fchmod(fd, 0o644)
            os.replace(stage, path)
        finally:
            if os.path.lexists(stage):
                os.unlink(stage)
        print("wrote %s (status %s, commits: [])" % (path, man["status"]))


if __name__ == "__main__":
    try:
        if sys.argv[1] == "present":
            sys.exit(0 if present(sys.argv[2]) else 1)
        if sys.argv[1] == "output":
            print(output(sys.argv[2]))
        elif sys.argv[1] == "inspect":
            out = sys.argv[2]
            name, text = require_report(out)
            if sys.argv[3:] == ["--with-manifest"]:
                path = os.path.join(out, name.removesuffix("report.md") + "manifest.json")
                if os.path.lexists(path):
                    consistent(text, document(path))
        else:
            publish(*sys.argv[2:])
    except (ValueError, OSError) as e:
        sys.exit("qargi: cannot %s report: %s" % ("publish" if sys.argv[1] == "publish" else "inspect", e))
