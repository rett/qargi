#!/usr/bin/env python3
"""qargi secret-scan: scan commits or a tree for secrets with gitleaks and check every finding against the project's allowlist.

Command line (bin/qargi execs this module's main):
  secret_scan.py [--project P] (--range A..B | --commit C | --tree DIR) [--allow FILE] [--json]
The repository of --range and --commit is the one around the current directory. The last line of standard output is the verdict:
  secret-scan pass N commits, K allowed                      (tree mode: secret-scan pass tree, K allowed)
  secret-scan fail N commits, K allowed, U not allowed: RULE FILE COMMIT LINE; ...
  secret-scan fail: REASON                                   (the scan did not run, or its result cannot be trusted)
With --json the only output is one JSON object (kind qargi-secret-scan): verdict, mode, target, commits, allowlist, allowed, findings
(the findings that are not allowed), reason and line (the verdict line). Exit 0 pass; 1 fail: any finding that is not allowed, gitleaks
missing, a gitleaks error, anything gitleaks writes on standard error or a report that cannot be read, a git older than GIT_MIN (2.36) or a
git log that fails (commits only), a path of a tree that cannot be read or that gitleaks dir passes over unread, an allowlist that cannot be read or is malformed, or a key entry whose blob no
longer matches it; 2 a wrong call (an unknown option, no mode or two, a range that is not A..B, a revision or directory that does not exist,
a project name that cannot be a file name). A scan that did not run is a fail, never a pass or a skip.

The scan. gitleaks runs in a private temporary directory (mode 700, removed afterwards) with --redact=100 always, a JSON report in that
directory, the rules of lib/secret-scan/gitleaks.toml only (RULES: the default rules of the gitleaks release qargi requires, GITLEAKS_VERSION,
with gitleaks' global allowlist and the per-rule allowlists that allow by path or by an open pattern removed, so no lock file, image, vendored
directory or value shape is skipped; the file says what was kept and why, and the one shape it adds: generic-api-key ignores a line that is
exactly a Go checksum line, MODULE VERSION[/go.mod] h1:HASH, in a file named go.sum, and nothing else. It is copied into that directory and given with --config, never
extended, so a .gitleaks.toml of the repository, GITLEAKS_CONFIG and the built-in default are never read; a rules file that cannot be read
fails the scan), --ignore-gitleaks-allow (an inline gitleaks:allow comment allows nothing), an empty --gitleaks-ignore-path,
and every GIT_* and GITLEAKS_* variable removed (git reads no global or system configuration); every git the scan runs, gitleaks' own
included, runs with replace refs off (GIT_NO_REPLACE_OBJECTS=1), so the commits, parents and blobs read are the ones stored. Commits (--range, --commit) are scanned in a
bare clone of the repository made with --shared in that directory, so no file of a work tree (a .gitleaksignore, a .gitleaks.toml) and no
configuration of the repository takes part, with the log options --text --no-textconv --no-ext-diff --diff-merges=remerge and the resolved commit ids only
(A..B, or --max-count=1 C). That git log is run first in the clone with --max-count=0 added (no walk): a git that rejects an option or a
commit fails the scan in its own words, since gitleaks only logs a git log that fails, on standard error, and reports nothing found with
exit 0. For the same reason anything gitleaks writes on standard error (it is run with --log-level=error, and a clean run writes nothing
there) fails the scan, in every mode. A tree (--tree DIR) is scanned in place, from DIR; gitleaks reads a .gitleaksignore at the top of the scanned
directory whatever it is told, so a tree that has one fails without a scan (and fails when one appears during the scan); gitleaks passes
over a file or directory it cannot open with a warning only, so a tree with one (a directory that cannot be listed, a regular file that cannot
be opened for reading; symbolic links are not followed, as gitleaks does not) fails without a scan, naming it. gitleaks dir also passes
over a regular file it can read, at debug level and with exit 0, when its name holds one an archive format claims (.tar, .zip, .gz, ... anywhere
in it, or the extension .lz or .mz) or a chunk it reads before the first newline starts with the bytes of an application/* type (a PDF, a zip, a
gzip, an executable, whatever the file's name, so a text file that starts as one does too): a tree with such a file fails without a scan,
naming it and why (the scan of commits passes --text to git log and reads it). A merge commit
is read as its remerge diff (git 2.36 or later, GIT_MIN; an older git, or one whose version cannot be read, fails the scan of commits): what it holds beyond the automatic merge of its two parents, a conflict resolution or a file
added while the merge was open, so content that exists only in the merge is scanned; the commits it brings in are scanned in a range that holds
them, so a pinned finding of one of them is not found again at the merge. git shows no remerge diff for an octopus merge (three parents or
more): a range or a commit that holds one fails without a scan, and so does any range or commit of a repository with a graft
file that is not empty (info/grafts: git reads grafted parents with replace refs off too, so a graft could hide an octopus). gitleaks reads the file of a conflicted path in a remerge diff as b/PATH; a
finding at a merge whose file is not in the merge's tree while the name without b/ is, is reported with that name (its fingerprint as gitleaks
gives it).
A finding is never printed with its secret: only rule, file, commit and line, and its gitleaks fingerprint in the JSON document; a report
whose secret field is not redacted fails the scan.

The allowlist is project data kept outside the repository: --allow FILE, else $QARGI_CONF/secret-scan/PROJECT.allow, where PROJECT is
--project, else the stored project of the repository ($QARGI_CONF/projects/PROJECT.json whose repo.path is the scanned repository: the same
git common directory, so a linked worktree of it counts and a clone does not; in tree mode DIR's repository). With no stored project the
allowlist is empty (fail closed: nothing is allowed), the JSON document's allowlist is null and a note on standard error says so; the name of
the directory never chooses one. A default file that does not exist is an empty allowlist; a FILE given with --allow that cannot be read is a
fail. One entry a line; blank lines and lines whose
first non-blank character is # are skipped:
  key PATH SHA256:FINGERPRINT SHA256HEX   allows a finding of a private-key rule (PRIVATE_KEY_RULES) whose file is exactly PATH (a
                                          repository path, no glob), and only when the bytes of that file, the blob at the finding's commit
                                          (the file in DIR, not through a symbolic link, in tree mode), hash to SHA256HEX and ssh-keygen -lf
                                          prints FINGERPRINT for them; checked against the scanned blob every time. Each entry is
                                          also checked without a finding (gitleaks sees only the lines a commit adds, so a key changed
                                          in place may give none): the blob at every scanned commit that changes PATH (rev-list
                                          --full-history; a deletion has none), or the file in DIR; a mismatch is listed as a finding of
                                          the rule key-entry-mismatch (line 0) and fails the scan
  finding FINGERPRINT                     allows the one finding whose gitleaks fingerprint is exactly COMMIT:FILE:RULE:LINE (a pinned
                                          historical finding; COMMIT is a full commit id, so a pin never matches in tree mode)
Nothing broader exists: no path glob, no rule disable, no inline allow. A line of another form, a PATH that is absolute, has a .. segment
or a glob character, or a second entry of the same PATH or fingerprint makes the allowlist malformed, and the scan fails.

As a library (standard library only; lib/paths.py for the default location):
  scan(repo, range=None, commit=None, tree=None, allow_path=None, project=None) -> Result
      exactly one of range ("A..B"), commit and tree; allow_path None is the default file of project, else of the
      stored project of the repository (project_of; none: an empty allowlist and a note); a missing default file is empty
  Result: .ok (True only for a pass), .status ("pass", "fail" or "usage"), .findings (the findings not allowed), .allowed (the findings
      allowed, each with .by "key" or "finding"), .reason (why a fail with no finding, or a usage error; "" otherwise), .commits (None in
      tree mode), .line() (the verdict line), .document() (the --json object), .exit_code() (0, 1 or 2)
  Finding: .rule, .file, .commit ("" in tree mode), .line, .fingerprint, .note (why a key entry did not allow it, or "")
  default_allow_path(project), parse_allowlist(text) -> Allowlist (raises AllowlistError), project_of(repo, tree=None) -> the stored project or None
  git_version() -> (major, minor) of the git on PATH, or None; GIT_MIN the oldest a scan of commits runs with (the doctor checks it too)
  Result.notes: what the command line prints on standard error (the allowlist chosen by no stored project)
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import gitleaks as GL  # noqa: E402

GITLEAKS_VERSION = GL.GITLEAKS_VERSION

PRIVATE_KEY_RULES = frozenset({"private-key"})      # the gitleaks rules a key entry may allow
KEY_MISMATCH = "key-entry-mismatch"                # the rule of a key entry whose file was scanned and does not match it
LEAKS_EXIT = 42                                    # the exit status gitleaks is told to give when it found something (0: nothing; else an error)
GIT_MIN = (2, 36)                                  # the first git with git log --diff-merges=remerge, how a merge commit is read
GIT_VERSION_RE = re.compile(r"^git version ([0-9]+)\.([0-9]+)(?:[.\s]|$)")
LOG_OPTS = "--text --no-textconv --no-ext-diff --diff-merges=remerge"   # the log options gitleaks is given before the commits
RULES = os.path.join(HERE, "secret-scan", "gitleaks.toml")   # those rules, without the global allowlist (the file says what else)
PROJECT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
SSH_FP_RE = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
PIN_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64}):.+:[A-Za-z0-9_.-]+:[0-9]+$")
GLOB_CHARS = set("*?[]{}")
TIMEOUT = 3600                                     # seconds for one gitleaks run
KIND = "qargi-secret-scan"


class AllowlistError(Exception):
    pass


class Allowlist:
    def __init__(self, keys=None, pins=None):
        self.keys = dict(keys or {})               # repository path -> (ssh fingerprint, sha256 hex)
        self.pins = set(pins or ())                # gitleaks fingerprints


class Finding:
    def __init__(self, rule, file, commit, line, fingerprint, note=""):
        self.rule, self.file, self.commit, self.line, self.fingerprint, self.note = rule, file, commit, line, fingerprint, note
        self.by = ""

    def as_dict(self):
        d = {"rule": self.rule, "file": self.file, "commit": self.commit, "line": self.line, "fingerprint": self.fingerprint}
        if self.by:
            d["by"] = self.by
        if self.note:
            d["note"] = self.note
        return d

    def words(self):
        return "%s %s %s %d" % (_printable(self.rule), _printable(self.file), self.commit or "-", self.line)


class Result:
    def __init__(self, status, mode="", target="", commits=None, findings=(), allowed=(), reason="", allowlist=""):
        self.status, self.mode, self.target, self.commits = status, mode, target, commits
        self.findings, self.allowed, self.reason, self.allowlist = list(findings), list(allowed), reason, allowlist
        self.notes = []

    @property
    def ok(self):
        return self.status == "pass"

    def exit_code(self):
        return {"pass": 0, "fail": 1}.get(self.status, 2)

    def line(self):
        if self.status == "usage":
            return "secret-scan: %s" % _printable(self.reason)
        if self.reason and not self.findings:
            return "secret-scan fail: %s" % _printable(self.reason)
        what = "tree" if self.mode == "tree" else "%d commits" % (self.commits or 0)
        if self.status == "pass":
            return "secret-scan pass %s, %d allowed" % (what, len(self.allowed))
        return "secret-scan fail %s, %d allowed, %d not allowed: %s" % (what, len(self.allowed), len(self.findings),
                                                                      "; ".join(f.words() for f in self.findings))

    def document(self):
        return {"kind": KIND, "verdict": self.status, "mode": self.mode, "target": self.target, "commits": self.commits,
                "allowlist": self.allowlist, "allowed": [f.as_dict() for f in self.allowed],
                "findings": [f.as_dict() for f in self.findings], "reason": self.reason, "line": self.line()}


def _printable(s):
    """One line, whatever a file name holds: control characters are written as escapes."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in str(s))


