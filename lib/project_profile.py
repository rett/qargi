"""qargi project profile check, and the one resolver of the profile a run gets. Read only.

project_profile.py check CONF ANSWERS PROFILE (exit 1 when it still carries the shipped template header, 2 when PROFILE is missing) | warn CONF ANSWERS (one WARN line then) |
resolve CONF ANSWERS REPO URL (one JSON line). name and path there are in the form of bash's printf %b: a file name is bytes, JSON holds characters."""
import hashlib
import json
import os
import re
import stat
import sys

HEAD_LINES = 12     # the template header is at the top; look no further
TITLE = re.compile(r"^#+\s*Example profile\b", re.I)
COPY = re.compile(r"profiles/<[^>]*>\.md")
DOC_FILES = ("CLAUDE.md", "AGENTS.md", "Makefile")


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# the forms of lib/attempts.py PROFILE_FILE, PROFILE_WHY; tests/test_project_profile.sh compares them
PROFILE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.md")
PROFILE_WHY = re.compile(r"[a-z][a-z0-9-]{0,39}")
# a line that review check reads as the run's SCOPE (lib/local.sh TB_SCOPE_RE, lib/review_check.py)
SCOPE_LINE = re.compile(rb"^[ \t\v\f\r]*(?:[-*][ \t\v\f\r]+)?SCOPE:", re.M)
BLANK = b" \t\n\v\f\r"
# OWNER/REPO as whole parts of the address, not inside COWNER/REPOS
PLACEHOLDER = re.compile(r"(?:^|[/:])OWNER/REPO(?:\.git)?(?:/|$)")


def url_name(url):
    return re.sub(r"\.git$", "", url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1])


def name_source(ans):
    """(name, the answer it comes from)"""
    repo = ans.get("repo") if isinstance(ans.get("repo"), dict) else {}
    path = repo.get("path") or ""
    if isinstance(path, str) and path.strip():
        return os.path.basename(os.path.normpath(os.path.expanduser(path))), "repo.path"
    url = repo.get("url") or ""
    if isinstance(url, str) and url.strip() and not PLACEHOLDER.search(url):
        return url_name(url), "repo.url"
    name = ans.get("project")
    return (name if isinstance(name, str) else ""), "the name"


def repo_name(ans):
    return name_source(ans)[0]


def shown(text):
    """A character that does not print is written as its escape."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape", "backslashreplace").decode("ascii") for c in text)


def bytes_form(text):
    """For bash's printf %b, which gives the same bytes back."""
    return "".join(chr(b) if 0x20 <= b < 0x7f and b != 0x5c else "\\x%02x" % b for b in os.fsencode(text))


def profile_for(conf, answers, repo, url):
    """answers is None for a run in no project; then one of repo and url is ""."""
    if answers is not None:
        name, what = name_source(answers)
        after = "%s of project %s" % (what, answers.get("project"))
    elif repo:
        name, after = os.path.basename(repo.rstrip("/")), "the directory of --repo; the repository is in no project"
    else:
        last = (url or "")[:-1] if (url or "").endswith("/") else (url or "")
        name, after = re.sub(r"\.git$", "", last.rsplit("/", 1)[-1]), "the last part of --repo-url; the repository is in no project"
    out = {"file": None, "path": None, "sha256": None, "why": None, "name": name}
    if not name or name in (".", "..") or "/" in name or "\0" in name:
        out.update(why="no-name", says=shown("none: the repository has no name to look a profile up by (named after %s)" % after))
        return out
    path = os.path.join(conf, "profiles", name + ".md")
    out["path"] = path

    def left(why, text):
        out.update(why=why, says=shown("none: %s %s, so it is left out" % (path, text)))
        return out
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        out.update(why="absent", says=shown("none: no %s (named after %s)" % (path, after)))
        return out
    except OSError as e:
        return left("unreadable", "cannot be read (%s)" % (e.strerror or e))
    if stat.S_ISLNK(st.st_mode):
        return left("link", "is a link")
    if not stat.S_ISREG(st.st_mode):
        return left("not-file", "is not a regular file")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return left("not-file", "is not a regular file")
            data = f.read()
    except OSError as e:
        return left("unreadable", "cannot be read (%s)" % (e.strerror or e))
    if not data.strip(BLANK):
        return left("empty", "is empty")
    if SCOPE_LINE.search(data):
        return left("scope-line", "has a line that starts SCOPE:, which review check would read as the run's limit")
    digest = hashlib.sha256(data).hexdigest()
    out.update(file=name + ".md" if PROFILE_FILE.fullmatch(name + ".md") else None, sha256=digest,
               says=shown("%s (sha256 %s), in the task block" % (path, digest[:12])))
    return out


def repo_dir(ans):
    repo = ans.get("repo") if isinstance(ans.get("repo"), dict) else {}
    path = repo.get("path") or ""
    if isinstance(path, str) and path.strip():
        return os.path.expanduser(path)
    here = os.path.realpath(os.getcwd())
    while True:
        if os.path.exists(os.path.join(here, ".git")):
            return here
        up = os.path.dirname(here)
        if up == here:
            return None
        here = up


