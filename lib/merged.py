#!/usr/bin/env python3
"""Is the work of a run merged? The one test local list, local clean and lead compact-check / feature finish share.

  merged.py REPO TIP --state DIR [--branch NAME] [--answers JSON]     exit 0 merged, 1 not merged, 2 no tip that is a full hex object name
  merged.py --batch --state DIR     standard input: four NUL-ended words for each run (repo, tip, branch, answers JSON; the last two may be empty); standard output: the exit
                                    status of each on a line. The same answers for many runs in one process (qargi local list asks once for all of its rows)

  merged.py --batch-runs --state DIR   NUL-ended pairs of registry JSON and compatibility marker path. Private tips have no branch override.

For marker-only legacy runs, TIP is the commit a run's applied file records (qargi review apply: the second word), which a member can write; NAME is the first word of that file, the
branch review apply made. When the lead's ref journal ($STATE/ref-journal.jsonl) has a review:apply line for that branch in this repository (a line
whose repo is its common Git directory, or a key of the older form of the same repository: lib/journal_keys.py decides), its tip is
the one tested and the file's is ignored (the journal is the lead's, the file the member's). The tip counts as merged when it (or the commit the lead
rewrote it to) is on a local branch other than agent/*, other than a worktree-bridge-* branch and other than a ref the run's answers declare the runtime's
own (JSON, the copy of the answers in the lead's registry: runs.owned_refs, matched as lib/owned_refs.py matches): a member can create such a branch at
the tip, and a branch the lead did not make settles nothing. A rewrite is the lead's own, journaled by
`qargi ref record --rewrite` (verb ref:rewrite, the same tree) in $STATE/ref-journal.jsonl: the journal is followed from TIP, line by line, to
the last rewrite of each commit, and the run is merged when any commit on that path is. A word that is not a full hex name never reaches git,
so an option-like text cannot become an option of for-each-ref; the value is given in the --contains=VALUE form and the ref patterns after --.
Read-only; python3 -I, standard library only. lib/local.sh (merged_tip) runs it, and lib/lead_usage.py imports it."""
import importlib.util, json, os, re, subprocess, sys

HEX = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
MAX_STEPS = 50


def valid_tip(tip):
    return isinstance(tip, str) and HEX.fullmatch(tip) is not None


_warned = False


def journal_records(state):
    """The lines of the lead's ref journal that are JSON, parsed, in order. A line that is not (a write that was cut off, an edit by hand)
    is skipped and the others are read; one warning on stderr, once in a process, says how many. An unreadable journal yields nothing."""
    global _warned
    bad = 0
    try:
        with open(os.path.join(state, "ref-journal.jsonl"), errors="replace") as f:
            for ln in f:
                if not ln.strip():
                    continue
                try:
                    r = json.loads(ln)
                except (ValueError, RecursionError):
                    bad += 1
                    continue
                yield r
    except OSError:
        pass
    if bad and not _warned:
        _warned = True
        print("qargi: warning: %d line%s of the ref journal %s %s not JSON (a write that was cut off, or an edit by hand) and %s skipped: "
              "a change that line explained is not found, and qargi local verify may refuse a run for it"
              % (bad, "" if bad == 1 else "s", os.path.join(state, "ref-journal.jsonl"), "is" if bad == 1 else "are", "is" if bad == 1 else "are"),
              file=sys.stderr)