# ---- the allowlist

def default_allow_path(project):
    import paths
    return os.path.join(paths.conf(), "secret-scan", project + ".allow")


def _repo_path(p):
    if p.startswith("/") or "\\" in p or any(c in GLOB_CHARS for c in p):
        return False
    parts = p.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def parse_allowlist(text):
    al = Allowlist()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        word = line.split(None, 1)[0]
        if word == "key":
            f = line.split()
            if len(f) != 4:
                raise AllowlistError("line %d: a key entry is 'key PATH SHA256:FINGERPRINT SHA256HEX'" % n)
            _, path, fp, digest = f
            if not _repo_path(path):
                raise AllowlistError("line %d: %s is not an exact repository path (no leading /, no . or .. segment, no glob)" % (n, path))
            if not SSH_FP_RE.match(fp):
                raise AllowlistError("line %d: %s is not an SSH key fingerprint (SHA256: and 43 base64 characters)" % (n, fp))
            if not HEX64_RE.match(digest):
                raise AllowlistError("line %d: the sha256 of a key entry is 64 lowercase hex digits" % n)
            if path in al.keys:
                raise AllowlistError("line %d: a second key entry for %s" % (n, path))
            al.keys[path] = (fp, digest)
        elif word == "finding":
            f = line.split(None, 1)
            pin = f[1].strip() if len(f) == 2 else ""
            if not PIN_RE.match(pin):
                raise AllowlistError("line %d: a finding entry is 'finding COMMIT:FILE:RULE:LINE', the exact gitleaks fingerprint" % n)
            if pin in al.pins:
                raise AllowlistError("line %d: a second entry for the finding %s" % (n, pin))
            al.pins.add(pin)
        else:
            raise AllowlistError("line %d: an entry starts with key or finding, not %s" % (n, _printable(word)))
    return al


