#!/usr/bin/env python3
"""Which lines of the lead's ref journal ($STATE/ref-journal.jsonl) belong to a repository: the one decision for every reader.

  journal_keys.py old DIR     a JSON array of the older keys that belong to DIR's repository; exit 1 when its common Git directory cannot be resolved
A line's repo is the common Git directory, or the older form: a work tree path, read only while it is proven a work tree of this repository now.
The older form stays readable by the owner's decision: a plain local clean would refuse runs prepared under it."""
import json, os, subprocess, sys

ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
# what stands at a path must not depend on the caller's environment: git exports GIT_DIR to an alias and a hook in a linked work tree, and then answers for that
# repository wherever it is asked. The variables of git's configuration stay (safe.directory may come that way)
REPO_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_CEILING_DIRECTORIES")
PATH_ENV = {k: v for k, v in ENV.items() if k not in REPO_ENV}


def git_common(repo, env=ENV):
    """As git_common in lib/lib.sh, so with the caller's environment; None when it cannot be resolved."""
    if not repo:
        return None
    try:
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=env)
        if r.returncode or not os.path.isabs(r.stdout):
            return None
        return os.path.realpath(os.fsdecode(r.stdout).removesuffix("\n"), strict=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def worktrees(repo):
    """[] when git cannot say; a bare repository's own entry is left out."""
    try:
        r = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain", "-z"],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=ENV)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    if r.returncode:
        return []
    out = []
    for rec in r.stdout.split(b"\0\0"):
        fields = rec.split(b"\0")
        if fields and fields[0].startswith(b"worktree ") and b"bare" not in fields[1:]:
            out.append(os.fsdecode(fields[0][len(b"worktree "):]))
    return out


def toplevel(repo):
    """[] in a bare repository."""
    try:
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--show-toplevel"],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=ENV)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    top = os.fsdecode(r.stdout).removesuffix("\n")
    return [top] if r.returncode == 0 and os.path.isabs(top) else []


def is_top(path, common):
    """PATH itself, not a directory above it, and not the repository the caller's environment names."""
    if not os.path.lexists(os.path.join(path, ".git")):
        return False
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--show-prefix"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=PATH_ENV)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout == b"\n" and git_common(path, PATH_ENV) == common


def old_keys(repo, common=None):
    """None when the common directory cannot be resolved."""
    common = common or git_common(repo)
    if not common:
        return None
    out = []
    for p in worktrees(repo) + toplevel(repo):
        try:
            rp = os.path.realpath(p, strict=True)
        except (OSError, ValueError):
            continue   # gone: nothing proves what it was
        if rp != common and rp not in out and is_top(rp, common):
            out.append(rp)
    return out


def keys(repo):
    """The common directory first; None when it cannot be resolved."""
    common = git_common(repo)
    if not common:
        return None
    return [common] + old_keys(repo, common)


def exact(text):
    """jq reads a path that is not UTF-8 as U+FFFD, so no line of the journal can hold it."""
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def main(argv):
    if len(argv) != 3 or argv[1] != "old":
        print("usage: journal_keys.py old DIR", file=sys.stderr)
        return 2
    ks = old_keys(argv[2])
    if ks is None:
        return 1
    print(json.dumps([k for k in ks if exact(k)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