def keys_module():
    spec = importlib.util.spec_from_file_location("journal_keys", os.path.join(os.path.dirname(os.path.abspath(__file__)), "journal_keys.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


JK = keys_module()


def git_common(repo):
    """The ref journal's repo key, as git_common in lib/lib.sh resolves it for all worktrees (lib/journal_keys.py)."""
    return JK.git_common(repo)


def journal_keys(repo):
    """The repo values of the journal lines that belong to REPO's repository: its common directory and the keys of the older form (lib/journal_keys.py decides), or None."""
    return JK.keys(repo)


def rewrites(state, keys, recs=None):
    """{old: new} of the rewrites the lead recorded for this repository (the last line wins): KEYS, the repo values of its lines (journal_keys).
    RECS: the records of the journal, when the caller read it already."""
    out = {}
    for r in (journal_records(state) if recs is None else recs):
        if (isinstance(r, dict) and r.get("verb") == "ref:rewrite" and r.get("repo") in keys
                and valid_tip(r.get("old")) and valid_tip(r.get("new"))):
            out[r["old"]] = r["new"]
    return out


def owned_module():
    spec = importlib.util.spec_from_file_location("owned_refs", os.path.join(os.path.dirname(os.path.abspath(__file__)), "owned_refs.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def excluder(answers):
    """A function ref name -> True for the refs that settle nothing: agent/*, bridge branches, and the refs the answers declare owned."""
    pats, ll = [], []
    if isinstance(answers, dict):
        try:
            pats, ll = owned_module().from_answers(answers)
        except Exception:                                  # noqa: BLE001  (an unreadable pattern list excludes nothing more)
            pats, ll = [], []
    om = owned_module() if pats else None

    def skip(ref):
        if ref.startswith(("refs/heads/agent/", "refs/heads/worktree-bridge-")):
            return True
        return bool(om) and om.match(pats, ref, ll) is not None
    return skip


def journal_tip(state, keys, branch, recs=None):
    """The tip the lead's ref journal records for the last review:apply of BRANCH in this repository (KEYS, the repo values of its lines: journal_keys), or ''.
    RECS: the records of the journal, when the caller read it already."""
    best = ""
    if not branch:
        return best
    for r in (journal_records(state) if recs is None else recs):
        if (isinstance(r, dict) and r.get("verb") == "review:apply" and r.get("repo") in keys and r.get("ref") == "refs/heads/" + branch
                and "remote" not in r and valid_tip(r.get("new"))):
            best = r["new"]
    return best


def on_branch(repo, tip, skip=None):
    """True when the commit is on a local branch that settles it: not agent/*, not a worktree-bridge-* branch, not an owned ref (skip decides)."""
    skip = skip or excluder(None)
    try:
        r = subprocess.run(["git", "-C", repo, "for-each-ref", "--contains=" + tip, "--format=%(refname)", "--", "refs/heads"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and any(x and not skip(x) for x in r.stdout.split())


def merged_tip(repo, tip, state, branch=None, answers=None, recs=None, skip=None, repo_keys=None):
    """0 merged, 1 not merged, 2 there is no tip that is a full hex object name. The journaled tip of BRANCH's review:apply, when there is one, replaces TIP.
    merged_batch shares the journal records, the excluder for each set of answers and the repository keys across calls."""
    if repo_keys is None:
        repo_keys = {}
    if state and repo not in repo_keys:
        repo_keys[repo] = journal_keys(repo)
    keys = repo_keys.get(repo)
    if state and not keys:  # Without the key we cannot tell whether the lead's tip overrides the member's.
        return 1 if valid_tip(tip) else 2
    jt = journal_tip(state, keys, branch, recs) if state else ""
    tip = jt or tip
    if not valid_tip(tip):
        return 2
    rw, n = rewrites(state, keys, recs) if state else {}, 0
    skip = skip or excluder(answers)
    while True:
        if on_branch(repo, tip, skip):
            return 0
        if tip not in rw or n >= MAX_STEPS:
            return 1
        tip, n = rw[tip], n + 1


def merged_batch(state, items):
    """The exit statuses of merged_tip for many runs at once, in the order of ITEMS (each a dict with repo, tip, branch and answers; branch and answers may be null): the journal
    is read once, the excluder built once per set of answers and the journal key resolved once per repository, even when Git cannot answer."""
    recs = list(journal_records(state)) if state else []
    skips, repo_keys, out = {}, {}, []
    for it in items:
        ans = it.get("answers")
        key = json.dumps(ans, sort_keys=True) if ans is not None else ""
        if key not in skips:
            skips[key] = excluder(ans)
        out.append(merged_tip(it["repo"], it["tip"], state, it.get("branch"), ans, recs, skips[key], repo_keys))
    return out


def merged(repo, tip, state, branch=None, answers=None):
    """True when merged_tip says so."""
    return bool(repo) and merged_tip(repo, tip, state, branch, answers) == 0


def main_batch(state):
    """merged.py --batch --state DIR: standard input holds four NUL-ended words for each run (repo, tip, branch, answers; the last two may be empty), standard output the exit
    status of merged_tip for each, one to a line, in the same order. A word is whatever the caller read from a file a member can write, so no character but NUL is special."""
    words = sys.stdin.buffer.read().split(b"\0")
    if words and words[-1] == b"":
        words.pop()
    items = []
    for i in range(0, len(words) - len(words) % 4, 4):
        repo, tip, branch, ans = (w.decode("utf-8", "surrogateescape") for w in words[i:i + 4])
        try:
            answers = json.loads(ans) if ans else None
        except (ValueError, RecursionError):
            answers = None
        items.append({"repo": repo, "tip": tip, "branch": branch or None, "answers": answers})
    for rc in merged_batch(state, items):
        print(rc)
    return 0


def list_batch(state):
    """Use private authority even without RUN. Only a legacy marker can ask for a branch lookup."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import attempts as A
    words = sys.stdin.buffer.read().split(b"\0")
    items, indices, statuses = [], [], []
    for raw, path in zip(words[::2], words[1::2]):
        marker = path and os.path.isfile(path)
        statuses.append("unknown" if not marker else "2")
        try:
            row = json.loads(raw)
            _, applied = A.observe_apply(state, row, listing=True)
            branch = None
            if applied:
                statuses[-1] = "2"
                if applied["status"] != "done":
                    continue
                tip = applied["tip"]
            elif not marker:
                statuses[-1] = "none"
                continue
            elif "lifecycle" in row:
                continue
            else:
                with open(path, errors="replace") as f:
                    fields = f.readline(4097).split()
                branch = fields[0] if fields else None
                tip = fields[1] if len(fields) > 1 else ""
            repo = row.get("repo")
            if isinstance(repo, str) and repo and "\0" not in repo:
                indices.append(len(statuses) - 1)
                items.append(dict(repo=repo, tip=tip, branch=branch, answers=row.get("answers")))
        except (A.Refuse, OSError, ValueError, RecursionError):
            continue
    for i, result in zip(indices, merged_batch(state, items)):
        statuses[i] = str(result)
    for status in statuses:
        print(status)
    return 0


def main(argv):
    usage = "usage: merged.py REPO TIP --state DIR [--branch NAME] [--answers JSON]\n       merged.py --batch --state DIR   (NUL-ended words on standard input)"
    if len(argv) == 3 and argv[0] == '--batch-runs' and argv[1] == "--state":
        return list_batch(argv[2])
    if len(argv) == 3 and argv[0] == "--batch" and argv[1] == "--state":
        return main_batch(argv[2])
    if len(argv) < 4 or argv[2] != "--state":
        print(usage, file=sys.stderr)
        return 64
    branch, answers, rest = None, None, argv[4:]
    while rest:
        if len(rest) < 2 or rest[0] not in ("--branch", "--answers"):
            print(usage, file=sys.stderr)
            return 64
        if rest[0] == "--branch":
            branch = rest[1]
        else:
            try:
                answers = json.loads(rest[1])
            except ValueError:
                answers = None
        rest = rest[2:]
    return merged_tip(argv[0], argv[1], argv[3], branch, answers)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