def load_allowlist(path, required):
    """The allowlist in path. A file that does not exist is an empty allowlist unless required (a file the caller named)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        if required:
            raise AllowlistError("the allowlist %s does not exist" % path)
        return Allowlist()
    except OSError as e:
        raise AllowlistError("the allowlist %s cannot be read: %s" % (path, e.strerror or e))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise AllowlistError("the allowlist %s is not UTF-8" % path)
    return parse_allowlist(text)


# ---- git and the tools

def _git_env():
    """The environment of every git the scan runs (gitleaks' own too): no GIT_* or GITLEAKS_* variable of the caller, and replace refs off
    (GIT_NO_REPLACE_OBJECTS), so the parents, trees and blobs read are the ones stored. gitleaks reads the private clone, which holds no
    replace ref: with them on here a replace ref could show a stored octopus merge as a merge of two parents and hide it from the refusal."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITLEAKS_"))}
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    return env


def _git(repo, *args, check=True):
    r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", repo] + list(args), capture_output=True, env=_git_env(),
                       stdin=subprocess.DEVNULL)
    if check and r.returncode != 0:
        raise _GitError(_last_line(r.stderr) or "git %s failed" % args[0])
    return r


def git_version():
    """(major, minor) of the git on PATH, read from its version command, or None when it cannot be run or its answer cannot be read."""
    try:
        r = subprocess.run(["git", "version"], capture_output=True, env=_git_env(), stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = GIT_VERSION_RE.match(r.stdout.decode("utf-8", "replace").strip()) if r.returncode == 0 else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def _last_line(data):
    lines = [ln for ln in data.decode("utf-8", "replace").splitlines() if ln.strip()]
    return lines[-1][:300] if lines else ""


class _GitError(Exception):
    pass


class _Usage(Exception):
    pass


def _resolve(repo, rev):
    r = _git(repo, *"rev-parse --verify --quiet --end-of-options".split(), rev + "^{commit}", check=False)
    sha = r.stdout.decode().strip()
    if r.returncode != 0 or not re.match(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$", sha):
        raise _Usage("%s is not a commit of %s" % (rev, repo))
    return sha


def _graft_file(repo):
    """The repository's graft file (git rev-parse --git-path info/grafts, the common git directory's: no GIT_GRAFT_FILE reaches git) when it
    is there and is not an empty regular file, else None. GIT_NO_REPLACE_OBJECTS does not turn grafts off: git reads the grafted parents in
    the repository while gitleaks reads the stored ones in the private clone, so a graft could show a stored octopus merge as a merge of two
    parents and hide it from the octopus refusal, as a replace ref could. A place that cannot be read is reported as the graft file."""
    r = _git(repo, *"rev-parse --path-format=absolute --git-path info/grafts".split(), check=False)
    path = r.stdout.decode("utf-8", "surrogateescape").strip()
    if r.returncode != 0 or not path:
        raise _GitError("where the graft file is cannot be read: %s" % (_last_line(r.stderr) or "exit status %d" % r.returncode))
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        return path
    return None if stat.S_ISREG(st.st_mode) and st.st_size == 0 else path


def _common_dir(where):
    """The real path of the git common directory of the repository around where (a linked worktree's is its main repository's), or None."""
    r = subprocess.run(["git", "-C", where] + "rev-parse --path-format=absolute --git-common-dir".split(), capture_output=True, env=_git_env(),
                       stdin=subprocess.DEVNULL)
    out = r.stdout.decode("utf-8", "surrogateescape").strip()
    return os.path.realpath(out) if r.returncode == 0 and out else None


def project_of(repo, tree=None):
    """The stored project of the repository (in tree mode, of DIR's repository): the one whose answers ($QARGI_CONF/projects/NAME.json) name, as
    repo.path, a repository with the same git common directory. None when there is none (or DIR is in no repository), or when two projects
    name it: the directory's name never chooses an allowlist."""
    import paths
    mine = _common_dir(tree or repo)
    if not mine:
        return None
    d = os.path.join(paths.conf(), "projects")
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return None
    found = []
    for n in names:
        try:
            with open(os.path.join(d, n), encoding="utf-8") as f:
                a = json.load(f)
        except (OSError, ValueError):
            continue
        rp = (a.get("repo") or {}).get("path") if isinstance(a, dict) and isinstance(a.get("repo"), dict) else None
        if isinstance(rp, str) and rp and os.path.isdir(os.path.expanduser(rp)) and _common_dir(os.path.expanduser(rp)) == mine:
            found.append(n[:-5])
    return found[0] if len(found) == 1 else None


def _ssh_fingerprint(path):
    """The SHA256 fingerprint ssh-keygen -lf prints for the key in path, or None. No terminal: a key with a passphrase is not asked for."""
    exe = shutil.which("ssh-keygen")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "-l", "-E", "sha256", "-f", path], capture_output=True, stdin=subprocess.DEVNULL, start_new_session=True,
                           timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    f = r.stdout.decode("utf-8", "replace").split()
    return f[1] if r.returncode == 0 and len(f) >= 2 else None


# ---- the scan

def scan(repo, range=None, commit=None, tree=None, allow_path=None, project=None):  # noqa: A002 (the word of the command line)
    modes = [m for m in (("range", range), ("commit", commit), ("tree", tree)) if m[1] is not None]
    if len(modes) != 1:
        return Result("usage", reason="give exactly one of --range A..B, --commit C and --tree DIR")
    mode, target = modes[0]
    try:
        return _scan(repo, mode, target, allow_path, project)
    except _Usage as e:
        return Result("usage", mode=mode, target=target, reason=str(e))
    except _GitError as e:
        return Result("fail", mode=mode, target=target, reason="git: %s" % e)


def _scan(repo, mode, target, allow_path, project):
    repo = os.path.abspath(repo or ".")
    if mode == "tree":
        tree = os.path.abspath(target)
        if not os.path.isdir(tree):
            raise _Usage("%s is not a directory" % target)
    else:
        tree = None
        if _git(repo, *"rev-parse --git-dir".split(), check=False).returncode != 0:
            raise _Usage("%s is not in a git repository" % repo)
    note = ""
    if allow_path is None and project is not None:
        if not PROJECT_RE.match(project):
            raise _Usage("%r cannot name a project's allowlist (letters, digits, . _ -; give --project or --allow)" % project)
        allow_path, required = default_allow_path(project), False
    elif allow_path is None:
        project = project_of(repo, tree)
        if project:
            allow_path, required = default_allow_path(project), False
        else:
            required = False
            note = ("no stored project has the repository of %s, so the allowlist is empty and allows nothing (give --project PROJECT or --allow "
                    "FILE)" % (tree or repo))
    else:
        required = True
    res = Result("fail", mode=mode, target=target, allowlist=allow_path)
    if note:
        res.notes.append(note)
    if mode == "range":
        m = re.match(r"^(.+?)\.\.(.+)$", target)
        if not m or m.group(1).endswith(".") or m.group(2).startswith("."):
            raise _Usage("--range takes A..B, two revisions")
        a, b = _resolve(repo, m.group(1)), _resolve(repo, m.group(2))
        log_opts = "%s..%s" % (a, b)
        revs = [log_opts]
        res.commits = int(_git(repo, *"rev-list --count".split(), log_opts).stdout.decode().strip() or 0)
    elif mode == "commit":
        c = _resolve(repo, target)
        log_opts, revs = "--max-count=1 %s" % c, [c + "^!"]
        res.commits = 1
    else:
        revs, octopus = [], []
    if mode != "tree":
        graft = _graft_file(repo)
        if graft:
            res.reason = ("%s has a graft file that is not empty (%s): a graft changes the parents git reads for a commit, so an octopus merge "
                          "or a commit of the range could be hidden from the scan; nothing was scanned (remove the graft file: git replace "
                          "--convert-graft-file turns it into replace refs, which the scan does not follow)" % (repo, graft))
            return res
    if mode != "tree":   # the octopus merges among the scanned commits: git shows no remerge diff for them
        walk = ("rev-list --min-parents=3 " + (log_opts if mode == "range" else "--no-walk " + c)).split()
        octopus = _git(repo, *walk).stdout.decode().split()
    gitleaks = shutil.which("gitleaks")
    if not gitleaks:
        res.reason = "gitleaks is not on PATH, so nothing was scanned (a scan that did not run fails)"
        return res
    why = GL.problem(gitleaks)
    if why:
        res.reason = "%s, so nothing was scanned. Replace it: qargi doctor shows the lines" % why
        return res
    if mode != "tree":
        have = git_version()
        if have is None or have < GIT_MIN:
            res.reason = ("git %s is older than %d.%d, the first that reads a merge commit as its remerge diff (git log --diff-merges=remerge); "
                          "nothing was scanned" % ("%d.%d" % have if have else "of a version that cannot be read", *GIT_MIN))
            return res
    try:
        allow = load_allowlist(allow_path, required) if allow_path else Allowlist()
    except AllowlistError as e:
        res.reason = "allowlist: %s" % e
        return res
    if tree and os.path.lexists(os.path.join(tree, ".gitleaksignore")):
        res.reason = "%s has a .gitleaksignore, which gitleaks would honour; remove it (only the allowlist allows a finding)" % tree
        return res
    if tree:
        bad = _unreadable(tree)
        if bad:
            res.reason = ("%s cannot be read (%s), and gitleaks passes over a file or directory it cannot open with no error, so the tree would "
                          "not be scanned whole; nothing was scanned" % bad)
            return res
        try:
            bad = _passed_over(tree)
        except OSError as e:
            res.reason = ("%s cannot be read (%s), and gitleaks passes over a file or directory it cannot open with no error, so the tree would "
                          "not be scanned whole; nothing was scanned" % (e.filename, e.strerror or type(e).__name__))
            return res
        if bad:
            res.reason = ("%s is a file gitleaks dir passes over unread with no error (%s), so the tree would not be scanned whole; nothing was "
                          "scanned (the scan of commits, --range or --commit, reads it as text)" % bad)
            return res
    if octopus:
        res.reason = ("%d octopus merge(s) (%s), whose own changes git shows no remerge diff of, so what only they add cannot be scanned; "
                      "nothing was scanned" % (len(octopus), ", ".join(o[:12] for o in octopus[:3]) + (" ..." if len(octopus) > 3 else "")))
        return res
    try:
        private = tempfile.mkdtemp(prefix="qargi-secret-scan.")
    except OSError as e:
        res.reason = "no private directory for the scan could be made (%s); nothing was scanned" % (e.strerror or e)
        return res
    try:
        os.chmod(private, 0o700)
        config, empty, report = os.path.join(private, "gitleaks.toml"), os.path.join(private, "ignore"), os.path.join(private, "report.json")
        os.mkdir(empty, 0o700)
        try:
            with open(RULES, "rb") as f:
                rules = f.read()
        except OSError as e:
            res.reason = "the rules of the scan, %s, cannot be read: %s" % (RULES, e.strerror or e)
            return res
        with open(os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(rules)
        common = ["--no-banner=true", "--redact=100", "--report-format=json", "--report-path=" + report, "--exit-code=%d" % LEAKS_EXIT,
                  "--config=" + config, "--gitleaks-ignore-path=" + empty, "--ignore-gitleaks-allow=true", "--log-level=error"]
        if tree:
            argv, cwd = [gitleaks, "dir", "."] + common, tree
        else:
            source = os.path.join(private, "source.git")
            try:
                common_dir = _git(repo, *"rev-parse --path-format=absolute --git-common-dir".split()).stdout.decode().strip()
                r = subprocess.run(["git"] + "clone --quiet --bare --shared --no-tags --".split() + [common_dir, source],
                                   capture_output=True, env=_git_env(), stdin=subprocess.DEVNULL)
                if r.returncode != 0:
                    raise _GitError(_last_line(r.stderr) or "git clone failed")
            except _GitError as e:
                res.reason = "the private clone for the scan could not be made: %s" % e
                return res
            # the git log gitleaks reads its commits from, asked first with the same options and commits (--max-count=0 last: no walk), so a git
            # that rejects an option or a commit fails here in its own words: gitleaks only logs such a failure, and reports nothing found
            r = _git(source, "log", *LOG_OPTS.split(), *log_opts.split(), "--max-count=0", check=False)
            if r.returncode != 0 or r.stderr.strip():
                res.reason = ("git log, which gives gitleaks the commits to read, %s%s; nothing was scanned"
                              % ("fails" if r.returncode else "writes to standard error", (": " + _last_line(r.stderr)) if r.stderr.strip() else ""))
                return res
            argv, cwd = [gitleaks, "git", source] + common + ["--log-opts=%s %s" % (LOG_OPTS, log_opts)], private
        env = _git_env()
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", NO_COLOR="1")
        try:
            r = subprocess.run(argv, cwd=cwd, capture_output=True, env=env, stdin=subprocess.DEVNULL, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            res.reason = "gitleaks did not end within %d seconds" % TIMEOUT
            return res
        except OSError as e:
            res.reason = "gitleaks could not be run: %s" % (e.strerror or e)
            return res
        if r.returncode not in (0, LEAKS_EXIT):
            last = _last_line(r.stderr)
            res.reason = "gitleaks exited %d%s" % (r.returncode, (": " + last) if last else "")
            return res
        if r.stderr.strip():   # at --log-level=error a clean run writes nothing there; a git log that fails is logged there, with exit 0 and no finding
            res.reason = "gitleaks wrote to standard error, so what it read cannot be trusted: %s; nothing was scanned" % _last_line(r.stderr)
            return res
        if tree and os.path.lexists(os.path.join(tree, ".gitleaksignore")):
            res.reason = "%s has a .gitleaksignore, which gitleaks would honour; remove it (only the allowlist allows a finding)" % tree
            return res
        try:
            with open(report) as f:
                raw = json.load(f)
            found = [_finding(x) for x in raw]
        except (OSError, ValueError, KeyError, TypeError) as e:
            res.reason = "the gitleaks report cannot be read: %s" % (getattr(e, "strerror", None) or type(e).__name__)
            return res
        if (r.returncode == 0) != (not found):
            res.reason = "gitleaks exited %d with %d findings in its report" % (r.returncode, len(found))
            return res
        if any(x.get("Secret") != "REDACTED" for x in raw):
            res.reason = "the gitleaks report holds a secret that is not redacted"
            return res
        merges = {}
        for fd in found:
            _merge_path(fd, repo, merges)
            by = _allowed_by(fd, allow, repo, tree, private)
            if by:
                fd.by = by
                res.allowed.append(fd)
            else:
                res.findings.append(fd)
        seen = {(fd.file, fd.commit) for fd in res.findings if fd.note}
        res.findings += [fd for fd in _key_entries(allow, repo, tree, revs, private) if (fd.file, fd.commit) not in seen]
    finally:
        shutil.rmtree(private, ignore_errors=True)
    res.status = "fail" if res.findings else "pass"
    return res


def _unreadable(tree):
    """(path, why) of the first entry under tree that gitleaks dir could not read, or None: a directory that cannot be listed, an entry
    whose kind cannot be read, or a regular file that cannot be opened for reading. gitleaks skips such an entry with a warning only, which
    --log-level=error hides, and exits 0. Symbolic links are not followed and other kinds (fifo, socket, device) are not opened, as gitleaks
    reads neither; .git is walked, as gitleaks walks it."""
    todo = [tree]
    while todo:
        d = todo.pop()
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as e:
            return d, e.strerror or type(e).__name__
        for e in entries:
            try:
                st = os.lstat(e.path)
            except OSError as err:
                return e.path, err.strerror or type(err).__name__
            if stat.S_ISDIR(st.st_mode):
                todo.append(e.path)
            elif stat.S_ISREG(st.st_mode):
                try:
                    os.close(os.open(e.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK))
                except OSError as err:
                    return e.path, err.strerror or type(err).__name__
    return None


# What gitleaks dir (8.30.1, GITLEAKS_VERSION) passes over unread in a regular file it can open, at debug or trace level only and with exit 0.
# sources/file.go asks archives.Identify (mholt/archives 0.1.2) with the file's name and no content: a name an archive or compression format
# claims is an archive, which --max-archive-depth 0 skips. Otherwise each chunk it reads is given to filetype.Match (h2non/filetype 1.1.3)
# while no newline has been read, and a chunk whose type is application/* ends the file there.
ARCHIVE_NAME_PARTS = (".br", ".bz2", ".gz", ".lz4", ".rar", ".s2", ".sz", ".tar", ".xz", ".zip", ".zst", ".zz", ".7z")   # in the base name
ARCHIVE_NAME_EXTS = (".lz", ".mz")                 # as its extension, from its last dot
CHUNK, PEEK, BUFIO = 100000, 25000, 4096           # gitleaks' read size and its read ahead to a blank line, and the bufio buffer behind them
OLE = b"\xd0\xcf\x11\xe0"
MACHO = (b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce", b"\xbe\xba\xfe\xca", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def _zstd(b):
    """filetype's zstd: the frame magic, after any number of skippable frames."""
    i = 0
    while True:
        if b[i:i + 4] == b"\x28\xb5\x2f\xfd":
            return True
        if len(b) - i < 8 or int.from_bytes(b[i:i + 4], "little") & 0xFFFFFFF0 != 0x184D2A50:
            return False
        n = int.from_bytes(b[i + 4:i + 8], "little")
        if len(b) - i < 8 + n:
            return False
        i += 8 + n


# Every type of filetype 1.1.3 whose MIME type is application/*: its application, font, document and archive matchers. A document type of
# the Office XML family (docx, xlsx, pptx, OOXML) and epub start as a zip does, and deb as ar, so zip and ar stand for them. The image, audio
# and video types are left out: filetype tries them before the font, document and archive types, so a chunk that is both is read by gitleaks,
# and is named here (fails closed).
BINARY_TYPES = (
    ("application/wasm", lambda b: b[:8] == b"\x00asm\x01\x00\x00\x00"),
    ("application/vnd.android.dex", lambda b: len(b) > 36 and b[:4] == b"dex\n" and b[36] == 0x70),
    ("application/vnd.android.dey", lambda b: len(b) > 100 and b[:4] == b"dey\n" and b[40:44] == b"dex\n" and b[76] == 0x70),
    ("application/font-woff", lambda b: b[:8] in (b"wOFF\x00\x01\x00\x00", b"wOF2\x00\x01\x00\x00")),
    ("application/font-sfnt", lambda b: b[:5] in (b"\x00\x01\x00\x00\x00", b"OTTO\x00")),
    ("application/msword", lambda b: b[:4] == OLE and (len(b) <= 513 or b[512:514] in (b"\xec\xa5", b"\x09\x08", b"\xa0\x46"))),
    ("application/zip", lambda b: len(b) > 3 and b[:2] == b"PK" and b[2] in (3, 5, 7) and b[3] in (4, 6, 8)),
    ("application/x-tar", lambda b: b[257:262] == b"ustar"),
    ("application/vnd.rar", lambda b: len(b) > 6 and b[:6] == b"Rar!\x1a\x07" and b[6] in (0, 1)),
    ("application/gzip", lambda b: b[:3] == b"\x1f\x8b\x08"),
    ("application/x-bzip2", lambda b: b[:3] == b"BZh"),
    ("application/x-7z-compressed", lambda b: b[:6] == b"7z\xbc\xaf\x27\x1c"),
    ("application/x-xz", lambda b: b[:6] == b"\xfd7zXZ\x00"),
    ("application/zstd", _zstd),
    ("application/pdf", lambda b: b[:4] == b"%PDF"),
    ("application/vnd.microsoft.portable-executable", lambda b: b[:2] == b"MZ"),
    ("application/x-shockwave-flash", lambda b: b[:3] in (b"CWS", b"FWS")),
    ("application/rtf", lambda b: b[:5] == b"{\\rtf"),
    ("application/octet-stream (eot)", lambda b: b[34:36] == b"LP" and b[8:11] in (b"\x02\x00\x01", b"\x01\x00\x00", b"\x02\x00\x02")),
    ("application/postscript", lambda b: b[:2] == b"%!"),
    ("application/vnd.sqlite3", lambda b: b[:4] == b"SQLi"),
    ("application/x-nintendo-nes-rom", lambda b: b[:4] == b"NES\x1a"),
    ("application/x-google-chrome-extension", lambda b: b[:4] == b"Cr24"),
    ("application/vnd.ms-cab-compressed", lambda b: b[:4] in (b"MSCF", b"ISc(")),
    ("application/x-unix-archive", lambda b: b[:7] == b"!<arch>"),
    ("application/x-compress", lambda b: b[:2] in (b"\x1f\xa0", b"\x1f\x9d")),
    ("application/x-lzip", lambda b: b[:4] == b"LZIP"),
    ("application/x-rpm", lambda b: len(b) > 96 and b[:4] == b"\xed\xab\xee\xdb"),
    ("application/x-executable", lambda b: len(b) > 52 and b[:4] == b"\x7fELF"),
    ("application/dicom", lambda b: b[128:132] == b"DICM"),
    ("application/x-iso9660-image", lambda b: b[32769:32774] == b"CD001"),
    ("application/x-mach-binary", lambda b: b[:4] in MACHO),
)


def _binary_type(chunk):
    return next((name for name, match in BINARY_TYPES if match(chunk)), None)


def _go_lower(name):
    """Go's strings.ToLower, one rune for one: Python lowers U+0130 to i and a combining dot, Go to i alone."""
    return "".join("i" if c == "İ" else c.lower() for c in name)


def _passed_over_by_name(name):
    low = _go_lower(name)
    part = next((p for p in ARCHIVE_NAME_PARTS if p in low), None)
    if part:
        return "its name holds %s" % part
    dot = low.rfind(".")
    if dot >= 0 and low[dot:] in ARCHIVE_NAME_EXTS:
        return "its name ends in %s" % low[dot:]
    return None


def _passed_over_by_content(fd, size):
    """The chunks gitleaks dir reads from a file, as long as no newline has been read: a read of CHUNK bytes (direct from the file when its
    bufio buffer is empty, else what that buffer holds), then a read ahead of up to PEEK bytes, a byte at a time, to two newlines in a row
    (through the buffer, filled BUFIO bytes at a time). The type of each chunk is asked before it is read; one that is application/* ends
    the file. A newline read ends the asking: gitleaks asks only while it has counted no line."""
    pos = fetched = 0
    while pos < size:
        buffered = fetched - pos
        n = min(buffered, CHUNK) if buffered else min(CHUNK, size - pos)
        fetched += 0 if buffered else n
        chunk = os.pread(fd, n, pos)
        kind = _binary_type(chunk)
        if kind:
            return ("its bytes at %d, where gitleaks reads a chunk before any newline, are those of %s" % (pos, kind) if pos
                    else "its first bytes are those of %s" % kind)
        end = min(size, pos + n + PEEK)
        if b"\n" in chunk or b"\n" in os.pread(fd, end - pos - n, pos + n):
            return None
        while fetched < end:
            fetched += min(BUFIO, size - fetched)
        pos = end
    return None


def _passed_over(tree):
    """(path, why) of the first regular file under tree that gitleaks dir passes over unread although it can open it, or None: a file whose
    name an archive format claims (ARCHIVE_NAME_PARTS, ARCHIVE_NAME_EXTS), or one a chunk of which filetype reads as application/* before
    the first newline (BINARY_TYPES, _passed_over_by_content), whatever its name: a PDF, a zip, a gzip, an executable, and a text file that
    starts as one does. An empty file holds nothing to scan. Walked as _unreadable walks it, which has found every entry readable."""
    todo = [tree]
    while todo:
        d = todo.pop()
        with os.scandir(d) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            st = os.lstat(e.path)
            if stat.S_ISDIR(st.st_mode):
                todo.append(e.path)
            elif stat.S_ISREG(st.st_mode) and st.st_size:
                why = _passed_over_by_name(e.name)
                if not why:
                    fd = os.open(e.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    try:
                        why = _passed_over_by_content(fd, os.fstat(fd).st_size)
                    finally:
                        os.close(fd)
                if why:
                    return e.path, why
    return None


def _finding(x):
    rule, file, line, fp = x["RuleID"], x["File"], x["StartLine"], x["Fingerprint"]
    commit = x.get("Commit") or ""
    if not all(isinstance(v, str) for v in (rule, file, fp, commit)) or not isinstance(line, int):
        raise TypeError("a field of a finding")
    if file.startswith("./"):
        file = file[2:]
    return Finding(rule, file, commit, line, fp)


def _merge_path(fd, repo, merges):
    """The path of a finding at a merge commit, which gitleaks reads from the remerge diff of a conflicted path as b/PATH: when FILE is not in the
    merge's tree and FILE without its b/ is, the finding gets that name. merges caches whether each commit is a merge."""
    if not fd.commit or not fd.file.startswith("b/"):
        return
    if fd.commit not in merges:
        r = _git(repo, *"rev-list --parents --max-count=1".split(), fd.commit, check=False)
        merges[fd.commit] = r.returncode == 0 and len(r.stdout.split()) > 2
    if not merges[fd.commit]:
        return
    has = lambda p: _git(repo, "cat-file", "-e", "%s:%s" % (fd.commit, p), check=False).returncode == 0
    if not has(fd.file) and has(fd.file[2:]):
        fd.file = fd.file[2:]


def _allowed_by(fd, allow, repo, tree, private):
    if fd.fingerprint in allow.pins and fd.commit:
        return "finding"
    if fd.rule not in PRIVATE_KEY_RULES or fd.file not in allow.keys:
        return ""
    data = _blob(fd, repo, tree)
    fd.note = _key_mismatch(fd.file, data, allow.keys[fd.file], private)
    return "" if fd.note else "key"


def _key_mismatch(path, data, entry, private):
    """Why the bytes of a file do not match its key entry (sha256, then the fingerprint ssh-keygen -lf prints), or "" when they do."""
    want_fp, want_sha = entry
    if data is None:
        return "the key entry for %s: the file could not be read" % path
    if hashlib.sha256(data).hexdigest() != want_sha:
        return "the key entry for %s: the sha256 of the file does not match" % path
    tmp = os.path.join(private, "key")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb") as f:
        f.write(data)
    try:
        got = _ssh_fingerprint(tmp)
    finally:
        os.unlink(tmp)
    if got != want_fp:
        return "the key entry for %s: %s" % (path, "ssh-keygen -lf gives another fingerprint" if got else "ssh-keygen -lf gives no fingerprint")
    return ""


def _key_entries(allow, repo, tree, revs, private):
    """Every key entry against what was scanned, finding or not (gitleaks sees only the lines a commit adds, so a key changed in place may give
    none): the file in the tree, or its blob at each scanned commit that changes the path (a commit that deletes it has none). Each mismatch is
    a Finding of the rule KEY_MISMATCH."""
    out = []
    for path, entry in sorted(allow.keys.items()):
        if tree:
            full = os.path.join(tree, path)
            if os.path.lexists(full):
                note = _key_mismatch(path, _blob(Finding("", path, "", 0, ""), repo, tree), entry, private)
                if note:
                    out.append(Finding(KEY_MISMATCH, path, "", 0, "", note))
            continue
        r = _git(repo, *"rev-list --full-history".split(), *revs, "--", ":(literal)" + path)
        for commit in r.stdout.decode().split():
            if _git(repo, "cat-file", "-e", "%s:%s" % (commit, path), check=False).returncode != 0:
                continue
            note = _key_mismatch(path, _blob(Finding("", path, commit, 0, ""), repo, None), entry, private)
            if note:
                out.append(Finding(KEY_MISMATCH, path, commit, 0, "", note))
    return out


def _blob(fd, repo, tree):
    """The bytes of the finding's file: the blob at its commit, or the file in the tree (not through a symbolic link)."""
    if tree:
        try:
            fdesc = os.open(os.path.join(tree, fd.file), os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return None
        with os.fdopen(fdesc, "rb") as f:
            return f.read()
    if not fd.commit:
        return None
    r = _git(repo, "cat-file", "blob", "%s:%s" % (fd.commit, fd.file), check=False)
    return r.stdout if r.returncode == 0 else None


# ---- the command line

USAGE = "usage: qargi secret-scan [--project P] (--range A..B | --commit C | --tree DIR) [--allow FILE] [--json]"
VALUED = ("--project", "--range", "--commit", "--tree", "--allow")


def parse(argv):
    opts, as_json, i = {}, False, 0
    while i < len(argv):
        a = argv[i]
        if a == "--json":
            as_json = True
        else:
            name, eq, value = a.partition("=")
            if name not in VALUED:
                raise _Usage("unknown argument %s" % _printable(a))
            if not eq:
                i += 1
                if i >= len(argv):
                    raise _Usage("%s needs a value" % name)
                value = argv[i]
            if name in opts:
                raise _Usage("%s is given twice" % name)
            if not value:
                raise _Usage("%s needs a value" % name)
            opts[name] = value
        i += 1
    return opts, as_json


def main(argv):
    try:
        opts, as_json = parse(argv)
    except _Usage as e:
        print("secret-scan: %s\n%s" % (e, USAGE), file=sys.stderr)
        return 2
    res = scan(os.getcwd(), range=opts.get("--range"), commit=opts.get("--commit"), tree=opts.get("--tree"),
               allow_path=opts.get("--allow"), project=opts.get("--project"))
    if res.status == "usage":
        print("%s\n%s" % (res.line(), USAGE), file=sys.stderr)
        return 2
    for n in res.notes:
        print("secret-scan: note: %s" % _printable(n), file=sys.stderr)
    if as_json:
        print(json.dumps(res.document(), indent=2, sort_keys=True))
    else:
        for fd in res.findings:
            if fd.note:
                print("note: %s" % _printable(fd.note))
        print(res.line())
    return res.exit_code()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
