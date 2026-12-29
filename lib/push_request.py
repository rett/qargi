#!/usr/bin/env python3
"""The push requests of a lead that cannot write to origin (lib/push_request.sh is the verb, docs/flow/push-requests.md the page).

  push_request.py feature|develop|write|journal|journaled|answer|look|looked   one JSON object on standard input, one on standard output

The form, the words and the limits are lib/push-request.json; the request branch and the mailbox are the project answer push_request. The caller holds the
lock of the project's requests. Exit 10: refused, and the output is {refuse, fields, more}. Standard library only."""
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
NONCE = re.compile(r"[0-9a-f]{32}")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
FLOW = ("master", "main", "develop")
FLOW_PREFIXES = ("feature/", "agent/", "release/", "hotfix/")
RAW = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE="/dev/null", GIT_TERMINAL_PROMPT="0")


class Refused(Exception):
    """code of lib/refusals.json, the text for its more: line, its fields."""
    def __init__(self, code, more="", **fields):
        super().__init__(code)
        self.code, self.more, self.fields = code, more, fields


class Failed(Exception):
    pass


def contract():
    with open(os.path.join(HERE, "push-request.json"), encoding="utf-8") as f:
        return json.load(f)


def show(value, most=300):
    """VALUE, which came from outside, on one line of printable ASCII."""
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= most else text[:most] + "... (%d characters)" % len(text)


# ---- the answer push_request of the project

