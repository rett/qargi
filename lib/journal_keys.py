#!/usr/bin/env python3
"""Which lines of the lead's ref journal ($STATE/ref-journal.jsonl) belong to a repository: the one decision every reader of the journal makes about the
repo field of a line (lib/local.sh, lib/gitflow.sh and lib/ref.sh through journal_old_keys and JOURNAL_REPO_JQ in lib/lib.sh, lib/merged.py by import).

  journal_keys.py old DIR     standard output: a JSON array of the keys of the older form (below) that belong to the repository DIR is a work tree of (or the bare
                              repository DIR is), each a string jq gives back byte for byte; [] when there is none. Exit 1, nothing printed, when the common Git
                              directory of DIR cannot be resolved.

A line belongs to the repository when its repo is
  - the common Git directory, absolute and with symlinks resolved (git_common: what every writer writes), or
  - a key of the older form: the resolved path of a work tree of this repository. Writers wrote that before the journal was keyed by the common directory: the
    resolved path of the project's checkout (repo.path of its answers), the main work tree or a linked one. Such a path is read only while it can be proven a
    work tree of this repository now: git worktree list names it, or it is the top of the work tree DIR is in (git lists a main work tree whose Git
    directory lies elsewhere, a submodule for one, by that directory), and it has a .git of its own that leads to this common Git directory, whatever
    repository the caller's environment names (GIT_DIR, as in a git alias or a hook). A path that is
    gone, that git no longer lists, that is a plain directory now, or that is a work tree of another repository today (another clone, a repository nested
    inside the work tree, a path that merely starts with the same text) is not read: its lines explain nothing. A line of the older form that a repository wrote at a path where this repository's work tree
    is now cannot be told from this repository's own.
Reading the older form is an exception the owner decided to the rule that qargi keeps no code for earlier forms: without it every run prepared before the
change is refused by a plain local clean. Nothing is rewritten: the writers write the common directory only, and the journal file stays as it is.
Read-only; python3 -I, standard library only."""
import json, os, subprocess, sys

ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
# The proof of a path (is_top) asks what stands at that path, so nothing the caller's environment says about a repository goes into it: with GIT_DIR or
# GIT_COMMON_DIR git answers for that repository wherever it is asked, and git itself exports GIT_DIR to an alias (!command) and a hook that run in a linked
# work tree. The others of the list do not change the two answers today or only make git find no repository; none has a place in a question about a path.
# The variables of git's configuration stay (safe.directory may come that way): for the two questions of is_top git reads core.worktree and core.bare from the
# repository's own file only. git worktree list runs in the caller's environment (ENV): with core.bare=true from there, asked from a linked work tree, it leaves
# out the main one, and that one's older lines go unread.
REPO_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_CEILING_DIRECTORIES")
PATH_ENV = {k: v for k, v in ENV.items() if k not in REPO_ENV}


def git_common(repo, env=ENV):
    """The ref journal's repo key of the repository REPO belongs to (as git_common in lib/lib.sh, so with the caller's environment unless ENV is given), or None."""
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
    """The paths git worktree list names for the repository of REPO (the bare repository's own entry left out); [] when git cannot say."""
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
    """The top of the work tree REPO is in, as a list of one path; [] in a bare repository."""
    try:
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--show-toplevel"],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=ENV)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    top = os.fsdecode(r.stdout).removesuffix("\n")
    return [top] if r.returncode == 0 and os.path.isabs(top) else []


def is_top(path, common):
    """True when PATH is itself the top of a work tree of the repository of COMMON: it has a .git, and git finds the repository there, not in a directory above
    and not in the caller's environment (PATH_ENV)."""
    if not os.path.lexists(os.path.join(path, ".git")):
        return False
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--show-prefix"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=PATH_ENV)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout == b"\n" and git_common(path, PATH_ENV) == common


def old_keys(repo, common=None):
    """The keys of the older form that belong to REPO's repository (see the module text), in the order git lists them; None when its common directory cannot be resolved."""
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
    """The repo values of the journal's lines that belong to REPO's repository: the common directory first, then the keys of the older form; None when the common directory cannot be resolved."""
    common = git_common(repo)
    if not common:
        return None
    return [common] + old_keys(repo, common)


def exact(text):
    """True when jq gives TEXT back byte for byte (a path whose bytes are not UTF-8 is read by jq as U+FFFD, so no line of the journal holds it)."""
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
