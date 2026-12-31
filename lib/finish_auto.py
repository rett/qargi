#!/usr/bin/env python3
"""Does `qargi feature finish` need the owner's words (docs/flow/git-flow.md, Without your words). Reads only.

  finish_auto.py --project P --repo DIR --branch feature/NAME --head SHA --develop SHA [--member feature/M:SHA]... [--stray TEXT]
                 --record FILE --skips FILE [--push TIP [--landed SHA] | --request TIP] [--delete] < ADDRESSES

--record: the branch's last whole-suite run. --skips: the skip reference. --push: develop goes to origin, whose develop is TIP: a commit, `absent`, or why it is
not known. --landed: origin has SHA. --request: a program outside pushes it, from TIP. --delete: a branch goes on origin. Input: origin's push addresses.
Prints `run<TAB>ID`, `entry<TAB>ID...`, `ID<TAB>ok|no<TAB>TEXT` for each of CHECKS in that order, and `end`. Else no answer."""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gated_answers  # noqa: E402
import history as H  # noqa: E402
import paths  # noqa: E402
import prefs  # noqa: E402
import signoff as S  # noqa: E402
import suite_remote as R  # noqa: E402

CHECKS = ("review", "suite", "skips", "tasks", "paths", "rule", "seat", "checks", "deploy", "origin", "data", "tool")
SHOWN = 5                                      # the most paths, runs or projects that one text names
FAILED_RUNS = 1                                # the most runs of the head that did not pass
ADDRESS = re.compile(r"(?:(?P<scheme>https|ssh)://(?:[\w.~+:=!$&-]*@)?(?P<host>\w(?:[\w.-]*\w)?)(?::(?P<port>[0-9]{1,5}))?/|(?:[\w.~+-]+@)?(?P<scp>\w(?:[\w.-]*\w)?):(?!:|//))"
                     r"(?P<path>(?:(?![?#%\\])[!-~])+)", re.ASCII)
ELSEWHERE = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_REPLACE_REF_BASE",
             "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE")            # the gates of feature.sh ask git with these, this file without them


def some(items):
    return "; ".join(items[:SHOWN]) + ("; and %d more" % (len(items) - SHOWN) if len(items) > SHOWN else "")


def leaf(doc, path):
    """The value at the dotted PATH of the answers; None for none, and for an empty one."""
    for key in path.split("."):
        doc = doc.get(key) if isinstance(doc, dict) else None
    return doc if doc not in (None, "", [], {}) else None


def touches(pattern, path):
    """Does the owner's pattern (ask_paths) name the path: it, a directory above it, or for a pattern without a slash its last part. * stands for any text, a slash too,
    ? for one character and [ab] for one of those in it; a pattern that is the path as it is written names it as well."""
    p = pattern.lstrip("/")
    p = (p[2:] if p.startswith("./") else p).rstrip("/")
    parts = path.split("/")
    names = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)] + ([] if "/" in p else parts)
    return any(n == q or fnmatch.fnmatchcase(n, q) for n in names for q in {p, p[3:] if p.startswith("**/") else p})


def shown(url):
    """An address for the eye, with no credential: the user part of a URL and its query are left out (a token can be either), and what follows them."""
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*://)([^/?#]*)([^?#]*)(.*)", url, re.S)
    text = m[1] + m[2].rsplit("@", 1)[-1] + m[3] + ("?REDACTED" if m[4].startswith("?") else "") if m else url
    return H.vis(text)[:200]


def place(url):
    """(host, port when it is not the scheme's own, path) of an https, ssh or scp-like address, None for any other. Only plain forms are read: git, ssh and the library that
    speaks https each have their own reading of a second @, an escape, `?`, `#`, a backslash or a dot at the end of the host, so an address with one of them is None."""
    m = ADDRESS.fullmatch(url)
    if not m:
        return None
    host, port, path = m["host"] or m["scp"], m["port"], m["path"].rstrip("/")
    path = path.removeprefix("/") if m["scp"] else path
    path = path[:-4] if path.endswith(".git") else path
    if not path or any(part in ("", ".", "..") for part in path.split("/")):
        return None
    return host.lower(), "" if not port or (m["scheme"], int(port)) in (("ssh", 22), ("https", 443)) else (m["scheme"], int(port)), path


def same_repository(url, to):
    """Is the push address TO the repository that repo.url names? It is when it is written alike, or when both have a place and it is the same one."""
    if not isinstance(url, str) or not url or not to:
        return False
    return url == to or place(url) is not None and place(url) == place(to)