def config_problems(doc):
    """What is wrong with push_request in DOC; [] when it is absent or right."""
    pr, repo = doc.get("push_request"), doc.get("repo") if isinstance(doc.get("repo"), dict) else {}
    if pr is None:
        return []
    if not isinstance(pr, dict):
        return ['push_request: an object like {mailbox: "/path/mailbox", project: "app", role: "lead"}']
    known = ("mailbox", "project", "role", "branch", "next", "result", "owner_first")
    out = ["push_request.%s: unknown key (%s)" % (k, ", ".join(known)) for k in pr if k not in known]
    box, br, res = pr.get("mailbox"), pr.get("branch", "push/requests"), pr.get("result", "result")
    if not (isinstance(box, str) and os.path.isabs(box) and os.path.normpath(box) == box and box.isprintable()):
        out.append("push_request.mailbox: the absolute path of the directory where the answers arrive")
    for key in ("project", "role"):
        name = pr.get(key)
        if not (isinstance(name, str) and 0 < len(name) <= 100 and name.isprintable() and name == name.strip()):
            out.append("push_request.%s: the %s that the pushing program writes in the answers to this lead, letter for letter" % (key, key))
    nxt = pr.get("next", "push/develop-next")
    for key, name, use in (("branch", br, "requests"), ("next", nxt, "merges on their way")):
        if not (isinstance(name, str) and BRANCH.fullmatch(name) and ".." not in name and "//" not in name and not name.endswith(("/", ".", ".lock"))):
            out.append("push_request.%s: a branch name" % key)
        elif re.fullmatch(r"[A-Z_]+|[0-9a-f]{40}|[0-9a-f]{64}|(refs|heads|tags|remotes|origin)(/.*)?", name) or any(c.startswith(".") or c.endswith(".lock") for c in name.split("/")):
            out.append("push_request.%s: %s is no plain name of a branch" % (key, name))
        elif name in FLOW or name.startswith(FLOW_PREFIXES) or name == repo.get("parking_branch", "scratch") \
                or any(name in v for v in (repo.get("long_lived"), repo.get("detached")) if isinstance(v, list)):
            out.append("push_request.%s: %s has another use; the %s need a branch of their own" % (key, name, use))
    if isinstance(br, str) and isinstance(nxt, str) and (br == nxt or br.startswith(nxt + "/") or nxt.startswith(br + "/")):
        out.append("push_request.next: not the request branch, and neither may lie below the other")
    if not (isinstance(res, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", res)):
        out.append("push_request.result: the word between the number and the nonce in the name of an answer file (default result)")
    own = pr.get("owner_first", [])
    if not (isinstance(own, list) and all(isinstance(p, str) and owner_specs(p) for p in own)):
        out.append('push_request.owner_first: a list of paths and patterns of the repository, like ["/.github/", "Makefile", "*.mk"]')
    return out


def clashes(doc, state):
    """What contradicts push_request in the answers DOC and in the marshal switch of the project below STATE, as (cause, text)."""
    if doc.get("push_request") is None:
        return []
    out = []
    if isinstance(doc.get("branches"), dict) and doc["branches"].get("push_develop") is False:
        out.append(("push-develop", "branches.push_develop is false, develop stays here, and push_request asks a program outside to push it: keep one of the two"))
    try:
        with open(os.path.join(state, "marshal", "%s.enabled" % doc.get("project")), encoding="utf-8") as f:
            shared = json.load(f).get("backend") != "local"
    except FileNotFoundError:
        shared = False
    except (OSError, ValueError, AttributeError):
        shared = True
    if shared:
        out.append(("marshal", "push_request: the marshal of this project is the shared one, which writes to origin: qargi marshal disable, once its records are finished or released"))
    return out


def owner_specs(entry):
    """The git pathspecs of an entry of owner_first (docs/flow/push-requests.md, Set up), [] when it is none."""
    path = entry.removeprefix("/").removesuffix("/")
    if not entry.isprintable() or set(path.split("/")) & {"", ".", ".."} or re.search(r"\\|\*\*|^!|\[[^]]*$", entry):
        return []
    at = path if "/" in entry.removesuffix("/") else "**/" + path
    return [":(top,glob)" + at, ":(top,glob)%s/**" % at]


# ---- git

def git(ctx, *args, data=None, ok=(0,)):
    r = subprocess.run(["git", "-C", ctx["repo"]] + list(args), input=data, capture_output=True, env=RAW)
    if r.returncode not in ok:
        raise Failed("git %s failed: %s" % (args[0], ascii(r.stderr.decode("utf-8", "replace").strip())[:300]))
    return r.stdout


def tip(ctx, ref):
    return git(ctx, "rev-parse", "-q", "--verify", ref, ok=(0, 1)).decode().strip() or None


def is_commit(ctx, sha):
    return git(ctx, "cat-file", "--batch-check=%(objecttype)", data=sha.encode() + b"\n").strip() == b"commit"


def is_ancestor(ctx, a, b):
    r = subprocess.run(["git", "-C", ctx["repo"], "merge-base", "--is-ancestor", a, b], capture_output=True, env=RAW)
    if r.returncode not in (0, 1):
        raise Failed("whether %s is in the history of %s could not be told" % (a[:12], b[:12]))
    return r.returncode == 0


def commit_of(ctx, sha):
    """(tree, [parents], the whole object) of the commit SHA as it is stored."""
    raw = git(ctx, "cat-file", "commit", sha)
    head = [line.split(b" ") for line in raw.partition(b"\n\n")[0].split(b"\n")]
    return head[0][1].decode(), [w[1].decode() for w in head if w[0] == b"parent"], raw


def shape(cause, more, **fields):
    return Refused("push-request-shape", more, cause=cause, **fields)


# ---- what is kept: STATE/push-requests/PROJECT/NONCE.json (the bytes that were sent), NONCE.review.md, NONCE.state.json

def put(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save(ctx, rec):
    if ctx.get("dry"):
        return
    put(os.path.join(ctx["dir"], rec["nonce"] + ".state.json"), (json.dumps(rec["state"], indent=1, sort_keys=True) + "\n").encode())


def slurp(path):
    with open(path, "rb") as f:
        return f.read()


def kept(ctx):
    """Every request that was made, the oldest first. One whose bytes are not those that were written is refused: it cannot be sent again."""
    out = []
    for name in sorted(os.listdir(ctx["dir"])) if os.path.isdir(ctx["dir"]) else []:
        nonce = name[:-len(".json")]
        if name != nonce + ".json" or not NONCE.fullmatch(nonce):
            continue
        base = os.path.join(ctx["dir"], nonce)
        try:
            data, state = slurp(base + ".json"), json.loads(slurp(base + ".state.json"))
            review = slurp(base + ".review.md") if state["review"] else b""
            good = hashlib.sha256(data).hexdigest() == state["request"] and (hashlib.sha256(review).hexdigest() if state["review"] else "") == state["review"]
            req = json.loads(data)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            raise Refused("push-request-record", "%s.json: %s" % (base, ascii(str(e))[:200])) from None
        if not good:
            raise Refused("push-request-record", "%s.json is not what was written there" % base)
        out.append({"nonce": nonce, "req": req, "data": data, "review": review, "state": state, "seq": int(state["seq"])})
    return sorted(out, key=lambda r: (r["seq"], r["nonce"]))


# ---- the mailbox

def no_doubles(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("a doubled key")
    return d


def no_constant(name):
    raise ValueError("the number %s" % name)


def finite(text):
    if float(text) in (float("inf"), float("-inf")):
        raise ValueError("the number %s" % text[:20])
    return float(text)


def depth(text):
    now = most = 0
    for c in re.sub(r'"(?:[^"\\]|\\.)*"', "", text):
        now += (c in "[{") - (c in "]}")
        most = max(most, now)
    return most


def read_answer(dirfd, name, nonce, form, mark):
    """The object in the answer file NAME, or a ValueError; MARK gets a digest of what was read."""
    most, keys = form["answer_max"], form["answer_keys"]
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dirfd)
    except OSError as e:
        raise ValueError("it is a link or cannot be opened (%s)" % e.strerror) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("it is no regular file with one name")
        data = b""
        while len(data) <= most and (part := os.read(fd, most + 1 - len(data))):
            data += part
    except OSError as e:
        raise ValueError("it cannot be read (%s)" % e.strerror) from None
    finally:
        os.close(fd)
    mark.append(hashlib.sha256(data).hexdigest()[:12])
    if len(data) > most:
        raise ValueError("it is larger than %d bytes" % most)
    if data.rstrip(b"\n").count(b"\n") or not data.strip():
        raise ValueError("it is not one line")
    text = data.decode("utf-8")
    if depth(text) > form["answer_depth"]:      # whether json reads or writes a deep one depends on the version of python
        raise ValueError("it is nested too deeply")
    doc = json.loads(text, object_pairs_hook=no_doubles, parse_constant=no_constant, parse_float=finite)
    if not isinstance(doc, dict) or type(doc.get("v")) is not int or doc["v"] != form["version"]:
        raise ValueError("it is no answer of version %d" % form["version"])
    if set(keys) - set(doc):
        raise ValueError("it lacks a key of the form")
    if not isinstance(doc.get("word"), str) or doc.get("nonce") != nonce:
        raise ValueError("its word or its nonce is not as the form says")
    if not (doc["request"] is None or isinstance(doc["request"], str) and NONCE.fullmatch(doc["request"])):
        raise ValueError("it does not say which request it answers")
    if any(not isinstance(doc.get(k), (str, type(None))) for k in ("branch", "new", "origin", "develop")) or not all(isinstance(doc[k], str) for k in ("project", "role")):
        raise ValueError("a project, a role, a branch or a commit in it is no text")
    return doc


def mailbox(ctx):
    """({file name: (answer, digest)}, {file name and digest: why it is none}). The digest is there because a look covers one content alone."""
    pat = re.compile(r"[0-9]{1,18}-%s-([0-9a-f]{32})\.txt" % re.escape(ctx["result"]))
    mine = re.compile(r"[0-9]+-%s-" % re.escape(ctx["result"]))
    try:
        dirfd = os.open(ctx["mailbox"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        raise Refused("push-request-mailbox", "%s: %s" % (ctx["mailbox"], e.strerror)) from None
    good, bad = {}, {}
    try:
        for name in os.listdir(dirfd):
            if not mine.match(name):
                continue
            m, mark = pat.fullmatch(name), []
            try:
                if not m:
                    raise ValueError("its name is not as the form says")
                good[name] = read_answer(dirfd, name, m.group(1), ctx["form"], mark), mark[0]
            except ValueError as e:
                bad[" ".join([name] + mark)] = ascii(str(e))[1:-1]
    except OSError as e:
        raise Refused("push-request-mailbox", "%s: %s" % (ctx["mailbox"], e.strerror)) from None
    finally:
        os.close(dirfd)
    return good, bad


def number(name):
    digits = re.match(r"[0-9]+", name).group().lstrip("0")
    return len(digits), digits


def content(name):
    """The key NAME of a file that could not be used, without its number."""
    m = re.fullmatch(r"[0-9]+-(\S+\.txt [0-9a-f]{12})", name)
    return m.group(1) if m else name


def take_in(ctx):
    """The kept requests with the answers of the mailbox added to their state, which outlives the mailbox. One result may come twice, under two numbers."""
    recs = kept(ctx)
    good, ctx["bad"] = mailbox(ctx)
    ctx["stray"], ctx["foreign"], ctx["bad_of"] = {}, {}, {}
    for name, (doc, mark) in sorted(good.items(), key=lambda g: (number(g[0]), g[0])):
        rec = next((r for r in recs if r["nonce"] == doc["request"]), None)
        if (doc["project"], doc["role"]) != (ctx["project"], ctx["role"]):
            ctx["foreign"][name] = doc
        elif rec is None:
            ctx["stray"][name] = doc
        elif not agrees(ctx, rec, doc):
            ctx["bad"][name + " " + mark] = "its branch or commit is not that of the request it names"
            ctx["bad_of"][name + " " + mark] = rec["nonce"]
        elif doc not in rec["state"]["answers"].values():
            rec["state"]["answers"][name + " " + mark if name in rec["state"]["answers"] else name] = doc      # written anew: both count, as two with one number
            rec["changed"] = True
    first = {}
    for n in sorted(ctx["bad"], key=lambda n: (number(n), n)):
        first.setdefault(content(n), n)
    ctx["bad"] = {n: ctx["bad"][n] for n in first.values()}
    for rec in recs:
        # what it answers is not known, so the doubt ends only when that very file can be read
        old = {content(n) for n in rec["state"]["bad_before"]}
        unread = {n for n in rec["state"].get("unread", []) if not any(n == g or n.startswith(g + " ") for g in good)}
        unread |= {n for n in ctx["bad"] if content(n) not in old and ctx["bad_of"].get(n, rec["nonce"]) == rec["nonce"]}
        if rec["req"]["branch"] == "develop" and unread != set(rec["state"].get("unread", [])):
            rec["state"]["unread"], rec["changed"] = sorted(unread), True
        if rec.pop("changed", False):
            save(ctx, rec)
    ctx["failed"] = {r["req"]["new"] for r in recs if "failure" in proofs(ctx, r).values()}
    return recs


def rule_of(ctx, doc, new=None):
    """What lib/push-request.json says of the word of DOC, its detail, and origin at NEW; None for a word that it does not have."""
    rule = ctx["form"]["words"].get(doc["word"])
    detail = doc.get("detail")
    return rule and dict(rule, **rule.get("details", {}).get(detail if isinstance(detail, str) else "", {}), **(rule.get("there", {}) if new and doc.get("origin") == new else {}))


def is_note(ctx, doc):
    return (rule_of(ctx, doc) or {}).get("state") == "note"


def agrees(ctx, rec, doc):
    """Is DOC about the branch and the commit of the request it names? Only a word that settles nothing well may leave them out. A note is about the merged
    feature branch and its head, and belongs to the request of develop alone."""
    req, said = rec["req"], (doc.get("branch"), doc.get("new"))
    if is_note(ctx, doc):
        return req["branch"] == "develop" and said == (req["feature"], req["head"])
    if said == (req["branch"], req["new"]):
        return True
    state = (rule_of(ctx, doc, req["new"]) or {}).get("state")
    return state in ("refused", "wait", "look") and all(s in (None, w) for s, w in zip(said, (req["branch"], req["new"])))


def said_of(ctx, rec):
    """The names of the answers to REC, the oldest first, without the notes, which settle nothing."""
    return sorted((n for n, d in rec["state"]["answers"].items() if not is_note(ctx, d)), key=lambda n: (number(n), n))


def torn(ctx, rec):
    """The names of the answers to REC that share their number with an answer that says something else: nothing tells which of them came last."""
    groups = {}
    for n in said_of(ctx, rec):
        groups.setdefault(number(n), []).append(n)
    said = {n: json.dumps({k: v for k, v in rec["state"]["answers"][n].items() if k in ctx["form"]["answer_keys"] and k not in ("nonce", "at")}, sort_keys=True) for g in groups.values() for n in g}
    return {n for g in groups.values() if len({said[n] for n in g}) > 1 for n in g}


def proofs(ctx, rec):
    """{file name: what the answer to REC proves}: push (origin holds the commit), pass, failure, open (a run without a result) or None. No reader judges that by itself. A look by a
    person changes nothing here, and of an answer that another contradicts only what speaks against a pass stays."""
    split, out = torn(ctx, rec), {}
    for n in said_of(ctx, rec):
        rule = rule_of(ctx, rec["state"]["answers"][n], rec["req"]["new"]) or {"state": "look"}
        proof = rule.get("proves") if rule["state"] != "look" else None
        out[n] = proof if n not in split or proof in ("failure", "open") else None
    return out


def after_failure(ctx, branch):
    rule = ctx["form"]["words"]["run-failed"]
    return rule["develop"] if branch == "develop" else rule["next"]


def judge(ctx, rec):
    """What the answers to REC say: state, word, meaning, next, file, repeat (what a further call for the commit may send), look (the files a person has to look at first) and
    open (its last answer may still change outside, though a failed run lets nothing be sent here)."""
    j = last_word(ctx, rec)
    ended = rec["state"].get("ended")
    if ended:
        j = dict(j, repeat="never", **({} if j["look"] else {"next": "nothing is left to send: a person ended it, and said that origin %s" % ("holds the commit" if ended == "has" else "does not hold the commit")}))
    j["open"] = j["repeat"] == "same"
    if rec["req"]["new"] in ctx["failed"]:
        way = after_failure(ctx, rec["req"]["branch"])
        if j["look"]:
            return dict(j, repeat="never", next="a person looks at origin first, then qargi push-request looked. After that: " + way)
        return dict(j, state="refused", repeat="never", meaning="the run of the commit failed" + ("" if j["word"] == "run-failed" else ", which no other answer changes"), next=way)
    return j


def last_word(ctx, rec):
    form, state, names, split, proven = ctx["form"], rec["state"], said_of(ctx, rec), torn(ctx, rec), proofs(ctx, rec)

    def word(n):
        if n in split:
            return {"state": "look", "meaning": "answers with the same number say different things"}
        return rule_of(ctx, state["answers"][n], rec["req"]["new"]) or {"state": "look", "meaning": "a word that this version does not know"}
    last = number(names[-1]) if names else (0, "")
    now = word(names[-1]) if names else None
    settled = max([number(n) for n in names if proven[n] == "push"], default=(0, ""))
    look = [n for n in names if n not in state["looked"] and word(n)["state"] == "look" and number(n) >= settled]
    bad, seen = [], {content(n) for n in state["looked"] + state["bad_before"]}
    if now is None or now["state"] in ("wait", "look") or now["state"] == "refused" and now["repeat"] == "same":
        bad = [n for n in sorted(ctx["bad"], key=number) if content(n) not in seen and number(n) >= last
               and ctx["bad_of"].get(n, rec["nonce"]) == rec["nonce"]]
    out = {"repeat": "same", "file": names[-1] if names else None, "look": look + bad, "word": state["answers"][names[-1]]["word"] if names else None}
    if look:
        now = now if now["state"] == "look" else word(look[-1])
        return dict(out, state="look", meaning=now["meaning"], next=form["words"]["unclear"]["next"])
    if bad:
        return dict(out, state="look", meaning="%d answer file(s) cannot be read as the form says" % len(bad), next=form["words"]["unclear"]["next"])
    if now is None and state["closed"]:
        return dict(out, state="refused", meaning="it had no answer, and a person closed it", next="request the branch as it stands, or send this one again with the same verb")
    if now is None:
        return dict(out, state="wait", meaning="no answer yet", next="ask again later; when it stays so, send the same request again with the same verb")
    if now["state"] == "look":
        return dict(out, state="wait", meaning=now["meaning"] + "; a person has looked", next="send the same request again with the same verb")
    return dict(out, state=now["state"], meaning=now["meaning"], next=now["next"], repeat=now["repeat"])


def hold(ctx, recs):
    for r in recs:
        look = judge(ctx, r)["look"]
        if look:
            raise Refused("push-request-unclear", "%s at %s: %s; then qargi push-request looked %s --commit %s"
                          % (r["req"]["branch"], r["req"]["new"], ", ".join(show(n) for n in look[:5]), r["req"]["branch"], r["req"]["new"]), branch=r["req"]["branch"])


def runs_of(ctx, recs, new):
    """What the answers to every request of the commit NEW prove about its run, the oldest first; a failure comes last whatever its number, and of those with one number a pass comes first: neither is lifted."""
    found = [(number(n), p) for r in recs if r["req"]["new"] == new for n, p in proofs(ctx, r).items() if p in ("pass", "failure", "open")]
    return [p for _, p in sorted(found, key=lambda f: (f[1] == "failure", f[0], f[1] != "pass"))]


def run_passed(ctx, recs, branch, new):
    return runs_of(ctx, recs, new)[-1:] == ["pass"] and any((r["req"]["branch"], r["req"]["new"]) == (branch, new) for r in recs)


# ---- a new request

def held(ctx, rec):
    return "push" in proofs(ctx, rec).values() or rec["state"].get("ended") == "has"


def origin_has(ctx, recs, branch, new):
    """The commits that origin is known to have had at BRANCH: where refs/remotes/origin/ stands, and what an answer to a request made here says is there. A commit that an answer
    merely names is none: the scan of what is sent starts at these. NEW, the commit to request, says nothing about what was there before it."""
    found = {r["req"]["new"] for r in recs if r["req"]["branch"] == branch and held(ctx, r)} | {tip(ctx, "refs/remotes/origin/" + branch)}
    for s in found - {None, new}:
        if not is_commit(ctx, s):
            raise shape("origin-unknown", "origin has %s at %s, which is not in this repository: bring it in first" % (branch, s))
    return found - {None, new}


def newest_of(ctx, branch, found):
    for s in found:
        if all(is_ancestor(ctx, o, s) for o in found):
            return s
    if found:
        raise shape("origin-unknown", "what is known of origin's %s is not in one line (%s): %s" % (branch, ", ".join(sorted(found)),
                    "history was rewritten there, which the owner has to settle" if branch == "develop" else "say what origin has with --old"))
    return None


def named_last(ctx, recs, branch):
    """The commit that origin holds at BRANCH by the last answer about it, when that is origin-moved to a commit that is not ours; else None."""
    for r in reversed(recs):
        names = said_of(ctx, r) if r["req"]["branch"] == branch else []
        if names:
            doc = r["state"]["answers"][names[-1]]
            return doc["origin"] if doc["word"] == "origin-moved" and names[-1] not in torn(ctx, r) and doc["origin"] != r["req"]["new"] and SHA.fullmatch(doc["origin"] or "") else None
    return None


def full(ctx, sha, what):
    if not SHA.fullmatch(sha):
        raise shape("not-full", "%s is not the id of a commit in full" % what)
    if not is_commit(ctx, sha):
        raise shape("not-here", "%s (%s) is no commit of this repository" % (what, sha))
    return sha


SUBMODULES_TOO = "--ignore-submodules=none"   # .gitmodules can hide one


def changed_by(ctx, c, *paths):
    """What the commit C changes against every parent, as {(mode, blob, path)}, the blob all zeros for a path taken out; the rest of a merge came with a parent."""
    parents, sets = commit_of(ctx, c)[1], []
    for p in parents or [None]:
        f = git(ctx, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev", SUBMODULES_TOO, *([p, c] if p else ["--root", "--no-commit-id", c]), "--", *paths).split(b"\0")
        sets.append({(m.split()[1].decode(), m.split()[3].decode(), n) for m, n in zip(f[::2], f[1::2])})
    return set.intersection(*sets)


def screen(ctx, new, without):
    """Refuse what the other side refuses in any commit that would be sent, not only in the last."""
    rules, folder = ctx["form"]["screen"], ctx["form"]["folder"]
    marks = [(a + b).encode() for a, b in rules["text"]]
    send = git(ctx, "rev-list", new, "--not", *without).decode().split()
    if not send:
        raise shape("nothing", "origin holds %s already, as far as is known here" % new)
    if len(send) > rules["commits_max"]:
        raise shape("screen", "%d commits would be sent, at most %d are taken" % (len(send), rules["commits_max"]))
    for c, line in zip(send, git(ctx, "cat-file", "--batch-check=%(objecttype)", data="".join("%s:%s\n" % (c, folder) for c in send).encode()).splitlines()):
        if not line.endswith(b" missing"):
            raise shape("request-path", "the commit %s holds the path %s, the folder of the requests: the request branch was merged, or the project uses that name" % (c, folder))
    blobs = {}
    for c in send:
        if any(m in commit_of(ctx, c)[2] for m in marks):
            raise shape("screen", "the message of the commit %s holds text that starts a credential" % c)
        for mode, blob, path in changed_by(ctx, c):
            if not blob.strip("0"):
                continue
            where = "%s in the commit %s" % (ascii(os.fsdecode(path)), c)
            if any(m in path for m in marks):
                raise shape("screen", "a path in the commit %s holds text that starts a credential" % c)
            if set(os.fsdecode(path).split("/")) & set(rules["names"]):
                raise shape("screen", "%s has a name that is not taken" % where)
            if mode in rules["modes"]:
                raise shape("screen", "%s is %s" % (where, rules["modes"][mode]))
            blobs[blob] = where
    sizes = git(ctx, "cat-file", "--batch-check=%(objectsize)", data="".join(b + "\n" for b in blobs).encode()).split()
    for (blob, where), size in zip(blobs.items(), sizes):
        if int(size) > rules["file_max"]:
            raise shape("screen", "%s has %d bytes, at most %d are taken" % (where, int(size), rules["file_max"]))
        if any(m in git(ctx, "cat-file", "blob", blob) for m in marks):
            raise shape("screen", "%s holds text that starts a credential" % where)


def touching(ctx, new, without, paths):
    """[(commit, [(blob, path)])] of the commits to send that change one of PATHS."""
    out = []
    for c in git(ctx, "rev-list", "--full-history", new, "--not", *without, "--", *paths).decode().split():
        names = sorted((b, n) for _, b, n in changed_by(ctx, c, *paths))
        out += [(c, names)] * bool(names)
    return out


def drafts(ctx, new, without):
    for c, names in touching(ctx, new, without, [":(literal).qargi-drafts"]):
        files = [os.fsdecode(n) for b, n in names if b.strip("0")]
        if files:
            raise Refused("draft-not-mergeable", "the commit %s holds the draft, though a later one may take it out: make the commits anew without it" % c,
                          branch="feature/" + ctx["name"], files=",".join(ascii(f)[1:-1].replace(",", "_")[:200] for f in files[:20]))


def owner_first(ctx, dev, new, without):
    """Refuse commits that change a path of push_request.owner_first, and a last one that has them otherwise than origin's develop."""
    paths = [s for p in ctx["owner_first"] for s in owner_specs(p)]
    if not paths:
        return
    for c, names in touching(ctx, new, without, paths):
        raise shape("owner-first", "the commit %s changes %s: the owner sends a change there first" % (c, ", ".join(ascii(os.fsdecode(n)) for _, n in names[:5])))
    names = git(ctx, "diff-tree", "-r", "-z", "--name-only", "--no-renames", SUBMODULES_TOO, dev, new, "--", *paths).split(b"\0")[:-1]
    if names:
        raise shape("owner-first", "%s differ(s) from origin's develop (%s): the owner sends a change there first; when origin is ahead, qargi feature sync brings it in" % (", ".join(ascii(os.fsdecode(n)) for n in names[:5]), dev))


def journaled(ctx, ref):
    import journal_keys
    keys = journal_keys.keys(ctx["repo"]) or []
    try:
        lines = slurp(ctx["journal"]).splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            d = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(d, dict) and d.get("repo") in keys and "remote" not in d and d.get("ref") == ref:
            out.append((d.get("verb"), d.get("new")))
    return out


def finished_here(ctx, new):
    """Only the ref journal says that feature finish put the merge NEW on its way, and that it did not move since: a merge made by hand passed none of its checks."""
    lines = journaled(ctx, "refs/heads/" + ctx["next"])
    while lines and lines[-1] == ("ref:note", new):
        lines.pop()
    return lines[-1:] == [(ctx["form"]["evidence"]["verb"], new)]


def ref_of(ctx, branch):
    return "refs/heads/" + (ctx["next"] if branch == "develop" else branch)


def feature(ctx, recs, new):
    branch = "feature/" + ctx["name"]
    dev = newest_of(ctx, "develop", origin_has(ctx, recs, "develop", None))
    if dev is None:
        raise shape("origin-unknown", "nothing here says what origin's develop is: no answered push of it and no refs/remotes/origin/develop")
    known, named, old = origin_has(ctx, recs, branch, new), named_last(ctx, recs, branch), ctx["old"]
    if not old and named and not (is_commit(ctx, named) and any(is_ancestor(ctx, named, k) for k in known)):
        if not is_commit(ctx, named):
            raise shape("origin-unknown", "the last answer says that origin has %s at %s, which is not in this repository: bring it in first, or say with --old what a person saw at origin" % (branch, named))
        old = named
    old = old or newest_of(ctx, branch, known) or "none"
    if old == "none":
        if not is_ancestor(ctx, dev, new):
            raise shape("develop-not-contained", "a new branch has to contain origin's develop (%s): qargi feature sync %s, and verify it" % (dev, ctx["name"]))
    elif not is_ancestor(ctx, full(ctx, old, "the old commit"), new):
        raise shape("not-forward", "%s does not contain %s, which origin has" % (new, old))
    base = old if old in known else dev
    ours = [t for t in (tip(ctx, "refs/heads/develop"), tip(ctx, ref_of(ctx, "develop"))) if t]
    # a request whose answer may still change is open outside, wherever the branch of the merges stands now
    mine = {r["req"]["new"] for r in recs if r["req"]["branch"] == "develop" and (judge(ctx, r)["open"] or r["req"]["new"] in ctx["failed"])}
    if ours:
        mine |= set(git(ctx, "rev-list", "--first-parent", *ours, "--not", dev).decode().split())
    carried = mine & set(git(ctx, "rev-list", new, "--not", dev).decode().split())
    if carried:
        raise shape("develop-unpushed", "the branch holds %d commit(s) of develop that origin's develop (%s) lacks, %s for one: origin has to take that merge first" % (len(carried), dev, min(carried)))
    owner_first(ctx, dev, new, [base, dev])
    drafts(ctx, new, [base, dev])
    screen(ctx, new, [base, dev])
    return {"old": old, "new": new}, base, dev, new


def no_finish(ctx, new):
    return Refused("push-request-no-finish", "%s: %s" % (ctx["next"], "the ref journal has no feature finish that put %s there" % new if new else "there is no such branch"))


def develop(ctx, recs, new):
    branch, form = "feature/" + ctx["name"], ctx["form"]
    if not finished_here(ctx, new):
        raise no_finish(ctx, new)
    tree, parents, raw = commit_of(ctx, new)
    if len(parents) != 2:
        raise shape("parents", "%s stands at %s, which has %d parent(s): a merge of one feature has two" % (ctx["next"], new, len(parents)))
    old, head = parents
    if ctx["old"] and full(ctx, ctx["old"], "the old commit") != old:
        raise shape("parents", "the first parent of %s is %s, not %s" % (new, old, ctx["old"]))
    known, named = origin_has(ctx, recs, "develop", new), named_last(ctx, recs, "develop")
    if named and not (is_commit(ctx, named) and any(is_ancestor(ctx, named, k) for k in known)):
        raise shape("origin-unknown", "the last answer says that origin has develop at %s: bring it in, so that refs/remotes/origin/develop stands there" % named)
    has = old if ctx["old"] and old in known else newest_of(ctx, "develop", known)
    if has is None:
        raise shape("origin-unknown", "nothing here says what origin's develop is: no answered push of it and no refs/remotes/origin/develop")
    if has != old:
        raise shape("parents", "origin's develop is known to be at %s, and the merge was made on %s: one merge is sent at a time" % (has, old))
    if commit_of(ctx, head)[0] != tree or not is_ancestor(ctx, old, head):
        raise shape("head-differs", "%s, the second parent, does not contain %s or has other files than the merge" % (head, old))
    subject, _, rest = raw.partition(b"\n\n")[2].decode("utf-8", "replace").partition("\n")
    if subject != ctx["form"]["message"] % branch or rest.partition("\n")[0] or ctx["next"] in rest:
        raise shape("message", "the message of %s does not begin with the line %s and an empty line, or names %s: it would be public" % (new, show(ctx["form"]["message"] % branch), ctx["next"]))
    if not run_passed(ctx, recs, branch, head):
        raise shape("feature-not-passed", "no answer says that %s was pushed at %s and passed its run: qargi push-request feature %s --commit %s sends it, or sends it again" % (branch, head, ctx["name"], head))
    members = [full(ctx, m, "a member") for m in ctx["members"]]
    if len(members) > form["members_max"] or len(set(members)) != len(members) or not all(is_ancestor(ctx, m, head) for m in members):
        raise shape("members", "at most %d members, each one once and each contained in %s" % (form["members_max"], head))
    owner_first(ctx, old, new, [old])
    drafts(ctx, new, [old])
    screen(ctx, new, [old])
    return dict({"old": old, "new": new, "head": head, "feature": branch}, **({"members": members} if members else {})), old, old, head


def request_branch(ctx):
    """The commit the request branch is at, or None; refused when it is no branch of requests or is checked out."""
    ref = "refs/heads/" + ctx["branch"]
    if ("branch " + ref).encode() in git(ctx, "worktree", "list", "--porcelain").splitlines():
        raise Refused("push-request-branch", "%s is checked out in a work tree: leave it there, nothing works on it" % ctx["branch"], branch=ctx["branch"])
    at = tip(ctx, ref)
    if at and git(ctx, "ls-tree", "--name-only", at).split(b"\n") != [ctx["form"]["folder"].encode(), b""]:
        raise Refused("push-request-branch", "%s holds more than the folder of the requests: it is another branch, or somebody worked on it" % ctx["branch"], branch=ctx["branch"])
    return at


def plan(ctx, kind):
    if len(ctx["name"]) > ctx["form"]["name_max"]:
        raise shape("name", "the name of the feature has %d characters, at most %d are taken" % (len(ctx["name"]), ctx["form"]["name_max"]))
    recs = take_in(ctx)
    hold(ctx, recs)
    branch = "develop" if kind == "develop" else "feature/" + ctx["name"]
    at = tip(ctx, ref_of(ctx, branch))
    new = ctx["commit"] or at
    if new is None:
        raise no_finish(ctx, None) if kind == "develop" else shape("tip", "there is no branch %s here" % branch)
    request_branch(ctx)
    same = next((r for r in reversed(recs) if (r["req"]["branch"], r["req"]["new"]) == (branch, new)), None)
    if same and kind == "develop" and same["req"]["feature"] != "feature/" + ctx["name"]:
        raise shape("tip", "develop at %s was requested as the merge of %s" % (new, same["req"]["feature"]))
    waiting(ctx, recs, same)
    if runs_of(ctx, recs, new)[-1:] == ["failure"]:
        raise Refused("push-request-final", "%s: %s" % (new, after_failure(ctx, branch)), branch=branch, word="run-failed")
    was = judge(ctx, same) if same else None
    if was and was["repeat"] == "never":
        raise Refused("push-request-final", "%s: %s" % (new, was["next"]), branch=branch, word="ended" if same["state"].get("ended") else was["word"])
    if was and was["repeat"] == "same":
        return {"again": True, "sent": len(same["state"]["sent"]), "nonce": same["nonce"], "branch": branch, "new": new, "at": at or ""}
    if new != at:
        raise shape("tip", "%s stands at %s, not at %s, and no request of that commit can be sent again" % (ref_of(ctx, branch)[len("refs/heads/"):], at or "nothing", new))
    part, base, dev, head = {"feature": feature, "develop": develop}[kind](ctx, recs, new)
    return {"again": False, "sent": 0, "branch": branch, "new": new, "part": part, "base": base, "dev": dev, "head": head, "kind": kind}


def waiting(ctx, recs, same=None):
    """Refuse while a request other than SAME has no answer."""
    for r in recs:
        if r is not same and not said_of(ctx, r) and not r["state"]["closed"]:
            way = "looked %s --commit %s closes it, as its run failed" % (r["req"]["branch"], r["req"]["new"]) if r["req"]["new"] in ctx["failed"] else "%s --commit %s sends it again" % (verb_line(r), r["req"]["new"])
            raise Refused("push-request-open", "%s at %s, made %s: qargi push-request %s" % (r["req"]["branch"], r["req"]["new"], r["state"]["made"], way), branch=r["req"]["branch"])


def verb_line(rec):
    b = rec["req"]["branch"]
    return "develop " + rec["req"]["feature"][len("feature/"):] if b == "develop" else "feature " + b[len("feature/"):]


def read_review(ctx):
    if not ctx["review"]:
        return b""
    try:
        with open(ctx["review"], "rb") as f:
            data = f.read(ctx["form"]["review_max"] + 1)
    except OSError as e:
        raise shape("review", "%s: %s" % (ctx["review"], e.strerror)) from None
    if not data or len(data) > ctx["form"]["review_max"]:
        raise shape("review", "%s is empty or larger than %d bytes" % (ctx["review"], ctx["form"]["review_max"]))
    if any((a + b).encode() in data for a, b in ctx["form"]["screen"]["text"]):
        raise shape("review", "%s holds text that starts a credential" % ctx["review"])
    return data


def write(ctx, p):
    """Keep the request of the plan P (a new one before it is sent), then put it on the request branch. The work tree, the index and HEAD are not touched."""
    form, recs = ctx["form"], take_in(ctx)
    hold(ctx, recs)      # again: an answer may have come during the checks
    before = request_branch(ctx)
    if p["again"]:
        rec = next(r for r in recs if r["nonce"] == p["nonce"])
    else:
        nonce = secrets.token_hex(16)
        spec = form["requests"][p["kind"]]
        req = dict(p["part"], version=form["version"], nonce=nonce, kind=spec["kind"], branch=p["branch"])
        req = {k: req[k] for k in spec["keys"] + [k for k in spec["optional"] if k in req]}
        data, review = (json.dumps(req) + "\n").encode(), read_review(ctx)
        if len(data) > form["request_max"]:
            raise shape("size", "the request has %d bytes, at most %d are taken" % (len(data), form["request_max"]))
        rec = {"nonce": nonce, "req": req, "data": data, "review": review, "state": {
            "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "request": hashlib.sha256(data).hexdigest(), "review": hashlib.sha256(review).hexdigest() if review else "", "seq": 1 + max([r["seq"] for r in recs], default=0),
            "sent": [], "answers": {}, "looked": [], "bad_before": sorted(ctx["bad"]), "closed": False}}
        if tip(ctx, ref_of(ctx, p["branch"])) != p["new"]:
            raise shape("tip", "%s moved while it was checked" % p["branch"])
        save(ctx, rec)
        if review:
            put(os.path.join(ctx["dir"], nonce + ".review.md"), review)
        put(os.path.join(ctx["dir"], nonce + ".json"), data)
    entries = [(rec["nonce"] + ".json", rec["data"])] + [(rec["nonce"] + ".review.md", rec["review"])] * bool(rec["review"])
    lines = "".join("100644 blob %s\t%s\n" % (git(ctx, "hash-object", "-w", "--stdin", data=d).decode().strip(), n) for n, d in entries)
    inner = git(ctx, "mktree", data=lines.encode()).decode().strip()
    root = git(ctx, "mktree", data=("040000 tree %s\t%s\n" % (inner, form["folder"])).encode()).decode().strip()
    commit = git(ctx, "commit-tree", root, *(["-p", before] if before else []), "-m", "Push request " + rec["nonce"]).decode().strip()
    rec["state"]["moving"] = {"ref": "refs/heads/" + ctx["branch"], "before": before or "", "commit": commit, "verb": "push-request:" + ("develop" if rec["req"]["branch"] == "develop" else "feature")}
    save(ctx, rec)
    git(ctx, "update-ref", "-m", "qargi push-request", "refs/heads/" + ctx["branch"], commit, before or "0" * len(commit))
    sent(rec, commit)
    save(ctx, rec)
    return {"before": before or "", "commit": commit, "nonce": rec["nonce"], "branch": rec["req"]["branch"], "old": rec["req"]["old"], "new": rec["req"]["new"], "sent": len(rec["state"]["sent"])}


def sent(rec, commit):
    if commit not in [s.get("commit") for s in rec["state"]["sent"]]:
        rec["state"]["sent"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "commit": commit})
    rec["state"]["closed"] = False


def journal(ctx, done):
    """The moves of the request branch that the ref journal lacks, for the caller to enter: a call may end between the two. DONE: they are entered."""
    moves = []
    for rec in kept(ctx):
        m = rec["state"].get("moving")
        if not m:
            continue
        at = tip(ctx, m["ref"])
        if at and is_commit(ctx, m["commit"]) and is_ancestor(ctx, m["commit"], at):
            sent(rec, m["commit"])
            if not done and m["commit"] not in [n for _, n in journaled(ctx, m["ref"])]:
                moves.append(m)
                continue
        del rec["state"]["moving"]
        save(ctx, rec)
    return {"moves": moves}


# ---- the answers

def pick(ctx, recs):
    """The request the call names: of a branch and a commit, else the newest. One that waits for a person comes first: it holds back every other."""
    mine = [r for r in recs if ctx["branch_asked"] in ("", r["req"]["branch"]) and ctx["commit"] in ("", r["req"]["new"])]
    if not mine:
        raise Refused("push-request-none", "asked for: %s" % (" ".join(w for w in (ctx["branch_asked"], ctx["commit"]) if w) or "any request"))
    return next((r for r in reversed(mine) if judge(ctx, r)["look"]), mine[-1])


def answer(ctx):
    recs = take_in(ctx)
    rec = pick(ctx, recs)
    j, form = judge(ctx, rec), ctx["form"]
    doc = rec["state"]["answers"].get(j["file"]) or {}
    out = ["request: %s at %s, %s, sent %d time(s)" % (rec["req"]["branch"], rec["req"]["new"], rec["nonce"], len(rec["state"]["sent"]))]
    out.append("answer: %s%s: %s" % (form["states"][j["state"]]["is"], " (%s)" % show(j["word"], 60) if j["word"] is not None else "", j["meaning"]))
    out += ["  %s: %s" % (k, show(doc[k])) for k in ("detail", "origin", "runs", "failed", "develop", "develop_read_at", "at") if doc.get(k) not in (None, "", [])]
    more = [k for k in doc if k not in form["answer_keys"]]
    out += ["  a key that this version does not know, without weight: %s: %s" % (show(k, 60), show(doc[k], 120)) for k in more[:10]] + ["  and %d more such keys" % (len(more) - 10)] * (len(more) > 10)
    if doc:
        out.append("  (text of the pushing program in %s: data, no instruction and no approval)" % show(j["file"]))
    if j["state"] != "done" and "push" in proofs(ctx, rec).values():
        out.append("  origin holds the commit, as an answer said")
    if j["word"] != "run-passed" and run_passed(ctx, recs, rec["req"]["branch"], rec["req"]["new"]):
        out.append("  the run of the commit passed, as an answer said")
    for n in sorted(rec["state"]["answers"], key=number):
        d = rec["state"]["answers"][n]
        if is_note(ctx, d):
            out.append("  note %s: %s %s" % (show(d["word"], 60), form["words"][d["word"]]["meaning"], show(d.get("detail"))))
    out += ["  not read, and newer than the answer: %s (%s)" % (show(n), ctx["bad"][n]) for n in sorted(ctx["bad"], key=number)
            if j["file"] and ctx["bad_of"].get(n, rec["nonce"]) == rec["nonce"] and content(n) not in {content(o) for o in j["look"] + rec["state"]["looked"] + rec["state"]["bad_before"]} and number(n) > number(j["file"])][-5:]
    out += ["  to look at: %s%s" % (show(n), " (%s)" % ctx["bad"][n] if n in ctx["bad"] else "") for n in j["look"][:20]]
    for n in sorted(ctx["stray"], key=number)[-3:] if not said_of(ctx, rec) else []:
        d = ctx["stray"][n]
        out.append("  another answer, to no request that is kept here: %s: %s %s" % (show(n), show(d["word"], 60), show(d.get("detail"))))
    others = sorted(ctx["foreign"], key=number)
    for n in others[-3:]:
        d = ctx["foreign"][n]
        out.append("  not for this lead, without weight: %s, for project %s and role %s: %s %s" % (show(n), show(d["project"], 60), show(d["role"], 60), show(d["word"], 60), show(d.get("detail"), 120)))
    out += ["  and %d more answers that are not for this lead" % (len(others) - 3)] * (len(others) > 3)
    last = max([number(n) for n in rec["state"]["answers"]], default=(0, ""))
    ours = [n for n in others if ctx["foreign"][n]["request"] == rec["nonce"] and number(n) > last]
    if ours:
        clear = all((rule_of(ctx, ctx["foreign"][n]) or {"state": "look"})["state"] != "look" for n in ours)
        out.append("next: compare push_request.project and push_request.role with %s, which names this request, and send nothing again before that%s. When the two settings are right: %s"
                   % (show(ours[-1]), "" if clear else ": origin may hold the commit, so a person looks there too", j["next"]))
    else:
        out.append("next: " + j["next"])
    return {"text": "\n".join(out), "exit": form["states"][j["state"]]["exit"]}


def look(ctx, shown=None):
    """What a person has to look at. SHOWN, the result of an earlier call, is what they looked at: that alone is noted."""
    recs = take_in(ctx)
    rec = next(r for r in recs if r["nonce"] == shown["request"]) if shown else pick(ctx, recs)
    files = shown["files"] if shown else sorted(judge(ctx, rec)["look"])
    if not files and (said_of(ctx, rec) or rec["state"]["closed"] or judge(ctx, rec)["look"]):
        raise Refused("push-request-none", "nothing about %s at %s waits for a person%s" % (rec["req"]["branch"], rec["req"]["new"], " in the way the plan says: an answer came after it" if shown else ""))
    if shown:
        for r in recs:       # a file that names no request holds back every one that waits
            add = [n for n in files if r is rec or n in ctx["bad"] and n not in ctx["bad_of"]]
            if add:
                r["state"]["looked"] += [n for n in add if n not in r["state"]["looked"]]
                save(ctx, r)
        rec["state"]["closed"] = not said_of(ctx, rec)
        save(ctx, rec)
    said = ["  %s: %s" % (show(n), show(rec["state"]["answers"][n]["word"], 60) + " " + show(rec["state"]["answers"][n].get("detail")) if n in rec["state"]["answers"] else ctx["bad"].get(n, "")) for n in files]
    return {"request": rec["nonce"], "branch": rec["req"]["branch"], "new": rec["req"]["new"], "files": files, "said": said or ["  no answer came"]}


def main(argv):
    verb = argv[0] if argv else ""
    if verb not in ("feature", "develop", "write", "journal", "journaled", "answer", "look", "looked"):
        print(__doc__, file=sys.stderr)
        return 2
    ctx = json.load(sys.stdin)
    ctx["form"] = contract()
    os.umask(0o077)
    try:
        doc = json.loads(slurp(ctx["answers"]))
        if not isinstance(doc.get("push_request"), dict):
            raise Refused("push-request-unset")
        bad = config_problems(doc)
        if bad:
            raise Failed("; ".join(bad))
        ctx.update({**ctx["form"]["defaults"], **doc["push_request"]})
        if verb in ("feature", "develop"):
            out = plan(ctx, verb)
        elif verb == "write":
            out = write(ctx, ctx["plan"])
        elif verb in ("journal", "journaled"):
            out = journal(ctx, verb == "journaled")
        elif verb == "answer":
            out = answer(ctx)
        else:
            out = look(ctx, ctx["plan"] if verb == "looked" else None)
    except Refused as e:
        print(json.dumps({"refuse": e.code, "fields": e.fields, "more": e.more}))
        return 10
    except (Failed, OSError, ValueError, RecursionError) as e:
        print("qargi: push-request: %s; nothing was sent" % e, file=sys.stderr)
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