def header_findings(lines):
    out = []
    for n, ln in enumerate(lines[:HEAD_LINES], 1):
        if TITLE.match(ln) or COPY.search(ln):
            out.append((n, ln.strip()))
    return out


def gates_section(lines):
    out, inside = [], False
    for n, ln in enumerate(lines, 1):
        if re.match(r"^#+\s", ln):
            inside = bool(re.match(r"^#+\s*Gates\b", ln, re.I))
            continue
        if inside:
            out.append((n, ln))
    return out


def is_path(span):
    """Names files, not a command."""
    if re.search(r"\s", span):
        return False
    return "*" in span or span.endswith("/") or bool(re.fullmatch(r"[\w./-]+\.(md|txt|json|ya?ml|toml|rst)", span))


def make_targets(text):
    out = set()
    for ln in text.splitlines():
        m = re.match(r"^([^\s#:=\t][^:=#]*?)\s*:(?![=:])", ln)
        if m:
            out.update(w for w in m.group(1).split() if not w.startswith("."))
        m = re.match(r"^\.PHONY\s*:(.*)", ln)
        if m:
            out.update(m.group(1).split())
    return out


def gate_commands(lines):
    seen, out = set(), []
    for n, ln in gates_section(lines):
        for span in re.findall(r"`([^`\n]+)`", ln):
            span = span.strip()
            if span and re.match(r"[a-z./_]", span) and not is_path(span) and span not in seen:
                seen.add(span)
                out.append((n, span))
    return out


def known(cmd, repo, text, targets):
    if cmd in text:
        return True
    words = cmd.split()
    if words and words[0] == "make":
        asked = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
        if targets is not None and all(w in targets for w in asked):
            return True
    return bool(words) and "/" in words[0] and os.path.exists(os.path.join(repo, words[0]))


def read_lines(path):
    try:
        with open(path, errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return None


def check(conf, answers, given):
    ans = load(answers) if answers else {}
    name = repo_name(ans)
    repo = repo_dir(ans)
    if not name and repo:
        name = os.path.basename(repo.rstrip("/"))
    path = given or os.path.join(conf, "profiles", name + ".md")
    lines = read_lines(path)
    if lines is None:
        if given:
            print("qargi: no such profile file: " + given, file=sys.stderr)
            return 2
        print("no profile at %s (a profile is optional; the example to copy is examples/myproject/profile.md of the qargi install)" % path)
        return 0
    print("profile: %s%s" % (path, " (repository %s)" % name if name else ""))
    rc = 0
    heads = header_findings(lines)
    for n, text in heads:
        print('FAIL line %d still carries the shipped template header: "%s"' % (n, text[:100]))
    if heads:
        print("FAIL replace the title and drop the \"Copy to\" line: this profile is the shipped example, not one for %s" % (name or "this repository"))
        rc = 1
    warned = 0
    cmds = gate_commands(lines)
    if repo is None or not os.path.isdir(repo):
        print("WARN the repository directory is not known or not found, so the gate commands were not checked (answers repo.path)")
        warned += 1
    else:
        docs = {}
        for f in DOC_FILES:
            try:
                with open(os.path.join(repo, f), errors="replace") as fh:
                    docs[f] = fh.read()
            except OSError:
                pass
        if not docs:
            print("WARN none of the instruction files or the Makefile is in %s, so the gate commands were not checked" % repo)
            warned += 1
        else:
            text = "\n".join(docs.values())
            targets = make_targets(docs["Makefile"]) if "Makefile" in docs else None
            for n, cmd in cmds:
                if not known(cmd, repo, text, targets):
                    print("WARN line %d: gate `%s` is not in the instruction files or the Makefile targets of %s" % (n, cmd, repo))
                    warned += 1
            if not warned:
                print("ok   %d gate commands, each found in the repository's instruction files or Makefile" % len(cmds) if cmds else "ok   the profile lists no gate command")
    if warned:
        print("%d warning%s (gates are only looked for in those files; a gate the repository runs some other way is fine)" % (warned, "" if warned == 1 else "s"))
    return rc


def warn(conf, answers):
    ans = load(answers)
    if not ans:
        return 0
    path = os.path.join(conf, "profiles", repo_name(ans) + ".md")
    lines = read_lines(path)
    if lines and header_findings(lines):
        print("WARN: the profile %s still carries the shipped template header; adapt it to the repository (qargi project profile check %s)" % (path, ans.get("project") or "NAME"))
    return 0


def resolve(conf, answers, repo, url):
    ans = None
    if answers:
        ans = load(answers)
        if not isinstance(ans, dict):
            ans = {}
    out = profile_for(conf, ans, repo, url)
    out.update((k, bytes_form(out[k])) for k in ("name", "path") if out[k] is not None)
    print(json.dumps(out, sort_keys=True))
    return 0


def main(argv):
    if len(argv) == 5 and argv[1] == "check":
        return check(argv[2], argv[3], argv[4])
    if len(argv) == 4 and argv[1] == "warn":
        return warn(argv[2], argv[3])
    if len(argv) == 6 and argv[1] == "resolve":
        return resolve(argv[2], argv[3], argv[4], argv[5])
    print("usage: project_profile.py check CONF ANSWERS PROFILE | warn CONF ANSWERS | resolve CONF ANSWERS REPO URL", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