class Finish:
    def __init__(self, a):
        self.a, self.run, self.entries = a, "", []
        r = subprocess.run(["git", "rev-parse", "--local-env-vars"], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
        self.env = [n for n in ELSEWHERE if n in os.environ]
        for name in r.stdout.split():                                # GIT_DIR and the like win over -C
            os.environ.pop(name, None)
        os.chdir(a.repo)                                             # the rules are those a session in the repository reads (prefs.holding, prefs.lost)
        self.common = prefs.git_dir(a.repo)
        self.stored = prefs.stored()
        self.unread, self.here = [], []                              # the stored projects that cannot be read; those that hold this repository, this one first
        for name, (doc, path) in self.stored.items():
            if doc is None:
                self.unread.append(name)
            elif name != a.project and self.holds(path):
                self.here.append(name)
        self.here.insert(0, a.project)

    def holds(self, path):
        """Is PATH in this repository, or in a work tree of it? A place with a .git that git cannot read counts as one that is."""
        got = prefs.git_dir(path) if path and os.path.isdir(path) else None
        return got == self.common if got else bool(path) and (os.path.realpath(path) == os.path.realpath(self.a.repo) or os.path.lexists(os.path.join(path, ".git")))

    def answers(self, name):
        return (self.stored.get(name) or ({}, None))[0] or {}

    def review(self):
        a = self.a
        doc = S.state(a.project, a.repo, a.branch, a.head, a.member, a.stray)
        text = [line.removeprefix("sign-off: ") for line in S.lines_of(doc, a.branch, a.head)]
        if doc["state"] == "accept":
            self.entries = [doc["entry"]["id"]]
        elif doc["state"] == "covered":
            self.entries = [e["id"] for _, e in doc["members"]]
        else:
            return False, some(text)
        return True, text[0]

    def suite(self):
        """The runs of exactly this head, of every project of the repository, whatever command they ran. A run that was cut off is no pass, so it counts with the failed
        ones; a line that cannot be read counts as a run of this head unless it says otherwise. A pass of another host (it has a `host`) is what that host says of itself,
        so a finish that has no other goes with the owner's words, as docs/reference/suite-serve.md says."""
        passed, bad, torn = [], [], []
        for name in self.here:
            data = H.data(name)
            for e in H.parse(data)[0]:
                if e["entry_kind"] == "suite" and e.get("head") == self.a.head:
                    (passed if e.get("result") == "pass" else bad).append(e)
            torn += ["line %d of %s" % (n, H.history_path(name)) for n, _, line, _ in H.unreadable(data) if H.parse(line)[1] and not self.elsewhere(line)]
        mine = [e for e in passed if "host" not in e]
        if mine:
            self.run = str(mine[-1]["id"])
        if torn:
            return False, "the history has what cannot be read and may be a failed run of this head (%s); qargi history repair moves it out" % some(torn)
        if not passed:
            return False, "the history holds no pass of this head, so whether runs failed before it cannot be told"
        if not mine:
            return False, "the pass of this head is of a run on another host (%s)" % some([H.vis(str(e["host"]))[:80] for e in passed])
        if len(bad) > FAILED_RUNS:
            return False, "%d whole-suite runs of this head did not pass before one did (%s)" % (len(bad), some(["%s, ran %s" % (e.get("result"), e.get("started")) for e in bad]))
        return True, "a pass at this head, and %s" % ("no run of it that did not pass" if not bad else "one run of it that did not pass")

    def skips(self):
        with open(self.a.record, encoding="utf-8") as f:
            record = json.load(f)
        if record.get("sha") != self.a.head or record.get("result") != "pass":
            return False, "the record of the last whole-suite run is of no pass at this head"
        got = R.local_skips(record, self.a.skips)
        if got["sha"] and not S.holds(self.a.repo, got["sha"], self.a.head):
            return False, "the list of the lines that develop did not run is of %s, which this head does not hold" % got["sha"][:7]
        return got["ok"], got["text"]

    def tasks(self):
        """A check that the lead put in the place of the one a task was given is a weaker check, which the owner is asked about."""
        import gate
        import task_check as T
        box = T.Box(gated_answers.sandbox_spec(self.answers(self.a.project).get("task_check")))
        got = T.problems(gate.Repo(self.a.repo), self.a.develop, self.a.head, self.a.branch.removeprefix("refs/heads/"), self.a.project, box)
        said = {earlier: ["%s (%s): %s" % (os.path.basename(run), branch, text) for kind, run, branch, text in got if kind != T.NOTE and (kind == T.EARLIER) == earlier]
                for earlier in (False, True)}
        return (False, some(said[False] + said[True])) if said[False] else (True, some(said[True]) if said[True] else "no task check was replaced by the lead")

    def elsewhere(self, line):
        """Does a line that cannot be read say that it is of another head, or no whole-suite run?"""
        kinds = re.findall(rb'"entry_kind":"([a-z]+)"', line)
        if len(kinds) == 1 and kinds[0] != b"suite" and line.count(b'"entry_kind"') == 1:
            return True
        heads = re.findall(rb'"head":"([0-9a-f]{40,64})"', line)
        return len(heads) == 1 and heads[0].decode() != self.a.head and line.count(b'"entry_kind"') <= 1

    def paths(self):
        """What the feature changes from the commit it parted from develop at to its head: a path that was changed and changed back is not in it."""
        a = self.a
        base = S.text_of(a.repo, "merge-base", a.develop, a.head)
        raw = S.git(a.repo, "diff", *S.DIFF, "--raw", "-z", base, a.head, "--").stdout.decode("utf-8", "surrogateescape").split("\0")
        if len(raw) % 2 != 1 or raw[-1]:
            raise ValueError("git diff --raw")
        rows = [(m.split(" "), p) for m, p in zip(raw[0::2], raw[1::2])]
        asked = [w for w, _, _ in self.rules()["lists"]["ask_paths"]]
        own = S.own_repo(a.repo, base, a.head)
        hit = []
        for modes, p in rows:
            if ":160000" == modes[0] or "160000" == modes[1] or p == ".gitmodules":
                hit.append("%s (a submodule)" % S.name(p))
            elif p in S.ASKS and own:
                hit.append("%s (it decides what qargi asks)" % S.name(p))
            else:
                hit += ["%s (the owner's rule ask_paths %s)" % (S.name(p), ascii(w)) for w in asked if touches(w, p)][:1]
        return (False, "it changes " + some(hit)) if hit else (True, "none of the %d changed path(s) is one the owner is asked about" % len(rows))

    def rules(self):
        return prefs.effective(self.here + [n for n in prefs.holding(self.a.project) if n not in self.here])

    def rule(self):
        r = self.rules()
        why = ["%s is %s (%s)" % ((k,) + r["values"][k][:2]) for k, free in (("finish", "auto"), ("autonomy", "act")) if r["values"][k][0] != free]
        if r["strict"]:
            why += ["not understood: " + some(r["defects"])] + ["the way out: " + x[1] for x in [prefs.repair()] if x]
        gone = prefs.lost(self.here)
        return (False, "the owner's rules: " + "; ".join(why + ([gone] if gone else []))) if why or gone else (True, "finish is auto and autonomy is act for %s" % ", ".join(self.here))

    def seat(self):
        got = [n for n in self.here if "seat" in ((self.answers(n).get("marshal") or {}) if isinstance(self.answers(n).get("marshal"), dict) else {})]
        return (False, "a seat leads %s" % ", ".join(got)) if got else (True, "the project has no seat")

    def checks(self):
        if self.unread:
            return False, "the answers of a stored project cannot be read, so whether it holds this repository cannot be told (%s)" % some(self.unread)
        mine = self.answers(self.a.project)
        other = ["%s (%s)" % (n, ", ".join(p for p, _, _, kind in gated_answers.check_changed(mine, self.answers(n)) if kind == "changed")) for n in self.here[1:]]
        other = [t for t in other if not t.endswith("()")]
        return (False, "another stored project of this repository has other checks: %s" % some(other)) if other else \
            (True, "no other stored project of this repository has other checks")

    def deploy(self):
        """The set-up answer branches.develop_deploys: only a stored no lets a finish push without asking."""
        yes = [n for n in self.here if leaf(self.answers(n), "branches.develop_deploys") is True]
        if yes:
            return False, "a push to develop deploys or publishes something (branches.develop_deploys of %s)" % ", ".join(yes)
        if leaf(self.answers(self.a.project), "branches.develop_deploys") is not False:
            return False, ("whether a push to develop deploys or publishes something is not answered: ask the owner once, then qargi project set %s branches.develop_deploys false "
                           "(it does not; a plan for the owner's words) or true (it does)" % self.a.project)
        return True, "a push to develop deploys and publishes nothing (branches.develop_deploys)"

    def origin(self):
        """Origin gets what the sign-off and the suite covered, and the merge, and nothing else: its develop is where the feature was merged into, asked live, and the
        push goes to the repository that the project names."""
        a, why = self.a, []
        if a.request:
            return (True, "the program outside is asked to push the merge and nothing else: it was made on the commit where origin's develop is known to be, and that program compares again") if a.request == a.develop \
                else (False, "develop here is not where origin's develop is known to be (%s)" % a.request[:12])
        if not a.push and not a.delete:
            return True, "nothing is sent to origin"
        want = a.landed or a.develop
        if a.push and a.push != want:
            if a.push == "absent":
                why.append("origin has no develop, so the push would send the whole of develop with the feature")
            elif not H.SHA_RE.match(a.push):
                why.append("origin could not be asked where develop is (%s)" % H.vis(a.push)[:200])
            elif a.landed or not S.holds(a.repo, a.push, want):
                why.append("origin's develop is at %s, which develop here does not hold" % a.push[:12])
            else:
                more = S.text_of(a.repo, "log", "--format=%h %s", "%s..%s" % (a.push, want)).splitlines()
                why.append("develop here has %d commit(s) that origin's develop lacks, and the push would send them too: %s" % (len(more), some([H.vis(c)[:80] for c in more])))
        if a.delete and not a.push:
            why.append("a branch is deleted on origin while develop is not pushed, so origin would no longer have its commits under a branch")
        url, others = leaf(self.answers(a.project), "repo.url"), []
        for to in a.addresses:
            if not same_repository(url, to):
                others.append(shown(to))
        if others or not a.addresses:
            why.append("a push to origin goes to %s, and the repository of the project is %s (repo.url)" % (some(others) or "no address that can be read", shown(str(url or "not given"))))
        return (False, "; ".join(why)) if why else (True, "origin's develop is the one the feature is merged into, and a push goes to the project's repository" if a.push else "a push goes to the project's repository")

    def data(self):
        why = paths.elsewhere(paths.tool_root()) + (["%s is set in the environment, so git may read another repository" % ", ".join(self.env)] if self.env else [])
        for ref, sha in (("refs/heads/" + self.a.branch.removeprefix("refs/heads/"), self.a.head), ("refs/heads/develop", self.a.develop)):
            at = S.text_of(self.a.repo, "rev-parse", "--verify", ref)
            if at != sha:
                why.append("%s of %s is at %s, not at the commit of this plan" % (ref, self.a.repo, at))
        return (False, some(why)) if why else (True, "the rules, the history and the repository are the ones of this user")

    def tool(self):
        there = paths.installed_tool_root()
        return (False, "this is %s, and the installed tool is %s" % (paths.tool_root(), there)) if there and there != paths.tool_root() else (True, "the installed qargi judges")


def line(*parts):
    print("\t".join("".join(c if " " <= c <= "~" else "?" for c in p) for p in parts))


def main(argv):
    p = argparse.ArgumentParser(prog="finish_auto.py", allow_abbrev=False)
    for w in ("project", "repo", "branch", "head", "develop", "record", "skips"):
        p.add_argument("--" + w, required=True)
    p.add_argument("--member", action="append", type=S.member, default=[])
    for w in ("stray", "push", "landed", "request"):
        p.add_argument("--" + w, default="")
    p.add_argument("--delete", action="store_true")
    try:
        a = p.parse_args(argv)
        a.addresses = [x for x in sys.stdin.read().split("\n") if x] if a.push or a.delete else []
        fin, out = Finish(a), []
    except Exception as e:  # noqa: BLE001  nothing can be told: the caller asks
        print("qargi: the conditions of a finish without the owner's words cannot be read (%s: %s)" % (type(e).__name__, H.vis(str(e))[:200]), file=sys.stderr)
        return 1
    for check in CHECKS:
        try:
            ok, text = getattr(fin, check)()
        except Exception as e:  # noqa: BLE001  what cannot be told is not so
            ok, text = False, "this condition cannot be checked (%s: %s)" % (type(e).__name__, H.vis(str(e))[:200])
        out.append((check, "ok" if ok is True else "no", text))
    line("run", fin.run)
    line("entry", " ".join(str(e) for e in fin.entries))
    for row in out:
        line(*row)
    print("end")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
